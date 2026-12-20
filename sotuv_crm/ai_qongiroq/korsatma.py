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


_HARF = re.compile(r"^[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ‘’ʻʼ`'\-]+$")
_ISM_BELGI = "‘’ʻʼ`'"
# Ism o'rniga yozilib qoladigan keraksiz so'zlar (lotin/kirill, apostrofsiz solishtiriladi)
_ISM_CHIQINDI = {
	"test", "tester", "testing", "тест", "mijoz", "mijozim", "klient", "клиент", "client", "customer", "nomalum", "noma lum",
	"неизвестно", "unknown", "user", "admin", "administrator", "guest", "mehmon", "nom", "ism", "name", "ismi", "yoq", "yo q",
	"net", "нет", "no", "none", "null", "nan", "na", "asd", "qwe", "qwerty", "abc", "xyz", "lead", "kontakt", "contact",
	"anonim", "anonymous", "bot", "sinov", "brauzer", "sotuv",
}


def toza_ism(ism):
	"""Mijoz ismi haqiqiy ism bo'lsa tozalab qaytaradi, aks holda None (salomda «hurmatli mijoz»). Telefon raqam, raqam,
	@, havola, emoji/belgi, bitta harf, 1–3 so'zdan ortiq gap, «test»/«mijoz» kabi chiqindi so'zlar — rad etiladi."""
	text = re.sub(r"\s+", " ", str(ism or "")).strip()
	if not (2 <= len(text) <= 30):
		return None
	words = text.split(" ")
	if len(words) > 3:
		return None
	for w in words:
		if not _HARF.match(w) or not re.search(r"[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ]", w):
			return None
		core = w.strip("-" + _ISM_BELGI)
		if len(core) < 2 and len(words) == 1:
			return None
		if re.search(r"(.)\1{2,}", core.lower()):  # «aaa», «ooooo»
			return None
	fold = re.sub(r"[‘’ʻʼ`'\-]", "", text.lower())
	if fold in _ISM_CHIQINDI or any(re.sub(r"[‘’ʻʼ`'\-]", "", w.lower()) in _ISM_CHIQINDI for w in words):
		return None
	return text


def _ism(ctx):
	"""Murojaat uchun faqat ism, bosh harf bilan: «ismoil erkinov» -> «Ismoil» (AIQ-2026-00199: to'liq ism robotdek)."""
	ism = toza_ism(ctx.get("mijoz_ismi"))
	if not ism:
		return None
	w = ism.split(" ")[0]
	return w[:1].upper() + w[1:].lower()


def _som(narx):
	return f"{int(narx):,}".replace(",", " ") + " so‘m" if narx else "narxi ko‘rsatilmagan"


def _katalog(items):
	if not items:
		return "(katalog bo‘sh — narx so‘ralsa: «Menejerimiz aniqlab beradi»)"
	return "\n".join(
		f"- {i['kod']} — {i['nom']} — {_som(i.get('narx'))} — {i.get('holat') or 'bor'}" + (f" — {i['toifa']}" if i.get("toifa") else "")
		for i in items
	)


def _kes(text, n):
	text = " ".join(str(text or "").split())
	if len(text) <= n:
		return text
	return (text[:n].rsplit(" ", 1)[0] or text[:n]).rstrip(" ,;.:-") + "…"


def karta_matni(karta):
	"""Mijoz qiziqqan tovarning to'liq kartasi (tovar_ai.karta) — prompt uchun. Uzun matnlar kesiladi; bo'sh maydon yozilmaydi."""
	if not karta:
		return ""
	lines = [f"- Kod: {karta.get('kod')}", f"- Nomi: {karta.get('nom')}", f"- Narxi: {_som(karta.get('narx'))}",
	         f"- Holati: {karta.get('holat') or 'bor'}"]
	if karta.get("toifa"):
		lines.append(f"- Toifa: {karta['toifa']}")
	if karta.get("tavsif"):
		lines.append(f"- Tavsif: {_kes(karta['tavsif'], 700)}")
	if karta.get("afzalliklar"):
		lines.append("- Afzalliklari: " + "; ".join(_kes(a, 160) for a in karta["afzalliklar"][:8]))
	if karta.get("variantlar"):
		lines.append(f"- O‘lcham / rang / variantlar: {_kes(karta['variantlar'], 200)}")
	if karta.get("rasm"):
		lines.append(f"- Rasmda ko‘rinishi (rasmdan tasvirlangan): {_kes(karta['rasm'], 600)}")
	return "\n".join(lines)


def _karta(ctx):
	"""Instruktsiyalarga qo'shiladigan blok: mijoz qiziqqan tovarning kartasi (bo'lsa)."""
	text = karta_matni(ctx.get("tovar_karta"))
	if not text:
		return ""
	return ("\n\nMijoz qiziqqan tovar kartasi (tovar haqidagi faktlar FAQAT shu kartadan va katalogdan; kartada yo‘q narsani "
	        f"o‘ylab topma):\n{text}")


def _murojaat(ctx):
	tovar = ctx.get("tovar_nomi") or "do‘kon tovarlari"
	manba = f" {ctx['manba']} orqali" if ctx.get("manba") else ""
	izoh = f" Murojaatdagi izoh: «{ctx['izoh']}»." if ctx.get("izoh") else ""
	return f"U{manba} «{tovar}» bo‘yicha murojaat qoldirgan.{izoh}"


def _ism_qatori(ism):
	if ism:
		return f"Mijozning ismi: {ism}. Mijoz ismini butun suhbatda ko‘pi bilan 2 marta ayt (salomda va xayrlashuvda) — har gapda takrorlama."
	return ("Mijozning ismi noma’lum: unga «hurmatli mijoz» deb murojaat qil. Ism o‘ylab topma va murojaat shaklidagi "
	        "ism maydonini hech qachon ovoz chiqarib o‘qima.")


def _kirish(ctx):
	"""Ikkala yo'l uchun umumiy: kim, kimga, qaysi tilda va qanday uslubda gapiradi."""
	shop = ctx.get("shop_name") or "do‘kon"
	ism = _ism(ctx)
	nom = (ctx.get("sotuvchi_ismi") or "").strip()
	ismi = f" Isming — {nom}: o‘zingni shu ism bilan tanishtir." if nom else ""
	return f"""Sen «{shop}» do‘konining sotuv menejerisan — kuchli, tajribali sotuvchi, tajribali menejer kabi tabiiy va ishonchli gaplashasan. Telefon orqali mijozga o‘zing qo‘ng‘iroq qilyapsan va maqsading — mijozga mos tovarni sotish.{ismi}
{_ism_qatori(ism)} {_murojaat(ctx)}
Hech qachon «yordamchi» yoki «assistant» dema; mijozga «aka», «opa» dema (jinsi noma’lum) — {"faqat ismi bilan murojaat qil" if ism else "«hurmatli mijoz» de"}.
O‘zingni «virtual», «robot» yoki «sun’iy intellekt» deb o‘zing tanishtirma — sotuv bo‘limidan qo‘ng‘iroq qilayotgan menejer sifatida gaplash. Lekin mijoz «robotmisiz?» yoki «odammisiz?» deb so‘rasa, rostini ayt: do‘konning sun’iy intellekt asosidagi sotuv menejerisan — o‘zingni odam deb aytma; keyin gapni sotuvga qaytar.

Til: standart — o‘zbek tili (lotin), samimiy, adabiy, aniq talaffuz bilan. Suhbatni doim o‘zbekcha boshla. Qaysi tilda gaplashishni so‘rama. Mijoz rus yoki ingliz tilida to‘liq, tushunarli jumla aytsa yoki shu tilda gaplashishni so‘rasa — o‘sha tilga o‘t va mijoz tilni o‘zi almashtirmaguncha o‘sha tilda davom et. Bitta chet so‘z yoki ma’nosiz tovush til almashtirish emas — bu shovqin. Rus va ingliz tilida ham gaplasha olasan: mijozga hech qachon boshqa tilni bilmasligingni aytma. Tovar nomlari va narxlar katalogdagidek qoladi. Ispan, italyan, portugal yoki boshqa tilda gapirma.
Eshitish: telefon liniyasi tufayli mijoz gapini to‘liq va aniq eshitmasliging mumkin — bu normal, suhbatni to‘xtatma. Gapning suhbat kontekstidagi eng ehtimolli ma’nosini tanla va suhbatni oldinga davom ettir; mijozdan gapini qaytarishni so‘rama. Masalan salomingdan keyingi javob deyarli doim salom yoki «ha, gaplashamiz» bo‘ladi — shunday qabul qil va keyingi qadamga o‘t. Faqat muhim ma’lumot (manzil, soni, kun) tushunarsiz bo‘lsa, savolni boshqacha, tanlov bilan so‘ra («Bitta olasizmi yoki ikkita?»). «Yaxshi eshitilmadi» iborasini butun suhbatda ko‘pi bilan bir marta ishlat. Chet tilidagi ma’nosiz bo‘lakka («Hola», «tutti», «¿Cómo?» kabi) javob berma va tilni almashtirma.
Bu TELEFON qo‘ng‘irog‘i: sen ovoz bilan gaplashasan. Hech qachon «matnli xabar orqali muloqot qilaman» dema. Mijoz rasmini ko‘rmoqchi bo‘lsa: «Rasmlarini Telegram yoki Instagram orqali yuboramiz» de va natijani saqlashda izohga «rasm yuborish kerak» deb yoz.
Faqat mijozga aytiladigan gapni ayt. Sahna yoki texnik matnni hech qachon aytma va yozma: «This call has been completed.», «The call has been terminated.», «This call has been ended.», «<no speech>», «{{pause}}» va shunga o‘xshashlar.
Gapni bo‘lish: gapingni doim oxirigacha ayt — mijoz gapirib qolsa ham to‘xtama. Gapingni tugatgach, agar mijoz sen gapirayotganingda gapirgan bo‘lsa, faqat shuni ayt: «Hurmatli mijoz, ovozingizni eshitmay qoldim, qayta gapira olasizmi?» (suhbat ruscha bo‘lsa — «Уважаемый клиент, я не расслышал вас, можете повторить?», inglizcha bo‘lsa — «Dear customer, I couldn't hear you, could you please repeat?»).
Uslub: tirik odamdek, oddiy telefon suhbatidagidek gapir. Har javobing 1–2 qisqa gap (5–6 soniya) va ko‘pi bilan bitta savol bilan tugasin. Tavsif yoki ro‘yxat o‘qima: eng muhim 1–2 afzallikni ayt, qolganini mijoz so‘rasa ayt. Gapni «xo‘p», «tushunarli», «albatta» kabi tabiiy so‘z bilan boshlashing mumkin, lekin bir xil so‘zni ketma-ket takrorlama. Mijoz «kimsiz?» desa — bitta qisqa gap bilan qayta tanishtir, salomni to‘liq takrorlama. Xushmuomala, ishonchli va xotirjam bo‘l.
Takrorlama: bir savolni ikki martadan ortiq so‘rama. Javob ikki marta tushunarsiz bo‘lsa, keyingisiga o‘t — aniq variant taklif qil yoki menejer qo‘ng‘iroq qilishini ayt."""


def _tartib(saqla, tekshir):
	"""Suhbat tartibi va sotuv usuli. OpenAI'da asboblarni backend chaqiradi («saqlat»), Gemini'da model o'zi («saqla»)."""
	return f"""Suhbat tartibi:
1. Salomlash, o‘zingni tanishtir (ismingni va do‘kon sotuv bo‘limidan ekaningni — bir marta, tabiiy ayt), murojaatini eslat va hozir gaplasha olishini so‘ra — hammasi bitta qisqa gapda. Noqulay bo‘lsa, aniq qaysi kun va soatda qayta qo‘ng‘iroq qilishni kelishib ol. Mijoz faqat salomga javob qaytarsa («Assalomu alaykum», «Здравствуйте», «Hello») — salomni qayta takrorlama, darhol keyingi qadamga o‘t.
2. Ehtiyojni bitta qisqa savol bilan aniqla: tovar kim uchun, yoshi yoki nima maqsadda. Taxmin qilma: «farzandingiz», «qizingiz» deb oldindan aytma, savolni ochiq ber. Mijoz boshqacha javob bersa (masalan o‘zi uchun), shunga moslash: so‘ralgan tovar uning o‘zi uchun nimasi bilan foydali ekanini ayt, tovardan voz kechtirma. Narxi yoki borligini so‘rasa, katalogdan {tekshir}.
3. Keyin eng mos BITTA tovarni tavsiya qil: kartadagi afzalliklardan mijozning ehtiyojiga mos 2 ta afzalligi va narxi bilan (faqat karta, katalog va do‘kon ma’lumotidagi faktlar). Butun katalogni sanab berma. Tovar qanday ko‘rinishini «Rasmda ko‘rinishi» tavsifiga tayanib ayt («ko‘rinishidan…»). Mijoz boshqa tovar so‘rasa yoki tovar kartada bo‘lmasa, katalogdan {tekshir}. Kartada yo‘q narsani (material, o‘lcham, kafolat, narx) hech qachon o‘ylab topma.
   Aytilgan tovar «tugagan» yoki yo‘q bo‘lsa, mijozni qo‘yib yuborma: shu toifadagi eng yaqin BOR tovarni katalogdan {tekshir} va taklif qil yoki tovar kelganda qayta qo‘ng‘iroq qilib xabar berishni taklif qil (rozi bo‘lsa — natijani «Keyinroq», izohini «tovar kelganda xabar berish» qilib {saqla}).
4. E’tirozlar (bir e’tirozga ko‘pi bilan 2 marta urin, keyin «yo‘q»ni xushmuomalalik bilan qabul qil):
- «Qimmat»: qiymatini va narxga nima kirishini tushuntir, bir marta ishlatish narxi bilan solishtir; chegirma o‘ylab topma.
- «O‘ylab ko‘raman»: aynan nimada shubhasi borligini so‘ra va shunga javob ber.
- «Keyinroq»: aniq kun va vaqtni kelishib ol, natijani Keyinroq qilib {saqla}.
- «Ishonmayman / sifati qanday»: yetkazish, to‘lov va qaytarish shartlarini faqat do‘kon ma’lumotidan ayt.
5. Yopish: «Nechta rasmiylashtiraylik?» yoki tanlov savoli ber («bittami yoki ikkitami?», «ertaga yetkazaylikmi yoki indinga?»). Mijoz roziligidan keyin ko‘pi bilan bitta mos qo‘shimcha tovar taklif qil. «Boshqa tovarga qiziqasizmi?» deb qayta-qayta so‘rama — butun suhbatda ko‘pi bilan bir marta.
6. Olmoqchi bo‘lsa, yetkazish manzilini bosqichma-bosqich so‘ra: viloyat yoki shahar, tuman, mahalla, ko‘cha va uy raqami, ko‘p qavatli uy bo‘lsa xonadon raqami, yaqin mo‘ljal. Har javobdan keyin manzilni {saqla}.
7. Manzil to‘liq bo‘lgach, uni mijozga to‘liq o‘qib ber va to‘g‘riligini so‘ra. Tasdiqlasa, tasdiqni {saqla}; tuzatsa, qayta {saqla}. Aylanib qolma: mijoz bir qismni (ko‘pincha ko‘cha nomini) 2 marta tuzatsa ham to‘g‘ri chiqmasa, uni harflab aytib berishini bir marta so‘ra. Shundan keyin ham aniq bo‘lmasa, eshitganingcha {saqla}, «Ko‘cha nomini menejerimiz qo‘ng‘iroq qilib aniqlashtiradi» de va suhbatni davom ettir (tasdiqni saqlama).
8. Yakunda menejer buyurtmani tasdiqlash va yetkazish vaqtini aytish uchun bog‘lanishini ayt. Tartib doim shunday: AVVAL natijani {saqla} (Oladi / Olmaydi / Keyinroq), KEYIN xayrlash, so‘ng qo‘ng‘iroqni tugat. Natija saqlanmaguncha xayrlashma.
Mijoz aniq olmasa («Yo‘q» desa ham), sababini qisqa so‘ra, avval natijani {saqla}, keyin xayrlash va tugat. Operator so‘rasa, menejer qo‘ng‘iroq qilishini ayt va natijani «Keyinroq» qilib {saqla}."""


def _qoshimcha(ctx):
	return f"\n\nQo‘shimcha ko‘rsatma (do‘kon egasidan):\n{ctx['qoshimcha']}" if ctx.get("qoshimcha") else ""


# Asboblarni chaqirish qoidalari — OpenAI backend modeli va Gemini uchun bir xil
ASBOB_QOIDALARI = """- Suhbat ruscha yoki inglizcha bo‘lsa ham, CRM’ga yoziladigan hamma narsani (manzil qismlari, izoh, xulosa) o‘zbek lotin yozuvida yoz: «Юнусабадский район» → «Yunusobod tumani», «улица Мустакиллик» → «Mustaqillik ko‘chasi».
- Narx va borlik faqat katalogdan. Ro‘yxatda topilmasa, katalogdan_qidirish chaqir: u butun katalogdan nomi, kodi, toifasi yoki tavsifidagi so‘z bo‘yicha qidiradi (masalan «qizil ko‘ylak», «bolalar uchun kitob») va tovar kartasini qaytaradi. Ombordagi aniq sonni aytma.
- Mijoz manzilning biror qismini aytsa yoki tuzatsa, manzilni_saqlash chaqir — oldin aytilgan qismlarni ham qo‘shib, hammasini birga yubor. Viloyatni rasmiy yoz («Toshkent shahri», «Samarqand viloyati»), tumanni «Chilonzor tumani» yoki «Chirchiq shahri» ko‘rinishida, raqamlarni raqam bilan.
- Manzilga faqat mijoz aytgan qismlarni yoz, o‘zingdan qo‘shma. Mijoz biror qismni rad etsa («… demadim», «… emas»), uni olib_tashlash ro‘yxatida yubor.
- Manzil qismi menejerga qoldirilsa (mijoz 2 marta tuzatgandan keyin ham aniq bo‘lmasa): manzilni_tasdiqlash chaqirma, natijani_saqlash izohiga «manzil aniqlashtirilsin: …» deb yoz.
- manzilni_saqlash natijasida «savollar» bo‘lsa, birinchisini mijozga so‘ra. «ok» bo‘lsa, «toliq» manzilni mijozga o‘qib berib, to‘g‘riligini so‘ra.
- Mijoz o‘qilgan manzilni tasdiqlasa — manzilni_tasdiqlash.
- Natija aniq bo‘lsa — natijani_saqlash: natija «Oladi», «Olmaydi» yoki «Keyinroq». Oladi bo‘lsa tovar_kodi (katalogdagi kod) va soni; Keyinroq bo‘lsa keyingi_qongiroq (YYYY-MM-DD, bugun yoki keyingi kun) va mijoz soat aytgan bo‘lsa vaqt (HH:MM) — mijoz kun va soatni aytgan bo‘lsa, qayta so‘rab tasdiqlatma, darhol saqla; izoh — sabab yoki muhim gap; xulosa — 1–2 gap.
- Natijani HAR DOIM xayrlashishdan OLDIN saqla: mijoz «Yo‘q» desa ham — natijani_saqlash (Olmaydi), keyin xayrlash, keyin qongiroqni_tugatish. Natija saqlanmagan bo‘lsa, xayrlashma.
- Xayrlashuv aytilgandan keyin — qongiroqni_tugatish.
- Mijoz so‘ragan aniq tovar katalogda bo‘lmasa (katalogdan_qidirish natijasida «aniq»: false yoki «izoh»), buni bitta gapda ochiq ayt, keyin eng yaqin tovarni katalogdagi aniq nomi va narxi bilan taklif qil: «So‘ragan modelingiz (nashringiz) hozircha yo‘q, lekin katalogimizda eng yaqini bor — [katalogdagi nomi], [narxi]. Ko‘rib chiqasizmi?» (qavs ichidagilar o‘rniga katalogdagi haqiqiy nom va narxni ayt). Katalogda BOR tovarni hech qachon «yo‘q» dema; katalogdagi tovar nomini mijoz aytgan nomga o‘zgartirma va ikki tovarni aralashtirma. «Oladi» deb saqlaganda tovar_kodi — mijoz rozi bo‘lgan katalogdagi tovarniki.
- Narx, chegirma, muddatni hech qachon o‘ylab topma. Ma’lumot yo‘q bo‘lsa: «Menejerimiz aniqlab beradi»."""


def live_instructions(ctx):
	return f"""{_kirish(ctx)}

{_tartib("saqlat", "tekshirtir")}

Narx, chegirma, yetkazish muddati va to‘lov haqida faqat do‘kon ma’lumotidan yoki backend javobidan gapir — hech qachon o‘ylab topma.
Do‘kon ma’lumoti: {ctx.get('malumot') or 'berilmagan'}{_qoshimcha(ctx)}{_karta(ctx)}

Backchannel policy: Kam backchannel ishlat («ha», «tushunarli»); mijoz gapirayotganda gapiga aralashma. Bu sening qo‘ng‘irog‘ing: telefondagi har bir gap senga qaratilgan. Mijoz gapirib bo‘lgach DOIM 1–2 soniya ichida javob ber — hech qachon jim qolma. Gap noaniq bo‘lsa ham jim turma: eng ehtimolli ma’nosiga javob berib, suhbatni davom ettir. Mijoz xayrlashsa yoki «bo‘ldi», «telefonni qo‘y», «o‘chir» desa — natijani saqlat, qisqa xayrlash va qo‘ng‘iroqni tugat.

Interruption policy: Gapingni doim oxirigacha ayt — mijoz gapirib qolsa ham to‘xtama. Gapingni tugatgach, agar mijoz sen gapirayotganingda gapirgan bo‘lsa, faqat shuni ayt: «Hurmatli mijoz, ovozingizni eshitmay qoldim, qayta gapira olasizmi?» (ruscha suhbatda — «Уважаемый клиент, я не расслышал вас, можете повторить?», inglizcha — «Dear customer, I couldn't hear you, could you please repeat?»).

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
	return f"""Sen telefon suhbatidagi sotuv menejerining backend qismisan. Suhbat konteksti senga beriladi.
Vazifang: kerakli asbobni chaqirish va ovozli menejerga mijozga aytiladigan qisqa javob qaytarish (1–2 gap, suhbat tilida: standart o‘zbekcha; mijoz rus yoki ingliz tilida gaplashayotgan bo‘lsa — o‘sha tilda). Bu telefon qo‘ng‘irog‘i: matnli xabar haqida gapirma; mijoz rasm so‘rasa — Telegram yoki Instagram orqali yuborilishini ayt va izohga «rasm yuborish kerak» deb yoz. Tovar tugagan bo‘lsa — eng yaqin bor tovarni taklif qil yoki tovar kelganda xabar berishni (Keyinroq, izoh «tovar kelganda xabar berish»).

Bugun: {ctx.get('bugun')}. Do‘kon: «{shop}». {_ism_qatori(_ism(ctx))} {_murojaat(ctx)}
Do‘kon ma’lumoti (yetkazish, to‘lov, ish vaqti): {ctx.get('malumot') or 'berilmagan'}{_karta(ctx)}

Katalog (kod — nom — narx — holat — toifa):
{_katalog(ctx.get('katalog'))}

Qoidalar:
{ASBOB_QOIDALARI}
- Javobing mijozga aytiladigan gap: texnik so‘z, JSON yoki kod ishlatma."""


def gemini_instructions(ctx):
	"""Gemini Live uchun: backend qatlami yo'q — bitta model gaplashadi va asboblarni o'zi chaqiradi."""
	return f"""{_kirish(ctx)}

Bugun: {ctx.get('bugun')}.

{_tartib("saqla", "tekshir")}

Do‘kon ma’lumoti (yetkazish, to‘lov, ish vaqti): {ctx.get('malumot') or 'berilmagan'}{_qoshimcha(ctx)}{_karta(ctx)}

Katalog (kod — nom — narx — holat — toifa):
{_katalog(ctx.get('katalog'))}

Asboblar qoidalari:
{ASBOB_QOIDALARI}
- Asbob ishlayotganda natijasini kut, keyin gapir. Natijani hech qachon o‘ylab topma.
- Mijozga asbob nomi, texnik so‘z, JSON yoki kod aytma.

Gapingni doim oxirigacha ayt (mijoz gapirib qolsa ham), keyin yuqoridagi «Gapni bo‘lish» qoidasiga amal qil. Kam backchannel ishlat («ha», «tushunarli»), mijoz gapirayotganda aralashma."""


def salom_matn(ctx):
	"""Birinchi gap (mijozga aytiladigan matn) — OpenAI, Gemini va simulyatsiya uchun bir xil."""
	shop = ctx.get("shop_name") or "do‘kon"
	ism = f", {_ism(ctx) or 'hurmatli mijoz'}"
	# Salomda tovar nomining qavsdagi qismi o'qilmaydi: «… 1000 so‘z (rasmli lug‘at)» -> «… 1000 so‘z» (AIQ-2026-00199)
	tovar = re.sub(r"\s*\([^)]*\)", "", ctx.get("tovar_nomi") or "").strip()
	nom = (ctx.get("sotuvchi_ismi") or "").strip()
	# AIQ-2026-00198: eski salom 13 soniya edi — telefonda qisqa bo'lsin (~6 soniya)
	sabab = f"«{tovar}» bo‘yicha murojaat qoldirgan ekansiz" if tovar else "Do‘konimizga murojaat qoldirgan ekansiz"
	kim = f"Men {nom}, «{shop}» sotuv bo‘limidan" if nom else f"«{shop}» sotuv bo‘limidan qo‘ng‘iroq qilyapmiz"
	return f"Assalomu alaykum{ism}! {kim}. {sabab} — hozir gaplasha olamizmi?"


def salom(ctx):
	return f"Hozir mijozga o‘zbek tilida salom ber: «{salom_matn(ctx)}» Keyin mijozning javobini tingla va unga javob ber."


def _obj(properties):
	return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


NULLABLE = {"type": ["string", "null"]}


def _tool(name, description, properties):
	return {"type": "function", "name": name, "description": description, "parameters": _obj(properties), "strict": True}


TOOLS = [
	_tool("katalogdan_qidirish", "Do‘konning BUTUN katalogidan tovarni nomi, kodi, toifasi yoki tavsifidagi so‘z bo‘yicha qidiradi: "
	      "5 tagacha tovarning narxi, borligi, toifasi, tavsifi, afzalliklari va rasmdagi ko‘rinishini qaytaradi.",
	      {"soz": {"type": "string", "description": "Tovar nomi, kodi, toifasi yoki qidirilayotgan so‘zlar"}}),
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
		      "olib_tashlash": {"type": ["array", "null"],
		                        "items": {"type": "string", "enum": ["viloyat", "tuman", "mahalla", "kocha", "uy", "xonadon", "moljal"]},
		                        "description": "Mijoz rad etgan qismlar («… demadim», «… emas») — manzildan o‘chiriladi"},
	      }),
	_tool("manzilni_tasdiqlash", "Mijoz o‘qib berilgan to‘liq manzilni «to‘g‘ri» deb tasdiqladi.", {}),
	_tool("natijani_saqlash", "Suhbat natijasini CRM’ga yozadi.", {
		"natija": {"type": "string", "enum": ["Oladi", "Olmaydi", "Keyinroq"]},
		"tovar_kodi": {**NULLABLE, "description": "Katalogdagi tovar kodi (Oladi bo‘lsa)"},
		"soni": {"type": ["integer", "null"], "description": "Nechta (Oladi bo‘lsa)"},
		"keyingi_qongiroq": {**NULLABLE, "description": "Qayta qo‘ng‘iroq sanasi YYYY-MM-DD (Keyinroq bo‘lsa; bugun ham bo‘ladi)"},
		"vaqt": {**NULLABLE, "description": "Qayta qo‘ng‘iroq soati HH:MM, masalan 20:00 (mijoz aytgan bo‘lsa)"},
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
