"""(3 Dec 2026) Leka power-tool list sent by a pipe-fittings seller (پخش لوله و اتصالات محمد)."""
from pl.spell import fix_names

OFFERS = [{"name": "زانو ۹۰ درجه پلیکا قطر ۴۰ میلی متر"}, {"name": "سه راه دیواری پلیکا"}]


def test_power_tool_words_are_not_corrected():
    rows = [{"model": "AG115-07", "name": "مینی فرز ۷۱۰ وات"},
            {"model": "8101", "name": "کارواش ۱۲۰ بار دینامی ۱۴۰۰ وات"},
            {"model": "", "name": "مینی فرز ۸۵۰ وات"}]
    assert fix_names(rows, OFFERS) == 0
    assert rows[0]["name"] == "مینی فرز ۷۱۰ وات"
    assert "دینامی" in rows[1]["name"]
    assert rows[2]["name"] == "مینی فرز ۸۵۰ وات"


def test_a_coded_row_keeps_its_name_but_known_typos_still_fixed():
    rows = [{"model": "DR13-090", "name": "دریل چکشی ۹۰۰ واتی"},
            {"model": "SD-1", "name": "دتکتکور دودی"}]
    fix_names(rows, OFFERS)
    assert rows[0]["name"] == "دریل چکشی ۹۰۰ واتی"
    assert rows[1]["name"].startswith("دتکتور")
