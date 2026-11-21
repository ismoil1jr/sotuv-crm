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

### Taqqoslash: Gemini bilan sinash (ixtiyoriy)

OpenAI o‘zbek tilini rasman qo‘llamaydi, Google Gemini Live (`gemini-3.8-live`) esa qo‘llaydi. O‘zbekcha sifatini
solishtirish uchun xuddi shu ko‘rsatma va asboblar bilan Gemini’ni brauzerda sinash mumkin.

1. aistudio.google.com → **API Keys** → kalit yarating (`AIza…`). Gemini hisobida kredit bo‘lishi kerak
   (Billing → Credit balance).
2. **⚙ Sozlash** → «Gemini — o‘zbekcha sifatini taqqoslash uchun» → kalitni qo‘ying → **Saqlash**.
   Ovozni o‘zgartirish mumkin: Kore, Aoede, Leda, Zephyr (ayol); Puck, Charon, Orus, Fenrir (erkak).
3. **🎙 Gemini bilan sinash** → mijoz o‘rnida gapiring (**quloqchin bilan** — aks holda AI o‘z ovozini eshitib,
   gapini bo‘lishi mumkin). Transkript, manzil, natija va yozuv (chap — siz, o‘ng — AI) OpenAI sinovidagidek chiqadi.

Qanday ishlaydi: Gemini’da SIP va sideband yo‘q — brauzer Gemini’ga WebSocket bilan o‘zi ulanadi. API kalit
brauzerga chiqmaydi: server bir martalik token yaratadi va ko‘rsatma hamda asboblarni tokenga qulflaydi.
Asboblar (katalog, manzil, natija) serverda bajariladi. Bu faqat brauzer sinovi: telefon orqali Gemini uchun
ochiq internetdagi server (Twilio Media Streams ↔ server ↔ Gemini) kerak bo‘ladi.

Narx: ~$0.005/daq kirish + $0.018/daq chiqish (har navbatda butun suhbat qayta hisoblanadi — amalda
~$0.05/daq atrofida). Taxminiy narx tokenlar bo‘yicha sahifada ko‘rinadi.

### 2-qadam: haqiqiy telefon qo‘ng‘irog‘i (Twilio)

1. twilio.com’da ro‘yxatdan o‘ting va akkauntni **Upgrade** qiling (karta, kamida $20). Trial akkaunt faqat
   tasdiqlangan raqamlarga qo‘ng‘iroq qiladi, SIP trunk esa unda ishlamasligi mumkin.
   Ro‘yxatdan o‘tishda SMS kelmasa — «Receive code via voice call» yoki boshqa operator raqami.
2. Twilio Console → **Account Info**: Account SID (AC…) va Auth Token’ni nusxalang.
3. Sahifada **⚙ Sozlash** → «2. Twilio» → SID va Token → **⚡ Twilio’ni avtomatik sozlash**. Tugma o‘zi:
   - O‘zbekistonga qo‘ng‘iroq ruxsatini yoqadi (Geo permissions);
   - SIP login-parol ro‘yxatini va **Secure** (TLS + SRTP) SIP trunk’ni yaratadi va ularni bog‘laydi;
   - akkauntdagi raqamni chiquvchi raqam qiladi; raqam yo‘q bo‘lsa, so‘rab, AQSh raqamini sotib oladi (~$1.15/oy);
   - SIP maydonlarini to‘ldiradi. Qayta bosish xavfsiz: mavjud trunk qayta ishlatiladi, faqat parol yangilanadi.
4. «Telefon qo‘ng‘iroqlari yoqilgan» ✓, rejim **Sinov**, «Sinov raqamlari»ga o‘z raqamingiz → **📞 Qo‘ng‘iroq qilish**.
5. Ishonch hosil bo‘lgach — rejim **Ishchi**, xohlasangiz «Yangi murojaatga avtomatik qo‘ng‘iroq».

> Hali haqiqiy akkauntda sinalmagan: Twilio OpenAI’ning `sips:` (TLS) chaqiruvini qabul qilishi. Twilio hujjatida
> chiquvchi TLS uchun `sips:` sxemasi aniq yozilmagan; muammo bo‘lsa — trunk’ning Termination loglarini ko‘ring.

### Narx (2026-11)

OpenAI GPT-Live **$0.05/daq** + Twilio → O‘zbekiston **~$0.194/daq** ≈ **$0.25/daq** (+ backend `gpt-6-luna`
tokenlari — juda kam). Brauzer sinovi — faqat OpenAI. Har qo‘ng‘iroqning taxminiy narxi sahifada ko‘rinadi.

### Testlar

```bash
bench --site callai.local run-tests --app sotuv_crm
```

#### License

mit
