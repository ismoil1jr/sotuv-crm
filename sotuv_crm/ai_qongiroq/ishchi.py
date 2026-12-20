"""AI qo'ng'iroq fon ishi: bitta AI Qongiroq = bitta ishchi (navbat `ai_qongiroq`, bo'lmasa `long`).

run(name): sessiya yaratiladi (OpenAI qo'ng'iroq qiladi) -> sideband ulanadi -> hodisalar Jarayon'dan o'tadi ->
qo'ng'iroq tugagach yakunla(): yozuv (OpenAI store yoki sideband'dan), narx, holat, murojaatga natija va
Menejer Xulosasi («🤖 AI qo'ng'iroq»). Simulyatsiya ham shu yo'ldan o'tadi (OpenAI o'rnida — Ssenariy).
Sahifaga realtime: hujjat xonasiga (doc_subscribe) — holat, gap, asbob, ovoz; ro'yxatga — list_update.
"""

import json
import math
import os
import shutil
import time

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime, nowdate

from sotuv_crm.ai_qongiroq import korsatma, openai_live, qoidalar, simulyatsiya, tahlil
from sotuv_crm.ai_qongiroq.asboblar import Asboblar
from sotuv_crm.ai_qongiroq.jarayon import Jarayon, hodisa_qisqa
from sotuv_crm.ai_qongiroq.yozuv import Yozuvchi

DT = "AI Qongiroq"
SETTINGS = "AI Qongiroq Sozlamalari"
QUEUE = "ai_qongiroq"
FAOL = ("Navbatda", "Jiringlamoqda", "Gaplashmoqda")
STOP_KEY = "ai_qongiroq:toxtat:{}"
LISTEN_KEY = "ai_qongiroq:tinglash:{}"
RECV_S = 0.2
RING_S = 200  # OpenAI jiringlashni 3 daqiqada to'xtatadi


def cfg():
	"""Sozlamalar lug'ati (parollar ochilgan holda) — korsatma/qoidalar shu bilan ishlaydi."""
	doc = frappe.get_single(SETTINGS)
	out = doc.as_dict()
	out["openai_api_kalit"] = doc.get_password("openai_api_kalit", raise_exception=False)
	out["sip_parol"] = doc.get_password("sip_parol", raise_exception=False)
	out["twilio_auth_token"] = doc.get_password("twilio_auth_token", raise_exception=False)
	out["gemini_api_kalit"] = doc.get_password("gemini_api_kalit", raise_exception=False)
	return out


def queue_name():
	from frappe.utils.background_jobs import get_queues_timeout

	return QUEUE if QUEUE in get_queues_timeout() else "long"


def faol_soni(exclude=None):
	filters = {"holat": ["in", FAOL], "simulyatsiya": 0}
	if exclude:
		filters["name"] = ["!=", exclude]
	return frappe.db.count(DT, filters)


def enqueue(name):
	frappe.enqueue("sotuv_crm.ai_qongiroq.ishchi.run", name=name, queue=queue_name(), timeout=3 * 3600,
	               job_id=f"ai_qongiroq::{name}", deduplicate=True, enqueue_after_commit=True)


class FrappeStore:
	def __init__(self, name):
		self.name = name

	def set(self, **fields):
		frappe.db.set_value(DT, self.name, fields, update_modified=False)
		frappe.db.commit()
		if "holat" in fields or "natija" in fields:
			list_update(self.name)

	def publish(self, event, data):
		frappe.publish_realtime(event, {"name": self.name, **data}, doctype=DT, docname=self.name)

	def listening(self):
		# use_local_cache=False: fon ishi bitta kontekst — aks holda birinchi None butun qo'ng'iroq davomida qaytadi
		return bool(frappe.cache.get_value(LISTEN_KEY.format(self.name), use_local_cache=False))

	def stop_requested(self):
		return bool(frappe.cache.get_value(STOP_KEY.format(self.name), use_local_cache=False))

	def now(self):
		return now_datetime()


def list_update(name):
	frappe.publish_realtime("list_update", {"doctype": DT, "name": name})


class Aloqa:
	"""Jarayon -> OpenAI: sideband buyruqlari va go'shakni qo'yish (SIP — /hangup, brauzer — session.close)."""

	def __init__(self, sideband, api_key, session_id, brauzer=False):
		self.sideband, self.api_key, self.session_id, self.brauzer = sideband, api_key, session_id, brauzer

	def send(self, event):
		self.sideband.send(event)

	def hangup(self):
		if self.brauzer:
			self.sideband.send({"type": "session.close", "event_id": "yopish"})
		else:
			openai_live.hangup(self.api_key, self.session_id)


def kontekst(doc, c):
	"""AI uchun: do'kon, murojaat va katalog (sotuv/ig_ai.catalog — Instagram AI bilan bir xil manba), mijoz qiziqqan
	tovarning to'liq kartasi (sotuv/tovar_ai.karta) va «AI Sotuvchi» sahifasidagi kompaniya bilimlari."""
	from sotuv_crm.permissions import default_shop
	from sotuv_crm.sotuv.doctype.ai_sotuvchi.ai_sotuvchi import malumot

	shop_id = default_shop() or doc.shop  # yagona kompaniya profili
	shop = frappe.db.get_value("Shop", shop_id, ["shop_name", "ig_ai_malumot"], as_dict=True) if shop_id else None
	lead = frappe.db.get_value("Murojaat", doc.murojaat, ["tovar", "tovar_nomi", "manba", "izoh"], as_dict=True) if doc.murojaat else None
	tovar_nomi = doc.tovar_nomi or (lead and lead.tovar_nomi)
	katalog, karta = [], None
	if shop_id:
		try:
			from sotuv_crm.sotuv.ig_ai import catalog, hint_match

			katalog = catalog(shop_id, hint=tovar_nomi)
			kod = doc.tovar or (lead and lead.tovar) or (hint_match(katalog, tovar_nomi) or {}).get("kod")
			if kod:
				from sotuv_crm.sotuv import tovar_ai

				karta = tovar_ai.karta(shop_id, kod)
		except Exception:
			frappe.log_error(title="AI qo'ng'iroq: katalog olinmadi")
	return {
		"shop_name": shop and shop.shop_name,
		"malumot": malumot(shop_id, fallback=shop and shop.ig_ai_malumot or ""),
		"mijoz_ismi": korsatma.toza_ism(doc.mijoz_ismi),
		"tovar_nomi": tovar_nomi,
		"tovar_karta": karta,
		"manba": lead and lead.manba,
		"izoh": lead and lead.izoh,
		"bugun": nowdate(),
		"katalog": katalog,
		"qoshimcha": c.get("qoshimcha_korsatma"),
		"sotuvchi_ismi": c.get("sotuvchi_ismi"),
	}


def qidiruv(doc):
	"""AI asboblari uchun butun katalog bo'yicha qidiruv funksiyasi (sotuv/tovar_ai.qidiruv) yoki None."""
	from sotuv_crm.permissions import default_shop
	from sotuv_crm.sotuv import tovar_ai

	shop_id = default_shop() or doc.shop
	return tovar_ai.qidiruv(shop_id) if shop_id else None


def _tmp(name):
	return frappe.get_site_path("private", "ai_qongiroq_tmp", name)


def _fail(name, holat, message):
	frappe.db.set_value(DT, name, {"holat": holat, "xato": str(message)[:1000], "tugadi": now_datetime()},
	                    update_modified=False)
	frappe.db.commit()
	frappe.publish_realtime("ai_qongiroq_holat", {"name": name, "holat": holat, "xato": str(message)[:1000]},
	                        doctype=DT, docname=name)
	list_update(name)


def run(name):
	doc = frappe.get_doc(DT, name)
	if doc.holat != "Navbatda":
		return
	if frappe.cache.get_value(STOP_KEY.format(name)):
		return _fail(name, "Xato", _("Boshlanishidan oldin to‘xtatildi"))
	c = cfg()
	if cint(doc.simulyatsiya):
		return _run_sim(doc, c)
	if cint(doc.brauzer):
		return _run_brauzer(doc, c)
	reasons = qoidalar.sabablar(c, doc.normal_telefon, now_datetime().time(),
	                            faol_soni(exclude=name), avto=cint(doc.avto))
	if reasons:
		return _fail(name, "Xato", "; ".join(reasons))
	ctx = kontekst(doc, c)
	payload = korsatma.session_payload(c, ctx, doc.normal_telefon)
	frappe.db.set_value(DT, name, "boshlandi", now_datetime(), update_modified=False)
	frappe.db.commit()
	try:
		session_id = openai_live.create(c["openai_api_kalit"], payload)
	except openai_live.OpenAIError as e:
		# Qayta urinilmaydi: timeout bo'lsa ham qo'ng'iroq ketgan bo'lishi mumkin (mijozga ikki marta qo'ng'iroq)
		return _fail(name, "Xato", str(e))
	frappe.db.set_value(DT, name, "session_id", session_id, update_modified=False)
	frappe.db.commit()
	try:
		sideband = openai_live.Sideband(c["openai_api_kalit"], session_id)
	except Exception as e:
		# Kuzatib bo'lmaydigan qo'ng'iroq qoldirilmaydi — go'shak qo'yiladi
		try:
			openai_live.hangup(c["openai_api_kalit"], session_id)
		except Exception:
			pass
		return _fail(name, "Xato", _("Sideband'ga ulanib bo'lmadi: {0}").format(e))

	_kuzat(doc, c, ctx, sideband, session_id)


def _kuzat(doc, c, ctx, sideband, session_id, brauzer=False):
	"""Sideband hodisalari tugaguncha Jarayon'dan o'tadi, so'ng yakunla()."""
	name = doc.name
	store = FrappeStore(name)
	asboblar = Asboblar(store, ctx["katalog"], bugun=nowdate(), default_tovar=doc.tovar, qidiruv=qidiruv(doc))
	maks = (cint(c.get("maks_daqiqa")) or 8) * 60
	j = Jarayon(store, Aloqa(sideband, c["openai_api_kalit"], session_id, brauzer=brauzer), asboblar,
	            Yozuvchi(_tmp(name)), korsatma.salom(ctx), maks_soniya=maks)
	if brauzer:
		# Brauzerda jiringlash yo'q: ulanish bilan suhbat boshlanadi. Salom buyrug'i shu yerdan ketadi — usiz model
		# salomni ~5 soniya kech boshlaydi (AIQ-2026-00194)
		j.on_event({"type": "transport.answered", "event_id": "brauzer_ulandi"})
	try:
		_loop(j, sideband, c, session_id, hard_limit=RING_S + maks + 120, log=_hodisa_logi(name))
	except Exception:
		frappe.log_error(title=f"AI qo'ng'iroq {name}: kuzatuv xatosi")
		j._hangup()
	finally:
		sideband.close()
	yakunla(name, j, c, session_id)


def brauzer_sessiya(doc, sdp):
	"""Brauzer sinovi: brauzerning SDP offer'i bilan OpenAI sessiyasi (WebRTC). Qaytaradi: javob SDP.
	Sessiyani kuzatish (sideband) — fon ishida, run() -> _run_brauzer()."""
	c = cfg()
	reasons = qoidalar.brauzer_sabablar(c)
	if reasons:
		frappe.throw("<br>".join(reasons), title=_("Sinovni boshlab bo‘lmaydi"))
	ctx = kontekst(doc, c)
	payload = korsatma.session_payload(c, ctx, None, sdp=sdp)
	try:
		session_id, answer = openai_live.create_session(c["openai_api_kalit"], payload)
	except openai_live.OpenAIError as e:
		_fail(doc.name, "Xato", str(e))
		frappe.throw(str(e), title=_("OpenAI sessiyasi ochilmadi"))
	frappe.db.set_value(DT, doc.name, {"session_id": session_id, "boshlandi": now_datetime()}, update_modified=False)
	return answer


def _run_brauzer(doc, c):
	if not doc.session_id:
		return _fail(doc.name, "Xato", _("Sessiya yaratilmagan"))
	try:
		sideband = openai_live.Sideband(c["openai_api_kalit"], doc.session_id)
	except Exception as e:
		return _fail(doc.name, "Xato", _("Sideband'ga ulanib bo'lmadi: {0}").format(e))
	_kuzat(doc, c, kontekst(doc, c), sideband, doc.session_id, brauzer=True)


def _hodisa_logi(name):
	"""Sideband hodisalari (audio/matn bo'laklarisiz) sites/<site>/logs/ai_qongiroq_hodisa.log ga — AI jim qolsa sababini
	ko'rish uchun (masalan, backend javobi «incomplete» bo'lgani)."""
	logger = frappe.logger("ai_qongiroq_hodisa", allow_site=True, max_size=5_000_000, file_count=3)

	def log(ev):
		try:
			qisqa = hodisa_qisqa(ev)
			if qisqa:
				logger.warning(f"{name} {qisqa}")  # info daraja prod logger’da o‘chiq
		except Exception:  # tashxis logi qo'ng'iroqni hech qachon to'xtatmasin
			pass

	return log


def _loop(j, sideband, c, session_id, hard_limit, log=None):
	from websockets.exceptions import ConnectionClosed

	start = time.monotonic()
	reconnects = 0
	while not j.done:
		try:
			event = sideband.recv(RECV_S)
		except ConnectionClosed:
			if j.ending or reconnects >= 3:
				break
			reconnects += 1
			time.sleep(1)
			try:  # qayta ulanish: oxirgi 3 soniya qayta yuboriladi, Jarayon event_id bo'yicha takrorni o'tkazib yuboradi
				sideband.ws = openai_live.Sideband(c["openai_api_kalit"], session_id).ws
			except Exception:
				continue
			continue
		if event:
			if log:
				log(event)
			j.on_event(event)
		j.tick()
		if time.monotonic() - start > hard_limit and not j.hung:
			j.sabab = j.sabab or "Qattiq vaqt chegarasi"
			j._hangup()


class _Soat:
	"""Simulyatsiya soati: kutilgan vaqt qo'shib boriladi (testda kutmasdan — frappe.flags.ai_qongiroq_tezkor)."""

	def __init__(self):
		self.t = time.monotonic()

	def __call__(self):
		return self.t


def _run_sim(doc, c):
	name = doc.name
	ctx = kontekst(doc, c)
	store = FrappeStore(name)
	frappe.db.set_value(DT, name, "boshlandi", now_datetime(), update_modified=False)
	frappe.db.commit()
	conn = simulyatsiya.SimConn()
	asboblar = Asboblar(store, ctx["katalog"], bugun=nowdate(), default_tovar=doc.tovar, qidiruv=qidiruv(doc))
	soat, tezkor = _Soat(), bool(frappe.flags.ai_qongiroq_tezkor)

	def wait(seconds):
		if not tezkor:
			time.sleep(seconds)
		soat.t += seconds

	j = Jarayon(store, conn, asboblar, Yozuvchi(_tmp(name)), korsatma.salom(ctx), maks_soniya=600, clock=soat)
	simulyatsiya.yurgiz(j, simulyatsiya.Ssenariy(ctx), conn, wait=wait)
	yakunla(name, j, c, None)


def yakunla(name, j, c, session_id):
	"""Qo'ng'iroq tugadi: yozuv, holat, davomiylik, narx; murojaatga natija (simulyatsiyada — yo'q)."""
	tmp = _tmp(name)
	try:
		wav = j.finish(os.path.join(tmp, f"{name}.wav"))
		doc = frappe.get_doc(DT, name)
		content, manba = None, None
		if session_id and cint(c.get("store")):
			content = _openai_recording(c["openai_api_kalit"], session_id)
			manba = "OpenAI" if content else None
		if not content and wav:
			with open(wav, "rb") as f:
				content, manba = f.read(), "Sideband"
		fields = {"tugadi": now_datetime()}
		if content:
			saved = frappe.get_doc({
				"doctype": "File", "file_name": f"{name}.wav", "is_private": 1, "content": content,
				"attached_to_doctype": DT, "attached_to_name": name, "attached_to_field": "yozuv",
			}).save(ignore_permissions=True)
			fields.update(yozuv=saved.file_url, yozuv_manba=manba)
		if doc.holat in FAOL:
			fields["holat"] = "Tugadi" if doc.javob_berdi else "Javob bermadi"
		if doc.javob_berdi:
			fields["davomiyligi"] = max(0, int((fields["tugadi"] - get_datetime(doc.javob_berdi)).total_seconds()))
		if not doc.javob_berdi and not doc.natija:
			fields["natija"] = "Javob bermadi"
		# Brauzer sinovida Twilio yo'q — faqat OpenAI
		suhbat = 0 if doc.brauzer else fields.get("davomiyligi")
		fields["narx"] = 0 if doc.simulyatsiya else narx(c, doc.openai_soniya, suhbat,
		                                                   doc.backend_kirish_token, doc.backend_chiqish_token)
		frappe.db.set_value(DT, name, fields, update_modified=False)
		frappe.db.commit()
		doc.reload()
		if murojaatga_yozilsin(doc):
			murojaatga_yoz(doc)
		if doc.yozuv and not doc.simulyatsiya:  # brauzer sinovi ham: tekshirish uchun foydali
			tahlil.navbatga_qoy(name)
		frappe.db.commit()
		frappe.publish_realtime("ai_qongiroq_holat", {"name": name, "holat": doc.holat, "tugadi": 1}, doctype=DT, docname=name)
		list_update(name)
	finally:
		shutil.rmtree(tmp, ignore_errors=True)
		frappe.cache.delete_value(STOP_KEY.format(name))


def _openai_recording(api_key, session_id, attempts=6):
	"""store=true yozuvi yakunlanishi biroz vaqt oladi — bir necha marta so'raladi."""
	for i in range(attempts):
		content = openai_live.recording(api_key, session_id)
		if content:
			return content
		time.sleep(5)
	return None


def narx(c, openai_soniya, suhbat_soniya, kirish_token, chiqish_token):
	"""Taxminiy $: OpenAI soniyasiga, Twilio daqiqasiga (yuqoriga yaxlitlab), backend tokenlariga."""
	return round(
		cint(openai_soniya) / 60 * flt(c.get("openai_narx"))
		+ math.ceil(cint(suhbat_soniya) / 60) * flt(c.get("sip_narx"))
		+ cint(kirish_token) / 1e6 * flt(c.get("backend_kirish_narx"))
		+ cint(chiqish_token) / 1e6 * flt(c.get("backend_chiqish_narx")),
		4,
	)


def murojaatga_yozilsin(doc):
	"""Natija murojaatga yoziladimi: haqiqiy qo'ng'iroq va brauzer sinovi — ha (admin haqiqiy murojaatni tanlab
	gaplashadi, natija Sotuv panelida ko'rinsin — 2026-12-20), simulyatsiya (soxta suhbat) — yo'q."""
	return not cint(doc.simulyatsiya)


def murojaatga_yoz(doc):
	"""AI natijasi murojaatga: holat, qayta qo'ng'iroq sanasi, «Oladi» bo'lsa tovar/soni/manzil; Menejer Xulosasi.
	«Buyurtma berdi» bo'lgan murojaat holati o'zgartirilmaydi."""
	if not (doc.murojaat and doc.natija):
		return
	lead = frappe.db.get_value("Murojaat", doc.murojaat, ["name", "holat", "shop", "mijoz_ismi", "telefon"], as_dict=True)
	if not lead:
		return
	meta = frappe.get_meta("Murojaat")
	values = {"aloqa_vaqt": now_datetime(), "keyingi_qongiroq": doc.keyingi_qongiroq or None}
	if lead.holat != "Buyurtma berdi":
		values["holat"] = doc.natija
	if doc.natija == "Oladi":
		if doc.tovar and frappe.db.exists("Item", doc.tovar):
			values["tovar"] = doc.tovar
			values["tovar_nomi"] = doc.tovar_nomi
		if meta.has_field("soni") and doc.soni:
			values["soni"] = doc.soni
		if meta.has_field("manzil") and doc.toliq_manzil:
			values["manzil"] = doc.toliq_manzil
	frappe.db.set_value("Murojaat", lead.name, values, update_modified=False)
	frappe.get_doc({
		"doctype": "Menejer Xulosasi", "murojaat": lead.name, "mijoz_ismi": lead.mijoz_ismi, "telefon": lead.telefon,
		"shop": lead.shop, "kanal": "Qo‘ng‘iroq", "natija": doc.natija, "keyingi_qongiroq": doc.keyingi_qongiroq or None,
		"menejer": doc.boshlagan or "Administrator", "izoh": izoh_matni(doc),
	}).insert(ignore_permissions=True)


def izoh_matni(doc):
	parts = [f"🤖 AI qo‘ng‘iroq {doc.name}"]
	if doc.xulosa:
		parts.append(doc.xulosa)
	if doc.natija == "Oladi":
		if doc.tovar_nomi or doc.tovar:
			parts.append(f"Tovar: {doc.tovar_nomi or doc.tovar} × {doc.soni or 1}")
		if doc.toliq_manzil:
			parts.append(f"Manzil{' (tasdiqlangan)' if doc.manzil_tasdiqlandi else ''}: {doc.toliq_manzil}")
	if doc.izoh:
		parts.append(doc.izoh)
	return "\n".join(parts)[:1000]
