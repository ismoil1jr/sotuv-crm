"""Twilio avtomatik sozlash: soxta Twilio REST (yo'l bo'yicha javoblar) bilan — nima yaratiladi, nima qayta ishlatiladi."""

import json
import re
import unittest

from sotuv_crm.ai_qongiroq import twilio_sozla as tw

SID, TOKEN = "AC" + "0123456789abcdef" * 2, "tok"
API = f"https://api.twilio.com/2010-04-01/Accounts/{SID}"
TR = "https://trunking.twilio.com/v1"
GEO = "https://voice.twilio.com/v1/DialingPermissions"
NUM = {"sid": "PN1", "phone_number": "+14155550100", "capabilities": {"voice": True}}


class Resp:
	def __init__(self, status, body):
		self.status_code, self._body = status, body
		self.text = json.dumps(body)

	def json(self):
		return self._body


class FakeTwilio:
	"""Twilio holati: yaratilgan narsalar ro'yxatlarda saqlanadi, shunda ikkinchi ishga tushirish ularni «ko'radi»."""

	def __init__(self, type_="Full", numbers=(NUM,), uz=False, available=()):
		self.account = {"sid": SID, "type": type_, "status": "active"}
		self.numbers, self.available = list(numbers), list(available)
		self.uz = uz
		self.cls, self.creds, self.trunks, self.trunk_cls = [], {}, [], {}
		self.calls, self.fail = [], {}
		self.verified = []

	def get(self, url, params=None, auth=None, timeout=None):
		return self._do("GET", url, params or {}, auth)

	def post(self, url, data=None, auth=None, timeout=None):
		return self._do("POST", url, data or {}, auth)

	def posts(self, part=""):
		return [(u, d) for m, u, d in self.calls if m == "POST" and part in u]

	def _do(self, method, url, data, auth):
		assert auth == (SID, TOKEN), auth
		self.calls.append((method, url, data))
		if (method, url) in self.fail:
			return Resp(*self.fail[(method, url)])
		ok = lambda body: Resp(200, body)  # noqa: E731
		if url == f"{API}.json":
			return ok(self.account)
		if url == f"{API}/IncomingPhoneNumbers.json":
			if method == "POST":
				n = {"sid": "PN9", "phone_number": data["PhoneNumber"], "capabilities": {"voice": True}}
				self.numbers.append(n)
				return Resp(201, n)
			return ok({"incoming_phone_numbers": self.numbers})
		if url == f"{API}/OutgoingCallerIds.json":
			if method == "POST":
				return Resp(201, {"validation_code": "482915", "phone_number": data["PhoneNumber"], "call_sid": "CA1"})
			return ok({"outgoing_caller_ids": [v for v in self.verified if v["phone_number"] == data.get("PhoneNumber")]})
		if url == f"{API}/AvailablePhoneNumbers/US/Local.json":
			return ok({"available_phone_numbers": self.available})
		if url == f"{GEO}/Countries/UZ":
			return ok({"iso_code": "UZ", "low_risk_numbers_enabled": self.uz})
		if url == f"{GEO}/BulkCountryUpdates":
			self.uz = json.loads(data["UpdateRequest"])[0]["low_risk_numbers_enabled"]
			return Resp(201, {"update_count": 1})
		if url == f"{API}/SIP/CredentialLists.json":
			if method == "POST":
				cl = {"sid": f"CL{len(self.cls) + 1}", "friendly_name": data["FriendlyName"]}
				self.cls.append(cl)
				self.creds[cl["sid"]] = []
				return Resp(201, cl)
			return ok({"credential_lists": self.cls})
		m = re.fullmatch(rf"{API}/SIP/CredentialLists/(CL\d+)/Credentials(?:/(CR\d+))?\.json", url)
		if m:
			cl, cr = m.groups()
			if method == "POST" and not cr:
				c = {"sid": f"CR{len(self.creds[cl]) + 1}", "username": data["Username"], "password": data["Password"]}
				self.creds[cl].append(c)
				return Resp(201, c)
			if method == "POST":
				next(c for c in self.creds[cl] if c["sid"] == cr)["password"] = data["Password"]
				return ok({"sid": cr})
			return ok({"credentials": [{"sid": c["sid"], "username": c["username"]} for c in self.creds[cl]]})
		if url == f"{TR}/Trunks":
			if method == "POST":
				t = {"sid": f"TK{len(self.trunks) + 1}", "friendly_name": data["FriendlyName"],
				     "domain_name": data["DomainName"], "secure": data["Secure"] == "true"}
				self.trunks.append(t)
				self.trunk_cls[t["sid"]] = []
				return Resp(201, t)
			return ok({"trunks": self.trunks, "meta": {}})
		m = re.fullmatch(rf"{TR}/Trunks/(TK\d+)(/CredentialLists)?", url)
		if m:
			tk, sub = m.groups()
			t = next(t for t in self.trunks if t["sid"] == tk)
			if sub and method == "POST":
				self.trunk_cls[tk].append(data["CredentialListSid"])
				return Resp(201, {"sid": data["CredentialListSid"]})
			if sub:
				return ok({"credential_lists": [{"sid": s} for s in self.trunk_cls[tk]], "meta": {}})
			if method == "POST":
				t.update(secure=data.get("Secure", "true") == "true", domain_name=data.get("DomainName", t["domain_name"]))
			return ok(t)
		raise AssertionError(f"kutilmagan so'rov: {method} {url}")


def run(fake, **kw):
	return tw.sozla(SID, TOKEN, http=fake, **kw)


class TestFresh(unittest.TestCase):
	def test_new_account_gets_secure_trunk_credentials_and_uz_permission(self):
		fake = FakeTwilio()
		r = run(fake)
		domain = "aiq-6789abcdef.pstn.twilio.com"
		self.assertEqual((r["sip_host"], r["sip_port"], r["sip_login"], r["chiquvchi_raqam"]),
		                 (domain, 5061, tw.LOGIN, "+14155550100"))
		self.assertEqual(fake.trunks, [{"sid": "TK1", "friendly_name": tw.NOM, "domain_name": domain, "secure": True}])
		self.assertEqual(fake.trunk_cls["TK1"], ["CL1"])
		self.assertEqual([(c["username"], c["password"]) for c in fake.creds["CL1"]], [(tw.LOGIN, r["sip_parol"])])
		self.assertTrue(fake.uz)
		update = json.loads(fake.posts("BulkCountryUpdates")[0][1]["UpdateRequest"])
		self.assertEqual(update, [{"iso_code": "UZ", "low_risk_numbers_enabled": True,
		                           "high_risk_special_numbers_enabled": False, "high_risk_tollfraud_numbers_enabled": False}])
		self.assertFalse(fake.posts("/PhoneNumbers"))  # raqam trunk'ga biriktirilmaydi (kiruvchi sozlamasi o'zgarmasin)
		self.assertEqual(r["ogohlantirishlar"], [])
		self.assertTrue(r["qadamlar"])

	def test_generated_password_meets_twilio_rules(self):
		parol = run(FakeTwilio())["sip_parol"]
		self.assertGreaterEqual(len(parol), 12)
		for pattern in (r"\d", r"[a-z]", r"[A-Z]"):
			self.assertRegex(parol, pattern)


class TestRerun(unittest.TestCase):
	def test_second_run_reuses_everything_and_rotates_password(self):
		fake = FakeTwilio()
		first = run(fake)
		fake.trunks[0]["secure"] = False  # kimdir Console'da o'chirib qo'ygan
		fake.calls.clear()
		second = run(fake)
		self.assertEqual((len(fake.trunks), len(fake.cls), len(fake.creds["CL1"]), fake.trunk_cls["TK1"]), (1, 1, 1, ["CL1"]))
		self.assertTrue(fake.trunks[0]["secure"])
		self.assertNotEqual(first["sip_parol"], second["sip_parol"])
		self.assertEqual(fake.creds["CL1"][0]["password"], second["sip_parol"])
		self.assertFalse(fake.posts("BulkCountryUpdates"))  # ruxsat allaqachon bor
		self.assertEqual(second["sip_host"], first["sip_host"])


class TestNumbers(unittest.TestCase):
	def test_configured_number_is_preferred(self):
		other = {"sid": "PN2", "phone_number": "+14155550199", "capabilities": {"voice": True}}
		r = run(FakeTwilio(numbers=(NUM, other)), afzal_raqam="+1 (415) 555-0199")
		self.assertEqual(r["chiquvchi_raqam"], "+14155550199")

	def test_number_without_voice_is_ignored(self):
		sms_only = {"sid": "PN3", "phone_number": "+14155550111", "capabilities": {"voice": False}}
		with self.assertRaises(tw.TwilioError) as cm:
			run(FakeTwilio(numbers=(sms_only,)))
		self.assertTrue(cm.exception.raqam_kerak)

	def test_no_number_asks_before_changing_anything(self):
		fake = FakeTwilio(numbers=())
		with self.assertRaises(tw.TwilioError) as cm:
			run(fake)
		self.assertTrue(cm.exception.raqam_kerak)
		self.assertEqual(fake.posts(), [])

	def test_buys_us_number_without_address_requirement(self):
		fake = FakeTwilio(numbers=(), available=[
			{"phone_number": "+12025550101", "capabilities": {"voice": True}, "address_requirements": "any"},
			{"phone_number": "+12025550102", "capabilities": {"voice": True}, "address_requirements": "none"},
		])
		r = run(fake, sotib_ol=True)
		self.assertEqual(r["chiquvchi_raqam"], "+12025550102")
		self.assertEqual(fake.posts("IncomingPhoneNumbers")[0][1], {"PhoneNumber": "+12025550102"})
		search = next(d for m, u, d in fake.calls if u.endswith("/US/Local.json"))
		self.assertEqual(search.get("VoiceEnabled"), "true")
		self.assertTrue(any("sotib olindi" in q for q in r["qadamlar"]))


class TestAccount(unittest.TestCase):
	def test_trial_account_is_set_up_with_warning(self):
		r = run(FakeTwilio(type_="Trial"))
		self.assertTrue(r["sip_host"])
		self.assertTrue(any("Upgrade" in w for w in r["ogohlantirishlar"]))

	def test_bad_credentials(self):
		fake = FakeTwilio()
		fake.fail[("GET", f"{API}.json")] = (401, {"code": 20003, "message": "Authenticate", "status": 401})
		with self.assertRaises(tw.TwilioError) as cm:
			run(fake)
		self.assertIn("Auth Token noto‘g‘ri", str(cm.exception))
		self.assertFalse(cm.exception.raqam_kerak)

	def test_twilio_error_is_shown_with_code(self):
		fake = FakeTwilio()
		fake.fail[("POST", f"{TR}/Trunks")] = (400, {"code": 21245, "message": "Trunking is not available", "status": 400})
		with self.assertRaises(tw.TwilioError) as cm:
			run(fake)
		self.assertIn("21245", str(cm.exception))
		self.assertIn("Trunking is not available", str(cm.exception))


if __name__ == "__main__":
	unittest.main()


class TestTasdiqlash(unittest.TestCase):
	"""Trial akkaunt raqam sotib olishdan oldin o'z raqamini tasdiqlashi kerak (Twilio 21404)."""

	def test_verification_returns_code_and_delays_call(self):
		fake = FakeTwilio(type_="Trial")
		r = tw.tasdiqlash(SID, TOKEN, "998 99 801 10 26", http=fake)
		self.assertEqual(r, {"kod": "482915", "telefon": "+998998011026", "tasdiqlangan": False})
		[(url, data)] = fake.posts("OutgoingCallerIds")
		self.assertEqual(data["PhoneNumber"], "+998998011026")
		self.assertGreaterEqual(int(data["CallDelay"]), 10)  # kodni ekranda o'qib olishga vaqt

	def test_already_verified_number_is_not_called(self):
		fake = FakeTwilio(type_="Trial")
		fake.verified = [{"phone_number": "+998998011026"}]
		r = tw.tasdiqlash(SID, TOKEN, "+998998011026", http=fake)
		self.assertTrue(r["tasdiqlangan"])
		self.assertEqual(fake.posts("OutgoingCallerIds"), [])

	def test_bad_phone_is_rejected(self):
		with self.assertRaises(tw.TwilioError):
			tw.tasdiqlash(SID, TOKEN, "12", http=FakeTwilio())

	def test_trial_purchase_error_says_to_verify_first(self):
		fake = FakeTwilio(type_="Trial", numbers=(), available=[{"phone_number": "+14155550199", "capabilities": {"voice": True}}])
		fake.fail[("POST", f"{API}/IncomingPhoneNumbers.json")] = (
			400, {"code": 21404, "message": "Trial accounts must verify a phone number before purchasing a Twilio number.", "status": 400})
		with self.assertRaises(tw.TwilioError) as cm:
			tw.sozla(SID, TOKEN, sotib_ol=True, http=fake)
		self.assertIn("Raqamimni tasdiqlash", str(cm.exception))

	def test_limited_trial_verification_says_upgrade(self):
		fake = FakeTwilio(type_="Trial")
		fake.fail[("POST", f"{API}/OutgoingCallerIds.json")] = (
			400, {"code": 10002, "message": "Sorry! Placing verification calls is not supported on trial accounts.", "status": 400})
		with self.assertRaises(tw.TwilioError) as cm:
			tw.tasdiqlash(SID, TOKEN, "+998998011026", http=fake)
		self.assertIn("Upgrade", str(cm.exception))
