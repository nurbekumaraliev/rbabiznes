"""Sozlamalar va kalitlar: data/settings.json (faqat shu kompyuterda saqlanadi)."""
from __future__ import annotations

import copy
import json
import os
import secrets
import threading
from typing import Any

from . import config

PATH = config.DATA / "settings.json"
_lock = threading.RLock()

DEFAULTS: dict[str, Any] = {
    "engine": "free",  # free = bepul modellar; claude = Claude Agent SDK (pullik, ixtiyoriy)
    "llm": {
        "order": ["gemini", "groq", "cloudflare", "nvidia", "mistral", "openrouter", "ollama"],
        "gemini": {"api_key": "", "model": "", "fast_model": ""},
        "groq": {"api_key": "", "model": "", "fast_model": ""},
        "cloudflare": {"api_key": "", "account_id": "", "model": ""},
        "nvidia": {"api_key": "", "model": ""},
        "mistral": {"api_key": "", "model": "", "fast_model": ""},
        "openrouter": {"api_key": "", "model": "", "fast_model": ""},
        "ollama": {"base_url": "http://localhost:11434/v1", "model": "", "fast_model": ""},
    },
    "integrations": {
        "telegram": {"bot_token": "", "owner_chat_id": "", "seller_enabled": False, "channel": ""},
        "telegram_user": {"api_id": "", "api_hash": "", "phone": "", "seller_enabled": False,
                          "only_non_contacts": True, "saved_messages_commands": True,
                          "answer_calls": True, "owner_pause_minutes": 30},
        "whatsapp": {"access_token": "", "phone_number_id": "", "verify_token": "", "app_secret": "",
                     "seller_enabled": False},
        # Ikki akkaunt: 1-chi asosiy (Direct javoblari ham), 2-chi — ixtiyoriy.
        "instagram": {"access_token": "", "ig_user_id": "", "access_token_2": "", "ig_user_id_2": "",
                      "verify_token": "", "app_secret": "", "seller_enabled": False},
        "tiktok": {"access_token": "", "direct_post": False, "proxy": ""},
        "tiktok_ads": {"access_token": "", "advertiser_id": "", "proxy": ""},
        "facebook": {"page_id": "", "page_access_token": ""},
        "meta_ads": {"access_token": "", "ad_account_id": "", "page_id": "", "instagram_user_id": ""},
        "widget": {"enabled": False, "token": "", "greeting": "", "color": "#2563eb"},
        "bitrix24": {"webhook_url": ""},
        "google_sheets": {"service_account_file": "", "default_sheet_url": "", "leads_sheet_url": ""},
        "notion": {"token": "", "kb_page_url": ""},
        "pexels": {"api_key": ""},
        "ovozxona": {"url": "http://127.0.0.1:7860", "default_voice": "", "video_mode": "expressive"},
        "tunnel": {"public_url": ""},
    },
    "office": {"autonomy": True, "morning": "09:00", "evening": "18:30", "max_tasks": 3, "telegram_report": True},
    "seller": {
        "business_name": "",
        "about": "",
        "language": "auto",
        "reply_delay_seconds": 2,
        "notify_owner": True,
    },
}

_cache: dict[str, Any] | None = None


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load() -> dict[str, Any]:
    global _cache
    with _lock:
        if _cache is None:
            raw: dict[str, Any] = {}
            if PATH.exists():
                try:
                    raw = json.loads(PATH.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    raw = {}
            _cache = _merge(DEFAULTS, raw)
            changed = False
            # Eski versiyadagi navbatga yangi bepul provayderlarni qo'shamiz (foydalanuvchi tartibini saqlab).
            order = _cache["llm"].get("order") or []
            missing = [p for p in DEFAULTS["llm"]["order"] if p not in order]
            if missing:
                tail = [p for p in ("openrouter", "ollama") if p in order]
                head = [p for p in order if p not in tail]
                _cache["llm"]["order"] = head + [p for p in missing if p not in tail] + tail
                changed = True
            for name in ("whatsapp", "instagram"):
                block = _cache["integrations"][name]
                if not block.get("verify_token"):
                    block["verify_token"] = secrets.token_urlsafe(16)
                    changed = True
            if not _cache["integrations"]["widget"].get("token"):
                _cache["integrations"]["widget"]["token"] = secrets.token_urlsafe(12)
                changed = True
            # .env dagi kalitlar ham hisobga olinadi
            for prov, env in (("gemini", "GEMINI_API_KEY"), ("groq", "GROQ_API_KEY"),
                              ("openrouter", "OPENROUTER_API_KEY"), ("mistral", "MISTRAL_API_KEY")):
                if not _cache["llm"][prov].get("api_key") and os.getenv(env):
                    _cache["llm"][prov]["api_key"] = os.environ[env].strip()
            if changed:
                _write(_cache)
        return _cache


def _write(data: dict[str, Any]) -> None:
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, PATH)


def get(*path: str, default: Any = None) -> Any:
    node: Any = load()
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def is_secret(key: str) -> bool:
    return any(word in key for word in ("token", "key", "secret", "webhook_url", "hash"))


MASK_PREFIX = "••••"


def _clean_secret(value: str) -> str:
    """Kalit o'rniga butun namuna-buyruq (curl … -H "Authorization: Bearer XXX") qo'yilsa — faqat kalitni oladi."""
    import re

    if not any(ch.isspace() for ch in value) and "bearer" not in value.lower():
        return value
    m = re.search(r"Bearer\s+([A-Za-z0-9_\-.]{16,})", value, re.I)
    return m.group(1) if m else value


def mask(value: Any) -> Any:
    if isinstance(value, str) and value:
        return MASK_PREFIX + value[-4:]
    return value


def masked(section: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in section.items():
        if isinstance(value, dict):
            out[key] = masked(value)
        elif is_secret(key) and key != "verify_token":
            out[key] = mask(value)
        else:
            out[key] = value
    return out


def set_top(key: str, value: Any) -> None:
    with _lock:
        data = load()
        data[key] = value
        _write(data)


def update(path: list[str], values: dict[str, Any]) -> dict[str, Any]:
    """Bo'limni yangilaydi. Yashirilgan ('••••1234') qiymatlar o'zgartirilmaydi."""
    with _lock:
        data = load()
        node = data
        for key in path:
            node = node.setdefault(key, {})
        for key, value in values.items():
            if isinstance(value, str):
                value = value.strip()
                if value.startswith(MASK_PREFIX):
                    continue
                if is_secret(key):
                    value = _clean_secret(value)
            node[key] = value
        _write(data)
        return node
