"""A word misread from a fancy title font is put right before matching.

Catalog pages print a product's name once, big and in a decorative font, beside its table; the vision model then
sometimes drops or swaps one letter (کلاهک -> کلاک, ترمزدار -> ترمودار, کمربند -> کمرند). Such a word is in no shop
product, so the row cannot be matched. A word of the row that is unknown, and is ONE letter short of (or ONE letter
different from) exactly one known word, becomes that word. Known words are the supplier's own product names plus a
short list of trade words. Every change is written in the row's note so a person sees it.
"""
from __future__ import annotations

import re
from collections import Counter

from .text import norm_text

TRADE_WORDS = """
زانو سه راه چهارراه چهار سراه تبدیل بوشن بوش ترمزدار ترمز دار کلاهک کمربند تعمیری رابط انبساطی موفه سوکت پله
چسبی چسب درپوش دریچه بازدید سیفون کفشور لوله اتصالات فاضلابی فاضلاب پلیکا پلی اتیلن پلیمر پی وی سی کوپله
دوسر سر تخت بدون منظوره چند بست قطر خارجی داخلی درجه مادگی نری مهره ماسوره شیر فلکه توپی کشویی گازی
آبیاری فشار قوی ضعیف استخری استیل برنجی برنج گالوانیزه آلومینیوم چدنی چدن مسی فلنج واشر لاستیکی اورینگ
نوار تفلون مغزی رابط کلید پریز کابل سیم جعبه تقسیم قوطی سینی کانال داکت ترانکینگ هواکش ونت مانیفولد
شلنگ شیلنگ پمپ کوپلینگ گیربکس الکتروموتور یاتاقان بلبرینگ تسمه پولی چرخدنده
برد مبدل کدینگ کاناله نمراتور لاتیس سگمنت ریزشی دات فوتوفریم نمایشگر کارتخوان تلفن آیفون ارتباط داخلی شستی احضار
پنل کابین طبقه طبقات عکس فیلم اینچ فریم قاب لولایی اکونومی اقتصادی لمسی شیشه سکوریت خشدار میرور طلایی نقره دودی
کارت اکسپندر رله آژیر فلاشر دتکتور حرارتی دودی ترکیبی مونوکسید اسپری ریموت اندیکاتور زون مرکز کنترل تلفن کننده
جوشکاری جوش کریر وایر تغذیه سیم‌جوش اینورتر رکتیفایر ترانس تیگ میگ مگ آرگون پالس پالسی گوجینگ زیرپودری الکترود انبر
هوابرش برش پلاسما کابل‌جوش تورچ مشعل گاز سلولزی تکفاز سه‌فاز فاز آمپر ولت پرتابل دوبل دبل قفلی دیجیتال آنالوگ
مینی فرز دیمردار آهنگری سنگبری متوسط پولیش دریل چکشی برقی شارژی پیچ گوشتی گیربکسی بتن کن حالته تخریب کیلویی
ویبراتور همزن محوره سنباده لرزان اوربیتال مشتی مربعی مستطیلی اره عمود گرد کاشی نجاری اور کارواش ذغالی دینامی
دیواری کمپرسور بادی بکس منگنه میخکوب بلوور سشوار صنعتی پروفیل اینورتر واقعی وات دسته بلند
"""
# (3 Dec, لکا) a power-tool list from a pipe-fittings seller: «مینی فرز» became «میلی فرز» and «کارواش دینامی»
# became «دیواری»; power-tool words are known words, and a row with a real model code keeps its name as read.
# (2 Dec, نوین تکنیک) «با کریر» (a welder with its wire feeder) became «با کویر» (a desert): welding words are known.
# (2 Dec) «اکسپندر کارت رله و آژیر» became «کارا» (a fire-extinguisher brand): fire-alarm words are known words.

# Misreadings that are not one letter away (a letter dropped from a long word) and are seen again and again.
KNOWN_TYPOS = {"اسپیری": "اسپری", "اسیری": "اسپری", "دکتکتور": "دتکتور", "دکتور": "دتکتور", "دتکتکور": "دتکتور"}
# (26 Nov) «برد» (a board) was «corrected» to «برند» and «وطبقات» stayed one word: elevator words are known words.

_WORD = re.compile(r"^[؀-ۿ]+$")
_CODED = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9][A-Za-z0-9\-_/. ]{2,}$|^[0-9۰-۹]{4,6}$")


def _near(a: str, b: str) -> bool:
    """b is a with one letter added, or with one letter changed (never one letter removed: that is a suffix)."""
    if len(b) == len(a) + 1:
        return any(b[:i] + b[i + 1:] == a for i in range(len(b)))
    if len(b) == len(a):
        diff = sum(x != y for x, y in zip(a, b))
        # a long word may have two letters misread (کمرینگ -> کمربند) when its first two letters agree
        return diff == 1 or (diff == 2 and len(a) >= 6 and a[:2] == b[:2])
    return False


def vocabulary(offers: list[dict]) -> Counter:
    vocab: Counter = Counter()
    for o in offers or []:
        for w in norm_text(o.get("name") or "").split():
            if _WORD.match(w):
                vocab[w] += 1
    for w in TRADE_WORDS.split():
        vocab[w] += 1
    return vocab


def fix_word(w: str, vocab: Counter) -> str | None:
    """The known word an unknown word was misread from, or None."""
    if len(w) < 3 or w in vocab or not _WORD.match(w):
        return None
    cands = [v for v in vocab if len(v) >= 4 and _near(w, v)]
    if not cands:
        return None
    cands.sort(key=lambda v: -vocab[v])
    if len(cands) > 1 and vocab[cands[0]] == vocab[cands[1]]:
        return None                                    # two equally likely words: leave it to a person
    return cands[0]


def fix_names(rows: list[dict], offers: list[dict]) -> int:
    """Put misread words of every row's name right (in place). Returns how many rows changed."""
    vocab = vocabulary(offers)
    changed = 0
    for r in rows:
        name = str(r.get("name") or "")
        # (8 Dec 2026, ابزار گلد) An Excel/CSV cell is typed text, not a picture misread: «کاماک» (a real brand) was
        # «corrected» to «کامان» on 13 rows. Words of a table file are never changed.
        if str(r.get("file") or "").lower().endswith((".xlsx", ".xlsm", ".xls", ".csv")):
            continue
        parts, notes = [], []
        # A code beats a name: a row with a real model code (AG115-07, 5179) is matched by its code, so guessing a
        # word of its name only risks a wrong title on a new product.
        coded = _CODED.match(str(r.get("model") or "").strip()) is not None
        for tok in norm_text(name).split():
            if tok not in vocab and len(tok) >= 4 and tok.startswith("و") and tok[1:] in vocab:
                notes.append(f"{tok}←و {tok[1:]}")             # «وطبقات»: «و» stuck to the next word
                parts.extend(["و", tok[1:]])
                continue
            good = KNOWN_TYPOS.get(tok) or (None if coded else fix_word(tok, vocab))
            if good:
                notes.append(f"{tok}←{good}")
                tok = good
            parts.append(tok)
        if notes:
            r["name_read"] = name
            r["name"] = " ".join(parts)
            r["note"] = "؛ ".join(x for x in (r.get("note") or "", "نام اصلاح شد: " + "، ".join(
                n.split("←")[0] + " → " + n.split("←")[1] for n in notes)) if x)
            changed += 1
    return changed
