"""Do'kon (Shop) bo'yicha ruxsatlar: har bir foydalanuvchi faqat o'z do'koni yozuvlarini ko'radi.

Sotuvchi formadan yoki API orqali boshqa do'kon nomini yuborsa ham, `shop` ni server o'zi qo'yadi (set_shop).
Ro'yxatlarni filtrlashni Frappe'ning User Permission mexanizmi (Shop a'zosi qo'shilganda yaratiladi) va
shu yerdagi permission_query_conditions / has_permission bajaradi.

Boshqa modullar uchun umumiy yordamchilar (ai_qongiroq ham ishlatadi):
* get_user_shop(), member_shop(), is_admin();
* shop_query(doctype, user=None) — `shop` maydoni bor DocType ro'yxati uchun SQL sharti;
* shop_has_permission(doc, ptype=None, user=None) — `shop` maydoni bor yozuv uchun has_permission.
"""

import re

import frappe
from frappe import _
from frappe.model.naming import make_autoname
from frappe.utils import cint

# Tizim rollari (nomlari eski marketplace ilovasidagidek — mavjud foydalanuvchilar rollari saqlanadi)
SELLER_ROLE = "Shop Seller"  # do'kon egasi / menejeri / xodimi
SALES_ROLE = "Shop Sales Manager"  # sotuv menejeri: Sotuv paneli
SUPERVISOR_ROLE = "Shop Supervisor"  # nazoratchi (masalan CEO): faqat Sotuv nazorati, hech narsani o'zgartirmaydi
MANAGER_ROLE = "Marketplace Manager"  # platforma xodimi: barcha do'konlar (tizim sozlamalarisiz)
ADMIN_ROLES = {"System Manager", MANAGER_ROLE}

# Shop Member rollari (Do'kon → A'zolar). Kuryer / Upakovkachi — eski ma'lumot uchun qoldirilgan, CRM'da ruxsat bermaydi
COMBO_MEMBER = "Kuryer + Upakovkachi"
COURIER_MEMBERS = ("Kuryer", COMBO_MEMBER)
PACKER_MEMBERS = ("Upakovkachi", COMBO_MEMBER)
OWNER_MEMBERS = ("Ega", "Menejer", "Xodim")


def is_admin(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or bool(ADMIN_ROLES & set(frappe.get_roles(user)))


def get_user_shop(user=None):
	"""Foydalanuvchi a'zo bo'lgan do'kon. Admin uchun — Sotuv panelida tanlangan do'kon
	aks holda None."""
	user = user or frappe.session.user
	if user == "Guest":
		return None
	if is_admin(user):
		return None
	return frappe.db.get_value("Shop Member", {"user": user, "parenttype": "Shop"}, "parent")


def member_shop(user=None):
	"""A'zo bo'lgan do'kon — admin roli bo'lsa ham (masalan QA akkaunti: Marketplace Manager + do'kon xodimi)."""
	return frappe.db.get_value("Shop Member", {"user": user or frappe.session.user, "parenttype": "Shop"}, "parent")


# Yopiq tizim: admin bo'lmagan foydalanuvchining do'koni bo'lmasa (masalan User formasida qo'lda rol berilgan,
# lekin do'kon a'zolariga qo'shilmagan) — hech narsa ko'rinmaydi. Aks holda filtr umuman qo'yilmasdi va u
# barcha do'konlar ma'lumotini ko'rardi (User Permission ham faqat a'zoga yaratiladi).
NOTHING = "1=0"


def _no_shop_access(user=None):
	"""Admin emas va hech qaysi do'konga biriktirilmagan."""
	user = user or frappe.session.user
	return user != "Guest" and not is_admin(user) and not get_user_shop(user)


# ---------------- Yagona kompaniya: «Asosiy do'kon» ----------------
# Bu CRM bitta kompaniya uchun: foydalanuvchi do'kon tanlamaydi, `shop` maydoni yashirin va server tomonidan to'ladi.

NO_DEFAULT_SHOP = "Sotuv sozlamalarida «Asosiy do‘kon»ni tanlang"


def default_shop():
	"""Asosiy do'kon: Sotuv sozlamalaridagi «Asosiy do'kon»; u bo'sh bo'lsa — yagona Shop; aks holda None.
	Hamma joyda (yangi yozuvlar, AI, katalog) shu bitta funksiya ishlatiladi."""
	shop = frappe.db.get_single_value("Sotuv Sozlamalari", "asosiy_dokon")
	if shop and frappe.db.exists("Shop", shop):
		return shop
	shops = frappe.get_all("Shop", pluck="name", limit=2)
	return shops[0] if len(shops) == 1 else None


def require_default_shop():
	shop = default_shop()
	if not shop:
		frappe.throw(_(NO_DEFAULT_SHOP))
	return shop


def fill_shop(doc, method=None):
	"""before_validate: `shop` bo'sh bo'lsa — asosiy do'kon (qo'lda, Instagram, Meta, Google Sheets, telefoniya, AI navbat)."""
	if not doc.get("shop"):
		doc.shop = require_default_shop()


# ---------------- Umumiy yordamchilar: `shop` maydoni bor DocType'lar ----------------


def shop_query(doctype, user=None):
	"""permission_query_conditions: yagona kompaniya — yozuvlar do'kon bo'yicha cheklanmaydi (eski boshqa
	do'kon yozuvlari ham ko'rinadi). Rol huquqlarini Frappe o'zi tekshiradi."""
	return ""


def shop_has_permission(doc, ptype=None, user=None):
	"""has_permission: do'kon bo'yicha taqiq yo'q (rol huquqlari standart)."""
	return True


# Eski nom (marketplace'da shunday atalgan)
shop_doc_has_permission = shop_has_permission


def shop_list_query(user=None):
	"""Shop ro'yxati: admin — hammasi, a'zo — faqat o'z do'koni, a'zo bo'lmagan — hech biri."""
	user = user or frappe.session.user
	if is_admin(user):
		return ""
	shop = get_user_shop(user)
	return "`tabShop`.name = {0}".format(frappe.db.escape(shop)) if shop else NOTHING


def shop_record_has_permission(doc, ptype=None, user=None):
	"""Do'kon kartasi ("Do'kon sozlamalari"): a'zo — faqat o'z do'koni, admin — hammasi."""
	user = user or frappe.session.user
	return is_admin(user) or doc.name == get_user_shop(user)


# ---------------- CRM DocType'lari ----------------


def item_query(user=None):
	return shop_query("Item", user)


def item_price_query(user=None):
	return shop_query("Item Price", user)


def telefon_qongiroq_query(user=None):
	"""Do'kon qo'ng'iroqlari; notanish raqamli (24 soat kutayotgan) qo'ng'iroq — faqat uni qilgan menejerga."""
	cond = shop_query("Telefon Qongiroq", user)
	if cond == NOTHING:
		return cond
	own = "(`tabTelefon Qongiroq`.notanish = 0 or `tabTelefon Qongiroq`.menejer = {0})".format(
		frappe.db.escape(user or frappe.session.user)
	)
	return f"{cond} and {own}" if cond else own


def telefon_qongiroq_has_permission(doc, ptype=None, user=None):
	if cint(doc.get("notanish")) and doc.get("menejer") != (user or frappe.session.user):
		return False
	return shop_has_permission(doc, ptype, user)


def menejer_xulosasi_query(user=None):
	return shop_query("Menejer Xulosasi", user)


def murojaat_query(user=None):
	return shop_query("Murojaat", user)


def ai_qongiroq_query(user=None):
	return shop_query("AI Qongiroq", user)


def instagram_xabar_query(user=None):
	return shop_query("Instagram Xabar", user)


def warehouse_query(user=None):
	"""Omborlar: do'kon a'zosi (va do'kon tanlagan admin) faqat o'z do'koni omborini ko'radi."""
	if _no_shop_access(user):
		return NOTHING
	shop = get_user_shop(user)
	if not shop:
		return ""
	warehouse = frappe.db.get_value("Shop", shop, "warehouse")
	return "`tabWarehouse`.name = {0}".format(frappe.db.escape(warehouse)) if warehouse else NOTHING


# Frappe "Desk User" roliga User bo'yicha "Select" beradi — u bilan User ro'yxati ham ochiladi va sotuvchi
# boshqa do'konlar a'zolarini, adminlarni ko'rardi. Do'kon a'zosi faqat o'z do'koni a'zolarini ko'radi
# (menejer tanlash uchun shu yetarli), a'zo bo'lmagan (admin emas) — faqat o'zini.
def user_query(user=None):
	user = user or frappe.session.user
	if is_admin(user):
		return ""
	shop = get_user_shop(user)
	if not shop:
		return "`tabUser`.name = {0}".format(frappe.db.escape(user))
	return "`tabUser`.name in (select m.user from `tabShop Member` m where m.parenttype = 'Shop' and m.parent = {0})".format(
		frappe.db.escape(shop)
	)


def user_has_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	if is_admin(user) or doc.name == user:
		return True
	shop = get_user_shop(user)
	return bool(shop) and bool(frappe.db.exists("Shop Member", {"parenttype": "Shop", "parent": shop, "user": doc.name}))


def is_supervisor(user=None):
	"""Faqat sotuv nazoratchisi (do'kon egasi/xodimi yoki admin emas) — Desk'da Sotuv nazorati sahifasi."""
	roles = set(frappe.get_roles(user or frappe.session.user))
	return SUPERVISOR_ROLE in roles and not roles & {SELLER_ROLE, *ADMIN_ROLES}


def require_roles(*roles):
	"""Whitelisted funksiya boshida: foydalanuvchida shu rollardan biri bo'lsin (admin har doim o'tadi)."""
	if is_admin():
		return
	if not set(roles) & set(frappe.get_roles()):
		frappe.throw(_("Bu bo'lim sizning rolingiz uchun emas"), frappe.PermissionError)


# ---------------- Tovar (Item) va narx: `shop` ni server qo'yadi ----------------


def set_shop(doc, method=None):
	"""Item / Item Price: do'kon bo'sh bo'lsa — tovardan, bo'lmasa asosiy do'kon (xato bermaydi: ERPNext tovarlari ham bor)."""
	if doc.get("shop"):
		return
	if doc.doctype == "Item Price":
		doc.shop = frappe.db.get_value("Item", doc.item_code, "shop")
	if not doc.get("shop"):
		doc.shop = default_shop()


def item_before_insert(doc, method=None):
	set_shop(doc)
	if not doc.shop:
		return
	# Item nomi butun saytda unikal: kodni do'kon slug'i bilan boshlaymiz,
	# shunda ikki do'kon bir xil "futbolka-01" kiritsa ham to'qnashmaydi.
	set_shop_warehouse(doc)
	prefix = f"{doc.shop}-"
	if not doc.item_code:
		# Kod nomdan yasaladi: "Kuzgi kurtka" -> nafis-tekstil-kuzgi-kurtka (band bo'lsa -2, -3 ...)
		doc.item_code = _unique_code(prefix + _slug(doc.item_name)) if _slug(doc.item_name) else make_autoname(f"{prefix}.#####")
	elif not doc.item_code.startswith(prefix):
		doc.item_code = prefix + doc.item_code


def _slug(text):
	text = (text or "").lower()
	for a, b in (("o‘", "o"), ("g‘", "g"), ("o'", "o"), ("g'", "g"), ("ʻ", ""), ("‘", ""), ("'", "")):
		text = text.replace(a, b)
	return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60]


def _unique_code(code):
	candidate, n = code, 1
	while frappe.db.exists("Item", candidate):
		n += 1
		candidate = f"{code}-{n}"
	return candidate


def set_shop_warehouse(doc):
	"""Tovar qoldig'i (opening_stock) do'konning o'z omboriga yozilsin."""
	warehouse, company = frappe.db.get_value("Shop", doc.shop, "warehouse"), None
	if warehouse:
		company = frappe.db.get_value("Warehouse", warehouse, "company")
	if not company:
		return
	doc.set("item_defaults", [d for d in doc.get("item_defaults") or [] if d.company != company])
	doc.append("item_defaults", {"company": company, "default_warehouse": warehouse})
	if doc.opening_stock and doc.valuation_rate is None:
		doc.valuation_rate = 0
