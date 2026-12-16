"""Gemini Live (Google) — brauzer sinovi uchun: setup (ko'rsatma, asboblar, ovoz) va bir martalik token.

Gemini'da OpenAI'dagi kabi SIP va sideband yo'q: brauzer WebSocket bilan o'zi ulanadi. API kalit brauzerga
chiqmaydi — server bir martalik token yaratadi va butun setup'ni (ko'rsatma, asboblar) tokenga qulflaydi, shuning
uchun brauzer yuboradigan setup e'tiborsiz qoladi. Frappe'ga bog'liq emas; HTTP testlarda soxtasi bilan.

Hujjatlar (2026-11 tekshirilgan, aistudio.google.com/docs/live-api):
* token: POST v1beta/auth_tokens (x-goog-api-key), javobdagi "name" = "auth_tokens/…"; bidiGenerateContentSetup
  berilib fieldMask bo'sh bo'lsa — setup to'liq tokendan olinadi;
* ulanish: …v1beta.GenerativeService.BidiGenerateContentConstrained?access_token=<token>;
* ovoz: kirish 16 kHz PCM16, chiqish 24 kHz PCM16; o'zbek tili (uz) rasmiy ro'yxatda;
* languageCode (speechConfig) native audio modelda qo'llanmaydi — til ko'rsatmada qat'iy aytiladi;
* realtimeInputConfig.automaticActivityDetection va inputAudioTranscription.languageCodes — API reference'da hujjatlangan;
* realtimeInputConfig.activityHandling = NO_INTERRUPTION — «The model's response will not be interrupted» (2026-12-15
  aistudio.google.com/api-reference/live tekshirilgan; standart START_OF_ACTIVITY_INTERRUPTS = «barge in»).
"""

import datetime

import requests

from sotuv_crm.ai_qongiroq import eshitish, korsatma

DEFAULT_MODEL = "gemini-3.8-live"
DEFAULT_VOICE = "Kore"
# Oqimli eshitish (ASR): mikrofon uzluksiz yuboriladi, qisman (interimInputTranscription) va yakuniy
# (inputTranscription + generationComplete) matn qaytadi. 2026-12-14 haqiqiy chaqiruvda tekshirilgan: bir martalik token
# (auth_tokens + qulflangan setup) shu modellar bilan ishlaydi; gemini-transcribe-live-1 ba'zan yakuniy matnni qisqa beradi.
DEFAULT_OQIM_MODEL = "gemini-3.5-transcribe-live"
OQIM_OFF = ("off", "yoq", "yo‘q", "-")
TOKEN_URL = "https://generativelanguage.googleapis.com/v1beta/auth_tokens"
WS_URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained"
BILLING = "https://aistudio.google.com/billing"
# Paid tier, $ / 1M token (audio): kirish 3, chiqish 12 (≈ $0.005 va $0.018 daqiqasiga)
KIRISH_NARX, CHIQISH_NARX = 3.0, 12.0
TIL = ("LANGUAGE: Default Uzbek (Latin script). If the customer says a full, clear sentence in Russian or English, or asks "
       "for that language, answer in that language and keep it until the customer switches again. A single foreign word "
       "or an unclear sound (e.g. \"Hola\", \"tutti\") is noise, not a language switch: do not answer its content, ask "
       "to repeat in the current language (at most twice in a row), then continue with your previous question. Never tell "
       "the customer you cannot speak Russian or English. Never speak Spanish, Italian, Portuguese or any other language. "
       "Product names and prices stay exactly as in the catalog.")
# Fon ovozlari va qisqa shovqin suhbatni ochmasin; mijoz gapirsa ham AI gapini oxirigacha aytadi (NO_INTERRUPTION)
VAD = {"automaticActivityDetection": {"startOfSpeechSensitivity": "START_SENSITIVITY_LOW",
                                      "prefixPaddingMs": 300, "silenceDurationMs": 800},
       "activityHandling": "NO_INTERRUPTION"}
# AudioTranscriptionConfig.languageCodes — BCP-47 ishora (API reference); bo'lmasa avtomatik aniqlash «Hola», «tutti» beradi.
# O'zbekcha (lotin), ruscha va inglizcha — S7a: faqat o'zbekcha mijozlarni qochiradi
KIRISH_TIL = ["uz", "ru", "en"]
# «Aniq» rejim: mijoz gapini Gemini Flash yozadi (eshitish.py), Live'ga tayyor matn keladi. [TIZIM] — sahifaning
# ko'rsatmasi (masalan, AI gapirayotganda mijoz gapirib qolsa: «eshitmay qoldim» deyish), mijozning gapi emas
MATN_KIRISH = ("The customer's words reach you as already-transcribed TEXT messages (not audio): treat each message as "
               "exactly what the customer said and answer it. You never hear the customer's voice yourself. "
               "A message that starts with [TIZIM] is an instruction from the system, not the customer's words: "
               "follow it exactly and say only what it asks.")


class GeminiError(Exception):
	pass


def _schema(node):
	"""OpenAI JSON Schema (korsatma.TOOLS) -> Gemini Schema: tur katta harfda, ["string", "null"] -> nullable,
	additionalProperties yo'q, required — faqat null bo'la olmaydigan maydonlar."""
	t = node.get("type")
	nullable = isinstance(t, list) and "null" in t
	if isinstance(t, list):
		t = next(x for x in t if x != "null")
	out = {"type": t.upper()}
	if nullable:
		out["nullable"] = True
	for k in ("description", "enum"):
		if k in node:
			out[k] = node[k]
	if t == "array" and node.get("items"):
		out["items"] = _schema(node["items"])
	if t == "object":
		props = node.get("properties") or {}
		out["properties"] = {k: _schema(v) for k, v in props.items()}
		required = [k for k in node.get("required") or [] if not out["properties"][k].get("nullable")]
		if required:
			out["required"] = required
	return out


def tools():
	out = []
	for tool in korsatma.TOOLS:
		decl = {"name": tool["name"], "description": tool["description"], "behavior": "BLOCKING"}
		if (tool.get("parameters") or {}).get("properties"):
			decl["parameters"] = _schema(tool["parameters"])
		out.append(decl)
	return out


def _model(cfg):
	model = (cfg.get("gemini_model") or DEFAULT_MODEL).strip()
	return model if model.startswith("models/") else f"models/{model}"


def setup(cfg, ctx):
	"""BidiGenerateContentSetup (WebSocket'dagi "setup" xabari ichidagisi) — tokenga qulflanadi.
	«Aniq» rejimda (standart) mikrofon audiosi Live'ga yuborilmaydi: inputAudioTranscription so'ralmaydi, VAD
	o'zgarishsiz qoladi (audio kelmasa ishga tushmaydi; matn navbati clientContent turnComplete bilan javob oldiradi)."""
	aniq = eshitish.rejim(cfg) == "aniq"
	out = {
		"model": _model(cfg),
		"generationConfig": {
			"responseModalities": ["AUDIO"],
			"speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": (cfg.get("gemini_ovoz") or DEFAULT_VOICE).strip()}}},
		},
		"systemInstruction": {"parts": [{"text": f"{korsatma.gemini_instructions(ctx)}\n\n{TIL}" + (f"\n\n{MATN_KIRISH}" if aniq else "")}]},
		"tools": [{"functionDeclarations": tools()}],
		"realtimeInputConfig": VAD,
		"outputAudioTranscription": {},
	}
	if not aniq:
		out["inputAudioTranscription"] = {"languageCodes": KIRISH_TIL}
	return out


def oqim_model(cfg):
	"""Sozlamadan oqimli eshitish modeli; None — o'chirilgan («off»)."""
	m = ((cfg or {}).get("gemini_oqim_model") or DEFAULT_OQIM_MODEL).strip()
	if m.lower() in OQIM_OFF:
		return None
	return m if m.startswith("models/") else f"models/{m}"


def oqim_setup(cfg):
	"""Transkripsiya sessiyasi setup'i (tokenga qulflanadi): faqat matn chiqishi, o'zbek/rus/ingliz eshitish. Ko'rsatma/asbob
	yo'q. «Aniq» rejimda bu faqat ekrandagi jonli (qisman) matn va zaxira: Live'ga boradigan matnni Gemini Flash yozadi."""
	m = oqim_model(cfg)
	if not m:
		return None
	return {"model": m, "generationConfig": {"responseModalities": ["TEXT"]},
	        "inputAudioTranscription": {"languageCodes": KIRISH_TIL}}


def mijoz_setup(full):
	"""Brauzer yuboradigan setup: token butun setup'ni qulflagani uchun faqat model."""
	return {"model": full["model"]}


def _rfc3339(dt):
	return dt.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _xato(r):
	try:
		err = (r.json() or {}).get("error") or {}
	except ValueError:
		err = {}
	msg = err.get("message") or (r.text or "")[:200]
	reasons = " ".join(str(d.get("reason") or "") for d in err.get("details") or [] if isinstance(d, dict))
	if r.status_code in (401, 403) or "API_KEY_INVALID" in reasons or "API key not valid" in msg:
		return "Gemini API kaliti noto‘g‘ri yoki unga ruxsat yo‘q (aistudio.google.com → API Keys)"
	if r.status_code == 429:
		return f"Gemini limiti yoki krediti tugagan: {BILLING} — balansni tekshiring ({msg})"
	return f"Gemini xatosi ({r.status_code}): {msg}"


def token(api_key, full_setup, http=None, now=None):
	"""Bir martalik token: 2 daqiqa ichida ulanish kerak, sessiya 30 daqiqagacha. Qaytaradi: "auth_tokens/…"."""
	now = now or datetime.datetime.now(datetime.timezone.utc)
	body = {
		"uses": 1,
		"expireTime": _rfc3339(now + datetime.timedelta(minutes=30)),
		"newSessionExpireTime": _rfc3339(now + datetime.timedelta(minutes=2)),
		"bidiGenerateContentSetup": full_setup,
	}
	try:
		r = (http or requests).post(TOKEN_URL, headers={"x-goog-api-key": api_key}, json=body, timeout=(10, 30))
	except requests.RequestException as e:
		raise GeminiError(f"Gemini’ga ulanib bo‘lmadi: {e.__class__.__name__}") from e
	if r.status_code // 100 != 2:
		raise GeminiError(_xato(r))
	name = (r.json() or {}).get("name") or ""
	if not name.startswith("auth_tokens/"):
		raise GeminiError("Gemini token qaytarmadi")
	return name


def narx(kirish_token, chiqish_token):
	"""Taxminiy $: audio tokenlar narxida (transkript matni ham shu narxda — biroz ortig'i bilan)."""
	def num(v):
		try:
			return max(0, int(v or 0))
		except (TypeError, ValueError):
			return 0

	return round(num(kirish_token) / 1e6 * KIRISH_NARX + num(chiqish_token) / 1e6 * CHIQISH_NARX, 4)
