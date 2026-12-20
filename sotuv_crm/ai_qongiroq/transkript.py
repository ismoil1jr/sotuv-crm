"""Transkript: sideband `session.input_transcript.delta` (mijoz) va `session.output_transcript.delta` (AI)
bo'laklari gaplarga yig'iladi. OpenAI gap tugaganini bildirmaydi — o'zimiz ajratamiz: so'zlovchi almashsa yoki
o'sha so'zlovchi GAP_MS dan uzoq jim tursa, yangi qator boshlanadi.

Sahna matnlari (2026-12-15 qo'ng'iroqlari: «This call has been completed.», «<no speech>», «{pause}») mijozga
aytiladigan gap emas — saqlanadigan va ko'rsatiladigan matndan olib tashlanadi (toza). Bo'laklar bo'lib kelsa ham
ishlaydi: qator har bo'lakdan keyin butunicha tozalanadi."""

import re

LABEL = {"ai": "AI", "mijoz": "Mijoz"}

SAHNA = re.compile(
	r"(?:\b(?:this|the)\s+call\s+has\s+(?:been\s+)?(?:completed|terminated|ended|disconnected)\b\.?"
	r"|<\s*no[\s_-]*speech\s*>|\{\s*pause\s*\}|\[\s*pause\s*\])",
	re.I,
)


# AIQ-2026-00199: OpenAI mijozning o'zbekcha gapini ko'pincha turk/ozarbayjon harflari bilan yozadi («hazır», «işlədim»)
_LOTIN = str.maketrans({"ı": "i", "İ": "I", "ş": "sh", "Ş": "Sh", "ç": "ch", "Ç": "Ch", "ğ": "g‘", "Ğ": "G‘",
                        "ö": "o‘", "Ö": "O‘", "ü": "u", "Ü": "U", "ə": "a", "Ə": "A"})


def lotin(text):
	"""Turk/ozarbayjon harflarini o'zbek lotin harflariga almashtiradi (bo'laklarda ham ishlaydi: har harf alohida)."""
	return str(text or "").translate(_LOTIN)


def toza(text):
	"""Sahna matnlarini olib tashlaydi; ortiqcha bo'shliqlar bittaga tushadi. Oxirgi bo'shliq qoladi (keyingi bo'lak
	so'z bilan qo'shilmasin), matn faqat sahna matnidan iborat bo'lsa — bo'sh."""
	text = str(text or "")
	if not SAHNA.search(text):
		return text
	out = re.sub(r"[ \t]{2,}", " ", SAHNA.sub(" ", text))
	if not out.strip():
		return ""
	if not text[:1].isspace():
		out = out.lstrip()
	return out if text[-1:].isspace() else out.rstrip()


class Transkript:
	GAP_MS = 1500

	def __init__(self, lines=None):
		self.lines = [dict(line) for line in (lines or [])]

	def add(self, kim, delta, start_ms, end_ms):
		"""Bitta bo'lak. Qaytaradi: (qator indeksi, yangi qatormi) yoki bo'sh bo'lak bo'lsa None."""
		if not delta:
			return None
		start_ms, end_ms = int(start_ms or 0), int(end_ms or start_ms or 0)
		last = self.lines[-1] if self.lines else None
		if last and last["kim"] == kim and start_ms - last["end_ms"] <= self.GAP_MS:
			last["matn"] = toza(last["matn"] + delta)
			last["end_ms"] = max(last["end_ms"], end_ms)
			return len(self.lines) - 1, False
		self.lines.append({"kim": kim, "matn": toza(delta.lstrip()), "start_ms": start_ms, "end_ms": end_ms})
		return len(self.lines) - 1, True

	def matn(self):
		return "\n".join(f"{LABEL.get(line['kim'], line['kim'])}: {line['matn'].strip()}" for line in self.lines
		                 if line["matn"].strip())
