"""Yetkazish manzili: AI mijozdan yig'gan qismlar shu yerda tekshiriladi va bir xil tartibga keltiriladi.

Tartib: viloyat · tuman/shahar · mahalla · ko'cha · uy · xonadon (+ mo'ljal). Majburiy: viloyat, tuman va
(ko'cha + uy) yoki mo'ljal — qishloqda ko'cha nomi bo'lmasligi mumkin, kuryer mo'ljal bilan topadi.
Yetishmagan qism uchun AI mijozga beradigan savol ham qaytariladi. Frappe'ga bog'liq emas (oddiy unittest).
"""

import re
from urllib.parse import quote

# Kanonik nom -> tanish kalitlari (kichik harf, apostrofsiz). Toshkent alohida: "viloyat"/"область" so'zi bo'lsa — viloyat
VILOYATLAR = {
	"Andijon viloyati": ("andijon", "andijan", "андижан"),
	"Buxoro viloyati": ("buxoro", "buhoro", "bukhara", "buxara", "бухар"),
	"Farg‘ona viloyati": ("fargona", "fergana", "farghona", "фергана", "фаргона"),
	"Jizzax viloyati": ("jizzax", "jizzah", "jizzakh", "jizax", "джизак", "жиззах"),
	"Xorazm viloyati": ("xorazm", "xorezm", "khorezm", "horazm", "хорезм", "хоразм"),
	"Namangan viloyati": ("namangan", "наманган"),
	"Navoiy viloyati": ("navoiy", "navoi", "навои"),
	"Qashqadaryo viloyati": ("qashqadaryo", "qashqadarya", "kashkadarya", "кашкадар", "қашқадар"),
	"Qoraqalpog‘iston Respublikasi": ("qoraqalpogiston", "qoraqalpoq", "karakalpak", "каракалпак", "қорақалпоғ", "nukus", "нукус"),
	"Samarqand viloyati": ("samarqand", "samarkand", "самарканд", "самарқанд"),
	"Sirdaryo viloyati": ("sirdaryo", "sirdarya", "syrdarya", "сырдар", "сирдар"),
	"Surxondaryo viloyati": ("surxondaryo", "surxandaryo", "surkhandarya", "surxandarya", "сурхандар", "сурхондар"),
}
TOSHKENT = ("toshkent", "tashkent", "ташкент", "тошкент")
VILOYAT_SOZ = ("viloyat", "vil.", "обл", "region")

TARTIB = ("viloyat", "tuman", "mahalla", "kocha", "uy", "xonadon")
SAVOL = {
	"viloyat": "Qaysi viloyatda yoki Toshkent shahridami yashaysiz?",
	"tuman": "Qaysi tuman yoki shaharda?",
	"kocha_uy": "Ko‘cha nomi va uy raqamini ayting — yoki yaqin atrofdagi mo‘ljalni.",
	"uy": "Uy raqami nechchi?",
	"kocha": "Qaysi ko‘chada?",
}
# Shu so'zlar bo'lsa, nom o'zi to'liq — qo'shimcha ("mahallasi", "ko'chasi", "-uy") qo'shilmaydi
MAHALLA_SOZ = ("mahalla", "mfy", "massiv", "mavze", "kvartal", "daha", "qishloq", "ovul", "posyolok", "mikrorayon",
               "массив", "квартал", "мкр", "микрорайон", "махалл")
KOCHA_SOZ = ("kocha", "prospekt", "yolagi", "tupik", "проспект", "улиц", "ул.", "переул", "проезд", "тупик")
UY_SOZ = ("uy", "дом", "д.")
XONADON_SOZ = ("xonadon", "kv", "кв")
XARITA = "https://yandex.uz/maps/?text="


def _fold(text):
	"""Solishtirish uchun: kichik harf, apostrof turlari olib tashlanadi, bo'shliqlar bitta."""
	text = re.sub(r"[‘’ʻʼ`´']", "", (text or "").lower())
	return re.sub(r"\s+", " ", text).strip()


def _clean(value):
	return re.sub(r"\s+", " ", str(value or "")).strip()


def viloyat_top(text):
	"""Mijoz aytgan viloyat/shahar nomi -> kanonik nom yoki None. «Toshkent» yolg'iz — shahar."""
	folded = _fold(text)
	if not folded:
		return None
	if any(k in folded for k in TOSHKENT):
		return "Toshkent viloyati" if any(w in folded for w in VILOYAT_SOZ) else "Toshkent shahri"
	for name, keys in VILOYATLAR.items():
		if any(k in folded for k in keys):
			return name
	return None


def _has(value, words):
	folded = _fold(value)
	return any(w in folded for w in words)


def _format(part, value):
	if part == "mahalla" and not _has(value, MAHALLA_SOZ):
		return f"{value} mahallasi"
	if part == "kocha" and not _has(value, KOCHA_SOZ):
		return f"{value} ko‘chasi"
	if part == "uy" and not re.search(r"\b(uy|дом|д\.)", _fold(value)):
		return f"{value}-uy"
	if part == "xonadon" and not _has(value, XONADON_SOZ):
		return f"{value}-xonadon"
	return value


def tekshir(qismlar):
	"""qismlar: {viloyat, tuman, mahalla, kocha, uy, xonadon, moljal} (bo'sh/None bo'lishi mumkin).
	Qaytaradi: {"ok", "yetishmaydi": [...], "savollar": [...], "qismlar": {...tartiblangan}, "toliq", "xarita"}."""
	raw = {k: _clean((qismlar or {}).get(k)) for k in (*TARTIB, "moljal")}
	out = {k: (_format(k, v) if v else "") for k, v in raw.items() if k != "viloyat"}
	missing, questions = [], []

	viloyat = viloyat_top(raw["viloyat"]) if raw["viloyat"] else None
	out["viloyat"] = viloyat or raw["viloyat"]
	if not viloyat:
		missing.append("viloyat")
		questions.append(
			f"«{raw['viloyat']}» viloyati tanilmadi — O‘zbekistonning qaysi viloyati yoki Toshkent shahrimi, aniqlang."
			if raw["viloyat"] else SAVOL["viloyat"]
		)
	if not raw["tuman"]:
		missing.append("tuman")
		questions.append(SAVOL["tuman"])
	else:
		out["tuman"] = raw["tuman"][:1].upper() + raw["tuman"][1:]
	if not raw["moljal"]:
		gap = ("kocha_uy" if not (raw["kocha"] or raw["uy"])
		       else "uy" if not raw["uy"] else "kocha" if not raw["kocha"] else None)
		if gap:
			missing.append(gap)
			questions.append(SAVOL[gap])
	out["moljal"] = raw["moljal"]

	toliq = ", ".join(out[k] for k in TARTIB if out[k])
	if out["moljal"]:
		toliq = f"{toliq} (mo‘ljal: {out['moljal']})".strip()
	return {
		"ok": not missing,
		"yetishmaydi": missing,
		"savollar": questions,
		"qismlar": out,
		"toliq": toliq,
		"xarita": XARITA + quote(toliq) if toliq else "",
	}
