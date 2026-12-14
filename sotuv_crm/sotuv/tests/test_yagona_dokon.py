"""Yagona kompaniya: foydalanuvchi do'kon tanlamaydi — `shop` «Asosiy do'kon»dan o'zi to'ladi va hamma joyda yashirin."""

import frappe
from frappe.tests import UnitTestCase

from sotuv_crm import permissions
from sotuv_crm.permissions import default_shop

ERR = "Asosiy do‘kon"
SHOP_DOCTYPES = ("Murojaat", "Instagram Xabar", "AI Qongiroq", "Menejer Xulosasi", "Telefon Qongiroq")


class TestYagonaDokon(UnitTestCase):
	def setUp(self):
		self.shops = frappe.get_all("Shop", pluck="name", order_by="name asc")
		if len(self.shops) < 2:
			self.skipTest("Kamida 2 ta do'kon kerak")
		self.asosiy = self.shops[-1]
		frappe.db.set_single_value("Sotuv Sozlamalari", "asosiy_dokon", self.asosiy)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _lead(self, **kw):
		return frappe.get_doc({"doctype": "Murojaat", "ism": "Test", "telefon": "+998901119900", **kw}).insert(ignore_permissions=True)

	def test_default_shop_from_setting(self):
		self.assertEqual(default_shop(), self.asosiy)

	def test_default_shop_single_shop_fallback(self):
		frappe.db.set_single_value("Sotuv Sozlamalari", "asosiy_dokon", None)
		original = frappe.get_all
		frappe.get_all = lambda doctype, *a, **kw: [self.shops[0]] if doctype == "Shop" else original(doctype, *a, **kw)
		try:
			self.assertEqual(default_shop(), self.shops[0])
		finally:
			frappe.get_all = original

	def test_default_shop_none_when_ambiguous(self):
		frappe.db.set_single_value("Sotuv Sozlamalari", "asosiy_dokon", None)
		self.assertIsNone(default_shop())

	def test_lead_gets_default_shop(self):
		self.assertEqual(self._lead().shop, self.asosiy)

	def test_lead_keeps_explicit_shop(self):
		self.assertEqual(self._lead(shop=self.shops[0]).shop, self.shops[0])

	def test_error_without_default(self):
		frappe.db.set_single_value("Sotuv Sozlamalari", "asosiy_dokon", None)
		with self.assertRaises(frappe.ValidationError) as cm:
			self._lead()
		self.assertIn(ERR, str(cm.exception))

	def test_instagram_message_gets_default_shop(self):
		doc = frappe.get_doc({"doctype": "Instagram Xabar", "turi": "Izoh", "holat": "Yangi",
			"tashqi_id": "ys-" + frappe.generate_hash(length=8), "mijoz_id": "c1", "username": "ali", "matn": "narxi?"}).insert(ignore_permissions=True)
		self.assertEqual(doc.shop, self.asosiy)

	def test_instagram_lead_gets_default_shop(self):
		from sotuv_crm.sotuv import instagram
		msg = frappe.get_doc({"doctype": "Instagram Xabar", "turi": "Izoh", "holat": "Yangi",
			"tashqi_id": "ys-" + frappe.generate_hash(length=8), "mijoz_id": "c2", "username": "vali", "matn": "+998901119911"}).insert(ignore_permissions=True)
		instagram._lead(msg, {"telefon": "+998901119911", "ism": "Vali"})
		msg.reload()
		self.assertTrue(msg.murojaat)
		self.assertEqual(frappe.db.get_value("Murojaat", msg.murojaat, "shop"), self.asosiy)

	def test_save_lead_without_shop_uses_default(self):
		from sotuv_crm.sotuv.murojaat import save_lead
		name, _dup = save_lead(None, {"telefon": "+998901119933", "ism": "Meta"})
		self.assertEqual(frappe.db.get_value("Murojaat", name, "shop"), self.asosiy)

	def test_ai_call_queue_item_gets_default_shop(self):
		doc = frappe.get_doc({"doctype": "AI Qongiroq", "holat": "Navbatda", "mijoz_ismi": "A", "telefon": "+998901119922"}).insert(ignore_permissions=True)
		self.assertEqual(doc.shop, self.asosiy)

	def test_telefon_qongiroq_shop_hidden(self):
		meta = frappe.get_meta("Telefon Qongiroq")
		self.assertTrue(meta.get_field("shop").hidden)

	def test_shop_fields_hidden_in_meta(self):
		for dt in SHOP_DOCTYPES + ("Item",):
			f = frappe.get_meta(dt).get_field("shop")
			self.assertTrue(f.hidden, dt)
			self.assertFalse(f.reqd, dt)
			self.assertFalse(f.in_list_view, dt)
			self.assertFalse(f.in_standard_filter, dt)

	def test_leads_visible_regardless_of_shop(self):
		lead = self._lead(shop=self.shops[0])
		self.assertEqual(permissions.murojaat_query(), "")
		user = frappe.db.get_value("Shop Member", {"parenttype": "Shop", "role": "Sotuv menejer"}, "user")
		if user:
			self.assertEqual(permissions.murojaat_query(user), "")
			self.assertTrue(permissions.shop_has_permission(lead, user=user))
