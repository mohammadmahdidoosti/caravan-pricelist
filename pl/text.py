"""Small text helpers: Persian digits and letters, prices, model codes (copied from product-crawler, 23 Nov 2026)."""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
import unicodedata

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CHARS = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "‌": " ", "‏": "", "‎": "", "ـ": ""})
_DIACRITICS = re.compile(r"[ً-ٰٟ]")

GENERIC_WORDS = {"مدل", "برند", "سری", "با", "و", "به", "همراه", "عدد", "هرکدام", "سایز", "اینچ", "میلیمتر", "قیمت",
                 "خرید", "دستگاه", "کیت", "ست", "جدید", "حرفه ای", "صنعتی", "پرتابل", "نوع", "از"}


@lru_cache(maxsize=300000)
def norm_text(s: object) -> str:
    """Lowercase, one form of Persian letters and digits, no punctuation, single spaces."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).translate(FA_DIGITS).translate(_CHARS)
    s = _DIACRITICS.sub("", s).lower()
    s = re.sub(r"[\"'«»“”()\[\]{}،,؛;:|]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=300000)
def name_sig(s: object) -> str:
    """(6 Dec 2026, فروشگاه امینی / نیوپایپ) The same product written two ways: the catalog's
    «تبدیل روپیچ توپیچ روپیچ 3/4" * توپیچ 1/2" (طرح B)» is the site's «تبدیل روپیچ توپیچ سایز روپیچ 3/4″ * توپیچ 1/2″
    برند نیوپایپ». Inch marks (″ " “ ”), «سایز»/«اندازه», a note in brackets and the «برند …» tail do not count;
    the words and the sizes, in their order, must be the same."""
    t = str(s or "").translate(FA_DIGITS).translate(_CHARS)
    t = re.sub(r"[″“”„‟″]|′′|''", '"', t).replace("×", "*")
    t = re.sub(r"\(([^)]*)\)", lambda m: f" {m.group(1)} " if re.search(r"\d", m.group(1)) else " ", t)   # «25mm(3/4)» keeps its size
    t = re.sub(r"\s+برند\s.*$", " ", t)
    t = re.sub(r"(?<!\S)(?:سایز|اندازه)(?!\S)", " ", t)
    t = _DIACRITICS.sub("", t).lower()
    return re.sub(r"[\s\"'\-–_.,:،]+", "", t)


def model_key(s) -> str:
    """'VR2402-BCK', 'vr 2402 bck' and 'VR2402BCK' are one model."""
    return re.sub(r"[^A-Z0-9]", "", str(s or "").translate(FA_DIGITS).upper())


def name_key(name: str) -> str:
    """'N' + a short hash of the normalized name, for a row with no model code."""
    n = norm_text(name)
    return ("N" + hashlib.sha1(n.encode()).hexdigest()[:10].upper()) if len(n) >= 4 else ""


def row_key(model: str, name: str) -> str:
    k = model_key(model)
    if len(k) >= 3 and re.search(r"\d", k):
        return k
    return name_key(name)


def code_tail(text: str, key: str) -> str:
    """(2 Dec) The Latin words printed right after the code in a name («ZI-H 715 FIX & ROR» -> «FIXROR»): a longer model
    of the same family. '' when the code is followed by Persian text or nothing."""
    t = str(text or "").translate(FA_DIGITS).upper()
    pat = r"(?<![A-Z0-9])" + r"[\s\-_/.&+]{0,3}".join(map(re.escape, key)) + r"(?![0-9])((?:[\s\-_/.&+]{0,3}(?:[A-Z]{1,4}\d*|\d+[A-Z]+)|-\d+)*)"
    m = re.search(pat, t)
    return re.sub(r"[^A-Z0-9]", "", m.group(1)) if m else ""


def code_head(text: str, key: str) -> str:
    """(2 Dec) Latin letters joined to the code in front by a dash: «DZ-6 Zone» holds «6-Zone» as part of a longer
    model «DZ-6ZONE». '' when the code stands alone."""
    t = str(text or "").translate(FA_DIGITS).upper()
    pat = r"(?:(?<![A-Z0-9])([A-Z]{1,5})[\-_/.])?(?<![A-Z0-9])" + r"[\s\-_/.&+]{0,3}".join(map(re.escape, key)) + r"(?![0-9])"
    m = re.search(pat, t)
    return (m.group(1) or "") if m else ""


def weak_key(key: str) -> bool:
    """A code of digits only or of 4 characters or fewer is also a size: it alone never makes a match.
    (2 Dec) Three letters and a digit («TCP - 2», «ZXS1») are a model, not a size: not weak."""
    if re.fullmatch(r"[A-Z]{3,}\d{1,2}", key or ""):
        return False
    return key.isdigit() or len(key) <= 4


def contains_model(text: str, key: str) -> bool:
    """The model code inside a name/SKU, its parts maybe split by a space or dash; 'VR2010' is not in 'VR20105'."""
    if len(key) < 3 or not re.search(r"\d", key):
        return False
    t = str(text or "").translate(FA_DIGITS).upper()
    # (2 Dec) «ZI-H 715 FIX & ROR»: up to three separators («  & ») between the parts of a code
    pat = r"(?<![A-Z0-9])" + r"[\s\-_/.&+]{0,3}".join(map(re.escape, key)) + r"(?![0-9])"
    return re.search(pat, t) is not None


_FRAC = re.compile(r"(?<![\d.])(?:(\d+)\s+)?(\d+)\s*/\s*(\d+)(?![\d.])")


COUNT_WORDS = {"یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "تک", "دوبل"}


@lru_cache(maxsize=300000)
def words_nums(text: str) -> tuple[frozenset, frozenset]:
    """Words and numbers of a name (cached: a big supplier's 3800 names are compared with every row)."""
    w, n = _words_nums(text)
    return frozenset(w), frozenset(n)


def _words_nums(text: str) -> tuple[set, set]:
    t = norm_text(text)
    # right-to-left typing turns «سایز 1 1/4» into «سایز 1/4 1»
    t = re.sub(r"(سایز|سايز)\s+(\d+\s*/\s*\d+)\s+(\d+)(?![\d./])(?!\s*(?:متر|میل|cm|mm))", lambda m: f"{m.group(1)} {m.group(3)} {m.group(2)}", t)
    # (26 Nov) a glued size «سایز 11/4» / «21/2» is «1 1/4» / «2 1/2» (no hose is eleven quarters of an inch)
    t = re.sub(r"(سایز|سايز)\s*([1-9])(1/[248]|3/[48]|[57]/8)(?![\d/])", r"\1 \2 \3", t)
    # (26 Nov) Hydraparts hoses: «1 1/4» and «1/4» are two sizes; a fraction is one number («1-1/4», «1/4»), not 1 and 4
    fracs = {(f"{m.group(1)}-" if m.group(1) else "") + f"{m.group(2)}/{m.group(3)}" for m in _FRAC.finditer(t)}
    t = _FRAC.sub(" ", t)
    # «طول 15-7 متر» is one length class, not 15 and 7 (a code like R2-3 keeps its letters and is left alone)
    ranges = {f"{m.group(1)}-{m.group(2)}" for m in re.finditer(r"(?<![\w.\-])(\d+)\s*-\s*(\d+)(?![\w.\-])", t)}
    t = re.sub(r"(?<![\w.\-])(\d+)\s*-\s*(\d+)(?![\w.\-])", " ", t)
    t = t.replace("/", " / ").replace("*", " * ").replace("×", " × ")
    nums = set(re.findall(r"\d+(?:\.\d+)?", t)) | fracs | ranges
    words = {w for w in t.split() if not re.search(r"\d", w) and len(w) > 1 and w not in GENERIC_WORDS}
    return words, nums


def same_by_name(product_name: str, list_name: str) -> bool:
    """Every number of the row is in the product's name, and most words of each are in the other."""
    lw, ln = words_nums(list_name)
    pw, pn = words_nums(product_name)
    # (26 Nov) «ورق 0.7» is read as «ورق 7» from small print: a «0.x» of the product also answers a row's «x»
    pn = pn | {n[2:] for n in pn if n.startswith("0.")}
    if not lw or not pw or not ln <= pn:
        return False
    # (26 Nov) «یک لاسیم» is not «دو لاسیم»: number words written in both names must be the same
    rc, pc = lw & COUNT_WORDS, pw & COUNT_WORDS
    if rc and pc and rc != pc:
        return False
    return len(lw & pw) >= 0.8 * len(lw) and len(lw & pw) >= 0.6 * len(pw)


def to_toman(price, unit: str) -> int | None:
    """'۴۸/۰۰۰/۰۰۰' rial -> 4800000 toman; None when unreadable or out of a sane range."""
    if isinstance(price, float):
        price = int(price) if price == price else None
    txt = str(price or "").translate(FA_DIGITS).replace("٫", ".").strip()
    txt = re.sub(r"^(\d+)\.0+$", r"\1", txt)
    if unit in ("thousand_toman", "thousand_rial") and re.fullmatch(r"\d+\.\d{1,2}", txt):
        v = float(txt) * 1000
    else:
        raw = re.sub(r"\D", "", txt)
        if not raw:
            return None
        v = int(raw) * (1000 if unit in ("thousand_toman", "thousand_rial") else 1)
    v = int(v)
    if unit in ("rial", "thousand_rial"):
        v //= 10
    return v if 1_000 <= v <= 20_000_000_000 else None


MONTHS = {m: i for i, m in enumerate(["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان",
                                      "آذر", "دی", "بهمن", "اسفند"], 1)}


def list_date_rank(s: str) -> int:
    """'آبان ۱۴۰۵' / '1405/08/13' -> 140508; 0 when unknown."""
    s = str(s or "").translate(FA_DIGITS)
    g = re.search(r"(1[34]\d\d)/(\d{1,2})", s)
    if g:
        return int(g.group(1)) * 100 + int(g.group(2))
    y = re.search(r"1[34]\d\d", s)
    m = next((v for k, v in MONTHS.items() if k in s), 0)
    return int(y.group(0)) * 100 + m if y else 0


def page_nums(text: str) -> set[int]:
    """Every number of four digits or more printed in a text ('۶۳۰,۰۰۰,۰۰۰', '63.000.000', '48/000/000')."""
    t = str(text or "").translate(FA_DIGITS).replace("٬", ",").replace("٫", ".")
    out = set()
    for g in re.findall(r"\d{1,3}(?:[,./]\d{3})+|\d+", t):
        v = re.sub(r"\D", "", g)
        if len(v) >= 4:
            out.add(int(v))
    return out
