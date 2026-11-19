# Copyright (c) 2026, ismoil and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class AIQongiroq(Document):
	"""AI agentning bitta chiquvchi qo'ng'irog'i: holat, transkript, yozuv, yig'ilgan manzil va natija.
	Navbatda -> Jiringlamoqda -> Gaplashmoqda -> Tugadi (yoki Javob bermadi / Xato) — ai_qongiroq/ishchi.py."""

	def validate(self):
		from sotuv_crm.sotuv.telefoniya import normalize_phone

		self.normal_telefon = normalize_phone(self.telefon)
