"""Transkript: sideband `session.input_transcript.delta` (mijoz) va `session.output_transcript.delta` (AI)
bo'laklari gaplarga yig'iladi. OpenAI gap tugaganini bildirmaydi — o'zimiz ajratamiz: so'zlovchi almashsa yoki
o'sha so'zlovchi GAP_MS dan uzoq jim tursa, yangi qator boshlanadi."""

LABEL = {"ai": "AI", "mijoz": "Mijoz"}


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
			last["matn"] += delta
			last["end_ms"] = max(last["end_ms"], end_ms)
			return len(self.lines) - 1, False
		self.lines.append({"kim": kim, "matn": delta.lstrip(), "start_ms": start_ms, "end_ms": end_ms})
		return len(self.lines) - 1, True

	def matn(self):
		return "\n".join(f"{LABEL.get(line['kim'], line['kim'])}: {line['matn'].strip()}" for line in self.lines)
