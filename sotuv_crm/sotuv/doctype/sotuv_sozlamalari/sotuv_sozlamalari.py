# Copyright (c) 2026, ismoil and contributors
# For license information, please see license.txt

import secrets

from frappe.model.document import Document


class SotuvSozlamalari(Document):
	"""CRM sozlamalari: Telegram bot (yangi murojaat xabari), Meta App (lead-formalar, Instagram AI) va tovar havolasi.
	Eski marketplace'dagi «Marketplace Settings»ning CRM'ga kerakli qismi (migratsiya.kochir_sozlamalar ko'chiradi)."""

	def validate(self):
		# Meta webhook obunasida Meta shu tokenni qaytaradi (sotuv/meta.webhook GET) — o'zi yaratiladi
		if not self.meta_verify_token:
			self.meta_verify_token = secrets.token_urlsafe(24)
		self.tovar_havola = (self.tovar_havola or "").strip()
		self.site_url = (self.site_url or "").strip().rstrip("/")

	def on_update(self):
		from sotuv_crm.telegram_bot import on_settings_update

		on_settings_update(self)
