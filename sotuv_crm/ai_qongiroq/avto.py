"""Rejali ishlar: yangi murojaatga avtomatik AI qo'ng'iroq va osilib qolgan qo'ng'iroqlarni yopish."""

import frappe
from frappe.utils import add_to_date, cint, now_datetime

from sotuv_crm.ai_qongiroq import ishchi, qoidalar

DT = ishchi.DT


def avtomatik():
	"""Har daqiqa: «Avtomatik qo'ng'iroq» yoqilgan bo'lsa — oxirgi 24 soatdagi «Yangi» murojaatlarga (kechikish
	o'tgach) AI qo'ng'iroq qiladi. Bir murojaatga — bir marta (javob bermasa ham qayta qo'ng'iroq menejerda),
	bir raqamga sutkada bir marta. Ish vaqti, sinov ro'yxati va bir vaqtdagi limit — qoidalar.sabablar."""
	c = ishchi.cfg()
	if not (cint(c.get("yoqilgan")) and cint(c.get("avto_qongiroq"))):
		return 0
	now = now_datetime()
	slots = (cint(c.get("bir_vaqtda")) or 1) - ishchi.faol_soni()
	if slots <= 0:
		return 0
	leads = frappe.get_all(
		"Murojaat",
		filters={"holat": "Yangi", "normal_telefon": ["is", "set"],
		         "creation": ["between", [add_to_date(now, hours=-24), add_to_date(now, minutes=-cint(c.get("avto_kechikish_daqiqa") or 2))]]},
		fields=["name", "normal_telefon", "telefon", "mijoz_ismi", "shop", "tovar", "tovar_nomi"],
		order_by="creation asc", limit_page_length=50,
	)
	started = 0
	for lead in leads:
		if started >= slots:
			break
		if frappe.db.exists(DT, {"murojaat": lead.name}) or frappe.db.exists(
			DT, {"normal_telefon": lead.normal_telefon, "simulyatsiya": 0, "creation": [">", add_to_date(now, hours=-24)]}
		):
			continue
		if qoidalar.sabablar(c, lead.normal_telefon, now.time(), ishchi.faol_soni(), avto=True):
			continue
		doc = frappe.get_doc({
			"doctype": DT, "holat": "Navbatda", "murojaat": lead.name, "shop": lead.shop, "mijoz_ismi": lead.mijoz_ismi,
			"telefon": lead.telefon or lead.normal_telefon, "tovar": lead.tovar, "tovar_nomi": lead.tovar_nomi,
			"boshlagan": "Administrator", "avto": 1,
		}).insert(ignore_permissions=True)
		ishchi.enqueue(doc.name)
		started += 1
	frappe.db.commit()
	return started


def osilib_qolganlar():
	"""Har 10 daqiqa: ishchi o'lib qolgan (server qayta yongan) qo'ng'iroqlar «Xato» bilan yopiladi."""
	c = ishchi.cfg()
	limit = (cint(c.get("maks_daqiqa")) or 8) + 20
	names = frappe.get_all(DT, filters={"holat": ["in", ishchi.FAOL], "creation": ["<", add_to_date(now_datetime(), minutes=-limit)]},
	                       pluck="name")
	for name in names:
		ishchi._fail(name, "Xato", "Ishchi to‘xtab qoldi — qo‘ng‘iroq yakunlanmadi")
	return len(names)
