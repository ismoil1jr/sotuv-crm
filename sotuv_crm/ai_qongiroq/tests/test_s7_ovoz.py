"""S7a (2026-12-15 qo'ng'iroqlari): ko'p tillilik, gapni bo'lmaslik, «Olmaydi» saqlanmasligi, sahna matnlari,
eshitish ko'rsatmasi (manzil ishorasi), tahlildan manzil va Murojaat ogohlantirishi."""

import json
import unittest
from unittest import mock

import frappe
from frappe.tests import UnitTestCase

from sotuv_crm.ai_qongiroq import api, eshitish, gemini_live, ishchi, korsatma, tahlil
from sotuv_crm.ai_qongiroq.asboblar import Asboblar
from sotuv_crm.ai_qongiroq.tests.test_korsatma import CFG, CTX
from sotuv_crm.ai_qongiroq.transkript import Transkript, toza
from sotuv_crm.sotuv import stt

DT = "AI Qongiroq"
ESHITMADIM = "Hurmatli mijoz, ovozingizni eshitmay qoldim, qayta gapira olasizmi?"
TEZ = "Tez (Gemini Live o‘zi eshitadi)"


def matnlar(ctx=CTX):
	s = korsatma.session_payload(CFG, ctx, "998901234567")["session"]
	return {"openai_live": s["instructions"], "openai_backend": s["delegation"]["responses"]["instructions"],
	        "gemini": korsatma.gemini_instructions(ctx),
	        "gemini_setup": gemini_live.setup({}, ctx)["systemInstruction"]["parts"][0]["text"],
	        "gemini_setup_tez": gemini_live.setup({"gemini_eshitish": TEZ}, ctx)["systemInstruction"]["parts"][0]["text"]}


class TestTil(unittest.TestCase):
	def test_no_uzbek_only_rule_anywhere(self):
		for k, text in matnlar().items():
			self.assertNotIn("faqat o‘zbek", text.lower(), k)
			self.assertNotIn("faqat o'zbek", text.lower(), k)
			self.assertNotIn("ONLY IN UZBEK", text, k)

	def test_switches_to_russian_or_english_on_full_sentence_and_keeps_it(self):
		for k in ("openai_live", "gemini"):
			text = matnlar()[k]
			for needle in ("standart — o‘zbek", "rus yoki ingliz", "to‘liq", "o‘sha tilda davom et", "Bitta chet so‘z",
			               "katalogdagidek"):
				self.assertIn(needle, text, (k, needle))
		self.assertIn("Russian or English", gemini_live.TIL)
		self.assertIn("keep", gemini_live.TIL)

	def test_backend_answers_in_conversation_language(self):
		self.assertIn("suhbat tilida", matnlar()["openai_backend"])

	def test_transcription_languages(self):
		self.assertEqual(gemini_live.KIRISH_TIL, ["uz", "ru", "en"])
		self.assertEqual(gemini_live.setup({"gemini_eshitish": TEZ}, CTX)["inputAudioTranscription"],
		                 {"languageCodes": ["uz", "ru", "en"]})
		self.assertEqual(gemini_live.oqim_setup({})["inputAudioTranscription"], {"languageCodes": ["uz", "ru", "en"]})


class TestBolmaslik(unittest.TestCase):
	def test_ai_finishes_sentence_then_asks_to_repeat(self):
		for k in ("openai_live", "gemini"):
			text = matnlar()[k]
			self.assertNotIn("darhol to‘xta", text, k)
			self.assertIn("oxirigacha", text, k)
			self.assertIn(ESHITMADIM, text, k)
			self.assertIn("Уважаемый клиент", text, k)
			self.assertIn("Dear customer", text, k)
		self.assertIn("Interruption policy:", matnlar()["openai_live"])

	def test_gemini_setup_disables_barge_in_inside_locked_token(self):
		self.assertEqual(gemini_live.VAD["activityHandling"], "NO_INTERRUPTION")
		for cfg in ({}, {"gemini_eshitish": TEZ}):
			s = gemini_live.setup(cfg, CTX)
			self.assertEqual(s["realtimeInputConfig"]["activityHandling"], "NO_INTERRUPTION")
			self.assertEqual(s["realtimeInputConfig"]["automaticActivityDetection"]["startOfSpeechSensitivity"],
			                 "START_SENSITIVITY_LOW")

			class Http:
				def post(self, url, headers=None, json=None, timeout=None):
					self.body = json
					return mock.Mock(status_code=200, json=lambda: {"name": "auth_tokens/x"})

			http = Http()
			gemini_live.token("k", s, http=http)
			self.assertEqual(http.body["bidiGenerateContentSetup"]["realtimeInputConfig"]["activityHandling"], "NO_INTERRUPTION")

	def test_system_messages_are_marked_for_live_model(self):
		self.assertIn("[TIZIM]", gemini_live.MATN_KIRISH)
		self.assertIn("[TIZIM]", matnlar()["gemini_setup"])


class TestSuhbatQoidalari(unittest.TestCase):
	def each(self, *needles):
		for k in ("openai_live", "gemini"):
			text = matnlar()[k]
			for n in needles:
				self.assertIn(n, text, (k, n))

	def test_starts_uzbek_never_asks_language_and_saves_crm_data_in_uzbek(self):
		# Mijoz rus bo'lsa — ruscha davom etadi, lekin menejer CRM'da bir xil (o'zbek lotin) yozuvni ko'radi
		self.each("Qaysi tilda gaplashishni so‘rama")
		self.assertIn("o‘zbek lotin yozuvida", korsatma.ASBOB_QOIDALARI)
		self.assertIn("Yunusobod tumani", korsatma.ASBOB_QOIDALARI)

	def test_address_correction_does_not_loop(self):
		# AIQ-2026-00170: ko'cha nomi 6 marta noto'g'ri qaytarildi, rad etilgan «Ulug'bek MFY» qolib ketdi
		self.each("harflab", "2 marta", "menejerimiz qo‘ng‘iroq qilib aniqlashtiradi")
		self.assertIn("olib_tashlash", korsatma.ASBOB_QOIDALARI)  # asboblarni chaqiradigan model uchun

	def test_does_not_assume_who_the_product_is_for(self):
		# AIQ-2026-00169: «Farzandingiz necha yoshda?» — mijoz «o'zim uchun» dedi
		self.each("Taxmin qilma", "o‘zi uchun")

	def test_phone_call_not_text_chat_and_photos_via_telegram(self):
		self.each("TELEFON", "matnli xabar", "Telegram yoki Instagram", "«rasm yuborish kerak»")

	def test_never_speaks_stage_text(self):
		self.each("This call has been completed.", "The call has been terminated.", "This call has been ended.",
		          "<no speech>", "{pause}")

	def test_no_repeated_greeting(self):
		self.each("salomni qayta takrorlama")

	def test_out_of_stock_offers_alternative_or_callback(self):
		self.each("tugagan", "qo‘yib yuborma", "«tovar kelganda xabar berish»")

	def test_sales_flow_one_question_one_product_close(self):
		self.each("bitta qisqa savol", "BITTA", "2 ta afzalligi", "«Nechta rasmiylashtiraylik?»", "Butun katalogni sanab berma",
		          "«Boshqa tovarga qiziqasizmi?»")

	def test_understandable_text_is_acted_on(self):
		self.each("kontekstidagi eng ehtimolli ma’nosini tanla", "qaytarishni so‘rama")


class TestEshitishKorsatma(unittest.TestCase):
	def test_prompt_allows_uzbek_russian_english(self):
		p = eshitish.PROMPT
		for needle in ("o'zbekcha", "ruscha", "inglizcha", "lotin", "kirill"):
			self.assertIn(needle, p)
		self.assertNotIn("asosan o'zbekcha", p)

	def test_address_hint_only_after_address_question(self):
		for savol in ("Endi ko‘cha nomi va uy raqamini ayting.", "Yetkazish manzilini ayting.", "Qaysi viloyatda yashaysiz?",
		              "Qaysi tuman?", "Mahallangiz qaysi?", "Yaqin mo‘ljalni ayting.", "Ko'cha nomi?"):
			self.assertIn(eshitish.MANZIL_HINT, eshitish.kontekst(savol, []), savol)
		for savol in ("Nechta buyurtma qilmoqchisiz?", "Qaysi tovar qiziqtiryapti?", ""):
			self.assertNotIn(eshitish.MANZIL_HINT, eshitish.kontekst(savol, []), savol)
		self.assertEqual(eshitish.MANZIL_HINT,
		                 "mijoz manzil aytmoqda: ko‘cha/mahalla nomlari va uy raqami; eshitilganini aynan yoz")


class FakeStore:
	def __init__(self):
		self.fields = {}

	def set(self, **fields):
		self.fields.update(fields)


class TestSoni(unittest.TestCase):
	def test_not_buying_saves_zero_not_null(self):
		for natija in ("Olmaydi", "Keyinroq"):
			store = FakeStore()
			res = Asboblar(store, [], {}, bugun="2026-12-15").run("natijani_saqlash", {"natija": natija, "soni": None, "xulosa": "x"})
			self.assertTrue(res["ok"], natija)
			self.assertEqual(store.fields["soni"], 0, natija)


class TestSahnaMatni(unittest.TestCase):
	def test_stage_phrases_are_removed(self):
		self.assertEqual(toza("Xayr, salomat bo'ling!This call has been completed."), "Xayr, salomat bo'ling!")
		self.assertEqual(toza("Xayr!The call has been terminated."), "Xayr!")
		self.assertEqual(toza("Rahmat. This call has been ended. "), "Rahmat. ")
		self.assertEqual(toza("<no speech>"), "")
		self.assertEqual(toza("Ha {pause} albatta"), "Ha albatta")
		self.assertEqual(toza("Assalomu alaykum "), "Assalomu alaykum ")  # oxirgi bo'shliq (bo'laklar uchun) qoladi

	def test_streamed_deltas_are_cleaned_line_by_line(self):
		t = Transkript()
		for i, d in enumerate(["Xayr, ", "salomat bo'ling!", "This call ", "has been ", "terminated."]):
			t.add("ai", d, 1000 + i * 100, 1000 + i * 100)
		t.add("mijoz", "<no speech>", 3000, 3000)
		self.assertEqual(t.matn(), "AI: Xayr, salomat bo'ling!")
		self.assertEqual(t.lines[0]["matn"].strip(), "Xayr, salomat bo'ling!")


class Base(UnitTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		for p in (mock.patch.object(frappe.db, "commit", lambda *a, **k: None),
		          mock.patch.object(frappe, "publish_realtime")):
			p.start()
			self.addCleanup(p.stop)

	def tearDown(self):
		frappe.db.rollback()

	def qongiroq(self, **kw):
		return frappe.get_doc({"doctype": DT, "holat": "Gaplashmoqda", "mijoz_ismi": "Dilnoza", "telefon": "+998 90 111 22 33",
		                       **kw}).insert(ignore_permissions=True).name


class TestNatijaBazada(Base):
	def test_olmaydi_and_keyinroq_are_saved(self):
		for natija, extra in (("Olmaydi", {}), ("Keyinroq", {"keyingi_qongiroq": "2026-12-20", "izoh": "tovar kelganda xabar berish"})):
			name = self.qongiroq()
			a = Asboblar(ishchi.FrappeStore(name), [], {}, bugun="2026-12-15")
			res = a.run("natijani_saqlash", {"natija": natija, "xulosa": "Mijoz hozir olmaydi.", **extra})
			self.assertTrue(res["ok"], res)
			row = frappe.db.get_value(DT, name, ["natija", "soni", "xulosa", "keyingi_qongiroq"], as_dict=True)
			self.assertEqual((row.natija, row.soni, row.xulosa), (natija, 0, "Mijoz hozir olmaydi."))
			if natija == "Keyinroq":
				self.assertEqual(str(row.keyingi_qongiroq), "2026-12-20")


SOZLAMA = mock.Mock(ai_yoqilgan=1, gemini_model="gemini-test", zaxira_model="", stt_til="uz")


def gemini_javob(data):
	r = mock.Mock(status_code=200, text=json.dumps(data))
	r.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}]}
	return r


class TestTahlilManzil(Base):
	JAVOB = {"gaplar": [{"kim": "AI", "matn": "Manzilingizni ayting."}, {"kim": "Mijoz", "matn": "Ulug‘bek ko‘chasi, 257-uy."}],
	         "xulosa": "Mijoz ruchka oldi.", "manzil": "Toshkent viloyati, Toshkent tumani, Ulug‘bek ko‘chasi, 257-uy"}

	def setUp(self):
		super().setUp()
		for p in (mock.patch.object(stt, "settings", return_value=SOZLAMA),
		          mock.patch.object(stt, "api_key", return_value="test-kalit")):
			p.start()
			self.addCleanup(p.stop)

	def murojaat(self):
		return frappe.get_doc({"doctype": "Murojaat", "telefon": "+998 90 111 22 33", "ism": "Dilnoza"}).insert(
			ignore_permissions=True).name

	def tahlil(self, javob=None, **kw):
		name = self.qongiroq(holat="Tugadi", transkript="AI: Manzilingizni ayting.", tahlil_holat="Navbatda", **kw)
		f = frappe.get_doc({"doctype": "File", "file_name": f"{name}.webm", "is_private": 1, "content": b"webmfake",
		                    "attached_to_doctype": DT, "attached_to_name": name, "attached_to_field": "yozuv"}).save(
			ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("File", f.name, force=True, ignore_permissions=True))
		frappe.db.set_value(DT, name, "yozuv", f.file_url)
		with mock.patch("sotuv_crm.telegram_bot.http.post", return_value=gemini_javob(javob or self.JAVOB)) as post:
			res = tahlil.tahlil_qil(name)
		self.assertEqual(res["holat"], "tayyor", res)
		return name, post

	def izoh(self, lead):
		return frappe.get_all("Comment", filters={"reference_doctype": "Murojaat", "reference_name": lead,
		                                          "comment_type": "Comment"}, pluck="content")

	def test_field_exists_read_only_small_text(self):
		f = frappe.get_meta(DT).get_field("tahlil_manzil")
		self.assertEqual((f.fieldtype, f.read_only), ("Small Text", 1))

	def test_schema_and_prompt_ask_for_address(self):
		self.assertIn("manzil", tahlil.SCHEMA["properties"])
		self.assertIn("manzil", tahlil.PROMPT)
		name, post = self.tahlil()
		body = post.call_args.kwargs["json"]
		self.assertIn("manzil", body["generationConfig"]["responseSchema"]["properties"])

	def test_address_stored_without_touching_saved_address(self):
		name, _ = self.tahlil(natija="Oladi", toliq_manzil="Toshkent viloyati, Toshkent tumani, Ulg'ay ko'chasi, 257-uy")
		row = frappe.db.get_value(DT, name, ["tahlil_manzil", "toliq_manzil"], as_dict=True)
		self.assertEqual(row.tahlil_manzil, self.JAVOB["manzil"])
		self.assertEqual(row.toliq_manzil, "Toshkent viloyati, Toshkent tumani, Ulg'ay ko'chasi, 257-uy")
		self.assertEqual(api.qongiroq(name)["tahlil_manzil"], self.JAVOB["manzil"])  # sahifa ma'lumotida bor

	def test_warning_in_lead_note_when_address_differs(self):
		lead = self.murojaat()
		self.tahlil(natija="Oladi", murojaat=lead, toliq_manzil="Toshkent viloyati, Toshkent tumani, Ulg'ay ko'chasi, 257-uy")
		izoh, = self.izoh(lead)
		self.assertIn("🤖 AI qo‘ng‘iroq xulosasi (Gemini): Mijoz ruchka oldi.", izoh)
		self.assertIn("⚠️ Qo‘ng‘iroqdan keyingi tahlilda manzil boshqacha eshitildi: "
		              "Toshkent viloyati, Toshkent tumani, Ulug‘bek ko‘chasi, 257-uy. Menejer tekshirsin.", izoh)

	def test_no_warning_when_same_after_normalizing(self):
		lead = self.murojaat()
		self.tahlil(natija="Oladi", murojaat=lead, toliq_manzil="toshkent viloyati,  Toshkent tumani, Ulug'bek ko`chasi, 257-uy")
		izoh, = self.izoh(lead)
		self.assertNotIn("⚠️", izoh)

	def test_no_warning_when_not_buying_or_no_address(self):
		lead = self.murojaat()
		self.tahlil(natija="Olmaydi", murojaat=lead, toliq_manzil="Boshqa manzil")
		self.assertNotIn("⚠️", self.izoh(lead)[0])
		lead2 = self.murojaat()
		self.tahlil(dict(self.JAVOB, manzil=""), natija="Oladi", murojaat=lead2, toliq_manzil="Boshqa manzil")
		self.assertNotIn("⚠️", self.izoh(lead2)[0])

	def test_stage_text_is_stripped_from_analysis_transcript(self):
		javob = dict(self.JAVOB, gaplar=[{"kim": "AI", "matn": "Xayr!This call has been completed."},
		                                 {"kim": "Mijoz", "matn": "<no speech>"}])
		name, _ = self.tahlil(javob)
		self.assertEqual(frappe.db.get_value(DT, name, "tahlil_transkript"), "AI: Xayr!")


if __name__ == "__main__":
	unittest.main()
