"""AI qo'ng'iroq: OpenAI GPT-Live sessiyasi uchun ko'rsatmalar, asboblar va so'rov (POST /v1/live/sessions).

Ikki qatlam (OpenAI "Responses delegation"):
* jonli model (`gpt-live-1`) — mijoz bilan gaplashadi; asbob kerak bo'lganda <|SpawnThinking|> bilan backend'ga beradi;
* backend model (`gpt-6-luna`) — asboblarni chaqiradi (katalog, manzil, natija, tugatish), natijani bizdan oladi va
  jonli modelga mijozga aytadigan qisqa gap qaytaradi.
Frappe'ga bog'liq emas: sozlama va kontekst oddiy lug'at bo'lib keladi (ishchi.py yig'adi).
"""

import re

DEFAULT_LIVE = "gpt-live-1"
DEFAULT_BACKEND = "gpt-6-luna"
DEFAULT_VOICE = "marin"


def e164(raw):
	"""'+1 (415) 555-0100' -> '+14155550100'; 998901234567 -> '+998901234567'. Juda qisqa bo'lsa — None."""
	digits = re.sub(r"\D", "", str(raw or ""))
	return f"+{digits}" if 8 <= len(digits) <= 15 else None


def kamchiliklar(cfg):
	"""Qo'ng'iroq qilish uchun yetishmayotgan sozlamalar (o'zbekcha). Bo'sh ro'yxat — hammasi joyida."""
	out = []
	if not cfg.get("openai_api_kalit"):
		out.append("OpenAI API kalit kiritilmagan")
	if not cfg.get("sip_host"):
		out.append("SIP trunk manzili (Twilio Termination URI) kiritilmagan")
	if not (cfg.get("sip_login") and cfg.get("sip_parol")):
		out.append("SIP login va parol (Twilio Credential List) kiritilmagan")
	if not e164(cfg.get("chiquvchi_raqam")):
		out.append("Chiquvchi raqam (Twilio'dagi raqam, +1… ko'rinishida) noto'g'ri yoki bo'sh")
	return out


def _som(narx):
	return f"{int(narx):,}".replace(",", " ") + " so‘m" if narx else "narxi ko‘rsatilmagan"


def _katalog(items):
	if not items:
		return "(katalog bo‘sh — narx so‘ralsa: «Menejerimiz aniqlab beradi»)"
	return "\n".join(f"- {i['kod']} — {i['nom']} — {_som(i.get('narx'))} — {i.get('holat') or 'bor'}" for i in items)


def _murojaat(ctx):
	tovar = ctx.get("tovar_nomi") or "do‘kon tovarlari"
	manba = f" {ctx['manba']} orqali" if ctx.get("manba") else ""
	izoh = f" Murojaatdagi izoh: «{ctx['izoh']}»." if ctx.get("izoh") else ""
	return f"U{manba} «{tovar}» bo‘yicha murojaat qoldirgan.{izoh}"


def _kirish(ctx):
	"""Ikkala yo'l uchun umumiy: kim, kimga, qaysi tilda va qanday uslubda gapiradi."""
	shop = ctx.get("shop_name") or "do‘kon"
	ism = ctx.get("mijoz_ismi") or "mijoz"
	return f"""Sen «{shop}» do‘konining ovozli AI yordamchisisan. Telefon orqali mijozga o‘zing qo‘ng‘iroq qilyapsan.
Mijozning ismi: {ism}. {_murojaat(ctx)}

Til: o‘zbek tilida gapir — samimiy, adabiy, aniq talaffuz bilan. Mijoz ruscha gapirsa, ruschaga o‘t.
Uslub: qisqa gaplar, bir vaqtda faqat bitta savol. Xushmuomala va xotirjam bo‘l, ortiqcha so‘z qo‘shma.
Mijoz «robotmisiz?» deb so‘rasa, rostini ayt: do‘konning AI yordamchisisan."""


def _tartib(saqla, tekshir):
	"""Suhbat tartibi. OpenAI'da asboblarni backend chaqiradi («saqlat»), Gemini'da model o'zi («saqla»)."""
	return f"""Suhbat tartibi:
1. Salomlash, o‘zingni tanishtir, murojaatini eslat va hozir gaplashishga qulayligini so‘ra. Noqulay bo‘lsa, qachon qayta qo‘ng‘iroq qilishni so‘ra.
2. Qiziqishini aniqla: qaysi tovar va nechta. Narxi yoki borligini so‘rasa, katalogdan {tekshir}.
3. Olmoqchi bo‘lsa, yetkazish manzilini bosqichma-bosqich so‘ra: viloyat yoki shahar, tuman, mahalla, ko‘cha va uy raqami, ko‘p qavatli uy bo‘lsa xonadon raqami, yaqin mo‘ljal. Har javobdan keyin manzilni {saqla}.
4. Manzil to‘liq bo‘lgach, uni mijozga to‘liq o‘qib ber va to‘g‘riligini so‘ra. Tasdiqlasa, tasdiqni {saqla}; tuzatsa, qayta {saqla}.
5. Yakunda menejer buyurtmani tasdiqlash va yetkazish vaqtini aytish uchun bog‘lanishini ayt, natijani {saqla}, xayrlash va qo‘ng‘iroqni tugat.
Mijoz olmasa, sababini qisqa so‘ra, natijani {saqla}, xayrlash va tugat. Operator so‘rasa, menejer qo‘ng‘iroq qilishini ayt va natijani «Keyinroq» qilib {saqla}."""


def _qoshimcha(ctx):
	return f"\n\nQo‘shimcha ko‘rsatma (do‘kon egasidan):\n{ctx['qoshimcha']}" if ctx.get("qoshimcha") else ""


# Asboblarni chaqirish qoidalari — OpenAI backend modeli va Gemini uchun bir xil
ASBOB_QOIDALARI = """- Narx va borlik faqat katalogdan. Ro‘yxatda topilmasa, katalogdan_qidirish chaqir. Ombordagi aniq sonni aytma.
- Mijoz manzilning biror qismini aytsa yoki tuzatsa, manzilni_saqlash chaqir — oldin aytilgan qismlarni ham qo‘shib, hammasini birga yubor. Viloyatni rasmiy yoz («Toshkent shahri», «Samarqand viloyati»), tumanni «Chilonzor tumani» yoki «Chirchiq shahri» ko‘rinishida, raqamlarni raqam bilan.
- manzilni_saqlash natijasida «savollar» bo‘lsa, birinchisini mijozga so‘ra. «ok» bo‘lsa, «toliq» manzilni mijozga o‘qib berib, to‘g‘riligini so‘ra.
- Mijoz o‘qilgan manzilni tasdiqlasa — manzilni_tasdiqlash.
- Natija aniq bo‘lsa — natijani_saqlash: natija «Oladi», «Olmaydi» yoki «Keyinroq». Oladi bo‘lsa tovar_kodi (katalogdagi kod) va soni; Keyinroq bo‘lsa keyingi_qongiroq (YYYY-MM-DD, bugundan keyingi kun); izoh — sabab yoki muhim gap; xulosa — 1–2 gap.
- Xayrlashuv aytilgandan keyin — qongiroqni_tugatish.
- Narx, chegirma, muddatni hech qachon o‘ylab topma. Ma’lumot yo‘q bo‘lsa: «Menejerimiz aniqlab beradi»."""


def live_instructions(ctx):
	return f"""{_kirish(ctx)}

{_tartib("saqlat", "tekshirtir")}

Narx, chegirma, yetkazish muddati va to‘lov haqida faqat do‘kon ma’lumotidan yoki backend javobidan gapir — hech qachon o‘ylab topma.
Do‘kon ma’lumoti: {ctx.get('malumot') or 'berilmagan'}{_qoshimcha(ctx)}

Backchannel policy: Kam backchannel ishlat («ha», «tushunarli»); mijoz gapirayotganda gapiga aralashma.

Interruption policy: Mijoz gapingni bo‘lsa, darhol to‘xta va tingla.

Delegation policy:
Backend tools:
- Katalog: tovar nomi, narxi va borligini tekshiradi.
- Manzil: aytilgan manzil qismlarini saqlaydi va tekshiradi, yetishmagan qismni va to‘liq manzilni qaytaradi.
- Tasdiq: mijoz o‘qib berilgan manzilni tasdiqlaganini saqlaydi.
- Natija: suhbat natijasini (oladi, olmaydi, keyinroq), tovar, soni va qayta qo‘ng‘iroq sanasini CRM’ga yozadi.
- Tugatish: xayrlashgandan keyin qo‘ng‘iroqni tugatadi.

Generate <|SpawnThinking|> when:
- Mijoz narx, borlik yoki tovar haqida so‘rasa.
- Mijoz manzilning biror qismini aytsa yoki tuzatsa.
- Mijoz o‘qib berilgan manzilni tasdiqlasa.
- Suhbat natijasi aniq bo‘lsa: oladi, olmaydi yoki keyinroq.
- Xayrlashib bo‘lgach, qo‘ng‘iroqni tugatish uchun.

Do not generate <|SpawnThinking|> when:
- Salomlashish, oddiy aniqlashtiruvchi savol yoki mijozni tinglash paytida.
- Javob suhbatning o‘zidan ma’lum bo‘lsa.

Generate <|SpawnThinking|> before giving an answer that depends on backend work.
Do not guess the result while waiting."""


def backend_instructions(ctx):
	shop = ctx.get("shop_name") or "do‘kon"
	return f"""Sen telefon suhbatidagi ovozli AI yordamchining backend qismisan. Suhbat konteksti senga beriladi.
Vazifang: kerakli asbobni chaqirish va ovozli yordamchiga mijozga aytiladigan qisqa javob qaytarish (1–2 gap, o‘zbekcha; mijoz ruscha gapirsa — ruscha).

Bugun: {ctx.get('bugun')}. Do‘kon: «{shop}». Mijoz: {ctx.get('mijoz_ismi') or 'nomaʼlum'}. {_murojaat(ctx)}
Do‘kon ma’lumoti (yetkazish, to‘lov, ish vaqti): {ctx.get('malumot') or 'berilmagan'}

Katalog (kod — nom — narx — holat):
{_katalog(ctx.get('katalog'))}

Qoidalar:
{ASBOB_QOIDALARI}
- Javobing mijozga aytiladigan gap: texnik so‘z, JSON yoki kod ishlatma."""


def gemini_instructions(ctx):
	"""Gemini Live uchun: backend qatlami yo'q — bitta model gaplashadi va asboblarni o'zi chaqiradi."""
	return f"""{_kirish(ctx)}

Bugun: {ctx.get('bugun')}.

{_tartib("saqla", "tekshir")}

Do‘kon ma’lumoti (yetkazish, to‘lov, ish vaqti): {ctx.get('malumot') or 'berilmagan'}{_qoshimcha(ctx)}

Katalog (kod — nom — narx — holat):
{_katalog(ctx.get('katalog'))}

Asboblar qoidalari:
{ASBOB_QOIDALARI}
- Asbob ishlayotganda natijasini kut, keyin gapir. Natijani hech qachon o‘ylab topma.
- Mijozga asbob nomi, texnik so‘z, JSON yoki kod aytma.

Mijoz gapingni bo‘lsa, darhol to‘xta va tingla. Kam backchannel ishlat («ha», «tushunarli»), mijoz gapirayotganda aralashma."""


def salom(ctx):
	shop = ctx.get("shop_name") or "do‘kon"
	ism = f", {ctx['mijoz_ismi']}" if ctx.get("mijoz_ismi") else ""
	tovar = ctx.get("tovar_nomi")
	sabab = f"Siz «{tovar}» bo‘yicha murojaat qoldirgan edingiz." if tovar else "Siz do‘konimizga murojaat qoldirgan edingiz."
	return (f"Hozir mijozga o‘zbek tilida salom ber: «Assalomu alaykum{ism}! Men «{shop}» do‘konining AI yordamchisiman. "
	        f"{sabab} Hozir gaplashishga qulaymi?» Shundan keyin jim turib tingla.")


def _obj(properties):
	return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


NULLABLE = {"type": ["string", "null"]}


def _tool(name, description, properties):
	return {"type": "function", "name": name, "description": description, "parameters": _obj(properties), "strict": True}


TOOLS = [
	_tool("katalogdan_qidirish", "Do‘kon katalogidan tovarni nomi yoki kodi bo‘yicha qidiradi: narx va borligini qaytaradi.",
	      {"soz": {"type": "string", "description": "Tovar nomi yoki kodi"}}),
	_tool("manzilni_saqlash",
	      "Yetkazish manzilini saqlaydi va tekshiradi. Hamma ma’lum qismlarni birga yubor. Qaytaradi: ok, yetishmaydi, savollar, toliq.",
	      {
		      "viloyat": {**NULLABLE, "description": "Viloyat yoki «Toshkent shahri»"},
		      "tuman": {**NULLABLE, "description": "Tuman yoki shahar, masalan «Chilonzor tumani»"},
		      "mahalla": {**NULLABLE, "description": "Mahalla / massiv / kvartal"},
		      "kocha": {**NULLABLE, "description": "Ko‘cha nomi"},
		      "uy": {**NULLABLE, "description": "Uy raqami"},
		      "xonadon": {**NULLABLE, "description": "Xonadon (kvartira) raqami"},
		      "moljal": {**NULLABLE, "description": "Yaqin mo‘ljal (do‘kon, maktab, bekat)"},
	      }),
	_tool("manzilni_tasdiqlash", "Mijoz o‘qib berilgan to‘liq manzilni «to‘g‘ri» deb tasdiqladi.", {}),
	_tool("natijani_saqlash", "Suhbat natijasini CRM’ga yozadi.", {
		"natija": {"type": "string", "enum": ["Oladi", "Olmaydi", "Keyinroq"]},
		"tovar_kodi": {**NULLABLE, "description": "Katalogdagi tovar kodi (Oladi bo‘lsa)"},
		"soni": {"type": ["integer", "null"], "description": "Nechta (Oladi bo‘lsa)"},
		"keyingi_qongiroq": {**NULLABLE, "description": "Qayta qo‘ng‘iroq sanasi YYYY-MM-DD (Keyinroq bo‘lsa)"},
		"izoh": {**NULLABLE, "description": "Sabab yoki muhim gap"},
		"xulosa": {"type": "string", "description": "Suhbat xulosasi, 1–2 gap"},
	}),
	_tool("qongiroqni_tugatish", "Xayrlashuv aytilgandan keyin qo‘ng‘iroqni tugatadi.",
	      {"sabab": {"type": "string", "description": "Nega tugatilmoqda, qisqa"}}),
]


def session_payload(cfg, ctx, phone, sdp=None):
	"""POST /v1/live/sessions tanasi. phone — mijoz raqami (998XXXXXXXXX yoki E.164).
	sdp berilsa — brauzer sinovi (WebRTC): mikrofon orqali mijoz o'rnida admin gapiradi, Twilio kerak emas."""
	return {"session": _session(cfg, ctx), "transport": {"type": "webrtc", "sdp": sdp} if sdp else _sip(cfg, phone)}


def _sip(cfg, phone):
	host = (cfg.get("sip_host") or "").strip().removeprefix("sips:").removeprefix("sip:").split(":")[0]
	return {
		"type": "sip",
		"destination": e164(phone),
		"trunk": {
			"provider_url": f"sips:{host}:{int(cfg.get('sip_port') or 5061)}",
			"auth": {"type": "digest", "username": cfg.get("sip_login"), "password": cfg.get("sip_parol")},
			"caller_number": e164(cfg.get("chiquvchi_raqam")),
		},
	}


def _session(cfg, ctx):
	return {
		"model": cfg.get("live_model") or DEFAULT_LIVE,
		"instructions": live_instructions(ctx),
		"input": [{"type": "message", "role": "developer", "content": [{"type": "input_text", "text": salom(ctx)}]}],
		"audio": {"output": {"voice": cfg.get("ovoz") or DEFAULT_VOICE}},
		"store": bool(cfg.get("store")),
		"delegation": {
			"type": "responses",
			"responses": {
				"model": cfg.get("backend_model") or DEFAULT_BACKEND,
				"instructions": backend_instructions(ctx),
				"tools": TOOLS,
				"tool_choice": "auto",
				"parallel_tool_calls": False,
				"max_output_tokens": 1000,
			},
		},
	}
