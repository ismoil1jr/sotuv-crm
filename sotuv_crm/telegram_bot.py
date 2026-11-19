"""Telegram bot: yangi murojaat haqida menejerlarga xabar (notify_new_lead) va IPv4 http yordamchisi.

Eski marketplace botining faqat CRM'ga keraklisi qoldi: bot token (Sotuv Sozlamalari → Telegram bot), Bot API chaqiruvi
va «Murojaat keldi» xabari «Murojaatni ochish» tugmasi bilan. Kimga yuborilishini do'kon formasidagi
«Yangi murojaat — menejerlar Telegram ID'si» (Shop.murojaat_telegram_ids) belgilaydi.

`http` — faqat IPv4 orqali ishlaydigan requests sessiyasi: stt.py va ig_ai.py (Gemini) ham shundan foydalanadi.
"""

import html
import socket

import frappe
import requests
from frappe import _
from frappe.utils import get_url
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool

API = "https://api.telegram.org/bot{token}/{method}"
SETTINGS = "Sotuv Sozlamalari"


# ---------- Telegram'ga faqat IPv4 orqali ----------
# Ba'zi tarmoqlarda (shu jumladan lokal server) IPv6 manzil bor, lekin yo'l yo'q: Python avval IPv6'ni sinab,
# har so'rovda 15-40 soniya qotadi — xabar kech keladi. Telegram IPv4'da doim ishlaydi.


class _IPv4Connection(HTTPSConnection):
	def _new_conn(self):
		host = self._dns_host
		try:
			self._dns_host = socket.getaddrinfo(host, self.port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
		except OSError:
			pass  # nom topilmasa — urllib3 o'zi tushunarli xato beradi
		try:
			# TLS va sertifikat tekshiruvi self.host (asl domen) bilan qoladi
			return super()._new_conn()
		finally:
			self._dns_host = host


class _IPv4Pool(HTTPSConnectionPool):
	ConnectionCls = _IPv4Connection


class _IPv4Adapter(HTTPAdapter):
	def init_poolmanager(self, *args, **kwargs):
		super().init_poolmanager(*args, **kwargs)
		self.poolmanager.pool_classes_by_scheme = {**self.poolmanager.pool_classes_by_scheme, "https": _IPv4Pool}


http = requests.Session()
http.mount("https://api.telegram.org", _IPv4Adapter())


class TelegramError(Exception):
	def __init__(self, description, code=None):
		super().__init__(description)
		self.code = code


# ---------- Sozlamalar va API ----------


def settings():
	return frappe.get_cached_doc(SETTINGS)


def token():
	from frappe.utils.password import get_decrypted_password

	return get_decrypted_password(SETTINGS, SETTINGS, "telegram_bot_token", raise_exception=False)


def call(method, http_timeout=15, **params):
	"""Bot API chaqiruvi. Xato bo'lsa TelegramError (description va error_code bilan)."""
	tok = token()
	if not tok:
		raise TelegramError("Bot token kiritilmagan")
	try:
		r = http.post(API.format(token=tok, method=method), json=params, timeout=http_timeout)
		data = r.json()
	except Exception as e:
		raise TelegramError(f"Telegram'ga ulanib bo'lmadi: {e}") from e
	if not data.get("ok"):
		raise TelegramError(data.get("description") or "Telegram xatosi", data.get("error_code"))
	return data.get("result")


def send(chat_id, text, **params):
	return call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True, **params)


def site_url():
	return (settings().site_url or get_url()).rstrip("/")


def _ids(value):
	return [x.strip() for x in (value or "").replace("\n", ",").split(",") if x.strip()]


# ---------- Menejerlarga murojaat xabari ----------


def notify_new_lead(name):
	"""Navbatdan (worker): yangi murojaat — do'konning menejerlariga (Shop.murojaat_telegram_ids) xabar va
	«Murojaatni ochish» tugmasi (Sotuv paneli shu murojaat bilan ochiladi)."""
	if not token():
		return
	lead = frappe.db.get_value("Murojaat", name, ["shop", "mijoz_ismi", "telefon"], as_dict=True)
	if not lead:
		return
	shop = frappe.db.get_value("Shop", lead.shop, ["shop_name", "murojaat_telegram_ids"], as_dict=True) or frappe._dict()
	ids = _ids(shop.murojaat_telegram_ids)
	if not ids:
		return
	# Qisqa: kim murojaat qildi + ostida tugma (CEO/menejer so'rovi: faqat ism va havola)
	text = f"📣 Murojaat keldi: <b>{html.escape(lead.mijoz_ismi or lead.telefon or name)}</b>"
	url = f"{site_url()}/desk/sotuv/sotuv-paneli?murojaat={name}"
	button = {"inline_keyboard": [[{"text": "📋 Murojaatni ochish", "url": url}]]}
	for chat_id in dict.fromkeys(ids):
		try:
			send(chat_id, text, reply_markup=button)
		except TelegramError as e:
			if e.code == 400 and ("button" in str(e).lower() or "url" in str(e).lower()):
				try:  # lokal manzil tugmaga qabul qilinmaydi — havola matnda
					send(chat_id, f"{text}\n\n{url}")
				except TelegramError as e2:
					frappe.log_error(f"Telegram: {chat_id} ga yuborilmadi: {e2}", "Telegram bot")
			else:
				frappe.log_error(f"Telegram: {chat_id} ga yuborilmadi: {e}", "Telegram bot")


# ---------- Sozlamalar saqlanganda ----------


def on_settings_update(doc, method=None):
	"""Token o'zgarsa: getMe bilan tekshiramiz va bot username'ni yozib qo'yamiz."""
	if not doc.has_value_changed("telegram_bot_token") and doc.telegram_bot_username:
		return
	tok = doc.get_password("telegram_bot_token", raise_exception=False)
	if not tok:
		return
	try:
		r = http.get(API.format(token=tok, method="getMe"), timeout=10).json()
	except Exception:
		frappe.msgprint(_("Telegram'ga ulanib bo'lmadi, token keyinroq tekshiriladi"), indicator="orange")
		return
	if not r.get("ok"):
		frappe.throw(_("Bot token noto'g'ri: {0}").format(r.get("description")))
	frappe.db.set_single_value(SETTINGS, "telegram_bot_username", r["result"]["username"])
	frappe.msgprint(_("Bot ulandi: @{0}").format(r["result"]["username"]), indicator="green", alert=True)


@frappe.whitelist()
def send_test(chat_id: str):
	"""Sozlamalardagi "Sinov xabari": menejer ID'siga xabar yetib borishini tekshirish."""
	frappe.only_for(("System Manager", "Marketplace Manager"))
	send(chat_id, "✅ Bot ishlayapti. Yangi murojaatlar shu yerga keladi.")
	return True
