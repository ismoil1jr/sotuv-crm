"""Jarayon: sideband hodisalari -> holat, transkript, yozuv, asboblar, go'shakni qo'yish (soxta soat bilan)."""

import base64
import json
import shutil
import tempfile
import unittest
from array import array

from sotuv_crm.ai_qongiroq.asboblar import Asboblar
from sotuv_crm.ai_qongiroq.jarayon import Jarayon, hodisa_qisqa
from sotuv_crm.ai_qongiroq.yozuv import Yozuvchi

KATALOG = [{"kod": "PB-1", "nom": "Panda Books", "narx": 189000, "holat": "bor"}]


class Clock:
	def __init__(self):
		self.t = 100.0

	def __call__(self):
		return self.t


class FakeStore:
	def __init__(self):
		self.fields, self.events, self.listen, self.stop = {}, [], False, False

	def set(self, **fields):
		self.fields.update(fields)

	def publish(self, event, data):
		self.events.append((event, data))

	def listening(self):
		return self.listen

	def stop_requested(self):
		return self.stop

	def now(self):
		return "2026-11-20 10:00:00"


class FakeConn:
	def __init__(self):
		self.sent, self.hangups = [], 0

	def send(self, event):
		self.sent.append(event)

	def hangup(self):
		self.hangups += 1


def audio(ms, value=100):
	return base64.b64encode(array("h", [value] * (24 * ms)).tobytes()).decode()


class Base(unittest.TestCase):
	def setUp(self):
		self.dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.dir, True)
		self.clock, self.store, self.conn = Clock(), FakeStore(), FakeConn()
		self.asboblar = Asboblar(self.store, KATALOG, bugun="2026-11-20")
		self.j = Jarayon(self.store, self.conn, self.asboblar, Yozuvchi(self.dir), salom="Salom ber",
		                 maks_soniya=60, clock=self.clock)
		self.addCleanup(self.j.yozuvchi.close)

	def ev(self, type_, **kw):
		self.j.on_event({"type": type_, **kw})

	def tick(self, seconds=0.0):
		self.clock.t += seconds
		self.j.tick()

	def function_call(self, name, args, call_id="call_1"):
		self.ev("response.event", event_id=f"e_{call_id}", delegation_id="del_1", event={
			"type": "response.output_item.done",
			"item": {"type": "function_call", "call_id": call_id, "name": name, "arguments": json.dumps(args)},
		})


class TestHolat(Base):
	def test_ringing_then_answered_sends_greeting(self):
		self.ev("transport.ringing", event_id="r1")
		self.assertEqual(self.store.fields["holat"], "Jiringlamoqda")
		self.ev("transport.answered", event_id="a1")
		self.assertEqual(self.store.fields["holat"], "Gaplashmoqda")
		self.assertEqual(self.store.fields["javob_berdi"], "2026-11-20 10:00:00")
		greet = self.conn.sent[0]
		self.assertEqual((greet["type"], greet["delegation_id"], greet["content"]), ("session.commentary.append", None, "Salom ber"))

	def test_replayed_event_is_ignored(self):
		self.ev("transport.answered", event_id="a1")
		self.ev("transport.answered", event_id="a1")
		self.assertEqual(len(self.conn.sent), 1)

	def test_failed_call_is_no_answer(self):
		self.ev("transport.failed", event_id="f1", error={"code": "busy_here", "message": "Busy"})
		self.assertEqual(self.store.fields["holat"], "Javob bermadi")
		self.assertIn("busy_here", self.store.fields["xato"])
		self.assertTrue(self.j.ending)

	def test_closed_records_reason_and_usage(self):
		self.ev("session.usage.updated", event_id="u1", usage={"seconds": 42})
		self.ev("session.closed", event_id="c1", reason="remote_hangup", usage={"seconds": 45})
		self.assertTrue(self.j.done)
		self.assertEqual((self.store.fields["tugash_sababi"], self.store.fields["openai_soniya"]), ("remote_hangup", 45))


class TestTranskript(Base):
	def test_deltas_are_published_and_flushed(self):
		self.ev("session.output_transcript.delta", event_id="t1", delta="Assalomu", start_ms=0, end_ms=400)
		self.ev("session.output_transcript.delta", event_id="t2", delta=" alaykum", start_ms=400, end_ms=800)
		self.ev("session.input_transcript.delta", event_id="t3", delta="Va alaykum", start_ms=1200, end_ms=1800)
		gaps = [d for e, d in self.store.events if e == "ai_qongiroq_gap"]
		self.assertEqual([(g["i"], g["kim"], g["yangi"]) for g in gaps], [(0, "ai", True), (0, "ai", False), (1, "mijoz", True)])
		# Har hodisa gapning to'liq matnini olib keladi — sahifa o'rtada ochilsa ham tushib qolgan bo'lak tiklanadi
		self.assertEqual([g["matn"] for g in gaps], ["Assalomu", "Assalomu alaykum", "Va alaykum"])
		self.assertNotIn("transkript", self.store.fields)
		self.tick(2)
		self.assertEqual(self.store.fields["transkript"], "AI: Assalomu alaykum\nMijoz: Va alaykum")
		self.assertEqual(len(json.loads(self.store.fields["gaplar"])), 2)


class TestAsbob(Base):
	def test_function_call_runs_tool_and_continues_response(self):
		self.function_call("manzilni_saqlash", {"viloyat": "Toshkent", "tuman": "Chilonzor tumani", "moljal": "Metro"})
		out, cont = self.conn.sent
		self.assertEqual((out["type"], out["item"]["type"], out["item"]["call_id"]),
		                 ("response.item.create", "function_call_output", "call_1"))
		self.assertTrue(json.loads(out["item"]["output"])["ok"])
		self.assertEqual(cont["type"], "response.create")
		self.assertEqual(self.store.fields["viloyat"], "Toshkent shahri")
		asbob = [d for e, d in self.store.events if e == "ai_qongiroq_asbob"][0]
		self.assertEqual(asbob["asbob"], "manzilni_saqlash")
		self.assertEqual(asbob["maydonlar"]["tuman"], "Chilonzor tumani")

	def test_same_call_id_runs_once(self):
		self.function_call("katalogdan_qidirish", {"soz": "panda"})
		self.function_call("katalogdan_qidirish", {"soz": "panda"})
		self.assertEqual(len(self.conn.sent), 2)

	def test_tool_exception_returns_error_output(self):
		self.function_call("natijani_saqlash", {"natija": "Oladi", "soni": "ikki"})
		self.assertIn("xato", json.loads(self.conn.sent[0]["item"]["output"]))

	def test_backend_usage_is_summed(self):
		for i in (1, 2):
			self.ev("response.event", event_id=f"rc{i}", event={"type": "response.completed",
			                                                     "response": {"usage": {"input_tokens": 1000, "output_tokens": 50}}})
		self.tick(2)
		self.assertEqual((self.store.fields["backend_kirish_token"], self.store.fields["backend_chiqish_token"]), (2000, 100))


class TestTugatish(Base):
	def test_hangs_up_after_goodbye_audio_goes_quiet(self):
		self.ev("transport.answered", event_id="a1")
		self.function_call("qongiroqni_tugatish", {"sabab": "xayrlashdik"})
		self.ev("session.output_audio.delta", delta=audio(500), start_ms=5000, end_ms=5500)
		self.tick(0.5)
		self.assertEqual(self.conn.hangups, 0)  # xayrlashuv hali eshitilmoqda
		self.tick(1.6)
		self.assertEqual(self.conn.hangups, 1)
		self.tick(1)
		self.assertEqual(self.conn.hangups, 1)

	def test_hangs_up_anyway_after_max_wait(self):
		self.function_call("qongiroqni_tugatish", {"sabab": "x"})
		for _ in range(30):
			self.ev("session.output_audio.delta", delta=audio(20), start_ms=0, end_ms=20)
			self.tick(0.5)
		self.assertEqual(self.conn.hangups, 1)

	def test_time_limit_asks_goodbye_then_hangs_up(self):
		self.ev("transport.answered", event_id="a1")
		self.tick(61)
		self.assertEqual(self.conn.sent[-1]["type"], "session.instructions.append")
		self.assertEqual(self.conn.hangups, 0)
		self.tick(21)
		self.assertEqual(self.conn.hangups, 1)

	def test_farewell_text_from_backend_is_not_cut(self):
		# AIQ-2026-00196: tugatishdan keyin backend «Qayta qo‘ng‘iroq qilamiz…» matnini berdi, ovozi boshlanmasdan uzildi («Qay»)
		self.ev("transport.answered", event_id="a1")
		self.function_call("qongiroqni_tugatish", {"sabab": "x"})
		self.ev("session.output_audio.delta", delta=audio(500), start_ms=5000, end_ms=5500)
		self.tick(1.2)
		self.ev("response.event", event_id="t1", delegation_id="del_2",
		        event={"type": "response.output_text.done", "text": "Qayta qo‘ng‘iroq qilamiz. Xayr!"})
		self.tick(1.6)
		self.assertEqual(self.conn.hangups, 0)  # matn hali aytilmagan
		self.tick(1.5)
		self.assertEqual(self.conn.hangups, 1)

	def test_end_is_published_once_for_browser(self):
		# Brauzer sinovi mikrofonni yakuniy saqlashni (8–9 soniya) kutmay, go'shak qo'yilgan zahoti yopadi
		self.ev("transport.answered", event_id="a1")
		self.function_call("qongiroqni_tugatish", {"sabab": "x"})
		self.tick(1.6)
		self.ev("session.closed", event_id="c1", reason="close_requested", usage={"seconds": 5})
		ends = [d for e, d in self.store.events if e == "ai_qongiroq_holat" and d.get("uzildi")]
		self.assertEqual(len(ends), 1)

	def test_remote_close_is_published_for_browser(self):
		self.ev("transport.answered", event_id="a1")
		self.ev("session.closed", event_id="c1", reason="remote_hangup", usage={"seconds": 5})
		self.assertTrue(any(e == "ai_qongiroq_holat" and d.get("uzildi") for e, d in self.store.events))

	def test_long_end_reason_fits_column(self):
		self.function_call("qongiroqni_tugatish", {"sabab": "x" * 300})
		self.ev("session.closed", event_id="c1", reason="close_requested", usage={"seconds": 5})
		self.assertLessEqual(len(self.store.fields["tugash_sababi"]), 140)

	def test_admin_stop(self):
		self.store.stop = True
		self.tick(1.1)
		self.assertEqual(self.conn.hangups, 1)
		self.assertEqual(self.store.fields["tugash_sababi"], "Admin to‘xtatdi")


	def ai(self, matn, at_ms, eid):
		self.ev("session.output_transcript.delta", event_id=eid, delta=matn, start_ms=at_ms, end_ms=at_ms + 400)

	def test_ai_goodbye_without_end_tool_hangs_up_when_quiet(self):
		# Model «Xayr!» deb qongiroqni_tugatish'ni chaqirmasa ham (AIQ-2026-00177) — jimlikdan keyin uziladi
		self.ev("transport.answered", event_id="a1")
		self.ai("Rahmat, buyurtmangiz qabul qilindi.", 1000, "t1")
		self.ev("session.input_transcript.delta", event_id="t2", delta="Bo'pti, xop", start_ms=3000, end_ms=3600)
		self.ai("Xayr!", 4000, "t3")
		self.ev("session.output_audio.delta", delta=audio(400), start_ms=4000, end_ms=4400)
		self.tick(1.5)
		self.assertEqual(self.conn.hangups, 0)  # mijoz yana gapirishi mumkin — biroz kutiladi
		self.tick(0.7)  # AIQ-2026-00199: 4 soniya kutish «go‘shak qo‘yilmayapti» deb sezildi — 2 soniya yetadi
		self.assertEqual(self.conn.hangups, 1)
		self.assertEqual(self.j.sabab, "AI xayrlashdi (avto)")

	def test_customer_speaking_after_goodbye_postpones_hangup(self):
		self.ai("Salomat bo‘ling!", 1000, "t1")
		self.tick(1.5)
		self.ev("session.input_transcript.delta", event_id="t2", delta="Kechirasiz, yana bitta savol", start_ms=4000, end_ms=5000)
		self.tick(3)
		self.assertEqual(self.conn.hangups, 0)
		self.ai("Albatta, eshitaman.", 7000, "t3")  # AI yana gapirdi — xayrlashuv emas edi
		self.tick(10)
		self.assertEqual(self.conn.hangups, 0)

	def test_thanks_or_question_is_not_goodbye(self):
		self.ai("Rahmat, yozib oldim.", 1000, "t1")
		self.tick(10)
		self.ai("Yana savollaringiz bormi? Xayr deysizmi?", 12000, "t2")
		self.tick(10)
		self.assertEqual(self.conn.hangups, 0)

	def test_russian_goodbye_hangs_up(self):
		self.ai("Спасибо за заказ, до свидания!", 1000, "t1")
		self.tick(4.5)
		self.assertEqual(self.conn.hangups, 1)

	def test_customer_goodbye_reply_does_not_restart_wait(self):
		# AIQ-2026-00199: AI «hozircha xayr!» dedi, mijoz «Xayır» (turkcha ı) dedi — kutish qaytadan boshlanmasin
		self.ev("transport.answered", event_id="a1")
		self.ai("Unda kelishdik. Yaxshi, hozircha xayr!", 1000, "t1")
		self.tick(1.5)
		self.ev("session.input_transcript.delta", event_id="t2", delta="Xayır", start_ms=3000, end_ms=3400)
		self.tick(0.6)
		self.assertEqual(self.conn.hangups, 1)

	def test_customer_thanks_after_goodbye_hangs_up_quickly(self):
		self.ev("transport.answered", event_id="a1")
		self.ai("Xayr!", 1000, "t1")
		self.tick(1.0)
		self.ev("session.input_transcript.delta", event_id="t2", delta="Rahmat, xo‘p", start_ms=2000, end_ms=2400)
		self.tick(1.1)
		self.assertEqual(self.conn.hangups, 1)

	def test_customer_question_after_goodbye_gives_ai_time(self):
		self.ev("transport.answered", event_id="a1")
		self.ai("Xayr!", 1000, "t1")
		self.tick(1.0)
		self.ev("session.input_transcript.delta", event_id="t2", delta="Kechirasiz, yetkazish qachon?", start_ms=2000, end_ms=3000)
		self.tick(4.0)
		self.assertEqual(self.conn.hangups, 0)  # AI javob berishga ulgursin
		self.tick(1.5)
		self.assertEqual(self.conn.hangups, 1)  # AI javob bermasa ham osilib qolmaydi

	def test_turkish_letter_goodbye_from_customer_counts(self):
		self.ev("transport.answered", event_id="a1")
		self.ev("session.input_transcript.delta", event_id="m1", delta="Bo‘pti, xayır", start_ms=20000, end_ms=20400)
		self.assertEqual(len([e for e in self.conn.sent if e.get("event_id") == "mijoz_xayr"]), 1)


class TestOvoz(Base):
	def test_audio_recorded_and_streamed_only_when_listening(self):
		self.ev("session.input_audio.append", audio=audio(100))
		self.tick(0.3)
		self.assertFalse([e for e, _ in self.store.events if e == "ai_qongiroq_ovoz"])
		self.store.listen = True
		self.tick(2.1)  # tinglovchi borligi har 2 soniyada tekshiriladi
		self.ev("session.output_audio.delta", delta=audio(100), start_ms=0, end_ms=100)
		self.tick(0.3)
		packets = [d for e, d in self.store.events if e == "ai_qongiroq_ovoz"]
		self.assertEqual(len(packets), 1)
		self.assertEqual((packets[0]["sr"], len(packets[0]["ai"]), packets[0]["mijoz"]), (8000, 1, []))
		path = self.j.finish(f"{self.dir}/r.wav")
		self.assertTrue(path.endswith("r.wav"))


if __name__ == "__main__":
	unittest.main()


class TestHodisaQisqa(unittest.TestCase):
	def test_audio_and_transcript_chunks_are_skipped(self):
		for t in ("session.input_audio.append", "session.output_audio.delta", "session.input_transcript.delta",
		          "session.output_transcript.delta"):
			self.assertIsNone(hodisa_qisqa({"type": t, "audio": "AAAA", "delta": "x"}))

	def test_nested_text_deltas_are_skipped(self):
		self.assertIsNone(hodisa_qisqa({"type": "response.event", "event": {"type": "response.output_text.delta", "delta": "a"}}))

	def test_response_status_and_error_are_kept_short(self):
		ev = {"type": "response.event", "delegation_id": "del_1", "event": {"type": "response.done", "response": {
			"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [{"x": "y" * 5000}]}}}
		s = hodisa_qisqa(ev)
		self.assertIn("incomplete", s)
		self.assertIn("max_output_tokens", s)
		self.assertIn("del_1", s)
		self.assertLessEqual(len(s), 800)


class TestJimQolish(Base):
	"""AIQ-2026-00184/186/187: mijoz gapirdi, model esa 30–80 soniya jim turdi — 5 soniyadan keyin javob so'raladi."""

	def mijoz(self, matn, at_ms, eid):
		self.ev("session.input_transcript.delta", event_id=eid, delta=matn, start_ms=at_ms, end_ms=at_ms + 400)

	def nudges(self):
		return [e for e in self.conn.sent if e["type"] == "session.instructions.append" and e["event_id"].startswith("javob_")]

	def test_silent_ai_after_customer_speech_is_nudged(self):
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Bo‘pti, telefonni qo‘y", 20000, "m1")
		self.tick(4.5)
		self.assertEqual(self.nudges(), [])
		self.tick(1)
		[n] = self.nudges()
		self.assertIsNone(n["delegation_id"])
		self.assertNotIn("eshitilmadi", n["content"])  # AIQ-2026-00198: qaytarishni so'ramaydi, taxmin qilib davom etadi
		self.assertIn("eng ehtimolli ma’nosi", n["content"])

	def test_no_nudge_when_ai_answers(self):
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Ha", 20000, "m1")
		self.tick(2)
		self.ev("session.output_transcript.delta", event_id="o1", delta="Ajoyib", start_ms=22000, end_ms=22400)
		self.tick(6)
		self.assertEqual(self.nudges(), [])

	def test_one_nudge_per_customer_turn(self):
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Ha", 20000, "m1")
		self.tick(5.5)
		self.tick(10)
		self.assertEqual(len(self.nudges()), 1)
		self.mijoz("Ertaga", 40000, "m2")
		self.tick(5.5)
		self.assertEqual(len(self.nudges()), 2)

	def test_no_nudge_while_backend_is_working(self):
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Narxi qancha?", 20000, "m1")
		self.ev("response.event", event_id="r1", delegation_id="del_1", event={"type": "response.created"})
		self.tick(5.5)
		self.assertEqual(self.nudges(), [])

	def test_no_nudge_after_call_is_ending(self):
		self.ev("transport.answered", event_id="a1")
		self.function_call("qongiroqni_tugatish", {"sabab": "x"})
		self.mijoz("Xayr", 20000, "m1")
		self.tick(5.5)
		self.assertEqual(self.nudges(), [])


class TestMijozXayr(Base):
	"""AIQ-2026-00184/190: mijoz «Bo‘pti, telefonni qo‘y» desa ham model sotishda davom etdi."""

	def mijoz(self, matn, at_ms, eid):
		self.ev("session.input_transcript.delta", event_id=eid, delta=matn, start_ms=at_ms, end_ms=at_ms + 400)

	def wrapups(self):
		return [e for e in self.conn.sent if e.get("event_id") == "mijoz_xayr"]

	def test_customer_hangup_phrase_asks_ai_to_wrap_up_once(self):
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Bo‘pti, mikrofonni o‘chir, telefonni qo‘y", 20000, "m1")
		[w] = self.wrapups()
		self.assertEqual(w["type"], "session.instructions.append")
		self.assertIn("tugat", w["content"])
		self.mijoz(" Xayr", 21000, "m2")
		self.assertEqual(len(self.wrapups()), 1)

	def test_russian_goodbye_counts(self):
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Всё, до свидания", 20000, "m1")
		self.assertEqual(len(self.wrapups()), 1)

	def test_ordinary_answer_is_not_goodbye(self):
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Ha, rahmat, ikkita olaman", 20000, "m1")
		self.mijoz("Buyurtmani o‘chirmang", 22000, "m2")
		self.assertEqual(self.wrapups(), [])

	def test_not_sent_when_ai_already_ending(self):
		self.ev("transport.answered", event_id="a1")
		self.function_call("qongiroqni_tugatish", {"sabab": "x"})
		self.mijoz("Xayr", 20000, "m1")
		self.assertEqual(self.wrapups(), [])

	def test_phrase_split_by_ai_speech_still_counts(self):
		# AIQ-2026-00191: AI bir vaqtda gapirgani uchun «Telefonini» va «qo'y» alohida qatorlarga tushdi
		self.ev("transport.answered", event_id="a1")
		self.mijoz("Telefonini", 27000, "m1")
		self.ev("session.output_transcript.delta", event_id="o1", delta="ayta olasizmi?", start_ms=27200, end_ms=27400)
		self.mijoz(" qo'y", 27400, "m2")
		self.assertEqual(len(self.wrapups()), 1)


class TestJimPaket(Base):
	"""AIQ-2026-00192: AI «Xayr!» dedi, lekin OpenAI jim (nol) audio paketlarini yuborib turgani uchun go'shak qo'yilmadi."""

	def test_silent_output_frames_do_not_block_goodbye_hangup(self):
		self.ev("transport.answered", event_id="a1")
		self.ev("session.output_transcript.delta", event_id="o1", delta="Ertaga bog‘lanamiz. Xayr!", start_ms=38000, end_ms=39000)
		for i in range(25):
			self.ev("session.output_audio.delta", delta=audio(200, value=0), start_ms=39000 + i * 200, end_ms=39200 + i * 200)
			self.tick(0.2)
		self.assertEqual(self.conn.hangups, 1)

	def test_silent_frames_after_end_tool_hang_up_quickly(self):
		self.function_call("qongiroqni_tugatish", {"sabab": "x"})
		for i in range(15):
			self.ev("session.output_audio.delta", delta=audio(200, value=0), start_ms=i * 200, end_ms=i * 200 + 200)
			self.tick(0.2)
		self.assertEqual(self.conn.hangups, 1)  # 12 soniya kutilmaydi



class TestJimlik(Base):
	"""AIQ-2026-00195: mijoz tomondan ovoz kelmadi — qo‘ng‘iroq 4 daqiqa osilib turdi. Endi: «Allo» ×2, keyin xayrlashib uziladi."""

	def ai(self, matn, at_ms, eid):
		self.ev("session.output_transcript.delta", event_id=eid, delta=matn, start_ms=at_ms, end_ms=at_ms + 400)

	def allos(self):
		return [e for e in self.conn.sent if e["type"] == "session.instructions.append" and e["event_id"].startswith("allo_")]

	def test_silence_after_ai_asks_if_customer_hears(self):
		self.ev("transport.answered", event_id="a1")
		self.ai("Ikki daqiqa gaplasha olamizmi?", 1000, "o1")
		self.tick(8.5)
		self.assertEqual(self.allos(), [])
		self.tick(1)
		[a] = self.allos()
		self.assertIsNone(a["delegation_id"])
		self.assertIn("eshityapsizmi", a["content"])

	def test_two_prompts_then_goodbye_and_hangup(self):
		self.ev("transport.answered", event_id="a1")
		self.ai("Gaplasha olamizmi?", 1000, "o1")
		self.tick(9.5)
		self.ai("Allo, eshityapsizmi?", 11000, "o2")
		self.tick(9.5)
		self.assertEqual(len(self.allos()), 2)
		self.ai("Allo?", 21000, "o3")
		self.tick(9.5)
		bye = [e for e in self.conn.sent if e.get("event_id") == "jim_xayr"]
		self.assertEqual(len(bye), 1)
		self.assertEqual(self.j.sabab, "Mijoz javob bermadi (jimlik)")
		self.tick(13)
		self.assertEqual(self.conn.hangups, 1)

	def test_prompt_counted_from_nudge_when_model_stays_silent(self):
		self.ev("transport.answered", event_id="a1")
		self.ai("Gaplasha olamizmi?", 1000, "o1")
		self.tick(9.5)
		self.tick(9.5)  # model «Allo» demadi — baribir ikkinchi so'rov
		self.assertEqual(len(self.allos()), 2)

	def test_customer_reply_resets_counter(self):
		self.ev("transport.answered", event_id="a1")
		self.ai("Gaplasha olamizmi?", 1000, "o1")
		self.tick(9.5)
		self.ev("session.input_transcript.delta", event_id="m1", delta="Ha, eshitaman", start_ms=12000, end_ms=12500)
		self.tick(0.5)
		self.ai("Ajoyib!", 13000, "o2")
		self.tick(9.5)
		self.ai("Allo?", 23000, "o3")
		self.tick(9.5)
		self.assertEqual(len(self.allos()), 3)  # hisob qayta boshlandi — yana ikki marta so'raladi
		self.assertFalse(any(e.get("event_id") == "jim_xayr" for e in self.conn.sent))

	def test_not_before_answer_or_while_backend_busy(self):
		self.tick(20)
		self.assertEqual(self.allos(), [])
		self.ev("transport.answered", event_id="a1")
		self.ai("Narxini tekshiryapman", 1000, "o1")
		self.ev("response.event", event_id="r1", delegation_id="del_1", event={"type": "response.created"})
		self.tick(9.5)
		self.assertEqual(self.allos(), [])

	def test_customer_turn_is_left_to_reply_watchdog(self):
		self.ev("transport.answered", event_id="a1")
		self.ai("Gaplasha olamizmi?", 1000, "o1")
		self.tick(1)
		self.ev("session.input_transcript.delta", event_id="m1", delta="Ha", start_ms=3000, end_ms=3400)
		self.tick(12)
		self.assertEqual(self.allos(), [])


class TestLotin(Base):
	"""AIQ-2026-00199: OpenAI mijozning o‘zbekcha gapini turk/ozarbayjon harflari bilan yozdi («hazır», «işlədim»)."""

	def test_customer_line_uses_uzbek_latin_letters(self):
		self.ev("session.input_transcript.delta", event_id="m1", delta="Yox, hazır vaxtım yox, işlədim, çox sağ olun",
		        start_ms=1000, end_ms=2000)
		self.assertEqual(self.j.transkript.lines[0]["matn"], "Yox, hazir vaxtim yox, ishladim, chox sag‘ olun")

	def test_ai_line_is_untouched(self):
		self.ev("session.output_transcript.delta", event_id="o1", delta="Rahmat, ko‘rishguncha", start_ms=1000, end_ms=2000)
		self.assertEqual(self.j.transkript.lines[0]["matn"], "Rahmat, ko‘rishguncha")
