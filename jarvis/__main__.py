"""Ishga tushirish:  .venv\\Scripts\\python.exe -m jarvis  (yoki start.bat / ish stolidagi «Jarvis» yorlig'i)"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.request
import warnings

import uvicorn

from . import config

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _port_busy(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _is_jarvis(host: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/voices", timeout=3) as r:
            return "voices" in json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return False


def _listener_pids(port: int) -> set[int]:
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,  # noqa: S603,S607
                         creationflags=NO_WINDOW).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3].upper() == "LISTENING":
            pids.add(int(parts[4]))
    return pids


def _command_line(pid: int) -> str:
    out = subprocess.run(  # noqa: S603
        ["powershell.exe", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
        capture_output=True, text=True, creationflags=NO_WINDOW)
    return out.stdout.strip()


def _parent_pid(pid: int) -> int:
    out = subprocess.run(  # noqa: S603
        ["powershell.exe", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').ParentProcessId"],
        capture_output=True, text=True, creationflags=NO_WINDOW)
    try:
        return int(out.stdout.strip())
    except ValueError:
        return 0


def supervise() -> None:
    """Kuzatuvchi: Jarvisni alohida jarayonda ishga tushiradi va kerak bo'lsa o'zi qayta ishga tushiradi —
    kod yangilansa (3-kod) darhol, yiqilsa bir necha soniyadan keyin. Oyna yopilsa yoki Ctrl+C — to'xtaydi."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    print("\n  RBA Biznes kuzatuvchisi: dastur yiqilsa yoki kodi yangilansa, o'zi qayta ishga tushadi.")
    if not replace_old_instance():
        sys.exit(1)
    env = {**os.environ, "JARVIS_CHILD": "1"}
    quick_fails = 0
    while True:
        started = time.time()
        try:
            code = subprocess.call([sys.executable, "-m", "jarvis"], env=env, cwd=str(config.ROOT))  # noqa: S603
        except KeyboardInterrupt:
            return
        if code == 0:
            return
        env["JARVIS_RESTARTED"] = "1"
        if code == 3:
            quick_fails = 0
            continue
        quick_fails = quick_fails + 1 if time.time() - started < 60 else 0
        if quick_fails >= 6:
            print("  RBA Biznes ketma-ket yiqilyapti — to'xtatildi. data\\jarvis.log faylini ko'ring.")
            sys.exit(code)
        wait = min(60, 5 * max(1, quick_fails))
        print(f"\n  RBA Biznes to'xtab qoldi (kod {code}) — {wait} soniyadan keyin qayta ishga tushadi…\n")
        time.sleep(wait)


def keep_awake() -> None:
    """Jarvis ishlab turganda kompyuter uyquga ketmasin (ekran o'chishi mumkin). Jarvis yopilsa — bekor bo'ladi."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def replace_old_instance() -> bool:
    """Port band bo'lsa: eski Jarvis bo'lsa — uni to'xtatadi; boshqa dastur bo'lsa — tushuntiradi."""
    host, port = config.HOST, config.PORT
    if not _port_busy(host, port):
        return True
    if not _is_jarvis(host, port):
        print(f"\n  {port}-portni boshqa dastur band qilgan. .env fayliga JARVIS_PORT=8790 kabi boshqa port "
              "yozing va qayta ishga tushiring.\n")
        return False
    print("  Eski nusxa hali ishlab turibdi — yangisi bilan almashtirilmoqda…")
    me = os.getpid()
    for pid in _listener_pids(port):
        top = pid  # eski kuzatuvchini ham to'xtatamiz, aks holda u eski Jarvisni qayta tiriltiradi
        for _ in range(6):
            parent = _parent_pid(top)
            if parent and parent != me and "-m jarvis" in _command_line(parent).lower():
                top = parent
            else:
                break
        if "jarvis" in _command_line(top).lower():
            subprocess.run(["taskkill", "/PID", str(top), "/T", "/F"], capture_output=True,  # noqa: S603,S607
                           creationflags=NO_WINDOW)
    for _ in range(40):
        if not _port_busy(host, port):
            return True
        time.sleep(0.25)
    print("  Eski nusxani to'xtatib bo'lmadi. Kompyuterni qayta yoqing yoki Vazifalar dispetcherida "
          "python.exe ni yoping.")
    return False


def main() -> None:
    if os.environ.get("JARVIS_CHILD") != "1" and not os.environ.get("JARVIS_NO_SUPERVISOR"):
        supervise()
        return
    keep_awake()
    # Read/WebSearch kabi xavfsiz vositalar ataylab ruxsatsiz bajariladi — bu ogohlantirish kerak emas.
    warnings.filterwarnings("ignore", message="can_use_tool will not be invoked")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(config.DATA / "jarvis.log", encoding="utf-8"),
        ],
    )
    # HTTP kutubxonalari so'rov manzilini yozadi — Bitrix24 webhook va Telegram bot manzillarida maxfiy kalit bor.
    for noisy in ("httpx", "httpx2", "httpcore", "telethon", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    print("\n  RBA Biznes ishga tushmoqda…")
    if not replace_old_instance():
        sys.exit(1)
    from . import settings
    from .server import app

    free_keys = any(settings.get("llm", p, "api_key") for p in ("gemini", "groq", "openrouter", "cloudflare", "mistral",
                                                                 "nvidia"))
    if not free_keys and not config.has_credentials():
        print("  Hali AI ulanmagan: oynada «Integratsiyalar» → Google Gemini kalitini kiriting (bepul).")
    server = uvicorn.Server(uvicorn.Config(app, host=config.HOST, port=config.PORT, log_level="warning"))
    try:
        asyncio.run(server.serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
