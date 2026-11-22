"""Telegram Bot API: long polling (ommaviy manzil kerak emas), xabar yuborish, egasiga bildirishnoma."""
from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from .. import config, settings

log = logging.getLogger("jarvis.telegram")
API = "https://api.telegram.org"

# Egani bog'lash kodi: egasi botga "/start <kod>" yozadi.
PAIR_CODE = secrets.token_hex(3).upper()


class TelegramError(Exception):
    pass


def token() -> str:
    return (settings.get("integrations", "telegram", "bot_token") or "").strip()


def connected() -> bool:
    return bool(token())


def owner_chat() -> str:
    return str(settings.get("integrations", "telegram", "owner_chat_id") or "").strip()


async def api(method: str, timeout: float = 30, files: dict[str, Any] | None = None, **params: Any) -> Any:
    if not token():
        raise TelegramError("Telegram bot ulanmagan.")
    url = f"{API}/bot{token()}/{method}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        if files:
            r = await client.post(url, data={k: str(v) for k, v in params.items()}, files=files)
        else:
            r = await client.post(url, json=params)
    data = r.json()
    if not data.get("ok"):
        raise TelegramError(f"Telegram: {data.get('description', r.status_code)}")
    return data.get("result")


def _chunks(text: str, size: int = 4000) -> list[str]:
    out = []
    while text:
        if len(text) <= size:
            out.append(text)
            break
        cut = text.rfind("\n", 0, size)
        cut = cut if cut > size // 2 else size
        out.append(text[:cut])
        text = text[cut:].lstrip()
    return out


async def send_message(chat_id: str | int, text: str, reply_to: int | None = None) -> None:
    for i, part in enumerate(_chunks(text or "…")):
        params: dict[str, Any] = {"chat_id": chat_id, "text": part, "disable_web_page_preview": True}
        if reply_to and i == 0:
            params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        await api("sendMessage", **params)


async def send_typing(chat_id: str | int) -> None:
    try:
        await api("sendChatAction", chat_id=chat_id, action="typing", timeout=10)
    except Exception:  # noqa: BLE001
        pass


async def send_file(chat_id: str | int, path: str, caption: str = "") -> None:
    p = Path(path)
    if not p.exists():
        raise TelegramError(f"Fayl topilmadi: {p}")
    if p.stat().st_size > 49 * 1024 * 1024:
        raise TelegramError("Fayl 50 MB dan katta — Telegram bot orqali yuborib bo'lmaydi.")
    ext = p.suffix.lower()
    method, field = ("sendVideo", "video") if ext in (".mp4", ".mov") else \
        ("sendPhoto", "photo") if ext in (".jpg", ".jpeg", ".png", ".webp") else ("sendDocument", "document")
    with p.open("rb") as fh:
        await api(method, timeout=300, files={field: (p.name, fh)}, chat_id=chat_id, caption=caption[:1000])


def can_notify() -> bool:
    from .telegram_user import account

    return bool(connected() and owner_chat()) or account.connected()


async def notify_owner(text: str) -> bool:
    """Egaga xabar: bot orqali, bot bo'lmasa — shaxsiy akkauntning «Saqlangan xabarlar»iga."""
    chat = owner_chat()
    if connected() and chat:
        try:
            await send_message(chat, text)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("Egaga bot orqali yuborilmadi: %s", exc)
    from .telegram_user import account

    return await account.notify_self(text)


async def download_file(file_id: str, dest_dir: Path) -> Path:
    info = await api("getFile", file_id=file_id)
    path = info["file_path"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / Path(path).name
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.get(f"{API}/file/bot{token()}/{path}")
        r.raise_for_status()
        dest.write_bytes(r.content)
    return dest


async def test() -> str:
    me = await api("getMe")
    msg = f"Ulandi: @{me.get('username')}"
    if owner_chat():
        msg += "; egasi bog'langan"
    else:
        msg += f"; telefoningizdan botga yozing:  /start {PAIR_CODE}"
    return msg


# ---------- Qabul qilish (long polling) ----------
Handler = Callable[[dict[str, Any]], Awaitable[None]]


class Poller:
    def __init__(self, on_customer: Handler, on_owner: Handler | None = None):
        self.on_customer = on_customer
        self.on_owner = on_owner
        self.offset = 0
        self.running_token = ""
        self.username = ""
        self.last_error = ""

    async def run(self) -> None:
        backoff = 2.0
        while True:
            tok = token()
            if not tok:
                await asyncio.sleep(5)
                continue
            if tok != self.running_token:
                self.running_token = tok
                self.offset = 0
                try:
                    await api("deleteWebhook", drop_pending_updates=False)
                    me = await api("getMe")
                    self.username = me.get("username", "")
                    self.last_error = ""
                except Exception as exc:  # noqa: BLE001
                    self.last_error = str(exc)
                    log.warning("Telegram ulanmadi: %s", exc)
                    await asyncio.sleep(min(backoff, 60))
                    backoff *= 2
                    self.running_token = ""
                    continue
            try:
                updates = await self._get_updates()
                backoff = 2.0
                self.last_error = ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                log.warning("Telegram getUpdates xatosi: %s", exc)
                await asyncio.sleep(min(backoff, 60))
                backoff *= 2
                continue
            for upd in updates or []:
                self.offset = max(self.offset, int(upd["update_id"]) + 1)
                msg = upd.get("message") or upd.get("edited_message")
                if not msg or msg.get("chat", {}).get("type") != "private":
                    continue
                asyncio.create_task(self._dispatch(msg))

    async def _get_updates(self) -> list[dict[str, Any]]:
        url = f"{API}/bot{token()}/getUpdates"
        async with httpx.AsyncClient(timeout=40) as client:
            r = await client.post(url, json={"offset": self.offset, "timeout": 25,
                                             "allowed_updates": ["message", "edited_message"]})
        data = r.json()
        if not data.get("ok"):
            if data.get("error_code") == 409:
                await api("deleteWebhook")
            raise TelegramError(data.get("description", "getUpdates xato"))
        return data.get("result") or []

    async def _dispatch(self, msg: dict[str, Any]) -> None:
        chat_id = str(msg["chat"]["id"])
        text = (msg.get("text") or "").strip()
        try:
            if text.upper().startswith("/START") and PAIR_CODE in text.upper():
                settings.update(["integrations", "telegram"], {"owner_chat_id": chat_id})
                await send_message(chat_id, "✅ Siz Jarvisning egasi sifatida bog'landingiz. "
                                            "Yangi buyurtmalar va eslatmalar shu yerga keladi.")
                return
            if chat_id == owner_chat():
                if self.on_owner:
                    await self.on_owner(msg)
                return
            await self.on_customer(msg)
        except Exception:  # noqa: BLE001
            log.exception("Telegram xabarini qayta ishlashda xato")


def media_dir() -> Path:
    return config.DATA / "telegram-media"
