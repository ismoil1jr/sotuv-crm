"""AI qo'ng'iroq — sayt bilan: simulyatsiya ishchi orqali to'liq o'tadi, natija murojaatga yoziladi, menejer tasdig'i,
qoidalar va avtomatik qo'ng'iroq. commit o'chirib qo'yiladi — hamma o'zgarish tearDown'da qaytariladi."""

import base64
import json
import os
import pickle
from unittest import mock

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import add_to_date, now_datetime

from sotuv_crm.ai_qongiroq import api, avto, gemini_live, ishchi, twilio_sozla
from sotuv_crm.sotuv import murojaat as m

DT = "AI Qongiroq"
PHONE = "998901112233"


def _shop():
	return frappe.db.get_value("Shop", {}, "name", order_by="creation asc")


class Base(UnitTestCase):
	def setUp(self):
		self._oldingi_fayllar = frappe.get_all("File", filters={"attached_to_doctype": DT}, pluck="name")
		self._oldingi_urllar = set(frappe.get_all("File", pluck="file_url"))
		frappe.set_user("Administrator")
		self.shop = _shop()
		if not self.shop:
			self.skipTest("Do'kon yo'q")
		patcher = mock.patch.object(frappe.db, "commit", lambda *a, **k: None)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.files = []
		frappe.flags.ai_qongiroq_tezkor = True

	def tearDown(self):
		frappe.flags.ai_qongiroq_tezkor = False
		# Faqat shu test yaratgan fayllar: haqiqiy qo'ng'iroq yozuvlari (2026-12-14 shu yerda o'chib ketgan) tegilmaydi
		for url in frappe.get_all("File", filters={"attached_to_doctype": DT, "name": ["not in", self._oldingi_fayllar or [""]]},
		                          pluck="file_url"):
			if not url or url in self._oldingi_urllar:
				continue
			path = frappe.get_site_path(url.lstrip("/"))
			if os.path.exists(path):
				os.remove(path)
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def lead(self, **data):
		frappe.db.delete("Murojaat", {"normal_telefon": PHONE})
		name, _ = m.save_lead(self.shop, {"telefon": "+998 90 111 22 33", "ism": "Dilnoza", **data})
		return name

	def settings(self, **values):
		for k, v in values.items():
			frappe.db.set_single_value(ishchi.SETTINGS, k, v)


class TestFrappeStore(Base):
	def test_stop_and_listen_flags_are_read_fresh_in_long_job(self):
		# Fon ishi bitta so'rov konteksti: frappe.cache.get_value birinchi None'ni frappe.local.cache'da saqlab qolardi
		# va «To‘xtatish» ishchiga hech qachon yetib bormasdi (AIQ-2026-00177)
		store = ishchi.FrappeStore("AIQ-TEST-STORE")
		self.addCleanup(frappe.cache.delete_value, ishchi.STOP_KEY.format("AIQ-TEST-STORE"))
		self.addCleanup(frappe.cache.delete_value, ishchi.LISTEN_KEY.format("AIQ-TEST-STORE"))
		self.assertFalse(store.stop_requested())
		self.assertFalse(store.listening())
		# Boshqa jarayon (veb so'rov) yozgandek — shu jarayonning frappe.local.cache'iga tegmasdan
		for key in (ishchi.STOP_KEY, ishchi.LISTEN_KEY):
			frappe.cache.set(frappe.cache.make_key(key.format("AIQ-TEST-STORE")), pickle.dumps(1), ex=60)
		self.assertTrue(store.stop_requested())
		self.assertTrue(store.listening())


class TestSimulyatsiya(Base):
	def test_simulation_runs_through_worker_without_touching_lead(self):
		lead = self.lead()
		with mock.patch.object(ishchi, "enqueue", side_effect=lambda name: ishchi.run(name)):
			name = api.boshlash(murojaat=lead, simulyatsiya=1)
		doc = frappe.get_doc(DT, name)
		self.assertEqual((doc.holat, doc.natija, doc.simulyatsiya, doc.manzil_tasdiqlandi), ("Tugadi", "Oladi", 1, 1))
		self.assertEqual(doc.toliq_manzil, "Toshkent shahri, Chilonzor tumani, Bunyodkor mahallasi, Qatortol ko‘chasi, 12-uy, "
		                                   "45-xonadon (mo‘ljal: Korzinka supermarketi yonida)")
		self.assertEqual((doc.mahalla, doc.uy, doc.moljal), ("Bunyodkor mahallasi", "12-uy", "Korzinka supermarketi yonida"))
		self.assertTrue(doc.xarita.startswith("https://yandex.uz/maps/?text="))
		self.assertIn("AI: Assalomu alaykum, Dilnoza!", doc.transkript)
		self.assertTrue(doc.yozuv and doc.yozuv_manba == "Sideband")
		self.assertTrue(frappe.db.exists("File", {"file_url": doc.yozuv}))
		self.assertEqual(doc.narx, 0)
		self.assertEqual(frappe.db.get_value("Murojaat", lead, "holat"), "Yangi")  # simulyatsiya murojaatga yozmaydi
		data = api.qongiroq(name)
		self.assertTrue(data["gaplar"] and data["jurnal"])


class TestMurojaatgaYoz(Base):
	def call(self, lead, **kw):
		return frappe.get_doc({
			"doctype": DT, "holat": "Tugadi", "murojaat": lead, "shop": self.shop, "mijoz_ismi": "Dilnoza",
			"telefon": "+998 90 111 22 33", "natija": "Oladi", "soni": 2, "toliq_manzil": "Toshkent shahri, Chilonzor tumani, 5-uy",
			"manzil_tasdiqlandi": 1, "xulosa": "Mijoz 2 dona oladi.", "boshlagan": "Administrator", **kw,
		}).insert(ignore_permissions=True)

	def test_result_goes_to_lead_and_manager_log(self):
		lead = self.lead()
		doc = self.call(lead)
		ishchi.murojaatga_yoz(doc)
		row = frappe.db.get_value("Murojaat", lead, ["holat", "manzil", "soni"], as_dict=True)
		self.assertEqual((row.holat, row.manzil, row.soni), ("Oladi", "Toshkent shahri, Chilonzor tumani, 5-uy", 2))
		log = frappe.get_all("Menejer Xulosasi", filters={"murojaat": lead}, fields=["natija", "izoh", "kanal"])
		self.assertEqual(len(log), 1)
		self.assertEqual((log[0].natija, log[0].kanal), ("Oladi", "Qo‘ng‘iroq"))
		self.assertIn("AI qo‘ng‘iroq", log[0].izoh)
		self.assertIn("(tasdiqlangan)", log[0].izoh)

	def test_manager_confirmation_marks_lead_ordered(self):
		lead = self.lead()
		doc = self.call(lead)
		r = api.tasdiqlash(doc.name, soni=3, manzil="Toshkent shahri, Yunusobod tumani, 7-uy")
		self.assertEqual(r["ok"], True)
		row = frappe.db.get_value("Murojaat", lead, ["holat", "manzil", "soni"], as_dict=True)
		self.assertEqual((row.holat, row.soni, row.manzil), ("Buyurtma berdi", 3, "Toshkent shahri, Yunusobod tumani, 7-uy"))
		self.assertEqual(frappe.db.get_value(DT, doc.name, "tasdiqlandi"), 1)
		with self.assertRaises(frappe.ValidationError):
			api.tasdiqlash(doc.name)  # ikkinchi marta — yo'q

	def test_simulation_never_touches_lead(self):
		lead = self.lead()
		doc = self.call(lead, simulyatsiya=1)
		api.tasdiqlash(doc.name)
		self.assertEqual(frappe.db.get_value("Murojaat", lead, "holat"), "Yangi")

	def test_browser_test_result_goes_to_lead_but_simulation_does_not(self):
		# 2026-12-20: brauzer sinovida «indinga qo'ng'iroq qiling» deyildi — Sotuv panelida «Keyinroq»da ko'rinmadi
		self.assertTrue(ishchi.murojaatga_yozilsin(frappe._dict(brauzer=1, simulyatsiya=0)))
		self.assertTrue(ishchi.murojaatga_yozilsin(frappe._dict(brauzer=0, simulyatsiya=0)))
		self.assertFalse(ishchi.murojaatga_yozilsin(frappe._dict(brauzer=0, simulyatsiya=1)))

	def test_browser_call_confirmed_by_manager_marks_lead(self):
		lead = self.lead()
		doc = self.call(lead, brauzer=1)
		api.tasdiqlash(doc.name)
		self.assertEqual(frappe.db.get_value("Murojaat", lead, "holat"), "Buyurtma berdi")

	def test_lead_card_lists_ai_calls(self):
		lead = self.lead()
		doc = self.call(lead, tahlil_xulosa="Mijoz 2 dona oladi, manzil tasdiqlandi.")
		row, = [c for c in m.get_lead(lead)["ai_calls"] if c.name == doc.name]
		self.assertEqual((row.natija, row.tahlil_xulosa, row.tasdiqlandi), ("Oladi", "Mijoz 2 dona oladi, manzil tasdiqlandi.", 0))

	def test_no_answer_result_is_not_confirmable(self):
		doc = self.call(self.lead(), natija="Olmaydi")
		with self.assertRaises(frappe.ValidationError):
			api.tasdiqlash(doc.name)


class TestQoidalar(Base):
	def test_disabled_settings_block_real_call(self):
		self.settings(yoqilgan=0)
		with self.assertRaises(frappe.ValidationError) as ctx:
			api.boshlash(telefon="+998 90 111 22 33", shop=self.shop)
		self.assertIn("o‘chirilgan", str(ctx.exception))

	def test_browser_test_needs_openai_key(self):
		frappe.db.delete("__Auth", {"doctype": ishchi.SETTINGS, "fieldname": "openai_api_kalit"})
		self.assertEqual(api.holat()["brauzer_kamchiliklar"][0][:6], "OpenAI")
		with self.assertRaises(frappe.ValidationError):
			api.brauzer_boshlash(sdp="v=0", shop=self.shop)

	def test_settings_panel_keeps_secret_when_left_blank(self):
		api.sozlamalarni_saqlash({"openai_api_kalit": "sk-test-1", "rejim": "Sinov"})
		api.sozlamalarni_saqlash({"openai_api_kalit": "", "maks_daqiqa": 6})
		s = api.sozlamalar()
		self.assertTrue(s["openai_api_kalit_bor"])
		self.assertNotIn("openai_api_kalit", s)
		self.assertEqual(ishchi.cfg()["openai_api_kalit"], "sk-test-1")


class TestTuzatishlar(Base):
	"""Foydalanuvchi topgan xatolar (2026-11-20)."""

	def test_long_openai_key_is_saved_whole(self):
		# OpenAI loyiha kalitlari (sk-proj-…) ~164 belgi — maydon 140 da kesib, kalit «Incorrect API key» berardi
		for f in ("openai_api_kalit", "sip_parol"):
			self.assertGreaterEqual(frappe.get_meta(ishchi.SETTINGS).get_field(f).length or 0, 300, f)
		key = "sk-proj-" + "A1b2" * 40
		api.sozlamalarni_saqlash({"openai_api_kalit": key})
		self.assertEqual(ishchi.cfg()["openai_api_kalit"], key)

	def test_simulation_rejects_mistyped_phone(self):
		# «+9998011026» (998 o'rniga 999) simulyatsiyada ham qabul qilinmasin
		with self.assertRaises(frappe.ValidationError):
			api.boshlash(telefon="+9998011026", shop=self.shop, simulyatsiya=1)

	def test_settings_reject_browser_autofilled_login(self):
		# 2026-12-14: Firefox ⚙ Sozlash oynasiga CRM logini (Administrator + parol) ni Twilio SID/token va SIP
		# login/parol maydonlariga o'zi to'ldirgan va u saqlangan — bunday qiymatlar qabul qilinmasin
		for values in ({"twilio_account_sid": "Administrator"}, {"sip_login": frappe.session.user}):
			with self.assertRaises(frappe.ValidationError, msg=values):
				api.sozlamalarni_saqlash(values)
		with self.assertRaises(frappe.ValidationError):
			api.twilio_sozlash(account_sid="Administrator", auth_token="x")
		api.sozlamalarni_saqlash({"twilio_account_sid": " " + SID + " ", "sip_login": "aiqongiroq"})
		self.assertEqual((ishchi.cfg()["twilio_account_sid"], ishchi.cfg()["sip_login"]), (SID, "aiqongiroq"))

	def test_murojaat_shop_hidden_and_not_required_on_new_form(self):
		# yagona kompaniya: do'kon formada ko'rinmaydi va majburiy emas (server «Asosiy do'kon»dan to'ldiradi)
		df = frappe.get_meta("Murojaat").get_field("shop")
		self.assertTrue(df.hidden)
		self.assertFalse(df.reqd)


SID = "AC" + "0" * 32
NATIJA = {"sip_host": "aiq-00000000.pstn.twilio.com", "sip_port": 5061, "sip_login": "aiqongiroq",
          "sip_parol": "Parol-Aa1-xyz123", "chiquvchi_raqam": "+14155550100", "trunk_sid": "TK1",
          "qadamlar": ["Trunk yaratildi"], "ogohlantirishlar": []}


class TestTwilioSozlash(Base):
	def run_setup(self, result=None, error=None, **kw):
		with mock.patch.object(twilio_sozla, "sozla", side_effect=error, return_value=result) as m:
			return api.twilio_sozlash(**kw), m

	def test_fills_sip_settings_and_keeps_password_secret(self):
		r, m = self.run_setup(dict(NATIJA), account_sid=SID, auth_token="tok-1")
		self.assertTrue(r["ok"])
		self.assertNotIn("sip_parol", r)
		self.assertEqual(r["chiquvchi_raqam"], "+14155550100")
		c = ishchi.cfg()
		self.assertEqual((c["sip_host"], c["sip_port"], c["sip_login"], c["sip_parol"], c["chiquvchi_raqam"]),
		                 ("aiq-00000000.pstn.twilio.com", 5061, "aiqongiroq", "Parol-Aa1-xyz123", "+14155550100"))
		self.assertEqual((c["twilio_account_sid"], c["twilio_auth_token"]), (SID, "tok-1"))
		self.assertEqual(m.call_args.args[:2], (SID, "tok-1"))

	def test_blank_token_reuses_saved_one(self):
		self.run_setup(dict(NATIJA), account_sid=SID, auth_token="tok-1")
		_, m = self.run_setup(dict(NATIJA), account_sid="", auth_token="")
		self.assertEqual(m.call_args.args[:2], (SID, "tok-1"))

	def test_without_credentials_explains(self):
		# Saytda haqiqiy Twilio kalitlari saqlangan bo'lishi mumkin: test hech qachon Twilio'ga bormasin
		self.settings(twilio_account_sid="")
		with mock.patch.object(twilio_sozla, "sozla") as m, self.assertRaises(frappe.ValidationError):
			api.twilio_sozlash(account_sid="", auth_token="")
		m.assert_not_called()

	def test_verify_phone_uses_saved_credentials(self):
		self.run_setup(dict(NATIJA), account_sid=SID, auth_token="tok-1")
		with mock.patch.object(twilio_sozla, "tasdiqlash", return_value={"kod": "482915", "telefon": "+998998011026",
		                                                               "tasdiqlangan": False}) as m:
			r = api.twilio_raqam_tasdiqlash(telefon="+998 99 801 10 26")
		self.assertEqual(m.call_args.args, (SID, "tok-1", "+998 99 801 10 26"))
		self.assertEqual(r["kod"], "482915")

	def test_verify_phone_twilio_error_is_returned(self):
		self.run_setup(dict(NATIJA), account_sid=SID, auth_token="tok-1")
		with mock.patch.object(twilio_sozla, "tasdiqlash", side_effect=twilio_sozla.TwilioError("Telefon raqam noto‘g‘ri")):
			r = api.twilio_raqam_tasdiqlash(telefon="12")
		self.assertEqual((r["ok"], r["xabar"]), (False, "Telefon raqam noto‘g‘ri"))

	def test_needs_number_flag_and_nothing_changed(self):
		self.settings(sip_host="")
		r, _ = self.run_setup(error=twilio_sozla.TwilioError("Raqam yo‘q", raqam_kerak=True), account_sid=SID, auth_token="t")
		self.assertEqual((r["ok"], r["raqam_kerak"]), (False, True))
		self.assertFalse(ishchi.cfg()["sip_host"])

	def test_buy_flag_is_passed(self):
		_, m = self.run_setup(dict(NATIJA), account_sid=SID, auth_token="t", raqam_sotib_ol=1)
		self.assertTrue(m.call_args.kwargs["sotib_ol"])

	def test_only_admin(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			api.twilio_sozlash(account_sid=SID, auth_token="t")


class TestAvto(Base):
	def test_new_lead_gets_one_automatic_call(self):
		self.settings(yoqilgan=1, avto_qongiroq=1, rejim="Ishchi", ish_vaqti_boshi="00:00:00", ish_vaqti_oxiri="23:59:59",
		              bir_vaqtda=5, avto_kechikish_daqiqa=2, sip_host="x.pstn.twilio.com", sip_login="u",
		              chiquvchi_raqam="+14155550100")
		cfg = frappe.get_single(ishchi.SETTINGS)
		cfg.openai_api_kalit, cfg.sip_parol = "sk-x", "p"
		cfg.save()
		lead = self.lead()
		frappe.db.set_value("Murojaat", lead, "creation", add_to_date(now_datetime(), minutes=-10), update_modified=False)
		started = []
		with mock.patch.object(ishchi, "enqueue", side_effect=started.append):
			avto.avtomatik()
			avto.avtomatik()
		mine = frappe.get_all(DT, filters={"murojaat": lead}, fields=["name", "avto", "holat"])
		self.assertEqual(len(mine), 1)
		self.assertEqual((mine[0].avto, mine[0].holat), (1, "Navbatda"))
		self.assertIn(mine[0].name, started)


class TestGemini(Base):
	"""Gemini bilan brauzer sinovi: brauzer Gemini'ga o'zi ulanadi, server faqat token beradi, asboblarni bajaradi
	va transkript/natija/yozuvni saqlaydi."""

	KEY = "AIza-test-key-0123456789"

	def setUp(self):
		super().setUp()
		api.sozlamalarni_saqlash({"gemini_api_kalit": self.KEY})
		from sotuv_crm.ai_qongiroq import tahlil

		patcher = mock.patch.object(tahlil, "navbatga_qoy")  # haqiqiy fon ishi yaratilmasin
		patcher.start()
		self.addCleanup(patcher.stop)

	def start(self, **kw):
		with mock.patch.object(gemini_live, "token", return_value="auth_tokens/bir-martalik") as m:
			r = api.gemini_boshlash(shop=self.shop, **kw)
		return r, m

	def connected(self, **kw):
		r, _ = self.start(**kw)
		api.gemini_ulandi(r["name"])
		return r["name"]

	def test_browser_gets_one_time_token_never_the_key(self):
		r, m = self.start(ism="Dilnoza")
		self.assertEqual(r["token"], "auth_tokens/bir-martalik")
		self.assertNotIn(self.KEY, json.dumps(r))
		self.assertEqual(m.call_args_list[0].args[0], self.KEY)
		self.assertIn("Dilnoza", json.dumps(m.call_args_list[0].args[1], ensure_ascii=False))  # ko'rsatma tokenga qulflanadi
		self.assertIn("Dilnoza", r["salom"])
		self.assertTrue(r["url"].startswith("wss://"))
		doc = frappe.get_doc(DT, r["name"])
		self.assertEqual((doc.brauzer, doc.provayder, doc.holat), (1, "Gemini", "Navbatda"))

	def test_needs_gemini_key(self):
		frappe.db.delete("__Auth", {"doctype": ishchi.SETTINGS, "fieldname": "gemini_api_kalit"})
		self.assertTrue(api.holat()["gemini_kamchiliklar"])
		with self.assertRaises(frappe.ValidationError):
			api.gemini_boshlash(shop=self.shop)

	def test_token_error_is_shown_and_call_marked_failed(self):
		with mock.patch.object(gemini_live, "token", side_effect=gemini_live.GeminiError("Gemini API kaliti noto‘g‘ri")):
			with self.assertRaises(frappe.ValidationError) as ctx:
				api.gemini_boshlash(shop=self.shop)
		self.assertIn("kaliti noto‘g‘ri", str(ctx.exception))
		last = frappe.get_all(DT, filters={"provayder": "Gemini"}, fields=["holat", "xato"], order_by="creation desc", limit=1)[0]
		self.assertEqual(last.holat, "Xato")
		self.assertIn("kaliti noto‘g‘ri", last.xato)

	def test_transcript_tools_and_finish(self):
		name = self.connected(ism="Dilnoza")
		self.assertEqual(frappe.db.get_value(DT, name, "holat"), "Gaplashmoqda")
		api.gemini_gaplar(name, json.dumps([{"kim": "ai", "matn": "Assalomu", "ms": 100},
		                                    {"kim": "ai", "matn": " alaykum!", "ms": 400},
		                                    {"kim": "mijoz", "matn": "Salom", "ms": 3000}]))
		self.assertEqual(frappe.db.get_value(DT, name, "transkript"), "AI: Assalomu alaykum!\nMijoz: Salom")
		# Manzil ikki HTTP so'rovda aytiladi — oldingi qismlar unutilmaydi
		first = api.gemini_asbob(name, "manzilni_saqlash", json.dumps({"viloyat": "Toshkent shahri", "tuman": "Chilonzor tumani"}))
		self.assertFalse(first["natija"]["ok"])
		second = api.gemini_asbob(name, "manzilni_saqlash", {"kocha": "Qatortol", "uy": "12"})
		self.assertTrue(second["natija"]["ok"], second)
		self.assertIn("Toshkent shahri, Chilonzor tumani", second["natija"]["toliq"])
		self.assertTrue(api.gemini_asbob(name, "manzilni_tasdiqlash", {})["natija"]["ok"])
		self.assertTrue(api.gemini_asbob(name, "natijani_saqlash", {"natija": "Oladi", "soni": 2, "xulosa": "2 dona"})["natija"]["ok"])
		end = api.gemini_asbob(name, "qongiroqni_tugatish", {"sabab": "xayrlashdi"})
		self.assertTrue(end["tugatish"])
		self.assertEqual([j["asbob"] for j in json.loads(frappe.db.get_value(DT, name, "jurnal"))],
		                 ["manzilni_saqlash", "manzilni_saqlash", "manzilni_tasdiqlash", "natijani_saqlash", "qongiroqni_tugatish"])
		api.gemini_tugadi(name, sabab="AI tugatdi", kirish_token=12000, chiqish_token=30000,
		                  yozuv=base64.b64encode(b"\x1aE\xdf\xa3 webm").decode())
		doc = frappe.get_doc(DT, name)
		self.assertEqual((doc.holat, doc.natija, doc.soni, doc.manzil_tasdiqlandi, doc.tugash_sababi),
		                 ("Tugadi", "Oladi", 2, 1, "AI tugatdi"))
		self.assertTrue(doc.yozuv and doc.yozuv_manba == "Brauzer (Gemini)")
		self.assertTrue(frappe.db.exists("File", {"file_url": doc.yozuv}))
		self.assertGreater(doc.narx, 0)
		self.assertEqual((doc.backend_kirish_token, doc.backend_chiqish_token), (12000, 30000))

	def test_recording_is_queued_for_gemini_analysis(self):
		from sotuv_crm.ai_qongiroq import tahlil

		name = self.connected()
		with mock.patch.object(tahlil, "navbatga_qoy") as q:
			api.gemini_tugadi(name, sabab="AI tugatdi", yozuv=base64.b64encode(b"\x1aE\xdf\xa3 webm").decode())
		q.assert_called_once_with(name)
		name = self.connected()
		with mock.patch.object(tahlil, "navbatga_qoy") as q:  # yozuvsiz yakun — tahlil kerak emas
			api.gemini_tugadi(name, sabab="AI tugatdi")
		q.assert_not_called()

	def test_bad_tool_args_go_back_to_ai_as_error(self):
		name = self.connected()
		res = api.gemini_asbob(name, "natijani_saqlash", {"natija": "Oladi", "soni": "ikki"})
		self.assertIn("xato", res["natija"])
		self.assertIn("xato", api.gemini_asbob(name, "yoq_asbob", {})["natija"])

	def test_finished_call_rejects_events_and_finish_is_idempotent(self):
		name = self.connected()
		api.gemini_tugadi(name, sabab="Admin to‘xtatdi")
		with self.assertRaises(frappe.ValidationError):
			api.gemini_asbob(name, "qongiroqni_tugatish", {})
		api.gemini_tugadi(name, sabab="ikkinchi marta")
		self.assertEqual(frappe.db.get_value(DT, name, "tugash_sababi"), "Admin to‘xtatdi")

	def test_recording_extension_follows_browser_format_from_whitelist(self):
		# Chrome — webm, Safari — mp4; boshqa narsa (masalan, .html) qabul qilinmaydi
		for ext, expected in (("mp4", ".mp4"), ("html", ".webm")):
			name = self.connected()
			# har xil tarkib: Frappe bir xil tarkibli faylni qayta ishlatadi (eski kengaytma bilan)
			api.gemini_tugadi(name, sabab="x", yozuv=base64.b64encode(f"audio-{ext}".encode()).decode(), yozuv_ext=ext)
			url = frappe.db.get_value(DT, name, "yozuv")
			self.assertTrue(url.endswith(expected), url)

	def test_broken_recording_does_not_lose_the_result(self):
		# Buzilgan base64 yoki juda katta yozuv — yozuvsiz bo'lsa ham sinov yakuni saqlanadi
		for yozuv in ("bu-base64-emas!", "A" * (api.YOZUV_MAKS * 2)):
			name = self.connected()
			api.gemini_tugadi(name, sabab="AI tugatdi", yozuv=yozuv)
			doc = frappe.get_doc(DT, name)
			self.assertEqual((doc.holat, doc.tugash_sababi, doc.yozuv), ("Tugadi", "AI tugatdi", None))

	def test_gemini_browser_result_goes_to_lead(self):
		lead = self.lead()
		name = self.connected(murojaat=lead)
		api.gemini_asbob(name, "natijani_saqlash", {"natija": "Keyinroq", "keyingi_qongiroq": "2099-01-02",
		                                            "xulosa": "Indinga qo'ng'iroq qilinadi"})
		api.gemini_tugadi(name, sabab="AI tugatdi")
		row = frappe.db.get_value("Murojaat", lead, ["holat", "keyingi_qongiroq"], as_dict=True)
		self.assertEqual((row.holat, str(row.keyingi_qongiroq)), ("Keyinroq", "2099-01-02"))

	def test_stop_button_closes_gemini_call_on_server(self):
		# Sahifadagi «To'xtatish» (boshqa oynadan bo'lsa ham): server yakunlaydi, sinov brauzeri realtime'dan bilib uziladi
		name = self.connected()
		api.toxtatish(name)
		doc = frappe.get_doc(DT, name)
		self.assertEqual((doc.holat, doc.tugash_sababi), ("Tugadi", "Admin to‘xtatdi"))

	def test_never_connected_is_error(self):
		r, _ = self.start()
		api.gemini_tugadi(r["name"], xato="Gemini ulanmadi: 1008 Quota exceeded")
		doc = frappe.get_doc(DT, r["name"])
		self.assertEqual(doc.holat, "Xato")
		self.assertIn("Quota", doc.xato)

	def test_openai_call_is_not_driven_by_gemini_endpoints(self):
		doc = frappe.get_doc({"doctype": DT, "holat": "Gaplashmoqda", "brauzer": 1, "shop": self.shop,
		                      "boshlagan": "Administrator"}).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			api.gemini_asbob(doc.name, "qongiroqni_tugatish", {})

	def test_settings_keep_gemini_key_secret(self):
		s = api.sozlamalar()
		self.assertTrue(s["gemini_api_kalit_bor"])
		self.assertNotIn("gemini_api_kalit", s)
		self.assertEqual(ishchi.cfg()["gemini_api_kalit"], self.KEY)
		self.assertGreaterEqual(frappe.get_meta(ishchi.SETTINGS).get_field("gemini_api_kalit").length or 0, 300)

	def test_guest_cannot_start(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			api.gemini_boshlash(shop=self.shop)
