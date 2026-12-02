"""(2 Dec 2026) حریق نجات: one code, several products (Sens S2-200 x4, 8-Zone of Alerti and MC5); a name guess far
from the catalog's price is a new product."""
import pl.match as m
from pl.read import _page_rows, merge
from pl.text import row_key


def _raw(model, name, rial, brand="سنس"):
    return {"model": model, "name": name, "brand": brand, "price": str(rial), "unit": "rial", "list_date": "", "file": "s.jpg"}


S2 = [_raw("S2-200", "دتکتور دودی", 16990000), _raw("S2-200", "دتکتور حرارتی ثابت", 16950000),
      _raw("S2-200", "دتکتور حرارتی افزایشی", 17990000), _raw("S2-200", "دتکتور مولتی", 18990000)]


def test_one_code_four_products_stay_four_rows():
    rows = merge(S2)
    assert len(rows) == 4 and len({r["key"] for r in rows}) == 4
    assert sorted(r["toman"] for r in rows) == [1695000, 1699000, 1799000, 1899000]


def test_same_row_read_twice_is_still_one():
    assert len(merge([_raw("S2-200", "دتکتور دودی", 16990000), _raw("S2-200", "دتکتور دودی", 16990000)])) == 1


def test_keys_stay_the_same_on_every_reading():
    assert [r["key"] for r in merge(S2)] == [r["key"] for r in merge(list(S2))]


def test_two_makers_one_code():
    rows = merge([_raw("8-Zone", "کنترل پانل ۸ زون", 265000000, "الرتی"), _raw("8-Zone", "کنترل پانل ۸ زون", 281000000, "MC5")])
    assert len(rows) == 2


def test_strip_rows_with_one_code_and_other_prices_all_stay():
    assert len(_page_rows([{"rows": S2}], "1")) == 4


OFFERS = [{"offer_id": 1, "name": "دتکتور دودی سنس مدل S2-200", "sku": "", "toman": 1650000, "brand": "سنس"},
          {"offer_id": 2, "name": "آژیر فلاشر تسلا", "sku": "", "toman": 1190000, "brand": "تسلا"},
          {"offer_id": 3, "name": "چراغ ریموت تسلا", "sku": "", "toman": 169000, "brand": "تسلا"}]


def _go(rows):
    return m.match(rows, [dict(o) for o in OFFERS], use_model=False)["rows"]


def test_the_site_product_goes_to_the_row_that_fits_it():
    out = _go(merge(S2))
    green = [r for r in out if r["status"] == "green"]
    assert len(green) == 1 and green[0]["name"] == "دتکتور دودی"
    assert all(r["status"] == "new" and r["how"] == "same_code_other" for r in out if r is not green[0])


def _row(model, name, toman, brand="تسلا"):
    return {"key": row_key(model, name), "model": model, "name": name, "brand": brand, "price": str(toman * 10),
            "unit": "rial", "toman": toman, "file": "t.jpg"}


def test_name_guess_far_from_the_catalog_price_is_new():
    r = _go([_row("SB-Revenant", "آژیر فلاشر تسلا", 2090000)])[0]
    assert r["status"] == "new" and r["how"] == "far_price" and r["cands"][0]["offer_id"] == 2


def test_no_code_needs_double_price_to_be_new():
    r = _go([_row("", "چراغ ریموت تسلا", 199000)])[0]
    assert r["status"] != "new" or r["how"] != "far_price"
    r = _go([_row("", "چراغ ریموت تسلا", 399000)])[0]
    assert r["status"] == "new" and r["how"] == "far_price"


TESLA = [{"offer_id": 10, "name": "دتکتور دود متعارف تسلا مدل SD", "sku": "", "toman": 1515000, "brand": "تسلا"},
         {"offer_id": 11, "name": "دتکتور حرارتی متعارف تسلا مدل HDS", "sku": "", "toman": 1512000, "brand": "تسلا"},
         {"offer_id": 12, "name": "شستی ال ای دی دار قابل ریست کلید دار تسلا", "sku": "", "toman": 1045000, "brand": "تسلا"}]


def _t(rows):
    return {r["name"] + r["model"]: r for r in m.match(rows, [dict(o) for o in TESLA], use_model=False)["rows"]}


def test_short_code_of_the_same_kind_is_green():
    got = _t([_row("HDS", "دتکتور حرارتی ثابت", 1680000), _row("SD", "دتکتور دودی اپتیکال", 1690000)])
    assert got["دتکتور دودی اپتیکالSD"]["status"] == "green"


def test_kind_clash():
    assert m._kind_clash("دتکتور دودی", "دتکتور حرارتی تسلا") and not m._kind_clash("دتکتور مولتی دود و حرارت", "دتکتور ترکیبی")


def test_a_product_a_sure_row_holds_is_not_guessed_for_another():
    got = _t([_row("", "شستی ال ای دی دار قابل ریست کلید دار", 1490000), _row("MCP-124", "شستی ال ای دی دار قابل ریست", 1390000)])
    assert got["شستی ال ای دی دار قابل ریست کلید دار"]["status"] == "green"
    assert got["شستی ال ای دی دار قابل ریستMCP-124"]["status"] == "new"


def test_no_price_is_not_a_question():
    r = m.match([dict(_row("ASL-24", "فلاشر زنون ۲۴ ولت", 0), price="سفارشی", toman=None)],
                [{"offer_id": 20, "name": "فلاشر LED ۲۴ ولت مدل ALL-24", "sku": "", "toman": 936000, "brand": "تسلا"}],
                use_model=False)["rows"][0]
    assert r["status"] in ("new",) and not r["offers"]


def test_a_page_that_lost_rows_is_found():
    from pl.read import lost_rows
    pg = {"rows": [_raw("S2-200", "دتکتور دودی", 16990000), _raw("RSF-90", "آژیر", 16590000)],
          "check": {"rows": [{"model": "S2-200", "price": "16990000"}, {"model": "S2-200", "price": "16950000"},
                             {"model": "S2-200", "price": "18990000"}, {"model": "RSF-90", "price": "16590000"}]}}
    assert lost_rows(pg) == 2
    pg["rows"] += [_raw("S2-200", "x", 16950000), _raw("S2-200", "y", 18990000)]
    assert lost_rows(pg) == 0
    one_miss = {"rows": pg["rows"], "check": {"rows": [{"model": "ZZ-10", "price": "100"}]}}
    assert lost_rows(one_miss) == 0                      # one code alone may be the check's own misreading


def test_an_empty_reading_never_replaces_a_real_one():
    from pl.read import _failed_after
    good = [{"model": "A-1", "price": "1"}] * 10
    assert _failed_after([("m", good), ("m", None)]) and _failed_after([("m", good), ("m", good[:3])])
    assert not _failed_after([("m", good), ("m", good[:8])])


def test_a_maker_in_latin_finds_its_products_in_persian():
    offs = [{"offer_id": 1, "name": "مرکز کنترل ۲۴ زون سری MC5 مدل 24-Zone برند سنس", "sku": "", "toman": 41509000, "brand": "سنس"},
            {"offer_id": 2, "name": "دتکتور دودی اپتیکال SENS سنس مدل S6-CSD-200", "sku": "", "toman": 1500000, "brand": "سنس"},
            {"offer_id": 3, "name": "دتکتور تسلا مدل SD", "sku": "", "toman": 1, "brand": "تسلا"}]
    r = m.match([_row("24-Zone", "مرکز کنترل ۲۴ زون سری MC5", 35500000, "sens")], offs, use_model=False)["rows"][0]
    assert r["status"] == "green" and r["offers"][0]["offer_id"] == 1


def test_a_code_with_the_kind_letters_inside_is_a_suggestion():
    offs = [{"offer_id": 1, "name": "دتکتور دودی نقطه ای مدل S2-200 برند سنس", "sku": "", "toman": 1650000, "brand": "سنس"},
            {"offer_id": 2, "name": "دتکتور مولتی سنس مدل S2-CMD-200", "sku": "", "toman": 1296000, "brand": "سنس"}]
    out = {r["name"]: r for r in m.match(merge(S2), offs, use_model=False)["rows"]}
    assert out["دتکتور دودی"]["status"] == "green" and out["دتکتور دودی"]["offers"][0]["offer_id"] == 1
    assert out["دتکتور مولتی"]["status"] == "yellow" and out["دتکتور مولتی"]["offers"][0]["offer_id"] == 2
    assert out["دتکتور حرارتی ثابت"]["status"] == "new"


def test_one_product_listed_three_times_takes_the_price_on_all():
    offs = [{"offer_id": 1, "name": "اره زنجیری شارژی هیوندای 21 ولت مدل H6062", "sku": "", "toman": 15599000, "brand": "هیوندای"},
            {"offer_id": 2, "name": "مینی اره زنجیری شارژی هیوندای 15 سانتی‌متری مدل H-6062", "sku": "", "toman": 14000000, "brand": "هیوندای"},
            {"offer_id": 3, "name": "مینی اره زنجیری شارژی 21 ولت هیوندای مدل H-6062، 1", "sku": "", "toman": 15000000, "brand": "هیوندای"}]
    r = m.match([_row("H-6062", "مینی اره زنجیری شارژی H-6062 21Volt", 16999000, "")], offs, use_model=False)["rows"][0]
    assert r["status"] == "green" and r["offers"][0]["offer_id"] == 1 and sorted(r["same"]) == [2, 3]


def test_out_of_stock_written_in_the_name():
    r = merge([_raw("HG-2208", "ژنراتور اینورتر HG-2208 2.2Kw (ناموجود)", 1259990000, "هیوندای")])[0]
    assert r["stock"] == "no" and "ناموجود" not in r["name"]


def test_a_far_reading_waits_unless_confirmed():
    offs = [{"offer_id": 1, "name": "دستگاه جوش زیرپودری صبا مدل POWER-SUB-INV 12.53", "sku": "", "toman": 825002000, "brand": "صبا"}]
    row = _row("POWER-SUB-INV 12.53", "جوش زیرپودری", 107700000, "صبا")
    r = m.match([dict(row)], [dict(o) for o in offs], use_model=False)["rows"][0]
    assert r["status"] == "green" and "بررسی کنید" in r["note"] and "صفر" in r["note"]
    r = m.match([dict(row, text_ok=True)], [dict(o) for o in offs], use_model=False)["rows"][0]
    assert "بررسی کنید" not in (r.get("note") or "")
    r = m.match([dict(row, prev_toman=100000000)], [dict(o) for o in offs], use_model=False)["rows"][0]
    assert "بررسی کنید" not in (r.get("note") or "")


def test_rtl_text_layer_code_and_dot_prices():
    from pl.read import _tokens, _prices_in
    assert _tokens("SMART-MIG-200 S") <= _tokens("15 MAG/MIG تکفاز S -200MIG-SMART 1.156.000.000")
    assert _tokens("R-INV-250 V") - _tokens("648.000.000 R-INV-250 CELL/AR")
    assert _prices_in("جوش 1250 آمپر 12.53 SERIES INV-SUB-POWER 10.770.000.000") == [10770000000]
    assert _prices_in("قیمت 1,250,000 و 12.53") == [1250000]


def test_a_pink_page_or_nothing_is_not_a_photo_but_a_thin_tool_is():
    from PIL import Image, ImageDraw
    from pl.photo import photo_ok
    a = Image.new("RGB", (400, 400), (255, 255, 255))
    d = ImageDraw.Draw(a)
    d.rectangle((50, 50, 350, 350), fill=(250, 215, 220))
    d.ellipse((120, 120, 280, 280), fill=(255, 255, 255))
    b = Image.new("RGB", (400, 400), (255, 255, 255))
    ImageDraw.Draw(b).line((50, 200, 350, 200), fill=(120, 120, 120), width=6)   # a screwdriver is a real photo
    c = Image.new("RGB", (400, 400), (255, 255, 255))
    assert not photo_ok(a) and photo_ok(b) and not photo_ok(c)


def test_a_pale_tinted_page_gets_no_cut_out_but_white_and_strong_pages_do():
    from PIL import Image, ImageDraw
    from pl.photo import pale_page
    def page(bg):
        im = Image.new("RGB", (400, 400), bg)
        ImageDraw.Draw(im).rectangle((150, 150, 250, 250), fill=(90, 90, 90))
        return im
    box = [0.2, 0.2, 0.8, 0.8]
    assert pale_page(page((245, 215, 225)), box)          # pink catalog page (ابزار رسا)
    assert pale_page(page((240, 230, 200)), box)          # cream page
    assert not pale_page(page((255, 255, 255)), box)      # white page
    assert not pale_page(page((90, 60, 160)), box)        # strong purple page: cut as before
    assert not pale_page(page((225, 225, 225)), box)      # light grey page


def test_a_product_left_on_the_catalogs_grey_tile_is_no_photo_but_a_clean_cut_is():
    from PIL import Image, ImageDraw
    from pl.photo import on_tile
    tile = Image.new("RGB", (400, 400), (255, 255, 255))
    d = ImageDraw.Draw(tile)
    d.rectangle((60, 60, 340, 340), fill=(170, 180, 195))      # the catalog's grey-blue square (نوین تکنیک)
    d.rectangle((120, 110, 280, 300), fill=(60, 70, 90))       # the welder on it
    assert on_tile(tile)
    clean = Image.new("RGB", (400, 400), (255, 255, 255))
    d = ImageDraw.Draw(clean)
    d.rectangle((120, 110, 280, 300), fill=(60, 70, 90))       # a box-shaped product, cut clean
    d.ellipse((100, 280, 140, 320), fill=(20, 20, 20))
    d.ellipse((260, 280, 300, 320), fill=(20, 20, 20))
    assert not on_tile(clean)
    thin = Image.new("RGB", (400, 400), (255, 255, 255))
    ImageDraw.Draw(thin).line((50, 350, 350, 50), fill=(40, 40, 40), width=8)   # a screwdriver
    assert not on_tile(thin)


def test_web_photos_on_white_are_preferred_over_a_makers_grey_square():
    from PIL import Image, ImageDraw
    from pl.websearch import white_bg, prefer_white
    grey = Image.new("RGB", (300, 300), (150, 152, 160))
    ImageDraw.Draw(grey).rectangle((80, 80, 220, 220), fill=(40, 90, 160))
    white = Image.new("RGB", (300, 300), (255, 255, 255))
    ImageDraw.Draw(white).rectangle((80, 80, 220, 220), fill=(40, 90, 160))
    assert white_bg(white) and not white_bg(grey)
    assert prefer_white([({"u": 1}, grey), ({"u": 2}, white)]) == [({"u": 2}, white)]
    assert prefer_white([({"u": 1}, grey)]) == [({"u": 1}, grey)]      # nothing white: keep what there is


def test_a_makers_grey_studio_backdrop_turns_white_but_the_product_stays():
    from PIL import Image, ImageDraw
    from pl.photo import whiten_backdrop
    im = Image.new("RGB", (300, 300), (150, 152, 160))
    d = ImageDraw.Draw(im)
    d.rectangle((90, 90, 210, 210), fill=(40, 90, 160))          # the welder
    d.rectangle((120, 120, 180, 180), fill=(150, 152, 160))      # a grey panel inside it, not touching the edge
    out = whiten_backdrop(im)
    assert out.getpixel((5, 5)) == (255, 255, 255) and out.getpixel((295, 150)) == (255, 255, 255)
    assert out.getpixel((100, 100)) == (40, 90, 160)
    assert out.getpixel((150, 150)) == (150, 152, 160)          # inside the product: kept
    busy = Image.new("RGB", (300, 300), (255, 255, 255))
    ImageDraw.Draw(busy).rectangle((0, 0, 150, 300), fill=(200, 30, 30))   # edge not one colour: untouched
    assert whiten_backdrop(busy).getpixel((10, 10)) == (200, 30, 30)
