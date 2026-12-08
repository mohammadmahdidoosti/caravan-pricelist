"""Rows of a list -> the supplier's own offers on the site.

The site sends the supplier's offers (offer id, product name, SKU, current toman price) and its memory of earlier
confirmations (row key -> offer id). Each row gets:
  green   sure: remembered, or one offer holds the row's model code, or one offer's name agrees word for word
  yellow  a person decides: several offers hold the code, or the model picked one among close names
  new     none of the supplier's offers; candidates (if any) are listed
The matching rules come from product-crawler (contains_model, weak_key, same_by_name, the 'same product' prompt).
"""
from __future__ import annotations

import logging
import re
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor

from . import llm
import math

from .text import FA_DIGITS, GENERIC_WORDS, COUNT_WORDS, to_toman, code_head, code_tail, contains_model, model_key, name_sig, norm_text, row_key, same_by_name, weak_key, words_nums

log = logging.getLogger(__name__)

SAME_SYSTEM = """You compare one row of a supplier's price list with the products this supplier sells in an online shop.
Pick every shop product that is the SAME product and the SAME variant as the row: the same size (and size unit), the
same material (استیل / آلومینیوم / برنج / گالوانیزه ...), the same type and design. Words may differ (digits Persian or
Latin, سایز 40 = 40 سانتی, ½ = 1/2). Another size, another variant, a spare part or an accessory is NOT the same.
When the row's brand (maker) is given and a product names ANOTHER brand, it is NOT the same; a product with no brand in
its name may still be the same.
Another kind of fitting is NOT the same even at the same size (سوکت پله ای is not رابط انبساطی, a socket is not a
coupling). Usually there is none or one. Reply JSON only: {"same": [<candidate numbers>]}"""

# Words in a brand line that say nothing about the maker.
_BRAND_STOP = {"برند", "شرکت", "گروه", "صنایع", "تولیدی", "بازرگانی", "پخش", "فروشگاه", "کارخانه", "و", "co", "company",
               "group", "ltd", "inc", "industrial", "industries"}

MAX_MODEL_CALLS = 600


def _brand_words(row: dict) -> set:
    """Significant words of the brand read from the list ('ناردین پلیمر اسپادانا' -> ناردین, پلیمر, اسپادانا)."""
    lw, _ = words_nums(row.get("brand") or "")
    return {w for w in lw if len(w) >= 3 and w not in _BRAND_STOP}


def _brand_hits(row: dict, offer: dict) -> int:
    bw = _brand_words(row)
    return len(bw & offer["_wn"][0]) if bw else 0


def _by_brand(row: dict, items: list[dict]) -> list[dict]:
    """Among several same-looking offers, keep the ones of the row's brand (if the brand settles it)."""
    if len(items) < 2 or not _brand_words(row):
        return items
    best = max(_brand_hits(row, o) for o in items)
    if best == 0:
        return items                                 # the brand is the distributor's, not in any product name
    return [o for o in items if _brand_hits(row, o) == best]


def _other_brand(row: dict, offer: dict) -> str:
    """(26 Nov) The site product's brand when it is clearly another maker than the list's ('' when not sure).
    A Dezli list matched three Dezli rows by name to Hirman products and marked them green."""
    bw = _brand_words(row)
    ob = str(offer.get("brand") or "").strip()
    if not bw or not ob:
        return ""
    if bw & words_nums(ob)[0] or _brand_hits(row, offer) or _same_brand_text(row.get("brand") or "", ob):
        return ""                                    # same brand, or the list's brand is in the product's name
    if _one_maker(row.get("brand") or "", ob) or _one_maker(row.get("brand") or "", offer.get("name") or ""):
        return ""                                    # (6 Dec 2026) GitiKala makes نیوپایپ and آذین: one maker
    return ob


# (6 Dec 2026, فروشگاه امینی) one factory's brands: the list prints the maker («GitiKala»), the site the brand
_MAKER_GROUPS = [{"gitikala", "گیتیکالا", "گیتی کالا", "گیتاکالا", "گیتا کالا", "نیوپایپ", "newpipe", "آذین", "آذین لوله", "azin"}]
_MAKER_WORDS = {w for g in _MAKER_GROUPS for x in g for w in x.split()}


def _one_maker(a: str, b: str) -> bool:
    na, nb = norm_text(a), norm_text(b)
    for g in _MAKER_GROUPS:
        if any(x in na for x in g) and any(x in nb for x in g):
            return True
    return False



_LAT = [("sh", "ش"), ("ch", "چ"), ("kh", "خ"), ("zh", "ژ"), ("gh", "ق"), ("ph", "ف"), ("th", "ت"), ("x", "کس"),
        ("ck", "ک"), ("b", "ب"), ("p", "پ"), ("t", "ت"), ("j", "ج"), ("d", "د"), ("r", "ر"), ("z", "ز"), ("s", "س"),
        ("f", "ف"), ("q", "ق"), ("k", "ک"), ("c", "ک"), ("g", "گ"), ("l", "ل"), ("m", "م"), ("n", "ن"), ("h", "ه")]
_FA_FOLD = str.maketrans({"ث": "س", "ص": "س", "ذ": "ز", "ض": "ز", "ظ": "ز", "ط": "ت", "غ": "ق", "ح": "ه", "گ": "ک"})


def _skeleton(t: str) -> str:
    """(2 Dec) The consonants of a brand, Latin or Persian: «ZITEX» and «زیتکس» -> «زتکس», «TESLA» and «تسلا» -> «تسل».
    The list prints the maker in Latin, the site's brand is Persian; vowels are written differently in each."""
    t = norm_text(t)
    if re.search(r"[a-z]", t):
        t = re.sub(r"[^a-z]", "", t)
        for la, fa in _LAT:
            t = t.replace(la, fa)
        t = re.sub(r"[a-z]", "", t)                    # vowels, w, v, y
    else:
        t = re.sub(r"[^؀-ۿ]", "", t)
        t = re.sub(r"[اآأإیيوعءئؤ]", "", t)
    return t.translate(_FA_FOLD)


def _same_brand_text(a: str, b: str) -> bool:
    """(26 Nov) The reader joins or misspells a brand: «آریاناتوین», «آریانوین» for «آریانا نوین». Compared without
    spaces, close spellings are the same maker."""
    from difflib import SequenceMatcher
    fold = str.maketrans("گ", "ک")                       # (27 Nov) «روگاگستر» in the catalog, «روکا گستر» on the site
    x, y = (re.sub(r"\s+", "", norm_text(t)).translate(fold) for t in (a, b))
    # (2 Dec) «ZITEX» in the list, «زیتکس» on the site: the same consonants (each half of «سنس (SENS)» counts)
    for pa in [a] + re.findall(r"[A-Za-z]{3,}", a):
        ka = _skeleton(pa)
        if len(ka) >= 2 and any(ka == _skeleton(pb) for pb in [b] + re.findall(r"[A-Za-z]{3,}|[؀-ۿ]{3,}", b)):
            return True
    if len(x) < 4 or len(y) < 4:
        return False
    if x in y or y in x or SequenceMatcher(None, x, y).ratio() >= 0.75:
        return True
    # a brand line with the trade around it («اتصالات و لوله پلیمری روگاگستر»): one of its words is the maker
    return any(len(w) >= 5 and w not in _BRAND_STOP and SequenceMatcher(None, w, y).ratio() >= 0.8
               for w in norm_text(a).translate(fold).split())


def _brand_guard(out: list[dict], by_id: dict) -> None:
    """A suggestion of another brand is never sure: green -> yellow, and the suggestion becomes a choice. A green
    found by name (not by the model code) for a row that HAS a model code the site's product does not carry is also
    only a guess."""
    for res in out:
        if not res["offers"] or res.get("how") == "memory":   # a choice a person made before stands
            continue
        o = by_id.get(str(res["offers"][0].get("offer_id")))
        if not o:
            continue
        note = ""
        other = _other_brand(res, o)
        if other:
            note = f"برند کالای پیشنهادی ({other}) با برند لیست فرق دارد؛ بررسی کنید"
        elif res["status"] == "green" and res.get("how") == "name":
            k = res.get("key", "").split("~")[0]
            if k and not k.startswith("N") and not weak_key(k) and not contains_model(o["_hay"], k):
                note = "کد مدل لیست در نام کالای سایت نیست؛ بررسی کنید"
        if not note:
            continue
        res["note"] = "؛ ".join(x for x in (res.get("note") or "", note) if x)
        if other:
            res["cands"] = res["offers"] + [c for c in res["cands"] if c.get("offer_id") != res["offers"][0].get("offer_id")]
            res["offers"] = []
            res["status"] = "yellow" if res["cands"] else "new"
        else:
            res["status"] = "yellow"
        res["how"] = (res.get("how") or "") + "_guard"


_WORD_SKIP = {"اندازه", "سایز", "سايز", "قطر", "درجه", "میلی", "متر", "mm", "cm", "با", "و", "برند", "مدل", "کد", "عدد",
              "اینچ", "میلیمتر", "پلاستیکی", "پلاستیک", "رزوه", "دار"}   # (6 Dec 2026) units and describing words


# words that make a variant of the same family (thin wall, three-layer)
_QUALIFIERS = {"نازک", "ضخیم", "rct", "pp-rct", "pert", "pex", "سه", "پنج", "لایه", "تلفیقی", "مغزی", "بست", "دوقلو"}


_SET_WORDS = {"کیت", "ست", "باتری", "باطری", "شارژر", "دوباتری", "دوباطری", "تک", "بدون"}
_MODEL_TOK = re.compile(r"[A-Za-z]*\d[A-Za-z0-9]*(?:[\s\-/.]+[A-Za-z0-9]+)*", re.I)


@lru_cache(maxsize=300000)
def _models(name: str) -> frozenset:
    """Letter+digit model codes of a name, joined («GSB 18V-150 C» -> GSB18V150C, «8910-40V» -> 891040V)."""
    t = str(name or "").translate(FA_DIGITS)
    out = set()
    for m in re.finditer(r"(?<![A-Za-z0-9])([A-Za-z]{0,5}[\s\-]?\d[A-Za-z0-9]*(?:[\s\-/.]{1,2}[A-Za-z0-9]+){0,4})", t):
        k = re.sub(r"[\s\-/.]", "", m.group(1)).upper()
        if len(k) >= 5 and re.search(r"[A-Z]", k) and re.search(r"\d", k):
            out.add(k)
    return frozenset(out)


@lru_cache(maxsize=300000)
def _flat(b: str) -> str:
    return re.sub(r"[\s\-/.]", "", str(b or "").translate(FA_DIGITS)).upper()


def _shared_model(a: str, b: str) -> bool:
    ka = _models(a)
    if not ka:
        return False
    tb = _flat(b)
    return any(k in tb for k in ka)


def _model_clash(a: str, b: str) -> bool:
    """(8 Dec 2026) Both names carry a letter+digit model and they differ (GSA185-LI is not GST 185-LI)."""
    ma, mb = _models(a), _models(b)
    return bool(ma and mb) and not (_shared_model(a, b) or _shared_model(b, a))


def _word_guard(out: list[dict], by_id: dict, offers: list[dict]) -> None:
    """(27 Nov, روکا گستر) «لوله تک لایه (نازک) PP-RCT» was offered «لوله تک لایه», «پل سه لایه» «پل», «شیر فلکه بست
    دار» «شیر فلکه», «مهره ماسوره تلفیقی مغزی» «مهره ماسوره»: another product of the same family. A row whose name
    carries a variant word the suggested product's name does not is not that product: the suggestion becomes a choice.
    A variant word is a known one, or one the seller's other product names carry (so it tells his products apart);
    a describing word no other name has («قطر خارجی») changes nothing."""
    from collections import Counter
    seen = Counter(w for o in offers for w in set(norm_text(o.get("name", "")).split()))
    for res in out:
        if not res["offers"] or res.get("how") in ("memory", "model", "model_typo"):   # model_typo is a yellow choice already
            continue
        o = by_id.get(str(res["offers"][0].get("offer_id")))
        if not o:
            continue
        on = norm_text(o.get("name", ""))
        ow, flat = set(on.split()), on.replace(" ", "").replace("\u200c", "")
        skip = _WORD_SKIP | set(_brand_words(res)) | set(norm_text(o.get("brand") or "").split())
        miss = [w for w in norm_text(res.get("name") or "").split()
                if w not in skip and not re.search(r"\d", w) and len(w) >= 2
                and not any(_near(w, x) for x in ow) and w.replace("\u200c", "") not in flat
                and (w in _QUALIFIERS or seen[w] >= 2)]
        if not miss:
            continue
        # (8 Dec 2026, ابزار گلد) «دریل پیچ گوشتی شارژی مدل GSB 18V-150 C بوش اصلی» is the site's «دریل شارژی بوش
        # GSB 18V-150 C»: a long letter+digit model both names carry is the product; describing words do not move it.
        # A set word («کیت», «دو باتری») still does: the kit is another product of the same model.
        if _shared_model(res.get("name") or "", o.get("name") or "") and not (set(miss) & (_QUALIFIERS | _SET_WORDS)) \
                and not (_SET_WORDS & (set(norm_text(o.get("name") or "").split()) - set(norm_text(res.get("name") or "").split()))):
            continue
        if res.get("how") == "short_code" and not _kind_clash(res.get("name") or "", on):
            continue          # (2 Dec) «SD — دتکتور دودی اپتیکال» is Tesla's «دتکتور دود متعارف مدل SD»: its code, its kind
        res["note"] = "؛ ".join(x for x in (res.get("note") or "", f"«{' '.join(miss)}» در اسم کالای پیشنهادی نیست؛ شاید کالای دیگری است") if x)
        res["cands"] = res["offers"] + [c for c in res["cands"] if c.get("offer_id") != res["offers"][0].get("offer_id")]
        res["offers"] = []
        res["status"] = "yellow"
        res["how"] = (res.get("how") or "") + "_words"


_KINDS = {"smoke": ("دود", "دودی", "اپتیکال", "فتوالکتریک"), "heat": ("حرارت", "حرارتی"), "multi": ("مولتی", "ترکیبی"),
          "gas": ("گاز",), "co": ("مونوکسید", "منوکسید", "منواکسید")}


def _kinds(text: str) -> set:
    w = set(norm_text(text).split())
    k = {name for name, words in _KINDS.items() if w & set(words)}
    return {"multi"} if "multi" in k or {"smoke", "heat"} <= k else k


def _kind_clash(a: str, b: str) -> bool:
    """A smoke detector is not a heat detector, whatever their codes say."""
    ka, kb = _kinds(a), _kinds(b)
    return bool(ka and kb and not ka & kb)


def _near(a: str, b: str) -> bool:
    """Same word, or a one-letter typo of a long word («میرورر» / «میرور»)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio() >= 0.85


def _same_words(x: set, y: set) -> bool:
    return all(any(_near(a, b) for b in y) for a in x) and all(any(_near(b, a) for a in x) for b in y)


def _name_brands(offers: list[dict]) -> dict:
    """The seller's makers as they are written in his product names. A maker's brand field may be Latin («LMC») while
    names say «ال ام سی», so for each brand the phrase (1-3 words) found in most of its names and rarely in the others
    is taken, besides the brand itself."""
    from collections import Counter
    skip = {"", "متفرقه", "سایر", "نامشخص", "بدون برند", "اینچ", "سایز", "میل", "متر", "عدد"}
    groups: dict[str, list[str]] = {}
    names_all = [o.get("_nn") if "_nn" in o else norm_text(o.get("name", "")) for o in offers]
    # (26 Nov) Hydraparts' LMC hoses have no brand set: the maker is only the last word of the name («... LMC»).
    # The last word without digits of a brandless name is a maker when it closes at least 5 names and is hardly
    # ever written anywhere else in the names (so «سایز» or «اینچ» are not makers).
    word_in = Counter(w for n in names_all for w in set(n.split()))
    last = Counter()
    lasts = []
    for o, n in zip(offers, names_all):
        b = o.get("_nb") if "_nb" in o else norm_text(o.get("brand") or "")
        w = next((x for x in reversed(n.split()) if not any(ch.isdigit() for ch in x) and len(x) >= 2), "") if not b else ""
        lasts.append(w)
        last[w] += 1
    for o, n, w in zip(offers, names_all, lasts):
        b = o.get("_nb") if "_nb" in o else norm_text(o.get("brand") or "")
        if not b and w and w not in skip and last[w] >= 5 and word_in[w] <= 1.2 * last[w]:
            b = w
        if b not in skip:
            groups.setdefault(b, []).append(n)
    total = Counter()
    per: dict[str, Counter] = {}
    for b, names in groups.items():
        c = Counter()
        for n in names:
            w = n.split()
            c.update({" ".join(w[i:i + k]) for k in (1, 2, 3) for i in range(len(w) - k + 1)})
        per[b] = c
        total.update(c)
    out = set()
    for b, names in groups.items():
        if len(b.replace(" ", "")) >= 3:
            out.add(b)
        # «ال ام سی lmc»: the Persian and the Latin half are each the maker (a list writes only one of them)
        for half in (re.sub(r"[a-z0-9\-]+", " ", b).split(), re.findall(r"[a-z][a-z0-9\-]*", b)):
            h = " ".join(half)
            if h != b and len(h.replace(" ", "")) >= 3 and h not in skip:
                out.add(h)
        if len(names) < 3:
            continue
        # every word of the phrase must belong to this maker («هیدرولیک دو لاسیم» is in every maker's names)
        good = [g for g, n in per[b].items() if n >= 0.8 * len(names) and len(g.replace(" ", "")) >= 3
                and not any(ch.isdigit() for ch in g)
                and all(total[w] - per[b][w] <= 0.1 * per[b][w] for w in g.split())]
        if good:
            # a maker is written near the end of a name («... ال ام سی 4SH-1 LMC»), a kind of product near the start
            def tail(g: str) -> float:
                pos = [n.find(g) / max(len(n), 1) for n in names if g in n]
                return sum(pos) / len(pos) if pos else 0.0
            good = [g for g in good if not set(g.split()) & COUNT_WORDS] or good
            good = [g for g in good if g not in b and b not in g]  # the brand itself is already in
            good = [g for g in good if tail(g) >= 0.5]  # «لاسیم» (a kind) is in the first half, «ال ام سی» after it
            good = [g for g in good if not any(g != h and g in h and per[b][h] >= per[b][g] for h in good)]
            if good:
                out.add(max(good, key=lambda g: (round(tail(g), 1), per[b][g], len(g))))
    return {"all": out}


def _has_words(phrase: str, text: str) -> bool:
    """Whole words only: the maker «سیم» is not in «لاسیم», «هیدرو» is not in «هیدرولیک»."""
    return f" {phrase} " in f" {text} "


def _same_maker(row: dict, offers: list[dict], brands: dict) -> list[dict]:
    """(26 Nov) Hydraparts sells LMC, Semperit, Chinese and «متفرقه» hoses of every size; the brand is in the row's
    name, not in a brand column. A row naming one of the seller's makers is matched only to that maker's products."""
    if not brands["all"]:
        return offers
    t = norm_text(f"{row.get('name', '')} {row.get('brand', '')}")
    mine = {b for b in brands["all"] if _has_words(b, t)}
    # «ال ام سی» holds «ام سی» (another maker, MC): only the longest maker written in the row counts
    mine = {b for b in mine if not any(b != m and b in m for m in mine)}
    if not mine:
        return offers
    # (2 Dec) «sens» in the row is «سنس» in the product's brand: one maker in two scripts
    latin = lambda x: bool(re.fullmatch(r"[a-z0-9 \-]+", x))
    mine |= {b for b in brands["all"] for m in list(mine)
             if latin(b) != latin(m) and " " not in b + m and _same_brand_text(b, m)}
    return [o for o in offers if o.get("_mk", set()) & mine]


def _closest(row: dict, same: list[dict]) -> list[dict]:
    """(26 Nov) Several products pass the name test (silver / gold, brushed / mirror, one / two metres of the same
    panel). The one whose words are the row's words (a one-letter typo allowed), and alone in that, is the product."""
    lw, ln = words_nums(row.get("name", ""))
    exact = [o for o in same if o["_wn"][1] == ln and _same_words(o["_wn"][0], lw)]
    return exact if len(exact) == 1 else []


# Words that make two look-alike products different (colour, finish, size, series). Two names with the same of
# these, and the row's numbers in the product's, are the same product even when other words differ
# («ورق ۱ میل نگیر» on the site, «و ق میل ثابت» read from the list).
ATTR_WORDS = {"نقره‌ای", "نقره", "طلایی", "دودی", "مشکی", "سفید", "خشدار", "میرور", "لیزری", "لمسی", "شیشه‌ای",
              "یک", "دو", "سه", "یکمتری", "دومتری", "بیضی", "میتسوبیشی", "لبخند", "قوس", "اکونومی", "اقتصادی",
              "توکار", "روکار", "دوبلکس", "پلکسی", "تک", "شش", "تاچ", "آمتال", "اپل", "لاتیس", "سگمنت", "ریزشی"}


def _attrs(words: set) -> set:
    return {w for w in words if any(_near(w, a) for a in ATTR_WORDS)}


def _by_attrs(row: dict, items: list[dict]) -> list[dict]:
    """(26 Nov) The one product with exactly the row's colour / finish / size words (and its numbers). A
    suggestion to tick, not a sure match: it saves a model call and a person's search."""
    lw, ln = words_nums(row.get("name", ""))
    ra = _attrs(lw)
    if len(ra) < 2:
        return []
    hit = [o for o in items if ln <= o["_wn"][1] and _same_words(_attrs(o["_wn"][0]), ra)
           and len(lw & o["_wn"][0]) >= 0.6 * len(lw)]
    return hit if len(hit) == 1 else []


def _head(name: str) -> str:
    """The kind of product: the first one or two words before any number ('زانو', 'سه راه', 'تبدیل')."""
    out = []
    for w in norm_text(name).split():
        if re.search(r"\d", w) or len(out) == 2:
            break
        out.append(w)
    return " ".join(out)


_KIND_SKIP = {"های", "ها", "قطر", "سایز", "خارجی", "داخلی", "درجه", "و", "با"}


# Words that make a fitting another kind of the same family (زانو خم, زانو دو سر کوپله, سه راه تبدیل, کلاهک H ...).
_SUBKIND = {"خم", "دو", "کوپله", "ترمزدار", "تخت", "پله", "انبساطی", "تبدیل", "h", "چند", "منظوره", "تعمیری", "کوتاه",
            "بلند", "یکطرفه", "دوطرفه", "اکونومی", "اقتصادی"}   # (26 Nov) an economy panel is a cheaper product


# (6 Dec 2026, owner, فروشگاه امینی) The catalog's «درپوش پایه بلند پلاستیکی آبی 3/4» is the site's «درپوش رزوه دار
# پایه بلند آبی 25mm(3/4) آذین و نیوپایپ»: the same kind, colour, joint and size, written differently.
_COLORS = {"آبی", "قرمز", "سفید", "مشکی", "زرد", "سبز", "طوسی", "خاکستری", "نارنجی", "سیاه"}
_JOINTS = {"پرسی", "کوپلی", "کلمپی"}
_THREADS = {"روپیچ", "توپیچ"}
_SOFT = {"پلاستیکی", "پلاستیک", "رزوه", "دار", "رزوهدار", "رزوه‌دار", "اتصال", "مخصوص"}


@lru_cache(maxsize=300000)
def _joined(name: str) -> str:
    """«رو پیچ» / «تو پیچ» written apart are «روپیچ» / «توپیچ»; (6 Dec 2026, گیتی‌کالا) one word, two spellings:
    «زانویی» is «زانو», «سه راه» is «سه راهی», «فلاکه» / «شیرفلکه» are «فلکه» / «شیر فلکه»."""
    t = re.sub(r"(?<!\S)(رو|تو)\s+پیچ(?!\S)", r"\1پیچ", str(name or ""))
    t = re.sub(r"(?<!\S)زانویی(?!\S)", "زانو", t)
    t = re.sub(r"(?<!\S)سه\s*راه(?![یي\w])", "سه راهی", t)
    t = re.sub(r"فلاکه", "فلکه", t)
    return re.sub(r"(?<!\S)شیرفلکه", "شیر فلکه", t)


def _inch(x: str) -> bool:
    return "/" in x or (x.isdigit() and int(x) <= 4)


def _ordered_inches(text: str, keep: set) -> list:
    t = norm_text(text)
    t = re.sub(r"(?<![\d.])(\d+)\s+(\d+)\s*/\s*(\d+)", r"\1-\2/\3", t)
    return [x for x in re.findall(r"\d+-\d+/\d+|\d+/\d+|\d+", t) if x in keep and _inch(x)]


def _order_clash(r: dict, o: dict) -> bool:
    """(6 Dec 2026) Two inch sizes in another order are another fitting: روپیچ 1 * توپیچ 1 1/4 ≠ روپیچ 1 1/4 * توپیچ 1."""
    _, rn = words_nums(_joined(r.get("name", "")))
    ri = _ordered_inches(_joined(r.get("name", "")), rn)
    return len(set(ri)) >= 2 and _ordered_inches(_joined(o.get("name", "")), set(ri)) != ri


def _equiv(r: dict, o: dict) -> int:
    """-1 when the product is not the row's; else how many words the product's name adds (fewer is closer)."""
    rw, rn = words_nums(_joined(r.get("name", "")))
    ow, on = words_nums(_joined(o.get("name", "")))
    if not rn or not rn <= on:
        return -1
    extra = on - rn
    if extra:   # the other unit of the same size only («25» beside «3/4»)
        r_inch, r_mm = any(_inch(x) for x in rn), any(not _inch(x) for x in rn)
        if len(extra) > len(rn) or any((_inch(x) and r_inch) or (not _inch(x) and r_mm) for x in extra):
            return -1
    ri = _ordered_inches(_joined(r.get("name", "")), rn)
    if len(set(ri)) >= 2 and _ordered_inches(o.get("name", ""), set(ri)) != ri:
        return -1                                        # روپیچ 1 * توپیچ 1 1/4 is not روپیچ 1 1/4 * توپیچ 1
    rc, oc = rw & _COLORS, ow & _COLORS
    if rc and rc != oc:
        return -1
    rj, oj = rw & _JOINTS, ow & _JOINTS
    if rj and rj != oj:
        return -1                                        # پرسی is never کوپلی
    if not (rw & _THREADS) <= (ow & _THREADS):
        return -1
    skip = _COLORS | _JOINTS | _THREADS | _SOFT | _WORD_SKIP | set(_brand_words(r))
    main = [w for w in norm_text(_joined(r.get("name", ""))).split() if w in rw and w not in skip]
    if not main or not all(any(_near(w, x) for x in ow) for w in main):
        return -1
    head = norm_text(_joined(o.get("name", ""))).split()
    if not head or not _near(main[0], head[0]):
        return -1
    return len([w for w in ow if w not in rw and w not in skip])


def _equiv_pick(r: dict, offers: list[dict]) -> dict | None:
    got = [(e, o) for o in offers for e in (_equiv(r, o),) if e >= 0]
    if len(got) > 1:
        mine = _by_brand(r, [o for _, o in got])
        if 0 < len(mine) < len(got):
            got = [(e, o) for e, o in got if o in mine]
    if not got:
        return None
    got.sort(key=lambda x: x[0])
    if len(got) > 1 and got[0][0] == got[1][0]:
        # (6 Dec 2026) the list lost its «اتصالات پرسی / کوپلی» heading: the press and the coupling fitting both fit.
        # The one whose price is near the row's (±40%) while every other is at least twice as far is the one.
        t = float(r.get("toman") or 0)
        tied = [o for e, o in got if e == got[0][0]]
        near = [o for o in tied if t and o.get("toman") and abs(float(o["toman"]) / t - 1) <= 0.4]
        far = [o for o in tied if o not in near and t and o.get("toman") and not 0.5 <= float(o["toman"]) / t <= 2]
        if len(near) == 1 and len(far) == len(tied) - 1:
            return near[0]
        return None
    return got[0][1]


_NB = re.compile(r"(?<![\w])(\d{1,2})\s*b(?![a-z])", re.I)


def _plain_words(name: str, extra_skip: set) -> set:
    t = _NB.sub(" ", norm_text(_joined(name)))
    return {w for w in re.sub(r"[\d*×/\-\"'′″.]+", " ", t).split()
            if len(w) > 1 and w not in _WORD_SKIP and w not in GENERIC_WORDS and w not in extra_skip}


def _code_digit_settle(out: list[dict], offers: list[dict]) -> None:
    """(6 Dec 2026, نیوپایپ / فروشگاه امینی) «نیوکلکتور کوپلی همراه با شیر تنظیم» was read without its «(4b)» column:
    five rows of one name, codes 855312304…308. The code's last digit is the outlet count, and the seller's products
    differ only in «3b/4b/5b…». A run of rows of one name with no «Nb», codes one apart, each takes the product whose
    «Nb» is its code's last digit, when exactly one product has those words and nothing more."""
    from collections import defaultdict
    groups = defaultdict(list)
    for res in out:
        k = str(res.get("key") or "").split("~")[0]
        if res["status"] == "green" or not re.fullmatch(r"\d{6,}", k) or _NB.search(res.get("name") or ""):
            continue
        groups[(name_sig(res.get("name") or ""), k[:-1])].append((int(k[-1]), res))
    for (_, _), rows in groups.items():
        digits = sorted(d for d, _ in rows)
        if len(rows) < 2 or len(set(digits)) != len(digits) or digits[-1] - digits[0] != len(digits) - 1:
            continue                                     # one name, codes one apart: a run of sizes
        r0 = rows[0][1]
        skip = set(_brand_words(r0)) | {"برند"}
        want = _plain_words(r0.get("name") or "", skip)
        if not want:
            continue
        by_n = defaultdict(list)
        for o in offers:
            m = _NB.search(norm_text(o.get("name") or ""))
            if not m:
                continue
            ow = _plain_words(o.get("name") or "", skip | set(norm_text(o.get("brand") or "").split()) | _MAKER_WORDS)
            if want == ow:                               # the same words, nothing more (another series adds words)
                by_n[int(m.group(1))].append(o)
        for d, res in rows:
            hit = by_n.get(d, [])
            if len(hit) == 1:
                res.update(status="green", how="code_digit", offers=[_brief(hit[0])], cands=[])


def _same_kind(row: dict, offer: dict) -> bool:
    """The row's kind is the product's kind: the first word before any number is in the product's name (سوکت is not
    رابط), and a word that makes another kind of the same family (خم, دو سر کوپله, تبدیل, H ...) is in both names
    or in neither (a plain زانو is not a زانو خم, a زانو خم is not a زانو دو سر کوپله). Other words may differ
    (لوله تحت فشار / لوله آبرسانی). 'چهارراه' / 'چهار راه' and 'فلانج' / 'فلنج' are one."""
    def flat(t: str) -> str:
        return t.replace(" ", "").replace("ا", "").replace("آ", "")

    rk = [w for w in _head(row.get("name") or "").split() if w not in _KIND_SKIP and len(w) >= 2]
    on = norm_text(offer.get("name", ""))
    if rk and flat(rk[0]) not in flat(on):
        return False
    rs = set(norm_text(row.get("name") or "").split()) & _SUBKIND
    os_ = set(on.split()) & _SUBKIND
    return rs == os_


def _narrow(row: dict, items: list[dict]) -> list[dict]:
    """Several products fit: a product carrying a word the row does not have (کلاهک H for a row that says only
    کلاهک) is another variant; keep the plainest one when it is a single product."""
    if len(items) < 2:
        return items
    rw = set(w for w in norm_text(row.get("name") or "").split() if not re.search(r"\d", w))
    toks = [set(w for w in norm_text(o.get("name", "")).split() if not re.search(r"\d", w)) for o in items]
    shared = set.intersection(*toks)
    # words of its own the row lacks + the row's words it lacks; only a product with none of either is "the plain one"
    some = set.union(*toks)
    score = [len(t - shared - rw - _brand_words(row)) + len(((rw - shared) & some) - t) for t in toks]
    keep = [o for o, e in zip(items, score) if e == 0]
    return keep if len(keep) == 1 else items


def _rule_pick(row: dict, cands: list[dict]) -> list[dict]:
    """No answer from the model: the candidates of the same kind ('زانو' is not 'سه راه') carrying exactly the row's
    numbers (a 90 elbow of size 110 is not the 90 elbow of size 90), then the row's brand."""
    head = _head(row.get("name") or "")
    _, ln = words_nums(row.get("name") or "")
    if not head or not ln:
        return []
    same = [o for o in cands if _head(o.get("name", "")).startswith(head.split()[0]) and o["_wn"][1] == ln
            and _same_kind(row, o)]
    if len(same) > 1:
        two = [o for o in same if _head(o.get("name", "")) == head]
        same = two or same
    return _narrow(row, _by_brand(row, same))


def _cands(row: dict, offers: list[dict], n: int = 8) -> list[dict]:
    """Offers sharing words with the row and carrying all its numbers, best first; a product with exactly the row's
    numbers comes first (a 90 elbow of size 90 before the 90 elbows of other sizes). When none carries them all, the
    ones missing a single number (the list adds «۱۶ بار» the shop's name leaves out)."""
    lw, ln = words_nums(row.get("name") or row.get("model") or "")
    if not lw:
        return []

    def scored(miss: int) -> list:
        out = []
        for o in offers:
            pw, pn = o["_wn"]
            if ln and len(ln - pn) > miss:
                continue
            common = len(lw & pw)
            if common:
                out.append((common / max(len(lw), 1) + common / max(len(pw), 1) + 0.5 * _brand_hits(row, o)
                            + (1.0 if ln and pn == ln else 0.0), o))
        out.sort(key=lambda x: -x[0])
        return out

    got = scored(0)
    if not got and len(ln) >= 3:
        got = scored(1)
    return [o for _, o in got[:n]]


def _pick(row: dict, cands: list[dict]) -> tuple[list[int], float]:
    user = f"row: {row.get('name') or row.get('model')}" + (f" (model {row['model']})" if row.get("model") else "") + \
        (f" — brand: {row['brand']}" if row.get("brand") else "") + "\n" + \
        "\n".join(f"{j}: {c['name']}" for j, c in enumerate(cands))
    ans, usd = llm.ask([{"role": "system", "content": SAME_SYSTEM}, {"role": "user", "content": user}], max_tokens=200,
                       title="Caravan supplier price list match")
    out = []
    for j in (ans or {}).get("same") or []:
        try:
            j = int(j)
        except (TypeError, ValueError):
            continue
        if 0 <= j < len(cands) and j not in out:
            out.append(j)
    return out, usd


def _settle_hits(row: dict, key: str, hits: list[dict]) -> tuple[list[dict], str]:
    """(2 Dec, حریق نجات) Several of the supplier's products carry the row's code.
    1. «ZI-H 715» is in «ZI-H 715» and in «ZI-H 715 FIX & ROR»: the product whose code ends where the row's ends wins.
    2. The rest are the same product twice on the site (a crawled «ZI-S815» and a draft «ZI-S 815» made from an earlier
       list): same code, same numbers. The one whose current price is nearest the row's is the match; the others are
       named in the note so the duplicates can be merged."""
    # the name alone: a SKU written after the name («… TCP-2» + «TS1203») is not a longer code
    txt = [o.get("name", "") if contains_model(o.get("name", ""), key) else o["_hay"] for o in hits]
    longer = [bool(code_tail(t, key) or code_head(t, key)) for t in txt]   # «TCP 2-18», «DZ-6 Zone» are other codes
    if any(longer) and not all(longer):
        hits = [o for o, x in zip(hits, longer) if not x]
    if len(hits) > 1:
        # another code printed in the row's name («مرکز کنترل ۶ زون سری MC5»): the products that carry it too
        rk = norm_text(row.get("model") or "").upper()
        extra = {model_key(c) for c in re.findall(r"[A-Za-z]{1,4}\d{1,4}[A-Za-z]?", str(row.get("name") or ""))}
        extra = {c for c in extra if len(c) >= 2 and c not in model_key(rk)}
        if extra:
            both = [o for o in hits if all(contains_model(o["_hay"], c) for c in extra)]
            if both:
                hits = both
    if len(hits) < 2:
        return hits, ""
    nums = {o["_wn"][1] for o in hits}
    exact = not any(longer) and not any(_kind_clash(hits[0].get("name", ""), o.get("name", "")) for o in hits[1:])
    if len(nums) != 1 and not exact:
        return hits, ""
    # (2 Dec, ابزار رسا) «H6062», «H-6062 15 سانتی‌متری» and «H-6062، 21 ولت» are one Hyundai saw listed three times:
    # the same exact code, nothing longer, the same kind. Their other numbers are how each was described.
    t = row.get("toman")
    best = min(hits, key=lambda o: abs(math.log(t / float(o["toman"]))) if t and o.get("toman") else 9e9)
    others = [o for o in hits if o is not best]
    row["same"] = [o.get("offer_id") for o in others]    # the seller's offers on the duplicates take the price too
    return [best], "کالای تکراری در سایت (هم‌مدل): " + "، ".join(o.get("name", "") for o in others[:3])


def _series_brands(rows: list[dict], offers: list[dict]) -> None:
    """(2 Dec) Tesla's page prints its product line, not its name: the brand read is «Revenant series» (or «SB -Revenant
    series»). The supplier's products that carry the line's name tell the maker (تسلا); the row takes that brand, so a
    Sens product is still «another brand» and Tesla's own «چراغ ریموت تسلا» is not."""
    cache: dict = {}
    for r in rows:
        b = str(r.get("brand") or "")
        m = re.search(r"([A-Za-z][A-Za-z]{3,})\s+series", b, re.I) or re.search(r"سری\s+([؀-ۿ]{3,})", b)
        if not m:
            continue
        line = m.group(1).lower()
        if line not in cache:
            from collections import Counter
            c = Counter(str(o.get("brand") or "").strip() for o in offers
                        if line in norm_text(o.get("name", "")).split() or line in norm_text(o.get("name", "")))
            c.pop("", None)
            cache[line] = c.most_common(1)[0][0] if c and c.most_common(1)[0][1] >= 2 else ""
        if cache[line]:
            r["brand_read"] = b
            r["brand"] = cache[line]


_CODE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2,}[\s\-]?\d{1,4}[A-Za-z]{0,3}(?![A-Za-z0-9])")


def _one_letter_off(key: str, offers: list[dict]) -> list[tuple[dict, str]]:
    """(2 Dec) «SIGMA20» in the list, «SIGMS20» typed on the site: a code of the same length and the same digits with
    one letter changed is suggested (never sure)."""
    # a word-like code only (SIGMA, not AVX): «AVX-24» and «AVL-24» are a xenon and an LED flasher, not a typo
    if len(key) < 6 or not re.search(r"[A-Z]{4}", key):
        return []
    out = []
    for o in offers:
        for c in _CODE.findall(o.get("name", "")):
            ck = model_key(c)
            if len(ck) == len(key) and ck != key and re.sub(r"\D", "", ck) == re.sub(r"\D", "", key) \
                    and sum(a != b for a, b in zip(ck, key)) == 1:
                out.append((o, c))
                break
    return out


def _code_from_brand(rows: list[dict]) -> None:
    """(2 Dec) Tesla's table prints «SB» in one column and «110» in the next: the reader puts the prefix in the brand
    («SB», «RL», «MCP») and the number in the model. A brand of 1-4 Latin capitals beside a number is the code's head:
    the model becomes «SB-110» and the brand is left to the page."""
    for r in rows:
        b, mdl = str(r.get("brand") or "").strip(), str(r.get("model") or "").strip()
        if re.fullmatch(r"[A-Z]{1,4}", b) and re.fullmatch(r"\d{2,5}[A-Z]?", mdl.translate(FA_DIGITS)):
            r["brand_read"], r["model"], r["brand"] = b, f"{b}-{mdl}", ""
            r["key"] = row_key(r["model"], r.get("name", ""))


def _page_brands(out: list[dict], by_id: dict) -> dict:
    """(2 Dec) The maker of each photographed page, from its sure (model-code) matches: on Harigh Najat's Ariak page
    «اسپری دود» is Ariak's spray, on the Tesla page it is Tesla's. A page counts when 3+ sure rows agree 70%+."""
    from collections import Counter
    per: dict[str, Counter] = {}
    for r in out:
        if r["status"] == "green" and r.get("how") == "model" and r["offers"]:
            o = by_id.get(str(r["offers"][0].get("offer_id")))
            b = str((o or {}).get("brand") or "").strip()
            if b:
                per.setdefault(r.get("file", ""), Counter())[b] += 1
    pages = {}
    for f, c in per.items():
        b, n = c.most_common(1)[0]
        if n >= 3 and n >= 0.7 * sum(c.values()):
            pages[f] = b
    # a page whose maker is printed in the brand column of its rows («ARIAK» eight times)
    rb: dict[str, Counter] = {}
    for r in out:
        b = str(r.get("brand") or "").strip()
        if b and not re.fullmatch(r"[A-Z]{1,4}", b):
            rb.setdefault(r.get("file", ""), Counter())[b] += 1
    for f, c in rb.items():
        b, n = c.most_common(1)[0]
        if f not in pages and n >= 3 and n >= 0.6 * sum(c.values()):
            pages[f] = b
    return pages


def _short_code_hits(code: str, offers: list[dict]) -> list[dict]:
    """(2 Dec) A short code the list prints alone: letters («HDS», «ARIA») are found after «مدل» in a name; digits
    («110», «140») as the number of a code («SB-110», «RL-140»). Never alone: the caller keeps the page's maker only."""
    c = code.upper()
    if re.fullmatch(r"[A-Z]{2,5}", c):
        pat = re.compile(r"(?:مدل|model)\s*" + re.escape(c) + r"(?![A-Z0-9\-])", re.I)
    elif re.fullmatch(r"\d{2,4}", c):
        pat = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{1,4}[\-\s]?" + c + r"(?![0-9A-Za-z\-])")
    else:
        return []
    return [o for o in offers if pat.search(str(o.get("name", "")).translate(FA_DIGITS))]


def _page_settle(out: list[dict], by_id: dict, offers: list[dict]) -> None:
    """(2 Dec, حریق نجات) Rows the first pass could not settle, settled with the page's maker:
    1. a short code (HDS, ARIA, 110) found in exactly one product of that maker -> green (a name match to another
       product becomes a choice: «140 — چراغ ریموت» is «ریموت اندیکاتور تسلا مدل RL-140», not «چراغ ریموت تسلا»);
    2. among the choices, the only product of that maker whose name holds every word of the row -> green."""
    pages = _page_brands(out, by_id)
    for r in out:
        maker = str(r.get("brand") or "").strip() or pages.get(r.get("file", ""), "")
        if not maker or r.get("how") in ("memory", "model"):
            continue
        mine = lambda o: _same_brand_text(maker, str(o.get("brand") or "")) or _same_brand_text(maker, o.get("name", ""))
        code = str(r.get("model") or "").strip()
        hits = [o for o in _short_code_hits(code, offers) if mine(o)] if code else []
        if len(hits) == 1:
            o = hits[0]
            cur = r["offers"][0].get("offer_id") if r["offers"] else None
            named = by_id.get(str(cur)) if cur else None
            coded = bool(named) and bool(re.search(r"[A-Za-z]{1,5}[\-\s]?\d|مدل\s*[A-Za-z]", str(named.get("name", ""))))
            # (2 Dec) «SHD» named as «… مدل HSD-617»: the name's product carries ANOTHER code; the code's product wins
            coded = coded and model_key(code) in model_key(str(named.get("name", "")))
            if r["status"] == "green" and cur != o.get("offer_id") and coded and mine(named):
                r.update(status="yellow", how="short_code_vs_name", offers=[_brief(o)],
                         cands=[_brief(o)] + [c for c in r["offers"] if c.get("offer_id") != o.get("offer_id")])
                r["note"] = "؛ ".join(x for x in (r.get("note") or "", f"کد «{code}» در «{o.get('name', '')}» هست؛ بررسی کنید") if x)
            elif cur != o.get("offer_id"):
                # the name found a product with no code of its own («چراغ ریموت تسلا»): the code is surer
                r.update(status="green", how="short_code", offers=[_brief(o)], cands=[])
            continue
        if r["status"] == "green":
            continue
        pool = {str(c.get("offer_id")): by_id.get(str(c.get("offer_id"))) for c in (r["offers"] + r["cands"])}
        rw = {w for w in norm_text(r.get("name") or "").split() if len(w) >= 2 and not re.search(r"\d", w)}
        own = [o for o in pool.values() if o and mine(o)]
        full = [o for o in own if rw and rw <= set(norm_text(o.get("name", "")).split())]
        if len(full) == 1:
            r.update(status="green", how="page_brand", offers=[_brief(full[0])], cands=[])


def _dedupe_rows(rows: list[dict]) -> list[dict]:
    """(2 Dec) Two photos of the same page (taken seconds apart) give every row twice: «100 — تلفن کننده …» and
    «TS -100 — تلفن کننده …» at the same price are one row. A row is dropped when another row has the same name and the
    same price, and the dropped one has no code of its own (or the very same code)."""
    def strong(r: dict) -> bool:
        k = str(r.get("key") or "").split("~")[0]
        return bool(k) and not k.startswith("N") and not weak_key(k)
    seen: dict = {}
    out: list[dict] = []
    for r in rows:
        # the price as digits: «۶.۹۹۰.۰۰۰» and «6990000» are the same price read twice
        sig = (norm_text(r.get("name") or ""), re.sub(r"\D", "", str(r.get("price") or r.get("toman") or "").translate(FA_DIGITS)))
        if not sig[0] or not sig[1]:
            out.append(r)
            continue
        j = seen.get(sig)
        if j is None:
            seen[sig] = len(out)
            out.append(r)
            continue
        kept = out[j]
        if strong(r) and strong(kept) and r.get("key") != kept.get("key"):
            out.append(r)                                # two real models with the same name and price
            continue
        if strong(r) and not strong(kept):
            out[j] = r                                   # keep the row that has the code
    return out


def _brief(o: dict) -> dict:
    return {"offer_id": o.get("offer_id"), "name": o.get("name", ""), "toman": o.get("toman")}


def match(rows: list[dict], offers: list[dict], aliases: dict | None = None, big_pct: float = 20.0,
          use_model: bool = True) -> dict:
    aliases = {str(k): v for k, v in aliases.items()} if isinstance(aliases, dict) else {}   # PHP sends [] when empty
    by_id = {}
    for o in offers:
        o["_wn"] = words_nums(o.get("name", ""))
        o["_hay"] = f"{o.get('name', '')} {o.get('sku', '')}"
        o["_nb"], o["_nn"] = norm_text(o.get("brand") or ""), norm_text(o.get("name", ""))
        by_id[str(o.get("offer_id"))] = o
    out, todo, usd = [], [], 0.0
    _code_from_brand(rows)
    rows = _dedupe_rows(rows)
    _series_brands(rows, offers)
    brands = _name_brands(offers)
    for o in offers:                                     # which of the makers each product carries, once
        o["_mk"] = {m for m in brands["all"] if m == o["_nb"] or _has_words(m, o["_nn"])}   # substring: «ال ام سی» in a name
    all_offers = offers
    for r in rows:
        offers = _same_maker(r, all_offers, brands)
        res = {**r, "status": "new", "how": "", "offers": [], "cands": []}
        k = r["key"].split("~")[0]                       # «S2-200~A1B2C3»: the code, for finding it in the site
        if r["key"] in aliases and str(aliases[r["key"]]) in by_id:
            res.update(status="green", how="memory", offers=[_brief(by_id[str(aliases[r["key"]])])])
        elif not k.startswith("N") and not weak_key(k):
            hits = _by_brand(r, [o for o in offers if contains_model(o["_hay"], k)])
            if len(hits) > 1:
                hits, dup = _settle_hits(r, k, hits)
                if dup:
                    res["note"] = "؛ ".join(x for x in (res.get("note") or "", dup) if x)
                    res["same"] = r.pop("same", [])
            if len(hits) == 1:
                res.update(status="green", how="model", offers=[_brief(hits[0])])
            elif hits:
                res.update(status="yellow", how="model_many", cands=[_brief(o) for o in hits[:8]])
            else:
                near = _one_letter_off(k, offers)
                if len(near) == 1:
                    res.update(status="yellow", how="model_typo", offers=[_brief(near[0][0])])
                    res["note"] = "؛ ".join(x for x in (res.get("note") or "", f"کد سایت «{near[0][1]}» یک حرف با کد لیست فرق دارد؛ بررسی کنید") if x)
        if res["status"] == "new":                       # (6 Dec 2026) the same name, written two ways: sure
            sig = name_sig(r.get("name", ""))
            sigs = [(o, name_sig(o.get("name", ""))) for o in offers] if len(sig) >= 6 else []
            exact = [o for o, s in sigs if s == sig]
            # another product whose name only adds words («اسپری دود تسلا» for «اسپری دود»): not sure, the usual way
            longer = [o for o, s in sigs if s != sig and s.startswith(sig)]
            if len(exact) == 1 and not longer:
                res.update(status="green", how="name_exact", offers=[_brief(exact[0])])
            else:
                eq = _equiv_pick(r, offers)
                if eq is not None:
                    res.update(status="green", how="name_equiv", offers=[_brief(eq)])
        if res["status"] == "new" and _models(r.get("name", "")):
            # (8 Dec 2026, ابزار گلد) no code column, but the name carries a long letter+digit model («GSB 18V-150 C»,
            # «8910-40V»): the product with that model is the row's; a kit («کیت», «دو باتری») only when the row is one.
            rw = set(norm_text(r.get("name", "")).split())
            hits = _by_brand(r, [o for o in offers if _shared_model(r.get("name", ""), o.get("name", ""))
                                 and not (_SET_WORDS & (set(o["_nn"].split()) - rw))])
            if len(hits) == 1:
                res.update(status="green", how="name_model", offers=[_brief(hits[0])])
            elif hits:
                res.update(status="yellow", how="name_model_many", cands=[_brief(o) for o in hits[:8]])
        if res["status"] == "new":
            same = _by_brand(r, [o for o in offers if same_by_name(o.get("name", ""), r.get("name", "")) and not _order_clash(r, o)
                                 and not _model_clash(r.get("name", ""), o.get("name", ""))])
            best = _closest(r, same) if len(same) > 1 else []
            if len(same) == 1 or best:
                res.update(status="green", how="name", offers=[_brief((best or same)[0])])
            elif same:
                one = _by_attrs(r, same)
                how = "name_attr"
                if not one:   # (27 Nov) «زانو مغزی فلزی بست دار» also passes as «زانو فلزی بست دار»: the plainest fit
                    pick = _rule_pick(r, same)
                    one, how = (pick, "name_rule") if len(pick) == 1 else ([], "name_many")
                res.update(status="yellow", how=how,
                           offers=[_brief(one[0])] if one else [], cands=[_brief(o) for o in same[:8]])
            else:
                cands = _cands(r, offers)
                res["cands"] = [_brief(o) for o in cands]
                one = _by_attrs(r, cands)
                if one:
                    res.update(status="yellow", how="attr", offers=[_brief(one[0])])
                elif cands:
                    todo.append((res, cands))
        out.append(res)

    if use_model and llm.has_key() and todo:
        todo = todo[:MAX_MODEL_CALLS]
        with ThreadPoolExecutor(6) as ex:
            for (res, cands), (picked, c) in zip(todo, ex.map(lambda x: _pick(x[0], x[1]), todo)):
                usd += c
                chosen = _narrow(res, _by_brand(res, [cands[j] for j in picked if _same_kind(res, cands[j])]))
                how_one = "model_pick" if len(picked) == 1 else "model_pick_brand"
                if not chosen:
                    chosen = _rule_pick(res, cands)
                    how_one = "rule_pick"
                if len(chosen) == 1:
                    res.update(status="yellow", how=how_one, offers=[_brief(chosen[0])])
                elif chosen:
                    res.update(status="yellow", how="model_pick_many", cands=[_brief(o) for o in chosen])

    offers = all_offers
    _code_digit_settle(out, all_offers)
    _page_settle(out, by_id, all_offers)
    _brand_guard(out, by_id)
    _word_guard(out, by_id, offers)
    _one_offer_one_row(out, by_id)
    _infer_units(out)
    for res in out:
        o = res["offers"][0] if res["offers"] else None
        res["change_pct"] = None
        res["big"] = False
        if o and res.get("toman") and o.get("toman"):
            pct = (res["toman"] - float(o["toman"])) / float(o["toman"]) * 100
            res["change_pct"] = round(pct, 1)
            res["big"] = abs(pct) > big_pct
    _far_price(out, by_id)
    _doubt_far_reading(out)
    for r in out:                                        # «سفارشی», «استعلام»: no price, nothing to decide
        p = str(r.get("price") or "").strip()
        if r["status"] == "yellow" and not r.get("toman") and p and not re.search(r"[\d۰-۹]", p):
            r["cands"] = (r["offers"] + r["cands"])[:5]
            r.update(status="new", how="no_price", offers=[])
    for res in out:                                      # keep the answer small: a sure row needs no choices
        res["cands"] = [] if res["status"] == "green" else res["cands"][:5]
    counts = {s: sum(1 for r in out if r["status"] == s) for s in ("green", "yellow", "new")}
    for o in offers:
        for k in ("_wn", "_hay", "_nb", "_nn", "_mk"):
            o.pop(k, None)
    return {"rows": out, "counts": counts, "usd": round(usd, 4)}


def _one_offer_one_row(out: list[dict], by_id: dict) -> None:
    """(2 Dec) Rows of one code that are different products (S2-200 smoke / heat / multi) all find the site's one
    S2-200. The product goes to the row whose name and price fit it best; the others are new products."""
    by: dict = {}
    for r in out:
        if r["offers"] and r.get("how") != "memory":
            by.setdefault(str(r["offers"][0].get("offer_id")), []).append(r)
    for oid, rs in by.items():
        if len(rs) < 2:
            continue
        o = by_id.get(oid)
        if o is None:
            continue
        if len({str(r.get("key") or "").split("~")[0] for r in rs}) > 1:
            # rows of other codes: a sure (green) row keeps the product, a guess of another row is a new product
            # («MCP-124» guessed as the product «MCP-Revenant» is green on)
            sure = [r for r in rs if r["status"] == "green"]
            if len(sure) != 1:
                continue
            for r in rs:
                if r is not sure[0] and r["status"] != "green":
                    r["cands"] = r["offers"][:1]
                    r["note"] = "؛ ".join(x for x in (r.get("note") or "", f"«{o.get('name', '')}» مال ردیف دیگری است؛ کالای جدید") if x)
                    r.update(status="new", how="taken", offers=[])
            continue
        ow = set(norm_text(o.get("name", "")).split())
        t = float(o.get("toman") or 0)
        def fit(r: dict) -> tuple:
            rw = set(norm_text(r.get("name") or "").split())
            far = abs(math.log(r["toman"] / t)) if t and r.get("toman") else 9e9
            return (-len(rw & ow), far)
        keep = min(rs, key=fit)
        for r in rs:
            if r is keep:
                continue
            r["cands"] = r["offers"][:1]
            r["note"] = "؛ ".join(x for x in (r.get("note") or "", f"هم‌کد با «{o.get('name', '')}» ولی کالای دیگری است؛ کالای جدید") if x)
            r.update(status="new", how="same_code_other", offers=[])
            fam = _code_family(r, by_id.values())
            if len(fam) == 1:
                r.update(status="yellow", how="code_family", offers=[_brief(fam[0])])
                r["note"] = f"کد هم‌خانواده در سایت: «{fam[0].get('name', '')}»؛ بررسی کنید"


def _code_family(row: dict, offers) -> list[dict]:
    """(2 Dec, سنس) «S2-200 — دتکتور مولتی» is the site's «دتکتور مولتی سنس مدل S2-CMD-200»: the same code with the
    kind's letters in the middle. Products whose code is the row's code with one more middle part, of the row's kind."""
    parts = [p for p in re.split(r"[\s\-_/]+", str(row.get("model") or "").upper()) if p]
    if len(parts) < 2 or not _kinds(row.get("name") or ""):
        return []
    out = []
    for o in offers:
        for c in re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}", str(o.get("name", ""))):
            q = c.upper().split("-")
            if len(q) == len(parts) + 1 and q[0] == parts[0] and q[-1] == parts[-1] \
                    and _kinds(row.get("name") or "") & _kinds(o.get("name", "")):
                out.append(o)
                break
    return out


READ_DOUBT_PCT = 50.0


def _doubt_far_reading(out: list[dict]) -> None:
    """(2 Dec, نوین تکنیک) The catalog is the reference, but a READING can be wrong: «10.770.000.000» read as
    «1.077.000.000» (-87%), «2.810.000.000» where the site has 21 million (+1192%). A sure row more than 50% from the
    site's price is applied without a look only when the reading is confirmed: the PDF's own text printed the same
    number, or the older list in the same upload had this code within 25%. Otherwise it waits (not pre-ticked)."""
    for r in out:
        pct = r.get("change_pct")
        if r["status"] != "green" or pct is None or abs(pct) <= READ_DOUBT_PCT or r.get("text_ok"):
            continue
        prev, t = r.get("prev_toman"), r.get("toman")
        if prev and t and 0.8 <= t / prev <= 1.25:
            continue
        hint = ""
        if t and r.get("offers") and r["offers"][0].get("toman"):
            ratio = t / float(r["offers"][0]["toman"])
            if ratio > 6 or ratio < 1 / 6:
                hint = " (شاید یک صفر کم یا زیاد خوانده شده)"
        r["note"] = "؛ ".join(x for x in (r.get("note") or "", f"تغییر {pct:+.0f}٪؛ یک بار با کاتالوگ بررسی کنید{hint}") if x)


FAR_PCT = 50.0      # a guess (not a code match) this far from the catalog's price is another product
FAR_NO_CODE = 100.0


def _far_price(out: list[dict], by_id: dict) -> None:
    """(2 Dec, حریق نجات) The catalog is the price's reference. A row matched by its NAME (not by its code, not by a
    person) whose price is far from the site's is another product: «SB-Revenant آژیر فلاشر ۲۴ ولت» 2,090,000 is not
    «آژیر فلاشر تسلا» at +76%, «RL-Revenant چراغ ریموت» 399,000 is not «چراغ ریموت تسلا» at +136%. It becomes new
    (a draft at the catalog's price), and the old guess stays as a choice."""
    for r in out:
        pct = r.get("change_pct")
        if pct is None or r.get("how") in ("memory", "model", "short_code", "model_typo") or not r["offers"]:
            continue
        o = by_id.get(str(r["offers"][0].get("offer_id")))
        code = str(r.get("key") or "").split("~")[0]
        if code.startswith("N") and len(model_key(r.get("model") or "")) >= 4:
            code = model_key(r.get("model") or "")       # «SB-Revenant»: a code with no digit is still a code
        has_code = bool(code) and not code.startswith("N") and not weak_key(code)
        other_code = has_code and o is not None and not contains_model(o["_hay"], code)
        guess = r["status"] != "green"
        if (other_code and abs(pct) > FAR_PCT) or (not has_code and abs(pct) > (FAR_PCT if guess else FAR_NO_CODE)):
            r["cands"] = (r["offers"] + [c for c in r["cands"] if c.get("offer_id") != r["offers"][0].get("offer_id")])[:5]
            r["note"] = "؛ ".join(x for x in (r.get("note") or "",
                                               f"قیمت کاتالوگ {pct:+.0f}٪ با «{r['offers'][0].get('name', '')}» فرق دارد؛ کالای جدید") if x)
            r.update(status="new", how="far_price", offers=[], change_pct=None, big=False)


def _infer_units(rows: list[dict]) -> None:
    """A file that never says rial or toman: the unit that puts its matched rows nearest to the supplier's current
    prices on the site (by a vote over the file), then every unit-less row of that file gets it."""
    votes: dict[str, list[str]] = {}
    for r in rows:
        if r.get("unit") or not r.get("price") or r.get("status") != "green" or not r.get("offers") \
                or not r["offers"][0].get("toman"):
            continue                                     # only sure matches may vote (a guess must not set the unit)
        cur = float(r["offers"][0]["toman"])
        best, gap = "", 9e9
        for unit in ("toman", "rial", "thousand_toman"):
            t = to_toman(r["price"], unit)
            if t:
                g = abs(math.log(t / cur))
                if g < gap:
                    best, gap = unit, g
        if best and gap < math.log(3):
            votes.setdefault(r.get("file", ""), []).append(best)
    pick = {f: max(set(v), key=v.count) for f, v in votes.items() if v}
    for r in rows:
        u = pick.get(r.get("file", ""))
        if r.get("price") and not re.search(r"[0-9۰-۹]", str(r["price"])):
            # (2 Dec) «سفارشی», «تماس بگیرید»: no price to give a unit to
            r["unit"], r["toman"] = "", None
            if "قیمت ندارد" not in (r.get("note") or ""):
                r["note"] = "؛ ".join(x for x in (r.get("note") or "", f"قیمت ندارد («{r['price']}»)") if x)
            continue
        if r.get("unit") or not u or not r.get("price"):
            continue
        r["unit"], r["toman"] = u, to_toman(r["price"], u)
        r["note"] = "؛ ".join(x for x in ((r.get("note") or "").replace("واحد قیمت معلوم نیست", "").strip("؛ "),
                                          f"واحد ({'تومان' if u == 'toman' else 'ریال' if u == 'rial' else 'هزار تومان'}) از روی قیمت‌های فعلی حدس زده شد") if x)


def unmatched_offers(result_rows: list[dict], offers: list[dict]) -> list[dict]:
    """The supplier's offers no row of the list reached (the site may mark them 'not in the latest list')."""
    seen = {str(o["offer_id"]) for r in result_rows for o in r.get("offers") or []}
    return [_brief(o) for o in offers if str(o.get("offer_id")) not in seen]


def norm(s: str) -> str:
    return norm_text(s)
