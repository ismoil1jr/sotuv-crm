# AI qo‘ng‘iroq agenti — dizayn

Sana: 2026-11-20 · Holat: qurilmoqda (Abdulloh aka topshirig‘i, Ismoil tanlagan variant: **A**)

## Maqsad

Murojaat (Instagram, Meta forma, sayt) tushgach AI agent mijozga **o‘zi qo‘ng‘iroq qiladi**, o‘zbekcha gaplashadi:
qiziqishini aniqlaydi, tovar va sonini so‘raydi, **yetkazish manzilini to‘liq va tartibli** yig‘ib, mijozga o‘qib
tasdiqlatadi, natijani CRM’ga yozadi. **Buyurtmani menejer bir tugma bilan tasdiqlaydi** (variant A) — AI o‘zi buyurtma
rasmiylashtirmaydi.

Admin «Qo‘ng‘iroq AI agent» sahifasida:
- qo‘ng‘iroqni **jonli kuzatadi**: holat (jiringlamoqda / gaplashmoqda), suhbat matni so‘zma-so‘z, yig‘ilayotgan manzil;
- xohlasa **jonli eshitadi** (mijoz + AI ovozi);
- tugagach **yozuvni** (chap kanal — mijoz, o‘ng — AI) va **transkriptni** ko‘radi;
- qo‘ng‘iroqni istalgan payt to‘xtatadi.

**Bunga kirmaydi:** kiruvchi qo‘ng‘iroqlar, Sales Order yaratish (CRM ajratilgach buyurtma moduli yo‘q — «tasdiqlash»
murojaatni «Buyurtma berdi» qiladi), ovozli pochtani aniqlash.

## Texnologiya

- **OpenAI GPT-Live** (`gpt-live-1`), chiquvchi SIP qo‘ng‘iroq: `POST /v1/live/sessions`, `transport.type = "sip"`.
- **Twilio Elastic SIP Trunking** — telefon tarmog‘iga chiqish (TLS 5061 + SRTP, digest login/parol, caller ID — Twilio’dagi raqam).
- **Sideband WebSocket** `wss://api.openai.com/v1/live/sessions/{id}/attach` — qo‘ng‘iroq holati, transkript
  (`session.input_transcript.delta` / `session.output_transcript.delta`), ikkala tomon ovozi (PCM16 24 kHz) va
  backend vazifalari shu yerdan keladi. Serverga tashqi URL (webhook) kerak emas.
- **Responses delegation** (`gpt-6-luna`): AI asboblarni (function tools) shu orqali chaqiradi; natijani
  `response.item.create` + `response.create` bilan qaytaramiz.

### Ko‘rib chiqilgan yo‘llar

| Yo‘l | + | − |
|---|---|---|
| **GPT-Live SIP + sideband (tanlandi)** | OpenAI o‘zi qo‘ng‘iroq qiladi; audio/transkript sideband’da; jonli eshitish va yozuv bizda | Twilio trunk Opus + `sips:` qabul qilishini sinash kerak |
| Twilio Programmable Voice + Media Streams ↔ OpenAI WebSocket | Hammasi qo‘limizda | Ko‘p kod, kechikish, tashqi URL kerak |
| Client delegation | Har qanday backend | Asbob chaqiruvi struktura bermaydi (faqat «delegatsiya bo‘ldi» signali) |

## Ishlash tartibi

1. «Qo‘ng‘iroq qilish» (sahifadan) yoki avtomatik (yangi murojaat, ish vaqtida) → **AI Qongiroq** hujjati «Navbatda».
2. Fon ishi (`ai_qongiroq` navbati, bitta qo‘ng‘iroq = bitta ishchi): sessiya yaratiladi → sideband ulanadi.
3. Hodisalar: `transport.ringing` → «Jiringlamoqda», `transport.answered` → «Gaplashmoqda» + salomlashish buyrug‘i;
   transkript va audio → hujjat + sahifaga realtime (`frappe.publish_realtime`, hujjat xonasi).
4. Asboblar: `katalogdan_qidirish`, `manzilni_saqlash` (server tekshiradi, yetishmagan qismni qaytaradi),
   `manzilni_tasdiqlash`, `natijani_saqlash`, `qongiroqni_tugatish` (xayrlashuv ovozi tugagach `hangup`).
5. `session.closed` → yozuv (OpenAI `store` yozuvi, bo‘lmasa sideband’dan yig‘ilgani), transkript, narx;
   murojaatga natija + Menejer Xulosasi («🤖 AI qo‘ng‘iroq»).
6. Menejer «Buyurtmani tasdiqlash» → murojaat «Buyurtma berdi», tovar / soni / manzil murojaatga yoziladi.

## Manzil

Qismlar: viloyat (14 tadan biri, rus/kirill/lotin variantlari tanilinadi) · tuman yoki shahar · mahalla · ko‘cha · uy ·
xonadon · mo‘ljal. Majburiy: viloyat, tuman/shahar va (ko‘cha + uy) yoki mo‘ljal. To‘liq ko‘rinish:
«Toshkent shahri, Chilonzor tumani, Bunyodkor mahallasi, Qatortol ko‘chasi, 12-uy, 45-xonadon (mo‘ljal: …)» +
Yandex xarita havolasi. AI manzilni mijozga o‘qib beradi, «ha» desa — tasdiqlangan.

## Xavfsizlik va cheklovlar

- **Sinov rejimi** (standart): faqat ruxsat etilgan raqamlarga qo‘ng‘iroq. «Ishchi» rejim — hammaga.
- Ish vaqti (09:00–20:00), bir vaqtda qo‘ng‘iroqlar soni, maksimal davomiylik (8 daqiqa).
- Sessiya yaratish **qayta urinilmaydi** (OpenAI: har so‘rov — yangi qo‘ng‘iroq).
- AI o‘zini «do‘konning AI yordamchisi» deb tanishtiradi; narx/muddatni o‘ylab topmaydi (faqat katalogdan).
- **Simulyatsiya**: kalitlarsiz sahifani sinash uchun soxta suhbat (murojaatga yozilmaydi, ro‘yxatda belgilanadi).

## Narx (2026-11 holati)

OpenAI GPT-Live $0.05/daq + Twilio O‘zbekistonga ~$0.194/daq ≈ **$0.25/daq** (+ backend `gpt-6-luna` tokenlari — juda kam).
Twilio’da +998 raqam yo‘q — AQSh raqami ($1.15/oy) caller ID bo‘ladi. Trial akkaunt SIP trunk ishlata olmaydi.

## Ochiq savollar (sinovda aniqlanadi)

- `gpt-live-1` o‘zbekchani qanchalik yaxshi gapiradi (rasmiy ovozlar ro‘yxatida o‘zbek yo‘q).
- Twilio termination `sips:` Request-URI va Opus kodekni qabul qiladimi.
- Mijozlar chet el (AQSh) raqamidan kelgan qo‘ng‘iroqni ko‘taradimi — mahalliy SIP operator kerak bo‘lishi mumkin.
