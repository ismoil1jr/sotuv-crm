"""Transkript: sideband'dagi bo'lak-bo'lak matn (delta) gaplarga yig'iladi."""

import unittest

from sotuv_crm.ai_qongiroq.transkript import Transkript


class TestTranskript(unittest.TestCase):
	def test_same_speaker_deltas_join_into_one_line(self):
		t = Transkript()
		self.assertEqual(t.add("ai", "Assalomu", 0, 400), (0, True))
		self.assertEqual(t.add("ai", " alaykum!", 400, 900), (0, False))
		self.assertEqual(t.lines[0]["matn"], "Assalomu alaykum!")
		self.assertEqual((t.lines[0]["start_ms"], t.lines[0]["end_ms"]), (0, 900))

	def test_speaker_change_starts_new_line(self):
		t = Transkript()
		t.add("ai", "Qulaymi?", 0, 500)
		self.assertEqual(t.add("mijoz", " Ha, qulay", 800, 1500), (1, True))
		self.assertEqual(t.lines[1], {"kim": "mijoz", "matn": "Ha, qulay", "start_ms": 800, "end_ms": 1500})

	def test_long_pause_starts_new_line_for_same_speaker(self):
		t = Transkript()
		t.add("mijoz", "Bir daqiqa", 0, 600)
		self.assertEqual(t.add("mijoz", "Mana keldim", 600 + Transkript.GAP_MS + 1, 9000), (1, True))

	def test_text_has_speaker_labels(self):
		t = Transkript()
		t.add("ai", "Salom", 0, 300)
		t.add("mijoz", "Salom", 500, 800)
		self.assertEqual(t.matn(), "AI: Salom\nMijoz: Salom")

	def test_restored_lines_continue(self):
		t = Transkript([{"kim": "ai", "matn": "Salom", "start_ms": 0, "end_ms": 300}])
		self.assertEqual(t.add("ai", " qalaysiz", 300, 700), (0, False))
		self.assertEqual(t.lines[0]["matn"], "Salom qalaysiz")

	def test_empty_delta_ignored(self):
		t = Transkript()
		self.assertIsNone(t.add("ai", "", 0, 10))
		self.assertEqual(t.lines, [])


if __name__ == "__main__":
	unittest.main()
