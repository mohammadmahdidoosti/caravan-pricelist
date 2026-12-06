"""(6 Dec 2026, فروشگاه امینی / نیوپایپ) A catalog name and the site's name of the same product are one."""
from pl import match
from pl.text import name_sig


def test_sig_ignores_inch_marks_size_word_brackets_brand():
    a = 'تبدیل روپیچ توپیچ روپیچ 3/4" * توپیچ 1/2" (طرح B)'
    b = 'تبدیل روپیچ توپیچ سایز روپیچ 3/4″ * توپیچ 1/2″ برند نیوپایپ'
    assert name_sig(a) == name_sig(b)


def test_sig_keeps_size_order_and_kind():
    a = 'تبدیل روپیچ توپیچ روپیچ 1" * توپیچ 1 1/4"'
    assert name_sig(a) != name_sig('تبدیل روپیچ توپیچ سایز روپیچ 1 1/4″ * توپیچ 1″ برند نیوپایپ')
    assert name_sig('بوشن تبدیل پرسی اندازه 16*20') != name_sig('بوشن تبدیل کوپلی سایز 16 * 20 برند نیوپایپ')


def test_exact_name_is_green():
    offers = [{"offer_id": 1, "name": 'تبدیل روپیچ توپیچ سایز روپیچ 3/4″ * توپیچ 1/2″ برند نیوپایپ', "brand": "نیوپایپ", "toman": 600000},
              {"offer_id": 2, "name": 'تبدیل روپیچ توپیچ سایز روپیچ 1″ * توپیچ 3/4″ برند نیوپایپ', "brand": "نیوپایپ", "toman": 700000}]
    rows = [{"key": "N1", "model": "", "name": 'تبدیل روپیچ توپیچ روپیچ 3/4" * توپیچ 1/2"', "price": "5,599,440", "toman": 559944}]
    out = match.match(rows, offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 1


def _o(i, name, brand="نیوپایپ"):
    return {"offer_id": i, "name": name, "brand": brand, "toman": 50000}


def _r(name):
    return [{"key": "N" + str(abs(hash(name)))[:8], "model": "", "name": name, "price": "349,470", "toman": 34947}]


def test_equiv_other_unit_colour_and_extra_words():
    offers = [_o(1, "درپوش رزوه دار پایه بلند آبی 25mm(3/4) آذین و نیوپایپ"),
              _o(2, "درپوش رزوه دار پایه بلند قرمز 25mm(3/4) آذین و نیوپایپ"),
              _o(3, "درپوش رزوه دار پایه بلند آبی 20mm(1/2) آذین و نیوپایپ")]
    out = match.match(_r("درپوش پایه بلند پلاستیکی آبی 3/4"), offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 1


def test_equiv_never_press_for_coupling_nor_swapped_inches():
    offers = [_o(1, "رابط روپیچ پرسی سایز 20 * 1/2″ برند نیوپایپ")]
    assert match.match(_r('رابط روپیچ کوپلی 20*1/2"'), offers, use_model=False)["rows"][0]["status"] != "green"
    offers = [_o(2, "تبدیل روپیچ توپیچ سایز روپیچ 1 1/4″ * توپیچ 1″ برند نیوپایپ")]
    assert match.match(_r('تبدیل روپیچ توپیچ روپیچ 1" * توپیچ 1 1/4"'), offers, use_model=False)["rows"][0]["status"] != "green"


def test_equiv_swapped_mm_and_inch_is_same():
    offers = [_o(1, "رابط رو پیچ کوپلی 1×32 نیوپایپ"), _o(2, "رابط رو پیچ کوپلی 3/4×25 نیوپایپ")]
    out = match.match(_r('رابط روپیچ کوپلی 32*1"'), offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 1


def test_gitikala_list_is_newpipe_site():
    offers = [dict(_o(1, "زانو ۹۰ درجه روپیچ کوپلی سایز 25 * 1″ برند نیوپایپ"), toman=1100000)]
    rows = [{"key": "855211326", "model": "855211326", "name": 'زانو ۹۰ درجه کوپلی ۲۵*۱ "', "brand": "GitiKala",
             "price": "9,642,820", "toman": 964282}]
    out = match.match(rows, offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 1


def test_code_digit_is_outlet_count():
    name = "نیوکلکتور کوپلی همراه با شیر تنظیم (دسته آبی و قرمز)"
    offers = [dict(_o(i, f'نیوکلکتور کوپلی همراه با شیر تنظیم (دسته آبی و قرمز) سایز (1" * 16) {i}b برند نیوپایپ'), toman=1200000 * i)
              for i in range(2, 9)]
    offers.append(dict(_o(99, 'نیوکلکتور کوپلی همراه با شیر تنظیم سایز (1" * 16) 4b برند نیوپایپ'), toman=30000000))
    rows = [{"key": f"85531230{d}", "model": f"85531230{d}", "name": name, "brand": "GitiKala",
             "price": str(12000000 * d), "toman": 1200000 * d} for d in (4, 5, 6)]
    out = match.match(rows, offers, use_model=False)["rows"]
    assert [(r["status"], r["offers"][0]["offer_id"] if r["offers"] else None) for r in out] == [("green", 4), ("green", 5), ("green", 6)]


def test_spellings_and_price_breaks_joint_tie():
    offers = [dict(_o(1, "زانو ۴۵ درجه پلی پروپیلن تک لایه سایز ۲۰ میلی متر برند آذین لوله", "آذین لوله"), toman=30000)]
    rows = [{"key": "807231020", "model": "807231020", "name": "زانویی 45 درجه 20", "brand": "گیتاکالا", "price": "300000", "toman": 30000}]
    assert match.match(rows, offers, use_model=False)["rows"][0]["status"] == "green"
    offers = [dict(_o(1, "سه راهی توپیچ پرسی سایز 16 * 1/2″ * 16 برند نیوپایپ"), toman=1200000),
              dict(_o(2, "سه راهی توپیچ کوپلی سایز 16 * 1/2″ * 16 برند نیوپایپ"), toman=450000)]
    rows = [{"key": "855163602", "model": "855163602", "name": 'سه راهی توپیچ ۱۶*۱/۲"*۱۶', "brand": "GitiKala", "price": "12143340", "toman": 1214334}]
    out = match.match(rows, offers, use_model=False)["rows"][0]
    assert out["status"] == "green" and out["offers"][0]["offer_id"] == 1
