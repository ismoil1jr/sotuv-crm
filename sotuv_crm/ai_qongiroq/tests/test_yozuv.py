"""Yozuv: sideband audio (PCM16 24 kHz) -> stereo WAV (chap — mijoz, o'ng — AI), jonli eshitish uchun 8 kHz."""

import shutil
import tempfile
import unittest
import wave
from array import array

from sotuv_crm.ai_qongiroq.yozuv import Yozuvchi, jonli


def pcm(value, ms, rate=24000):
	return array("h", [value] * (rate * ms // 1000)).tobytes()


def read_wav(path):
	with wave.open(path, "rb") as w:
		params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
		frames = array("h", w.readframes(w.getnframes()))
	return params, list(frames[0::2]), list(frames[1::2])


class TestYozuvchi(unittest.TestCase):
	def setUp(self):
		self.dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.dir, True)

	def test_sides_go_to_their_channels_on_timeline(self):
		y = Yozuvchi(self.dir)
		y.add_input(pcm(1000, 100), at_ms=0)
		y.add_output(pcm(2000, 100), start_ms=50)
		path = y.finish(f"{self.dir}/out.wav")
		params, left, right = read_wav(path)
		self.assertEqual(params, (2, 2, Yozuvchi.RATE))
		self.assertEqual(len(left), Yozuvchi.RATE * 150 // 1000)
		ms = Yozuvchi.RATE // 1000
		self.assertEqual((left[10 * ms], left[120 * ms]), (1000, 0))
		self.assertEqual((right[10 * ms], right[120 * ms]), (0, 2000))

	def test_output_gap_is_silence(self):
		y = Yozuvchi(self.dir)
		y.add_output(pcm(500, 50), start_ms=0)
		y.add_output(pcm(500, 50), start_ms=200)
		_, _, right = read_wav(y.finish(f"{self.dir}/o.wav"))
		ms = Yozuvchi.RATE // 1000
		self.assertEqual((right[20 * ms], right[100 * ms], right[220 * ms]), (500, 0, 500))

	def test_input_chunks_continue_where_previous_ended(self):
		y = Yozuvchi(self.dir)
		y.add_input(pcm(100, 40), at_ms=1000)
		y.add_input(pcm(300, 40))
		y.add_input(pcm(700, 40), at_ms=500)  # orqaga qaytmaydi: oldingisini bosib ketmasin
		_, left, _ = read_wav(y.finish(f"{self.dir}/i.wav"))
		ms = Yozuvchi.RATE // 1000
		self.assertEqual((left[999 * ms], left[1020 * ms], left[1060 * ms], left[1100 * ms]), (0, 100, 300, 700))
		self.assertEqual(y.input_end_ms, 1120)

	def test_no_audio_gives_none(self):
		self.assertIsNone(Yozuvchi(self.dir).finish(f"{self.dir}/x.wav"))


class TestJonli(unittest.TestCase):
	def test_downsamples_24k_to_8k_by_averaging(self):
		data = array("h", [0, 3, 6, 30, 30, 30]).tobytes()
		self.assertEqual(list(array("h", jonli(data))), [3, 30])


if __name__ == "__main__":
	unittest.main()
