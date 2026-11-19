"""Do'kon katalogi (Instagram AI, murojaat kartasi): narx — ERPNext Item Price, qoldiq — Bin (do'kon ombori).

Eski marketplace.storefront'dagi yordamchilar (_get_prices, _get_stock, _get_variant_stock, variant_labels) shu yerda —
sayt (storefront) endi yo'q. Tovar havolasi: «Sotuv sozlamalari»dagi andoza bo'yicha (masalan
https://magazinlar.uz/s/{shop}/p/{item}); andoza bo'sh bo'lsa — havola yo'q.
"""

from urllib.parse import quote, urlparse

import frappe
from frappe.utils import flt, get_url

# Variant atributlari tartibi (avval rang, keyin o'lcham)
COLOR_ATTR = "Rang"
SIZE_ATTR = "O'lcham"
SETTINGS = "Sotuv Sozlamalari"


def _selling_price_list():
	return frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"


def _get_prices(codes):
	"""{tovar kodi: narx} — sotish narx ro'yxatidan. Variantli tovar (andoza) — variantlarining eng kichik narxi."""
	if not codes:
		return {}
	rows = frappe.get_all(
		"Item Price",
		filters={"item_code": ["in", codes], "price_list": _selling_price_list(), "selling": 1},
		fields=["item_code", "price_list_rate"],
		order_by="valid_from desc",
	)
	prices = {}
	for r in rows:
		prices.setdefault(r.item_code, flt(r.price_list_rate))
	missing = [c for c in codes if c not in prices]
	if missing:
		# Variantli mahsulot (template): narx variantlarda turadi — eng kichigini olamiz
		children = frappe.get_all("Item", filters={"variant_of": ["in", missing], "disabled": 0}, fields=["name", "variant_of"])
		if children:
			child_prices = _get_prices([c.name for c in children])
			for c in children:
				if c.name in child_prices:
					prices[c.variant_of] = min(prices.get(c.variant_of, child_prices[c.name]), child_prices[c.name])
	return prices


def _get_stock(codes, warehouse):
	"""{tovar kodi: sotsa bo'ladigan qoldiq} — omborda bor minus zaxiradagi."""
	if not warehouse or not codes:
		return {}
	rows = frappe.get_all(
		"Bin",
		filters={"item_code": ["in", codes], "warehouse": warehouse},
		fields=["item_code", "actual_qty", "reserved_qty"],
	)
	return {r.item_code: flt(r.actual_qty) - flt(r.reserved_qty) for r in rows}


def _get_variant_stock(templates, warehouse):
	"""Asosiy mahsulot qoldig'i = faol variantlari qoldig'i yig'indisi."""
	if not templates:
		return {}
	variants = frappe.get_all("Item", filters={"variant_of": ["in", templates], "disabled": 0}, fields=["name", "variant_of"])
	stock = _get_stock([v.name for v in variants], warehouse) if variants else {}
	out = {}
	for v in variants:
		out[v.variant_of] = out.get(v.variant_of, 0) + max(stock.get(v.name, 0), 0)
	return out


def variant_labels(codes):
	"""{'kod': 'Oq · M'} — atributlar tartibi: avval rang, keyin o'lcham."""
	# Qiymati bo'sh qator — variantsiz tovardagi (yoki hali to'ldirilmagan) atribut, yorliqqa kirmaydi
	rows = frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": ["in", codes or [""]], "parenttype": "Item", "attribute_value": ["is", "set"]},
		fields=["parent", "attribute", "attribute_value"],
	)
	rank = {COLOR_ATTR: 0, SIZE_ATTR: 1}
	parts = {}
	for r in sorted(rows, key=lambda r: rank.get(r.attribute, 9)):
		if r.attribute_value:
			parts.setdefault(r.parent, []).append(r.attribute_value)
	return {k: " · ".join(v) for k, v in parts.items()}


# ---------------- Tovar havolasi ----------------


def _url_template():
	return (frappe.db.get_single_value(SETTINGS, "tovar_havola") or "").strip()


def item_url(shop, code):
	"""Tovar sahifasi havolasi (andoza: {shop}, {item}) yoki None — sayt sozlanmagan bo'lsa."""
	template = _url_template()
	if not template or not code:
		return None
	return template.replace("{shop}", quote(shop or "")).replace("{item}", quote(code))


def site_host():
	"""Javobdagi havolalar tekshiruvi uchun «o'z» saytimiz: andozadagi domen, bo'lmasa shu sayt."""
	template = _url_template()
	host = urlparse(template).hostname if template.startswith("http") else None
	return (host or urlparse(get_url()).hostname or "").lower()
