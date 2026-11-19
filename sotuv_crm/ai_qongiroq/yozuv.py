"""Qo'ng'iroq yozuvi sideband'dagi audio'dan yig'iladi (OpenAI'ning `store` yozuvi bo'lmasa ham ishlaydi).

Sideband ikkala tomonni PCM16LE 24 kHz mono qilib beradi:
* `session.input_audio.append` — mijoz ovozi, vaqt belgisi yo'q, uzluksiz oqim (bo'laklar ketma-ket);
* `session.output_audio.delta` — AI ovozi, `start_ms` bilan (tushib qolgan bo'laklar o'rni — jimlik).
Bo'laklar diskdagi ikki faylga vaqt chizig'idagi o'rniga yoziladi (bo'shliq — nol, ya'ni jimlik), oxirida
stereo WAV: chap kanal — mijoz, o'ng — AI, RATE (12 kHz) — telefon ovozi uchun yetarli, hajm 4 baravar kichik.
"""

import os
import sys
import wave
from array import array

SRC_RATE = 24000
BYTES = 2  # PCM16


def _samples(data):
	a = array("h", data[: len(data) - len(data) % BYTES])
	if sys.byteorder == "big":
		a.byteswap()
	return a


def _bytes(a):
	if sys.byteorder == "big":
		a = array("h", a)
		a.byteswap()
	return a.tobytes()


def _shrink(a, factor):
	"""Har `factor` ta namunaning o'rtachasi (oddiy past chastota filtri + kamaytirish)."""
	parts = [a[i::factor] for i in range(factor)]
	n = min(len(p) for p in parts)
	return array("h", (sum(vals) // factor for vals in zip(*(p[:n] for p in parts))))


def jonli(data):
	"""Jonli eshitish uchun: 24 kHz -> 8 kHz PCM16LE (tarmoq va brauzer uchun 3 baravar yengil)."""
	return _bytes(_shrink(_samples(data), 3))


class Yozuvchi:
	RATE = 12000

	def __init__(self, papka):
		os.makedirs(papka, exist_ok=True)
		self.paths = {"in": os.path.join(papka, "mijoz.pcm"), "out": os.path.join(papka, "ai.pcm")}
		self.files = {k: open(p, "w+b") for k, p in self.paths.items()}
		self.input_end = None  # namuna (24 kHz) — mijoz oqimining hozirgi oxiri

	@property
	def input_end_ms(self):
		return (self.input_end or 0) * 1000 // SRC_RATE

	def add_input(self, data, at_ms=None):
		"""Mijoz bo'lagi. at_ms — birinchi bo'lak vaqt chizig'idagi o'rni; keyingilari oldingisidan keyin ulanadi
		(orqaga qaytmaydi — yozilganni bosib ketmasin). Qaytaradi: bo'lak boshlanishi (ms)."""
		start = self.input_end if self.input_end is not None else 0
		if at_ms is not None:
			start = max(start, int(at_ms) * SRC_RATE // 1000)
		self._write("in", start, data)
		self.input_end = start + len(data) // BYTES
		return start * 1000 // SRC_RATE

	def add_output(self, data, start_ms):
		self._write("out", int(start_ms) * SRC_RATE // 1000, data)

	def _write(self, side, sample, data):
		f = self.files[side]
		f.seek(sample * BYTES)
		f.write(data[: len(data) - len(data) % BYTES])

	def finish(self, path):
		"""Stereo WAV yoziladi va yo'li qaytadi; audio umuman bo'lmasa — None. Vaqtinchalik fayllar o'chadi."""
		sides = []
		for key in ("in", "out"):
			f = self.files[key]
			f.flush()
			f.seek(0)
			sides.append(_shrink(_samples(f.read()), SRC_RATE // self.RATE))
		self.close()
		length = max(len(s) for s in sides)
		if not length:
			return None
		for s in sides:
			s.extend([0] * (length - len(s)))
		stereo = array("h", bytes(length * 2 * BYTES))
		stereo[0::2], stereo[1::2] = sides
		with wave.open(path, "wb") as w:
			w.setnchannels(2)
			w.setsampwidth(BYTES)
			w.setframerate(self.RATE)
			w.writeframes(_bytes(stereo))
		return path

	def close(self):
		for key, f in self.files.items():
			if not f.closed:
				f.close()
			if os.path.exists(self.paths[key]):
				os.remove(self.paths[key])
