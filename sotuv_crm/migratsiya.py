"""Marketplace → Sotuv CRM: saytni eski «marketplace» ilovasidan shu ilovaga o'tkazish (ma'lumot saqlanadi).

DocType va maydon nomlari bir xil — jadvallar (Murojaat, Telefon Qongiroq, Shop...) o'z holicha qayta ishlatiladi.
Tartib:
1. `bench --site <sayt> remove-from-installed-apps marketplace` (jadvallarga tegmaydi);
2. `bench --site <sayt> install-app sotuv_crm --force` va `bench --site <sayt> migrate`
   (after_migrate → kochir_sozlamalar: Meta App va Telegram bot sozlamalari «Sotuv Sozlamalari»ga ko'chadi);
3. `bench --site <sayt> execute sotuv_crm.migratsiya.marketplace_tozalash` — CRM'ga kirmagan eski yozuvlar
   (DocType, sahifa, workspace, hisobot, maydon...) o'chiriladi. Ma'lumot jadvallari (tab...) va ustunlar o'chirilmaydi;
4. `bench remove-app marketplace`.
"""

import frappe

OLD_APP = "marketplace"
OLD_SETTINGS = "Marketplace Settings"
NEW_SETTINGS = "Sotuv Sozlamalari"
SETTINGS_FIELDS = ("telegram_bot_username", "site_url", "meta_app_id", "meta_verify_token", "meta_graph_version")
SETTINGS_PASSWORDS = ("telegram_bot_token", "meta_app_secret")

# CRM'ga kirmagan (o'chirilgan) eski modullar
OLD_MODULES = ("Marketplace", "Dokon")
# Sotuv modulidagi, lekin CRM'ga kirmagan DocType (majburiy tovar)
DROPPED_DOCTYPES = ("Majburiy Tasdiq",)

# Eski ilova ERPNext DocType'lariga qo'shgan maydonlar: CRM'da faqat shular qoladi (setup.CUSTOM_FIELDS)
KEEP_CUSTOM_FIELDS = {
	("Item", "shop"), ("Item", "is_published"), ("Item", "mp_tez_kunda"), ("Item", "mp_tovar_id"),
	("Item Price", "shop"), ("Warehouse", "shop"),
}
# O'chiriladigan eski maydonlar (sayt, buyurtma, kuryer, upakovka, ombor kirimi, kategoriyalar, Payme/Click cheki...)
OLD_CUSTOM_FIELDS = {
	"Item": (
		"old_price", "mp_majburiy", "in_carousel", "spec_line", "wholesale_price", "wholesale_min_qty", "carousel_label",
		"variant_price", "variant_colors", "ranglar", "mp_narxlar_html", "variant_sizes", "variant_qty", "sb_fiscal",
		"sb_gallery", "mxik_code", "package_code", "mp_own_price", "gallery", "mp_ombor_tab", "mp_ombor_html",
		"mp_sb_kirim", "mp_kirim_kontragent", "mp_kirim", "mp_kirim_izoh", "mp_sb_log", "mp_ombor_log",
	),
	"Item Group": ("mp_title", "shop", "mxik_code", "package_code"),
	"Item Attribute Value": ("color_hex",),
	"Customer": ("mp_phone",),
	"Delivery Note": ("shop",),
	"Stock Entry": ("mp_kontragent",),
	"Sales Order": (
		"shop", "customer_phone", "payment_method", "payment_status", "order_source", "mp_placed", "delivery_method",
		"delivery_address", "mp_aloqa_natija", "mp_aloqa_kanal", "mp_aloqa_vaqt", "mp_keyingi_qongiroq", "mp_courier",
		"mp_cash_status", "mp_delivered_at", "mp_cash_handed_at", "mp_payment_id", "mp_cash_sent_at", "mp_paid_at",
		"mp_packed", "mp_packed_at", "mp_packer",
	),
}
# Kategoriya nomi mp_title maydonidan edi — maydon o'chgach bu sozlamalar formani buzadi
OLD_PROPERTY_SETTERS = (("Item Group", "title_field"), ("Item Group", "show_title_field_in_link"))
# Do'kon rollari: CRM'da faqat setup.ROLE_PERMISSIONS'dagi ruxsatlar qoladi (kuryer / upakovkachi — hech biri)
SHOP_ROLES = ("Shop Seller", "Shop Sales Manager", "Shop Supervisor", "Shop Courier", "Shop Packer")


# ---------------- Sozlamalar ----------------


def kochir_sozlamalar():
	"""after_migrate: eski «Marketplace Settings»dagi Meta App va Telegram bot qiymatlari «Sotuv Sozlamalari»ga —
	faqat yangisida bo'sh bo'lsa (qayta ishga tushsa ham hech narsani ustidan yozmaydi). Eski qiymatlar o'chirilmaydi."""
	if not frappe.db.exists("DocType", NEW_SETTINGS):
		return
	old = dict(frappe.db.sql("select field, value from `tabSingles` where doctype = %s", OLD_SETTINGS))
	if not old and not frappe.db.exists("__Auth", {"doctype": OLD_SETTINGS}):
		return
	changed = False
	for field in SETTINGS_FIELDS:
		if old.get(field) and not frappe.db.get_single_value(NEW_SETTINGS, field):
			frappe.db.set_single_value(NEW_SETTINGS, field, old[field])
			changed = True
	from frappe.utils.password import get_decrypted_password, set_encrypted_password

	for field in SETTINGS_PASSWORDS:
		if get_decrypted_password(NEW_SETTINGS, NEW_SETTINGS, field, raise_exception=False):
			continue
		value = get_decrypted_password(OLD_SETTINGS, OLD_SETTINGS, field, raise_exception=False)
		if value:
			set_encrypted_password(NEW_SETTINGS, NEW_SETTINGS, value, field)
			# Password maydoni formada "*****" bo'lib turadi — asl qiymat __Auth'da
			frappe.db.set_single_value(NEW_SETTINGS, field, "*" * 10)
			changed = True
	if changed:
		frappe.clear_document_cache(NEW_SETTINGS, NEW_SETTINGS)


# ---------------- Eski yozuvlarni tozalash ----------------


def marketplace_tozalash(dry_run=False):
	"""Marketplace ilovasi saytdan olib tashlangach: CRM'ga kirmagan DocType, sahifa, hisobot, workspace, sidebar,
	raqamli kartalar, maydonlar va ruxsatlarni o'chiradi. Ma'lumot jadvallari va ustunlari qoladi (Frappe DocType'ni
	o'chirganda jadvalni tushirmaydi). Qaytaradi: nima o'chirilgani."""
	if OLD_APP in frappe.get_installed_apps():
		frappe.throw(f"Avval: bench --site {frappe.local.site} remove-from-installed-apps {OLD_APP}")
	kochir_sozlamalar()
	done = {}

	def drop(doctype, name):
		done.setdefault(doctype, []).append(name)
		if not dry_run:
			frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, ignore_missing=True, delete_permanently=True)

	# 1. Eski maydonlar va ularga bog'liq sozlamalar (DocType'lardan oldin: Table/Link maydonlari ularga ishora qiladi)
	for dt, fields in OLD_CUSTOM_FIELDS.items():
		for fieldname in fields:
			if (dt, fieldname) in KEEP_CUSTOM_FIELDS:
				continue
			name = frappe.db.get_value("Custom Field", {"dt": dt, "fieldname": fieldname})
			if name:
				drop("Custom Field", name)
	for dt, prop in OLD_PROPERTY_SETTERS:
		for name in frappe.get_all("Property Setter", filters={"doc_type": dt, "property": prop}, pluck="name"):
			drop("Property Setter", name)

	# 2. Eski modullardagi barcha yozuvlar (DocType, Page, Report, Workspace, Sidebar, Number Card...). CRM'ga
	#    o'tganlari (Shop, Shop Member, Meta Forma, sotuv-nazorati) migrate'da allaqachon Sotuv moduliga ko'chgan
	module_links = frappe.get_all(
		"DocField", filters={"fieldtype": "Link", "options": "Module Def", "parenttype": "DocType"}, fields=["parent", "fieldname"]
	)
	doctypes_to_drop = list(DROPPED_DOCTYPES)
	for link in module_links:
		if link.parent in ("DocType", "Module Def") or frappe.get_meta(link.parent).issingle or frappe.get_meta(link.parent).istable:
			continue
		if not frappe.db.table_exists(link.parent):
			continue
		for name in frappe.get_all(link.parent, filters={link.fieldname: ["in", OLD_MODULES]}, pluck="name"):
			drop(link.parent, name)
	doctypes_to_drop += frappe.get_all("DocType", filters={"module": ["in", OLD_MODULES]}, pluck="name")

	# 3. Ruxsatlar: o'chiriladigan DocType'larniki va do'kon rollarining CRM'ga kirmagan huquqlari
	from sotuv_crm.setup import LEVEL_PERMISSIONS, ROLE_PERMISSIONS

	allowed = {(role, dt) for role, perms in ROLE_PERMISSIONS.items() for dt in perms}
	allowed |= {(role, dt) for role, levels in LEVEL_PERMISSIONS.items() for dt in levels}
	for row in frappe.get_all("Custom DocPerm", fields=["name", "parent", "role"]):
		if (row.parent in doctypes_to_drop or not frappe.db.exists("DocType", row.parent)
		        or (row.role in SHOP_ROLES and (row.role, row.parent) not in allowed)):
			drop("Custom DocPerm", row.name)

	# 4. DocType'lar (jadval qoladi). `bench migrate` fayli yo'q DocType'larni o'zi ham o'chiradi (remove_orphan_doctypes)
	for dt in dict.fromkeys(doctypes_to_drop):
		if frappe.db.exists("DocType", dt):
			drop("DocType", dt)

	# 5. Bo'shab qolgan modullar
	for module in OLD_MODULES:
		if frappe.db.exists("Module Def", module):
			drop("Module Def", module)

	# 6. Eski fon vazifalari (scheduler) — migrate ham tozalaydi, bu yerda darhol
	for name in frappe.get_all("Scheduled Job Type", filters={"method": ["like", f"{OLD_APP}.%"]}, pluck="name"):
		drop("Scheduled Job Type", name)

	if not dry_run:
		frappe.db.commit()
		frappe.clear_cache()
	return {k: len(v) if len(v) > 15 else v for k, v in done.items()}
