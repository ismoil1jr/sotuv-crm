"""AI qo'ng'iroq paytida chaqiradigan asboblar (korsatma.TOOLS). Har biri serverda tekshiriladi va natijasi
qo'ng'iroq hujjatiga yoziladi (store.set) — AI'ning so'ziga ko'r-ko'rona ishonilmaydi: tovar kodi katalogda
bo'lishi, manzil to'liq bo'lishi, sana kelajakda bo'lishi shart. Frappe'ga bog'liq emas.
"""

import datetime
import re

from sotuv_crm.ai_qongiroq import manzil
from sotuv_crm.ai_qongiroq.korsatma import _som

QISMLAR = ("viloyat", "tuman", "mahalla", "kocha", "uy", "xonadon", "moljal")
NATIJALAR = ("Oladi", "Olmaydi", "Keyinroq")
MAKS = 140  # Data maydon uzunligi
TOPILMADI = "Katalogda topilmadi — mijozga «Menejerimiz aniqlab beradi» deng."


# Modelni bildiruvchi so'zlar: so'rovda bo'lsa, tovar nomida ham bo'lishi shart (raqamli so'zlar — «18», «s24», «128gb» — doim)
_MODEL_SOZ = {"xl", "xxl", "xs", "pro", "max", "plus", "mini", "ultra", "lite", "fe", "se"}


def _sozlar(text):
	return re.findall(r"[^\W_]+", manzil._fold(text))


def _farqli_belgilar(soz):
	"""So'rovdagi model raqami/o'lcham kabi ajratuvchi so'zlar (bo'lmasa — bo'sh: tekshirishga hojat yo'q)."""
	return [t for t in _sozlar(soz) if any(c.isdigit() for c in t) or t in _MODEL_SOZ]


def _mos(farqli, nom):
	"""Barcha ajratuvchi so'zlar tovar nomida bor bo'lsa — aniq mos («18» ≠ «17»)."""
	tokens = set(_sozlar(nom))
	joined = "".join(_sozlar(nom))
	return all(t in tokens or (len(t) >= 3 and t in joined) for t in farqli)


class Asboblar:
	def __init__(self, store, katalog, state=None, bugun=None, default_tovar=None, qidiruv=None):
		self.store = store
		self.katalog = katalog or []
		# qidiruv(soz=None, kod=None) -> [tovar kartalari]: BUTUN katalogdan (sotuv/tovar_ai.qidiruv). Frappe'ga bog'liq emas:
		# tashqaridan beriladi; bo'lmasa faqat xotiradagi (prompt) katalogdan qidiriladi
		self.qidiruv = qidiruv
		self.topilgan = {}
		self.state = dict(state or {})
		self.bugun = datetime.date.fromisoformat(str(bugun)) if bugun else datetime.date.today()
		self.default_tovar = default_tovar
		self.tugatish = False
		self.tugatish_sababi = None

	def run(self, name, args):
		fn = getattr(self, f"_{name}", None) if name in NOMLAR else None
		if not fn:
			return {"xato": f"Noma'lum asbob: {name}"}
		return fn(**{k: v for k, v in (args or {}).items() if isinstance(k, str)})

	def _set(self, **fields):
		# Avval bazaga: yozilmasa (masalan, juda uzun qiymat) xotiradagi holat ham o'zgarmaydi — AI xatoni ko'radi
		self.store.set(**fields)
		self.state.update(fields)

	# ---------- katalog ----------

	def _katalogdan_qidirish(self, soz=None, **_):
		hits = self._bazadan(soz=soz)
		if not hits:
			q = manzil._fold(soz)
			tokens = [t for t in q.split() if len(t) >= 3]
			# model raqami/o'lcham nomida bo'lmasa ham eng yaqini topilsin (aniq/aniq emasligini keyin belgilaymiz)
			asosiy = [t for t in tokens if not any(c.isdigit() for c in t) and t not in _MODEL_SOZ]
			tokens = asosiy or tokens
			for item in self.katalog:
				name, code = manzil._fold(item.get("nom")), manzil._fold(item.get("kod"))
				if q and (q in name or q == code or (tokens and all(t in name for t in tokens))):
					hits.append(item)
		if not hits:
			return {"topildi": [], "xabar": TOPILMADI}
		items = [self._korinish(i) for i in hits[:5]]
		farqli = _farqli_belgilar(soz)
		if farqli:
			for out in items:
				if _mos(farqli, out["nom"]):
					out["aniq"] = True
				else:
					out["aniq"] = False
					out["izoh"] = f"So‘ralgan «{(soz or '').strip()}» katalogda yo‘q; eng yaqini shu: «{out['nom']}»"
			items.sort(key=lambda o: not o["aniq"])  # aniq mosi birinchi (barqaror saralash)
		else:
			for out in items:
				out["aniq"] = True
		res = {"topildi": items}
		if not any(o["aniq"] for o in items):
			res["xabar"] = ("So‘ralgan aniq tovar katalogda yo‘q. Mijozga buni bitta gapda ayting, keyin eng yaqinini "
			                "katalogdagi aniq nomi va narxi bilan taklif qiling.")
		return res

	def _bazadan(self, soz=None, kod=None):
		"""Butun katalog (injektsiya qilingan qidiruv): topilganlar eslab qolinadi — natijani_saqlash ularni qabul qiladi."""
		if not self.qidiruv:
			return []
		try:
			found = list(self.qidiruv(soz=soz, kod=kod) or [])
		except Exception:
			return []  # qidiruv yiqilsa ham suhbat to'xtamasin: xotiradagi katalog bilan davom etadi
		for i in found:
			self.topilgan[manzil._fold(i["kod"])] = i
		return found

	@staticmethod
	def _korinish(i):
		out = {"kod": i["kod"], "nom": i["nom"], "narx": _som(i.get("narx")), "holat": i.get("holat") or "bor"}
		for key in ("toifa", "tavsif", "afzalliklar", "variantlar", "rasm"):
			if i.get(key):
				out[key] = i[key]
		return out

	def _tovar(self, code):
		"""Tovar kodi bo'yicha: avval prompt katalogi, keyin shu qo'ng'iroqda topilgan, keyin butun baza (aniq kod)."""
		fold = manzil._fold(code)
		item = next((i for i in self.katalog if manzil._fold(i["kod"]) == fold), None) or self.topilgan.get(fold)
		if not item:
			item = next(iter(self._bazadan(kod=code)), None)
		return item

	# ---------- manzil ----------

	def _manzilni_saqlash(self, olib_tashlash=None, **qismlar):
		merged = {k: self.state.get(k) for k in QISMLAR}
		for k in olib_tashlash or ():  # mijoz rad etgan qism (AIQ-2026-00170: «Ulug'bek MFY ham demadim»)
			if k in QISMLAR:
				merged[k] = None
		merged.update({k: v for k, v in qismlar.items() if k in QISMLAR and v not in (None, "") and str(v).strip()})
		res = manzil.tekshir(merged)
		fields = {k: (res["qismlar"].get(k) or "")[:MAKS] or None for k in QISMLAR}
		fields.update(toliq_manzil=res["toliq"], xarita=res["xarita"])
		if res["toliq"] != self.state.get("toliq_manzil") or not res["ok"]:
			fields["manzil_tasdiqlandi"] = 0
		self._set(**fields)
		return {"ok": res["ok"], "yetishmaydi": res["yetishmaydi"], "savollar": res["savollar"], "toliq": res["toliq"]}

	def _manzilni_tasdiqlash(self, **_):
		res = manzil.tekshir({k: self.state.get(k) for k in QISMLAR})
		if not res["ok"]:
			return {"ok": False, "savollar": res["savollar"] or ["Manzil hali aytilmagan."]}
		self._set(manzil_tasdiqlandi=1)
		return {"ok": True, "toliq": res["toliq"]}

	# ---------- natija ----------

	def _natijani_saqlash(self, natija=None, tovar_kodi=None, soni=None, keyingi_qongiroq=None, izoh=None, xulosa=None,
	                      vaqt=None, **_):
		if natija not in NATIJALAR:
			return {"ok": False, "xato": "natija «Oladi», «Olmaydi» yoki «Keyinroq» bo‘lishi kerak"}
		item = None
		code = (tovar_kodi or "").strip() or (self.default_tovar if natija == "Oladi" else None)
		if code:
			item = self._tovar(code)
			if not item and tovar_kodi:
				return {"ok": False, "xato": f"«{tovar_kodi}» katalogda yo‘q — tovarni aniqlang (katalogdan_qidirish)"}
		fields = {
			"natija": natija,
			"tovar": item["kod"] if item else (code or None),
			"tovar_nomi": item["nom"] if item else None,
			# soni — Int ustun (NOT NULL): olmasa 0, None yozilsa IntegrityError 1048 va natija saqlanmay qoladi (2026-12-15)
			"soni": min(max(int(soni or 1), 1), 99) if natija == "Oladi" else 0,
			"keyingi_qongiroq": self._sana(keyingi_qongiroq) if natija == "Keyinroq" else None,
			"izoh": self._izoh(izoh, vaqt if natija == "Keyinroq" else None),
			"xulosa": (xulosa or "").strip()[:1000] or None,
		}
		self._set(**fields)
		out = {"ok": True}
		if natija == "Oladi" and not self.state.get("manzil_tasdiqlandi"):
			out["eslatma"] = "Yetkazish manzili hali tasdiqlanmagan — mijozga to‘liq manzilni o‘qib berib, tasdiqlating."
		return out

	@staticmethod
	def _izoh(izoh, vaqt):
		"""Qayta qo'ng'iroq soati (sana ustuni — Date) izoh boshiga yoziladi: «Qayta qo‘ng‘iroq: 20:00. …»."""
		izoh = (izoh or "").strip()
		m = re.fullmatch(r"([01]?\d|2[0-3])[:.]([0-5]\d)", str(vaqt or "").strip())
		if m:
			izoh = f"Qayta qo‘ng‘iroq: {int(m.group(1)):02d}:{m.group(2)}." + (f" {izoh}" if izoh else "")
		return izoh[:500] or None

	def _sana(self, value):
		"""Qayta qo'ng'iroq sanasi: YYYY-MM-DD, bugun yoki keyin (AIQ-2026-00199: «bugun soat 8 da»); bo'lmasa — ertaga."""
		try:
			date = datetime.date.fromisoformat(str(value or "")[:10])
		except ValueError:
			date = None
		if not date or date < self.bugun:
			date = self.bugun + datetime.timedelta(days=1)
		return date.isoformat()

	# ---------- tugatish ----------

	def _qongiroqni_tugatish(self, sabab=None, **_):
		self.tugatish = True
		self.tugatish_sababi = (sabab or "").strip()[:200] or None
		return {"ok": True}


NOMLAR = ("katalogdan_qidirish", "manzilni_saqlash", "manzilni_tasdiqlash", "natijani_saqlash", "qongiroqni_tugatish")
