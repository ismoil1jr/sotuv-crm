"""OpenAI GPT-Live bilan aloqa: chiquvchi SIP sessiya, hangup, yozuvni yuklab olish va sideband WebSocket.

Hujjat: developers.openai.com/api/docs/guides/voice-sip, .../reference/resources/live (sideband-websocket).
* POST /v1/live/sessions -> 201 {"session": {"id"}} — javob qo'ng'iroq ko'tarilganini bildirmaydi;
* HAR SO'ROV YANGI QO'NG'IROQ: timeout bo'lsa qayta yuborilmaydi (mijozga ikki marta qo'ng'iroq ketishi mumkin);
* sideband: wss://api.openai.com/v1/live/sessions/{id}/attach, "Authorization: Bearer <kalit>".
Hammasi faqat IPv4 orqali: ba'zi tarmoqlarda IPv6 manzil bor, lekin yo'l yo'q — ulanish 15-40 soniya qotadi.
"""

import json
import socket

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool

HOST = "api.openai.com"
API = f"https://{HOST}/v1/live/sessions"
WS = f"wss://{HOST}/v1/live/sessions/{{id}}/attach"
# javob uzilgan bo'lsa (so'rov yetib borgan bo'lishi mumkin) — qo'ng'iroq ketgan deb hisoblanadi
ABORTED = ("aborted", "reset", "remotedisconnected", "broken pipe")


class OpenAIError(Exception):
	"""maybe_placed — so'rov OpenAI'ga yetib borgan bo'lishi mumkin (qo'ng'iroq ketgan bo'lishi mumkin)."""

	def __init__(self, message, maybe_placed=False, status=None):
		super().__init__(message)
		self.maybe_placed = maybe_placed
		self.status = status


class _IPv4Connection(HTTPSConnection):
	def _new_conn(self):
		host = self._dns_host
		try:
			self._dns_host = socket.getaddrinfo(host, self.port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
		except OSError:
			pass
		try:
			return super()._new_conn()  # TLS va sertifikat tekshiruvi asl domen bilan qoladi
		finally:
			self._dns_host = host


class _IPv4Pool(HTTPSConnectionPool):
	ConnectionCls = _IPv4Connection


class _IPv4Adapter(HTTPAdapter):
	def init_poolmanager(self, *args, **kwargs):
		super().init_poolmanager(*args, **kwargs)
		self.poolmanager.pool_classes_by_scheme = {**self.poolmanager.pool_classes_by_scheme, "https": _IPv4Pool}


http = requests.Session()
http.mount(f"https://{HOST}", _IPv4Adapter())
# Keep-alive yo'q: 20+ daqiqa jimlikdan keyin eski ulanish (NAT/router uzgan) o'lik bo'ladi va keyingi POST 60 soniya
# qotadi (AIQ-2026-00180/183/185). Har so'rov yangi ulanishda — TLS ~0.3 soniya, qo'ng'iroq boshida sezilmaydi.
http.headers["Connection"] = "close"


def _headers(api_key):
	return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


def _message(r):
	try:
		body = r.json()
		return (body.get("error") or {}).get("message") or json.dumps(body)[:300]
	except ValueError:
		return (r.text or "")[:300]


BILLING = "https://platform.openai.com/settings/organization/billing"


def _xato(r):
	"""Foydalanuvchiga ko'rinadigan xato matni; hisobda pul tugagan bo'lsa — nima qilish kerakligi ham."""
	text = f"OpenAI xatosi ({r.status_code}): {_message(r)}"
	try:
		code = ((r.json() or {}).get("error") or {}).get("code")
	except (ValueError, AttributeError):
		code = None
	if code == "insufficient_quota":
		text += f" — kalit to‘g‘ri, lekin OpenAI hisobida pul yo‘q: {BILLING} → «Add credits» ($5 yetadi)"
	return text


def create(api_key, payload, http=http, timeout=(10, 60)):
	"""Qo'ng'iroqni boshlaydi. Qaytaradi: session id. Xato — OpenAIError (maybe_placed bilan)."""
	return create_session(api_key, payload, http=http, timeout=timeout)[0]


def create_session(api_key, payload, http=http, timeout=(10, 60)):
	"""POST /v1/live/sessions -> (session id, javob SDP — faqat WebRTC'da, SIP'da None)."""
	try:
		r = http.post(API, headers=_headers(api_key), json=payload, timeout=timeout)
	except requests.ConnectTimeout as e:
		raise OpenAIError(f"OpenAI'ga ulanib bo'lmadi: {e.__class__.__name__}") from e
	except requests.Timeout as e:
		raise OpenAIError("OpenAI javob bermadi — qo'ng'iroq baribir ketgan bo'lishi mumkin", maybe_placed=True) from e
	except requests.RequestException as e:
		placed = any(w in str(e).lower() for w in ABORTED)
		raise OpenAIError(f"OpenAI'ga ulanib bo'lmadi: {e.__class__.__name__}", maybe_placed=placed) from e
	if r.status_code // 100 != 2:
		raise OpenAIError(_xato(r), status=r.status_code)
	try:
		body = r.json()
		return body["session"]["id"], (body.get("transport") or {}).get("sdp")
	except (ValueError, KeyError, TypeError) as e:
		raise OpenAIError(f"OpenAI javobida session id yo'q: {(r.text or '')[:200]}", maybe_placed=True) from e


def check_key(api_key, model, http=http):
	"""Kalit ishlaydimi va modelga ruxsat bormi: GET /v1/models/{model}. Qaytaradi: (ok, xabar)."""
	try:
		r = http.get(f"https://{HOST}/v1/models/{model}", headers={"Authorization": f"Bearer {api_key}"}, timeout=(10, 20))
	except requests.RequestException as e:
		return False, f"OpenAI'ga ulanib bo'lmadi: {e.__class__.__name__}"
	if r.status_code == 200:
		return True, model
	if r.status_code in (401, 403):
		return False, f"API kalit noto‘g‘ri yoki ruxsati yo‘q: {_message(r)}"
	if r.status_code == 404:
		return False, f"Kalit ishlaydi, lekin «{model}» modeliga ruxsat yo‘q (loyihada GPT-Live yoqilmagan): {_message(r)}"
	return False, f"OpenAI xatosi ({r.status_code}): {_message(r)}"


def hangup(api_key, session_id, http=http):
	r = http.post(f"{API}/{session_id}/hangup", headers=_headers(api_key), timeout=(10, 20))
	if r.status_code // 100 != 2:
		raise OpenAIError(f"Hangup xatosi ({r.status_code}): {_message(r)}", status=r.status_code)


def recording(api_key, session_id, http=http):
	"""OpenAI saqlagan stereo WAV (store=true bo'lsa): baytlar yoki None (hali tayyor emas / saqlanmagan)."""
	try:
		r = http.get(f"{API}/{session_id}/content", headers={"Authorization": f"Bearer {api_key}"}, timeout=(10, 120))
	except requests.RequestException:
		return None
	if r.status_code != 200 or not r.content:
		return None
	return r.content


class Sideband:
	"""Sideband WebSocket (sinxron): recv(timeout) -> hodisa lug'ati yoki None; send(hodisa)."""

	def __init__(self, api_key, session_id, open_timeout=20):
		from websockets.sync.client import connect

		addr = socket.getaddrinfo(HOST, 443, socket.AF_INET, socket.SOCK_STREAM)[0][4]
		sock = socket.create_connection(addr, timeout=open_timeout)
		self.ws = connect(
			WS.format(id=session_id), sock=sock, additional_headers={"Authorization": f"Bearer {api_key}"},
			open_timeout=open_timeout, max_size=None, compression=None,
		)

	def recv(self, timeout):
		try:
			raw = self.ws.recv(timeout=timeout)
		except TimeoutError:
			return None
		try:
			return json.loads(raw)
		except ValueError:
			return None

	def send(self, event):
		self.ws.send(json.dumps(event, ensure_ascii=False))

	def close(self):
		try:
			self.ws.close()
		except Exception:
			pass
