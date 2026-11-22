"""RBA Biznes sozlamalari: .env faylidan o'qiladi."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
DATA = ROOT / "data"
STATIC = Path(__file__).resolve().parent / "static"

load_dotenv(ENV_FILE)  # tizimdagi o'zgaruvchilar ustun turadi


def reload_key() -> None:
    """.env dagi API kalitni qayta o'qiydi (kalit qo'shilgach qayta ishga tushirish shart emas)."""
    key = (dotenv_values(ENV_FILE).get("ANTHROPIC_API_KEY") or "").strip()
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key

WORKSPACE = Path(os.getenv("JARVIS_WORKSPACE") or (ROOT / "workspace")).resolve()
MODEL = os.getenv("JARVIS_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("JARVIS_EFFORT", "high")
HOST = os.getenv("JARVIS_HOST", "127.0.0.1")
PORT = int(os.getenv("JARVIS_PORT", "8780"))
OPEN_WINDOW = os.getenv("JARVIS_OPEN_WINDOW", "1") == "1"
VENV_SCRIPTS = ROOT / ".venv" / "Scripts"

# edge-tts ovozlari (internet orqali, bepul)
VOICES = {
    "uz-UZ-SardorNeural": "O'zbekcha — Sardor (erkak)",
    "uz-UZ-MadinaNeural": "O'zbekcha — Madina (ayol)",
    "ru-RU-DmitryNeural": "Ruscha — Dmitriy (erkak)",
    "ru-RU-SvetlanaNeural": "Ruscha — Svetlana (ayol)",
    "en-GB-RyanNeural": "Inglizcha — Ryan (erkak, britan)",
    "en-US-AndrewNeural": "Inglizcha — Andrew (erkak)",
}
DEFAULT_VOICE = os.getenv("JARVIS_VOICE", "uz-UZ-SardorNeural")


def has_credentials() -> bool:
    reload_key()
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    return bool(key) and not key.startswith("sk-ant-...")


for folder in (DATA, WORKSPACE):
    folder.mkdir(parents=True, exist_ok=True)
for sub in ("loyihalar", "videolar", "hisobotlar", "yuklamalar", "biznes-media"):
    (WORKSPACE / sub).mkdir(exist_ok=True)
