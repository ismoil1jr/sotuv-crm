"""Tovar kartochkasi AI sotuvchi uchun: rasmni Gemini ko'rib tasvirlaydi, tovar kartasi va butun katalog bo'yicha qidiruv,
Instagram post -> tovar bog'lanishi.

* Rasmlar (Item.image + ai_rasm_2..5) o'zgarsa — saqlashda holat «Navbatda» bo'ladi va fonda Gemini rasmlarni ko'rib
  `ai_rasm_tavsifi`ni yozadi (kvota tugasa «Navbatda» qoladi — 15 daqiqalik cron qayta uradi).
* karta(): AI suhbatiga beriladigan to'liq tovar kartasi (nom, narx, holat, toifa, tavsif, afzalliklar, variantlar, rasm tavsifi).
* qidiruv(): AI «katalogdan_qidirish» asbobi — xotiradagi 60 ta emas, butun sotuvdagi katalog (kod, nom, toifa, tavsif so'zlari).
* post_tovari(): Instagram post havolasi (shortcode) -> tovar; Item.ig_postlar saqlanganda tekshiriladi.
"""

import io
import json
import os
import re

import frappe
from frappe import _
from frappe.utils import strip_html

from sotuv_crm.sotuv import stt

RASM_MAYDONLAR = ("image", "ai_rasm_2", "ai_rasm_3", "ai_rasm_4", "ai_rasm_5")
MAX_SIDE = 1024
LOCK_KEY = "tovar_ai:ishlamoqda:{}"
SEARCH_MAX_ROWS = 3000
TAVSIF_MAX = 700
RASM_TAVSIF_MAX = 600

PROMPT = """Sen telefon va Instagram orqali tovar sotadigan tajribali sotuvchining yordamchisisan. Quyidagi rasm(lar)da «{nom}» tovari ko'rsatilgan (bir tovarning turli rasmlari bo'lishi mumkin).

Tovarni telefonda mijozga tushuntiradigan sotuvchi uchun 3–5 gapda o'zbek tilida (lotin yozuvida) tasvirla:
- bu nima (turi), rangi;
- materiali yoki yuzasi (teksturasi) rasmda qanday ko'rinadi;
- uslubi, e'tiborga loyiq tafsilotlari (naqsh, yozuv, jihoz, o'ram);
- kimga mos kelishi mumkin.
Ishonching komil bo'lmagan joyda «ko'rinishidan» so'zini ishlat. Rasmda ko'rinmaydigan brend, narx, o'lcham, tarkib yoki material haqida da'vo o'ylab topma. Rasmdagi yozuvlarni (agar o'qilsa) aynan keltir.

Faqat JSON qaytar: {{"tavsif": "..."}}"""


# ---------- rasm imzosi va navbat ----------


def rasm_urllari(doc):
	"""Tovarning rasm manzillari (asosiy + qo'shimcha), bo'shlari tashlanadi, takrorlari olinadi."""
	get = doc.get if hasattr(doc, "get") else (lambda k: getattr(doc, k, None))
	urls = []
	for field in RASM_MAYDONLAR:
		url = (get(field) or "").strip()
		if url and url not in urls:
			urls.append(url)
	return urls


def rasm_imzosi(urls):
	return "\n".join(urls)


def validate(doc, method=None):
	"""Item.validate: rasmlar to'plami o'zgargan bo'lsa — holat «Navbatda» (fon ishi on_update'da navbatga qo'yiladi)."""
	if doc.get("variant_of"):
		return
	urls = rasm_urllari(doc)
	imzo = rasm_imzosi(urls)
	if imzo == (doc.get("ai_rasm_imzo") or ""):
		return
	doc.ai_rasm_imzo = imzo
	doc.ai_rasm_xato = None
	if urls:
		doc.ai_rasm_holat = "Navbatda"
		doc.flags.ai_rasm_navbat = True
	else:  # barcha rasmlar olib tashlandi — eski tasvir endi noto'g'ri
		doc.ai_rasm_holat = ""
		doc.ai_rasm_tavsifi = None


def on_update(doc, method=None):
	if doc.flags.get("ai_rasm_navbat"):
		doc.flags.ai_rasm_navbat = False
		navbatga_qoy(doc.name)


def navbatga_qoy(item):
	frappe.enqueue("sotuv_crm.sotuv.tovar_ai.tahlil_qil", item_code=item, queue="long", timeout=600,
		job_id=f"tovar_ai::{item}", deduplicate=True, enqueue_after_commit=True)


@frappe.whitelist(methods=["POST"])
def rasmlarni_korsat(item: str):
	"""Item formasidagi «Rasmlarni AI'ga ko'rsatish»: Item'ni tahrirlay oladigan foydalanuvchi qayta ishga tushiradi."""
	doc = frappe.get_doc("Item", item)
	doc.check_permission("write")
	if not rasm_urllari(doc):
		frappe.throw(_("Avval tovarga rasm yuklang"))
	if reasons := _sabablar():
		frappe.throw("<br>".join(reasons), title=_("AI rasmni ko'ra olmaydi"))
	frappe.db.set_value("Item", item, {"ai_rasm_holat": "Navbatda", "ai_rasm_xato": None}, update_modified=False)
	navbatga_qoy(item)
	return {"holat": "Navbatda"}


def navbat(limit=5):
	"""Har 15 daqiqada: «Navbatda» qolgan tovarlar (kvota tugagan, ishchi o'lgan). Kvota pauzasida o'tkazib yuboriladi."""
	if _sabablar(pause=True):
		return 0
	done = 0
	for name in frappe.get_all("Item", filters={"ai_rasm_holat": "Navbatda"}, pluck="name", order_by="modified asc",
	                           limit_page_length=int(limit)):
		result = tahlil_qil(name)
		frappe.db.commit()
		if result.get("pause"):
			break
		done += result.get("holat") == "Tayyor"
	return done


def _sabablar(pause=False):
	from sotuv_crm.ai_qongiroq import tahlil

	return tahlil.sabablar(pause=pause)


# ---------- rasmni Gemini'ga ko'rsatish ----------


def _yoz(item, holat, tavsif=None, xato=None):
	values = {"ai_rasm_holat": holat, "ai_rasm_xato": (xato or "")[:500] or None}
	if tavsif is not None:
		values["ai_rasm_tavsifi"] = tavsif
	frappe.db.set_value("Item", item, values, update_modified=False)
	frappe.db.commit()
	frappe.publish_realtime("tovar_ai_holat", {"name": item, "holat": holat}, user=frappe.session.user)


def _site_file(url):
	"""Faylni diskdan o'qish (File hujjati bo'lmasa): faqat /files/ va /private/files/ — sayt papkasidan tashqariga chiqmaydi."""
	if not url.startswith(("/files/", "/private/files/")):
		return None
	base = os.path.realpath(frappe.get_site_path())
	path = os.path.realpath(frappe.get_site_path(*(("private" if url.startswith("/private/") else "public"),
		*url.lstrip("/").split("/"))))
	if not path.startswith(base + os.sep) or not os.path.isfile(path):
		return None
	with open(path, "rb") as f:
		return f.read()


def _rasm_baytlari(url):
	"""Sayt ichiga yuklangan rasm (ochiq yoki yopiq). Tashqi havola o'qilmaydi (server so'rovi yuborilmaydi)."""
	try:
		return frappe.get_doc("File", {"file_url": url}).get_content()
	except (frappe.DoesNotExistError, OSError):
		return _site_file(url)


def kichraytir(data):
	"""Katta rasm — eng uzun tomoni MAX_SIDE gacha, JPEG (Gemini so'rovi yengil, tez va arzon bo'lsin)."""
	from PIL import Image, ImageOps

	if isinstance(data, str):
		data = data.encode()
	img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
	img.thumbnail((MAX_SIDE, MAX_SIDE))
	if img.mode in ("RGBA", "LA", "P"):
		img = img.convert("RGBA")
		bg = Image.new("RGB", img.size, (255, 255, 255))
		bg.paste(img, mask=img.getchannel("A"))
		img = bg
	elif img.mode != "RGB":
		img = img.convert("RGB")
	out = io.BytesIO()
	img.save(out, "JPEG", quality=85)
	return out.getvalue()


def _parse(data):
	text = stt.response_text(data)
	try:
		out = json.loads(text)
		tavsif = (out.get("tavsif") if isinstance(out, dict) else None) or ""
	except ValueError:
		tavsif = text  # model JSON qaytarmagan — matnning o'zi
	tavsif = str(tavsif).strip()
	if not tavsif:
		raise stt.SttError(_("Gemini bo'sh javob qaytardi"), retry=True)
	return {"tavsif": tavsif}


def tahlil_qil(item_code):
	"""Bitta tovar rasmlarini Gemini'ga ko'rsatib, ai_rasm_tavsifi'ni yozadi. Qaytaradi: {"holat": Tayyor|Xato|Navbatda, ["pause"]}.
	429 — «Navbatda» qoladi (cron qayta uradi); boshqa xato — «Xato» va xabar."""
	from sotuv_crm.ai_qongiroq import tahlil

	row = frappe.db.get_value("Item", item_code, ["item_name", "ai_rasm_imzo", *RASM_MAYDONLAR], as_dict=True)
	if not row:
		return {"holat": "Xato"}
	urls = rasm_urllari(row)
	if not urls:
		_yoz(item_code, "", tavsif="")
		return {"holat": ""}
	if reasons := _sabablar():
		_yoz(item_code, "Xato", xato="; ".join(reasons))
		return {"holat": "Xato"}
	if frappe.cache.get_value(stt.PAUSE_KEY):
		return {"holat": "Navbatda", "pause": True}
	lock = LOCK_KEY.format(item_code)
	if frappe.cache.get_value(lock):
		return {"holat": "Navbatda"}
	frappe.cache.set_value(lock, 1, expires_in_sec=600)
	try:
		files = []
		for url in urls[:5]:
			try:
				data = _rasm_baytlari(url)
				if data:
					files.append(kichraytir(data))
			except Exception:
				continue  # bitta buzuq rasm hammasini to'xtatmasin
		if not files:
			_yoz(item_code, "Xato", xato=_("Rasm fayllari o'qilmadi (rasm shu saytga yuklangan bo'lishi kerak)"))
			return {"holat": "Xato"}
		try:
			result, _model = stt._ask(files, "image/jpeg", prompt=PROMPT.format(nom=row.item_name or item_code),
				parse=_parse, key=tahlil.kalit())
		except stt.SttError as e:
			if e.pause:
				stt.set_pause()
				_yoz(item_code, "Navbatda", xato=str(e))  # keyinroq o'zi qayta uriladi
				return {"holat": "Navbatda", "pause": True}
			_yoz(item_code, "Xato", xato=str(e))
			return {"holat": "Xato"}
		# Ish paytida rasmlar almashtirilgan bo'lsa — bu tavsif eskirgan: «Navbatda» qoladi, cron yangisini oladi
		if (frappe.db.get_value("Item", item_code, "ai_rasm_imzo") or "") != (row.ai_rasm_imzo or ""):
			return {"holat": "Navbatda"}
		_yoz(item_code, "Tayyor", tavsif=result["tavsif"])
		return {"holat": "Tayyor", "tavsif": result["tavsif"]}
	finally:
		frappe.cache.delete_value(lock)


# ---------- tovar kartasi va katalog bo'yicha qidiruv ----------

ITEM_FIELDS = ["name", "item_name", "item_group", "is_stock_item", "has_variants", "mp_tez_kunda", "description",
	"ai_tavsif", "ai_afzalliklar", "ai_variantlar", "ai_rasm_tavsifi"]


def _qirq(text, n):
	text = re.sub(r"[ \t]+", " ", strip_html(text or "")).strip()
	if len(text) <= n:
		return text
	cut = text[:n].rsplit(" ", 1)[0] or text[:n]
	return cut.rstrip(" ,;.:-") + "…"


def _boyit(entry, row, n=TAVSIF_MAX, nr=RASM_TAVSIF_MAX):
	"""Katalog yozuviga AI kartochkasi maydonlari qo'shiladi (uzun matnlar kesiladi)."""
	lines = [_qirq(x, 160) for x in (row.get("ai_afzalliklar") or "").splitlines() if x.strip()][:8]
	entry = dict(entry)
	entry.update(
		tavsif=_qirq(row.get("ai_tavsif") or row.get("description"), n) or None,
		afzalliklar=lines or None,
		variantlar=_qirq(row.get("ai_variantlar"), 200) or None,
		rasm=_qirq(row.get("ai_rasm_tavsifi"), nr) or None,
	)
	return entry


def karta(shop, code):
	"""Bitta tovarning to'liq kartasi (dict) yoki None. Murojaat / Instagram post tovari uchun."""
	from sotuv_crm.sotuv import ig_ai

	row = frappe.db.get_value("Item", code, ITEM_FIELDS, as_dict=True) if code else None
	if not row:
		return None
	return _boyit(ig_ai.entries(shop, [row])[0], row)


def topish(shop, kod):
	"""Aniq tovar kodi bo'yicha kartasi (butun bazadan; variant kodi — asosiy tovar) yoki None. Tovar ID / nom bo'yicha
	taxmin qilinmaydi: natijani_saqlash faqat haqiqiy kodni qabul qiladi."""
	kod = (kod or "").strip()
	row = frappe.db.get_value("Item", {"name": kod, "shop": shop, "disabled": 0}, ["name", "variant_of"], as_dict=True) if kod else None
	return karta(shop, (row.variant_of or row.name) if row else None)


def _tokens(soz):
	from sotuv_crm.ai_qongiroq import manzil

	return [t for t in re.findall(r"\w+", manzil._fold(soz)) if len(t) >= 3 or t.isdigit()]


def _stems(token):
	out = [token]
	if len(token) >= 6:
		out.append(token[:-2])
	if len(token) >= 7:
		out.append(token[:-3])
	return out


def qidir(shop, soz, limit=5):
	"""Butun sotuvdagi katalogdan qidirish: kod, nom, toifa (item_group), tavsif / afzalliklar / variantlar / rasm tavsifi
	so'zlari bo'yicha. Hamma so'z mos kelganlar birinchi, bo'lmasa — so'zlarning yarmi. Eng yaxshi `limit` ta boyitilgan yozuv."""
	from sotuv_crm.ai_qongiroq import manzil
	from sotuv_crm.sotuv import ig_ai

	tokens = _tokens(soz)
	if not tokens:
		return []
	rows = frappe.get_all("Item", filters={"shop": shop, "is_published": 1, "disabled": 0, "variant_of": ["is", "not set"]},
		fields=ITEM_FIELDS, order_by="modified desc", limit_page_length=SEARCH_MAX_ROWS)
	fold = manzil._fold
	full = fold(soz)
	need = max(1, (len(tokens) + 1) // 2)
	scored = []
	for r in rows:
		weights = (
			(6, fold(r.name)), (5, fold(r.item_name)), (3, fold(r.item_group)), (2, fold(r.ai_variantlar)),
			(2, fold(r.ai_afzalliklar)), (1, fold(r.ai_tavsif or strip_html(r.description or ""))), (1, fold(r.ai_rasm_tavsifi)),
		)
		hit = score = 0
		for t in tokens:
			best = max((w for w, text in weights if text and any(s in text for s in _stems(t))), default=0)
			hit += bool(best)
			score += best
		if hit < need:
			continue
		if full and full in (fold(r.name), fold(r.item_name)):
			score += 100
		scored.append((hit == len(tokens), score, r))
	scored.sort(key=lambda x: (not x[0], -x[1]))
	picked = [r for _all, _s, r in scored[: int(limit)]]
	if not picked:
		return []
	by_code = {r.name: r for r in picked}
	return [_boyit(e, by_code[e["kod"]], n=300, nr=300) for e in ig_ai.entries(shop, picked)]


def qidiruv(shop):
	"""AI asboblariga (ai_qongiroq.asboblar.Asboblar) beriladigan funksiya — asboblar.py Frappe'ga bog'liq bo'lmaydi.
	f(soz) — qidiruv; f(kod=...) — aniq kod bo'yicha [karta] yoki []."""

	def f(soz=None, kod=None):
		if kod:
			card = topish(shop, kod)
			return [card] if card else []
		return qidir(shop, soz)

	return f


# ---------- Instagram post -> tovar ----------

_POST_RE = re.compile(r"(?:^|[/.])(?:instagram\.com|instagr\.am)/(?:[A-Za-z0-9_.]+/)?(p|reels?|tv)/([A-Za-z0-9_-]+)", re.I)


def shortcode(url):
	"""Instagram havolasi -> (tur, shortcode) yoki None. /p/<kod>/, /reel/<kod>/, /reels/<kod>/, /tv/<kod>/; so'rov qismi
	(?igsh=...), #, www / m. va akkaunt nomi (/user/p/<kod>) e'tiborga olinmaydi. Kod katta-kichik harfga sezgir."""
	m = _POST_RE.search((url or "").strip().split("?")[0].split("#")[0] + "/")
	if not m:
		return None
	kind = m.group(1).lower()
	return ("reel" if kind.startswith("reel") else kind), m.group(2)


def postlar(text):
	"""Item.ig_postlar matni -> [(tur, kod)] (tartib saqlanadi, takrorlar olinadi); tanilmagan qatorlar — ikkinchi ro'yxatda."""
	ok, bad = [], []
	for line in (text or "").replace(",", "\n").splitlines():
		line = line.strip()
		if not line:
			continue
		sc = shortcode(line)
		if not sc:
			bad.append(line)
		elif sc[1] not in [c for _k, c in ok]:
			ok.append(sc)
	return ok, bad


def _link(kind, code):
	return f"https://www.instagram.com/{kind}/{code}/"


def _owner(shop, code, exclude=None):
	"""Shu kodli postga biriktirilgan boshqa tovar (nomi) yoki None."""
	filters = {"ig_postlar": ["like", f"%{code}%"]}
	if exclude:
		filters["name"] = ["!=", exclude]
	for row in frappe.get_all("Item", filters=filters, fields=["name", "item_name", "ig_postlar"], limit_page_length=50):
		if code in [c for _k, c in postlar(row.ig_postlar)[0]]:
			return row
	return None


def ig_postlar_tekshir(doc, method=None):
	"""Item.validate: havolalar shortcode'ga keltiriladi (bir xil yozuv), bir post ikki tovarga bog'lanmaydi."""
	if doc.get("variant_of") or not (doc.get("ig_postlar") or "").strip():
		return
	ok, bad = postlar(doc.ig_postlar)
	if bad:
		frappe.throw(_("Instagram post havolasi tanilmadi: {0}. Havola instagram.com/p/…, /reel/… yoki /tv/… ko'rinishida bo'lsin")
			.format(frappe.utils.escape_html(bad[0][:120])), title=_("Instagram post havolalari"))
	for _kind, code in ok:
		other = _owner(doc.get("shop"), code, exclude=doc.name)
		if other:
			frappe.throw(_("Instagram post «{0}» boshqa tovarga biriktirilgan: {1} ({2}). Bitta post bitta tovarga tegishli bo'ladi")
				.format(code, frappe.utils.escape_html(other.item_name or other.name), other.name), title=_("Instagram post havolalari"))
	doc.ig_postlar = "\n".join(_link(k, c) for k, c in ok)


def post_tovari(shop, havola):
	"""Izoh yozilgan post (yoki reklama) havolasiga biriktirilgan tovar kodi, bo'lmasa None."""
	sc = shortcode(havola)
	if not sc:
		return None
	row = _owner(shop, sc[1])
	return row.name if row else None
