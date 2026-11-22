@echo off
chcp 65001 >nul
title RBA Biznes
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Avval install.bat ni ishga tushiring.
  pause
  exit /b 1
)
:loop
.venv\Scripts\python.exe -m jarvis
echo.
echo [%date% %time%] RBA Biznes to'xtadi, 10 soniyadan keyin qayta ishga tushadi...
echo [%date% %time%] to'xtadi, qayta ishga tushirildi >> rba-restart.log
timeout /t 10 /nobreak >nul
goto loop
