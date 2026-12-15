"""Instagram (lead-forma) murojaatlari: reklama formasini to'ldirgan mijoz saytga "Murojaat" bo'lib tushadi,
do'konning sotuv menejeri Sotuv panelidagi "Murojaatlar" bo'limida qo'ng'iroq qiladi va natija yozadi.

Qabul: POST /api/method/sotuv_crm.sotuv.murojaat.qabul?tovar=<tovar kodi>, sarlavha "X-Murojaat-Kalit: <do'kon kaliti>"
* kalit — do'konning "Murojaat API kaliti" (Shop.murojaat_kaliti): murojaat qaysi do'konga tushishini shu belgilaydi.
  Sarlavhada yuboriladi (havolada ?kalit=... ham ishlaydi, lekin havola server logiga tushadi);
* tovar — reklama qaysi kitob (tovar) bo'yicha: har bir tovarning o'z havolasi (tovar formasidagi «SMM havolasi»);
* tana — JSON: {"ism", "familiya", "telefon", "tovar"} (SAMPLE). Faqat telefon majburiy; tovar havolada bo'lsa
  tanada shart emas. Inglizcha nomlar (first_name, last_name, full_name, phone), qo'shimcha shahar/izoh/kampaniya
  va Meta lead-formasi ko'rinishi ({"field_data": [{"name", "values"}]}) ham tushuniladi.
SMM vositasi (Make, Zapier va h.k.) formani shu manzilga yuboradi. Bir xil lead qayta kelsa — yangisi yaratilmaydi.
Google Sheets: Meta Instant Form'ni jadvalga o'zi yozadi, jadvaldagi Apps Script (sotuv/google_sheets.gs, do'kon formasidagi
«Google Sheets» oynasi — sheets_setup) har daqiqada yangi qatorlarni shu yerga yuboradi. Tovar tovar_id ustunidan, bo'lmasa
varaq/forma nomidagi «Tovar ID»dan (Item.mp_tovar_id: 1, 2, 3…) yoki tovar nomidan aniqlanadi (_hint_item).
Javobda nima yozilgani qaytadi (ism, familiya, telefon, tovar) — SMM'chi tovar to'g'ri ulanganini shundan ko'radi.

Qo'ng'iroq yozuvi murojaatga RAQAM bo'yicha bog'lanadi (telefoniya.ingest_call). Menejer «Oladi» desa — mijoz bilan
kelishilgan narsa (tovar, soni, yetkazish manzili, izoh) murojaatning o'ziga yoziladi (buyurtma yaratilmaydi).
"Buyurtma berdi" holati va `buyurtma` maydoni — eski (marketplace) ma'lumot uchun qoldirilgan.
"""

import json
import re
import secrets
from urllib.parse import quote

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, get_url, getdate, now_datetime, today

from sotuv_crm.permissions import COURIER_MEMBERS, PACKER_MEMBERS, require_default_shop
from sotuv_crm.sotuv.telefoniya import link_unknown_calls, normalize_phone, pretty_phone

RESULTS = ("Oladi", "Olmaydi", "Javob bermadi", "Keyinroq")
CHANNELS = ("Qo‘ng‘iroq", "SMS")
# Formadagi maydon nomlari har xil bo'ladi (Meta, Make, Zapier, o'zbekcha) — birinchi to'ldirilgani olinadi
KEYS = {
	"ism": ("ism", "first_name", "firstname", "name_first", "имя"),
	"familiya": ("familiya", "last_name", "lastname", "surname", "фамилия"),
	"to'liq": ("full_name", "fullname", "name", "ism_familiya", "fio", "фио"),
	"telefon": ("telefon", "phone", "phone_number", "phonenumber", "tel", "mobile", "номер_телефона", "телефон"),
	"izoh": ("izoh", "comment", "comments", "message", "note", "savol", "комментарий"),
	"shahar": ("shahar", "city", "viloyat", "region", "tuman", "город", "manzil"),
	"tovar": ("tovar", "tovar_id", "kitob", "product", "product_id", "book", "item", "item_code"),
	"kampaniya": ("kampaniya", "campaign", "campaign_name", "utm_campaign", "ad_name", "adset_name"),
	"forma": ("forma", "form", "form_name", "form_id"),
	"manba": ("manba", "source", "platform"),
	"lead_id": ("lead_id", "leadgen_id", "id"),
}
SOURCES = {"instagram": "Instagram", "ig": "Instagram", "facebook": "Facebook", "fb": "Facebook", "telegram": "Telegram", "sayt": "Sayt", "site": "Sayt"}
# SMM'chiga ko'rsatiladigan namuna (GET tekshiruv javobi; tovar formasidagi «SMM havolasi» oynasida ham shu)
SAMPLE = {"ism": "Ali", "familiya": "Valiyev", "telefon": "+998901234567"}


# ---------------- Do'kon kaliti ----------------


def ensure_key(shop):
	"""Do'konga murojaat kaliti (yo'q bo'lsa — yaratiladi). Shop.after_insert va bir martalik patch chaqiradi."""
	key = frappe.db.get_value("Shop", shop, "murojaat_kaliti")
	if not key:
		key = secrets.token_urlsafe(18)
		frappe.db.set_value("Shop", shop, "murojaat_kaliti", key, update_modified=False)
	return key


def _shop_by_key(key):
	key = (key or "").strip()
	return key and len(key) >= 16 and frappe.db.get_value("Shop", {"murojaat_kaliti": key}, "name")


@frappe.whitelist()
def smm_link(item: str | None = None, shop: str | None = None):
	"""Do'kon egasi / admin uchun: Make (Instagram lead-formasi) sozlamalari — manzil (tovar bo'yicha) va kalit.
	Kalit havolada emas, X-Murojaat-Kalit sarlavhasida yuboriladi: nginx sarlavhalarni logga yozmaydi, havolani esa yozadi.
	Sotuv menejeri va kuryerga — yo'q."""
	shop, item = _smm_scope(item, shop)
	url = f"{get_url()}/api/method/sotuv_crm.sotuv.murojaat.qabul"
	if item:
		url += f"?tovar={quote(item)}"
	return {"url": url, "header": "X-Murojaat-Kalit", "kalit": ensure_key(shop), "shop": shop, "item": item,
	        "item_name": item and frappe.db.get_value("Item", item, "item_name")}


@frappe.whitelist(methods=["POST"])
def reset_smm_key(item: str | None = None, shop: str | None = None):
	"""Kalit begona qo'lga o'tgan bo'lsa: yangisi yaratiladi, eskisi darhol ishlamay qoladi (Make'dagi sarlavhani yangilash kerak)."""
	shop, item = _smm_scope(item, shop)
	frappe.db.set_value("Shop", shop, "murojaat_kaliti", secrets.token_urlsafe(18), update_modified=False)
	return smm_link(item=item, shop=shop)


def _smm_scope(item, shop):
	from sotuv_crm.permissions import get_user_shop, is_admin

	if item:
		shop = frappe.db.get_value("Item", item, "shop")
		item = frappe.db.get_value("Item", item, "variant_of") or item
	own = get_user_shop()
	allowed = is_admin() or (own == shop and "Shop Seller" in frappe.get_roles())
	if not shop or not allowed:
		frappe.throw(_("SMM havolasini faqat do'kon egasi yoki admin ko'radi"), frappe.PermissionError)
	return shop, item


# ---------------- Qabul (reklama formasi) ----------------


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=120, seconds=60)
def qabul(**kwargs):
	"""Lead-formadan bitta murojaat (POST). Qaytaradi: {"status": "ok", "name", "duplicate", "ism", "familiya",
	"telefon", "tovar", "tovar_nomi"} (+ "ogohlantirish", agar yuborilgan tovar do'konda topilmasa).
	Kalit noto'g'ri bo'lsa — 403, telefon yo'q bo'lsa — 417 (SMM vositasi xatoni ko'radi va qayta yubormaydi).
	GET — faqat tekshirish: havolani brauzerda ochsa, qaysi do'kon va qaysi tovarga ulangani ko'rinadi."""
	data = _payload()
	# JSON tanali so'rovda Frappe havoladagi ?kalit=...&tovar=... ni form_dict'ga qo'shmaydi — _payload ularni o'zi oladi
	# "X-Murojaat-Kaliti" — SMM vositalari ko'p shunday yozadi (Make AI ham), xato deb tashlamaymiz
	shop = _shop_by_key(
		data.pop("kalit", None)
		or frappe.get_request_header("X-Murojaat-Kalit")
		or frappe.get_request_header("X-Murojaat-Kaliti")
	)
	if not shop:
		raise frappe.PermissionError(_("Murojaat kaliti noto'g'ri"))
	if frappe.request and frappe.request.method == "GET":
		return _link_check(shop, _pick(data, "tovar"))
	asked = _pick(data, "tovar") or _hint_item(shop, data)
	name, duplicate = save_lead(shop, data, asked)
	return _answer(name, duplicate, asked)


def save_lead(shop, data, asked=None):
	"""Bitta murojaat: data — tekis lug'at (kalitlar kichik harfda, KEYS bo'yicha o'qiladi), asked — tovar kodi yoki nomi.
	SMM havolasi (qabul) va Meta lead webhook'i (sotuv/meta.py) shu yerdan yozadi. Qaytaradi: (nomi, dublikatmi)."""
	# Meta jadvalga/CSV'ga "p:+998901234567" va "l:1234567890" ko'rinishida yozadi
	shop = shop or require_default_shop()
	phone = re.sub(r"^p:\s*", "", _pick(data, "telefon"))
	normal = normalize_phone(phone)
	if not normal or len(normal) < 9:
		frappe.throw(_("Telefon raqami yo'q yoki noto'g'ri"))

	lead_id = re.sub(r"^l:", "", _pick(data, "lead_id"))[:140]
	tovar, tovar_nomi = _item(shop, asked)
	# Qayta yuborilgan lead (SMM vositasi takrorlasa) yoki 10 daqiqa ichida aynan o'sha mijoz + tovar — dublikat
	dup = (lead_id and frappe.db.get_value("Murojaat", {"shop": shop, "tashqi_id": lead_id})) or frappe.db.get_value(
		"Murojaat",
		{"shop": shop, "normal_telefon": normal, "tovar": tovar or ["is", "not set"],
		 "creation": [">", add_to_date(now_datetime(), minutes=-10)]},
	)
	if dup:
		return dup, True
	# Shu raqamning ochiq murojaati bor (o'sha tovar yoki tovarsiz) — takror yozuv emas: mijoz yana qiziqdi,
	# menejer uni «Bugun qayta qo'ng'iroq»da ko'radi. «Olmaydi» / «Buyurtma berdi» bo'lsa — yangi murojaat ochiladi
	same = _open_lead(shop, normal, tovar)
	if same:
		_repeat(same, tovar, tovar_nomi, lead_id)
		return same, True

	ism, familiya = _pick(data, "ism"), _pick(data, "familiya")
	full = _pick(data, "to'liq")
	if full and not (ism or familiya):
		ism, _sep, familiya = full.partition(" ")
	source = SOURCES.get(_pick(data, "manba").lower(), "Instagram")
	doc = frappe.get_doc(
		{
			"doctype": "Murojaat",
			"shop": shop,
			"ism": ism[:140] or None,
			"familiya": familiya.strip()[:140] or None,
			"mijoz_ismi": (" ".join(x for x in (ism, familiya.strip()) if x) or full or pretty_phone(phone))[:140],
			"telefon": pretty_phone(phone)[:40],
			"normal_telefon": normal,
			"izoh": _pick(data, "izoh")[:2000] or None,
			"shahar": _pick(data, "shahar")[:140] or None,
			"tovar": tovar,
			"tovar_nomi": tovar_nomi,
			"manba": source,
			"kampaniya": _pick(data, "kampaniya")[:140] or None,
			"forma": _pick(data, "forma")[:140] or None,
			"tashqi_id": lead_id or None,
			"holat": "Yangi",
			"xom": json.dumps(data, ensure_ascii=False, default=str)[:5000],
		}
	)
	doc.insert(ignore_permissions=True)
	link_unknown_calls(shop, normal, murojaat=doc.name, mijoz_ismi=doc.mijoz_ismi)
	_notify(doc)
	return doc.name, False


OPEN = ("Yangi", "Oladi", "Keyinroq", "Javob bermadi")


def _same_item(a, b):
	"""Ikki murojaat bitta qiziqishmi: tovar bir xil yoki ulardan birida tovar yo'q."""
	return not a or not b or a == b


def _open_lead(shop, normal, tovar, exclude=None):
	"""Shu raqamning hali yakunlanmagan eng yangi murojaati (o'sha tovar yoki tovarsiz)."""
	filters = {"shop": shop, "normal_telefon": normal, "holat": ["in", OPEN]}
	if exclude:
		filters["name"] = ["!=", exclude]
	for r in frappe.get_all("Murojaat", filters=filters, fields=["name", "tovar"], order_by="creation desc"):
		if _same_item(tovar, r.tovar):
			return r.name
	return None


def _first_time(name, lead_id):
	"""Shu kelgan lid (yoki ID'siz bo'lsa — shu kuni) birinchi marta ko'rilyaptimi. Meta har 10 daqiqada oxirgi 2 kunlik
	lidlarni qayta yuboradi — menejer qo'ygan sana har safar bugunga qaytmasin."""
	key = f"mp_lead_seen:{name}:{lead_id or today()}"
	if frappe.cache.get_value(key):
		return False
	frappe.cache.set_value(key, 1, expires_in_sec=3 * 86400)
	return True


def _repeat(name, tovar, tovar_nomi, lead_id):
	"""Ochiq murojaati bor mijoz yana yozdi: qayta qo'ng'iroq sanasi bugunga (shu lid uchun bir marta),
	bo'sh tovar / tashqi ID to'ldiriladi."""
	row = frappe.db.get_value("Murojaat", name, ["holat", "keyingi_qongiroq", "tovar", "tashqi_id"], as_dict=True)
	values = {}
	if (row.holat != "Yangi" and (not row.keyingi_qongiroq or getdate(row.keyingi_qongiroq) > getdate(today()))
	        and _first_time(name, lead_id)):
		values["keyingi_qongiroq"] = today()
	if tovar and not row.tovar:
		values.update(tovar=tovar, tovar_nomi=tovar_nomi)
	if lead_id and not row.tashqi_id:
		values["tashqi_id"] = lead_id
	if values:
		frappe.db.set_value("Murojaat", name, values, update_modified=False)


def _sync_duplicates(doc):
	"""Menejer natijasi shu raqamning boshqa ochiq takroriy murojaatlariga ham (aynan o'sha tovar yoki ikkalasi ham
	tovarsiz) — ro'yxatda holat bir xil turadi. «Buyurtma berdi» ko'chirilmaydi: buyurtma bitta, hisobot ikki marta
	sanamasin."""
	if not doc.normal_telefon:
		return
	fresh = frappe.db.get_value("Murojaat", doc.name, ["holat", "keyingi_qongiroq", "menejer", "aloqa_vaqt"], as_dict=True)
	if fresh.holat not in OPEN and fresh.holat != "Olmaydi":
		return
	others = frappe.get_all(
		"Murojaat", filters={"shop": doc.shop, "normal_telefon": doc.normal_telefon, "holat": ["in", OPEN], "name": ["!=", doc.name]},
		fields=["name", "tovar"],
	)
	for r in others:
		if (r.tovar or None) == (doc.tovar or None):
			frappe.db.set_value("Murojaat", r.name, dict(fresh), update_modified=False)


def _answer(name, duplicate, asked):
	"""SMM vositasiga javob: murojaat qanday yozilgani — ism, familiya, telefon va qaysi tovar bo'yicha."""
	row = frappe.db.get_value("Murojaat", name, ["ism", "familiya", "telefon", "tovar", "tovar_nomi"], as_dict=True)
	out = {"status": "ok", "name": name, "duplicate": duplicate, **row}
	if asked and not row.tovar:
		out["ogohlantirish"] = _("«{0}» tovari bu do'konda topilmadi — murojaat tovarsiz yozildi").format(asked)
	return out


def _link_check(shop, value):
	tovar, tovar_nomi = _item(shop, value)
	if value and not tovar:
		xabar = _("Diqqat: «{0}» tovari bu do'konda topilmadi — murojaatlar tovarsiz yoziladi").format(value)
	else:
		xabar = _("Havola ishlayapti. Murojaatni POST bilan yuboring: ism, familiya, telefon (namuna pastda)")
	return {
		"status": "ok", "dokon": frappe.db.get_value("Shop", shop, "shop_name"), "tovar": tovar, "tovar_nomi": tovar_nomi,
		"xabar": xabar, "namuna": {**SAMPLE, **({"tovar": tovar} if tovar else {})},
	}


def _payload():
	"""Havoladagi parametrlar (kalit, tovar) + JSON tana yoki form maydonlari; Meta'ning field_data ro'yxati
	tekis lug'atga aylantiriladi."""
	data = {}
	request = getattr(frappe.local, "request", None)
	if request is not None:
		data.update(request.args.to_dict())
		try:
			body = request.get_json(silent=True)
		except Exception:
			body = None
		if isinstance(body, dict):
			data.update(body)
	data.update({k: v for k, v in frappe.form_dict.items() if k != "cmd"})
	for row in data.pop("field_data", None) or []:
		if isinstance(row, dict) and row.get("name"):
			values = row.get("values") or []
			data.setdefault(str(row["name"]), values[0] if values else "")
	return {str(k).strip().lower().replace(" ", "_"): v for k, v in data.items()}


# Meta formasidagi o'z savollari kalit bo'lib keladi: "telefon_raqamingiz", "qaysi_shahardansiz?", "savolingiz_bormi?"
STEMS = {
	"telefon": ("phone", "telefon", "raqam", "номер", "телефон"),
	"shahar": ("shahar", "city", "viloyat", "hudud", "город"),
	"izoh": ("izoh", "savol", "comment", "вопрос", "коммент"),
	"to'liq": ("ism", "имя", "фио"),
}
KNOWN = {key for keys in KEYS.values() for key in keys}


def _pick(data, field):
	for key in KEYS[field]:
		value = data.get(key)
		if value not in (None, ""):
			return str(value).strip()
	for key, value in data.items():
		if key not in KNOWN and value not in (None, "") and any(stem in key for stem in STEMS.get(field, ())):
			return str(value).strip()
	return ""


# «1», «#1», «1 Audio kitob», «1-kitob» — boshidagi raqam Tovar ID (Item.mp_tovar_id)
TOVAR_ID = re.compile(r"#?\s*(\d{1,6})(?!\w)")


def _item(shop, value):
	"""Tovar kodi, Tovar ID yoki nomi (shu do'kon ichida). Topilmasa — (None, kelgan matn)."""
	if not value:
		return None, None
	value = str(value).strip()
	fields = ["name", "item_name", "variant_of"]
	row = frappe.db.get_value("Item", {"name": value, "shop": shop}, fields, as_dict=True) or frappe.db.get_value(
		"Item", {"item_name": value, "shop": shop, "variant_of": ["is", "not set"]}, fields, as_dict=True
	)
	# To'liq nom birinchi: «2 kishilik divan» degan tovar 2-ID'li tovarga tushib qolmasin
	number = not row and TOVAR_ID.match(value)
	if number and int(number.group(1)) > 0:
		row = frappe.db.get_value(
			"Item", {"shop": shop, "mp_tovar_id": int(number.group(1)), "variant_of": ["is", "not set"]}, fields, as_dict=True
		)
	if not row:
		return None, value[:140]
	if row.variant_of:
		return row.variant_of, frappe.db.get_value("Item", row.variant_of, "item_name")
	return row.name, row.item_name


def _hint_item(shop, data):
	"""Tovar alohida yuborilmasa: Google Sheets varag'i yoki forma nomidagi Tovar ID / tovar nomi («1 Audio kitob»),
	keyin reklama va kampaniya nomidagi tovar nomi. Topilsa — tovar kodi."""
	from sotuv_crm.sotuv.meta import _guess_item

	hints = [(data.get("varaq"), True), (data.get("form_name") or data.get("forma"), True)]
	hints += [(data.get(key), False) for key in ("ad_name", "adset_name", "campaign_name", "kampaniya")]
	for text, exact in hints:
		text = str(text or "").strip()
		if not text:
			continue
		code = (exact and _item(shop, text)[0]) or _guess_item(shop, text)
		if code:
			return code
	return None


# ---------------- Tovar ID (reklama) ----------------


def item_tovar_id(doc, method=None):
	"""Item.validate: Tovar ID — do'kon ichida takrorlanmaydigan qisqa raqam (variantda yo'q). Bo'sh bo'lsa — keyingisi."""
	if not frappe.get_meta("Item").has_field("mp_tovar_id"):
		return
	if doc.variant_of or not doc.shop:
		doc.mp_tovar_id = 0
		return
	if cint(doc.mp_tovar_id) < 1:
		doc.mp_tovar_id = _next_tovar_id(doc.shop)
		return
	busy = frappe.db.get_value(
		"Item",
		{"shop": doc.shop, "mp_tovar_id": doc.mp_tovar_id, "name": ["!=", doc.name], "variant_of": ["is", "not set"]},
		"item_name",
	)
	if busy:
		frappe.throw(
			_("Tovar ID {0} band: «{1}». Boshqa raqam qo'ying yoki bo'sh qoldiring — o'zi beriladi").format(doc.mp_tovar_id, busy)
		)


def _next_tovar_id(shop):
	return cint(frappe.db.sql("select max(mp_tovar_id) from `tabItem` where shop = %s", shop)[0][0]) + 1


def fill_tovar_ids():
	"""after_migrate: Tovar ID'si yo'q tovarlarga (eski tovarlar) — qo'shilgan tartibida keyingi raqam."""
	for shop in frappe.get_all("Shop", pluck="name"):
		rows = frappe.db.sql(
			"""select name, ifnull(mp_tovar_id, 0) from `tabItem`
			where shop = %s and ifnull(variant_of, '') = '' order by creation, name""",
			shop,
		)
		last = max((cint(tid) for _name, tid in rows), default=0)
		for name, tid in rows:
			if cint(tid) < 1:
				last += 1
				frappe.db.set_value("Item", name, "mp_tovar_id", last, update_modified=False)


@frappe.whitelist()
def sheets_setup(shop: str):
	"""Do'kon egasi / admin: Google Sheets uchun Apps Script (do'kon kaliti bilan) va Tovar ID ro'yxati."""
	shop, _item_code = _smm_scope(None, shop)
	script = frappe.read_file(frappe.get_app_path("sotuv_crm", "sotuv", "google_sheets.gs"))
	for key, value in {
		"__DOKON__": frappe.db.get_value("Shop", shop, "shop_name") or shop,
		"__MANZIL__": json.dumps(f"{get_url()}/api/method/sotuv_crm.sotuv.murojaat.qabul"),
		"__KALIT__": json.dumps(ensure_key(shop)),
	}.items():
		script = script.replace(key, value)
	items = frappe.get_all(
		"Item",
		filters={"shop": shop, "variant_of": ["is", "not set"], "disabled": 0},
		fields=["mp_tovar_id as id", "item_name as name", "is_published as published", "mp_tez_kunda as soon"],
		order_by="mp_tovar_id asc",
	)
	# Google faqat ochiq HTTPS manzilga yuboradi — lokal nusxada ogohlantiramiz
	return {"script": script, "items": items, "local": not get_url().startswith("https://")}


def _notify(doc):
	"""Yangi murojaat: do'kon egasi va sotuv menejerlariga Desk qo'ng'iroqchasi
	va ochiq oynada ovozli xabar. Murojaatning o'zi Sotuv panelidagi "Murojaatlar" bo'limida."""
	subject = _("Yangi murojaat ({0}): {1}, {2}").format(doc.manba, doc.mijoz_ismi, doc.telefon) + (
		f" — {doc.tovar_nomi}" if doc.tovar_nomi else ""
	)
	users = set(
		frappe.get_all("Shop Member", filters={"parent": doc.shop, "parenttype": "Shop",
		              "role": ["not in", (*COURIER_MEMBERS, *PACKER_MEMBERS)]}, pluck="user")
	)
	for user in users:
		frappe.get_doc(
			{"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": "Murojaat",
			 "document_name": doc.name, "subject": subject}
		).insert(ignore_permissions=True)
		frappe.publish_realtime("sotuv_new_lead", {"name": doc.name, "subject": subject}, user=user, after_commit=True)
	# Telefonga: menejerlarning Telegram'iga (Shop.murojaat_telegram_ids) — sayt yopiq bo'lsa ham
	frappe.enqueue("sotuv_crm.telegram_bot.notify_new_lead", queue="short", enqueue_after_commit=True, name=doc.name)


# ---------------- Sotuv paneli: Murojaatlar ----------------


# "Hammasi" yonidagi natija bo'yicha filtrlar: menejer yozgan holat («Buyurtma berdi» — eski ma'lumot)
STATUS_VIEWS = {"oladi": "Oladi", "keyinroq": "Keyinroq", "javob_bermadi": "Javob bermadi", "olmaydi": "Olmaydi",
                "buyurtma_berdi": "Buyurtma berdi"}


def _filters(view, shop):
	base = {}  # yagona kompaniya: do'kon bo'yicha filtr yo'q (eski boshqa-do'kon yozuvlari ham ko'rinadi)
	if view in STATUS_VIEWS:
		return {**base, "holat": STATUS_VIEWS[view]}
	if view == "yangi":
		return {**base, "holat": "Yangi"}
	if view == "bugun":
		return {**base, "keyingi_qongiroq": ["between", ["2000-01-01", today()]], "holat": ["not in", ["Olmaydi", "Buyurtma berdi"]]}
	if view == "jarayonda":
		return {**base, "holat": ["in", ["Oladi", "Javob bermadi", "Keyinroq"]]}
	return base


@frappe.whitelist()
def get_leads(view: str = "yangi", q: str | None = None, dan: str | None = None, gacha: str | None = None):
	"""Murojaatlar ro'yxati. dan / gacha — kelgan sanasi bo'yicha oraliq (ixtiyoriy, ikkalasi ham bo'lmasa — hammasi)."""
	from sotuv_crm.sotuv.api import _shop

	shop = _shop(admin_optional=True)
	filters = _filters(view, shop)
	if dan or gacha:
		filters["creation"] = ["between", [f"{getdate(dan) if dan else '2000-01-01'} 00:00:00", f"{getdate(gacha) if gacha else today()} 23:59:59"]]
	or_filters = None
	if (q or "").strip():
		like = f"%{q.strip()}%"
		digits = normalize_phone(q) or ""
		or_filters = [["mijoz_ismi", "like", like], ["tovar_nomi", "like", like], ["tovar", "like", like], ["kampaniya", "like", like],
		              ["shahar", "like", like], ["name", "like", like]]
		if len(digits) >= 4:
			or_filters.append(["normal_telefon", "like", f"%{digits[-9:]}%"])
	rows = frappe.get_all(
		"Murojaat", filters=filters, or_filters=or_filters,
		fields=["name", "mijoz_ismi", "telefon", "normal_telefon", "izoh", "shahar", "tovar", "tovar_nomi", "manba", "kampaniya", "holat",
		        "keyingi_qongiroq", "aloqa_vaqt", "creation", "buyurtma", "soni", "manzil"],
		order_by="creation desc", limit_page_length=500,
	)
	# Reklama uchun qisqa Tovar ID (SMM shu raqam bilan ishlaydi) — kartada kod o'rniga shu ko'rinadi
	codes = list({r.tovar for r in rows if r.tovar})
	tids = dict(frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", "mp_tovar_id"], as_list=True)) if codes else {}
	for r in rows:
		r.tid = tids.get(r.tovar) or None
	calls = {}
	phones = list({r.normal_telefon for r in rows if r.normal_telefon})
	if phones:
		for c in frappe.get_all(
			"Telefon Qongiroq", filters={"normal_telefon": ["in", phones]},
			fields=["normal_telefon", {"COUNT": "*", "as": "n"}], group_by="normal_telefon",
		):
			calls[c.normal_telefon] = c.n
	for r in rows:
		r.calls = calls.get(r.normal_telefon, 0)
	counts = {v: frappe.db.count("Murojaat", _filters(v, shop)) for v in ("yangi", "bugun", "jarayonda", "hammasi")}
	by_status = dict(frappe.get_all("Murojaat", fields=["holat", {"COUNT": "*", "as": "n"}],
	                                group_by="holat", as_list=True))
	counts.update({v: by_status.get(holat, 0) for v, holat in STATUS_VIEWS.items()})
	return {"rows": rows, "counts": counts,
	        "unknown_calls": _unknown_calls()}


def _unknown_calls():
	"""Murojaatlarda yo'q raqam bilan bo'lgan qo'ng'iroqlar — faqat shu menejerniki, 24 soat (keyin o'chadi)."""
	from sotuv_crm.sotuv.telefoniya import UNKNOWN_HOURS

	rows = frappe.get_all(
		"Telefon Qongiroq", filters={"notanish": 1, "menejer": frappe.session.user},
		fields=["name", "telefon", "normal_telefon", "kontakt_ism", "yonalish", "boshlandi", "davomiyligi", "yozuv", "creation"],
		order_by="boshlandi desc", limit_page_length=30,
	)
	for r in rows:
		r.ochadi = str(add_to_date(r.creation, hours=UNKNOWN_HOURS))
	return rows


@frappe.whitelist()
def lead_items():
	"""«Murojaat qo'shish» va «Oladi» oynasi: do'kon tovarlari (andozalar) — qaysi tovar bo'yicha."""
	from sotuv_crm.sotuv.api import _shop

	return frappe.get_all(
		"Item", filters={"shop": _shop(), "disabled": 0, "variant_of": ["is", "not set"]},
		fields=["name", "item_name", "mp_tovar_id as tid"], order_by="item_name asc", limit_page_length=300,
	)


@frappe.whitelist(methods=["POST"])
def add_lead(telefon: str, ism: str | None = None, manzil: str | None = None, izoh: str | None = None,
             tovar: str | None = None, qongiroq: str | None = None):
	"""Sotuv menejeri o'zi qo'shgan murojaat: mijoz reklama formasisiz, to'g'ridan-to'g'ri qo'ng'iroq qilgan.
	Shu raqamdagi notanish qo'ng'iroqlar (va raqami kelmagan `qongiroq`) murojaatga ulanadi. Shu raqamdan murojaat
	allaqachon bo'lsa — yangisi ochilmaydi, o'sha qaytadi. Kelishuv (soni, manzil) — murojaat kartasidagi «Oladi» orqali."""
	from sotuv_crm.sotuv.api import _shop

	shop = _shop()
	normal = normalize_phone(telefon)
	if not normal or len(normal) < 9:
		frappe.throw(_("Telefon raqamini to'liq yozing, masalan: 90 123 45 67"))
	calls = []
	if qongiroq:
		row = frappe.db.get_value("Telefon Qongiroq", qongiroq, ["shop", "menejer", "notanish"], as_dict=True)
		if not row or (row.notanish and row.menejer != frappe.session.user):
			frappe.throw(_("Bu qo'ng'iroq sizniki emas"), frappe.PermissionError)
		calls.append(qongiroq)
	full = " ".join((ism or "").split())[:140]
	existing = frappe.db.get_value("Murojaat", {"normal_telefon": normal}, "name", order_by="creation desc")
	if existing:
		doc = frappe.get_doc("Murojaat", existing)
		updates = {}
		if full and doc.mijoz_ismi in (None, "", doc.telefon):
			updates["mijoz_ismi"] = full
		if (manzil or "").strip() and not doc.shahar:
			updates["shahar"] = manzil.strip()[:140]
		if updates:
			doc.db_set(updates, update_modified=False)
	else:
		first, _sep, last = full.partition(" ")
		item, item_name = _item(shop, tovar) if tovar else (None, None)
		doc = frappe.get_doc(
			{
				"doctype": "Murojaat", "shop": shop, "ism": first or None, "familiya": last or None,
				"mijoz_ismi": full or pretty_phone(normal), "telefon": pretty_phone(normal)[:40], "normal_telefon": normal,
				"shahar": (manzil or "").strip()[:140] or None, "izoh": (izoh or "").strip()[:2000] or None,
				"tovar": item, "tovar_nomi": item_name, "manba": "Qo‘ng‘iroq", "holat": "Yangi",
				"menejer": frappe.session.user,
			}
		).insert(ignore_permissions=True)
	linked = link_unknown_calls(shop, normal, murojaat=doc.name, mijoz_ismi=doc.mijoz_ismi, calls=calls)
	return {"name": doc.name, "existing": bool(existing), "calls": len(linked)}


def _lead(name, shop):
	doc = frappe.get_doc("Murojaat", name)
	# Patchgacha qo'lda yaratilgan murojaatda normal_telefon bo'sh bo'lishi mumkin — ochilganda to'ldiriladi
	# (qo'ng'iroqlarni ulash va takroriy murojaatlar shu raqam bo'yicha)
	if not doc.normal_telefon and doc.telefon:
		from sotuv_crm.sotuv.doctype.murojaat.murojaat import lead_phone

		normal = lead_phone(doc.telefon)
		if normal:
			doc.db_set("normal_telefon", normal, update_modified=False)
	return doc


@frappe.whitelist()
def get_lead(name: str):
	"""Murojaat kartasi: mijoz, qaysi tovar (rasm, narx, havola), qo'ng'iroqlar (audio), natijalar va kelishuv
	(«Oladi»: tovar, soni, yetkazish manzili)."""
	from sotuv_crm.catalog import _get_prices, item_url
	from sotuv_crm.sotuv.api import _shop

	shop = _shop(admin_optional=True)
	doc = _lead(name, shop)
	item = None
	if doc.tovar:
		row = frappe.db.get_value("Item", doc.tovar, ["name", "item_name", "image", "mp_tovar_id as tid"], as_dict=True) or {}
		item = {**row, "price": _get_prices([doc.tovar]).get(doc.tovar), "url": item_url(shop, doc.tovar)}
	calls = frappe.get_all(
		"Telefon Qongiroq",
		or_filters=[["murojaat", "=", doc.name]] + ([["normal_telefon", "=", doc.normal_telefon]] if doc.normal_telefon else []),
		fields=["name", "boshlandi", "yonalish", "davomiyligi", "yozuv", "menejer", "holat", "ai_xulosa", "transkript"],
		order_by="boshlandi desc", limit_page_length=50,
	)
	logs = frappe.get_all(
		"Menejer Xulosasi",
		or_filters=[["murojaat", "=", doc.name]] + ([["telefon", "=", doc.telefon]] if doc.telefon else []),
		fields=["name", "creation", "buyurtma", "murojaat", "kanal", "natija", "izoh", "keyingi_qongiroq", "menejer"],
		order_by="creation desc", limit_page_length=100,
	)
	# AI bilan suhbatlar: menejer yozuvni eshitib, xulosa va suhbatni o'qib, «Oladi»ni shu yerdan tasdiqlaydi
	ai_calls = frappe.get_all(
		"AI Qongiroq",
		or_filters=[["murojaat", "=", doc.name]] + ([["normal_telefon", "=", doc.normal_telefon]] if doc.normal_telefon else []),
		fields=["name", "boshlandi", "davomiyligi", "holat", "natija", "brauzer", "simulyatsiya", "yozuv", "xulosa",
		        "tahlil_holat", "tahlil_xulosa", "tahlil_transkript", "transkript", "tovar", "tovar_nomi", "soni",
		        "toliq_manzil", "tahlil_manzil", "tasdiqlandi"],
		order_by="boshlandi desc", limit_page_length=20,
	)
	users = {u for u in [c.menejer for c in calls] + [lg.menejer for lg in logs] if u}
	names = {u: frappe.utils.get_fullname(u) for u in users}
	for c in calls:
		c.menejer_ismi = names.get(c.menejer) or c.menejer
	for lg in logs:
		lg.menejer_ismi = names.get(lg.menejer) or lg.menejer
	return {
		"name": doc.name, "mijoz_ismi": doc.mijoz_ismi, "telefon": doc.telefon, "izoh": doc.izoh, "shahar": doc.shahar, "manba": doc.manba,
		"kampaniya": doc.kampaniya, "forma": doc.forma, "holat": doc.holat, "created": str(doc.creation),
		"keyingi_qongiroq": str(doc.keyingi_qongiroq or ""), "tovar": doc.tovar, "tovar_nomi": doc.tovar_nomi, "item": item,
		"calls": calls, "ai_calls": ai_calls, "logs": logs, "buyurtma": doc.buyurtma,
		# «Oladi» bosilsa — kelishuv shu murojaatga yoziladi (save_lead_result: tovar, soni, manzil, izoh)
		"soni": cint(doc.soni) or None, "manzil": doc.manzil or "",
		"deal_address": doc.manzil or doc.shahar or "",
	}


@frappe.whitelist(methods=["POST"])
def save_lead_result(name: str, kanal: str, natija: str, izoh: str | None = None, keyingi_qongiroq: str | None = None,
                     tovar: str | None = None, soni: int | str | None = None, manzil: str | None = None):
	"""Menejer natijasi murojaat bo'yicha: Menejer Xulosasi + murojaat holati va qayta qo'ng'iroq sanasi.
	«Oladi» — mijoz bilan kelishilgan narsa murojaatning o'ziga yoziladi: tovar, soni, yetkazish manzili va izoh
	(buyurtma yaratilmaydi — eski marketplace'dagi kuryer yo'li CRM'da yo'q)."""
	from sotuv_crm.sotuv.api import _shop

	shop = _shop()
	doc = _lead(name, shop)
	if kanal not in CHANNELS or natija not in RESULTS:
		frappe.throw(_("Kanal va natijani tanlang"))
	date = getdate(keyingi_qongiroq) if keyingi_qongiroq else None
	if date and date < getdate(today()):
		frappe.throw(_("Qayta qo'ng'iroq sanasi o'tib ketgan kun bo'lmasin"))
	izoh = (izoh or "").strip() or None
	deal = {}
	if natija == "Oladi":
		deal = _deal(doc, shop, tovar, soni, manzil, izoh)
	log = frappe.get_doc(
		{
			"doctype": "Menejer Xulosasi", "murojaat": doc.name, "mijoz_ismi": doc.mijoz_ismi, "telefon": doc.telefon,
			"shop": shop, "kanal": kanal, "natija": natija, "izoh": _deal_note(deal, izoh),
			"keyingi_qongiroq": date, "menejer": frappe.session.user,
		}
	)
	log.insert(ignore_permissions=True)
	# Eski (marketplace) murojaatdan buyurtma bo'lgan bo'lsa — «Buyurtma berdi» holati saqlanadi
	doc.db_set(
		{"holat": "Buyurtma berdi" if doc.holat == "Buyurtma berdi" else natija, "keyingi_qongiroq": date,
		 "menejer": frappe.session.user, "aloqa_vaqt": now_datetime(), **deal},
		update_modified=False,
	)
	_sync_duplicates(doc)
	return {"name": log.name, "holat": frappe.db.get_value("Murojaat", doc.name, "holat"), **deal}


def _deal(doc, shop, tovar, soni, manzil, izoh):
	"""«Oladi»: kelishuv qiymatlari (murojaat maydonlari). Tovar — shu do'konniki (andoza), soni 1–999."""
	values = {}
	tovar = (tovar or "").strip()
	if tovar:
		code, item_name = _item(shop, tovar)
		if not code:
			frappe.throw(_("«{0}» tovari bu do'konda topilmadi").format(tovar))
		values.update(tovar=code, tovar_nomi=item_name)
	qty = cint(soni) if soni not in (None, "") else 1
	if not 1 <= qty <= 999:
		frappe.throw(_("Soni 1 dan 999 gacha bo'lsin"))
	values["soni"] = qty
	manzil = (manzil or "").strip()[:500]
	if manzil:
		values["manzil"] = manzil
	if izoh:
		# Mijozning o'z izohi (reklama formasidan) o'chmasin — kelishuv izohi yangi qatordan qo'shiladi
		old = (doc.izoh or "").strip()
		values["izoh"] = (izoh if not old else old if izoh in old else f"{old}\n{izoh}")[:2000]
	return values


def _deal_note(deal, izoh):
	"""Menejer Xulosasi izohi: «Oladi»da kelishuv ham yoziladi (tarixda ko'rinadi)."""
	if not deal:
		return izoh
	parts = []
	if deal.get("tovar_nomi"):
		parts.append(f"{deal['tovar_nomi']} × {deal.get('soni') or 1}")
	elif deal.get("soni"):
		parts.append(_("Soni: {0}").format(deal["soni"]))
	if deal.get("manzil"):
		parts.append(_("Manzil: {0}").format(deal["manzil"]))
	head = "; ".join(parts)
	return "\n".join(x for x in (head, izoh) if x) or None
