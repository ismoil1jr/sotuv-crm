"""Ko'rsatma: OpenAI GPT-Live sessiya so'rovi (SIP + Responses delegation) to'g'ri yig'iladi."""

import unittest

from sotuv_crm.ai_qongiroq import korsatma

CFG = {
	"openai_api_kalit": "sk-test",
	"live_model": "gpt-live-1",
	"ovoz": "marin",
	"backend_model": "gpt-6-luna",
	"store": 1,
	"sip_host": "pandoo.pstn.twilio.com",
	"sip_port": 5061,
	"sip_login": "ai-agent",
	"sip_parol": "secret",
	"chiquvchi_raqam": "+1 415 555 0100",
}
CTX = {
	"shop_name": "Pandoo",
	"malumot": "Yetkazish Toshkent bo'ylab 1 kun, to'lov naqd.",
	"mijoz_ismi": "Dilnoza",
	"tovar_nomi": "Panda Books",
	"manba": "Instagram",
	"izoh": "",
	"bugun": "2026-11-20",
	"katalog": [{"kod": "PB-1", "nom": "Panda Books", "narx": 189000, "holat": "bor"}],
	"qoshimcha": "",
}


class TestPayload(unittest.TestCase):
	def payload(self, **cfg):
		return korsatma.session_payload({**CFG, **cfg}, CTX, "998901234567")

	def test_transport_is_sips_trunk_with_digest(self):
		t = self.payload()["transport"]
		self.assertEqual(t["type"], "sip")
		self.assertEqual(t["destination"], "+998901234567")
		self.assertEqual(t["trunk"]["provider_url"], "sips:pandoo.pstn.twilio.com:5061")
		self.assertEqual(t["trunk"]["auth"], {"type": "digest", "username": "ai-agent", "password": "secret"})
		self.assertEqual(t["trunk"]["caller_number"], "+14155550100")

	def test_session_uses_responses_delegation_with_tools(self):
		s = self.payload()["session"]
		self.assertEqual((s["model"], s["audio"]["output"]["voice"], s["store"]), ("gpt-live-1", "marin", True))
		d = s["delegation"]
		self.assertEqual((d["type"], d["responses"]["model"]), ("responses", "gpt-6-luna"))
		names = [t["name"] for t in d["responses"]["tools"]]
		self.assertEqual(names, ["katalogdan_qidirish", "manzilni_saqlash", "manzilni_tasdiqlash", "natijani_saqlash",
		                         "qongiroqni_tugatish"])
		for tool in d["responses"]["tools"]:
			params = tool["parameters"]
			self.assertEqual(sorted(params["required"]), sorted(params["properties"]), tool["name"])
			self.assertFalse(params["additionalProperties"])

	def test_instructions_carry_shop_customer_and_delegation_policy(self):
		s = self.payload()["session"]
		self.assertIn("Pandoo", s["instructions"])
		self.assertIn("Dilnoza", s["instructions"])
		self.assertIn("<|SpawnThinking|>", s["instructions"])
		backend = s["delegation"]["responses"]["instructions"]
		self.assertIn("PB-1", backend)
		self.assertIn("189 000", backend)
		self.assertIn("2026-11-20", backend)

	def test_greeting_is_developer_message(self):
		item = self.payload()["session"]["input"][0]
		self.assertEqual((item["type"], item["role"]), ("message", "developer"))
		self.assertIn("Dilnoza", item["content"][0]["text"])
		self.assertIn("sotuv bo‘limidan", item["content"][0]["text"])

	def test_browser_transport_is_webrtc_offer(self):
		p = korsatma.session_payload(CFG, CTX, None, sdp="v=0 offer")
		self.assertEqual(p["transport"], {"type": "webrtc", "sdp": "v=0 offer"})
		self.assertEqual(p["session"]["delegation"]["type"], "responses")

	def test_store_off(self):
		self.assertFalse(self.payload(store=0)["session"]["store"])


class TestGemini(unittest.TestCase):
	"""Gemini Live'da backend qatlami yo'q: bitta model ham gaplashadi, ham asboblarni o'zi chaqiradi."""

	def test_single_layer_instructions_carry_conversation_and_tool_rules(self):
		text = korsatma.gemini_instructions(CTX)
		for needle in ("Pandoo", "Dilnoza", "Panda Books", "PB-1", "189 000", "2026-11-20", "o‘zbek tili",
		               "katalogdan_qidirish", "manzilni_saqlash", "manzilni_tasdiqlash", "natijani_saqlash",
		               "qongiroqni_tugatish"):
			self.assertIn(needle, text)

	def test_no_openai_delegation_markers(self):
		text = korsatma.gemini_instructions(CTX)
		self.assertNotIn("SpawnThinking", text)
		self.assertNotIn("Delegation policy", text)
		self.assertNotIn("backend", text.lower())

	def test_owner_extra_instruction_is_included(self):
		self.assertIn("Chegirma yo‘q", korsatma.gemini_instructions({**CTX, "qoshimcha": "Chegirma yo‘q"}))


class TestKamchilik(unittest.TestCase):
	def test_lists_missing_settings(self):
		missing = korsatma.kamchiliklar({**CFG, "openai_api_kalit": "", "sip_host": "", "chiquvchi_raqam": "123"})
		self.assertEqual(len(missing), 3)

	def test_complete_settings(self):
		self.assertEqual(korsatma.kamchiliklar(CFG), [])


class TestE164(unittest.TestCase):
	def test_formats(self):
		self.assertEqual(korsatma.e164("998901234567"), "+998901234567")
		self.assertEqual(korsatma.e164("+1 (415) 555-0100"), "+14155550100")
		self.assertIsNone(korsatma.e164("12"))


if __name__ == "__main__":
	unittest.main()


class TestPersona(unittest.TestCase):
	def all_texts(self, ctx=CTX):
		s = korsatma.session_payload(CFG, ctx, "998901234567")["session"]
		return [s["instructions"], s["delegation"]["responses"]["instructions"], korsatma.gemini_instructions(ctx)]

	def test_salesperson_role_not_assistant(self):
		greeting = korsatma.salom_matn(CTX)
		self.assertNotIn("yordamchi", greeting.lower())
		self.assertIn("sotuv bo‘limidan", greeting)
		self.assertIn("hozir gaplasha olamizmi?", greeting)
		for text in self.all_texts():
			self.assertIn("sotuv menejeri", text)
			self.assertNotIn("virtual sotuv", text.lower())  # o'zini «virtual» deb tanishtirmaydi
		self.assertNotIn("virtual", greeting.lower())
		for text in (korsatma.live_instructions(CTX), korsatma.gemini_instructions(CTX)):
			self.assertIn("«yordamchi» yoki «assistant» dema", text)  # faqat taqiq sifatida
			self.assertIn("«aka», «opa» dema", text)

	def test_seller_name_used_when_set(self):
		ctx = {**CTX, "sotuvchi_ismi": "Dilshod"}
		self.assertIn("Men Dilshod, «Pandoo» sotuv bo‘limidan.", korsatma.salom_matn(ctx))
		self.assertIn("Dilshod", korsatma.gemini_instructions(ctx))
		self.assertNotIn("Men Dilshod", korsatma.salom_matn(CTX))

	def test_never_claims_to_be_human(self):
		# Uslub — menejerdek, lekin so'ralsa rostini aytadi: o'zini odam deb aldamaydi
		for text in (korsatma.live_instructions(CTX), korsatma.gemini_instructions(CTX)):
			self.assertIn("o‘zingni odam deb aytma", text)
			self.assertIn("sun’iy intellekt", text)

	def test_sales_method_and_no_repetition_rules(self):
		for text in (korsatma.live_instructions(CTX), korsatma.gemini_instructions(CTX)):
			for needle in ("Qimmat", "O‘ylab ko‘raman", "Keyinroq", "bittami yoki ikkitami", "bitta mos qo‘shimcha",
			               "ko‘pi bilan 2 marta", "ikki martadan ortiq so‘rama", "o‘ylab topma"):
				self.assertIn(needle, text)

	def test_language_and_noise_rules(self):
		# S7a: «faqat o‘zbek» olib tashlandi — standart o‘zbekcha, to‘liq rus/ingliz jumlasida o‘sha tilga o‘tadi
		for text in (korsatma.live_instructions(CTX), korsatma.gemini_instructions(CTX)):
			self.assertNotIn("FAQAT o‘zbek tilida", text)
			self.assertIn("rus yoki ingliz", text)
			self.assertIn("Ispan, italyan, portugal", text)
			self.assertIn("«Hola», «tutti», «¿Cómo?»", text)
			# AIQ-2026-00198: o'zbekcha javobga ikki marta «yaxshi eshitilmadi» dedi — endi kontekstdan taxmin qilib davom etadi
			self.assertIn("eng ehtimolli ma’nosi", text)
			self.assertIn("butun suhbatda ko‘pi bilan bir marta", text)
			self.assertNotIn("Gap noaniq bo‘lsa ham jim turma: «Kechirasiz", text)

	def test_greeting_is_short(self):
		# AIQ-2026-00198: salom 13 soniya davom etdi — telefonda 6–7 soniyadan oshmasin
		ctx = {**CTX, "sotuvchi_ismi": "Madina", "mijoz_ismi": "Ismoil Erkinov", "tovar_nomi": "1000 so‘z"}
		greeting = korsatma.salom_matn(ctx)
		self.assertEqual(greeting, "Assalomu alaykum, Ismoil! Men Madina, «Pandoo» sotuv bo‘limidan. "
		                           "«1000 so‘z» bo‘yicha murojaat qoldirgan ekansiz — hozir gaplasha olamizmi?")
		self.assertNotIn("qo‘ng‘iroq qilyapman", greeting)


class TestTabiiy(unittest.TestCase):
	"""AIQ-2026-00199: AI har gapda «ismoil» dedi (kichik harf bilan, to‘liq ism), salomda uzun tovar nomini o‘qidi,
	«bugun soat 8 da» qayta qo‘ng‘iroqni saqlay olmadi."""

	def test_greeting_uses_capitalised_first_name(self):
		ctx = {**CTX, "mijoz_ismi": "ismoil erkinov", "tovar_nomi": None}
		self.assertTrue(korsatma.salom_matn(ctx).startswith("Assalomu alaykum, Ismoil! "))

	def test_apostrophe_name_is_capitalised(self):
		ctx = {**CTX, "mijoz_ismi": "o‘tkir", "tovar_nomi": None}
		self.assertTrue(korsatma.salom_matn(ctx).startswith("Assalomu alaykum, O‘tkir! "))

	def test_greeting_drops_bracketed_part_of_product_name(self):
		ctx = {**CTX, "mijoz_ismi": None, "tovar_nomi": "Bolalar uchun ingliz tili: 1000 so‘z (rasmli lug‘at)"}
		greeting = korsatma.salom_matn(ctx)
		self.assertIn("«Bolalar uchun ingliz tili: 1000 so‘z» bo‘yicha", greeting)
		self.assertNotIn("rasmli", greeting)

	def test_model_gets_first_name_and_name_limit(self):
		ctx = {**CTX, "mijoz_ismi": "ismoil erkinov"}
		for text in (korsatma.live_instructions(ctx), korsatma.gemini_instructions(ctx)):
			self.assertIn("Mijozning ismi: Ismoil.", text)
			self.assertIn("ismini butun suhbatda ko‘pi bilan 2 marta", text)

	def test_short_turns_rule(self):
		text = korsatma.live_instructions(CTX)
		self.assertIn("Har javobing 1–2 qisqa gap", text)

	def test_today_callback_and_time_allowed(self):
		text = korsatma.backend_instructions(CTX)
		self.assertIn("keyingi_qongiroq (YYYY-MM-DD, bugun yoki keyingi kun)", text)
		self.assertIn("vaqt (HH:MM)", text)
		self.assertNotIn("bugundan keyingi kun", text)
		[tool] = [t for t in korsatma.TOOLS if t["name"] == "natijani_saqlash"]
		self.assertIn("vaqt", tool["parameters"]["properties"])
