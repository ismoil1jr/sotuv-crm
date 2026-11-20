"""«Qo'ng'iroq AI agent» sahifasi uchun API (page/ai_qongiroq_agent).

Ko'rish huquqi AI Qongiroq doctype'ining o'zidan (shop bo'yicha cheklov — permissions.shop_query):
admin hammasini, sotuv menejeri o'z do'konini ko'radi. Qo'ng'iroqni boshlash, to'xtatish va tasdiqlash —
Sotuv menejeri / admin.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, now_datetime, nowdate

from sotuv_crm.ai_qongiroq import ishchi, korsatma, qoidalar

DT = ishchi.DT
ROLES = {"System Manager", "Marketplace Manager", "Shop Sales Manager"}
ADMIN_ROLES = {"System Manager", "Marketplace Manager"}
LIST_FIELDS = ["name", "holat", "natija", "mijoz_ismi", "telefon", "murojaat", "shop", "boshlandi", "davomiyligi",
               "simulyatsiya", "avto", "brauzer", "tasdiqlandi", "manzil_tasdiqlandi", "tovar_nomi", "soni", "narx", "creation"]
VIEWS = ("jonli", "tasdiq", "bugun", "hammasi")
SIM_PHONE = "998900000000"


def _check():
	if not ROLES & set(frappe.get_roles()):
		frappe.throw(_("Bu sahifa sotuv menejerlari uchun"), frappe.PermissionError)


def _is_admin():
	return bool(ADMIN_ROLES & set(frappe.get_roles()))


def _view_filters(view):
	if view == "jonli":
		return {"holat": ["in", ishchi.FAOL]}
	if view == "tasdiq":
		return {"natija": "Oladi", "tasdiqlandi": 0}
	if view == "bugun":
		return {"creation": [">=", nowdate()]}
	return {}


@frappe.whitelist()
def holat():
	"""Sahifa tepasidagi holat: sozlamalar tayyormi, rejim, bugungi sonlar va taxminiy xarajat."""
	_check()
	c = ishchi.cfg()
	today = frappe.get_list(DT, filters={"creation": [">=", nowdate()], "simulyatsiya": 0},
	                        fields=["davomiyligi", "narx", "natija"], limit_page_length=0)
	counts = {v: len(frappe.get_list(DT, filters=_view_filters(v), pluck="name", limit_page_length=500)) for v in VIEWS[:2]}
	return {
		"yoqilgan": cint(c.get("yoqilgan")),
		"rejim": c.get("rejim") or "Sinov",
		"avto": cint(c.get("avto_qongiroq")),
		"kamchiliklar": korsatma.kamchiliklar(c),
		"brauzer_kamchiliklar": qoidalar.brauzer_sabablar(c),
		"navbat": ishchi.queue_name(),
		"admin": _is_admin(),
		"sonlar": counts,
		"bugun": {
			"soni": len(today),
			"daqiqa": round(sum(cint(r.davomiyligi) for r in today) / 60, 1),
			"narx": round(sum(float(r.narx or 0) for r in today), 2),
			"oladi": sum(1 for r in today if r.natija == "Oladi"),
		},
	}


@frappe.whitelist()
def royxat(view="hammasi", q=None, limit=80):
	_check()
	filters = _view_filters(view if view in VIEWS else "hammasi")
	or_filters = None
	if q and q.strip():
		like = f"%{q.strip()}%"
		or_filters = [["mijoz_ismi", "like", like], ["telefon", "like", like], ["name", "like", like],
		              ["normal_telefon", "like", like]]
	return frappe.get_list(DT, filters=filters, or_filters=or_filters, fields=LIST_FIELDS, order_by="creation desc",
	                       limit_page_length=min(cint(limit) or 80, 300))


@frappe.whitelist()
def qongiroq(name):
	_check()
	doc = frappe.get_doc(DT, name)
	doc.check_permission("read")
	data = doc.as_dict(no_default_fields=False)
	data["gaplar"] = _json(doc.gaplar, [])
	data["jurnal"] = _json(doc.jurnal, [])
	data.pop("transkript", None)
	data["murojaat_holat"] = frappe.db.get_value("Murojaat", doc.murojaat, "holat") if doc.murojaat else None
	data["can_write"] = bool(frappe.has_permission(DT, "write", doc=doc))
	return data


def _json(value, default):
	try:
		return json.loads(value) if value else default
	except ValueError:
		return default


def _user_shop():
	from sotuv_crm.permissions import get_user_shop, member_shop

	return get_user_shop() or member_shop()


@frappe.whitelist(methods=["POST"])
def boshlash(murojaat=None, telefon=None, ism=None, shop=None, simulyatsiya=0):
	"""Yangi AI qo'ng'iroq: murojaat bo'yicha yoki raqam bo'yicha. Simulyatsiya — kalitsiz soxta suhbat."""
	_check()
	sim = cint(simulyatsiya)
	tovar = tovar_nomi = None
	if murojaat:
		lead = frappe.get_doc("Murojaat", murojaat)
		lead.check_permission("read")
		telefon, ism, shop = lead.normal_telefon or lead.telefon, lead.mijoz_ismi, lead.shop
		tovar, tovar_nomi = lead.tovar, lead.tovar_nomi
	else:
		own = _user_shop()
		if not _is_admin():
			shop = own
		shop = shop or own
		if not shop and not sim:
			frappe.throw(_("Do‘konni tanlang"))
	if not telefon and sim:
		telefon = SIM_PHONE
	normal = qoidalar.raqam(telefon)
	# Simulyatsiyada faqat raqam tekshiriladi (qo'lda xato yozilgan raqam, masalan +999…, ham qabul qilinmasin)
	reasons = qoidalar.sabablar(ishchi.cfg(), normal, now_datetime().time(), ishchi.faol_soni(), simulyatsiya=sim)
	if reasons:
		frappe.throw("<br>".join(frappe.utils.escape_html(r) for r in reasons), title=_("Qo‘ng‘iroq qilib bo‘lmaydi"))
	if not sim:
		if frappe.db.exists(DT, {"normal_telefon": normal, "holat": ["in", ishchi.FAOL], "simulyatsiya": 0}):
			frappe.throw(_("Bu raqamga hozir AI qo‘ng‘iroq qilyapti"))
	doc = frappe.get_doc({
		"doctype": DT, "holat": "Navbatda", "murojaat": murojaat, "shop": shop, "mijoz_ismi": ism,
		"telefon": telefon, "tovar": tovar, "tovar_nomi": tovar_nomi, "boshlagan": frappe.session.user,
		"simulyatsiya": sim,
	}).insert(ignore_permissions=True)
	ishchi.enqueue(doc.name)
	return doc.name


@frappe.whitelist(methods=["POST"])
def toxtatish(name):
	_check()
	doc = frappe.get_doc(DT, name)
	doc.check_permission("write")
	frappe.cache.set_value(ishchi.STOP_KEY.format(name), 1, expires_in_sec=900)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def tinglash(name, on=1):
	"""Jonli eshitish: sahifa har 5 soniyada qayta yuboradi — yopilsa 15 soniyada o'zi to'xtaydi."""
	_check()
	frappe.get_doc(DT, name).check_permission("read")
	key = ishchi.LISTEN_KEY.format(name)
	if cint(on):
		frappe.cache.set_value(key, 1, expires_in_sec=15)
	else:
		frappe.cache.delete_value(key)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def tasdiqlash(name, tovar=None, soni=None, manzil=None, izoh=None):
	"""Menejer AI yig'gan buyurtmani tasdiqlaydi (variant A): murojaat «Buyurtma berdi» + Menejer Xulosasi.
	Sinov qo'ng'irog'ida (simulyatsiya, brauzer) faqat qo'ng'iroq hujjati belgilanadi."""
	_check()
	doc = frappe.get_doc(DT, name)
	doc.check_permission("write")
	if doc.natija != "Oladi":
		frappe.throw(_("Faqat «Oladi» natijali qo‘ng‘iroq tasdiqlanadi"))
	if cint(doc.tasdiqlandi):
		frappe.throw(_("Bu buyurtma allaqachon tasdiqlangan"))
	if tovar:
		if not frappe.db.exists("Item", tovar):
			frappe.throw(_("Tovar topilmadi: {0}").format(tovar))
		doc.tovar, doc.tovar_nomi = tovar, frappe.db.get_value("Item", tovar, "item_name")
	if soni is not None and str(soni).strip():
		doc.soni = min(max(cint(soni), 1), 99)
	if manzil and manzil.strip():
		doc.toliq_manzil = manzil.strip()[:500]
	if not doc.toliq_manzil:
		frappe.throw(_("Yetkazish manzili yo‘q — avval manzilni kiriting"))
	values = {"tovar": doc.tovar, "tovar_nomi": doc.tovar_nomi, "soni": doc.soni or 1, "toliq_manzil": doc.toliq_manzil,
	          "tasdiqlandi": 1, "tasdiqlagan": frappe.session.user, "tasdiq_vaqti": now_datetime()}
	frappe.db.set_value(DT, name, values, update_modified=True)
	sinov = cint(doc.simulyatsiya) or cint(doc.brauzer)
	if not sinov and doc.murojaat:
		_murojaat_buyurtma(doc, izoh)
	ishchi.list_update(name)
	return {"ok": True, "sinov": sinov}


def _murojaat_buyurtma(doc, izoh):
	meta = frappe.get_meta("Murojaat")
	lead = frappe.db.get_value("Murojaat", doc.murojaat, ["name", "shop", "mijoz_ismi", "telefon"], as_dict=True)
	values = {"holat": "Buyurtma berdi", "aloqa_vaqt": now_datetime(), "menejer": frappe.session.user}
	if doc.tovar and frappe.db.exists("Item", doc.tovar):
		values.update(tovar=doc.tovar, tovar_nomi=doc.tovar_nomi)
	if meta.has_field("soni"):
		values["soni"] = doc.soni or 1
	if meta.has_field("manzil"):
		values["manzil"] = doc.toliq_manzil
	frappe.db.set_value("Murojaat", lead.name, values, update_modified=False)
	text = [f"✅ AI qo‘ng‘iroq {doc.name} bo‘yicha buyurtma tasdiqlandi",
	        f"Tovar: {doc.tovar_nomi or doc.tovar or '—'} × {doc.soni or 1}", f"Manzil: {doc.toliq_manzil}"]
	if izoh and izoh.strip():
		text.append(izoh.strip())
	frappe.get_doc({
		"doctype": "Menejer Xulosasi", "murojaat": lead.name, "mijoz_ismi": lead.mijoz_ismi, "telefon": lead.telefon,
		"shop": lead.shop, "kanal": "Qo‘ng‘iroq", "natija": "Oladi", "menejer": frappe.session.user,
		"izoh": "\n".join(text)[:1000],
	}).insert(ignore_permissions=True)


@frappe.whitelist()
def murojaat_qongiroqlari(murojaat):
	"""Murojaat formasi uchun: shu murojaat bo'yicha AI qo'ng'iroqlar."""
	_check()
	frappe.get_doc("Murojaat", murojaat).check_permission("read")
	return frappe.get_list(DT, filters={"murojaat": murojaat}, fields=LIST_FIELDS, order_by="creation desc")


# ---------- Brauzer sinovi (WebRTC, mikrofon) ----------


@frappe.whitelist(methods=["POST"])
def brauzer_boshlash(sdp, murojaat=None, ism=None, shop=None):
	"""Admin mikrofon orqali mijoz o'rnida gaplashadi: Twilio kerak emas, faqat OpenAI kalit.
	Brauzer SDP offer yuboradi -> OpenAI javob SDP -> brauzer ulanadi; suhbatni server sideband orqali kuzatadi
	(transkript, asboblar, yozuv — haqiqiy qo'ng'iroqdagidek). Murojaatga yozilmaydi."""
	_check()
	if not sdp or not str(sdp).strip():
		frappe.throw(_("SDP offer yo‘q"))
	tovar = tovar_nomi = telefon = None
	if murojaat:
		lead = frappe.get_doc("Murojaat", murojaat)
		lead.check_permission("read")
		telefon, ism, shop, tovar, tovar_nomi = lead.normal_telefon or lead.telefon, lead.mijoz_ismi, lead.shop, lead.tovar, lead.tovar_nomi
	else:
		own = _user_shop()
		shop = (shop if _is_admin() else None) or own
	doc = frappe.get_doc({
		"doctype": DT, "holat": "Navbatda", "murojaat": murojaat, "shop": shop, "mijoz_ismi": ism or _("Brauzer sinovi"),
		"telefon": telefon, "tovar": tovar, "tovar_nomi": tovar_nomi, "boshlagan": frappe.session.user, "brauzer": 1,
	}).insert(ignore_permissions=True)
	answer = ishchi.brauzer_sessiya(doc, sdp)
	ishchi.enqueue(doc.name)
	return {"name": doc.name, "sdp": answer}


# ---------- Sozlash paneli ----------

OCHIQ = ("yoqilgan", "rejim", "sinov_raqamlar", "avto_qongiroq", "maks_daqiqa", "live_model", "ovoz", "backend_model",
         "store", "qoshimcha_korsatma", "sip_host", "sip_port", "sip_login", "chiquvchi_raqam", "twilio_account_sid")
YASHIRIN = ("openai_api_kalit", "sip_parol", "twilio_auth_token")


def _only_admin():
	if not _is_admin():
		frappe.throw(_("Sozlamalarni faqat administrator o‘zgartiradi"), frappe.PermissionError)


@frappe.whitelist()
def sozlamalar():
	_check()
	_only_admin()
	c = ishchi.cfg()
	out = {k: c.get(k) for k in OCHIQ}
	out.update({f"{k}_bor": bool(c.get(k)) for k in YASHIRIN})
	return out


@frappe.whitelist(methods=["POST"])
def sozlamalarni_saqlash(values):
	"""Sahifadagi «⚙ Sozlash»: faqat berilgan maydonlar yoziladi; bo'sh qoldirilgan kalit/parol — eskisi qoladi."""
	_check()
	_only_admin()
	values = frappe.parse_json(values) or {}
	doc = frappe.get_single(ishchi.SETTINGS)
	for k in OCHIQ:
		if k in values:
			doc.set(k, values[k])
	for k in YASHIRIN:
		if (values.get(k) or "").strip():
			doc.set(k, values[k].strip())
	doc.save()
	return sozlamalar()


@frappe.whitelist(methods=["POST"])
def kalitni_tekshir():
	"""OpenAI kaliti ishlaydimi va ovozli modelga ruxsat bormi."""
	_check()
	_only_admin()
	from sotuv_crm.ai_qongiroq import openai_live

	c = ishchi.cfg()
	if not c.get("openai_api_kalit"):
		return {"ok": False, "xabar": _("OpenAI API kalit kiritilmagan")}
	ok, xabar = openai_live.check_key(c["openai_api_kalit"], c.get("live_model") or korsatma.DEFAULT_LIVE)
	return {"ok": ok, "xabar": xabar}


@frappe.whitelist(methods=["POST"])
def twilio_sozlash(account_sid=None, auth_token=None, raqam_sotib_ol=0):
	"""«⚡ Twilio’ni avtomatik sozlash»: Account SID + Auth Token bilan SIP trunk, login-parol, O'zbekistonga ruxsat va
	chiquvchi raqamni Twilio'da o'zi sozlaydi va SIP maydonlarini to'ldiradi. Bo'sh token — saqlangani ishlatiladi.
	Raqam yo'q bo'lsa {"ok": False, "raqam_kerak": True} — sahifa AQSh raqamini sotib olishni so'raydi (raqam_sotib_ol=1)."""
	_check()
	_only_admin()
	from sotuv_crm.ai_qongiroq import twilio_sozla

	doc = frappe.get_single(ishchi.SETTINGS)
	sid = (account_sid or "").strip() or doc.twilio_account_sid
	token = (auth_token or "").strip() or doc.get_password("twilio_auth_token", raise_exception=False)
	if not (sid and token):
		frappe.throw(_("Twilio Account SID va Auth Token kiriting (Twilio Console → Account Info)"), title=_("Twilio"))
	doc.twilio_account_sid = sid
	doc.twilio_auth_token = token
	doc.save()
	frappe.db.commit()  # Twilio'da nimadir yaratilgan bo'lishi mumkin — kalitlar keyingi urinish uchun saqlanib qolsin
	try:
		r = twilio_sozla.sozla(sid, token, afzal_raqam=doc.chiquvchi_raqam, sotib_ol=bool(cint(raqam_sotib_ol)))
	except twilio_sozla.TwilioError as e:
		return {"ok": False, "xabar": str(e), "raqam_kerak": e.raqam_kerak}
	for k in ("sip_host", "sip_port", "sip_login", "sip_parol", "chiquvchi_raqam"):
		doc.set(k, r[k])
	doc.save()
	return {"ok": True, "sip_host": r["sip_host"], "chiquvchi_raqam": r["chiquvchi_raqam"],
	        "qadamlar": r.get("qadamlar") or [], "ogohlantirishlar": r.get("ogohlantirishlar") or []}
