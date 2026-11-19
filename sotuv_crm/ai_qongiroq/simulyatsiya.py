"""Simulyatsiya: kalitlarsiz (OpenAI, Twilio) sahifani va butun zanjirni sinash uchun soxta qo'ng'iroq.

Ssenariy haqiqiy sideband hodisalarini (transport.*, transkript bo'laklari, ikkala tomon audio'si, backend asbob
chaqiruvlari, session.closed) real vaqt tezligida yaratadi va ular Jarayon orqali o'tadi — demak yozuv, jonli
eshitish, transkript, manzil va natija xuddi haqiqiy qo'ng'iroqdagidek ishlaydi. Ovoz o'rnida — past signal
(AI 220 Hz, mijoz 330 Hz): nutq sintezi yo'q, faqat kim qachon gapirganini eshitish uchun.
Frappe'ga bog'liq emas; ishchi.py uni fonda ishga tushiradi (hujjatda «Simulyatsiya» belgisi, murojaatga yozilmaydi).
"""

import base64
import json
import math
import time
from array import array

from sotuv_crm.ai_qongiroq.korsatma import _som
from sotuv_crm.ai_qongiroq.manzil import tekshir

CHUNK_MS = 100
RATE = 24000
TONE = {"ai": 220.0, "mijoz": 330.0}


class SimConn:
	"""Jarayon yuboradigan buyruqlarni qabul qiladi; hangup — ssenariy session.closed bilan javob beradi."""

	def __init__(self):
		self.sent, self.hangups = [], 0

	def send(self, event):
		self.sent.append(event)

	def hangup(self):
		self.hangups += 1


def _tone(kim, ms, offset):
	freq, n = TONE[kim], RATE * ms // 1000
	samples = array("h", (int(1200 * math.sin(2 * math.pi * freq * (offset + i) / RATE)) for i in range(n)))
	return base64.b64encode(samples.tobytes()).decode()


def _silence(ms):
	return base64.b64encode(bytes(RATE * ms // 1000 * 2)).decode()


class Ssenariy:
	"""(kutish_soniya, hodisa) juftliklari. Suhbat ctx'dagi do'kon, mijoz va katalogdan tuziladi."""

	def __init__(self, ctx):
		self.ctx = ctx
		self.t = 0  # sessiya vaqti, ms
		self.n = 0
		self.closed = False

	def _id(self, prefix):
		self.n += 1
		return f"sim_{prefix}_{self.n}"

	def dialog(self):
		ctx = self.ctx
		ism = ctx.get("mijoz_ismi")
		item = (ctx.get("katalog") or [None])[0]
		tovar = ctx.get("tovar_nomi") or (item and item["nom"]) or "kitob"
		salom = f"Assalomu alaykum{', ' + ism if ism else ''}! Men «{ctx.get('shop_name') or 'do‘kon'}» do‘konining AI yordamchisiman. " \
		        f"Siz «{tovar}» bo‘yicha murojaat qoldirgan edingiz. Hozir gaplashishga qulaymi?"
		narx = (f"«{item['nom']}» hozir bor, narxi {_som(item.get('narx'))}. Nechta kerak bo‘ladi?" if item
		        else "Narxini menejerimiz aniqlab beradi. Nechta kerak bo‘ladi?")
		manzil1 = {"viloyat": "Toshkent shahri", "tuman": "Chilonzor tumani"}
		manzil2 = {"mahalla": "Bunyodkor", "kocha": "Qatortol", "uy": "12", "xonadon": "45"}
		manzil3 = {"moljal": "Korzinka supermarketi yonida"}
		toliq = tekshir({**manzil1, **manzil2, **manzil3})["toliq"]
		return [
			("ai", salom),
			("mijoz", "Va alaykum assalom. Ha, qulay, gapiravering."),
			("mijoz", "Narxi qancha edi?"),
			("tool", "katalogdan_qidirish", {"soz": tovar}),
			("ai", narx),
			("mijoz", "Ikkita olaman."),
			("ai", "Yaxshi, ikkita. Yetkazib berishimiz uchun qaysi shahar va tumanda yashaysiz?"),
			("mijoz", "Toshkentda, Chilonzor tumanida."),
			("tool", "manzilni_saqlash", manzil1),
			("ai", "Mahalla, ko‘cha va uy raqamini ayting."),
			("mijoz", "Bunyodkor mahallasi, Qatortol ko‘chasi, o‘n ikkinchi uy, qirq beshinchi xonadon."),
			("tool", "manzilni_saqlash", manzil2),
			("ai", "Yaqin atrofda mo‘ljal bormi? Kuryer oson topishi uchun."),
			("mijoz", "Korzinka supermarketi yonida."),
			("tool", "manzilni_saqlash", manzil3),
			("ai", f"Manzilingizni o‘qib beraman: {toliq}. To‘g‘rimi?"),
			("mijoz", "Ha, to‘g‘ri."),
			("tool", "manzilni_tasdiqlash", {}),
			("tool", "natijani_saqlash", {"natija": "Oladi", "tovar_kodi": item and item["kod"], "soni": 2,
			                              "keyingi_qongiroq": None, "izoh": None,
			                              "xulosa": "Mijoz 2 dona oladi, yetkazish manzili tasdiqlandi."}),
			("ai", "Rahmat! Menejerimiz buyurtmani tasdiqlab, yetkazish vaqtini aytish uchun tez orada bog‘lanadi. Xayr, yaxshi kun!"),
			("mijoz", "Rahmat, xayr."),
			("tool", "qongiroqni_tugatish", {"sabab": "xayrlashdik"}),
		]

	def __iter__(self):
		yield 0.2, {"type": "transport.ringing", "event_id": self._id("ring")}
		yield 3.0, {"type": "transport.answered", "event_id": self._id("ans")}
		for step in self.dialog():
			if step[0] == "tool":
				yield from self._pause(400)
				yield 0, self._tool(step[1], step[2])
			else:
				yield from self._speak(step[0], step[1])
				yield from self._pause(600)

	def _pause(self, ms):
		for _ in range(ms // CHUNK_MS):
			yield CHUNK_MS / 1000, {"type": "session.input_audio.append", "audio": _silence(CHUNK_MS)}
			self.t += CHUNK_MS

	def _speak(self, kim, text):
		words = text.split(" ")
		total = max(800, len(text) * 55)
		chunks = math.ceil(total / CHUNK_MS)
		per = len(words) / chunks
		said = 0
		for c in range(chunks):
			start = self.t
			if kim == "ai":
				yield CHUNK_MS / 1000, {"type": "session.output_audio.delta", "delta": _tone("ai", CHUNK_MS, c * 2400),
				                        "start_ms": start, "end_ms": start + CHUNK_MS}
				yield 0, {"type": "session.input_audio.append", "audio": _silence(CHUNK_MS)}
			else:
				yield CHUNK_MS / 1000, {"type": "session.input_audio.append", "audio": _tone("mijoz", CHUNK_MS, c * 2400)}
			upto = len(words) if c == chunks - 1 else int((c + 1) * per)
			if upto > said:
				delta = " " + " ".join(words[said:upto])  # yangi gap boshidagi bo'shliqni Transkript o'zi olib tashlaydi
				said = upto
				kind = "session.output_transcript.delta" if kim == "ai" else "session.input_transcript.delta"
				yield 0, {"type": kind, "event_id": self._id("tr"), "delta": delta, "start_ms": start, "end_ms": start + CHUNK_MS}
			self.t += CHUNK_MS

	def _tool(self, name, args):
		call_id = self._id("call")
		return {"type": "response.event", "event_id": self._id("resp"), "delegation_id": self._id("del"), "event": {
			"type": "response.output_item.done",
			"item": {"type": "function_call", "call_id": call_id, "name": name, "arguments": json.dumps(args, ensure_ascii=False)},
		}}

	def closed_event(self):
		return {"type": "session.closed", "event_id": self._id("closed"), "reason": "close_requested",
		        "usage": {"seconds": self.t // 1000}}


def yurgiz(jarayon, ssenariy, conn, wait=time.sleep, limit_s=300):
	"""Ssenariyni real vaqtda Jarayon'ga beradi; go'shak qo'yilgach session.closed yuboradi."""
	for delay, event in ssenariy:
		if delay:
			wait(delay)
		jarayon.on_event(event)
		jarayon.tick()
		if jarayon.done or conn.hangups:
			break
	waited = 0.0
	while not jarayon.done and waited < limit_s:
		wait(0.2)
		waited += 0.2
		ssenariy.t += 200
		jarayon.on_event({"type": "session.input_audio.append", "audio": _silence(200)})
		jarayon.tick()
		if conn.hangups:
			jarayon.on_event(ssenariy.closed_event())
