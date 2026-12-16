"""Twilio'ni avtomatik sozlash (Account SID + Auth Token bilan): OpenAI GPT-Live chiquvchi qo'ng'iroqlari uchun
Elastic SIP trunk (Secure: TLS + SRTP), Credential List (login-parol), O'zbekistonga qo'ng'iroq ruxsati va chiquvchi raqam.
Frappe'ga bog'liq emas; HTTP sessiyasi testlarda soxtasi bilan almashtiriladi.

Twilio hujjatlari (2026-11 tekshirilgan):
* akkaunt: GET /2010-04-01/Accounts/{sid}.json -> type "Trial" | "Full";
* raqamlar: IncomingPhoneNumbers.json (incoming_phone_numbers, capabilities.voice); sotib olish — AvailablePhoneNumbers/
  US/Local.json (address_requirements "none" bo'lgani) + POST IncomingPhoneNumbers.json PhoneNumber;
* chiquvchi (termination) qo'ng'iroq uchun raqamni trunk'ga biriktirish shart emas — caller ID akkauntdagi raqam bo'lsa
  yetarli. Biriktirmaymiz: biriktirilsa raqamning kiruvchi qo'ng'iroq sozlamasi trunk'ka o'tib ketadi;
* ruxsat: voice.twilio.com/v1/DialingPermissions — Programmable Voice va Elastic SIP Trunking uchun bitta;
* SIP parol: kamida 12 belgi, raqam, katta va kichik harf; login 32 belgigacha.
Qayta ishga tushirish xavfsiz: trunk va ro'yxat nomi bo'yicha topiladi, parol yangilanadi, ortiqcha narsa yaratilmaydi.
"""

import json
import re
import secrets
import string

import requests

NOM = "AI Qongiroq (callai)"  # trunk va Credential List nomi — qayta ishga tushirishda shu bo'yicha topiladi
LOGIN = "aiqongiroq"
PORT = 5061  # TLS (OpenAI SIP faqat sips: bilan chiqadi)
TRUNKING = "https://trunking.twilio.com/v1"
GEO = "https://voice.twilio.com/v1/DialingPermissions"
UZ = {"iso_code": "UZ", "low_risk_numbers_enabled": True,
      "high_risk_special_numbers_enabled": False, "high_risk_tollfraud_numbers_enabled": False}
UPGRADE = ("Akkaunt «Trial»: faqat tasdiqlangan (Verified Caller IDs) raqamlarga qo‘ng‘iroq qilsa bo‘ladi, SIP trunk "
           "ishlamasligi ham mumkin. Mijozlarga qo‘ng‘iroq uchun Twilio Console → Upgrade qiling.")


class TwilioError(Exception):
	"""raqam_kerak — akkauntda ovozli raqam yo'q (sotib olish kerak)."""

	def __init__(self, message, raqam_kerak=False):
		super().__init__(message)
		self.raqam_kerak = raqam_kerak


class _Client:
	def __init__(self, sid, token, http):
		self.auth, self.http = (sid, token), http
		self.api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}"

	def get(self, url, **params):
		return self._call("get", url, params=params)

	def post(self, url, **data):
		return self._call("post", url, data=data)

	def _call(self, method, url, **kw):
		try:
			r = getattr(self.http, method)(url, auth=self.auth, timeout=(10, 30), **kw)
		except requests.RequestException as e:
			raise TwilioError(f"Twilio’ga ulanib bo‘lmadi: {e.__class__.__name__}") from e
		if r.status_code == 401:
			raise TwilioError("Twilio Account SID yoki Auth Token noto‘g‘ri (Twilio Console → Account Info)")
		try:
			body = r.json()
		except ValueError:
			body = {}
		if r.status_code // 100 != 2:
			code = body.get("code")
			msg = body.get("message") or (r.text or "")[:200]
			if code == 21404:  # trial: raqam sotib olishdan oldin o'z raqamini tasdiqlash shart
				msg = ("Trial akkaunt avval o‘z telefon raqamini tasdiqlashi kerak: ⚙ Sozlash → «📞 Raqamimni tasdiqlash» "
				       "tugmasini bosing, keyin avtomatik sozlashni qayta bosing.")
			if code == 10002:  # yangi «Limited trial»: tasdiqlash qo'ng'irog'i va ko'p API taqiqlangan
				msg = ("Twilio’ning «Limited trial» akkaunti buni qila olmaydi. Twilio Console → Upgrade (Full access, karta "
				       "bilan) qiling — keyin «⚡ Twilio’ni avtomatik sozlash» raqamni o‘zi oladi, tasdiqlash shart bo‘lmaydi.")
			raise TwilioError(f"Twilio xatosi ({r.status_code}{f', {code}' if code else ''}): {msg}")
		return body


def _digits(phone):
	return re.sub(r"\D", "", phone or "")


def parol_yasa(n=24):
	"""Twilio SIP paroli: kamida bitta raqam, kichik va katta harf bo'lishi kafolatlangan."""
	alphabet = string.ascii_letters + string.digits
	while True:
		p = "".join(secrets.choice(alphabet) for _ in range(n))
		if re.search(r"\d", p) and re.search(r"[a-z]", p) and re.search(r"[A-Z]", p):
			return p


def _raqam(c, afzal, sotib_ol, qadamlar):
	numbers = [n for n in c.get(f"{c.api}/IncomingPhoneNumbers.json", PageSize=1000).get("incoming_phone_numbers") or []
	           if (n.get("capabilities") or {}).get("voice")]
	for n in numbers:
		if afzal and _digits(n["phone_number"]) == _digits(afzal):
			return n["phone_number"]
	if numbers:
		return numbers[0]["phone_number"]
	if not sotib_ol:
		raise TwilioError("Twilio akkauntingizda qo‘ng‘iroq qila oladigan raqam yo‘q.", raqam_kerak=True)
	available = c.get(f"{c.api}/AvailablePhoneNumbers/US/Local.json", VoiceEnabled="true", PageSize=20)
	pick = next((a for a in available.get("available_phone_numbers") or []
	             if (a.get("capabilities") or {}).get("voice") and (a.get("address_requirements") or "none") == "none"), None)
	if not pick:
		raise TwilioError("Twilio’da hozir manzil talab qilmaydigan AQSh raqami topilmadi — Console → Phone Numbers → Buy a number")
	bought = c.post(f"{c.api}/IncomingPhoneNumbers.json", PhoneNumber=pick["phone_number"])
	qadamlar.append(f"AQSh raqami sotib olindi: {bought.get('phone_number') or pick['phone_number']}")
	return bought.get("phone_number") or pick["phone_number"]


def _uz_ruxsat(c, qadamlar):
	if c.get(f"{GEO}/Countries/UZ").get("low_risk_numbers_enabled"):
		qadamlar.append("O‘zbekistonga qo‘ng‘iroq ruxsati allaqachon yoqilgan")
		return
	c.post(f"{GEO}/BulkCountryUpdates", UpdateRequest=json.dumps([UZ]))
	qadamlar.append("O‘zbekistonga qo‘ng‘iroq ruxsati yoqildi (Geo permissions)")


def _login_parol(c, qadamlar):
	lists = c.get(f"{c.api}/SIP/CredentialLists.json", PageSize=1000).get("credential_lists") or []
	cl = next((x["sid"] for x in lists if x.get("friendly_name") == NOM), None)
	if not cl:
		cl = c.post(f"{c.api}/SIP/CredentialLists.json", FriendlyName=NOM)["sid"]
	parol = parol_yasa()
	creds = c.get(f"{c.api}/SIP/CredentialLists/{cl}/Credentials.json", PageSize=1000).get("credentials") or []
	cr = next((x["sid"] for x in creds if x.get("username") == LOGIN), None)
	if cr:
		c.post(f"{c.api}/SIP/CredentialLists/{cl}/Credentials/{cr}.json", Password=parol)
		qadamlar.append(f"SIP login «{LOGIN}» paroli yangilandi")
	else:
		c.post(f"{c.api}/SIP/CredentialLists/{cl}/Credentials.json", Username=LOGIN, Password=parol)
		qadamlar.append(f"SIP login «{LOGIN}» yaratildi")
	return cl, parol


def _trunk(c, sid, cl, qadamlar):
	domain = f"aiq-{sid[-10:].lower()}.pstn.twilio.com"
	trunks = c.get(f"{TRUNKING}/Trunks", PageSize=1000).get("trunks") or []
	t = next((x for x in trunks if x.get("friendly_name") == NOM), None)
	if not t:
		t = c.post(f"{TRUNKING}/Trunks", FriendlyName=NOM, DomainName=domain, Secure="true")
		qadamlar.append(f"SIP trunk yaratildi: {t.get('domain_name') or domain} (Secure: TLS + SRTP)")
	else:
		fix = {}
		if not t.get("secure"):
			fix["Secure"] = "true"
		if not t.get("domain_name"):
			fix["DomainName"] = domain
		if fix:
			t = {**t, **c.post(f"{TRUNKING}/Trunks/{t['sid']}", **fix)}
		qadamlar.append(f"SIP trunk mavjud: {t.get('domain_name') or domain}" + (" — Secure yoqildi" if "Secure" in fix else ""))
	attached = c.get(f"{TRUNKING}/Trunks/{t['sid']}/CredentialLists").get("credential_lists") or []
	if cl not in {x.get("sid") for x in attached}:
		c.post(f"{TRUNKING}/Trunks/{t['sid']}/CredentialLists", CredentialListSid=cl)
		qadamlar.append("Login-parol ro‘yxati trunk’ga ulandi")
	return t["sid"], t.get("domain_name") or domain


def _e164(phone):
	digits = _digits(phone)
	if len(digits) == 9:  # 99 801 10 26 -> +998998011026
		digits = "998" + digits
	return f"+{digits}" if 10 <= len(digits) <= 15 else None


def tasdiqlash(sid, token, telefon, http=None):
	"""Trial akkaunt uchun o'z raqamini Twilio'da tasdiqlash (Verified Caller ID). Twilio shu raqamga qo'ng'iroq qilib,
	qaytarilgan 6 xonali kodni terishni so'raydi. Qaytaradi: {kod, telefon, tasdiqlangan}."""
	phone = _e164(telefon)
	if not phone:
		raise TwilioError("Telefon raqam noto‘g‘ri — masalan +998901234567")
	c = _Client(sid, token, http or requests.Session())
	if c.get(f"{c.api}/OutgoingCallerIds.json", PhoneNumber=phone).get("outgoing_caller_ids"):
		return {"kod": None, "telefon": phone, "tasdiqlangan": True}
	# CallDelay — kodni ekranda o'qib olishga vaqt; qo'ng'iroq shundan keyin keladi
	r = c.post(f"{c.api}/OutgoingCallerIds.json", PhoneNumber=phone, FriendlyName="Sotuv CRM", CallDelay=15)
	return {"kod": r.get("validation_code"), "telefon": phone, "tasdiqlangan": False}


def sozla(sid, token, afzal_raqam=None, sotib_ol=False, http=None):
	"""Twilio'ni sozlaydi va SIP maydonlari uchun qiymatlarni qaytaradi:
	{sip_host, sip_port, sip_login, sip_parol, chiquvchi_raqam, trunk_sid, qadamlar, ogohlantirishlar}.
	Raqam yo'q va sotib_ol=False bo'lsa — hech narsa o'zgartirilmasdan TwilioError(raqam_kerak=True)."""
	c = _Client(sid, token, http or requests.Session())
	qadamlar, ogohlantirishlar = [], []
	acc = c.get(f"{c.api}.json")
	if acc.get("status") and acc["status"] != "active":
		raise TwilioError(f"Twilio akkaunt faol emas: {acc['status']}")
	if acc.get("type") == "Trial":
		ogohlantirishlar.append(UPGRADE)
	raqam = _raqam(c, afzal_raqam, sotib_ol, qadamlar)  # birinchi: raqam bo'lmasa hech narsa yaratilmaydi
	qadamlar.append(f"Chiquvchi raqam (caller ID): {raqam}")
	_uz_ruxsat(c, qadamlar)
	cl, parol = _login_parol(c, qadamlar)
	trunk_sid, host = _trunk(c, sid, cl, qadamlar)
	return {"sip_host": host, "sip_port": PORT, "sip_login": LOGIN, "sip_parol": parol, "chiquvchi_raqam": raqam,
	        "trunk_sid": trunk_sid, "qadamlar": qadamlar, "ogohlantirishlar": ogohlantirishlar}
