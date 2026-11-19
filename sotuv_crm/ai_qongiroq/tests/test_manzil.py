"""Manzil: viloyatni tanish, qismlarni tartiblash, yetishmaganini aytish (frappe'siz — oddiy unittest)."""

import unittest

from sotuv_crm.ai_qongiroq import manzil


class TestViloyat(unittest.TestCase):
	def test_toshkent_alone_is_city(self):
		self.assertEqual(manzil.viloyat_top("Toshkent"), "Toshkent shahri")
		self.assertEqual(manzil.viloyat_top("г. Ташкент"), "Toshkent shahri")

	def test_toshkent_region_needs_region_word(self):
		self.assertEqual(manzil.viloyat_top("Toshkent viloyati"), "Toshkent viloyati")
		self.assertEqual(manzil.viloyat_top("Ташкентская область"), "Toshkent viloyati")

	def test_spelling_variants(self):
		for text in ("Samarqand", "samarkand", "Самарканд"):
			self.assertEqual(manzil.viloyat_top(text), "Samarqand viloyati", text)
		for text in ("Farg'ona", "Fargona", "Фергана", "Farg‘ona vil."):
			self.assertEqual(manzil.viloyat_top(text), "Farg‘ona viloyati", text)
		self.assertEqual(manzil.viloyat_top("Каракалпакстан"), "Qoraqalpog‘iston Respublikasi")

	def test_unknown_region(self):
		self.assertIsNone(manzil.viloyat_top("Moskva"))
		self.assertIsNone(manzil.viloyat_top(""))
		self.assertIsNone(manzil.viloyat_top(None))


class TestTekshir(unittest.TestCase):
	def test_empty_lists_required_parts_with_questions(self):
		res = manzil.tekshir({})
		self.assertFalse(res["ok"])
		self.assertEqual(res["yetishmaydi"], ["viloyat", "tuman", "kocha_uy"])
		self.assertEqual(len(res["savollar"]), 3)

	def test_full_city_address_is_ordered_with_suffixes(self):
		res = manzil.tekshir({"viloyat": "Toshkent", "tuman": "Chilonzor tumani", "mahalla": "Bunyodkor",
		                      "kocha": "Qatortol", "uy": "12", "xonadon": "45", "moljal": "Korzinka yonida"})
		self.assertTrue(res["ok"])
		self.assertEqual(
			res["toliq"],
			"Toshkent shahri, Chilonzor tumani, Bunyodkor mahallasi, Qatortol ko‘chasi, 12-uy, 45-xonadon (mo‘ljal: Korzinka yonida)",
		)
		self.assertTrue(res["xarita"].startswith("https://yandex.uz/maps/?text="))
		self.assertEqual(res["qismlar"]["viloyat"], "Toshkent shahri")

	def test_suffixes_not_doubled(self):
		res = manzil.tekshir({"viloyat": "Samarqand viloyati", "tuman": "Urgut tumani", "mahalla": "Navbahor MFY",
		                      "kocha": "Amir Temur ko'chasi", "uy": "7-uy"})
		self.assertEqual(res["toliq"], "Samarqand viloyati, Urgut tumani, Navbahor MFY, Amir Temur ko'chasi, 7-uy")

	def test_landmark_replaces_street_and_house(self):
		res = manzil.tekshir({"viloyat": "Buxoro", "tuman": "G'ijduvon tumani", "moljal": "eski bozor orqasida"})
		self.assertTrue(res["ok"])
		self.assertEqual(res["yetishmaydi"], [])

	def test_street_without_house_asks_for_house(self):
		res = manzil.tekshir({"viloyat": "Andijon", "tuman": "Asaka", "kocha": "Navoiy"})
		self.assertFalse(res["ok"])
		self.assertEqual(res["yetishmaydi"], ["uy"])

	def test_unknown_region_is_reported(self):
		res = manzil.tekshir({"viloyat": "Moskva", "tuman": "Arbat", "kocha": "Tverskaya", "uy": "1"})
		self.assertFalse(res["ok"])
		self.assertEqual(res["yetishmaydi"], ["viloyat"])
		self.assertIn("tanilmadi", res["savollar"][0])

	def test_blank_values_are_ignored(self):
		res = manzil.tekshir({"viloyat": "  ", "tuman": None, "kocha": "Navoiy", "uy": " 3 "})
		self.assertEqual(res["yetishmaydi"], ["viloyat", "tuman"])
		self.assertEqual(res["qismlar"]["uy"], "3-uy")


if __name__ == "__main__":
	unittest.main()
