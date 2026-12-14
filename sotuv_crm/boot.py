"""Desk boot: do'kon a'zosiga qaysi do'kon bilan ishlayotgani — frappe.boot.sotuv_shop.

* boot_session — foydalanuvchi bo'yicha (Frappe keshlaydi): sotuvchi / sotuv menejeri / nazoratchi. Desktop'da faqat
  «Sotuv CRM» ikonkasi, u rolga qarab Sotuv paneli yoki Sotuv nazoratiga olib boradi.
* extend_bootinfo — admin uchun do'kon tanlash yo'q (yagona kompaniya).
"""

import frappe

from sotuv_crm.permissions import (
	ADMIN_ROLES,
	SALES_ROLE,
	SELLER_ROLE,
	SUPERVISOR_ROLE,
	default_shop,
	get_user_shop,
	is_admin,
	is_supervisor,
)

APP = "sotuv_crm"
CRM_ROLES = {SELLER_ROLE, SALES_ROLE, SUPERVISOR_ROLE}


def has_app_permission():
	"""Desk bosh ekranidagi «Sotuv CRM» ikonkasi: admin, sotuvchi, sotuv menejeri va nazoratchiga."""
	return bool({*ADMIN_ROLES, *CRM_ROLES} & set(frappe.get_roles()))


def _shop_boot(shop, admin_view=False):
	return {
		"name": shop,
		"shop_name": frappe.db.get_value("Shop", shop, "shop_name") or shop,
		"supervisor": is_supervisor(),
		"admin_view": admin_view,
	}


def boot_session(bootinfo):
	if is_admin() or not CRM_ROLES & set(frappe.get_roles()):
		return
	shop = get_user_shop() or default_shop()
	if not shop:
		return
	bootinfo.sotuv_shop = _shop_boot(shop)
	route = "/desk/sotuv-nazorati" if bootinfo.sotuv_shop["supervisor"] else "/desk/sotuv-paneli"
	for app in bootinfo.get("app_data") or []:
		if app.get("app_name") == APP:
			app.update(app_title=bootinfo.sotuv_shop["shop_name"], app_route=route, on_apps_screen=True)
		else:
			# ERPNext va boshqa ilovalar ikonkasi do'kon a'zosiga kerak emas
			app["on_apps_screen"] = False


def extend_bootinfo(bootinfo):
	"""Yagona kompaniya: admin do'kon tanlamaydi — boot'da sotuv_shop faqat CRM a'zosi uchun (boot_session)."""
	if frappe.session.user != "Guest" and is_admin():
		bootinfo.pop("sotuv_shop", None)
