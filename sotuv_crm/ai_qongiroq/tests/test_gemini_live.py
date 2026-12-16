"""Gemini Live: setup (ko'rsatma, asboblar, ovoz) va bir martalik token — soxta HTTP bilan."""

import datetime
import json
import unittest

import requests

from sotuv_crm.ai_qongiroq import gemini_live as g
from sotuv_crm.ai_qongiroq import korsatma
from sotuv_crm.ai_qongiroq.tests.test_korsatma import CTX

KEY = "AIza-test"
NOW = datetime.datetime(2026, 11, 21, 12, 0, tzinfo=datetime.timezone.utc)


class Resp:
	def __init__(self, status, body):
		self.status_code, self._body = status, body
		self.text = json.dumps(body)

	def json(self):
		return self._body


class FakeHttp:
	def __init__(self, resp=None, exc=None):
		self.resp, self.exc, self.calls = resp, exc, []

	def post(self, url, headers=None, json=None, timeout=None):
		self.calls.append((url, headers, json))
		if self.exc:
			raise self.exc
		return self.resp


def walk(node):
	"""Sxemadagi barcha lug'atlar."""
	if isinstance(node, dict):
		yield node
		for v in node.values():
			yield from walk(v)
	elif isinstance(node, list):
		for v in node:
			yield from walk(v)


class TestSetup(unittest.TestCase):
	def setup_(self, **cfg):
		return g.setup(cfg, CTX)

	def test_model_voice_and_audio_only(self):
		s = self.setup_()
		self.assertEqual(s["model"], "models/gemini-3.8-live")
		gen = s["generationConfig"]
		self.assertEqual(gen["responseModalities"], ["AUDIO"])
		self.assertEqual(gen["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"], g.DEFAULT_VOICE)
		self.assertEqual(self.setup_(gemini_model="gemini-x-live", gemini_ovoz="Puck")["model"], "models/gemini-x-live")
		self.assertEqual(self.setup_(gemini_ovoz="Puck")["generationConfig"]["speechConfig"]["voiceConfig"]
		                 ["prebuiltVoiceConfig"]["voiceName"], "Puck")
		self.assertEqual(self.setup_(gemini_model="models/gemini-x")["model"], "models/gemini-x")

	def test_vad_ignores_noise_and_short_sounds(self):
		vad = self.setup_()["realtimeInputConfig"]["automaticActivityDetection"]
		self.assertEqual(self.setup_()["realtimeInputConfig"]["activityHandling"], "NO_INTERRUPTION")  # S7a: gap bo'linmaydi
		self.assertEqual(vad, {"startOfSpeechSensitivity": "START_SENSITIVITY_LOW", "prefixPaddingMs": 300,
		                       "silenceDurationMs": 800})

	def test_instructions_and_both_transcriptions(self):
		s = self.setup_(gemini_eshitish="Tez (Gemini Live o‘zi eshitadi)")
		text = s["systemInstruction"]["parts"][0]["text"]
		self.assertIn("Dilnoza", text)
		self.assertIn("Default Uzbek", text)  # rasmiy tavsiya: tilni ko'rsatmada aniq belgilash
		self.assertEqual(s["outputAudioTranscription"], {})
		self.assertEqual(s["inputAudioTranscription"], {"languageCodes": ["uz", "ru", "en"]})  # API reference: AudioTranscriptionConfig
		self.assertIn("Never speak Spanish", text)
		self.assertIn("noise", text)
		self.assertNotIn("thinkingConfig", json.dumps(s))  # 3.8 Live'da qo'llab-quvvatlanmaydi

	def test_accurate_mode_is_default_and_live_does_not_transcribe_input(self):
		for cfg in ({}, {"gemini_eshitish": ""}, {"gemini_eshitish": "Aniq (o‘zbekcha — Gemini Flash yozib beradi)"}):
			s = self.setup_(**cfg)
			self.assertNotIn("inputAudioTranscription", s, cfg)  # Live eshitmaydi — matn Flash'dan keladi
			self.assertEqual(s["outputAudioTranscription"], {})
			self.assertEqual(s["generationConfig"]["responseModalities"], ["AUDIO"])
			self.assertEqual(s["realtimeInputConfig"], g.VAD)
			self.assertIn("TEXT messages", s["systemInstruction"]["parts"][0]["text"])
			self.assertEqual(len(s["tools"][0]["functionDeclarations"]), len(korsatma.TOOLS))

	def test_fast_mode_is_unchanged(self):
		s = self.setup_(gemini_eshitish="Tez (Gemini Live o‘zi eshitadi)")
		self.assertEqual(s["inputAudioTranscription"], {"languageCodes": ["uz", "ru", "en"]})
		self.assertNotIn("TEXT messages", s["systemInstruction"]["parts"][0]["text"])

	def test_tools_are_gemini_schema(self):
		decls = self.setup_()["tools"][0]["functionDeclarations"]
		self.assertEqual([d["name"] for d in decls], [t["name"] for t in korsatma.TOOLS])
		by = {d["name"]: d for d in decls}
		for d in decls:
			self.assertEqual(d["behavior"], "BLOCKING", d["name"])  # natijani kutib gapirsin (narx, manzil)
		self.assertNotIn("parameters", by["manzilni_tasdiqlash"])  # bo'sh OBJECT'ni Gemini qabul qilmaydi
		params = by["manzilni_saqlash"]["parameters"]
		self.assertEqual(params["type"], "OBJECT")
		self.assertEqual(params["properties"]["tuman"]["type"], "STRING")
		self.assertTrue(params["properties"]["tuman"]["nullable"])
		olib = params["properties"]["olib_tashlash"]  # massiv: elementlari ham Gemini sxemasiga o'giriladi
		self.assertEqual((olib["type"], olib["items"]["type"]), ("ARRAY", "STRING"))
		self.assertIn("mahalla", olib["items"]["enum"])
		self.assertEqual(params.get("required", []), [])
		natija = by["natijani_saqlash"]["parameters"]
		self.assertEqual(natija["properties"]["natija"]["enum"], ["Oladi", "Olmaydi", "Keyinroq"])
		self.assertEqual(natija["properties"]["soni"], {"type": "INTEGER", "nullable": True,
		                                                "description": "Nechta (Oladi bo‘lsa)"})
		self.assertEqual(sorted(natija["required"]), ["natija", "xulosa"])
		for node in walk(decls):
			self.assertNotIn("additionalProperties", node)
			self.assertNotIn("strict", node)
			if "type" in node:
				self.assertIsInstance(node["type"], str)
				self.assertTrue(node["type"].isupper(), node)

	def test_client_setup_only_names_the_model(self):
		# Token butun setup'ni qulflaydi — brauzer yuboradigan setup e'tiborsiz, faqat model
		s = self.setup_()
		self.assertEqual(g.mijoz_setup(s), {"model": "models/gemini-3.8-live"})


class TestOqimSetup(unittest.TestCase):
	"""Oqimli eshitish (transkripsiya) sessiyasi: faqat matn, o'zbekcha, ko'rsatma/asbob/ovoz yo'q."""

	def test_default_model_and_locked_fields(self):
		s = g.oqim_setup({})
		self.assertEqual(s["model"], "models/gemini-3.5-transcribe-live")
		self.assertEqual(s["generationConfig"], {"responseModalities": ["TEXT"]})
		self.assertEqual(s["inputAudioTranscription"], {"languageCodes": ["uz", "ru", "en"]})
		for k in ("systemInstruction", "tools", "outputAudioTranscription"):
			self.assertNotIn(k, s)

	def test_model_from_settings_and_off(self):
		self.assertEqual(g.oqim_setup({"gemini_oqim_model": " gemini-transcribe-live-1 "})["model"], "models/gemini-transcribe-live-1")
		self.assertEqual(g.oqim_setup({"gemini_oqim_model": "models/x"})["model"], "models/x")
		for off in ("off", "OFF", "-", "yo‘q"):
			self.assertIsNone(g.oqim_setup({"gemini_oqim_model": off}), off)

	def test_token_locks_the_transcription_setup(self):
		http = FakeHttp(Resp(200, {"name": "auth_tokens/oqim1"}))
		setup = g.oqim_setup({})
		self.assertEqual(g.token(KEY, setup, http=http, now=NOW), "auth_tokens/oqim1")
		self.assertEqual(http.calls[0][2]["bidiGenerateContentSetup"], setup)
		self.assertEqual(g.mijoz_setup(setup), {"model": "models/gemini-3.5-transcribe-live"})


class TestToken(unittest.TestCase):
	def test_one_time_token_locks_whole_setup(self):
		http = FakeHttp(Resp(200, {"name": "auth_tokens/abc123", "uses": 1}))
		setup = g.setup({}, CTX)
		self.assertEqual(g.token(KEY, setup, http=http, now=NOW), "auth_tokens/abc123")
		url, headers, body = http.calls[0]
		self.assertEqual(url, "https://generativelanguage.googleapis.com/v1beta/auth_tokens")
		self.assertEqual(headers["x-goog-api-key"], KEY)
		self.assertEqual(body["uses"], 1)
		self.assertEqual(body["bidiGenerateContentSetup"], setup)
		self.assertNotIn("fieldMask", body)  # bo'sh — setup to'liq tokendan olinadi
		self.assertEqual(body["newSessionExpireTime"], "2026-11-21T12:02:00Z")
		self.assertEqual(body["expireTime"], "2026-11-21T12:30:00Z")

	def error(self, resp=None, exc=None):
		with self.assertRaises(g.GeminiError) as cm:
			g.token(KEY, {}, http=FakeHttp(resp, exc), now=NOW)
		return str(cm.exception)

	def test_invalid_key(self):
		body = {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT",
		                  "details": [{"reason": "API_KEY_INVALID"}]}}
		self.assertIn("kaliti noto‘g‘ri", self.error(Resp(400, body)))
		self.assertIn("kaliti noto‘g‘ri", self.error(Resp(403, {"error": {"code": 403, "message": "Permission denied"}})))

	def test_quota_points_to_billing(self):
		msg = self.error(Resp(429, {"error": {"code": 429, "message": "Resource has been exhausted", "status": "RESOURCE_EXHAUSTED"}}))
		self.assertIn("aistudio.google.com", msg)

	def test_other_error_shows_status_and_message(self):
		msg = self.error(Resp(500, {"error": {"code": 500, "message": "Internal error"}}))
		self.assertIn("500", msg)
		self.assertIn("Internal error", msg)

	def test_network_error(self):
		self.assertIn("ulanib bo‘lmadi", self.error(exc=requests.ConnectionError("boom")))

	def test_response_without_token(self):
		self.assertIn("token", self.error(Resp(200, {"uses": 1})))


class TestNarx(unittest.TestCase):
	def test_audio_token_prices(self):
		self.assertEqual(g.narx(1_000_000, 1_000_000), 15.0)  # $3 kirish + $12 chiqish (1M tokenga)
		self.assertEqual(g.narx(0, 0), 0)
		self.assertEqual(g.narx(None, "1500"), 0.018)


if __name__ == "__main__":
	unittest.main()
