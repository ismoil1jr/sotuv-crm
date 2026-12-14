"""Oddiy «Tovar qo'shish» formasi: yashirin majburiy maydonlar o'zi to'ladi, narx AI katalogiga tushadi, sozlash idempotent."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from sotuv_crm.sotuv import ig_ai, tovar_ai, tovar_forma


class TestTovarForma(UnitTestCase):
	def setUp(self):
		self.shop = frappe.db.get_value("Shop", {}, "name")
		if not self.shop:
			self.skipTest("Shop yo'q")
		for p in (patch.object(frappe.db, "commit"), patch.object(tovar_ai, "navbatga_qoy")):
			self.addCleanup(p.stop)
			p.start()

	def tearDown(self):
		frappe.db.rollback()

	def _yarat(self, **kw):
		doc = frappe.get_doc({"doctype": "Item", "item_name": "Sinov kurtka S4", "item_group": "Tovarlar", "standard_rate": 250000, **kw})
		doc.insert(ignore_permissions=True)
		return doc

	def test_faqat_nom_narx_toifa_bilan_saqlanadi(self):
		doc = self._yarat()
		self.assertTrue(doc.item_code)  # nomdan o'zi yasaldi
		self.assertEqual(doc.stock_uom, "Nos")
		self.assertTrue(doc.is_sales_item)
		self.assertFalse(doc.is_stock_item)  # AI uni doim «bor» deb biladi
		self.assertGreaterEqual(doc.mp_tovar_id, 1)
		self.assertTrue(doc.shop)

	def test_toifasiz_ham_saqlanadi(self):
		doc = frappe.get_doc({"doctype": "Item", "item_name": "Sinov toifasiz S4"}).insert(ignore_permissions=True)
		self.assertTrue(doc.item_group)

	def test_katalogda_shu_narx(self):
		doc = self._yarat()
		row = next(r for r in ig_ai.catalog(doc.shop) if r["kod"] == doc.name)
		self.assertEqual(row["narx"], 250000)
		self.assertEqual(row["holat"], "bor")
		self.assertEqual(row["nom"], "Sinov kurtka S4")

	def test_narx_ozgarsa_katalog_ham_ozgaradi(self):
		doc = self._yarat()
		doc.reload()
		doc.standard_rate = 199000
		doc.save(ignore_permissions=True)
		row = next(r for r in ig_ai.catalog(doc.shop) if r["kod"] == doc.name)
		self.assertEqual(row["narx"], 199000)
		self.assertEqual(frappe.db.count("Item Price", {"item_code": doc.name, "selling": 1}), 1)

	def test_item_price_ozgarsa_tovardagi_narx_ham(self):
		doc = self._yarat()
		name = frappe.db.get_value("Item Price", {"item_code": doc.name, "selling": 1})
		ip = frappe.get_doc("Item Price", name)
		ip.price_list_rate = 123000
		ip.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Item", doc.name, "standard_rate"), 123000)

	def test_formada_faqat_kerakli_maydonlar_korinadi(self):
		meta = frappe.get_meta("Item")
		korinadi = [
			f.fieldname for f in meta.fields
			if not f.hidden and f.fieldtype not in ("Section Break", "Column Break", "Tab Break", "HTML")
		]
		self.assertEqual(korinadi[:6], tovar_forma.ASOSIY)
		self.assertEqual(set(korinadi), set(tovar_forma.ASOSIY) | set(tovar_forma.AI_BLOK) - {"ai_sarlavha", "ai_rasm_bolim", "ai_rasm_col", "ai_rasm_tavsif_bolim"})
		# AI bloki turgan bo'lim ochiq va yashirilmagan (aks holda tavsif/afzalliklar ko'rinmay qoladi)
		bolim = meta.get_field("section_break_11")
		self.assertFalse(bolim.hidden)
		self.assertFalse(bolim.collapsible)
		tablar = [f.label for f in meta.fields if f.fieldtype == "Tab Break" and not f.hidden]
		self.assertEqual(tablar, ["Details", "Connections"])

	def test_sozlash_idempotent(self):
		count = lambda: frappe.db.count("Property Setter", {"doc_type": "Item"})  # noqa: E731
		tovar_forma.sozla()
		oldin = count()
		tovar_forma.sozla()
		self.assertEqual(count(), oldin)

	def test_boshqa_doctype_yashirilmagan(self):
		self.assertFalse(frappe.db.exists("Property Setter", {"doc_type": "Item Price", "property": "hidden"}))
		self.assertFalse(frappe.get_meta("Item Price").get_field("price_list_rate").hidden)
