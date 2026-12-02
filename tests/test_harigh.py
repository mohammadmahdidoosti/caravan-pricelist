"""(2 Dec 2026) حریق نجات لاله‌زار: rows that had their product on the site but came out with no pick."""
import pl.match as m
from pl.spell import fix_names
from pl.text import row_key

OFFERS = [
    {"offer_id": 1, "name": "دتکتور حسگر دودی نوع فتوالکتریک زیتکس مدل ZI-S815", "sku": "", "toman": 1515000},
    {"offer_id": 2, "name": "دتکتور دودی فتوالکتریک مدل ZI-S 815 برند زیتکس", "sku": "", "toman": 1600000},
    {"offer_id": 3, "name": "دتکتور حرارتی افزایشی مدل ZI-H 715 FIX & ROR برند زیتکس", "sku": "", "toman": 1475000},
    {"offer_id": 4, "name": "دتکتور حرارتی مدل ZI-H 715 برند زیتکس", "sku": "", "toman": 1523000},
    {"offer_id": 5, "name": "کنترل پنل 2 زون متعارف Tesla مدل TCP-2", "sku": "", "toman": 25075000},
    {"offer_id": 6, "name": "کنترل پنل اعلام حریق تسلا مدل TCP 12-18", "sku": "", "toman": 27198000},
    {"offer_id": 7, "name": "کپسول ABC کارا 6 کیلویی", "sku": "", "toman": 900000},
]


def _row(model, name, toman, file="a.jpg"):
    return {"key": row_key(model, name), "model": model, "name": name, "brand": "", "price": str(toman * 10),
            "unit": "rial", "toman": toman, "file": file}


def _go(rows):
    return {r["key"]: r for r in m.match(rows, [dict(o) for o in OFFERS], use_model=False)["rows"]}


def test_spaced_code_and_duplicate_product():
    r = _go([_row("ZI-S 815", "دتکتور دودی فتوالکتریک", 1690000)])["ZIS815"]
    assert r["status"] == "green" and r["offers"][0]["offer_id"] == 2   # nearer current price
    assert "تکراری" in r["note"] and "ZI-S815" in r["note"]


def test_longer_code_does_not_take_the_short_row():
    got = _go([_row("ZI-H 715", "دتکتور حرارتی", 1680000), _row("ZI-H 715 FIX & ROR", "دتکتور حرارتی افزایشی", 1690000)])
    assert got["ZIH715"]["status"] == "green" and got["ZIH715"]["offers"][0]["offer_id"] == 4
    assert got["ZIH715FIXROR"]["status"] == "green" and got["ZIH715FIXROR"]["offers"][0]["offer_id"] == 3


def test_three_letter_code_with_spaced_dash():
    r = _go([_row("TCP - 2", "کنترل پنل Revenant series(ABS) 2 زون", 27800000)])["TCP2"]
    assert r["status"] == "green" and r["offers"][0]["offer_id"] == 5


def test_same_page_photographed_twice():
    rows = [_row("100", "تلفن کننده دوگانه سیمکارتی - خط ثابت", 13500000, "a.jpg"),
            _row("TS -100", "تلفن کننده دوگانه سیمکارتی - خط ثابت", 13500000, "b.jpg")]
    out = m.match(rows, [dict(o) for o in OFFERS], use_model=False)["rows"]
    assert len(out) == 1 and out[0]["key"] == "TS100"


def test_no_price_word_gets_no_unit():
    r = _row("AVX-24", "آژیر فلاشر زنون ۲۴ ولت", 0)
    r.update(price="سفارشی", unit="", toman=None)
    out = _go([r])["AVX24"]
    assert out["unit"] == "" and out["toman"] is None and "قیمت ندارد" in out["note"]


def test_card_is_not_corrected_to_a_brand():
    rows = [{"name": "اکسپندر کارت رله و آژیر"}, {"name": "اسپیری دود"}, {"name": "دکتکتور ترکیبی دود و حرارت"}]
    fix_names(rows, OFFERS)
    assert "کارت" in rows[0]["name"] and "کارا" not in rows[0]["name"]
    assert rows[1]["name"].startswith("اسپری") and rows[2]["name"].startswith("دتکتور")


def test_latin_brand_is_the_persian_brand():
    offers = [{"offer_id": 9, "name": "دتکتور دودی فتوالکتریک مدل ZI-S 820 برند زیتکس", "sku": "", "toman": 1699000,
               "brand": "زیتکس"}]
    r = _row("ZI-S 820", "دتکتور دودی فتوالکتریک", 1990000)
    r["brand"] = "ZITEX"
    out = m.match([r], offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and "برند" not in (out.get("note") or "")


def test_series_takes_its_makers_brand():
    offers = [{"offer_id": 9, "name": "چراغ ریموت تسلا", "sku": "", "toman": 169000, "brand": "تسلا"},
              {"offer_id": 8, "name": "کنترل پنل ۱۰ زون Revenant series(ABS) TCP-10 برند تسلا", "sku": "", "toman": 1, "brand": "تسلا"},
              {"offer_id": 7, "name": "آژیر فلاشر تسلا مدل SB-Revenant series", "sku": "", "toman": 1, "brand": "تسلا"},
              {"offer_id": 6, "name": "دتکتور دودی اپتیکال SENS سنس مدل S6-CSD-200", "sku": "", "toman": 1111000, "brand": "سنس (SENS)"}]
    a = {"key": "NX1", "model": "", "name": "چراغ ریموت", "brand": "Revenant series", "price": "2490000", "unit": "rial",
         "toman": 249000, "file": "a"}
    b = {"key": "NX2", "model": "SD", "name": "دتکتور دودی اپتیکال", "brand": "Revenant series", "price": "16900000",
         "unit": "rial", "toman": 1690000, "file": "a"}
    out = {r["key"]: r for r in m.match([a, b], offers, use_model=False)["rows"]}
    assert "برند کالای پیشنهادی" not in (out["NX1"].get("note") or "")
    assert out["NX2"]["status"] != "green"


def test_dash_number_is_a_longer_code():
    offers = [{"offer_id": 1, "name": "کنترل پنل 8 زون متعارف Tesla مدل TCP-8", "sku": "", "toman": 25682000},
              {"offer_id": 2, "name": "کنترل پنل اعلام حریق تسلا مدل TCP 8-18", "sku": "", "toman": 25402000}]
    out = m.match([_row("TCP - 8", "کنترل پنل 8 زون", 28400000)], offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 1


def test_sku_after_the_name_is_not_a_tail():
    offers = [{"offer_id": 1, "name": "کنترل پنل 2 زون متعارف Tesla مدل TCP-2", "sku": "TS1203", "toman": 25075000},
              {"offer_id": 2, "name": "کنترل پنل اعلام حریق تسلا مدل TCP 2-18", "sku": "", "toman": 24802000}]
    out = m.match([_row("TCP - 2", "کنترل پنل 2 زون", 27800000)], offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 1


def test_zone_code_of_another_maker_and_series_code():
    offers = [{"offer_id": 1, "name": "مرکز کنترل اعلام حریق ۶ زون دزلی مدل DZ-6 Zone (ABS)", "sku": "DZL-DZ6ZONEABS", "toman": 1, "brand": "دزلی"},
              {"offer_id": 2, "name": "مرکز کنترل اعلام حریق ۶ زون آلفا دزلی مدل DZ-6 Zone (Alpha)", "sku": "", "toman": 1, "brand": "دزلی"},
              {"offer_id": 3, "name": "مرکز کنترل ۶ زون سری MC5 مدل 6-Zone برند سنس", "sku": "b7e99ca3c392", "toman": 23700000, "brand": "سنس (SENS)"}]
    out = m.match([_row("6-Zone", "مرکز کنترل ۶ زون سری MC5", 27700000)], offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 3


def test_one_letter_typo_in_site_code_is_suggested():
    offers = [{"offer_id": 1, "name": "مرکز کنترل فلزی سیگما ۲۰ زون مدل SIGMS20 برند آریاک", "sku": "", "toman": 30507000},
              {"offer_id": 2, "name": "مرکز کنترل فلزی سیگما ۲۴ زون مدل SIGMA24 برند آریاک", "sku": "", "toman": 31201000}]
    out = m.match([_row("SIGMA20", "مرکز کنترل سیگما ۲۰ زون بدنه فولادی", 30700000)], offers, use_model=False)["rows"][0]
    assert out["status"] == "yellow" and out["offers"][0]["offer_id"] == 1 and "یک حرف" in out["note"]


def test_short_letter_codes_are_not_typos():
    offers = [{"offer_id": 1, "name": "آژیر فلاشر LED ۲۴ ولت قرمز مدل AVL-24 برند آریاک", "sku": "", "toman": 1455000}]
    out = m.match([_row("AVX-24", "آژیر فلاشر زنون ۲۴ ولت", 1700000)], offers, use_model=False)["rows"][0]
    assert not out["offers"] and out.get("how") != "model_typo"


def _page(rows, offers):
    return {r["name"] + r.get("model", ""): r for r in m.match(rows, offers, use_model=False)["rows"]}


TESLA = [{"offer_id": 20 + i, "name": f"کنترل پنل {z} زون متعارف Tesla مدل TCP-{z}", "sku": "", "toman": 25000000, "brand": "تسلا"}
         for i, z in enumerate((2, 4, 6))] + [
    {"offer_id": 30, "name": "دتکتور حرارتی دما ثابت متعارف تسلا مدل HDS", "sku": "", "toman": 1475000, "brand": "تسلا"},
    {"offer_id": 31, "name": "دتکتور حرارتی ثابت اعلام حریق تسلا", "sku": "", "toman": 1400000, "brand": "تسلا"},
    {"offer_id": 32, "name": "دتکتور حرارتی ثابت ۲۴ ولت دزلی مدل DZ-HD24F", "sku": "", "toman": 1400000, "brand": "دزلی"},
    {"offer_id": 33, "name": "اسپری دود تسلا", "sku": "", "toman": 859000, "brand": "تسلا"},
    {"offer_id": 34, "name": "اسپری دود برند آریاک", "sku": "", "toman": 700000, "brand": "آریاک"},
    {"offer_id": 35, "name": "آژیر فلاشر 24 ولت متعارف مدل SB-110 برند تسلا", "sku": "", "toman": 1187000, "brand": "تسلا"},
    {"offer_id": 36, "name": "آژیر فلاشر 24 ولت (95db) متعارف دزلی مدل DZ-SIF95", "sku": "", "toman": 1100000, "brand": "دزلی"},
]


def _tesla_page(extra):
    rows = [_row(f"TCP - {z}", f"کنترل پنل {z} زون", 27800000, "t.jpg") for z in (2, 4, 6)]
    for model, name, t in extra:
        r = _row(model, name, t, "t.jpg")
        rows.append(r)
    return _page(rows, [dict(o) for o in TESLA])


def test_page_maker_settles_short_letter_code():
    got = _tesla_page([("HDS", "دتکتور حرارتی ثابت", 1680000)])
    r = got["دتکتور حرارتی ثابتHDS"]
    assert r["status"] == "green" and r["offers"][0]["offer_id"] == 30


def test_page_maker_settles_number_code():
    got = _tesla_page([("110", "آژیر فلاشر ۲۴ ولت", 1690000)])
    r = got["آژیر فلاشر ۲۴ ولت110"]
    assert r["status"] == "green" and r["offers"][0]["offer_id"] == 35


def test_page_maker_settles_same_name():
    got = _tesla_page([("", "اسپری دود", 699000)])
    r = got["اسپری دود"]
    assert r["status"] == "green" and r["offers"][0]["offer_id"] == 33


def test_code_head_read_as_brand():
    got = _tesla_page([])
    r = {"key": "110", "model": "110", "name": "آژیر فلاشر ۲۴ ولت", "brand": "SB", "price": "16900000", "unit": "rial",
         "toman": 1690000, "file": "t.jpg"}
    out = m.match([r], [dict(o) for o in TESLA], use_model=False)["rows"][0]
    assert out["model"] == "SB-110" and out["status"] == "green" and out["offers"][0]["offer_id"] == 35


def test_same_row_with_persian_and_latin_digits():
    a = _row("T 12", "اسپری دود", 699000, "a.jpg"); a.update(price="۶.۹۹۰.۰۰۰", toman=None, unit="")
    b = _row("T 12", "اسپری دود", 699000, "b.jpg"); b.update(price="6990000", unit="rial")
    assert len(m.match([a, b], [dict(o) for o in OFFERS], use_model=False)["rows"]) == 1
