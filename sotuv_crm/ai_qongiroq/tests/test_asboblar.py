"""Asboblar: AI qo'ng'iroq paytida chaqiradigan funksiyalar — server tekshiradi, hujjatga yozadi."""

import unittest

from sotuv_crm.ai_qongiroq.asboblar import Asboblar

KATALOG = [
	{"kod": "PB-1", "nom": "Panda Books to‘plami", "narx": 189000, "holat": "bor"},
	{"kod": "RUCHKA", "nom": "O'qiydigan ruchka", "narx": 99000, "holat": "tugagan"},
]


class FakeStore:
	def __init__(self):
		self.fields = {}

	def set(self, **fields):
		self.fields.update(fields)


def make(state=None):
	store = FakeStore()
	return Asboblar(store, KATALOG, state or {}, bugun="2026-11-20"), store


class TestKatalog(unittest.TestCase):
	def test_finds_by_partial_name_ignoring_apostrophes(self):
		a, _ = make()
		res = a.run("katalogdan_qidirish", {"soz": "oqiydigan Ruchka"})
		self.assertEqual([i["kod"] for i in res["topildi"]], ["RUCHKA"])
		self.assertEqual(res["topildi"][0]["holat"], "tugagan")

	def test_not_found(self):
		a, _ = make()
		res = a.run("katalogdan_qidirish", {"soz": "velosiped"})
		self.assertEqual(res["topildi"], [])
		self.assertIn("Menejerimiz", res["xabar"])


class TestManzil(unittest.TestCase):
	def test_partial_address_saved_and_question_returned(self):
		a, store = make()
		res = a.run("manzilni_saqlash", {"viloyat": "Toshkent", "tuman": "Yunusobod tumani", "mahalla": None,
		                                 "kocha": None, "uy": None, "xonadon": None, "moljal": None})
		self.assertFalse(res["ok"])
		self.assertEqual(res["yetishmaydi"], ["kocha_uy"])
		self.assertEqual((store.fields["viloyat"], store.fields["manzil_tasdiqlandi"]), ("Toshkent shahri", 0))

	def test_later_call_keeps_earlier_parts(self):
		a, store = make()
		a.run("manzilni_saqlash", {"viloyat": "Toshkent", "tuman": "Yunusobod tumani"})
		res = a.run("manzilni_saqlash", {"viloyat": None, "kocha": "Amir Temur", "uy": "5"})
		self.assertTrue(res["ok"])
		self.assertEqual(res["toliq"], "Toshkent shahri, Yunusobod tumani, Amir Temur ko‘chasi, 5-uy")
		self.assertEqual(store.fields["toliq_manzil"], res["toliq"])
		self.assertTrue(store.fields["xarita"].startswith("https://yandex.uz/maps/"))

	def test_denied_part_is_removed(self):
		# AIQ-2026-00170: «Ulug'bek MFY ham demadim» — rad etilgan qism manzildan o'chirilsin, qolganlari qolsin
		a, store = make()
		a.run("manzilni_saqlash", {"viloyat": "Toshkent", "tuman": "Yunusobod tumani", "mahalla": "Ulug'bek MFY",
		                           "kocha": "Tinchlik", "uy": "87"})
		res = a.run("manzilni_saqlash", {"kocha": "Murtinur", "olib_tashlash": ["mahalla"]})
		self.assertEqual(res["toliq"], "Toshkent shahri, Yunusobod tumani, Murtinur ko‘chasi, 87-uy")
		self.assertIsNone(store.fields["mahalla"])

	def test_confirm_needs_complete_address(self):
		a, store = make()
		a.run("manzilni_saqlash", {"viloyat": "Toshkent"})
		self.assertFalse(a.run("manzilni_tasdiqlash", {})["ok"])
		a.run("manzilni_saqlash", {"tuman": "Yunusobod tumani", "moljal": "Mega Planet"})
		self.assertTrue(a.run("manzilni_tasdiqlash", {})["ok"])
		self.assertEqual(store.fields["manzil_tasdiqlandi"], 1)

	def test_changing_address_drops_confirmation(self):
		a, store = make()
		a.run("manzilni_saqlash", {"viloyat": "Toshkent", "tuman": "Yunusobod tumani", "moljal": "Mega Planet"})
		a.run("manzilni_tasdiqlash", {})
		a.run("manzilni_saqlash", {"uy": "7"})
		self.assertEqual(store.fields["manzil_tasdiqlandi"], 0)


class FailingStore(FakeStore):
	def set(self, **fields):
		raise ValueError("Data too long for column 'xarita'")


class TestSaqlashXatosi(unittest.TestCase):
	def test_failed_save_leaves_state_unchanged(self):
		a = Asboblar(FailingStore(), KATALOG, {"viloyat": "Toshkent shahri"}, bugun="2026-11-20")
		with self.assertRaises(ValueError):
			a.run("manzilni_saqlash", {"tuman": "Yunusobod tumani", "moljal": "Mega Planet"})
		self.assertEqual(a.state, {"viloyat": "Toshkent shahri"})
		self.assertFalse(a.run("manzilni_tasdiqlash", {})["ok"])

	def test_overlong_parts_are_trimmed(self):
		a, store = make()
		a.run("manzilni_saqlash", {"viloyat": "Toshkent", "tuman": "T" * 400, "moljal": "M" * 400})
		self.assertLessEqual(len(store.fields["tuman"]), 140)
		self.assertLessEqual(len(store.fields["moljal"]), 140)


class TestNatija(unittest.TestCase):
	def args(self, **kw):
		return {"natija": "Oladi", "tovar_kodi": "PB-1", "soni": 2, "keyingi_qongiroq": None, "izoh": None,
		        "xulosa": "Mijoz 2 ta oladi.", **kw}

	def test_buys_saved_with_item_name(self):
		a, store = make()
		res = a.run("natijani_saqlash", self.args())
		self.assertTrue(res["ok"])
		self.assertEqual((store.fields["natija"], store.fields["tovar"], store.fields["tovar_nomi"], store.fields["soni"]),
		                 ("Oladi", "PB-1", "Panda Books to‘plami", 2))
		self.assertIn("manzil", res["eslatma"])  # manzil hali tasdiqlanmagan

	def test_unknown_item_code_is_rejected(self):
		a, store = make()
		res = a.run("natijani_saqlash", self.args(tovar_kodi="XYZ"))
		self.assertFalse(res["ok"])
		self.assertNotIn("natija", store.fields)

	def test_later_without_valid_date_defaults_to_tomorrow(self):
		a, store = make()
		a.run("natijani_saqlash", self.args(natija="Keyinroq", tovar_kodi=None, soni=None, keyingi_qongiroq="2026-11-01"))
		self.assertEqual(store.fields["keyingi_qongiroq"], "2026-11-21")

	def test_quantity_is_clamped(self):
		a, store = make()
		a.run("natijani_saqlash", self.args(soni=500))
		self.assertEqual(store.fields["soni"], 99)

	def test_bad_result_value(self):
		a, _ = make()
		self.assertFalse(a.run("natijani_saqlash", self.args(natija="Balki"))["ok"])


class TestTugatish(unittest.TestCase):
	def test_end_request_flag(self):
		a, _ = make()
		self.assertTrue(a.run("qongiroqni_tugatish", {"sabab": "xayrlashdik"})["ok"])
		self.assertTrue(a.tugatish)

	def test_unknown_tool(self):
		a, _ = make()
		self.assertIn("xato", a.run("nimadir", {}))


if __name__ == "__main__":
	unittest.main()


class TestBugunQaytaQongiroq(unittest.TestCase):
	"""AIQ-2026-00199: mijoz «bugun soat 8 da qo‘ng‘iroq qiling» dedi — «faqat ertadan» qoidasi tufayli natija saqlanmadi."""

	def args(self, **kw):
		return {"natija": "Keyinroq", "tovar_kodi": None, "soni": None, "keyingi_qongiroq": None, "izoh": None,
		        "xulosa": "Kechqurun qo‘ng‘iroq qilinadi", **kw}

	def test_today_is_allowed(self):
		a, store = make()
		a.run("natijani_saqlash", self.args(keyingi_qongiroq="2026-11-20"))
		self.assertEqual(store.fields["keyingi_qongiroq"], "2026-11-20")

	def test_time_goes_into_note(self):
		a, store = make()
		out = a.run("natijani_saqlash", self.args(keyingi_qongiroq="2026-11-20", vaqt="20:00", izoh="Hozir band"))
		self.assertTrue(out["ok"])
		self.assertEqual(store.fields["izoh"], "Qayta qo‘ng‘iroq: 20:00. Hozir band")

	def test_bad_time_is_ignored(self):
		a, store = make()
		a.run("natijani_saqlash", self.args(keyingi_qongiroq="2026-11-20", vaqt="kechqurun"))
		self.assertIsNone(store.fields["izoh"])
