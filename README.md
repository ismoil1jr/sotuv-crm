## Sotuv CRM

Marketplace’dan ajratilgan sotuv CRM’i (Frappe 16 + ERPNext 16) va **AI qo‘ng‘iroq agenti**.

- **Sotuv**: murojaatlar (Instagram / Meta forma / sayt), Sotuv paneli, menejer qo‘ng‘iroqlari va Gemini tahlili,
  Instagram AI (izoh + Direct), Sotuv nazorati.
- **AI Qongiroq**: AI murojaat qoldirgan mijozga o‘zi qo‘ng‘iroq qiladi (OpenAI GPT-Live + Twilio SIP): qiziqishini
  aniqlaydi, tovar va sonini so‘raydi, yetkazish manzilini to‘liq yig‘ib, mijozga o‘qib tasdiqlatadi. Buyurtmani
  menejer bir tugma bilan tasdiqlaydi. Dizayn: `docs/superpowers/specs/2026-11-20-ai-qongiroq-agent-design.md`.

### Ishga tushirish (call_ai bench)

```bash
cd ~/call_ai
bench start          # MariaDB (3307), redis, web, socketio, ishchilar — hammasi
```

Brauzerda: **http://localhost:8003/desk/ai-qongiroq-agent** (mikrofon faqat `localhost` yoki https’da ishlaydi).
Menyu: **Sotuv → Qo‘ng‘iroq AI agent**.

> Bench’ning o‘z MariaDB’si bor: `127.0.0.1:3307`, ma’lumot `~/call_ai/mariadb`, root paroli
> `~/call_ai/mariadb/ROOT_PASSWORD`. Tizimdagi MariaDB (3306) va marketplace-bench’ga tegilmagan.

### 1-qadam: OpenAI kalit → brauzerdan sinash (Twilio’siz)

1. Sahifada **⚙ Sozlash** → «OpenAI API kalit»ga `sk-…` kalitni qo‘ying → **Saqlash va kalitni tekshirish**.
   Tekshiruv kalit ishlashini va `gpt-live-1` modeliga ruxsat borligini aytadi.
2. **🎙 Brauzerdan sinash** → (ixtiyoriy) murojaatni tanlang → mikrofonga mijoz o‘rnida gapiring.
   AI salom beradi, tovar va manzilni so‘raydi; transkript, manzil kartasi, natija va yozuv shu sahifada jonli
   chiqadi. Brauzer sinovi murojaatga **yozilmaydi**.
3. Kalitsiz ko‘rish uchun — **🧪 Simulyatsiya** (soxta suhbat, ovoz o‘rnida signal).

### 2-qadam: haqiqiy telefon qo‘ng‘irog‘i (Twilio)

1. Twilio akkauntini **upgrade** qiling (trial SIP trunk ishlata olmaydi), AQSh raqami oling (~$1.15/oy) —
   Twilio’da +998 raqam yo‘q.
2. Voice → Settings → **Geo permissions** → Uzbekistan’ni yoqing.
3. Elastic SIP Trunking → Trunk yarating:
   - **Secure Trunking: ENABLED** (TLS + SRTP — OpenAI talabi);
   - Termination → URI (masalan `pandoo.pstn.twilio.com`) va **Credential List** (login + parol);
   - raqamni trunk’ga biriktiring.
4. **⚙ Sozlash** → Twilio bo‘limi: Termination URI, login, parol, chiquvchi raqam (`+1…`).
5. «Telefon qo‘ng‘iroqlari yoqilgan» ✓, rejim **Sinov**, «Sinov raqamlari»ga o‘z raqamingiz → **📞 Qo‘ng‘iroq qilish**.
6. Ishonch hosil bo‘lgach — rejim **Ishchi**, xohlasangiz «Yangi murojaatga avtomatik qo‘ng‘iroq».

### Narx (2026-11)

OpenAI GPT-Live **$0.05/daq** + Twilio → O‘zbekiston **~$0.194/daq** ≈ **$0.25/daq** (+ backend `gpt-6-luna`
tokenlari — juda kam). Brauzer sinovi — faqat OpenAI. Har qo‘ng‘iroqning taxminiy narxi sahifada ko‘rinadi.

### Testlar

```bash
bench --site callai.local run-tests --app sotuv_crm
```

#### License

mit
