"""AI Sotuvchi — kompaniya bilimlari (Single): telefon AI va Instagram AI shu matndan foydalanadi.

malumot(shop) — AI promptiga beriladigan ixcham matn; sahifa bo'sh bo'lsa — eski Shop.ig_ai_malumot.
"""

import frappe
from frappe.model.document import Document

# (maydon, sarlavha, eng ko'p belgi)
BO_LIMLAR = (
	("kompaniya", "Kompaniya", 800),
	("yetkazish", "Yetkazib berish", 500),
	("tolov", "To‘lov", 400),
	("qaytarish", "Qaytarish, almashtirish, kafolat", 500),
	("ish_vaqti", "Ish vaqti", 200),
	("aloqa", "Aloqa (manzil, telefon, sayt)", 400),
	("sotuv_uslubi", "Sotuv uslubi (qo‘shimcha ko‘rsatma)", 600),
)
SAVOL_MAX = 20
TOTAL_MAX = 4500


class AISotuvchi(Document):
	pass


def _qisqa(text, n):
	text = " ".join((text or "").split())
	return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def matn(doc=None):
	"""Sahifadagi bilimlar — ixcham matn bloki. Hammasi bo'sh bo'lsa — bo'sh qator."""
	doc = doc or frappe.get_doc("AI Sotuvchi")
	lines = []
	for field, title, limit in BO_LIMLAR:
		value = _qisqa(doc.get(field), limit)
		if value:
			lines.append(f"{title}: {value}")
	faq = [(_qisqa(r.savol, 150), _qisqa(r.javob, 400)) for r in (doc.get("savol_javoblar") or []) if r.savol and r.javob]
	if faq:
		lines.append("Ko‘p so‘raladigan savollar:")
		lines += [f"- Savol: {q} Javob: {a}" for q, a in faq[:SAVOL_MAX]]
	return "\n".join(lines)[:TOTAL_MAX]


def malumot(shop=None, fallback=None):
	"""AI uchun do'kon ma'lumoti: «AI Sotuvchi» sahifasi; bo'sh bo'lsa — Do'kondagi «AI uchun ma'lumot» (ig_ai_malumot;
	fallback berilmasa shop'dan o'qiladi)."""
	text = matn()
	if text:
		return text
	if fallback is None and shop:
		fallback = frappe.db.get_value("Shop", shop, "ig_ai_malumot")
	return (fallback or "").strip()
