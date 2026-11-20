"""AI qo'ng'iroq — sayt bilan: simulyatsiya ishchi orqali to'liq o'tadi, natija murojaatga yoziladi, menejer tasdig'i,
qoidalar va avtomatik qo'ng'iroq. commit o'chirib qo'yiladi — hamma o'zgarish tearDown'da qaytariladi."""

import os
from unittest import mock

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import add_to_date, now_datetime

from sotuv_crm.ai_qongiroq import api, avto, ishchi, twilio_sozla
from sotuv_crm.sotuv import murojaat as m

DT = "AI Qongiroq"
PHONE = "998901112233"


def _shop():
	return frappe.db.get_value("Shop", {}, "name", order_by="creation asc")


class Base(UnitTestCase):
	def setUp(self):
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
		for url in frappe.get_all("File", filters={"attached_to_doctype": DT}, pluck="file_url"):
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

	def test_test_calls_never_touch_lead(self):
		lead = self.lead()
		for flag in ("simulyatsiya", "brauzer"):
			doc = self.call(lead, **{flag: 1})
			api.tasdiqlash(doc.name)
		self.assertEqual(frappe.db.get_value("Murojaat", lead, "holat"), "Yangi")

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

	def test_murojaat_shop_can_be_chosen_on_new_form(self):
		# read_only + reqd bo'sh maydon yangi formada yashirin edi — «Do'kon is required», saqlab bo'lmasdi
		df = frappe.get_meta("Murojaat").get_field("shop")
		self.assertFalse(df.read_only)
		self.assertIn("__islocal", df.read_only_depends_on or "")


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
		with self.assertRaises(frappe.ValidationError):
			api.twilio_sozlash(account_sid="", auth_token="")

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
