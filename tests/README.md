# Sinovlar

AI kalitsiz ishlaydi (soxta AI bilan) va vaqtinchalik papkada — haqiqiy ma'lumotlarga tegmaydi.

    .venv\Scripts\python.exe -X utf8 tests\sinov_sotuv.py
    .venv\Scripts\python.exe -X utf8 tests\sinov_qayta_aloqa.py

- `sinov_sotuv.py` — tanishuv → agentlar tarkibi → mijoz yozadi → bitim → buyurtma → to'lov → nazoratchi → tasdiq →
  sotildi; ruxsat qoidalari (reklama, joylash, to'lov).
- `sinov_qayta_aloqa.py` — jim qolgan mijozga qayta yozish qoidalari (24 soatlik oyna, tun, chegaralar).
- `sinov_api.py` — panel API: matn/fayldan ma'lumot ajratish, yuklash, kontent reja, himoya tekshiruvlari.
- `sinov_himoya.py` — pul va xavfsizlik qoidalari: sotuvchi begona vositani chaqira olmasligi, «Avto rejim» pul amallarini o'tkazmasligi, reklama chegarasi, sayt chati chegaralari.
