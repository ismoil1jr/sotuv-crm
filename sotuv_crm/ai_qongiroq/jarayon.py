"""Bitta AI qo'ng'iroqning hodisalarini qayta ishlash (sideband WebSocket'dan kelganlar).

Tashqi dunyo bilan uchta interfeys orqali ishlaydi (testda soxtalari, prod'da ishchi.py dagilari):
* store — set(**maydonlar) hujjatga yozadi; publish(event, data) sahifaga realtime; listening() admin jonli
  eshityaptimi; stop_requested() admin «To'xtatish» bosganmi; now() — hozirgi vaqt (hujjat uchun);
* conn — send(event) sideband'ga buyruq; hangup() — OpenAI /hangup;
* asboblar — AI asboblari (asboblar.Asboblar), yozuvchi — yozuv.Yozuvchi.
Vaqt `clock` (monotonic soniya) bilan o'lchanadi — testda boshqariladi. tick() ni ishchi har ~0.2 soniyada chaqiradi.
"""

import base64
import json
import re
import time

from sotuv_crm.ai_qongiroq.asboblar import QISMLAR
from sotuv_crm.ai_qongiroq.transkript import Transkript
from sotuv_crm.ai_qongiroq.yozuv import jonli

FLUSH_S = 1.5  # transkript/hisoblagichlar hujjatga shuncha soniyada bir yoziladi
AUDIO_S = 0.25  # jonli eshitish paketi
LISTEN_CHECK_S = 2.0
STOP_CHECK_S = 1.0
QUIET_S = 1.5  # xayrlashuvdan keyin AI ovozi shuncha jim tursa — go'shak qo'yiladi
END_MIN_S = 1.0
END_MAX_S = 12.0
LIMIT_GRACE_S = 20.0  # vaqt tugadi -> xayrlashishga shuncha vaqt
CLOSE_WAIT_S = 15.0  # go'shak qo'yilgach / xatodan keyin session.closed kutiladi
LIVE_RATE = 8000
XAYR_KUT_S = 4.0  # AI xayrlashib (asbobsiz) jim tursa va mijoz gapirmasa — shuncha soniyadan keyin uziladi
# Faqat aniq xayrlashuv: «rahmat»/«спасибо» suhbat o'rtasida ham ko'p aytiladi, savol bilan tugagan gap — xayr emas
XAYR = re.compile(
	r"(\bxayr(li\s+kun)?\b|\b(salomat|sog['‘’`ʻʼ]?)\s?bo['‘’`ʻʼ]?ling\b|\byaxshi\s+(qoling|kun|dam\s+oling)\b|"
	r"ko['‘’`ʻʼ]?rishguncha|до свидания|всего (доброго|хорошего)|хорошего дня|\bgood\s?bye\b|\bbye\b)",
	re.IGNORECASE,
)
SABAB_MAKS = 140  # tugash_sababi — Data maydon
# transport.failed kodida shular bo'lsa — sozlama xatosi (aks holda: band, javob yo'q, rad etdi -> «Javob bermadi»)
XATO_KODLAR = ("auth", "unauthor", "forbidden", "invalid", "credential", "config", "trunk", "tls", "srtp", "codec")
MAYDONLAR = (*QISMLAR, "toliq_manzil", "xarita", "manzil_tasdiqlandi", "natija", "tovar", "tovar_nomi", "soni",
             "keyingi_qongiroq", "izoh", "xulosa")
VAQT_TUGADI = ("Suhbat uchun ajratilgan vaqt tugadi. Mijozga menejerimiz o‘zi bog‘lanishini ayt, natijani saqlat, "
               "muloyim xayrlash va qo‘ng‘iroqni tugat.")


def _b64(data):
	return base64.b64encode(data).decode()


class Jarayon:
	def __init__(self, store, conn, asboblar, yozuvchi, salom, maks_soniya=480, clock=time.monotonic, gaplar=None):
		self.store, self.conn, self.asboblar, self.yozuvchi = store, conn, asboblar, yozuvchi
		self.salom, self.maks_soniya, self.clock = salom, maks_soniya, clock
		self.t0 = clock()
		self.seen, self.calls = set(), set()
		self.transkript = Transkript(gaplar)
		self.jurnal = []
		self.holat = None
		self.sabab = None  # tugash sababi (birinchi aniqlangani qoladi)
		self.done = False  # session.closed keldi (yoki kutish tugadi) — ishchi tsikldan chiqadi
		self.ending, self.ending_at = False, None  # go'shak qo'yildi yoki qo'ng'iroq yiqildi
		self.answered_at = self.end_at = self.warned_at = self.last_out = None
		self.hung = False
		self.xayr_at = None  # AI xayrlashgan (asbobsiz) payt — mijoz/AI gapi kelsa qayta hisoblanadi
		self.listen = False
		self.buf = {"mijoz": [], "ai": []}
		self.tokens = [0, 0]
		self.soniya = None
		self.dirty = set()
		self.last_flush = self.last_listen = self.last_stop = self.last_audio = self.t0

	def now_ms(self):
		return int((self.clock() - self.t0) * 1000)

	# ---------- hodisalar ----------

	def on_event(self, ev):
		eid = ev.get("event_id")
		if eid:
			if eid in self.seen:
				return  # ulanganda oxirgi 3 soniya qayta yuboriladi
			self.seen.add(eid)
		handler = getattr(self, "_on_" + str(ev.get("type", "")).replace(".", "_"), None)
		if handler:
			handler(ev)

	def _set_holat(self, holat, **extra):
		self.holat = holat
		self.store.set(holat=holat, **extra)
		self.store.publish("ai_qongiroq_holat", {"holat": holat, **extra})

	def _on_transport_ringing(self, ev):
		if self.holat in (None, "Navbatda"):
			self._set_holat("Jiringlamoqda")

	def _on_transport_answered(self, ev):
		if self.answered_at is not None:
			return
		self.answered_at = self.clock()
		self._set_holat("Gaplashmoqda", javob_berdi=self.store.now())
		self.conn.send({"type": "session.commentary.append", "event_id": "salom", "delegation_id": None, "content": self.salom})

	def _on_transport_failed(self, ev):
		err = ev.get("error") or {}
		code = str(err.get("code") or "")
		holat = "Xato" if any(k in code.lower() for k in XATO_KODLAR) else "Javob bermadi"
		self.sabab = (self.sabab or code or "transport.failed")[:SABAB_MAKS]
		self._set_holat(holat, xato=f"{code}: {err.get('message') or ''}"[:500], tugash_sababi=self.sabab)
		self._end()

	def _on_session_input_transcript_delta(self, ev):
		self._gap("mijoz", ev)

	def _on_session_output_transcript_delta(self, ev):
		self._gap("ai", ev)

	def _gap(self, kim, ev):
		res = self.transkript.add(kim, ev.get("delta"), ev.get("start_ms"), ev.get("end_ms"))
		if res:
			i, yangi = res
			# To'liq gap matni ham yuboriladi: sahifa qo'ng'iroq o'rtasida ochilsa ham tushib qolgan bo'lak tiklanadi
			self.store.publish("ai_qongiroq_gap", {"i": i, "kim": kim, "yangi": yangi, "delta": ev.get("delta"),
			                                       "matn": self.transkript.lines[i]["matn"], "start_ms": ev.get("start_ms")})
			self.dirty.add("gaplar")
			self._xayr(kim, self.transkript.lines[i]["matn"])

	def _xayr(self, kim, matn):
		"""Zaxira (AIQ-2026-00177): model «Xayr!» deb qongiroqni_tugatish'ni chaqirmasa ham qo'ng'iroq osilib qolmasin."""
		if kim == "mijoz":
			if self.xayr_at is not None:
				self.xayr_at = self.clock()  # mijoz gapiryapti — u tugaguncha kutiladi
			return
		t = (matn or "").strip()
		self.xayr_at = self.clock() if t and not t.rstrip("»”\"' ").endswith("?") and XAYR.search(t[-70:]) else None

	def _on_session_input_audio_append(self, ev):
		data = base64.b64decode(ev.get("audio") or "")
		if not data:
			return
		at = self.now_ms() if self.yozuvchi.input_end is None else None
		pos = self.yozuvchi.add_input(data, at_ms=at)
		if self.listen:
			self.buf["mijoz"].append([pos, _b64(jonli(data))])

	def _on_session_output_audio_delta(self, ev):
		data = base64.b64decode(ev.get("delta") or "")
		if not data:
			return
		start = int(ev.get("start_ms") or 0)
		self.yozuvchi.add_output(data, start)
		self.last_out = self.clock()
		if self.listen:
			self.buf["ai"].append([start, _b64(jonli(data))])

	def _on_response_event(self, ev):
		nested = ev.get("event") or {}
		kind = nested.get("type")
		if kind == "response.output_item.done" and (nested.get("item") or {}).get("type") == "function_call":
			self._tool(nested["item"])
		elif kind in ("response.completed", "response.done"):
			usage = (nested.get("response") or {}).get("usage") or {}
			self.tokens[0] += int(usage.get("input_tokens") or 0)
			self.tokens[1] += int(usage.get("output_tokens") or 0)
			self.dirty.add("tokens")

	def _on_session_usage_updated(self, ev):
		self.soniya = int((ev.get("usage") or {}).get("seconds") or 0)
		self.dirty.add("soniya")

	def _on_session_closed(self, ev):
		usage = ev.get("usage") or {}
		if usage.get("seconds") is not None:
			self.soniya = int(usage["seconds"])
		self.sabab = (self.sabab or ev.get("reason") or "closed")[:SABAB_MAKS]
		self.store.set(tugash_sababi=self.sabab, openai_soniya=self.soniya)
		self.done = True

	def _on_error(self, ev):
		err = ev.get("error") or {}
		self._log({"xato": err.get("code"), "matn": err.get("message")})

	# ---------- asboblar ----------

	def _tool(self, item):
		call_id = item.get("call_id")
		if not call_id or call_id in self.calls:
			return
		self.calls.add(call_id)
		name = item.get("name")
		try:
			args = json.loads(item.get("arguments") or "{}")
		except ValueError:
			args = {}
		try:
			result = self.asboblar.run(name, args)
		except Exception as e:  # AI noto'g'ri tur yuborsa ham suhbat to'xtamasin — xato AI'ga qaytadi
			result = {"xato": f"{type(e).__name__}: {e}"}
		self.conn.send({"type": "response.item.create", "event_id": f"natija_{call_id}"[:500],
		                "item": {"type": "function_call_output", "call_id": call_id,
		                         "output": json.dumps(result, ensure_ascii=False)}})
		self.conn.send({"type": "response.create", "event_id": f"davom_{call_id}"[:500]})
		maydonlar = {k: self.asboblar.state.get(k) for k in MAYDONLAR}
		self._log({"asbob": name, "args": args, "natija": result})
		self.store.publish("ai_qongiroq_asbob", {"asbob": name, "args": args, "natija": result, "maydonlar": maydonlar})
		if self.asboblar.tugatish and self.end_at is None:
			self.end_at = self.clock()
			sabab = "AI tugatdi" + (f": {self.asboblar.tugatish_sababi}" if self.asboblar.tugatish_sababi else "")
			self.sabab = self.sabab or sabab[:SABAB_MAKS]

	def _log(self, entry):
		self.jurnal.append({"ms": self.now_ms(), **entry})
		self.dirty.add("jurnal")

	# ---------- vaqt bo'yicha ----------

	def tick(self):
		now = self.clock()
		if not self.hung and now - self.last_stop >= STOP_CHECK_S:
			self.last_stop = now
			if self.store.stop_requested():
				self.sabab = "Admin to‘xtatdi"
				self.store.set(tugash_sababi=self.sabab)
				self._hangup()
		if now - self.last_listen >= LISTEN_CHECK_S:
			self.last_listen = now
			self.listen = bool(self.store.listening())
			if not self.listen:
				self.buf = {"mijoz": [], "ai": []}
		if now - self.last_audio >= AUDIO_S:
			self.last_audio = now
			if self.listen and (self.buf["mijoz"] or self.buf["ai"]):
				self.store.publish("ai_qongiroq_ovoz", {"sr": LIVE_RATE, **self.buf})
				self.buf = {"mijoz": [], "ai": []}
		if self.end_at is not None and not self.hung:
			since = now - self.end_at
			quiet = self.last_out is None or now - self.last_out >= QUIET_S
			if (since >= END_MIN_S and quiet) or since >= END_MAX_S:
				self._hangup()
		if self.xayr_at is not None and self.end_at is None and not self.hung:
			quiet_from = max(self.xayr_at, self.last_out or self.xayr_at)
			if now - quiet_from >= XAYR_KUT_S:
				self.sabab = self.sabab or "AI xayrlashdi (avto)"
				self._hangup()
		if self.answered_at is not None and not self.hung and self.maks_soniya:
			if self.warned_at is None and now - self.answered_at >= self.maks_soniya:
				self.warned_at = now
				self.sabab = self.sabab or "Vaqt chegarasi"
				self.conn.send({"type": "session.instructions.append", "event_id": "vaqt_tugadi", "delegation_id": None,
				                "content": VAQT_TUGADI})
			elif self.warned_at is not None and now - self.warned_at >= LIMIT_GRACE_S:
				self._hangup()
		if self.ending and not self.done and now - self.ending_at >= CLOSE_WAIT_S:
			self.done = True  # session.closed kelmadi — kutishni to'xtatamiz
		if now - self.last_flush >= FLUSH_S:
			self.flush()

	def _hangup(self):
		if self.hung:
			return
		self.hung = True
		try:
			self.conn.hangup()
		except Exception as e:  # tarmoq xatosi: session.closed baribir kutiladi, keyin ishchi to'xtaydi
			self._log({"xato": "hangup", "matn": str(e)[:300]})
		self._end()

	def _end(self):
		if not self.ending:
			self.ending, self.ending_at = True, self.clock()

	def flush(self):
		self.last_flush = self.clock()
		fields = {}
		if "gaplar" in self.dirty:
			fields.update(gaplar=json.dumps(self.transkript.lines, ensure_ascii=False), transkript=self.transkript.matn())
		if "tokens" in self.dirty:
			fields.update(backend_kirish_token=self.tokens[0], backend_chiqish_token=self.tokens[1])
		if "soniya" in self.dirty:
			fields["openai_soniya"] = self.soniya
		if "jurnal" in self.dirty:
			fields["jurnal"] = json.dumps(self.jurnal[-300:], ensure_ascii=False, default=str)
		self.dirty.clear()
		if fields:
			self.store.set(**fields)

	def finish(self, path):
		"""Qo'ng'iroq tugadi: oxirgi yozuvlar va stereo WAV (bo'lmasa None)."""
		self.flush()
		return self.yozuvchi.finish(path)
