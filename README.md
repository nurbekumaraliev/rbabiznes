# RBA Biznes — har bir biznes uchun onlayn kompaniya

Kompyuteringizda ishlaydigan AI jamoa: **mijoz olib keladi → sotadi → hisobini yuritadi → rahbarga hisobot beradi.**
Istalgan biznesga moslashadi: birinchi ochilganda biznesingiz haqida so'raydi va shunga qarab o'zini o'zi sozlaydi.

> Русская версия интерфейса включается кнопкой **UZ / RU** в правом верхнем углу.

## Nima qiladi

| Bosqich | Kim | Nima qiladi |
|---|---|---|
| 1. Mijoz olib keladi | Marketing va reklama, Kontent studiya | Kontent reja tuzadi, biznes ma'lumoti va **o'z rasmlaringizdan** qisqa reklama/Reels videolari yasaydi, Instagram, Facebook, TikTok, Telegram kanal va YouTube'ga joylaydi; Instagram/Facebook'da reklama (target) kampaniyasini tayyorlaydi, natijasini kuzatadi |
| 2. Sotadi | Sotuv bo'limi (CRM) | Telegram bot, shaxsiy Telegram, Instagram Direct, WhatsApp va **sayt chati**ga yozgan mijozga AI sotuv menejeri javob beradi; har murojaat CRM'da bitim bo'ladi; jim qolganga o'zi qayta yozadi; buyurtmani rasmiylashtiradi |
| 3. Tekshiradi | Moliya bo'limi | Har bir to'lov nazoratdan o'tadi (takror, kam summa, katta chegirma, byudjetdan oshgan reklama); **pul tushganini faqat siz tasdiqlaysiz** — shundan keyingina bitim «sotildi» bo'ladi |
| 4. Hisobot beradi | Rahbariyat (Direktor) | Har kuni ertalab reja, kechqurun raqamli hisobot (Telegram'ga), dushanba — haftalik tahlil |

## O'rnatish (bir marta)

1. Papkani yuklab oling (yashil **Code → Download ZIP** yoki `git clone`), oching.
2. **`install.bat`** ni ikki marta bosing. U o'zi: Python va ffmpeg yo'q bo'lsa o'rnatadi, kerakli kutubxonalarni yuklaydi,
   ish stoliga **«RBA Biznes»** yorlig'ini qo'yadi va dasturni ochadi (10–20 daqiqa, internet kerak).
3. Ochilgan oynada o'zingizga **parol** o'ylab toping.
4. **Integratsiyalar → Google Gemini**: bepul kalitni kiriting (aistudio.google.com/apikey, 2 daqiqa). Bu tizimning «miyasi».
5. **Biznes** bo'limi — tanishuv (5–10 daqiqa): nomi, sohasi, mahsulot va narxlar, shartlar, kanallar, reklama byudjeti.
   Narxlar ro'yxatini fayl (PDF/Word/Excel), sayt havolasi yoki oddiy matn qilib tashlasangiz — AI o'zi ajratib oladi.
6. **«Ishga tushirish»** — tizim bilim bazasini yozadi, sohangizga mos agentlarni tanlaydi (odatda 20–30 ta), kontent reja tuzadi.

Keyingi safar: ish stolidagi **«RBA Biznes»** yorlig'i. Manzil: http://127.0.0.1:8780

## Kanallarni ulash (Integratsiyalar bo'limi — har birida qadam-baqadam yo'riqnoma bor)

| Kanal | Nima uchun | Eslatma |
|---|---|---|
| Telegram bot | Mijozlarga javob, sizga hisobot va buyruqlar, kanalga post | Bepul, 2 daqiqa |
| Telegram (shaxsiy) | Sizga yozganlarga o'rningizga javob | Bepul |
| Instagram | Direct javoblari, Reels joylash | Meta ilovasi kerak; Direct uchun «Ommaviy manzil» |
| WhatsApp Business | Mijozlarga javob | Faqat rasmiy Cloud API (norasmiy ulash raqamni bloklaydi) |
| Sayt chati | Saytingizga 1 qator kod — chat tugmasi | «Ommaviy manzil» kerak |
| Facebook sahifa | Postlar | Bepul |
| TikTok | Video joylash | TikTok ilovani tekshiradi (audit); ungacha video «qoralama»ga tushadi |
| YouTube | Shorts/video yuklash, statistika | Bepul |
| Meta reklama | Instagram/Facebook target | **Reklama puli sizning kabinetingizdan** |
| TikTok reklama | Kampaniyalarni ko'rish/to'xtatish/yaratish | Yaratish qismi jonli kabinetda sinalmagan |

## Pul va xavfsizlik — qoidalar

- **Reklama haqiqiy pul sarflaydi.** Kunlik chegarani o'zingiz belgilaysiz («Biznes → Avtomatika va pul»); chegarasiz reklama
  umuman yaratilmaydi. Har kampaniya **to'xtatilgan** holatda yaratiladi; yoqish — sizning «ha»ngiz bilan (yoki
  «tizim o'zi yoqsin» ni yoqsangiz — faqat chegara ichida). Xarajat chegaradan oshsa, tizim reklamani o'zi to'xtatadi.
- To'lov kartasi faqat Meta/TikTok kabinetida turadi — dastur unga tegmaydi va so'ramaydi.
- **Post joylash** — «avtomatik joylash» ni yoqmasangiz, har post avval sizga ko'rsatiladi.
- **To'lovlar** — sotuvchi hech qachon «to'lov tasdiqlandi» demaydi; tasdiqni siz «Moliya» bo'limida berasiz.
- AI sotuvchi narx, chegirma, kafolatni **faqat siz kiritgan** ma'lumotdan aytadi; bilmasa — menejerga ulaydi.
- Hamma ma'lumot (mijozlar, suhbatlar, kalitlar) faqat shu kompyuterda: `data\` papkasi. GitHub'ga chiqmaydi.

## AI «miya» — bepul yoki pullik

- **Bepul:** Google Gemini (asosiy), zaxirada Groq, Cloudflare, OpenRouter — kalitlar Integratsiyalarda.
- **Pullik (ixtiyoriy, eng kuchli):** Claude — har bir biznes **o'z** Anthropic API kalitini `.env` fayliga qo'yadi
  (`ANTHROPIC_API_KEY`), keyin Integratsiyalarda «Claude» ni tanlaydi.
- Mijozlar ko'p bo'lsa (kuniga 100+ suhbat), bepul limitlar yetmasligi mumkin — shunda pullik kalit kerak bo'ladi.

## Bo'limlar

**RBA** (yordamchi bilan suhbat, ovozli ham) · **Biznes** (tanishuv va sozlamalar) · **Ofis** (agentlar jonli ko'rinishi va
hisobotlar) · **Sotuvchi** (suhbatlar, o'zingiz aralashishingiz mumkin, «Sinov suhbati») · **CRM** (bitimlar voronkasi) ·
**Moliya** (tasdiqlash, daftar, hisobot) · **Marketing** (kontent navbati, reklama) · **Integratsiyalar**.

Yordamchiga oddiy tilda yozasiz: «Bugun ishlar qalay?», «Shu mahsulotga reklama videosi yasa», «Narx o'zgardi: …»,
«Jim qolgan mijozlarga nima yozamiz?», «Instagram uchun reklama tayyorla».

## Sinab ko'rish (kanallarsiz)

1. Tanishuvni to'ldiring. 2. **Sotuvchi → Sinov suhbati**: o'zingiz mijoz bo'lib yozing («Narxi qancha?», «Olaman, raqamim …»,
«To'ladim»). 3. **CRM** da bitim bosqichlar bo'ylab yurishini, **Moliya** da to'lov tasdig'ingizni kutayotganini ko'ring.

## Kompyuter talabi

Windows 10/11, 8 GB RAM (16 GB tavsiya), internet. Video kartasiz ishlaydi. Dastur shu kompyuterda ishlaydi —
kompyuter o'chiq bo'lsa, sotuvchi ham javob bermaydi (doimiy ishlashi uchun kompyuter yoniq tursin).

## Asos va litsenziyalar

Agentlar yo'riqnomalari — The Agency (MIT). Reklama, CRM va video qismlari rasmiy API hujjatlari (Meta Marketing API v27,
TikTok Content Posting / Marketing API, Telegram Bot API) va MIT/Apache litsenziyali ochiq loyihalar g'oyalari
(SalesGPT bosqichlari, Chatwoot/Krayin CRM tuzilmasi, MoneyPrinterTurbo video quvuri) asosida noldan yozilgan.
