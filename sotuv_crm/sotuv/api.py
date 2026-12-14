"""Sotuv paneli (Desk → Sotuv paneli): do'konning sotuv menejeri murojaatlar bilan ishlaydi (sotuv/murojaat.py).

Bu yerda umumiy qism:
* _shop() — «Asosiy do'kon» (permissions.default_shop); do'kon tanlash yo'q;
* qayta qo'ng'iroq sanasi kelganda menejerga eslatma (remind_callbacks, har soat).

Eski marketplace'dagi «Buyurtmalar» rejimi (saytdagi buyurtmalar, kuryer, majburiy tovar) CRM'da yo'q.
"""

import frappe
from frappe import _
from frappe.utils import getdate, today

from sotuv_crm.permissions import require_default_shop

ROLES = {"Shop Sales Manager", "Shop Seller", "System Manager", "Marketplace Manager"}
RESULTS = ("Oladi", "Olmaydi", "Javob bermadi", "Keyinroq")
# Tipografik apostrof (‘): oddiy ' Desk ro'yxatida "Qo&#39;ng&#39;iroq" bo'lib chiqadi
CHANNELS = ("Qo‘ng‘iroq", "SMS")


def _shop(admin_optional=False):
	"""Sotuv paneli uchun do'kon: yagona kompaniya — «Asosiy do'kon» (menejer hech narsa tanlamaydi)."""
	if not ROLES & set(frappe.get_roles()):
		frappe.throw(_("Sotuv paneli faqat sotuv menejeri uchun"), frappe.PermissionError)
	return require_default_shop()


def remind_callbacks():
	"""Har soat: qayta qo'ng'iroq sanasi kelgan murojaatlar — menejerga Desk'da eslatma (bir marta)."""
	for row in frappe.get_all(
		"Menejer Xulosasi",
		filters={"keyingi_qongiroq": ["between", ["2000-01-01", today()]], "eslatildi": 0},
		fields=["name", "murojaat", "mijoz_ismi", "telefon", "menejer", "shop", "keyingi_qongiroq"],
	):
		# Keyin yangi natija yozilgan bo'lsa (sana o'zgargan / olib tashlangan) — eski eslatma kerak emas.
		# Eski (marketplace) buyurtma bo'yicha xulosalar — eslatilmaydi, faqat belgilanadi
		current = frappe.db.get_value("Murojaat", row.murojaat, "keyingi_qongiroq") if row.murojaat else None
		if current and getdate(current) == getdate(row.keyingi_qongiroq):
			users = {row.menejer} if row.menejer else set(
				frappe.get_all("Shop Member", filters={"parent": row.shop, "role": "Sotuv menejer"}, pluck="user")
			)
			subject = _("Bugun qayta qo'ng'iroq: {0} {1} ({2})").format(row.mijoz_ismi or "", row.telefon or "", row.murojaat)
			for user in users:
				frappe.get_doc(
					{"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": "Murojaat",
					 "document_name": row.murojaat, "subject": subject}
				).insert(ignore_permissions=True)
				frappe.publish_realtime("sotuv_new_lead", {"name": row.murojaat, "subject": subject}, user=user, after_commit=True)
		frappe.db.set_value("Menejer Xulosasi", row.name, "eslatildi", 1, update_modified=False)
	frappe.db.commit()
