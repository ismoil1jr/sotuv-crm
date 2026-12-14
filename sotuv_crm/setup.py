"""App o'rnatilganda va har `bench migrate` da ishlaydi.

ERPNext DocType'lariga CRM'ga kerakli maydonlar (Item.shop, Tovar ID...) va do'kon rollari ruxsatlari shu yerda.
Maydon nomlari eski marketplace ilovasidagidek — mavjud ma'lumot (tovarlar do'koni, Tovar ID) saqlanadi.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.permissions import add_permission, update_permission_property

from sotuv_crm.permissions import MANAGER_ROLE, SALES_ROLE, SELLER_ROLE, SUPERVISOR_ROLE

SHOP_FIELD = {
	"fieldname": "shop",
	"label": "Shop",
	"fieldtype": "Link",
	"options": "Shop",
	"search_index": 1,
	"hidden": 1,  # yagona kompaniya: foydalanuvchi do'konni ko'rmaydi (permissions.default_shop to'ldiradi)
	"in_list_view": 0,
	"in_standard_filter": 0,
}

CUSTOM_FIELDS = {
	"Item": [
		{**SHOP_FIELD, "insert_after": "item_group"},
		{
			# Instagram AI katalogi (sotuv/ig_ai.catalog) faqat shu belgilangan tovarlarni biladi
			"fieldname": "is_published",
			"label": "Katalogda / AI sotsin",
			"fieldtype": "Check",
			"default": "1",
			"insert_after": "shop",
			"description": "Belgilansa: AI shu tovarni biladi va sotadi (narx, bor/tugagan)",
		},
		{
			# Katalogda ko'rinadi, lekin hali sotuvda yo'q: AI «hozircha tugagan» deydi
			"fieldname": "mp_tez_kunda",
			"label": "Tez kunda",
			"fieldtype": "Check",
			"default": "0",
			"in_standard_filter": 1,
			"insert_after": "is_published",
			"description": "Belgilansa: tovar hali sotuvda yo'q — Instagram AI uni «hozircha tugagan» deb aytadi",
		},
		{
			# Instagram formasi (Google Sheets) murojaati qaysi tovar bo'yicha: SMM varaq/forma nomiga yoki tovar_id ustuniga
			# shu raqamni yozadi (murojaat._item). Do'kon ichida takrorlanmaydi, bo'sh bo'lsa — o'zi beriladi (item_tovar_id)
			"fieldname": "mp_tovar_id",
			"label": "Tovar ID",
			"fieldtype": "Int",
			"insert_after": "mp_tez_kunda",
			"no_copy": 1,
			"search_index": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"bold": 1,
			"depends_on": "eval:!doc.variant_of",
			"description": "Google Sheets'dagi tovar_id ustuniga / varaq nomiga shu raqamni yozing — target murojaatlari shu tovarga tushadi. Bo'sh qoldirilsa — o'zi beriladi",
		},
		# --- «AI sotuvchi uchun»: tovar kartochkasi (Details tabida, standart `description`dan keyin) ---
		{
			# Section Break bo'lmaydi: standart `description`dan keyingi Section Break Frappe'da keyingi tab (Accounting) oxiriga tushadi.
			# HTML sarlavha esa Details tabida, description'ning ostida turadi
			"fieldname": "ai_sarlavha",
			"label": "AI sotuvchi uchun",
			"fieldtype": "HTML",
			"insert_after": "description",
			"options": '<div style="margin:18px 0 4px;padding-top:14px;border-top:1px solid var(--border-color)">'
			'<div style="font-weight:600;font-size:var(--text-lg)">AI sotuvchi uchun</div>'
			'<div class="text-muted" style="margin-top:2px">Tovarni yangi sotuvchiga tushuntirgandek yozing: AI telefon va Instagram '
			'suhbatlarida shu ma\'lumotdan foydalanadi. Rasm qo\'shsangiz, AI rasmni ko\'rib tovar qanday ko\'rinishini o\'zi tushunadi.</div></div>',
		},
		{
			"fieldname": "ai_tavsif",
			"label": "Batafsil tavsif (AI uchun)",
			"fieldtype": "Text",
			"insert_after": "ai_sarlavha",
			"description": "Kimga mos, nimasi yaxshi, tarkibi / materiali, qanday ishlatiladi, nimasi bilan boshqalardan farq qiladi",
		},
		{
			"fieldname": "ai_afzalliklar",
			"label": "Asosiy afzalliklar (har qatorda bittasi)",
			"fieldtype": "Small Text",
			"insert_after": "ai_tavsif",
		},
		{
			"fieldname": "ai_variantlar",
			"label": "O'lcham / rang / variantlar",
			"fieldtype": "Data",
			"insert_after": "ai_afzalliklar",
			"description": "Masalan: S, M, L, XL · qora, oq, bej",
		},
		{
			"fieldname": "ai_rasm_bolim",
			"label": "Rasmlar (5 tagacha)",
			"fieldtype": "Section Break",
			"insert_after": "ai_variantlar",
			"description": "Asosiy rasm — yuqoridagi «Image». Qo'shimcha rasmlar (boshqa tomonlari, rangi, ichki ko'rinishi) shu yerda",
		},
		{"fieldname": "ai_rasm_2", "label": "2-rasm", "fieldtype": "Attach Image", "insert_after": "ai_rasm_bolim"},
		{"fieldname": "ai_rasm_3", "label": "3-rasm", "fieldtype": "Attach Image", "insert_after": "ai_rasm_2"},
		{"fieldname": "ai_rasm_col", "fieldtype": "Column Break", "insert_after": "ai_rasm_3"},
		{"fieldname": "ai_rasm_4", "label": "4-rasm", "fieldtype": "Attach Image", "insert_after": "ai_rasm_col"},
		{"fieldname": "ai_rasm_5", "label": "5-rasm", "fieldtype": "Attach Image", "insert_after": "ai_rasm_4"},
		{
			"fieldname": "ai_rasm_tavsif_bolim",
			"label": "AI rasmni qanday ko'rdi",
			"fieldtype": "Section Break",
			"insert_after": "ai_rasm_5",
		},
		{
			"fieldname": "ai_rasm_tavsifi",
			"label": "Rasmda nima ko'rinadi (Gemini yozadi)",
			"fieldtype": "Small Text",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "ai_rasm_tavsif_bolim",
		},
		{
			"fieldname": "ai_rasm_holat",
			"label": "Rasm tahlili holati",
			"fieldtype": "Select",
			"options": "\nNavbatda\nTayyor\nXato",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "ai_rasm_tavsifi",
		},
		{
			"fieldname": "ai_rasm_xato",
			"label": "Rasm tahlili xatosi",
			"fieldtype": "Small Text",
			"read_only": 1,
			"no_copy": 1,
			"depends_on": "eval:doc.ai_rasm_xato",
			"insert_after": "ai_rasm_holat",
		},
		{
			# Rasmlar to'plami o'zgarganini bilish uchun (tovar_ai.rasm_imzosi)
			"fieldname": "ai_rasm_imzo",
			"label": "Rasm imzosi",
			"fieldtype": "Small Text",
			"hidden": 1,
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "ai_rasm_xato",
		},
		{
			"fieldname": "ig_postlar",
			"label": "Instagram post havolalari (har qatorda bittasi)",
			"fieldtype": "Small Text",
			"insert_after": "ai_rasm_imzo",
			"no_copy": 1,
			"description": "Shu tovar haqidagi post / reel havolalari: kimdir shu postga izoh qoldirib telefon yozsa — murojaat shu tovar bo'yicha ochiladi",
		},
	],
	"Item Price": [
		{**SHOP_FIELD, "insert_after": "item_code", "fetch_from": "item_code.shop", "read_only": 1},
	],
	"Warehouse": [
		{**SHOP_FIELD, "insert_after": "warehouse_name", "read_only": 1},
	],
}

# Do'kon a'zolari nima qila oladi. Qaysi do'kon ekanini User Permission va permissions.*_query cheklaydi
SELLER_PERMISSIONS = {
	# O'z do'konini tahrirlaydi (Instagram AI, Meta formalari, Telegram ID). Status, ombor, a'zolar — permlevel 1 (ko'radi),
	# SMM kaliti va sahifa tokeni — permlevel 2 (ko'rmaydi)
	"Shop": ["read", "write"],
	# Instagram AI katalogi: tovar, narx (Item Price), Tovar ID
	"Item": ["read", "write", "create"],
	"Item Price": ["read", "write", "create", "delete"],
	"Price List": ["read"],
	"Item Group": ["read", "select"],
	"Brand": ["read"],
	"Item Attribute": ["read"],
	"UOM": ["read", "select"],
	"Warehouse": ["read"],
	"Murojaat": ["read", "write"],
	"Telefon Qongiroq": ["read"],
	"Menejer Xulosasi": ["read"],
}

# Sotuv menejeri: panel API'lari (sotuv/murojaat.py) o'zi tekshiradi va do'kon bo'yicha cheklaydi; bu — ro'yxatlar uchun
SALES_PERMISSIONS = {
	"Telefon Qongiroq": ["read"],
	"Menejer Xulosasi": ["read"],
	# Murojaat formasi: menejer holat va qayta qo'ng'iroq sanasini yozadi; tovarni tanlaydi (faqat o'z do'koniniki)
	"Murojaat": ["read", "write"],
	"Item": ["select"],
}

# Nazoratchi (masalan CEO): Sotuv nazorati va undagi murojaat, qo'ng'iroqlarni o'qiydi — hech narsani o'zgartirmaydi
SUPERVISOR_PERMISSIONS = {
	"Murojaat": ["read"],
	"Telefon Qongiroq": ["read"],
	"Menejer Xulosasi": ["read"],
}

MANAGER_PERMISSIONS = {
	"Shop": ["read", "write", "create", "delete", "report", "export"],
	"Item": ["read", "write", "create", "report", "export"],
	"Item Price": ["read", "write", "create", "delete", "report"],
	"Item Group": ["read", "write", "create"],
	"Price List": ["read"],
	"Brand": ["read", "write", "create"],
	"Item Attribute": ["read", "write", "create"],
	"Warehouse": ["read", "report"],
	"UOM": ["read"],
	"User": ["read"],
	"Murojaat": ["read", "write", "create", "delete", "report", "export"],
	"Telefon Qongiroq": ["read", "write", "create", "delete", "report", "export"],
	"Menejer Xulosasi": ["read", "write", "create", "delete", "report", "export"],
}

# permlevel > 0 dagi ruxsatlar: {doctype: {permlevel: [huquqlar]}}
LEVEL_PERMISSIONS = {
	SELLER_ROLE: {"Shop": {1: ["read"]}},
	MANAGER_ROLE: {"Shop": {1: ["read", "write"], 2: ["read", "write"]}},
}

ROLE_PERMISSIONS = {
	SELLER_ROLE: SELLER_PERMISSIONS,
	SALES_ROLE: SALES_PERMISSIONS,
	SUPERVISOR_ROLE: SUPERVISOR_PERMISSIONS,
	MANAGER_ROLE: MANAGER_PERMISSIONS,
}


def after_install():
	after_migrate()


def after_migrate():
	claim_modules()
	drop_obsolete_fields()
	create_custom_fields(CUSTOM_FIELDS, update=True)
	setup_roles()
	drop_shop_user_permissions()
	from sotuv_crm.sotuv.murojaat import fill_tovar_ids

	fill_tovar_ids()
	# Oddiy «Tovar qo'shish» formasi: keraksiz tab va maydonlar yashiriladi (Property Setter)
	from sotuv_crm.sotuv.tovar_forma import sozla

	sozla()
	# Eski «marketplace» saytidan o'tilgan bo'lsa: Meta App va Telegram bot sozlamalari (faqat bo'sh joyga)
	from sotuv_crm.migratsiya import kochir_sozlamalar

	kochir_sozlamalar()


def drop_obsolete_fields():
	"""Tuzatilgan maydonlar: `ai_bolim` Section Break edi (u Accounting tabiga tushardi) — o'rniga HTML `ai_sarlavha`."""
	if frappe.db.exists("Custom Field", "Item-ai_bolim"):
		frappe.delete_doc("Custom Field", "Item-ai_bolim", ignore_permissions=True, force=True)


def drop_shop_user_permissions():
	"""Yagona kompaniya: Shop / Warehouse bo'yicha User Permission eski boshqa-do'kon yozuvlarini a'zodan yashirardi."""
	if frappe.db.exists("User Permission", {"allow": ["in", ["Shop", "Warehouse"]]}):
		frappe.db.delete("User Permission", {"allow": ["in", ["Shop", "Warehouse"]]})
		frappe.clear_cache()


def claim_modules():
	"""Shu ilova modullari (Sotuv, AI Qongiroq) Module Def'da sotuv_crm'niki bo'lsin. Eski saytda «Sotuv» moduli
	marketplace ilovasiniki edi — install-app uni qayta yaratmaydi (bor yozuv), shuning uchun egasi shu yerda almashadi."""
	for module in frappe.get_module_list("sotuv_crm"):
		if frappe.db.get_value("Module Def", module, "app_name") not in (None, "sotuv_crm"):
			frappe.db.set_value("Module Def", module, "app_name", "sotuv_crm", update_modified=False)


def setup_roles():
	for role, permissions in ROLE_PERMISSIONS.items():
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
		for doctype, rights in permissions.items():
			if not frappe.db.exists("DocType", doctype):
				continue
			add_permission(doctype, role, 0)
			for right in rights:
				update_permission_property(doctype, role, 0, right, 1, validate=False)
		for doctype, by_level in LEVEL_PERMISSIONS.get(role, {}).items():
			for level, rights in by_level.items():
				add_permission(doctype, role, level)
				for right in rights:
					update_permission_property(doctype, role, level, right, 1, validate=False)
