"""AI qo'ng'iroq yozuvini Gemini bilan tahlil qilish: kim nima dedi (transkript) va qisqa xulosa.

yakunla() yozuvni saqlagach navbatga qo'yadi (tahlil_holat = «Navbatda» + fon ishi). Gemini bilan ishlash sotuv/stt.py
bilan umumiy: sozlamalar, kalit, model + zaxira model, auto_models, xato xaritasi, kvota pauzasi.
* 429 (kvota) — «Navbatda» qoladi, har 15 daqiqada navbat() qayta oladi;
* boshqa xato — «Xato» + tahlil_xato (qo'lda: «Gemini tahlilini qayta ishga tushirish»);
* «Tayyor» qayta tahlil qilinmaydi (force bo'lmasa); xulosa Murojaat izohiga bir marta yoziladi.
Yozuv stereo: chap kanal — mijoz, o'ng — AI (yozuv.py). OpenAI jonli transkripti ishora sifatida beriladi.
Manzil xavfsizlik to'ri (S7a): butun yozuvdan mijoz aytgan manzil ham olinadi (tahlil_manzil). «Oladi» bo'lib, jonli
suhbatda saqlangan toliq_manzil'dan farq qilsa — Murojaat izohiga ogohlantirish; toliq_manzil o'zi o'zgartirilmaydi.
"""

import json
import os
import re
import subprocess

import frappe
from frappe import _
from frappe.utils import cint

from sotuv_crm.ai_qongiroq.transkript import toza
from sotuv_crm.sotuv import stt

DT = "AI Qongiroq"
ROLES = ("System Manager", "Marketplace Manager")
MIMES = {".webm": "audio/webm", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".mp4": "audio/mp4", ".m4a": "audio/mp4",
         ".wav": "audio/wav", ".mp3": "audio/mp3"}
HINT_MAX = 6000
IZOH = "🤖 AI qo‘ng‘iroq xulosasi (Gemini): {0}"
MANZIL_FARQ = "⚠️ Qo‘ng‘iroqdan keyingi tahlilda manzil boshqacha eshitildi: {0}. Menejer tekshirsin."

PROMPT = """Bu — internet-do'kon AI sotuv agenti bilan mijoz o'rtasidagi telefon suhbatining STEREO yozuvi (O'zbekiston).
CHAP kanal — "Mijoz" (mijoz ovozi), O'NG kanal — "AI" (sotuv agenti). Kanallarni aralashtirma.
Asosiy til: o'zbek (lotin yozuvida); suhbat aralash (o'zbekcha-ruscha) bo'lishi mumkin.

1. "gaplar" — suhbatni so'zma-so'z, vaqt tartibida yoz: har bir gap {{"kim": "Mijoz" yoki "AI", "matn": "..."}}.
   O'zbekcha gaplar lotin yozuvida, ruscha gaplar ruscha — tarjima qilma. Eshitilmagan joy — "[eshitilmadi]".
   O'zingdan hech narsa qo'shma.
2. "xulosa" — o'zbek tilida 2–3 jumla: mijoz nima xohladi, natija nima bo'ldi (oladimi/yo'qmi, kelishilgan tovar, soni,
   manzil, qayta qo'ng'iroq vaqti), keyingi qadam nima.
   Suhbat bo'lmasa (jimlik, avtojavob, ovozli pochta) — faqat shuni yoz.
3. "manzil" — mijoz aytgan yetkazish manzili bitta qatorda (viloyat yoki shahar, tuman, mahalla, ko'cha, uy, xonadon,
   mo'ljal), mijozning O'Z OVOZIDAN eshitilganidek: ko'cha va mahalla nomlarini aynan yoz. AI o'qib bergan manzil xato
   bo'lishi mumkin — mijoz tuzatgan bo'lsa, oxirgi to'g'ri variantni yoz. Manzil aytilmagan bo'lsa — bo'sh ("").

Quyida AI agentning jonli transkripti (ishora). AI gaplari aniq — yaqqol xato bo'lmasa, aynan shundayicha qoldir.
Mijoz gaplari ko'pincha noto'g'ri tushingan — ularni audiodan o'zing eshitib yoz.
---
{hint}
---
Faqat JSON qaytar."""

SCHEMA = {
	"type": "OBJECT",
	"properties": {
		"gaplar": {
			"type": "ARRAY",
			"items": {
				"type": "OBJECT",
				"properties": {"kim": {"type": "STRING", "enum": ["Mijoz", "AI"]}, "matn": {"type": "STRING"}},
				"required": ["kim", "matn"],
			},
		},
		"xulosa": {"type": "STRING"},
		"manzil": {"type": "STRING"},
	},
	"required": ["gaplar", "xulosa", "manzil"],
}


def _parse(data):
	"""Gemini javobi -> {"gaplar": [...], "xulosa": str, "manzil": str}. JSON bo'lmasa yoki bo'sh bo'lsa — SttError
	(qayta urinilmaydi). Sahna matnlari («This call has been completed.», «<no speech>») olib tashlanadi."""
	try:
		out = json.loads(stt.response_text(data))
	except ValueError:
		raise stt.SttError(_("Gemini JSON qaytarmadi")) from None
	if not isinstance(out, dict) or not isinstance(out.get("gaplar", []), list):
		raise stt.SttError(_("Gemini javobi noto‘g‘ri tuzilgan"))
	gaplar = []
	for g in out.get("gaplar") or []:
		matn = toza(str((g or {}).get("matn") or "")).strip() if isinstance(g, dict) else ""
		if matn:
			gaplar.append({"kim": "AI" if str(g.get("kim")).strip().lower() == "ai" else "Mijoz", "matn": matn})
	xulosa = str(out.get("xulosa") or "").strip()
	if not gaplar and not xulosa:
		raise stt.SttError(_("Gemini bo‘sh javob qaytardi"))
	return {"gaplar": gaplar, "xulosa": xulosa, "manzil": " ".join(str(out.get("manzil") or "").split())[:500]}


def ixcham(content):
	"""Katta yozuv (uzun qo'ng'iroq, 24 kHz stereo WAV) -> stereo Opus/OGG: kanallar (AI / mijoz) saqlanadi,
	hajm ~20 marta kichrayadi. ffmpeg yo'q yoki xato bo'lsa — None."""
	try:
		r = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "2", "-c:a", "libopus", "-b:a", "32k",
		                    "-f", "ogg", "pipe:1"], input=content, capture_output=True, timeout=180, check=True)
	except (OSError, subprocess.SubprocessError):
		return None
	return r.stdout or None


def mime(url):
	"""Yozuv faylining haqiqiy turi (kengaytmasi bo'yicha): webm/ogg/mp4/wav. Noma'lum bo'lsa — wav (OpenAI yozuvi)."""
	return MIMES.get(os.path.splitext(url or "")[1].lower(), "audio/wav")


def kalit():
	"""Telefoniya Sozlamalari kaliti, bo'sh bo'lsa — AI Qongiroq Sozlamalari kaliti (brauzer sinovi ishlatadigan)."""
	from frappe.utils.password import get_decrypted_password

	return stt.api_key() or get_decrypted_password("AI Qongiroq Sozlamalari", "AI Qongiroq Sozlamalari", "gemini_api_kalit",
	                                               raise_exception=False)


def sabablar(pause=True):
	"""Tahlil nega ishlamayapti. «AI yoqilgan» talab qilinmaydi (u menejer qo'ng'iroqlari STT'si uchun)."""
	out = []
	if not kalit():
		out.append(_("Gemini API kalit kiritilmagan (AI Qongiroq Sozlamalari yoki Telefoniya Sozlamalari)"))
	if not stt.settings().gemini_model:
		out.append(_("Gemini model yozilmagan (Telefoniya Sozlamalari)"))
	until = frappe.cache.get_value(stt.PAUSE_KEY) if pause else None
	if until:
		out.append(_("Gemini kvotasi tugagan — {0} gacha pauza").format(until))
	return out


def sozlangan():
	"""Gemini kaliti va modeli bormi (kvota pauzasi sanalmaydi — pauza tugagach navbat() oladi)."""
	return not sabablar(pause=False)


def navbatga_qoy(name):
	"""yakunla() dan: yozuv saqlandi — Gemini tahlili navbatga. Sozlanmagan bo'lsa — hech narsa qilmaydi."""
	if not sozlangan():
		return False
	frappe.db.set_value(DT, name, {"tahlil_holat": "Navbatda", "tahlil_xato": None}, update_modified=False)
	frappe.enqueue("sotuv_crm.ai_qongiroq.tahlil.tahlil_qil", name=name, queue="long", timeout=600, enqueue_after_commit=True)
	return True


def navbat(limit=5):
	"""Har 15 daqiqa: «Navbatda» qolganlar (kvota pauzasi, enqueue yo'qolgan). Kvota tugasa — to'xtaydi."""
	if sabablar():
		return 0
	done = 0
	for name in frappe.get_all(DT, filters={"tahlil_holat": "Navbatda", "yozuv": ["is", "set"]}, pluck="name",
	                           order_by="creation desc", limit_page_length=cint(limit)):
		result = tahlil_qil(name)
		frappe.db.commit()
		if result.get("pause"):
			break
		done += result.get("holat") == "tayyor"
	return done


def tahlil_qil(name, force=False):
	"""Bitta qo'ng'iroq: WAV -> Gemini -> tahlil_* maydonlari. Qaytaradi: {"holat": "tayyor"|"xato"|"o'tkazildi", ["pause"]}."""
	doc = frappe.get_doc(DT, name)
	if doc.tahlil_holat == "Tayyor" and not force:
		return {"holat": "o'tkazildi"}
	if not doc.yozuv:
		return _xato(doc, stt.SttError(_("Bu qo‘ng‘iroqda ovoz yozuvi yo‘q")))
	key = kalit()
	if not key:
		return _xato(doc, stt.SttError(_("Gemini API kalit kiritilmagan")))
	try:
		file = frappe.get_doc("File", {"file_url": doc.yozuv})
		content = file.get_content()
	except (frappe.DoesNotExistError, OSError):
		return _xato(doc, stt.SttError(_("Yozuv fayli topilmadi")))
	if isinstance(content, str):
		content = content.encode()
	turi = mime(doc.yozuv)
	if len(content) > stt.MAX_INLINE:
		kichik = ixcham(content)
		if not kichik or len(kichik) > stt.MAX_INLINE:
			return _xato(doc, stt.SttError(_("Fayl juda katta ({0} MB)").format(round(len(content) / 1048576, 1))))
		content, turi = kichik, "audio/ogg"

	hint = (doc.transkript or "—")[:HINT_MAX]
	try:
		result, model = stt._ask(content, turi, prompt=PROMPT.format(hint=hint), schema=SCHEMA, parse=_parse, key=key)
	except stt.SttError as e:
		return _xato(doc, e)

	transkript = "\n".join(f"{g['kim']}: {g['matn']}" for g in result["gaplar"])
	doc.db_set({
		"tahlil_holat": "Tayyor", "tahlil_transkript": transkript, "tahlil_xulosa": result["xulosa"],
		"tahlil_manzil": result.get("manzil") or None, "tahlil_model": model, "tahlil_xato": None,
	}, update_modified=False)
	murojaatga_yoz(doc.name)
	_xabar(doc.name, "Tayyor")
	return {"holat": "tayyor", "model": model}


def _xato(doc, error):
	if error.pause:  # kvota — aybi yo'q: «Navbatda» qoladi, pauza tugagach navbat() qayta oladi
		stt.set_pause()
		doc.db_set({"tahlil_holat": "Navbatda", "tahlil_xato": str(error)[:500]}, update_modified=False)
		return {"holat": "xato", "sabab": str(error), "pause": True}
	doc.db_set({"tahlil_holat": "Xato", "tahlil_xato": str(error)[:500]}, update_modified=False)
	_xabar(doc.name, "Xato")
	return {"holat": "xato", "sabab": str(error)}


def _xabar(name, holat):
	frappe.publish_realtime("ai_qongiroq_tahlil", {"name": name, "tahlil_holat": holat}, doctype=DT, docname=name)


def _manzil_kalit(text):
	"""Solishtirish uchun: kichik harf, apostrof turlarisiz, tinish belgilari va ortiqcha bo'shliqlarsiz so'zlar."""
	text = re.sub(r"[‘’ʻʼ`´'ʹ]", "", str(text or "").lower())
	return re.sub(r"[\W_]+", " ", text).split()


def manzil_farqi(natija, toliq_manzil, tahlil_manzil):
	"""Ogohlantirish matni (escape qilinmagan) yoki None: faqat «Oladi», tahlilda manzil bor va saqlanganidan farqli."""
	if natija != "Oladi" or not _manzil_kalit(tahlil_manzil) or _manzil_kalit(tahlil_manzil) == _manzil_kalit(toliq_manzil):
		return None
	return MANZIL_FARQ.format(str(tahlil_manzil).strip().rstrip(" ."))


def murojaatga_yoz(name):
	"""Tayyor xulosa — Murojaat tarixiga izoh sifatida (bir marta; qayta tahlilda matn o'zgarmasa takrorlanmaydi).
	Tahlilda eshitilgan manzil saqlanganidan farq qilsa — shu izohga ogohlantirish qo'shiladi."""
	row = frappe.db.get_value(DT, name, ["murojaat", "tahlil_xulosa", "natija", "toliq_manzil", "tahlil_manzil"], as_dict=True)
	murojaat, xulosa = row.murojaat, row.tahlil_xulosa
	if not (murojaat and xulosa and frappe.db.exists("Murojaat", murojaat)):
		return False
	xulosa_html = IZOH.format(frappe.utils.escape_html(xulosa))
	farq = manzil_farqi(row.natija, row.toliq_manzil, row.tahlil_manzil)
	content = (xulosa_html + ("<br>" + frappe.utils.escape_html(farq) if farq else "") + "<br>"
	           + _("Yozuvni eshitish va to‘liq suhbat:") + " " + frappe.utils.get_link_to_form(DT, name))
	# Frappe saqlashda HTMLni qayta yozadi — shuning uchun aniq tenglik emas, «xulosa + shu yozuv havolasi» bo'yicha qidiramiz
	mavjud = frappe.get_all("Comment", filters={"reference_doctype": "Murojaat", "reference_name": murojaat,
	                                            "comment_type": "Comment", "content": ["like", "%/" + name + "%"]}, pluck="content")
	if any(c.startswith(xulosa_html) for c in mavjud):
		return False
	frappe.get_doc({
		"doctype": "Comment", "comment_type": "Comment", "reference_doctype": "Murojaat", "reference_name": murojaat,
		"content": content,
	}).insert(ignore_permissions=True)
	return True


@frappe.whitelist(methods=["POST"])
def qayta_ishga_tushir(name):
	"""Forma tugmasi «Gemini tahlilini qayta ishga tushirish»: faqat admin; «Tayyor» bo'lsa ham qaytadan."""
	frappe.only_for(ROLES)
	doc = frappe.get_doc(DT, name)
	doc.check_permission("write")
	if not doc.yozuv:
		frappe.throw(_("Bu qo‘ng‘iroqda ovoz yozuvi yo‘q"))
	if not sozlangan():
		frappe.throw("<br>".join(sabablar(pause=False)), title=_("Gemini sozlanmagan"))
	doc.db_set({"tahlil_holat": "Navbatda", "tahlil_xato": None}, update_modified=False)
	frappe.enqueue("sotuv_crm.ai_qongiroq.tahlil.tahlil_qil", name=name, force=True, queue="long", timeout=600,
	               enqueue_after_commit=True)
	return {"ok": True}
