"""«Aniq eshitish»: WAV tekshiruvi, Gemini so'rovi (soxta HTTP), xato xabarlari va endpoint ruxsatlari."""

import base64
import json
import struct
from unittest import mock

import frappe
from frappe.tests import UnitTestCase

from sotuv_crm.ai_qongiroq import api, eshitish, gemini_live, ishchi
from sotuv_crm.ai_qongiroq.tests.test_integratsiya import DT, Base
from sotuv_crm import telegram_bot

tg_http = telegram_bot.http


def wav(seconds=1.0, rate=16000, channels=1, bits=16):
	n = int(seconds * rate)
	data = b"\x00\x00" * n
	head = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * 2, 2, bits)
	        + b"data" + struct.pack("<I", len(data)))
	return head + data


def b64(data):
	return base64.b64encode(data).decode()


class Resp:
	def __init__(self, status, body):
		self.status_code, self._body, self.text = status, body, json.dumps(body)

	def json(self):
		return self._body


def reply(matn):
	return Resp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps({"matn": matn})}]}}]})


class TestWav(UnitTestCase):
	def test_accepts_16k_mono_up_to_20_seconds(self):
		self.assertAlmostEqual(eshitish.wav_tekshir(wav(1.5)), 1.5)
		self.assertAlmostEqual(eshitish.wav_tekshir(wav(20)), 20)

	def test_rejects_long_wrong_format_or_garbage(self):
		for bad in (wav(21), wav(1, rate=48000), wav(1, channels=2), b"RIFF" + b"x" * 100, b"", b"hello"):
			with self.assertRaises(frappe.ValidationError, msg=len(bad)):
				eshitish.wav_tekshir(bad)

	def test_thinking_only_for_documented_models(self):
		self.assertEqual(eshitish.thinking("gemini-3.8-flash"), {"thinkingConfig": {"thinkingLevel": "low"}})
		self.assertEqual(eshitish.thinking("gemini-3.1-flash-lite")["thinkingConfig"]["thinkingLevel"], "minimal")
		self.assertIsNone(eshitish.thinking("gemini-2.5-flash"))
		self.assertIsNone(eshitish.thinking("gemini-unknown"))

	def test_mode_defaults_to_accurate(self):
		self.assertEqual(eshitish.rejim({}), "aniq")
		self.assertEqual(eshitish.rejim({"gemini_eshitish": eshitish.ANIQ}), "aniq")
		self.assertEqual(eshitish.rejim({"gemini_eshitish": eshitish.TEZ}), "tez")


class TestYoz(UnitTestCase):
	KEY = "AIza-secret-key"

	def call(self, responses, savol="Qaysi telefonni xohlaysiz?", nomlar=("iPhone 18 Pro Max", "Samsung S26"), cfg=None):
		fake = mock.Mock(side_effect=responses)
		with mock.patch.object(tg_http, "post", fake):
			try:
				return eshitish.yoz(wav(1), savol, list(nomlar), cfg or {}, self.KEY), fake
			except Exception as e:
				return e, fake

	def test_prompt_has_vocabulary_audio_and_no_ai_question(self):
		(matn, model), fake = self.call([reply("Ha, albatta")])
		self.assertEqual((matn, model), ("Ha, albatta", eshitish.DEFAULT_MODEL))
		url, = fake.call_args.args
		body = fake.call_args.kwargs["json"]
		self.assertIn(f"{eshitish.DEFAULT_MODEL}:generateContent", url)
		self.assertEqual(fake.call_args.kwargs["headers"], {"x-goog-api-key": self.KEY})
		self.assertEqual(fake.call_args.kwargs["timeout"], eshitish.TIMEOUT)
		parts = body["contents"][0]["parts"]
		# AI'ning savoli BERILMAYDI: berilganda Flash aks-sado/shovqindan mijoz aytmagan «Yo'q»ni to'qidi (AIQ-00167)
		self.assertNotIn("Qaysi telefonni xohlaysiz?", parts[0]["text"])
		self.assertIn("AI agent ovozi", parts[0]["text"])
		# AIQ-2026-00170: «Murtinur ko'chasi» → «Murtazo», hatto «Ulug'bek MFY, Tinchlik ko'chasi» deb to'qildi
		self.assertIn("tanish yoki mashhur nomga almashtirma", parts[0]["text"])
		self.assertIn("iPhone 18 Pro Max; Samsung S26", parts[0]["text"])  # katalog nomlari
		self.assertIn("lotin", parts[0]["text"])
		# 2026-12-14 tajriba: lite model katalogdagi «17 Pro Max»ni ko'rib, mijozning «18 Pro Max»ini 17 deb yozdi
		self.assertIn("katalogga moslab o'zgartirma", parts[0]["text"])
		self.assertEqual(parts[1]["inline_data"]["mime_type"], "audio/wav")
		self.assertEqual(base64.b64decode(parts[1]["inline_data"]["data"]), wav(1))
		gen = body["generationConfig"]
		self.assertEqual(gen["responseMimeType"], "application/json")
		self.assertEqual(gen["responseSchema"]["required"], ["matn"])
		self.assertEqual(gen["thinkingConfig"], {"thinkingLevel": "minimal"})

	def test_noise_gives_empty_text(self):
		(matn, _m), _f = self.call([reply("")])
		self.assertEqual(matn, "")

	def test_configured_model_without_thinking_support_sends_no_thinking(self):
		(_r, model), fake = self.call([reply("ha")], cfg={"gemini_stt_model": "gemini-2.5-flash"})
		self.assertEqual(model, "gemini-2.5-flash")
		self.assertNotIn("thinkingConfig", fake.call_args.kwargs["json"]["generationConfig"])

	def test_retries_once_on_5xx(self):
		(res, _m), fake = self.call([Resp(503, {"error": {"message": "overloaded"}}), reply("Ha")])
		self.assertEqual(res, "Ha")
		self.assertEqual(fake.call_count, 2)

	def test_gives_up_after_second_5xx(self):
		err, fake = self.call([Resp(503, {"error": {"message": "x"}})] * 2)
		self.assertIsInstance(err, eshitish.stt.SttError)
		self.assertEqual(fake.call_count, 2)

	def test_missing_model_falls_back_to_default(self):
		(_r, model), fake = self.call([Resp(404, {"error": {"message": "nope"}}), reply("ok")], cfg={"gemini_stt_model": "gemini-x"})
		self.assertEqual(model, eshitish.DEFAULT_MODEL)
		self.assertIn("gemini-x:generateContent", fake.call_args_list[0].args[0])

	def test_quota_message_is_uzbek_and_key_is_not_leaked(self):
		err, fake = self.call([Resp(429, {"error": {"message": "Resource exhausted"}})])
		self.assertIn("kvota", str(err))
		self.assertEqual(fake.call_count, 1)  # 429 qayta urinilmaydi
		self.assertNotIn(self.KEY, str(err))

	def test_bad_key_message(self):
		err, _f = self.call([Resp(403, {"error": {"message": "API key not valid"}})])
		self.assertIn("kalit", str(err))


class TestEndpoint(Base):
	KEY = "AIza-test-key-0123456789"

	def setUp(self):
		super().setUp()
		api.sozlamalarni_saqlash({"gemini_api_kalit": self.KEY})
		from sotuv_crm.ai_qongiroq import tahlil

		p = mock.patch.object(tahlil, "navbatga_qoy")
		p.start()
		self.addCleanup(p.stop)
		with mock.patch.object(gemini_live, "token", return_value="auth_tokens/x"):
			r = api.gemini_boshlash(shop=self.shop)
		self.name_ = r["name"]
		api.gemini_ulandi(self.name_)
		frappe.cache.delete_value(f"aiq_eshit:{self.name_}")
		frappe.cache.delete_value(f"aiq_nomlar:{self.name_}")

	def ask(self, audio=None, responses=None, savol=None):
		fake = mock.Mock(side_effect=responses or [reply("Ha, albatta")])
		with mock.patch.object(tg_http, "post", fake):
			return api.gemini_eshit(self.name_, b64(wav(1)) if audio is None else audio, savol), fake

	def test_returns_text_and_start_reports_mode(self):
		with mock.patch.object(gemini_live, "token", return_value="auth_tokens/y") as m:
			r = api.gemini_boshlash(shop=self.shop)
		self.assertEqual(r["eshitish"], "aniq")
		self.assertNotIn("inputAudioTranscription", m.call_args_list[0].args[1])  # asosiy Live sessiya (birinchi token)
		res, fake = self.ask(savol="Nechta kerak?")
		self.assertEqual(res["matn"], "Ha, albatta")
		self.assertEqual(res["model"], eshitish.DEFAULT_MODEL)
		self.assertNotIn(self.KEY, json.dumps(res))
		self.assertNotIn("Nechta kerak?", fake.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"])  # AI savoli berilmaydi

	def test_noise_returns_empty(self):
		res, _f = self.ask(responses=[reply("")])
		self.assertEqual(res, {"matn": "", "model": eshitish.DEFAULT_MODEL, "ms": res["ms"]})

	def test_quota_returns_uzbek_error_without_raising(self):
		res, _f = self.ask(responses=[Resp(429, {"error": {"message": "quota"}})])
		self.assertEqual(res["matn"], "")
		self.assertIn("kvota", res["xato"])

	def test_rejects_oversize_and_bad_audio(self):
		with self.assertRaises(frappe.ValidationError):
			self.ask(audio=b64(wav(25)))
		with self.assertRaises(frappe.ValidationError):
			self.ask(audio="!!!not-base64!!!")
		with self.assertRaises(frappe.ValidationError):
			self.ask(audio=b64(b"not a wav at all, just text" * 3))

	def test_rate_limit(self):
		with mock.patch.object(eshitish, "LIMIT_N", 3):
			for _i in range(3):
				self.ask()
			with self.assertRaises(frappe.ValidationError):
				self.ask()

	def test_guest_and_non_gemini_and_finished_calls_are_refused(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			api.gemini_eshit(self.name_, b64(wav(1)))
		frappe.set_user("Administrator")
		other = frappe.get_doc({"doctype": DT, "holat": "Gaplashmoqda", "brauzer": 1, "shop": self.shop,
		                        "boshlagan": "Administrator"}).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			api.gemini_eshit(other.name, b64(wav(1)))
		api.gemini_tugadi(self.name_, sabab="Admin to‘xtatdi")
		with self.assertRaises(frappe.ValidationError):
			self.ask()

	def test_settings_are_saved_and_returned(self):
		api.sozlamalarni_saqlash({"gemini_eshitish": eshitish.TEZ, "gemini_stt_model": "gemini-3.5-flash-lite"})
		s = api.sozlamalar()
		self.assertEqual((s["gemini_eshitish"], s["gemini_stt_model"]), (eshitish.TEZ, "gemini-3.5-flash-lite"))
		with mock.patch.object(gemini_live, "token", return_value="auth_tokens/z") as m:
			r = api.gemini_boshlash(shop=self.shop)
		self.assertEqual(r["eshitish"], "tez")
		self.assertIn("inputAudioTranscription", m.call_args.args[1])  # «Tez» — avvalgi xatti-harakat


class TestOqimEndpoint(Base):
	"""gemini_boshlash «Aniq» rejimda ikkinchi bir martalik token (oqimli eshitish) qaytaradi; xato bo'lsa qo'ng'iroq to'xtamaydi."""

	KEY = "AIza-test-key-0123456789"

	def setUp(self):
		super().setUp()
		api.sozlamalarni_saqlash({"gemini_api_kalit": self.KEY})

	def start(self, side_effect=None, **settings):
		if settings:
			api.sozlamalarni_saqlash(settings)
		fake = mock.Mock(side_effect=side_effect or ["auth_tokens/main", "auth_tokens/oqim"])
		with mock.patch.object(gemini_live, "token", fake):
			r = api.gemini_boshlash(shop=self.shop)
		return r, fake

	def test_aniq_returns_second_token_with_locked_transcription_setup(self):
		r, fake = self.start()
		self.assertEqual(fake.call_count, 2)
		self.assertEqual(r["token"], "auth_tokens/main")
		self.assertEqual(r["oqim"], {"token": "auth_tokens/oqim", "url": gemini_live.WS_URL,
		                             "setup": {"model": "models/gemini-3.5-transcribe-live"}, "model": "gemini-3.5-transcribe-live"})
		self.assertIsNone(r["oqim_xato"])
		locked = fake.call_args_list[1].args[1]
		self.assertEqual(locked["generationConfig"]["responseModalities"], ["TEXT"])
		self.assertEqual(locked["inputAudioTranscription"], {"languageCodes": ["uz", "ru", "en"]})
		self.assertNotIn(self.KEY, json.dumps(r))

	def test_model_setting_is_used_and_saved(self):
		r, fake = self.start(gemini_oqim_model="gemini-transcribe-live-1")
		self.assertEqual(r["oqim"]["model"], "gemini-transcribe-live-1")
		self.assertEqual(api.sozlamalar()["gemini_oqim_model"], "gemini-transcribe-live-1")

	def test_off_and_tez_have_no_stream(self):
		r, fake = self.start(side_effect=["auth_tokens/main"], gemini_oqim_model="off")
		self.assertEqual((r["oqim"], r["oqim_xato"], fake.call_count), (None, None, 1))
		r, fake = self.start(side_effect=["auth_tokens/main"], gemini_oqim_model="", gemini_eshitish=eshitish.TEZ)
		self.assertEqual((r["oqim"], r["eshitish"], fake.call_count), (None, "tez", 1))

	def test_stream_token_failure_keeps_the_call_and_reports_fallback(self):
		r, fake = self.start(side_effect=["auth_tokens/main", gemini_live.GeminiError("Gemini xatosi (500): boom")])
		self.assertEqual(r["token"], "auth_tokens/main")
		self.assertIsNone(r["oqim"])
		self.assertIn("gap kesib yoziladi", r["oqim_xato"])
		self.assertNotEqual(frappe.db.get_value(DT, r["name"], "holat"), "Xato")
