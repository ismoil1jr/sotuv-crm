"""Sotuv CRM: «Oladi» kelishuvi (tovar, soni, manzil murojaatga yoziladi), Sotuv paneli, Sotuv nazorati va ruxsatlar.
Mavjud do'kon a'zolari bilan ishlaydi (bo'lmasa — o'tkazib yuboriladi); hamma o'zgarish tearDown'da qaytariladi."""

import frappe
from frappe.tests import UnitTestCase

from sotuv_crm import permissions
from sotuv_crm.sotuv import murojaat as m
from sotuv_crm.sotuv import nazorat

PHONE = "998901110022"
KANAL = "Qo‘ng‘iroq"


def _member(role):
	return frappe.db.get_value("Shop Member", {"parenttype": "Shop", "role": role}, ["user", "parent"], as_dict=True)


class TestOladiKelishuv(UnitTestCase):
	def setUp(self):
		self.member = _member("Sotuv menejer")
		if not self.member:
			self.skipTest("Sotuv menejeri yo'q")
		self.shop = self.member.parent
		frappe.db.delete("Murojaat", {"normal_telefon": PHONE})
		frappe.set_user(self.member.user)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _lead(self, **data):
		name, _dup = m.save_lead(self.shop, {"telefon": "+998 90 111 00 22", "ism": "Test", **data})
		return name

	def _item(self):
		item = frappe.db.get_value("Item", {"shop": self.shop, "disabled": 0, "variant_of": ["is", "not set"]}, ["name", "item_name"],
			as_dict=True)
		if not item:
			self.skipTest("Do'konda tovar yo'q")
		return item

	def test_oladi_saves_deal_on_lead(self):
		item = self._item()
		name = self._lead()
		r = m.save_lead_result(name, KANAL, "Oladi", izoh="Ertaga olib keladi", tovar=item.name, soni=3,
			manzil="Toshkent, Chilonzor 5-kvartal")
		doc = frappe.get_doc("Murojaat", name)
		self.assertEqual((doc.holat, doc.tovar, doc.soni), ("Oladi", item.name, 3))
		self.assertEqual(doc.manzil, "Toshkent, Chilonzor 5-kvartal")
		self.assertIn("Ertaga olib keladi", doc.izoh)
		self.assertIsNone(doc.buyurtma)  # buyurtma yaratilmaydi
		log = frappe.db.get_value("Menejer Xulosasi", r["name"], ["natija", "izoh", "murojaat"], as_dict=True)
		self.assertEqual((log.natija, log.murojaat), ("Oladi", name))
		self.assertIn("× 3", log.izoh)
		self.assertIn("Chilonzor", log.izoh)

	def test_oladi_keeps_customer_comment(self):
		name = self._lead(izoh="Narxi qancha?")
		m.save_lead_result(name, KANAL, "Oladi", izoh="2 dona oladi")
		izoh = frappe.db.get_value("Murojaat", name, "izoh")
		self.assertTrue(izoh.startswith("Narxi qancha?"))
		self.assertIn("2 dona oladi", izoh)
		self.assertEqual(frappe.db.get_value("Murojaat", name, "soni"), 1)  # soni berilmasa — 1

	def test_oladi_rejects_bad_qty_and_foreign_item(self):
		name = self._lead()
		with self.assertRaises(frappe.ValidationError):
			m.save_lead_result(name, KANAL, "Oladi", soni=0)
		with self.assertRaises(frappe.ValidationError):
			m.save_lead_result(name, KANAL, "Oladi", tovar="bunday-tovar-yoq-xyz")

	def test_other_results_do_not_touch_deal(self):
		name = self._lead()
		m.save_lead_result(name, KANAL, "Keyinroq", izoh="Keyin qo'ng'iroq qiling", manzil="X", soni=5)
		doc = frappe.get_doc("Murojaat", name)
		self.assertEqual(doc.holat, "Keyinroq")
		self.assertFalse(doc.manzil)
		self.assertFalse(doc.soni)

	def test_get_leads_and_card(self):
		name = self._lead()
		data = m.get_leads(view="hammasi")
		self.assertNotIn("need_shop", data)
		self.assertEqual(data["shop"], self.shop)
		self.assertIn(name, [r.name for r in data["rows"]])
		self.assertNotIn("order_new", data)
		card = m.get_lead(name)
		self.assertEqual(card["name"], name)
		self.assertIn("deal_address", card)
		self.assertNotIn("orders", card)

	def test_lead_of_other_shop_is_forbidden(self):
		other = frappe.db.get_value("Shop", {"name": ["!=", self.shop]})
		if not other:
			self.skipTest("Boshqa do'kon yo'q")
		frappe.set_user("Administrator")
		name, _dup = m.save_lead(other, {"telefon": "+998 90 111 00 22", "ism": "Begona"})
		frappe.set_user(self.member.user)
		with self.assertRaises(frappe.PermissionError):
			m.get_lead(name)


class TestNazorat(UnitTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_dashboard_counts_oladi_as_sale(self):
		shop = frappe.db.get_value("Shop", {}, "name")
		item = frappe.db.get_value("Item", {"shop": shop, "disabled": 0, "variant_of": ["is", "not set"]})
		before = nazorat.get_dashboard(shop=shop)["summary"]
		name, _dup = m.save_lead(shop, {"telefon": "+998 90 111 00 22", "ism": "Test"})
		frappe.db.set_value("Murojaat", name, {"holat": "Oladi", "soni": 2, "tovar": item, "manzil": "Toshkent"},
			update_modified=False)
		d = nazorat.get_dashboard(shop=shop)
		s = d["summary"]
		self.assertEqual(s["agreed"], before["agreed"] + 1)
		self.assertEqual(s["with_address"], before["with_address"] + 1)
		self.assertIn(name, [r["lead"] for r in d["bought"]["rows"]])
		self.assertNotIn("site_orders", d["waiting"])
		if item:
			from sotuv_crm.catalog import _get_prices

			price = _get_prices([item]).get(item) or 0
			self.assertAlmostEqual(s["revenue"] - before["revenue"], price * 2)

	def test_supervisor_sees_own_shop_only(self):
		member = _member("Nazoratchi")
		if not member:
			self.skipTest("Nazoratchi yo'q")
		frappe.set_user(member.user)
		d = nazorat.get_dashboard(shop=frappe.db.get_value("Shop", {"name": ["!=", member.parent]}))
		self.assertEqual(d["shop"], member.parent)
		self.assertFalse(d["is_admin"])

	def test_sales_manager_cannot_open_dashboard(self):
		member = _member("Sotuv menejer")
		if not member:
			self.skipTest("Sotuv menejeri yo'q")
		frappe.set_user(member.user)
		with self.assertRaises(frappe.PermissionError):
			nazorat.get_dashboard()


class TestPermissions(UnitTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def test_shop_query_and_has_permission(self):
		member = _member("Sotuv menejer") or _member("Ega")
		if not member:
			self.skipTest("Do'kon a'zosi yo'q")
		self.assertEqual(permissions.shop_query("Murojaat"), "")  # admin — cheklovsiz
		frappe.set_user(member.user)
		self.assertEqual(permissions.get_user_shop(), member.parent)
		self.assertEqual(permissions.member_shop(), member.parent)
		self.assertFalse(permissions.is_admin())
		cond = permissions.shop_query("Murojaat")
		self.assertIn("`tabMurojaat`.shop", cond)
		self.assertIn(member.parent, cond)
		self.assertTrue(permissions.shop_has_permission(_Doc(shop=member.parent)))
		self.assertFalse(permissions.shop_has_permission(_Doc(shop="boshqa-dokon")))
		self.assertTrue(permissions.shop_has_permission(_Doc(shop="boshqa-dokon", new=True)))  # yangi yozuv — shop o'zi qo'yiladi

	def test_user_without_shop_sees_nothing(self):
		# Do'kon roli bor, lekin hech qaysi do'konga biriktirilmagan foydalanuvchi — hech narsa ko'rmaydi
		from unittest.mock import patch

		with patch.object(permissions, "get_user_shop", return_value=None), patch.object(permissions, "is_admin", return_value=False):
			self.assertEqual(permissions.shop_query("Murojaat", user="kimdir@test.uz"), permissions.NOTHING)
			self.assertFalse(permissions.shop_has_permission(_Doc(shop="x"), user="kimdir@test.uz"))


class _Doc(frappe._dict):
	def __init__(self, shop, new=False):
		super().__init__(shop=shop)
		self._new = new

	def is_new(self):
		return self._new
