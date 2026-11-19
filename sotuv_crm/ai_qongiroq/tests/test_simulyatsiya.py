"""Simulyatsiya: soxta suhbat butun zanjirdan (Jarayon + Asboblar + Yozuvchi) o'tib, natija va manzilni yozadi."""

import shutil
import tempfile
import unittest

from sotuv_crm.ai_qongiroq import simulyatsiya
from sotuv_crm.ai_qongiroq.asboblar import Asboblar
from sotuv_crm.ai_qongiroq.jarayon import Jarayon
from sotuv_crm.ai_qongiroq.yozuv import Yozuvchi

CTX = {"shop_name": "Pandoo", "mijoz_ismi": "Dilnoza", "tovar_nomi": "Panda Books",
       "katalog": [{"kod": "PB-1", "nom": "Panda Books", "narx": 189000, "holat": "bor"}], "bugun": "2026-11-20"}


class Clock:
	t = 0.0

	def __call__(self):
		return self.t


class Store:
	def __init__(self):
		self.fields, self.events = {}, []

	def set(self, **f):
		self.fields.update(f)

	def publish(self, e, d):
		self.events.append(e)

	def listening(self):
		return True

	def stop_requested(self):
		return False

	def now(self):
		return "2026-11-20 10:00:00"


class TestSimulyatsiya(unittest.TestCase):
	def run_sim(self, ctx):
		d = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, d, True)
		clock, store = Clock(), Store()
		conn = simulyatsiya.SimConn()
		asboblar = Asboblar(store, ctx.get("katalog"), bugun="2026-11-20")
		j = Jarayon(store, conn, asboblar, Yozuvchi(d), salom="salom", maks_soniya=600, clock=clock)

		def wait(seconds):
			clock.t += seconds

		simulyatsiya.yurgiz(j, simulyatsiya.Ssenariy(ctx), conn, wait=wait)
		path = j.finish(f"{d}/r.wav")
		return store, conn, j, path

	def test_full_dialog_buys_with_confirmed_address(self):
		store, conn, j, path = self.run_sim(CTX)
		f = store.fields
		self.assertTrue(j.done)
		self.assertEqual(conn.hangups, 1)
		self.assertEqual((f["holat"], f["natija"], f["tovar"], f["soni"]), ("Gaplashmoqda", "Oladi", "PB-1", 2))
		self.assertEqual(f["manzil_tasdiqlandi"], 1)
		self.assertEqual(f["toliq_manzil"], "Toshkent shahri, Chilonzor tumani, Bunyodkor mahallasi, Qatortol ko‘chasi, "
		                                    "12-uy, 45-xonadon (mo‘ljal: Korzinka supermarketi yonida)")
		self.assertIn("AI: Assalomu alaykum, Dilnoza!", f["transkript"])
		self.assertIn("Mijoz: Ikkita olaman.", f["transkript"])
		self.assertIn("gapiravering. Narxi qancha edi?", f["transkript"])  # ketma-ket gaplar bo'shliq bilan
		self.assertTrue(path)
		self.assertIn("ai_qongiroq_ovoz", store.events)

	def test_without_catalog_no_item_code(self):
		store, _, _, _ = self.run_sim({**CTX, "katalog": []})
		self.assertEqual(store.fields["natija"], "Oladi")
		self.assertIsNone(store.fields["tovar"])


if __name__ == "__main__":
	unittest.main()
