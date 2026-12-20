"""«Qo'ng'iroq AI agent» sahifasi uchun API (page/ai_qongiroq_agent).

Ko'rish huquqi AI Qongiroq doctype'ining o'zidan (shop bo'yicha cheklov — permissions.shop_query):
admin hammasini, sotuv menejeri o'z do'konini ko'radi. Qo'ng'iroqni boshlash, to'xtatish va tasdiqlash —
Sotuv menejeri / admin.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime, nowdate

from sotuv_crm.ai_qongiroq import eshitish, ishchi, korsatma, qoidalar

DT = ishchi.DT
ROLES = {"System Manager", "Marketplace Manager", "Shop Sales Manager"}
ADMIN_ROLES = {"System Manager", "Marketplace Manager"}
LIST_FIELDS = ["name", "holat", "natija", "mijoz_ismi", "telefon", "murojaat", "boshlandi", "davomiyligi",
               "simulyatsiya", "avto", "brauzer", "provayder", "tasdiqlandi", "manzil_tasdiqlandi", "tovar_nomi", "soni", "narx", "creation"]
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
		"gemini_kamchiliklar": qoidalar.gemini_sabablar(c),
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
	from sotuv_crm.permissions import default_shop

	return default_shop()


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
		shop = _user_shop()
		if not shop and not sim:
			frappe.throw(_("Sotuv sozlamalarida «Asosiy do‘kon»ni tanlang"))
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
	if doc.provayder == "Gemini" and cint(doc.brauzer):
		# Gemini sinovida fon ishchisi yo'q: server o'zi yakunlaydi, sinov brauzeri «tugadi» hodisasidan uziladi
		doc = _gemini(name, faol=False)  # qator qulfi bilan qayta o'qiladi (brauzer shu payt yozayotgan bo'lishi mumkin)
		if doc.holat in ishchi.FAOL:
			_gemini_yakunla(doc, sabab="Admin to‘xtatdi")
		return {"ok": True}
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
	Matnli simulyatsiyada faqat qo'ng'iroq hujjati belgilanadi. Brauzer sinovi — odam haqiqiy murojaat bo'yicha
	gaplashgan: natijasi murojaatga o'zi yozilmaydi, lekin menejer tasdiqlasa yoziladi (2026-12-15)."""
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
	sinov = cint(doc.simulyatsiya)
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


def _sinov_hujjati(murojaat=None, ism=None, shop=None, **extra):
	"""Brauzer sinovi uchun AI Qongiroq: murojaat tanlansa — mijoz, tovar va do'kon undan."""
	tovar = tovar_nomi = telefon = None
	if murojaat:
		lead = frappe.get_doc("Murojaat", murojaat)
		lead.check_permission("read")
		telefon, ism, shop, tovar, tovar_nomi = lead.normal_telefon or lead.telefon, lead.mijoz_ismi, lead.shop, lead.tovar, lead.tovar_nomi
	else:
		shop = _user_shop()
	return frappe.get_doc({
		"doctype": DT, "holat": "Navbatda", "murojaat": murojaat, "shop": shop, "mijoz_ismi": ism or _("Brauzer sinovi"),
		"telefon": telefon, "tovar": tovar, "tovar_nomi": tovar_nomi, "boshlagan": frappe.session.user, "brauzer": 1, **extra,
	}).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def brauzer_boshlash(sdp, murojaat=None, ism=None, shop=None):
	"""Admin mikrofon orqali mijoz o'rnida gaplashadi: Twilio kerak emas, faqat OpenAI kalit.
	Brauzer SDP offer yuboradi -> OpenAI javob SDP -> brauzer ulanadi; suhbatni server sideband orqali kuzatadi
	(transkript, asboblar, yozuv — haqiqiy qo'ng'iroqdagidek). Murojaatga yozilmaydi."""
	_check()
	if not sdp or not str(sdp).strip():
		frappe.throw(_("SDP offer yo‘q"))
	doc = _sinov_hujjati(murojaat, ism, shop)
	answer = ishchi.brauzer_sessiya(doc, sdp)
	ishchi.enqueue(doc.name)
	return {"name": doc.name, "sdp": answer}


# ---------- Gemini bilan brauzer sinovi ----------
# Gemini Live'da sideband yo'q: brauzer Gemini'ga o'zi ulanadi (WebSocket, bir martalik token bilan — API kalit
# brauzerga chiqmaydi, ko'rsatma va asboblar tokenga qulflanadi). Asboblar, transkript, natija va yozuv shu
# endpointlar orqali serverda saqlanadi va sahifaga OpenAI sinovidagi realtime hodisalar bilan chiqadi.


@frappe.whitelist(methods=["POST"])
def gemini_boshlash(murojaat=None, ism=None, shop=None):
	_check()
	from sotuv_crm.ai_qongiroq import gemini_live
	from sotuv_crm.ai_qongiroq.jarayon import VAQT_TUGADI

	c = ishchi.cfg()
	reasons = qoidalar.gemini_sabablar(c)
	if reasons:
		frappe.throw("<br>".join(reasons), title=_("Sinovni boshlab bo‘lmaydi"))
	doc = _sinov_hujjati(murojaat, ism, shop, provayder="Gemini")
	ctx = ishchi.kontekst(doc, c)
	setup = gemini_live.setup(c, ctx)
	try:
		token = gemini_live.token(c["gemini_api_kalit"], setup)
	except gemini_live.GeminiError as e:
		ishchi._fail(doc.name, "Xato", str(e))
		frappe.throw(frappe.utils.escape_html(str(e)), title=_("Gemini sessiyasi ochilmadi"))
	oqim, oqim_xato = _oqim_token(c)
	frappe.db.set_value(DT, doc.name, "boshlandi", now_datetime(), update_modified=False)
	return {"name": doc.name, "token": token, "url": gemini_live.WS_URL, "setup": gemini_live.mijoz_setup(setup),
	        "salom": korsatma.salom(ctx), "eshitish": eshitish.rejim(c), "maks_soniya": (cint(c.get("maks_daqiqa")) or 8) * 60,
	        "vaqt_tugadi": VAQT_TUGADI, "oqim": oqim, "oqim_xato": oqim_xato}


def _oqim_token(c):
	"""«Aniq» rejimda ikkinchi bir martalik token — oqimli eshitish sessiyasi uchun. Ochilmasa qo'ng'iroq to'xtamaydi:
	sahifa gapni kesib yozishga (gemini_eshit) o'tadi. Qaytaradi: (oqim yoki None, sahifaga ko'rsatiladigan xabar yoki None)."""
	from sotuv_crm.ai_qongiroq import gemini_live

	if eshitish.rejim(c) != "aniq":
		return None, None
	full = gemini_live.oqim_setup(c)
	if not full:
		return None, None
	try:
		token = gemini_live.token(c["gemini_api_kalit"], full)
	except gemini_live.GeminiError as e:
		frappe.log_error(title="Gemini oqimli eshitish tokeni", message=str(e))
		return None, _("Oqimli eshitish ochilmadi — gap kesib yoziladi")
	return {"token": token, "url": gemini_live.WS_URL, "setup": gemini_live.mijoz_setup(full),
	        "model": full["model"].removeprefix("models/")}, None


class _Store(ishchi.FrappeStore):
	"""Gemini endpointlari uchun: so'rov o'rtasida commit qilinmaydi (qator qulfi so'rov oxirigacha turadi),
	realtime hodisalar commit'dan keyin ketadi."""

	def set(self, **fields):
		frappe.db.set_value(DT, self.name, fields, update_modified=False)
		if "holat" in fields or "natija" in fields:
			ishchi.list_update(self.name)

	def publish(self, event, data):
		frappe.publish_realtime(event, {"name": self.name, **data}, doctype=DT, docname=self.name, after_commit=True)


def _gemini(name, faol=True):
	"""Brauzer transkript, asbob va yakunni parallel yuborishi mumkin — hammasi bitta qatorni yozadi. Yangi tranzaksiya
	ochib (eski snapshot qolmasin) qatorni qulflaymiz: so'rovlar navbat bilan o'tadi va MariaDB «Record has changed
	since last read» (1020) bermaydi."""
	_check()
	frappe.db.commit()
	frappe.db.sql(f"select name from `tab{DT}` where name=%s for update", name)
	doc = frappe.get_doc(DT, name)
	doc.check_permission("write")
	if not (cint(doc.brauzer) and doc.provayder == "Gemini"):
		frappe.throw(_("Bu Gemini sinovi emas"))
	if faol and doc.holat not in ishchi.FAOL:
		frappe.throw(_("Sinov allaqachon tugagan"))
	return doc


def _ms(doc):
	start = doc.javob_berdi or doc.boshlandi
	return int((now_datetime() - get_datetime(start)).total_seconds() * 1000) if start else None


@frappe.whitelist(methods=["POST"])
def gemini_ulandi(name):
	"""Brauzer Gemini'ga ulandi (setupComplete) — suhbat boshlandi."""
	doc = _gemini(name)
	if not doc.javob_berdi:
		store = _Store(name)
		store.set(holat="Gaplashmoqda", javob_berdi=now_datetime())
		store.publish("ai_qongiroq_holat", {"holat": "Gaplashmoqda", "javob_berdi": str(now_datetime())})
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def gemini_eshit(name, audio, savol=None):
	"""«Aniq eshitish»: mijozning bitta gapi (16 kHz mono WAV, base64, ≤ 20 s) -> Gemini Flash -> matn. Qator qulflanmaydi
	(so'rov 1–3 soniya) — faqat faol brauzer sinovi va yozish huquqi tekshiriladi. Bo'sh matn — shovqin.
	Gemini xatosi (kalit, 429) istisno emas: {"matn": "", "xato": "<o'zbekcha xabar>"} — suhbat to'xtamasin."""
	_check()
	doc = frappe.get_doc(DT, name)
	doc.check_permission("write")
	if not (cint(doc.brauzer) and doc.provayder == "Gemini"):
		frappe.throw(_("Bu Gemini sinovi emas"))
	if doc.holat not in ishchi.FAOL:
		frappe.throw(_("Sinov allaqachon tugagan"))
	return eshitish.eshit(name, audio, savol, doc, ishchi.cfg())


@frappe.whitelist(methods=["POST"])
def gemini_gaplar(name, bolaklar):
	"""Transkript bo'laklari [{kim: ai|mijoz, matn, ms}] — brauzer har ~1 soniyada yig'ib yuboradi."""
	from sotuv_crm.ai_qongiroq.transkript import Transkript

	doc = _gemini(name)
	t = Transkript(_json(doc.gaplar, []))
	touched = {}
	for b in (frappe.parse_json(bolaklar) or [])[:500]:
		if not isinstance(b, dict) or b.get("kim") not in ("ai", "mijoz"):
			continue
		res = t.add(b["kim"], str(b.get("matn") or "")[:2000], cint(b.get("ms")), cint(b.get("ms")))
		if res:
			touched[res[0]] = touched.get(res[0], False) or res[1]
	if touched:
		store = _Store(name)
		store.set(gaplar=json.dumps(t.lines, ensure_ascii=False), transkript=t.matn())
		for i in sorted(touched):
			line = t.lines[i]
			store.publish("ai_qongiroq_gap", {"i": i, "kim": line["kim"], "yangi": touched[i], "matn": line["matn"],
			                                  "start_ms": line["start_ms"]})
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def gemini_asbob(name, nom, args=None):
	"""Gemini chaqirgan asbob — OpenAI'dagi bilan bir xil Asboblar (serverda tekshiriladi). Holat (manzil qismlari)
	har so'rovda hujjatdan tiklanadi. Qaytaradi: {natija — Gemini'ga, tugatish — xayrlashib bo'ldimi}."""
	from sotuv_crm.ai_qongiroq.asboblar import Asboblar
	from sotuv_crm.ai_qongiroq.jarayon import MAYDONLAR

	doc = _gemini(name)
	args = frappe.parse_json(args) if args else {}
	if not isinstance(args, dict):
		args = {}
	store = _Store(name)
	katalog = ishchi.kontekst(doc, ishchi.cfg())["katalog"]
	asboblar = Asboblar(store, katalog, state={k: doc.get(k) for k in MAYDONLAR}, bugun=nowdate(), default_tovar=doc.tovar,
	                   qidiruv=ishchi.qidiruv(doc))
	try:
		natija = asboblar.run(str(nom or ""), args)
	except Exception as e:  # AI noto'g'ri tur yuborsa ham suhbat to'xtamasin — xato AI'ga qaytadi
		natija = {"xato": f"{type(e).__name__}: {e}"}
	jurnal = _json(frappe.db.get_value(DT, name, "jurnal"), [])
	jurnal.append({"ms": _ms(doc), "asbob": nom, "args": args, "natija": natija})
	store.set(jurnal=json.dumps(jurnal[-300:], ensure_ascii=False, default=str))
	store.publish("ai_qongiroq_asbob", {"asbob": nom, "args": args, "natija": natija,
	                                    "maydonlar": {k: asboblar.state.get(k) for k in MAYDONLAR}})
	return {"natija": natija, "tugatish": bool(asboblar.tugatish)}


YOZUV_MAKS = 25 * 1024 * 1024


@frappe.whitelist(methods=["POST"])
def gemini_tugadi(name, sabab=None, xato=None, kirish_token=0, chiqish_token=0, yozuv=None, yozuv_ext=None):
	"""Sinov tugadi (AI xayrlashdi, admin to'xtatdi, aloqa uzildi yoki sahifa yopildi): holat, davomiylik, narx va
	yozuv (brauzer yozgan audio, base64; yozuv_ext — webm, ogg yoki mp4). Ikkinchi marta chaqirilsa — o'zgarmaydi."""
	doc = _gemini(name, faol=False)
	if doc.holat in ishchi.FAOL:
		_gemini_yakunla(doc, sabab=sabab, xato=xato, kirish_token=kirish_token, chiqish_token=chiqish_token, yozuv=yozuv,
		                yozuv_ext=yozuv_ext)
	return {"ok": True}


YOZUV_EXT = ("webm", "ogg", "mp4")


def _gemini_yozuv(name, yozuv, ext):
	"""Brauzer yozuvi (base64) -> File. Buzilgan yoki juda katta bo'lsa — yozuvsiz (sinov natijasi baribir saqlanadi)."""
	import base64
	import binascii

	if len(yozuv) > YOZUV_MAKS * 4 // 3 + 4:
		return {}
	try:
		content = base64.b64decode(yozuv, validate=True)
		saved = frappe.get_doc({
			"doctype": "File", "file_name": f"{name}.{ext if ext in YOZUV_EXT else 'webm'}", "is_private": 1,
			"content": content, "attached_to_doctype": DT, "attached_to_name": name, "attached_to_field": "yozuv",
		}).save(ignore_permissions=True)
	except (binascii.Error, ValueError, frappe.ValidationError):
		frappe.log_error(title=f"AI qo'ng'iroq {name}: Gemini yozuvi saqlanmadi")
		return {}
	return {"yozuv": saved.file_url, "yozuv_manba": "Brauzer (Gemini)"}


def _gemini_yakunla(doc, sabab=None, xato=None, kirish_token=0, chiqish_token=0, yozuv=None, yozuv_ext=None):
	from sotuv_crm.ai_qongiroq import gemini_live

	now = now_datetime()
	kt, ct = cint(kirish_token), cint(chiqish_token)
	fields = {"tugadi": now, "holat": "Xato" if xato or not doc.javob_berdi else "Tugadi",
	          "tugash_sababi": (sabab or ("Xato" if xato else "Tugadi"))[:140],
	          "backend_kirish_token": kt, "backend_chiqish_token": ct, "narx": gemini_live.narx(kt, ct)}
	if xato:
		fields["xato"] = str(xato)[:1000]
	elif not doc.javob_berdi:
		fields["xato"] = _("Gemini’ga ulanilmadi")
	if doc.javob_berdi:
		fields["davomiyligi"] = max(0, int((now - get_datetime(doc.javob_berdi)).total_seconds()))
	if yozuv:
		fields.update(_gemini_yozuv(doc.name, yozuv, yozuv_ext))
	frappe.db.set_value(DT, doc.name, fields, update_modified=False)
	frappe.db.commit()
	frappe.publish_realtime("ai_qongiroq_holat", {"name": doc.name, "holat": fields["holat"], "tugadi": 1},
	                        doctype=DT, docname=doc.name)
	ishchi.list_update(doc.name)
	doc.reload()
	if ishchi.murojaatga_yozilsin(doc):  # natija Sotuv paneliga (OpenAI yo'lidagidek)
		ishchi.murojaatga_yoz(doc)
		frappe.db.commit()
	if fields.get("yozuv"):  # stereo yozuv (chap — mijoz, o'ng — AI): Gemini tahlili (OpenAI yo'lidagidek)
		from sotuv_crm.ai_qongiroq import tahlil

		tahlil.navbatga_qoy(doc.name)


# ---------- Sozlash paneli ----------

OCHIQ = ("yoqilgan", "rejim", "sinov_raqamlar", "avto_qongiroq", "maks_daqiqa", "live_model", "ovoz", "backend_model",
         "store", "qoshimcha_korsatma", "sip_host", "sip_port", "sip_login", "chiquvchi_raqam", "twilio_account_sid",
         "gemini_model", "gemini_ovoz", "gemini_eshitish", "gemini_stt_model", "gemini_oqim_model")
YASHIRIN = ("openai_api_kalit", "sip_parol", "twilio_auth_token", "gemini_api_kalit")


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


TWILIO_SID = re.compile(r"^AC[0-9a-fA-F]{32}$")


def _login_emas(sid=None, sip_login=None):
	"""Brauzer (Firefox) ⚙ Sozlash oynasiga CRM logini va parolini o'zi to'ldirib qo'yadi — bunday qiymat saqlanmasin."""
	maslahat = _("Brauzer CRM login-parolingizni o‘zi to‘ldirgan bo‘lishi mumkin — maydonni tozalab, to‘g‘ri qiymatni kiriting.")
	if sid and not TWILIO_SID.match(sid):
		frappe.throw(_("Twilio Account SID «AC» bilan boshlanadi va 34 belgidan iborat.") + " " + maslahat, title=_("Twilio"))
	if sip_login and sip_login.lower() in {frappe.session.user.lower(), "administrator"}:
		frappe.throw(_("SIP login CRM foydalanuvchi nomi bo‘lishi mumkin emas.") + " " + maslahat, title=_("SIP"))


@frappe.whitelist(methods=["POST"])
def sozlamalarni_saqlash(values):
	"""Sahifadagi «⚙ Sozlash»: faqat berilgan maydonlar yoziladi; bo'sh qoldirilgan kalit/parol — eskisi qoladi."""
	_check()
	_only_admin()
	values = frappe.parse_json(values) or {}
	for k in ("twilio_account_sid", "sip_login"):
		if isinstance(values.get(k), str):
			values[k] = values[k].strip()
	_login_emas(values.get("twilio_account_sid"), values.get("sip_login"))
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
def twilio_raqam_tasdiqlash(telefon=None):
	"""Trial Twilio: o'z raqamini tasdiqlash (Verified Caller ID). Saqlangan SID/token bilan; Twilio shu raqamga
	qo'ng'iroq qiladi, sahifa qaytgan kodni ko'rsatadi. Raqam sotib olishdan oldin shart (Twilio 21404)."""
	_check()
	_only_admin()
	from sotuv_crm.ai_qongiroq import twilio_sozla

	doc = frappe.get_single(ishchi.SETTINGS)
	sid = doc.twilio_account_sid
	token = doc.get_password("twilio_auth_token", raise_exception=False)
	if not (sid and token):
		frappe.throw(_("Avval Twilio Account SID va Auth Token kiriting va saqlang"), title=_("Twilio"))
	try:
		r = twilio_sozla.tasdiqlash(sid, token, telefon)
	except twilio_sozla.TwilioError as e:
		return {"ok": False, "xabar": str(e)}
	return {"ok": True, **r}


@frappe.whitelist(methods=["POST"])
def twilio_sozlash(account_sid=None, auth_token=None, raqam_sotib_ol=0):
	"""«⚡ Twilio’ni avtomatik sozlash»: Account SID + Auth Token bilan SIP trunk, login-parol, O'zbekistonga ruxsat va
	chiquvchi raqamni Twilio'da o'zi sozlaydi va SIP maydonlarini to'ldiradi. Bo'sh token — saqlangani ishlatiladi.
	Raqam yo'q bo'lsa {"ok": False, "raqam_kerak": True} — sahifa AQSh raqamini sotib olishni so'raydi (raqam_sotib_ol=1)."""
	_check()
	_only_admin()
	from sotuv_crm.ai_qongiroq import twilio_sozla

	_login_emas((account_sid or "").strip())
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
