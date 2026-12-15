"""AI sotuvchi: tovar kartochkasi, rasmni Gemini ko'rishi, katalog qidiruvi, bilimlar sahifasi, Instagram post -> tovar.
Gemini va Graph'ga haqiqiy so'rov yuborilmaydi (hammasi mock)."""

import io
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from sotuv_crm.ai_qongiroq import korsatma
from sotuv_crm.ai_qongiroq.asboblar import Asboblar
from sotuv_crm.sotuv import ig_ai, instagram, stt, tovar_ai
from sotuv_crm.sotuv.doctype.ai_sotuvchi import ai_sotuvchi


def _png(size=(64, 48)):
	from PIL import Image

	out = io.BytesIO()
	Image.new("RGB", size, (200, 30, 30)).save(out, "PNG")
	return out.getvalue()


class _Base(UnitTestCase):
	def setUp(self):
		self.shop = frappe.db.get_value("Shop", {}, "name")
		if not self.shop:
			self.skipTest("Shop yo'q")
		self.n = 0
		# commit'ni o'chiramiz: tearDown rollback dev bazani toza qoldiradi
		for p in (patch.object(frappe.db, "commit"), patch.object(tovar_ai, "navbatga_qoy")):
			self.addCleanup(p.stop)
			p.start()
		self.enqueue = tovar_ai.navbatga_qoy
		frappe.cache.delete_value(stt.PAUSE_KEY)

	def tearDown(self):
		frappe.cache.delete_value(stt.PAUSE_KEY)
		frappe.db.rollback()

	def _item(self, nom=None, **kw):
		self.n += 1
		vals = {"doctype": "Item", "item_code": f"tzz-{frappe.generate_hash(length=6)}-{self.n}", "item_name": nom or f"Sinov tovar {self.n}",
			"item_group": "All Item Groups", "stock_uom": "Nos", "is_stock_item": 0, "shop": self.shop}
		vals.update(kw)
		return frappe.get_doc(vals).insert(ignore_permissions=True)


class TestMaydonlar(UnitTestCase):
	def test_item_has_ai_fields(self):
		meta = frappe.get_meta("Item")
		for name in ("ai_tavsif", "ai_afzalliklar", "ai_variantlar", "ai_rasm_2", "ai_rasm_3", "ai_rasm_4", "ai_rasm_5",
		             "ai_rasm_tavsifi", "ai_rasm_holat", "ai_rasm_xato", "ai_rasm_imzo", "ig_postlar"):
			self.assertTrue(meta.has_field(name), name)
		self.assertEqual(meta.get_field("ai_rasm_2").fieldtype, "Attach Image")
		self.assertEqual(meta.get_field("ai_rasm_tavsifi").read_only, 1)
		self.assertEqual(meta.get_field("ai_rasm_holat").options.split("\n"), ["", "Navbatda", "Tayyor", "Xato"])
		self.assertEqual(meta.get_field("ai_rasm_imzo").hidden, 1)
		# «AI sotuvchi uchun» bo'limi standart `description`dan keyin (Details tabida)
		order = [f.fieldname for f in meta.fields]
		self.assertEqual(order[order.index("description") + 1], "ai_sarlavha")

	def test_ai_sotuvchi_single(self):
		meta = frappe.get_meta("AI Sotuvchi")
		self.assertTrue(meta.issingle)
		for name in ("kompaniya", "yetkazish", "tolov", "qaytarish", "ish_vaqti", "aloqa", "sotuv_uslubi", "savol_javoblar"):
			self.assertTrue(meta.has_field(name), name)
		self.assertEqual(frappe.get_meta("AI Sotuvchi Savol").get_field("javob").fieldtype, "Small Text")

	def test_sidebar_items(self):
		labels = frappe.get_all("Sidebar Item", filters={"parent": "Sotuv"}, pluck="label")
		for label in ("Tovarlar", "Tovar qo‘shish", "AI sotuvchi"):
			self.assertIn(label, labels)


class TestRasmNavbat(_Base):
	def test_new_item_with_image_is_queued_after_save(self):
		with patch.object(tovar_ai, "navbatga_qoy") as q:
			doc = self._item(image="/files/a.png")
		self.assertEqual((doc.ai_rasm_holat, doc.ai_rasm_imzo), ("Navbatda", "/files/a.png"))
		q.assert_called_once_with(doc.name)

	def test_no_change_no_enqueue(self):
		doc = self._item(image="/files/a.png")
		doc.db_set("ai_rasm_holat", "Tayyor")
		doc.reload()
		doc.item_name = doc.item_name + " yangi"
		with patch.object(tovar_ai, "navbatga_qoy") as q:
			doc.save(ignore_permissions=True)
		q.assert_not_called()
		self.assertEqual(doc.ai_rasm_holat, "Tayyor")

	def test_photo_change_requeues_and_extra_photo_counts(self):
		doc = self._item(image="/files/a.png")
		doc.db_set("ai_rasm_holat", "Tayyor")
		doc.reload()
		doc.ai_rasm_2 = "/files/b.png"
		with patch.object(tovar_ai, "navbatga_qoy") as q:
			doc.save(ignore_permissions=True)
		q.assert_called_once_with(doc.name)
		self.assertEqual((doc.ai_rasm_holat, doc.ai_rasm_imzo), ("Navbatda", "/files/a.png\n/files/b.png"))

	def test_removing_all_photos_clears_description(self):
		doc = self._item(image="/files/a.png")
		doc.db_set({"ai_rasm_holat": "Tayyor", "ai_rasm_tavsifi": "qizil quti"})
		doc.reload()
		doc.image = None
		with patch.object(tovar_ai, "navbatga_qoy") as q:
			doc.save(ignore_permissions=True)
		q.assert_not_called()
		self.assertFalse(doc.ai_rasm_tavsifi)
		self.assertFalse(doc.ai_rasm_holat)


class TestRasmTahlil(_Base):
	def _run(self, doc, ask=None, files=None):
		ask = ask or MagicMock(return_value=({"tavsif": "Qizil to'rtburchak quti, ko'rinishidan karton."}, "gemini-x"))
		with patch.object(tovar_ai, "_sabablar", return_value=[]), \
			patch.object(tovar_ai, "_rasm_baytlari", side_effect=files or (lambda url: _png())), \
			patch.object(stt, "_ask", ask), patch.object(frappe, "publish_realtime"):
			res = tovar_ai.tahlil_qil(doc.name)
		return res, ask

	def _vals(self, doc):
		return frappe.db.get_value("Item", doc.name, ["ai_rasm_holat", "ai_rasm_tavsifi", "ai_rasm_xato"], as_dict=True)

	def test_job_writes_description_from_all_photos(self):
		doc = self._item(image="/files/a.png", ai_rasm_2="/files/b.png")
		res, ask = self._run(doc)
		self.assertEqual(res["holat"], "Tayyor")
		v = self._vals(doc)
		self.assertEqual(v.ai_rasm_holat, "Tayyor")
		self.assertIn("karton", v.ai_rasm_tavsifi)
		files, mime = ask.call_args.args
		self.assertEqual((len(files), mime), (2, "image/jpeg"))
		self.assertIn(doc.item_name, ask.call_args.kwargs["prompt"])
		self.assertIn("ko'rinishidan", ask.call_args.kwargs["prompt"])

	def test_quota_429_stays_queued_and_pauses(self):
		doc = self._item(image="/files/a.png")
		ask = MagicMock(side_effect=stt.SttError("Gemini kvotasi tugadi (429)", pause=True))
		with patch.object(stt, "set_pause") as pause:
			res, _ = self._run(doc, ask=ask)
		self.assertEqual(res["holat"], "Navbatda")
		pause.assert_called_once()
		v = self._vals(doc)
		self.assertEqual(v.ai_rasm_holat, "Navbatda")
		self.assertIn("429", v.ai_rasm_xato)

	def test_other_error_marks_xato_with_message(self):
		doc = self._item(image="/files/a.png")
		res, _ = self._run(doc, ask=MagicMock(side_effect=stt.SttError("Gemini xatosi (400): bad", retry=False)))
		self.assertEqual(res["holat"], "Xato")
		v = self._vals(doc)
		self.assertEqual(v.ai_rasm_holat, "Xato")
		self.assertIn("bad", v.ai_rasm_xato)

	def test_unreadable_files_is_xato(self):
		doc = self._item(image="/files/yoq.svg")
		res, ask = self._run(doc, files=lambda url: b"<svg/>")
		self.assertEqual(res["holat"], "Xato")
		ask.assert_not_called()

	def test_missing_key_is_xato(self):
		doc = self._item(image="/files/a.png")
		with patch.object(tovar_ai, "_sabablar", return_value=["Gemini API kalit kiritilmagan"]):
			res = tovar_ai.tahlil_qil(doc.name)
		self.assertEqual(res["holat"], "Xato")
		self.assertIn("kalit", self._vals(doc).ai_rasm_xato)

	def test_photos_changed_during_run_stay_queued(self):
		doc = self._item(image="/files/a.png")

		def ask(*a, **kw):
			frappe.db.set_value("Item", doc.name, "ai_rasm_imzo", "/files/yangi.png")
			return {"tavsif": "eskirgan"}, "m"

		res, _ = self._run(doc, ask=MagicMock(side_effect=ask))
		self.assertEqual(res["holat"], "Navbatda")
		self.assertNotEqual(self._vals(doc).ai_rasm_holat, "Tayyor")

	def test_downscale_big_image_to_jpeg(self):
		from PIL import Image

		small = tovar_ai.kichraytir(_png((3000, 2000)))
		img = Image.open(io.BytesIO(small))
		self.assertEqual(img.format, "JPEG")
		self.assertLessEqual(max(img.size), 1024)

	def test_request_carries_every_image_inline(self):
		resp = MagicMock(status_code=200)
		resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": '{"tavsif": "ok"}'}]}}]}
		with patch("sotuv_crm.telegram_bot.http.post", return_value=resp) as post:
			out = stt._call("gemini-x", [b"1", b"2", b"3"], "image/jpeg", stt.settings(), prompt="p", parse=tovar_ai._parse, key="K")
		self.assertEqual(out, {"tavsif": "ok"})
		parts = post.call_args.kwargs["json"]["contents"][0]["parts"]
		self.assertEqual([("inline_data" in p) for p in parts], [False, True, True, True])

	def test_button_requires_write_and_photos(self):
		doc = self._item()
		with self.assertRaises(frappe.ValidationError):
			tovar_ai.rasmlarni_korsat(doc.name)  # rasm yo'q

	def test_queue_picks_only_queued(self):
		a = self._item(image="/files/a.png")
		b = self._item()
		with patch.object(tovar_ai, "_sabablar", return_value=[]), \
			patch.object(tovar_ai, "tahlil_qil", return_value={"holat": "Tayyor"}) as job:
			tovar_ai.navbat(limit=500)
		called = {c.args[0] for c in job.call_args_list}
		self.assertIn(a.name, called)
		self.assertNotIn(b.name, called)


class TestKatalogQidiruv(_Base):
	def _rows(self, n=70):
		rows = [frappe._dict(name=f"K-{i:03d}", item_name=f"Oddiy tovar {i}", item_group="Boshqa", is_stock_item=1, has_variants=0,
			mp_tez_kunda=0, description=None, ai_tavsif=None, ai_afzalliklar=None, ai_variantlar=None, ai_rasm_tavsifi=None)
			for i in range(n)]
		rows[66].update(item_name="Panda Books to'plami", item_group="Kitoblar", ai_tavsif="Bolalar uchun rangli rasmli ertaklar",
			ai_afzalliklar="Qalin qog'oz\nZararsiz bo'yoq", ai_rasm_tavsifi="Qizil muqovali kitob, ko'rinishidan qattiq")
		return rows

	def _search(self, soz, rows=None):
		def fake_entries(shop, items):
			return [{"kod": r.name, "nom": r.item_name, "toifa": r.item_group, "narx": 1000, "holat": "bor", "havola": None} for r in items]

		with patch("frappe.get_all", return_value=rows or self._rows()), patch.object(ig_ai, "entries", side_effect=fake_entries):
			return tovar_ai.qidir(self.shop, soz)

	def test_finds_item_beyond_first_60_by_name(self):
		self.assertEqual([r["kod"] for r in self._search("panda books")], ["K-066"])

	def test_finds_by_description_word_and_stem(self):
		found = self._search("ertaklar")
		self.assertEqual([r["kod"] for r in found], ["K-066"])
		self.assertIn("ertaklar", found[0]["tavsif"])
		self.assertEqual(found[0]["afzalliklar"], ["Qalin qog'oz", "Zararsiz bo'yoq"])
		self.assertIn("Qizil muqovali", found[0]["rasm"])
		self.assertEqual([r["kod"] for r in self._search("ertakni")], ["K-066"])  # o'zbekcha qo'shimcha

	def test_finds_by_category_code_and_photo_description(self):
		self.assertEqual([r["kod"] for r in self._search("kitoblar")][:1], ["K-066"])
		self.assertEqual([r["kod"] for r in self._search("K-066")], ["K-066"])
		self.assertEqual([r["kod"] for r in self._search("qizil muqova")], ["K-066"])

	def test_limit_five_and_nothing(self):
		self.assertEqual(len(self._search("oddiy tovar")), 5)
		self.assertEqual(self._search("velosiped"), [])

	def test_real_db_search_by_description_word(self):
		doc = self._item("Zilzila ruchkasi", ai_tavsif="Gelli yozuv uchun silliq ishlaydi", item_group="All Item Groups")
		self.assertIn(doc.name, [r["kod"] for r in tovar_ai.qidir(self.shop, "silliq yozuv")])
		card = tovar_ai.karta(self.shop, doc.name)
		self.assertEqual((card["kod"], card["nom"]), (doc.name, "Zilzila ruchkasi"))
		self.assertIn("silliq", card["tavsif"])

	def test_asboblar_search_and_save_searched_code(self):
		class Store:
			def __init__(self):
				self.f = {}

			def set(self, **kw):
				self.f.update(kw)

		finder = tovar_ai.qidiruv(self.shop)
		rows = self._rows()
		store = Store()
		with patch("frappe.get_all", return_value=rows), \
			patch.object(ig_ai, "entries", side_effect=lambda s, items: [{"kod": r.name, "nom": r.item_name, "toifa": r.item_group,
				"narx": 5000, "holat": "bor", "havola": None} for r in items]):
			a = Asboblar(store, [{"kod": "K-000", "nom": "Oddiy tovar 0", "narx": 1, "holat": "bor"}], bugun="2026-12-14", qidiruv=finder)
			res = a.run("katalogdan_qidirish", {"soz": "ertaklar"})
		self.assertEqual(res["topildi"][0]["kod"], "K-066")
		self.assertEqual(res["topildi"][0]["narx"], "5 000 so‘m")
		self.assertIn("ertaklar", res["topildi"][0]["tavsif"])
		out = a.run("natijani_saqlash", {"natija": "Oladi", "tovar_kodi": "K-066", "soni": 2})
		self.assertTrue(out["ok"], out)
		self.assertEqual((store.f["tovar"], store.f["tovar_nomi"]), ("K-066", "Panda Books to'plami"))

	def test_save_unknown_code_still_rejected_and_exact_db_code_accepted(self):
		store = MagicMock()
		doc = self._item("Boshqa tovar")
		a = Asboblar(store, [], bugun="2026-12-14", qidiruv=tovar_ai.qidiruv(self.shop))
		self.assertFalse(a.run("natijani_saqlash", {"natija": "Oladi", "tovar_kodi": "yoq-kod-123"})["ok"])
		self.assertTrue(a.run("natijani_saqlash", {"natija": "Oladi", "tovar_kodi": doc.name})["ok"])  # boshqa so'rovda ham (holatsiz)

	def test_search_failure_falls_back_to_prompt_catalog(self):
		def boom(**kw):
			raise RuntimeError("db")

		a = Asboblar(MagicMock(), [{"kod": "PB-1", "nom": "Panda Books", "narx": 1, "holat": "bor"}], qidiruv=boom)
		self.assertEqual(a.run("katalogdan_qidirish", {"soz": "panda"})["topildi"][0]["kod"], "PB-1")


class TestKartaPrompt(UnitTestCase):
	CARD = {"kod": "PB-1", "nom": "Panda Books", "narx": 189000, "holat": "tugagan", "toifa": "Kitoblar",
		"tavsif": "Bolalar uchun ertaklar. " * 60, "afzalliklar": ["Qalin qog'oz", "Zararsiz bo'yoq"], "variantlar": "A5, A4",
		"rasm": "Qizil muqovali kitob, ko'rinishidan qattiq"}
	CTX = {"shop_name": "Panda", "mijoz_ismi": "Ali", "tovar_nomi": "Panda Books", "bugun": "2026-12-14", "tovar_karta": CARD,
		"katalog": [{"kod": "PB-2", "nom": "Panda 2", "narx": 5, "holat": "bor", "toifa": "Kitoblar"}]}

	def test_card_in_all_phone_instructions(self):
		for fn in (korsatma.live_instructions, korsatma.backend_instructions, korsatma.gemini_instructions):
			text = fn(self.CTX)
			self.assertIn("Mijoz qiziqqan tovar kartasi", text, fn.__name__)
			self.assertIn("Qizil muqovali kitob", text)
			self.assertIn("Zararsiz bo‘yoq".replace("‘", "'"), text)
			self.assertIn("tugagan", text)

	def test_card_truncated_and_catalog_line_has_category(self):
		card = korsatma.karta_matni(self.CARD)
		tavsif = next(x for x in card.splitlines() if x.startswith("- Tavsif"))
		self.assertLessEqual(len(tavsif), 700 + len("- Tavsif: ") + 1)
		self.assertTrue(tavsif.endswith("…"))
		self.assertIn("- PB-2 — Panda 2 — 5 so‘m — bor — Kitoblar", korsatma.gemini_instructions(self.CTX))

	def test_no_card_no_block_and_instructions_mention_card_rules(self):
		text = korsatma.gemini_instructions({**self.CTX, "tovar_karta": None})
		self.assertNotIn("Mijoz qiziqqan tovar kartasi (", text)
		self.assertIn("«tugagan» yoki yo‘q bo‘lsa, mijozni qo‘yib yuborma: shu toifadagi eng yaqin BOR tovarni", text)
		self.assertIn("tovar kelganda xabar berish", text)
		self.assertIn("Rasmda ko‘rinishi", text)

	def test_instagram_prompt_has_card(self):
		prompt = ig_ai.build_prompt("Panda", "", [], "narxi?", "Izoh", karta=self.CARD)
		self.assertIn('"Tovar kartasi":{"kod":"PB-1"', prompt)
		self.assertIn("Qizil muqovali kitob", prompt)
		self.assertNotIn("Tovar kartasi", ig_ai.build_prompt("Panda", "", [], "narxi?", "Izoh").split("Do'kon ma'lumotlari (JSON):")[1])

	def test_hint_match_picks_longest_name(self):
		items = [{"kod": "A", "nom": "Panda"}, {"kod": "B", "nom": "Panda Books"}, {"kod": "C", "nom": "Atom"}]
		self.assertEqual(ig_ai.hint_match(items, "Salom, panda books bormi?")["kod"], "B")
		self.assertIsNone(ig_ai.hint_match(items, "salom"))


class TestKarta(_Base):
	def test_card_of_lead_product_in_context(self):
		from sotuv_crm.ai_qongiroq import ishchi

		doc = self._item("Karta tovari", ai_tavsif="Juda yaxshi tovar", ai_afzalliklar="Birinchi\nIkkinchi", ai_variantlar="S, M")
		ai_doc = frappe._dict(shop=self.shop, murojaat=None, tovar=doc.name, tovar_nomi="Karta tovari", mijoz_ismi="Ali")
		with patch.object(ig_ai, "catalog", return_value=[]):
			ctx = ishchi.kontekst(ai_doc, {})
		self.assertEqual(ctx["tovar_karta"]["kod"], doc.name)
		self.assertEqual(ctx["tovar_karta"]["afzalliklar"], ["Birinchi", "Ikkinchi"])
		self.assertIn("Juda yaxshi tovar", korsatma.gemini_instructions(ctx))

	def test_answer_injects_card_into_prompt(self):
		doc = self._item("Qizil Ruchka", ai_tavsif="Silliq yozadi", ai_rasm_tavsifi="Qizil korpusli ruchka")
		seen = {}
		with patch.object(ig_ai, "_ask", side_effect=lambda p: (seen.setdefault("p", p), '{"javob_kerak": false, "javob": ""}')[1:] + ("m",)):
			ig_ai.answer(self.shop, "qizil ruchka narxi?", "Izoh", post_matni="Qizil Ruchka aksiyada")
		self.assertIn("Tovar kartasi", seen["p"])
		self.assertIn("Qizil korpusli ruchka", seen["p"])
		seen.clear()
		with patch.object(ig_ai, "_ask", side_effect=lambda p: (seen.setdefault("p", p), '{"javob_kerak": false, "javob": ""}')[1:] + ("m",)):
			ig_ai.answer(self.shop, "narxi?", "Izoh", tovar_kodi=doc.name)
		self.assertIn("Silliq yozadi", seen["p"])


class TestBilimlar(UnitTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def _page(self, **kw):
		doc = frappe.get_doc("AI Sotuvchi")
		for f in ("kompaniya", "yetkazish", "tolov", "qaytarish", "ish_vaqti", "aloqa", "sotuv_uslubi"):
			doc.set(f, None)
		doc.set("savol_javoblar", [])
		for k, v in kw.items():
			doc.set(k, v)
		return doc

	def test_compose_compact_text(self):
		doc = self._page(kompaniya="Panda Books — bolalar kitoblari", yetkazish="Toshkent bo'ylab 1 kunda", ish_vaqti="09:00–20:00",
			aloqa="Toshkent, +998 71 200 00 00",
			savol_javoblar=[{"savol": "Kafolat bormi?", "javob": "Ha, 7 kun ichida almashtiramiz"}])
		text = ai_sotuvchi.matn(doc)
		self.assertIn("Kompaniya: Panda Books", text)
		self.assertIn("Yetkazib berish: Toshkent bo'ylab 1 kunda", text)
		self.assertIn("- Savol: Kafolat bormi? Javob: Ha, 7 kun ichida almashtiramiz", text)
		self.assertNotIn("To‘lov:", text)  # bo'sh bo'lim yozilmaydi

	def test_page_wins_and_empty_page_falls_back_to_shop_text(self):
		doc = self._page(kompaniya="Yangi matn")
		doc.save(ignore_permissions=True)
		self.assertEqual(ai_sotuvchi.malumot("S", fallback="Eski matn"), "Kompaniya: Yangi matn")
		doc = self._page()
		doc.save(ignore_permissions=True)
		self.assertEqual(ai_sotuvchi.malumot("S", fallback="  Eski matn "), "Eski matn")
		self.assertEqual(ai_sotuvchi.malumot("S", fallback=""), "")

	def test_phone_ctx_uses_page_text(self):
		from sotuv_crm.ai_qongiroq import ishchi

		self._page(kompaniya="Panda Books", yetkazish="Bepul").save(ignore_permissions=True)
		shop = frappe.db.get_value("Shop", {}, "name")
		with patch.object(ig_ai, "catalog", return_value=[]):
			ctx = ishchi.kontekst(frappe._dict(shop=shop, murojaat=None, tovar=None, tovar_nomi=None, mijoz_ismi="Ali"), {})
		self.assertIn("Yetkazib berish: Bepul", ctx["malumot"])
		self.assertIn("Yetkazib berish: Bepul", korsatma.gemini_instructions(ctx))

	def test_instagram_prompt_uses_page_text(self):
		self._page(aloqa="+998 71 200 00 00").save(ignore_permissions=True)
		shop = frappe.db.get_value("Shop", {}, "name")
		seen = {}
		with patch.object(ig_ai, "_ask", side_effect=lambda p: (seen.setdefault("p", p) and '{"javob_kerak": false}', "m")):
			ig_ai.answer(shop, "salom", "Izoh")
		self.assertIn("Aloqa (manzil, telefon, sayt): +998 71 200 00 00", seen["p"])


class TestInstagramPost(_Base):
	def test_shortcode_normalisation(self):
		sc = tovar_ai.shortcode
		self.assertEqual(sc("https://www.instagram.com/p/CxYz_12-A/"), ("p", "CxYz_12-A"))
		self.assertEqual(sc("instagram.com/p/CxYz_12-A?igsh=abc&utm=1"), ("p", "CxYz_12-A"))
		self.assertEqual(sc("https://instagram.com/reel/ABC123/?igsh=x#t"), ("reel", "ABC123"))
		self.assertEqual(sc("https://www.instagram.com/reels/ABC123"), ("reel", "ABC123"))
		self.assertEqual(sc("https://m.instagram.com/tv/ZZ99/"), ("tv", "ZZ99"))
		self.assertEqual(sc("https://www.instagram.com/pandabooks/p/ABC123/"), ("p", "ABC123"))
		self.assertIsNone(sc("https://www.instagram.com/pandabooks/"))
		self.assertIsNone(sc("https://example.com/p/ABC123/"))
		self.assertIsNone(sc(""))

	def test_save_normalises_and_matches_post_and_ad_permalink(self):
		doc = self._item("Post tovari", ig_postlar="https://www.instagram.com/reel/AbC_d-1/?igsh=xyz\n\ninstagram.com/p/Qq11/\nhttps://www.instagram.com/p/AbC_d-1/")
		self.assertEqual(doc.ig_postlar, "https://www.instagram.com/reel/AbC_d-1/\nhttps://www.instagram.com/p/Qq11/")
		self.assertEqual(tovar_ai.post_tovari(self.shop, "https://www.instagram.com/p/AbC_d-1/"), doc.name)  # media permalink
		self.assertEqual(tovar_ai.post_tovari(self.shop, "https://www.instagram.com/reel/Qq11/?utm=1"), doc.name)  # reklama
		self.assertIsNone(tovar_ai.post_tovari(self.shop, "https://www.instagram.com/p/abc_d-1/"))  # kod katta-kichik harfga sezgir
		self.assertIsNone(tovar_ai.post_tovari(self.shop, ""))

	def test_duplicate_shortcode_rejected(self):
		a = self._item("Birinchi", ig_postlar="https://www.instagram.com/p/DupCode1/")
		with self.assertRaises(frappe.ValidationError) as cm:
			self._item("Ikkinchi", ig_postlar="https://www.instagram.com/reel/DupCode1/?igsh=1")
		self.assertIn("boshqa tovarga biriktirilgan", str(cm.exception))
		self.assertIn(a.name, str(cm.exception))
		a.save(ignore_permissions=True)  # o'ziga qayta saqlash xato emas

	def test_bad_link_rejected(self):
		with self.assertRaises(frappe.ValidationError) as cm:
			self._item("Xato", ig_postlar="https://example.com/abc")
		self.assertIn("tanilmadi", str(cm.exception))

	def _comment(self, **kw):
		vals = {"doctype": "Instagram Xabar", "shop": self.shop, "turi": "Izoh", "holat": "Yangi",
			"tashqi_id": f"tp-{frappe.generate_hash(length=8)}", "mijoz_id": "c1", "username": "ali", "matn": "nomerim 90 123 45 67"}
		vals.update(kw)
		return frappe.get_doc(vals).insert(ignore_permissions=True)

	def test_comment_on_linked_post_sets_lead_product_over_ai_guess(self):
		item = self._item("Post kitobi", ig_postlar="https://www.instagram.com/p/LinkedPost1/")
		doc = self._comment(media_havola="https://www.instagram.com/p/LinkedPost1/", post_matni="Yangi kitob")
		ai = {"javob_kerak": True, "javob": "Assalomu alaykum!", "til": "uz", "telefon": "998901234567", "ism": None,
			"tovar_kodi": "BOSHQA-KOD", "model": "m"}
		with patch.object(instagram, "_shop", return_value="Sinov"), \
			patch.object(instagram.ig_ai, "answer", return_value=ai) as answer, \
			patch.object(instagram, "save_lead", return_value=("MUR-1", False)) as sl:
			instagram.process(doc.name)
		self.assertEqual(answer.call_args.kwargs["tovar_kodi"], item.name)
		self.assertEqual(sl.call_args.args[2], item.name)

	def test_unlinked_post_keeps_ai_guess(self):
		doc = self._comment(media_havola="https://www.instagram.com/p/NoSuchPost9/")
		ai = {"javob_kerak": True, "javob": "Assalomu alaykum!", "til": "uz", "telefon": "998901234567", "ism": None,
			"tovar_kodi": "AI-KOD", "model": "m"}
		with patch.object(instagram, "_shop", return_value="Sinov"), \
			patch.object(instagram.ig_ai, "answer", return_value=ai) as answer, \
			patch.object(instagram, "save_lead", return_value=("MUR-1", False)) as sl:
			instagram.process(doc.name)
		self.assertNotIn("tovar_kodi", answer.call_args.kwargs)
		self.assertEqual(sl.call_args.args[2], "AI-KOD")
