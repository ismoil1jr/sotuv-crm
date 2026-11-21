"""Qo'ng'iroq qilish mumkinmi: sozlamalar to'liqligi, sinov rejimi (faqat ruxsat etilgan raqamlar), ish vaqti,
bir vaqtdagi qo'ng'iroqlar soni. Frappe'ga bog'liq emas — vaqt va faol qo'ng'iroqlar soni tashqaridan beriladi.

Ish vaqti: avtomatik qo'ng'iroqlarga va «Ishchi» rejimga qo'llanadi. Sinov rejimida qo'lda bosilgan qo'ng'iroq
(o'z telefoningizga) istalgan vaqtda mumkin. Simulyatsiya — kalit va raqamsiz ham ishlaydi.
"""

import datetime
import re

from sotuv_crm.ai_qongiroq.korsatma import kamchiliklar


def raqam(raw):
	"""'+998 90 123-45-67', '901234567', '8 90 123 45 67' -> '998901234567' (telefoniya.normalize_phone bilan bir xil)."""
	digits = re.sub(r"\D", "", raw or "")
	if len(digits) == 10 and digits[0] in "08":
		digits = digits[1:]
	if len(digits) == 9:
		digits = "998" + digits
	return digits or None


def ruxsat_raqamlar(text):
	return {n for n in (raqam(part) for part in re.split(r"[\n,;]+", text or "")) if n}


def _time(value, default):
	if isinstance(value, datetime.time):
		return value
	if isinstance(value, datetime.timedelta):  # Frappe Time maydoni ba'zan timedelta bo'lib keladi
		return (datetime.datetime.min + value).time()
	try:
		return datetime.time.fromisoformat(str(value).split(".")[0]) if value else default
	except ValueError:
		return default


def sabablar(cfg, phone, now_time, faol, avto=False, simulyatsiya=False):
	"""Qo'ng'iroq qilib bo'lmaslik sabablari (o'zbekcha). Bo'sh ro'yxat — mumkin."""
	normal = raqam(phone)
	valid = bool(normal) and 11 <= len(normal) <= 15
	out = []
	if not valid:
		out.append("Mijoz telefon raqami noto‘g‘ri")
	if simulyatsiya:
		return out
	if not int(cfg.get("yoqilgan") or 0):
		out.append("AI qo‘ng‘iroq o‘chirilgan (AI Qongiroq Sozlamalari → «AI qo‘ng‘iroq yoqilgan»)")
	out += kamchiliklar(cfg)
	sinov = (cfg.get("rejim") or "Sinov") == "Sinov"
	if sinov and valid and normal not in ruxsat_raqamlar(cfg.get("sinov_raqamlar")):
		out.append("Sinov rejimi: bu raqam «Sinov raqamlari» ro‘yxatida yo‘q")
	if avto or not sinov:
		start = _time(cfg.get("ish_vaqti_boshi"), datetime.time(9, 0))
		end = _time(cfg.get("ish_vaqti_oxiri"), datetime.time(20, 0))
		if not start <= now_time < end:
			out.append(f"Ish vaqti emas ({start:%H:%M}–{end:%H:%M})")
	limit = int(cfg.get("bir_vaqtda") or 1)
	if faol >= limit:
		out.append(f"Bir vaqtda {limit} tadan ko‘p qo‘ng‘iroq bo‘lmaydi — birortasi tugashini kuting")
	return out


def brauzer_sabablar(cfg):
	"""Brauzer sinovi (WebRTC, mikrofon) uchun faqat OpenAI kaliti kerak — Twilio, raqam, ish vaqti shart emas."""
	return [] if cfg.get("openai_api_kalit") else ["OpenAI API kalit kiritilmagan («⚙ Sozlash» → OpenAI API kalit)"]


def gemini_sabablar(cfg):
	"""Gemini bilan brauzer sinovi uchun faqat Gemini API kaliti kerak."""
	return [] if cfg.get("gemini_api_kalit") else ["Gemini API kalit kiritilmagan («⚙ Sozlash» → Gemini API kalit)"]
