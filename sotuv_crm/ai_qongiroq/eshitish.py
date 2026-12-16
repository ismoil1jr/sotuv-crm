"""«Aniq eshitish»: Gemini Live o'zbekchani noto'g'ri eshitadi («Ha, albatta» -> «Да, альбатрос»), shuning uchun brauzer
mijoz gapini kesib (client VAD) shu yerga yuboradi, oddiy Gemini Flash (generateContent) uni yozib beradi, matn esa
Live sessiyaga foydalanuvchi navbati sifatida boradi. Gemini HTTP — sotuv/stt.py bilan umumiy (kalit zaxirasi,
IPv4 klient, xato xaritasi): ikkinchi mijoz yo'q.

Hujjatlar (2026-12 tekshirilgan, aistudio.google.com/api-reference/live va /docs/thinking):
* Live'ga matn: clientContent{turns, turnComplete: true} — Gemini 3.8 modellarida sessiya davomida ham ishlaydi;
* thinkingConfig.thinkingLevel — Gemini 3+ uchun; gemini-3.8-flash: low/medium/high («minimal» yo'q),
  3.x flash-lite: minimal ham bor; gemini-2.5-flash-lite'da fikrlash o'zi o'chiq. Boshqa modelga hech narsa yuborilmaydi.
"""

import base64
import json
import re
import struct
import time

import frappe
from frappe import _

from sotuv_crm.sotuv import stt

TEZ = "Tez (Gemini Live o‘zi eshitadi)"
ANIQ = "Aniq (o‘zbekcha — Gemini Flash yozib beradi)"
# 2026-12-15 o'lchov (5 ta haqiqiy qo'ng'iroq, 34 gap, tahlil_transkript bilan solishtirildi): gemini-3.6-flash —
# muhim so'zlar (model, raqam, ha/yo'q, ru/en) 23–24/29, mediana ~2.1 s, p90 ~2.5 s; 3.1-flash-lite 20–21/29 (ruschani
# lotin harfida yozadi, katalog nomini o'ylab topadi), 3.8-flash 23/29 lekin mediana 3.3–3.6 s; oqim (transcribe-live) 18/29
DEFAULT_MODEL = "gemini-3.6-flash"
ZAXIRA = ("gemini-3.5-flash", "gemini-3.1-flash-lite")
RATE = 16000
MAX_SECONDS = 20
MAX_BYTES = MAX_SECONDS * RATE * 2 + 44 + 2048
TIMEOUT = 8
LIMIT_N, LIMIT_SEC = 45, 60  # bir qo'ng'iroqda daqiqasiga ko'pi bilan 45 ta so'rov (oldindan yuborilganlar ham)
TOTAL_MAX = 400
NOMLAR_MAX = 60

PROMPT = """Bu — internet-do'kon AI sotuv agenti bilan telefonda gaplashayotgan MIJOZNING bitta gapi (O'zbekiston).
Mijoz o'zbekcha, ruscha yoki inglizcha gapirishi mumkin (ba'zan aralashtiradi).

Mijoz aynan nima degan bo'lsa, shuni yoz — tarjima qilma, o'zingdan qo'shma, to'ldirma, to'g'rilama.
- O'zbekcha — lotin yozuvida (o', g'); ruscha — rus yozuvida (kirill); inglizcha — inglizcha.
- Raqamlar raqam bilan («2», «18», «12-uy», «257-uy»).
- Brend, tovar va kitob nomlarini (inglizcha nomlar ham) to'g'ri imlo bilan yoz.
- Faqat shovqin, nafas, yo'tal, musiqa yoki tushunib bo'lmaydigan tovush bo'lsa — bo'sh matn («») qaytar.
- Yozuvda karnaydan kelayotgan AI agent ovozi (do'kon nomidan gapiradi, tovar, narx aytadi, savol beradi) ham bo'lishi
  mumkin — uni yozma, faqat mijozning o'z gapini yoz. Faqat AI ovozi yoki aks-sado bo'lsa — bo'sh matn («»).
- Taxmin qilma: aniq eshitilmagan so'zni yozma. «Ha», «yo'q», «mayli» kabi javobni faqat aniq eshitilgan bo'lsa yoz.
- Ism, ko'cha va mahalla nomi noodatiy bo'lsa ham eshitilganicha yoz: tanish yoki mashhur nomga almashtirma, aytilmagan nom yoki manzil qismini qo'shma.
{kontekst}
Faqat JSON qaytar: {{"matn": "..."}}"""

SCHEMA = {"type": "OBJECT", "properties": {"matn": {"type": "STRING"}}, "required": ["matn"]}
# AI oxirgi gapida manzil so'ragan bo'lsa — ko'cha/mahalla nomi va uy raqami aynan yozilsin (2026-12-15: «Ulug'bek
# ko'chasi» -> «Ulg'ay ko'chasi» bo'lib saqlangan). «uy» — alohida so'z sifatida («buyurtma» emas)
MANZIL_RE = re.compile(r"(manzil|ko['‘’ʻʼ`]?cha|mahalla|\buy\b|mo['‘’ʻʼ`]?ljal|viloyat|tuman|адрес|улиц|address|street)", re.I)
MANZIL_HINT = "mijoz manzil aytmoqda: ko‘cha/mahalla nomlari va uy raqami; eshitilganini aynan yoz"


def rejim(cfg):
	"""«aniq» (standart, sozlama bo'sh bo'lsa ham) yoki «tez»."""
	return "tez" if str((cfg or {}).get("gemini_eshitish") or "").startswith("Tez") else "aniq"


def model(cfg):
	return ((cfg or {}).get("gemini_stt_model") or DEFAULT_MODEL).strip()


def thinking(name):
	"""Fikrlashni kamaytirish — faqat hujjatda yozilgan modellar uchun (aks holda API xato beradi)."""
	name = name.removeprefix("models/")
	if name == "gemini-3.8-flash":
		return {"thinkingConfig": {"thinkingLevel": "low"}}
	if re.match(r"^gemini-3(\.\d+)?-flash-lite", name) or name in ("gemini-3.6-flash", "gemini-3-flash-preview"):
		return {"thinkingConfig": {"thinkingLevel": "minimal"}}
	return None


def kontekst(savol, nomlar):
	out = []
	# AI'ning savoli matni BERILMAYDI (2026-12-15, AIQ-00167): «…rasmiylashtiraylikmi?» berilganda Flash karnay aks-sadosi
	# yoki shovqindan mijoz aytmagan «Yo'q» / «Ha, mayli»ni to'qib yozdi va AI qo'ng'iroqni yopdi. Faqat manzil ishorasi.
	if savol and MANZIL_RE.search(savol):
		out.append(f"Diqqat — {MANZIL_HINT}.")
	if nomlar:
		out.append("Do'kon katalogidagi tovar nomlari (faqat imlo uchun ishora; mijoz katalogda yo'q tovarni ham "
		           "so'rashi mumkin). Mijoz aytgan raqam va modelni («18», «s24», «Pro Max») katalogga moslab "
		           "o'zgartirma — eshitilganini yoz; aytmagan nomni qo'shma: " + "; ".join(nomlar))
	return ("\n" + "\n".join(out) + "\n") if out else ""


def wav_tekshir(data):
	"""16 kHz mono PCM16 WAV va ≤ 20 soniya. Qaytaradi: soniya."""
	if len(data) > MAX_BYTES:
		frappe.throw(_("Audio juda uzun (ko‘pi bilan {0} soniya)").format(MAX_SECONDS))
	if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
		frappe.throw(_("Audio WAV formatda bo‘lishi kerak"))
	kanal, rate, bits = struct.unpack_from("<H", data, 22)[0], struct.unpack_from("<I", data, 24)[0], struct.unpack_from("<H", data, 34)[0]
	if (kanal, rate, bits) != (1, RATE, 16):
		frappe.throw(_("Audio 16 kHz mono 16-bit bo‘lishi kerak"))
	return (len(data) - 44) / (RATE * 2)


def limit(name):
	"""Qo'ng'iroq boshiga so'rovlar soni: daqiqasiga LIMIT_N va jami TOTAL_MAX."""
	key = f"aiq_eshit:{name}"
	now = time.time()
	hist = [t for t in (frappe.cache.get_value(key) or []) if now - t < 3600]
	if len(hist) >= TOTAL_MAX or sum(1 for t in hist if now - t < LIMIT_SEC) >= LIMIT_N:
		frappe.throw(_("Juda tez-tez so‘rov — bir oz kutib turing"), frappe.ValidationError)
	hist.append(now)
	frappe.cache.set_value(key, hist, expires_in_sec=3600)


def _parse(data):
	try:
		out = json.loads(stt.response_text(data))
	except ValueError:
		raise stt.SttError(_("Gemini JSON qaytarmadi"), retry=True) from None
	if not isinstance(out, dict):
		raise stt.SttError(_("Gemini javobi noto‘g‘ri tuzilgan"), retry=True)
	return " ".join(str(out.get("matn") or "").split())


def tovar_nomlari(name, doc, cfg):
	"""Katalogdagi tovar nomlari (≤60) — imlo uchun ishora. Qo'ng'iroq davomida keshlanadi."""
	key = f"aiq_nomlar:{name}"
	cached = frappe.cache.get_value(key)
	if cached is not None:
		return cached
	nomlar = []
	try:
		from sotuv_crm.ai_qongiroq import ishchi

		ctx = ishchi.kontekst(doc, cfg)
		for n in [ctx.get("tovar_nomi")] + [i.get("nom") for i in ctx.get("katalog") or []]:
			n = " ".join(str(n or "").split())[:80]
			if n and n not in nomlar:
				nomlar.append(n)
	except Exception:
		frappe.log_error(title="AI qo'ng'iroq: eshitish uchun katalog olinmadi")
	nomlar = nomlar[:NOMLAR_MAX]
	frappe.cache.set_value(key, nomlar, expires_in_sec=1800)
	return nomlar


def yoz(wav, savol, nomlar, cfg, key):
	"""WAV -> (matn, model). Bo'sh matn — shovqin. Band/tarmoq xatosida bir marta qayta uriniladi; model topilmasa —
	standart va zaxira modellar. Xato — stt.SttError (matni foydalanuvchiga ko'rsatiladi)."""
	prompt = PROMPT.format(kontekst=kontekst(" ".join(str(savol or "").split())[-400:], nomlar))
	tried = []
	for nom in dict.fromkeys([model(cfg), DEFAULT_MODEL, *ZAXIRA]):
		tried.append(nom)
		for attempt in (0, 1):
			try:
				return stt._call(nom, wav, "audio/wav", stt.settings(), prompt, SCHEMA, _parse, key, timeout=TIMEOUT,
				                 config=thinking(nom)), nom
			except stt.SttError as e:
				if e.missing:
					break  # model nomi eskirgan — standart modelga
				if e.retry and attempt == 0:
					continue
				raise
	raise stt.SttError(_("«{0}» modeli topilmadi — sozlamada «Gemini eshitish modeli»ni tekshiring").format(tried[0]))


def eshit(name, audio, savol, doc, cfg):
	"""Endpoint tanasi: tekshiruvlar + yozish. Qaytaradi: {"matn", "model", "ms"} yoki {"matn": "", "xato"}."""
	from sotuv_crm.ai_qongiroq import tahlil

	try:
		wav = base64.b64decode(audio or "", validate=True)
	except ValueError:
		frappe.throw(_("Audio noto‘g‘ri kodlangan"))
	wav_tekshir(wav)
	key = tahlil.kalit()
	if not key:
		return {"matn": "", "xato": _("Gemini API kalit kiritilmagan")}
	limit(name)
	t0 = time.monotonic()
	try:
		matn, nom = yoz(wav, savol, tovar_nomlari(name, doc, cfg), cfg, key)
	except stt.SttError as e:
		return {"matn": "", "xato": str(e)[:300]}
	return {"matn": matn, "model": nom, "ms": int((time.monotonic() - t0) * 1000)}
