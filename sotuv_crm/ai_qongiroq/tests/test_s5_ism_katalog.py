"""Ism tozaligi («hurmatli mijoz»), katalogda aniq bo'lmagan moslik va natija xayrlashuvdan oldin."""

import unittest

from sotuv_crm.ai_qongiroq import korsatma, simulyatsiya
from sotuv_crm.ai_qongiroq.asboblar import Asboblar

YAROQLI = ["Ismoil", "Dilnoza", "Ali Valiyev", "Aziz-Bek", "O‘ktam", "Gʻayrat", "Sa'dulla", "Азиз", "Мария Иванова",
           "Anna Maria Rossi", "Jo`rabek", "Li", "ismoil"]
YAROQSIZ = [None, "", "   ", "+998901234567", "998 90 123 45 67", "12345", "Ali123", "test", "Test", "ТЕСТ", "тест", "...",
            "—", "😀", "Ali 😀", "https://t.me/ali", "http://x.uz", "ali@mail.uz", "@ali", "A", "x", "mijoz", "Mijoz",
            "nomalum", "noma’lum", "Noma'lum", "user", "admin", "Client", "aaa", "aaaaa", "Brauzer sinovi",
            "Men Alibek ismli odamman bugun", "a b c d", "Ali!!", "ali_bek", "A" * 31, "...?", "-", "‘"]


class TestTozaIsm(unittest.TestCase):
	def test_valid_names_kept(self):
		for n in YAROQLI:
			with self.subTest(n=n):
				self.assertEqual(korsatma.toza_ism(n), n)

	def test_junk_rejected(self):
		for n in YAROQSIZ:
			with self.subTest(n=n):
				self.assertIsNone(korsatma.toza_ism(n))

	def test_whitespace_trimmed(self):
		self.assertEqual(korsatma.toza_ism("  Ali   Vali "), "Ali Vali")


class TestSalom(unittest.TestCase):
	CTX = {"shop_name": "Pandoo", "tovar_nomi": "Panda Books", "bugun": "2026-11-20", "katalog": []}

	def ctx(self, ism):
		return {**self.CTX, "mijoz_ismi": ism}

	def test_greeting_valid_and_junk(self):
		self.assertTrue(korsatma.salom_matn(self.ctx("Ismoil")).startswith("Assalomu alaykum, Ismoil!"))
		for junk in ("+998901234567", "test", None, "😀"):
			text = korsatma.salom_matn(self.ctx(junk))
			self.assertTrue(text.startswith("Assalomu alaykum, hurmatli mijoz!"), text)
			if junk:
				self.assertNotIn(junk, text)

	def test_instructions_all_paths(self):
		cfg = {"openai_api_kalit": "sk-test", "live_model": "gpt-live-1", "ovoz": "marin", "backend_model": "gpt-6-luna",
		       "store": 1, "sip_host": "h", "sip_port": 5061, "sip_login": "l", "sip_parol": "p", "chiquvchi_raqam": "+1 415 555 0100"}
		for junk in ("+998901234567", "test"):
			ctx = self.ctx(junk)
			s = korsatma.session_payload(cfg, ctx, "998901234567")["session"]
			for text in (s["instructions"], s["delegation"]["responses"]["instructions"], korsatma.gemini_instructions(ctx)):
				self.assertIn("hurmatli mijoz", text)
				self.assertIn("noma’lum", text)
				self.assertNotIn(junk, text)
		good = korsatma.gemini_instructions(self.ctx("Ismoil"))
		self.assertIn("Mijozning ismi: Ismoil.", good)
		self.assertNotIn("noma’lum: unga", good)

	def test_gemini_browser_ctx_salom(self):
		self.assertIn("hurmatli mijoz", korsatma.salom(self.ctx("12345")))
		self.assertIn("Ismoil", korsatma.salom(self.ctx("Ismoil")))

	def test_simulyatsiya_greeting(self):
		for ism, kutish in (("test", "hurmatli mijoz"), ("Dilnoza", "Dilnoza")):
			ctx = {**self.CTX, "mijoz_ismi": ism,
			       "katalog": [{"kod": "PB-1", "nom": "Panda Books", "narx": 189000, "holat": "bor"}]}
			dialog = simulyatsiya.Ssenariy(ctx).dialog()
			self.assertIn(kutish, str(dialog[0]))

	def test_kontekst_cleans_name(self):
		import frappe

		from sotuv_crm.ai_qongiroq import ishchi

		for ism, kutish in (("+998901234567", None), ("Ismoil", "Ismoil")):
			doc = frappe._dict(shop=None, murojaat=None, tovar_nomi=None, tovar=None, mijoz_ismi=ism)
			try:
				ctx = ishchi.kontekst(doc, {})
			except Exception as e:  # kontekst do'kon profiliga tayanadi; bo'lmasa — o'tkazib yuboriladi
				self.skipTest(f"kontekst bu muhitda yig'ilmadi: {e}")
			self.assertEqual(ctx["mijoz_ismi"], kutish)


class TestRules(unittest.TestCase):
	def test_rules_in_every_path(self):
		ctx = {"shop_name": "P", "bugun": "2026-11-20", "katalog": [], "mijoz_ismi": "Ali"}
		for text in (korsatma.gemini_instructions(ctx), korsatma.live_instructions(ctx)):
			self.assertIn("Natija saqlanmaguncha xayrlashma", text)
		for text in (korsatma.gemini_instructions(ctx), korsatma.backend_instructions(ctx)):
			self.assertIn("HAR DOIM xayrlashishdan OLDIN", text)
			self.assertIn("katalogdan_qidirish natijasida «aniq»: false", text)
			# S7a: misol tovarga bog'liq emas (Pandoo mijoziga «iPhone» aytilmasin)
			self.assertIn("eng yaqini bor — [katalogdagi nomi], [narxi]", text)
			self.assertNotIn("iPhone", text)
			self.assertIn("hech qachon «yo‘q» dema", text)
			self.assertIn("tovar_kodi — mijoz rozi bo‘lgan", text)


KATALOG = [
	{"kod": "IP17", "nom": "Iphone 17 pro max", "narx": 18900000, "holat": "bor"},
	{"kod": "S24", "nom": "Samsung S24 Ultra", "narx": 14000000, "holat": "bor"},
	{"kod": "T-XL", "nom": "Futbolka XL", "narx": 90000, "holat": "bor"},
]


class FakeStore:
	def __init__(self):
		self.fields = {}

	def set(self, **f):
		self.fields.update(f)


class TestAniq(unittest.TestCase):
	def q(self, soz):
		return Asboblar(FakeStore(), KATALOG, {}, bugun="2026-11-20").run("katalogdan_qidirish", {"soz": soz})

	def test_wrong_model_number_not_exact(self):
		res = self.q("iPhone 18 Pro Max")
		hit = res["topildi"][0]
		self.assertEqual(hit["kod"], "IP17")
		self.assertIs(hit["aniq"], False)
		self.assertIn("iPhone 18 Pro Max", hit["izoh"])
		self.assertIn("katalogda yo‘q", hit["izoh"])
		self.assertIn("Iphone 17 pro max", hit["izoh"])
		self.assertEqual(hit["narx"], "18 900 000 so‘m")
		self.assertIn("xabar", res)

	def test_exact_and_no_note(self):
		for soz in ("iphone 17 pro max", "Iphone 17"):
			hit = self.q(soz)["topildi"][0]
			self.assertIs(hit["aniq"], True)
			self.assertNotIn("izoh", hit)

	def test_size_token(self):
		self.assertIs(self.q("futbolka xl")["topildi"][0]["aniq"], True)
		self.assertIs(self.q("futbolka xxl")["topildi"][0]["aniq"], False)

	def test_no_distinct_tokens_is_exact(self):
		self.assertIs(self.q("samsung")["topildi"][0]["aniq"], True)
		self.assertIs(self.q("samsung s24")["topildi"][0]["aniq"], True)
		self.assertIs(self.q("samsung s25")["topildi"][0]["aniq"], False)

	def test_exact_sorted_first_with_search_callable(self):
		def qidiruv(soz=None, kod=None):
			return [KATALOG[1], KATALOG[0]]
		a = Asboblar(FakeStore(), KATALOG, {}, bugun="2026-11-20", qidiruv=qidiruv)
		res = a.run("katalogdan_qidirish", {"soz": "iphone 17"})
		self.assertEqual([i["kod"] for i in res["topildi"]], ["IP17", "S24"])
		self.assertEqual([i["aniq"] for i in res["topildi"]], [True, False])
		self.assertNotIn("xabar", res)

	def test_buy_saves_catalog_item_name(self):
		a = Asboblar(FakeStore(), KATALOG, {}, bugun="2026-11-20")
		a.run("natijani_saqlash", {"natija": "Oladi", "tovar_kodi": "IP17", "soni": 1})
		self.assertEqual(a.store.fields["tovar_nomi"], "Iphone 17 pro max")


if __name__ == "__main__":
	unittest.main()
