"""AI qo'ng'iroq yozuvini Gemini bilan tahlil qilish (tahlil.py): navbatga qo'yish, JSON -> maydonlar, 429, xato,
idempotentlik, Murojaat izohi, qayta ishga tushirish ruxsati. Gemini'ga haqiqiy so'rov yo'q — http soxta."""

import json
import os
import types
from unittest import mock

import frappe
from frappe.tests import UnitTestCase

from sotuv_crm.ai_qongiroq import api, ishchi, tahlil
from sotuv_crm.sotuv import stt

DT = "AI Qongiroq"
SOZLAMA = types.SimpleNamespace(ai_yoqilgan=1, gemini_model="gemini-test", zaxira_model="", stt_til="uz")
JAVOB = {
	"gaplar": [{"kim": "AI", "matn": "Assalomu alaykum!"}, {"kim": "Mijoz", "matn": "Salom, ikkita olaman."}],
	"xulosa": "Mijoz 2 dona olmoqchi. Manzil aytildi. Menejer tasdiqlaydi.",
}


def gemini_javob(data, status=200):
	r = mock.Mock(status_code=status, text=json.dumps(data))
	r.json.return_value = data if status != 200 else {"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}]}
	return r


class Base(UnitTestCase):
	def setUp(self):
		self._oldingi_fayllar = frappe.get_all("File", filters={"attached_to_doctype": DT}, pluck="name")
		self._oldingi_urllar = set(frappe.get_all("File", pluck="file_url"))
		frappe.set_user("Administrator")
		self._cache_get = type(frappe.cache).get_value.__get__(frappe.cache)
		self.shop = frappe.db.get_value("Shop", {}, "name", order_by="creation asc")
		if not self.shop:
			self.skipTest("Do'kon yo'q")
		for p in (
			mock.patch.object(frappe.db, "commit", lambda *a, **k: None),
			mock.patch.object(stt, "settings", return_value=SOZLAMA),
			mock.patch.object(stt, "api_key", return_value="test-kalit"),
			mock.patch.object(stt, "set_pause"),  # kesh: faqat pauza kaliti soxta, boshqalari — haqiqiy
			mock.patch.object(frappe.cache, "get_value", side_effect=self.cache_get),
		):
			p.start()
			self.addCleanup(p.stop)

	pause = None

	def cache_get(self, key, *a, **k):
		return self.pause if key == stt.PAUSE_KEY else self._cache_get(key, *a, **k)

	def tearDown(self):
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

	def qongiroq(self, yozuv=True, **kw):
		doc = frappe.get_doc({
			"doctype": DT, "holat": "Tugadi", "shop": self.shop, "mijoz_ismi": "Dilnoza", "telefon": "+998 90 111 22 33",
			"transkript": "AI: Assalomu alaykum!", **kw,
		}).insert(ignore_permissions=True)
		if yozuv:
			f = frappe.get_doc({
				"doctype": "File", "file_name": f"{doc.name}.wav", "is_private": 1, "content": b"RIFFfakewav",
				"attached_to_doctype": DT, "attached_to_name": doc.name, "attached_to_field": "yozuv",
			}).save(ignore_permissions=True)
			frappe.db.set_value(DT, doc.name, "yozuv", f.file_url)
		return doc.name

	def holat(self, name):
		return frappe.db.get_value(DT, name, ["tahlil_holat", "tahlil_transkript", "tahlil_xulosa", "tahlil_model", "tahlil_xato"],
		                           as_dict=True)


class FakeJarayon:
	def finish(self, path):
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "wb") as f:
			f.write(b"RIFFfakewav")
		return path


class TestNavbat(Base):
	def yakunla(self, **kw):
		name = self.qongiroq(yozuv=False, holat="Gaplashmoqda", **kw)
		with mock.patch.object(frappe, "enqueue") as enq:
			ishchi.yakunla(name, FakeJarayon(), {}, None)
		return name, enq

	def test_real_browser_call_with_recording_is_queued(self):
		name, enq = self.yakunla(brauzer=1)
		self.assertEqual(self.holat(name).tahlil_holat, "Navbatda")
		kw = enq.call_args
		self.assertEqual(kw.args[0], "sotuv_crm.ai_qongiroq.tahlil.tahlil_qil")
		self.assertEqual((kw.kwargs["name"], kw.kwargs["queue"], kw.kwargs["enqueue_after_commit"]), (name, "long", True))

	def test_simulation_is_not_queued(self):
		name, enq = self.yakunla(simulyatsiya=1)
		self.assertFalse(self.holat(name).tahlil_holat)
		enq.assert_not_called()

	def test_not_queued_without_gemini_config(self):
		with mock.patch.object(stt, "api_key", return_value=None), mock.patch.object(tahlil, "kalit", return_value=None):
			name, enq = self.yakunla(brauzer=1)
		self.assertFalse(self.holat(name).tahlil_holat)
		enq.assert_not_called()

	def test_ai_yoqilgan_flag_does_not_gate_analysis(self):
		with mock.patch.object(stt, "settings", return_value=types.SimpleNamespace(**{**vars(SOZLAMA), "ai_yoqilgan": 0})):
			name, enq = self.yakunla(brauzer=1)
		self.assertEqual(self.holat(name).tahlil_holat, "Navbatda")
		enq.assert_called_once()

	def test_key_falls_back_to_ai_settings(self):
		with mock.patch.object(stt, "api_key", return_value=None), \
		     mock.patch("frappe.utils.password.get_decrypted_password", return_value="ai-kalit") as g:
			self.assertEqual(tahlil.kalit(), "ai-kalit")
		self.assertEqual(g.call_args.args[0], "AI Qongiroq Sozlamalari")
		self.assertEqual(g.call_args.args[2], "gemini_api_kalit")
		with mock.patch.object(stt, "api_key", return_value="tel-kalit"):
			self.assertEqual(tahlil.kalit(), "tel-kalit")  # Telefoniya kaliti ustun

	def test_blocker_reason_is_clear(self):
		with mock.patch.object(tahlil, "kalit", return_value=None):
			self.assertIn("Gemini API kalit kiritilmagan", " ".join(tahlil.sabablar()))

	def test_queued_even_while_quota_paused(self):
		self.pause = "12:30"
		name, enq = self.yakunla(brauzer=1)
		self.assertEqual(self.holat(name).tahlil_holat, "Navbatda")  # pauza tugagach cron oladi

	def test_no_recording_no_queue(self):
		with mock.patch.object(FakeJarayon, "finish", return_value=None):
			name, enq = self.yakunla(brauzer=1)
		self.assertFalse(self.holat(name).tahlil_holat)


class TestMime(Base):
	def test_mime_follows_extension(self):
		for url, expected in (("/private/files/A.webm", "audio/webm"), ("/p/A.ogg", "audio/ogg"), ("/p/A.mp4", "audio/mp4"),
		                      ("/p/A.WAV", "audio/wav"), ("/p/A", "audio/wav")):
			self.assertEqual(tahlil.mime(url), expected)

	def test_webm_recording_is_sent_as_webm_with_fallback_key(self):
		name = self.qongiroq(yozuv=False, tahlil_holat="Navbatda")
		f = frappe.get_doc({"doctype": "File", "file_name": f"{name}.webm", "is_private": 1, "content": b"webm-bytes",
		                    "attached_to_doctype": DT, "attached_to_name": name, "attached_to_field": "yozuv"}).save(ignore_permissions=True)
		frappe.db.set_value(DT, name, "yozuv", f.file_url)
		ok = ({"gaplar": [{"kim": "AI", "matn": "x"}], "xulosa": "y"}, "gemini-test")
		with mock.patch.object(stt, "_ask", return_value=ok) as ask, mock.patch.object(tahlil, "kalit", return_value="zaxira-kalit"):
			tahlil.tahlil_qil(name)
		self.assertEqual(ask.call_args.args[1], "audio/webm")
		self.assertEqual(ask.call_args.kwargs["key"], "zaxira-kalit")
		self.assertEqual(self.holat(name).tahlil_holat, "Tayyor")


def _wav(seconds, sr=24000):
	import io, math, wave
	from array import array
	buf = io.BytesIO()
	with wave.open(buf, "wb") as w:
		w.setnchannels(2)
		w.setsampwidth(2)
		w.setframerate(sr)
		w.writeframes(array("h", [int(3000 * math.sin(i / 7)) for i in range(sr * seconds * 2)]).tobytes())
	return buf.getvalue()


class TestKattaYozuv(Base):
	"""AIQ-2026-00195: 4 daqiqalik qo'ng'iroq yozuvi (22 MB WAV) «Fayl juda katta» bo'lib tahlil qilinmadi."""

	def attach(self, content):
		name = self.qongiroq(yozuv=False, tahlil_holat="Navbatda")
		f = frappe.get_doc({"doctype": "File", "file_name": f"{name}.wav", "is_private": 1, "content": content,
		                    "attached_to_doctype": DT, "attached_to_name": name, "attached_to_field": "yozuv"}).save(ignore_permissions=True)
		frappe.db.set_value(DT, name, "yozuv", f.file_url)
		return name

	def test_large_wav_is_compressed_to_stereo_ogg(self):
		wav = _wav(3)
		name = self.attach(wav)
		ok = ({"gaplar": [{"kim": "AI", "matn": "x"}], "xulosa": "y"}, "gemini-test")
		with mock.patch.object(stt, "MAX_INLINE", len(wav) - 1), mock.patch.object(stt, "_ask", return_value=ok) as ask:
			tahlil.tahlil_qil(name)
		content, m = ask.call_args.args[:2]
		self.assertEqual(m, "audio/ogg")
		self.assertTrue(content.startswith(b"OggS"))
		self.assertLess(len(content), len(wav) // 4)
		self.assertEqual(self.holat(name).tahlil_holat, "Tayyor")

	def test_compression_failure_still_reports_size(self):
		name = self.attach(_wav(1))
		with mock.patch.object(stt, "MAX_INLINE", 10), mock.patch.object(tahlil, "ixcham", return_value=None), \
		     mock.patch.object(stt, "_ask") as ask:
			tahlil.tahlil_qil(name)
		ask.assert_not_called()
		self.assertIn("juda katta", self.holat(name).tahlil_xato)


class TestTahlil(Base):
	def run_tahlil(self, name, response=None, **kw):
		with mock.patch("sotuv_crm.telegram_bot.http.post", return_value=response or gemini_javob(JAVOB)) as post:
			result = tahlil.tahlil_qil(name, **kw)
		return result, post

	def test_json_is_parsed_into_fields(self):
		name = self.qongiroq(tahlil_holat="Navbatda")
		result, post = self.run_tahlil(name)
		h = self.holat(name)
		self.assertEqual(h.tahlil_holat, "Tayyor")
		self.assertEqual(h.tahlil_transkript, "AI: Assalomu alaykum!\nMijoz: Salom, ikkita olaman.")
		self.assertEqual(h.tahlil_xulosa, JAVOB["xulosa"])
		self.assertEqual(h.tahlil_model, "gemini-test")
		self.assertFalse(h.tahlil_xato)
		body = post.call_args.kwargs["json"]
		parts = body["contents"][0]["parts"]
		self.assertEqual(parts[1]["inline_data"]["mime_type"], "audio/wav")
		self.assertIn("AI: Assalomu alaykum!", parts[0]["text"])  # OpenAI transkripti ishora sifatida
		self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
		self.assertIn("responseSchema", body["generationConfig"])

	def test_rate_limit_keeps_queued(self):
		name = self.qongiroq(tahlil_holat="Navbatda")
		result, _ = self.run_tahlil(name, gemini_javob({"error": {"message": "quota"}}, status=429))
		self.assertTrue(result.get("pause"))
		self.assertEqual(self.holat(name).tahlil_holat, "Navbatda")

	def test_bad_json_is_error(self):
		name = self.qongiroq(tahlil_holat="Navbatda")
		r = mock.Mock(status_code=200)
		r.json.return_value = {"candidates": [{"content": {"parts": [{"text": "bu json emas"}]}}]}
		self.run_tahlil(name, r)
		h = self.holat(name)
		self.assertEqual(h.tahlil_holat, "Xato")
		self.assertTrue(h.tahlil_xato)

	def test_server_error_is_error(self):
		name = self.qongiroq(tahlil_holat="Navbatda")
		self.run_tahlil(name, gemini_javob({"error": {"message": "x"}}, status=400))
		self.assertEqual(self.holat(name).tahlil_holat, "Xato")

	def test_ready_is_skipped_unless_forced(self):
		name = self.qongiroq(tahlil_holat="Tayyor", tahlil_xulosa="eski")
		_, post = self.run_tahlil(name)
		post.assert_not_called()
		self.assertEqual(self.holat(name).tahlil_xulosa, "eski")
		_, post = self.run_tahlil(name, force=True)
		post.assert_called()
		self.assertEqual(self.holat(name).tahlil_xulosa, JAVOB["xulosa"])

	def test_missing_recording_is_error(self):
		name = self.qongiroq(yozuv=False, tahlil_holat="Navbatda")
		self.run_tahlil(name)
		self.assertEqual(self.holat(name).tahlil_holat, "Xato")

	def test_cron_picks_queued_rows_and_stops_on_pause(self):
		a = self.qongiroq(tahlil_holat="Navbatda")
		b = self.qongiroq(tahlil_holat="Tayyor")
		with mock.patch("sotuv_crm.telegram_bot.http.post", return_value=gemini_javob(JAVOB)):
			tahlil.navbat(limit=5)
		self.assertEqual(self.holat(a).tahlil_holat, "Tayyor")
		self.assertEqual(self.holat(b).tahlil_xulosa, None)


class TestMurojaatIzohi(Base):
	def izohlar(self, lead, name=None):
		filters = {"reference_doctype": "Murojaat", "reference_name": lead, "comment_type": "Comment",
		           "content": ["like", "%" + (name or "Gemini") + "%"]}
		return frappe.get_all("Comment", filters=filters, pluck="content")

	def test_summary_comment_added_once(self):
		lead = frappe.db.get_value("Murojaat", {}, "name")
		if not lead:
			self.skipTest("Murojaat yo'q")
		name = self.qongiroq(tahlil_holat="Navbatda", murojaat=lead)
		with mock.patch("sotuv_crm.telegram_bot.http.post", return_value=gemini_javob(JAVOB)):
			tahlil.tahlil_qil(name)
			tahlil.tahlil_qil(name, force=True)
		izohlar = self.izohlar(lead, name)
		self.assertEqual(len(izohlar), 1)
		self.assertIn("🤖 AI qo‘ng‘iroq xulosasi (Gemini): " + JAVOB["xulosa"], izohlar[0])

	def test_summary_comment_links_to_call_record(self):
		lead = frappe.db.get_value("Murojaat", {}, "name")
		if not lead:
			self.skipTest("Murojaat yo'q")
		name = self.qongiroq(tahlil_holat="Navbatda", murojaat=lead)
		self.run_tahlil_ok(name)
		izoh = self.izohlar(lead, name)[0]
		self.assertIn("Yozuvni eshitish va to‘liq suhbat:", izoh)
		self.assertIn("/ai-qongiroq/" + name, izoh)

	def test_summary_comment_is_html_escaped(self):
		lead = frappe.db.get_value("Murojaat", {}, "name")
		if not lead:
			self.skipTest("Murojaat yo'q")
		name = self.qongiroq(tahlil_holat="Navbatda", murojaat=lead)
		javob = dict(JAVOB, xulosa='Mijoz <img src=x onerror="alert(1)"> dedi')
		with mock.patch("sotuv_crm.telegram_bot.http.post", return_value=gemini_javob(javob)):
			tahlil.tahlil_qil(name)
		izoh = [c for c in self.izohlar(lead) if "Mijoz" in c and "dedi" in c][0]
		self.assertNotIn("<img", izoh)
		self.assertIn("&lt;img", izoh)

	def test_no_lead_no_comment(self):
		name = self.qongiroq(tahlil_holat="Navbatda")
		self.run_tahlil_ok(name)
		self.assertEqual(self.holat(name).tahlil_holat, "Tayyor")

	def run_tahlil_ok(self, name):
		with mock.patch("sotuv_crm.telegram_bot.http.post", return_value=gemini_javob(JAVOB)):
			tahlil.tahlil_qil(name)


class TestQaytaIshga(Base):
	def test_non_admin_denied(self):
		name = self.qongiroq(tahlil_holat="Xato")
		user = "tahlil-test@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "T", "send_welcome_email": 0}).insert(ignore_permissions=True)
		frappe.set_user(user)
		with self.assertRaises(frappe.PermissionError):
			tahlil.qayta_ishga_tushir(name)

	def test_admin_requeues(self):
		name = self.qongiroq(tahlil_holat="Xato", tahlil_xato="x")
		with mock.patch.object(frappe, "enqueue") as enq:
			r = tahlil.qayta_ishga_tushir(name)
		self.assertEqual(self.holat(name).tahlil_holat, "Navbatda")
		self.assertTrue(r["ok"])
		self.assertTrue(enq.call_args.kwargs["force"])
