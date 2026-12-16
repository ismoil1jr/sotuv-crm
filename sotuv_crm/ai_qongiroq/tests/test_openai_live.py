"""OpenAI Live HTTP: sessiya yaratish javoblari va xatolari (soxta HTTP sessiya bilan)."""

import unittest

import requests

from sotuv_crm.ai_qongiroq import openai_live


class Resp:
	def __init__(self, status, body=None, text=""):
		self.status_code, self._body, self.text = status, body, text

	def json(self):
		if self._body is None:
			raise ValueError("no json")
		return self._body


class FakeHttp:
	def __init__(self, result):
		self.result, self.calls = result, []

	def get(self, url, **kw):
		return self.post(url, **kw)

	def post(self, url, **kw):
		self.calls.append((url, kw))
		if isinstance(self.result, Exception):
			raise self.result
		return self.result


class TestCreate(unittest.TestCase):
	def test_no_credits_explains_billing_in_uzbek(self):
		# Kalit to'g'ri, lekin hisobda pul yo'q: 429 insufficient_quota — foydalanuvchi nima qilishini bilsin
		body = {"error": {"code": "insufficient_quota", "type": "insufficient_quota",
		                  "message": "You have no credits remaining. Add credits to continue using the API."}}
		with self.assertRaises(openai_live.OpenAIError) as cm:
			openai_live.create_session("sk-1", {}, http=FakeHttp(Resp(429, body)))
		msg = str(cm.exception)
		self.assertIn("hisobida pul yo‘q", msg)
		self.assertIn("platform.openai.com/settings/organization/billing", msg)
		self.assertFalse(cm.exception.maybe_placed)

	def test_201_returns_session_id_and_sends_bearer(self):
		http = FakeHttp(Resp(201, {"session": {"id": "live_123"}, "transport": {"type": "sip"}}))
		self.assertEqual(openai_live.create("sk-1", {"a": 1}, http=http), "live_123")
		url, kw = http.calls[0]
		self.assertEqual(url, "https://api.openai.com/v1/live/sessions")
		self.assertEqual(kw["headers"]["Authorization"], "Bearer sk-1")
		self.assertEqual(kw["json"], {"a": 1})

	def test_webrtc_session_returns_answer_sdp(self):
		http = FakeHttp(Resp(201, {"session": {"id": "live_9"}, "transport": {"type": "webrtc", "sdp": "v=0 answer"}}))
		self.assertEqual(openai_live.create_session("sk-1", {}, http=http), ("live_9", "v=0 answer"))

	def test_error_message_from_api(self):
		http = FakeHttp(Resp(400, {"error": {"message": "destination must be E.164"}}))
		with self.assertRaises(openai_live.OpenAIError) as ctx:
			openai_live.create("sk-1", {}, http=http)
		self.assertIn("E.164", str(ctx.exception))
		self.assertFalse(ctx.exception.maybe_placed)

	def test_timeout_may_have_placed_call(self):
		http = FakeHttp(requests.Timeout("read timed out"))
		with self.assertRaises(openai_live.OpenAIError) as ctx:
			openai_live.create("sk-1", {}, http=http)
		self.assertTrue(ctx.exception.maybe_placed)

	def test_connection_error_did_not_place_call(self):
		http = FakeHttp(requests.ConnectionError("dns"))
		with self.assertRaises(openai_live.OpenAIError) as ctx:
			openai_live.create("sk-1", {}, http=http)
		self.assertFalse(ctx.exception.maybe_placed)


class TestCheckKey(unittest.TestCase):
	def test_model_available(self):
		http = FakeHttp(Resp(200, {"id": "gpt-live-1"}))
		self.assertEqual(openai_live.check_key("sk-1", "gpt-live-1", http=http), (True, "gpt-live-1"))
		self.assertTrue(http.calls[0][0].endswith("/v1/models/gpt-live-1"))

	def test_bad_key(self):
		ok, msg = openai_live.check_key("sk-bad", "gpt-live-1", http=FakeHttp(Resp(401, {"error": {"message": "Incorrect API key"}})))
		self.assertFalse(ok)
		self.assertIn("noto‘g‘ri", msg)

	def test_model_not_accessible(self):
		ok, msg = openai_live.check_key("sk-1", "gpt-live-1", http=FakeHttp(Resp(404, {"error": {"message": "not found"}})))
		self.assertFalse(ok)
		self.assertIn("gpt-live-1", msg)


if __name__ == "__main__":
	unittest.main()


class TestUlanish(unittest.TestCase):
	def test_shared_session_does_not_reuse_idle_connections(self):
		# AIQ-2026-00180/183/185: 20+ daqiqa jimlikdan keyin eski keep-alive ulanish o'lik bo'lib, POST 60 soniya qotdi
		self.assertEqual(openai_live.http.headers.get("Connection"), "close")
