"""Qoidalar: qo'ng'iroq qilish mumkinmi — sinov rejimi, ish vaqti, bir vaqtdagi qo'ng'iroqlar, sozlamalar."""

import datetime
import unittest

from sotuv_crm.ai_qongiroq import qoidalar

CFG = {
	"yoqilgan": 1, "rejim": "Sinov", "sinov_raqamlar": "+998 90 123 45 67\n93-111-22-33",
	"ish_vaqti_boshi": "09:00:00", "ish_vaqti_oxiri": "20:00:00", "bir_vaqtda": 2,
	"openai_api_kalit": "sk", "sip_host": "x.pstn.twilio.com", "sip_login": "u", "sip_parol": "p",
	"chiquvchi_raqam": "+14155550100",
}
NOON, NIGHT = datetime.time(12, 0), datetime.time(22, 30)


def check(phone="998901234567", now=NOON, faol=0, avto=False, simulyatsiya=False, **cfg):
	return qoidalar.sabablar({**CFG, **cfg}, phone, now, faol, avto=avto, simulyatsiya=simulyatsiya)


class TestSabablar(unittest.TestCase):
	def test_allowed_test_number(self):
		self.assertEqual(check(), [])
		self.assertEqual(check("998931112233"), [])

	def test_test_mode_blocks_other_numbers(self):
		self.assertEqual(len(check("998977777777")), 1)
		self.assertEqual(check("998977777777", rejim="Ishchi"), [])

	def test_disabled(self):
		self.assertIn("o‘chirilgan", check(yoqilgan=0)[0])

	def test_working_hours_apply_to_live_mode_and_auto_calls(self):
		self.assertEqual(check(now=NIGHT), [])  # sinov rejimida qo'lda — ruxsat (o'z telefoningizga sinov)
		self.assertEqual(len(check(now=NIGHT, rejim="Ishchi")), 1)
		self.assertEqual(len(check(now=NIGHT, avto=True)), 1)

	def test_concurrency_limit(self):
		self.assertEqual(check(faol=1), [])
		self.assertEqual(len(check(faol=2)), 1)

	def test_missing_settings_are_listed(self):
		self.assertEqual(len(check(openai_api_kalit="", sip_host="")), 2)

	def test_bad_phone(self):
		self.assertEqual(len(check("12345")), 1)

	def test_simulation_needs_no_keys_or_allowlist(self):
		self.assertEqual(check("998977777777", simulyatsiya=True, openai_api_kalit="", yoqilgan=0, now=NIGHT), [])


class TestBrauzer(unittest.TestCase):
	def test_only_openai_key_is_needed(self):
		self.assertEqual(qoidalar.brauzer_sabablar({"openai_api_kalit": "sk"}), [])
		self.assertEqual(len(qoidalar.brauzer_sabablar({"openai_api_kalit": ""})), 1)

	def test_gemini_needs_only_gemini_key(self):
		self.assertEqual(qoidalar.gemini_sabablar({"gemini_api_kalit": "AIza"}), [])
		reasons = qoidalar.gemini_sabablar({"gemini_api_kalit": "", "openai_api_kalit": "sk"})
		self.assertEqual(len(reasons), 1)
		self.assertIn("Gemini", reasons[0])


class TestRaqam(unittest.TestCase):
	def test_normalize(self):
		self.assertEqual(qoidalar.raqam("+998 90 123-45-67"), "998901234567")
		self.assertEqual(qoidalar.raqam("90 123 45 67"), "998901234567")
		self.assertEqual(qoidalar.raqam("8 90 123 45 67"), "998901234567")
		self.assertIsNone(qoidalar.raqam(""))

	def test_allowlist_parsing(self):
		self.assertEqual(qoidalar.ruxsat_raqamlar("+998 90 123 45 67, 93-111-22-33\n\n"), {"998901234567", "998931112233"})


if __name__ == "__main__":
	unittest.main()
