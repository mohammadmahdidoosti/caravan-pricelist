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
