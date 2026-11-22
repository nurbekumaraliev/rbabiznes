@echo off
chcp 65001 >nul
cd /d "%~dp0"
title RBA Biznes - o'rnatish
echo.
echo  RBA Biznes o'rnatilmoqda... (10-20 daqiqa, internet kerak)
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo  Python topilmadi - o'rnatishga urinib ko'ramiz...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  echo.
  echo  Python o'rnatildi. Bu oynani yoping va install.bat ni QAYTA ishga tushiring.
  echo  ^(winget ishlamagan bo'lsa: python.org dan Python 3.12 ni o'rnating, "Add python.exe to PATH" ni belgilang^)
  pause
  exit /b 1
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo  ffmpeg ^(video yasash uchun^) o'rnatilmoqda...
  winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
)

if not exist .venv\Scripts\python.exe (
  python -m venv .venv || (echo Virtual muhit yaratilmadi. Python 3.12 o'rnatilganini tekshiring. & pause & exit /b 1)
)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt || (echo O'rnatishda xato. Internetni tekshirib, qayta urinib ko'ring. & pause & exit /b 1)
echo  Qo'shimcha imkoniyatlar o'rnatilmoqda (bir necha daqiqa)...
.venv\Scripts\python.exe -m pip install -r requirements-extra.txt || echo  Ba'zi qo'shimchalar o'rnatilmadi - dastur baribir ishlaydi.
if not exist .env copy .env.example .env >nul
.venv\Scripts\python.exe -m jarvis.shortcut
echo.
echo  Tayyor! RBA Biznes hozir ochiladi.
echo  1) O'zingizga parol o'ylab toping.
echo  2) "Integratsiyalar" da Google Gemini kalitini kiriting (bepul, 2 daqiqa).
echo  3) "Biznes" bo'limida tanishuvni to'ldiring - tizim o'zi sozlanadi.
echo  Keyingi safar: ish stolidagi "RBA Biznes" yorlig'i.
echo.
timeout /t 5 >nul
start "RBA Biznes" "%~dp0start.bat"
