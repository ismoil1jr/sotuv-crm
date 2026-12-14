"""Oddiy «Tovar qo‘shish» formasi: ERPNext Item'ning keraksiz tab va maydonlari yashiriladi, AI sotuvchiga kerakligi qoladi.

Forma: Tovar nomi · Toifa · Sotish narxi · Tovar ID · Asosiy rasm · Katalogda — keyin AI bloki (tavsif, afzalliklar, rasmlar).
Yashirilgan majburiy maydonlar (kod, o'lchov birligi) serverda o'zi to'ldiriladi. Hammasi Property Setter orqali (idempotent,
har `bench migrate` da qayta qo'llanadi) — ERPNext fayllari o'zgarmaydi, boshqa DocType'larga tegilmaydi.
"""

import json

import frappe
from frappe.utils import flt

ITEM_GROUP = "Tovarlar"
STOCK_UOM = "Nos"

# Forma tartibi (Details tabida). Qolgan hamma Item maydoni yashiriladi
ASOSIY = ["item_name", "item_group", "standard_rate", "mp_tovar_id", "image", "is_published"]
AI_BLOK = [
	"ai_sarlavha", "ai_tavsif", "ai_afzalliklar", "ai_variantlar",
	"ai_rasm_bolim", "ai_rasm_2", "ai_rasm_3", "ai_rasm_col", "ai_rasm_4", "ai_rasm_5",
	"ai_rasm_tavsif_bolim", "ai_rasm_tavsifi", "ai_rasm_holat", "ai_rasm_xato", "ig_postlar",
]
# Ko'rinadigan struktura: Details tabi va bog'liq hujjatlar (Connections) tabi
# section_break_11 («Description» bo'limi): AI bloki (ai_sarlavha, tavsif...) shu bo'limda turadi — oddiy, ochiq bo'lim bo'lib qoladi
KO_RINADI = {"details", "dashboard_tab", "section_break_11", *ASOSIY, *AI_BLOK}
# Yashirilgan holda ham ma'lumot saqlaydigan, tegilmaydigan maydonlar (Custom Field o'zi hidden qo'ygan)
OLDINDAN_YASHIRIN = {"shop", "ai_rasm_imzo"}

# (maydon, xossa, qiymat, tur): label / tartib / majburiylik / ro'yxat ustunlari
XOSSALAR = [
	("item_name", "label", "Tovar nomi", "Data"),
	("item_name", "reqd", "1", "Check"),
	("item_name", "in_list_view", "1", "Check"),
	("item_group", "label", "Toifa", "Data"),
	("item_group", "in_list_view", "1", "Check"),
	("item_group", "default", ITEM_GROUP, "Text"),
	("standard_rate", "label", "Sotish narxi (so‘m)", "Data"),
	("standard_rate", "depends_on", "eval:!doc.has_variants && !doc.variant_of", "Data"),
	("standard_rate", "in_list_view", "1", "Check"),
	("standard_rate", "description", "AI mijozga shu narxni aytadi", "Text"),
	("mp_tovar_id", "label", "Tovar ID", "Data"),
	("image", "label", "Asosiy rasm", "Data"),
	("image", "hidden", "0", "Check"),
	("is_published", "in_list_view", "1", "Check"),
	("mp_tez_kunda", "in_standard_filter", "0", "Check"),
	("has_variants", "in_standard_filter", "0", "Check"),
	("variant_of", "in_standard_filter", "0", "Check"),
	("section_break_11", "label", "", "Data"),
	("section_break_11", "collapsible", "0", "Check"),
	# Kod nomdan o'zi yasaladi (permissions.item_before_insert), o'lchov birligi — «Nos» (item_tayyorla)
	("item_code", "reqd", "0", "Check"),
	("item_code", "hidden", "1", "Check"),
	("stock_uom", "reqd", "0", "Check"),
	("stock_uom", "default", STOCK_UOM, "Text"),
	("stock_uom", "in_list_view", "0", "Check"),
	("is_sales_item", "in_list_view", "0", "Check"),
	# Yangi CRM tovari «zaxira yuritilmaydi»: AI uni doim «bor» deb biladi (ig_ai.entries)
	("is_stock_item", "default", "0", "Text"),
]


def sozla():
	"""after_migrate: guruh, xossalar, yashirish, tartib, narxlarni tovarga ko'chirish."""
	if not frappe.db.exists("Item Group", ITEM_GROUP):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": ITEM_GROUP, "parent_item_group": "All Item Groups",
			"is_group": 0}).insert(ignore_permissions=True)
	for fieldname, prop, value, tur in XOSSALAR:
		_xossa(fieldname, prop, value, tur)
	# ko'rinishi kerak bo'lgan maydonda avvalgi yashirish qoidasi qolgan bo'lsa — olib tashlanadi
	for fieldname in KO_RINADI - {"image"}:
		frappe.db.delete("Property Setter", {"name": f"Item-{fieldname}-hidden"})
	frappe.clear_cache(doctype="Item")
	for df in frappe.get_meta("Item").fields:
		if df.fieldname not in KO_RINADI and df.fieldname not in OLDINDAN_YASHIRIN and not df.hidden:
			_xossa(df.fieldname, "hidden", "1", "Check")
	_tartib()
	_narxlarni_koshir()
	frappe.clear_cache(doctype="Item")


def _xossa(fieldname, prop, value, tur):
	frappe.make_property_setter(
		{"doctype": "Item", "fieldname": fieldname, "property": prop, "value": value, "property_type": tur},
		validate_fields_for_doctype=False,
	)


def _tartib():
	"""Details tabi: asosiy maydonlar item_group'dan keyin, aytilgan tartibda. Qolgan maydonlar joyida (yashirin)."""
	frappe.clear_cache(doctype="Item")
	order = [df.fieldname for df in frappe.get_meta("Item").fields]
	# details tabidan keyin: nom, toifa, narx, ID, rasm, katalog
	rest = [f for f in order if f not in ASOSIY]
	i = rest.index("details") + 1
	rest[i:i] = [f for f in ASOSIY if f in order]
	frappe.make_property_setter(
		{"doctype": "Item", "doctype_or_field": "DocType", "property": "field_order", "value": json.dumps(rest),
		 "property_type": "Text"},
		validate_fields_for_doctype=False,
	)


def _narxlarni_koshir():
	"""Sotish narxi (Item Price) bor, tovardagi «Sotish narxi» bo'sh bo'lgan eski tovarlar: ro'yxatda ko'rinishi uchun."""
	from sotuv_crm.catalog import _get_prices

	codes = frappe.get_all("Item", filters={"standard_rate": ["in", [0, None]], "variant_of": ["is", "not set"]}, pluck="name")
	for code, narx in _get_prices(codes).items():
		if narx:
			frappe.db.set_value("Item", code, "standard_rate", narx, update_modified=False)


# ---------------- hujjat hodisalari ----------------


def item_tayyorla(doc, method=None):
	"""Item.before_validate: yashirilgan majburiy maydonlar uchun xavfsiz qiymatlar."""
	if not doc.get("stock_uom"):
		doc.stock_uom = STOCK_UOM
	if not doc.get("item_group"):
		doc.item_group = ITEM_GROUP if frappe.db.exists("Item Group", ITEM_GROUP) else "All Item Groups"
	if not doc.get("item_name") and doc.get("item_code"):
		doc.item_name = doc.item_code


def item_onload(doc, method=None):
	"""Forma ochilganda «Sotish narxi» — Item Price'dagi haqiqiy narx (AI shuni aytadi)."""
	from sotuv_crm.catalog import _get_prices

	narx = _get_prices([doc.name]).get(doc.name)
	if narx:
		doc.standard_rate = narx


def item_narx(doc, method=None):
	"""Item.on_update: «Sotish narxi» o'zgargan bo'lsa — sotish narx ro'yxatidagi Item Price shunga tenglashadi.
	(ERPNext faqat birinchi saqlashda narx yaratadi; keyingi o'zgarishni o'zi bilmaydi.)"""
	narx = flt(doc.get("standard_rate"))
	if narx <= 0 or doc.get("has_variants"):
		return
	from sotuv_crm.catalog import _selling_price_list

	price_list = _selling_price_list()
	if not frappe.db.exists("Price List", price_list):
		return
	name = frappe.db.get_value("Item Price", {"item_code": doc.name, "price_list": price_list, "selling": 1}, "name",
		order_by="valid_from desc")
	if name:
		if flt(frappe.db.get_value("Item Price", name, "price_list_rate")) != narx:
			frappe.db.set_value("Item Price", name, "price_list_rate", narx)
		return
	import erpnext

	frappe.get_doc({
		"doctype": "Item Price", "price_list": price_list, "item_code": doc.name, "uom": doc.stock_uom,
		"currency": erpnext.get_default_currency(), "price_list_rate": narx, "selling": 1,
	}).insert(ignore_permissions=True)


def narx_tovarga(doc, method=None):
	"""Item Price.on_update: sotish narxi boshqa joydan (Item Price formasi) o'zgarsa — tovardagi «Sotish narxi» ham."""
	from sotuv_crm.catalog import _selling_price_list

	if doc.price_list == _selling_price_list() and doc.selling and frappe.db.exists("Item", doc.item_code):
		if flt(frappe.db.get_value("Item", doc.item_code, "standard_rate")) != flt(doc.price_list_rate):
			frappe.db.set_value("Item", doc.item_code, "standard_rate", doc.price_list_rate, update_modified=False)
