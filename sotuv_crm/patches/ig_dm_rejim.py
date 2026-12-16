import frappe


def execute():
	"""Direct uchun alohida rejim: mavjud do'konlarda avvalgi xatti-harakat saqlanadi (Direct izohlar rejimiga ergashardi)."""
	frappe.db.sql("UPDATE `tabShop` SET ig_dm_rejim = IFNULL(ig_ai_rejim, %s)", ("O'chiq",))
