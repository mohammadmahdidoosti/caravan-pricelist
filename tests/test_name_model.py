"""(8 Dec 2026, ابزار گلد) A list with no code column: the model inside the name decides; a kit or another model does not pass."""
import unittest

from pl import match


def _o(i, name, toman, brand):
    return {"offer_id": i, "product_id": i, "variation_id": 0, "name": name, "sku": "", "toman": toman, "brand": brand}


def _r(k, name, toman, brand):
    return {"key": k, "brand": brand, "model": "", "name": name, "price": str(toman), "toman": toman, "stock": "yes", "unit": "toman"}


class NameModel(unittest.TestCase):
    def setUp(self):
        self.offers = [
            _o(1, "دریل شارژی بوش GSB 18V-150 C", 202626000, "بوش"),
            _o(2, "دریل شارژی بوش GSB 18V-50", 90000000, "بوش"),
            _o(4, "کیت مینی فرز شارژی رونیکس براشلس 40 ولت مدل 8901-40V دو باتری", 48000000, "رونیکس"),
            _o(5, "مینی فرز شارژی رونیکس براشلس 40 ولت مدل 8901-40V", 58039000, "رونیکس"),
            _o(6, "اره عمود بر بوش گیربکسی شارژی 18 ولت مدل GST 185-LI", 53232000, "بوش"),
        ]

    def run_rows(self, rows):
        return {r["key"]: r for r in match.match(rows, [dict(o) for o in self.offers], use_model=False)["rows"]}

    def test_model_in_name_is_green(self):
        got = self.run_rows([_r("Na", "دریل پیچ گوشتی شارژی مدل GSB 18V-150 C بوش اصلی", 218000000, "بوش (Bosch)")])["Na"]
        self.assertEqual((got["status"], got["offers"][0]["offer_id"]), ("green", 1))

    def test_kit_not_taken_for_bare_tool(self):
        got = self.run_rows([_r("Nc", "مینی فرز شارژی 40 ولت براش لس دیمردار رونیکس مدل 8901-40V", 60000000, "رونیکس (Ronix)")])["Nc"]
        self.assertEqual(got["offers"][0]["offer_id"], 5)

    def test_other_model_is_not_the_product(self):
        got = self.run_rows([_r("Nd", "اره افقی بر شارژی ۱۸ ولت بوش مدل GSA185-LI", 89900000, "بوش (Bosch)")])["Nd"]
        self.assertNotEqual(got["status"], "green")


if __name__ == "__main__":
    unittest.main()


class TableNamesKept(unittest.TestCase):
    def test_csv_row_is_not_spell_fixed(self):
        from pl.spell import fix_names
        rows = [{"name": "فرز سنگ بری 2200 وات کاماک مدل KT13553", "file": "gold.csv", "model": ""}]
        fix_names(rows, [{"name": "سشوار کامان"}, {"name": "دریل کامان"}])
        self.assertIn("کاماک", rows[0]["name"])
