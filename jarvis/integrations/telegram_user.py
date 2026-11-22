"""Shaxsiy Telegram akkaunt (Telegram'ning rasmiy MTProto API'si, Telethon orqali).

- Mijozlar shaxsiy akkauntingizga yozsa — AI sotuvchi javob beradi (sozlamaga ko'ra faqat kontakt bo'lmaganlarga).
- «Saqlangan xabarlar» (Избранное) ga yozganingiz — Jarvisga buyruq; javob o'sha yerga keladi.
- Sessiya faqat shu kompyuterda: data/telegram_user.session
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .. import config, settings

log = logging.getLogger("jarvis.tguser")
SESSION = config.DATA / "telegram_user"  # Telethon .session qo'shimchasini o'zi qo'yadi
JARVIS_PREFIX = "🤖 "
MEDIA = config.DATA / "media"


class TgUserError(Exception):
    pass


def cfg() -> dict[str, Any]:
    return settings.get("integrations", "telegram_user") or {}


def _api() -> tuple[str, str]:
    """api_id/api_hash: o'z maydonlari, bo'lmasa «Jarvis qo'ng'irog'i» kartasidagisi (bitta ilova kaliti yetadi)."""
    c, k = cfg(), settings.get("integrations", "telegram_caller") or {}
    return (str(c.get("api_id") or k.get("api_id") or "").strip(),
            str(c.get("api_hash") or k.get("api_hash") or "").strip())


def configured() -> bool:
    api_id, api_hash = _api()
    return bool(api_id and api_hash)


# Telegram xizmat akkauntlari (kirish kodlari shu yerdan keladi) — ularga hech qachon javob berilmaydi
SERVICE_IDS = {777000, 42777, 93372553}


def _caller_id() -> int | None:
    """Jarvisning ikkinchi (qo'ng'iroq qiluvchi) akkaunti — u bilan suhbatlashilmaydi."""
    try:
        from .tg_caller import caller

        return int(caller.me.id) if caller.me is not None else None
    except Exception:  # noqa: BLE001
        return None


IncomingHandler = Callable[[str, str, str, str], Awaitable[None]]  # (sender_id, text, name, username)
OwnerHandler = Callable[[str, Callable[[str], Awaitable[None]]], Awaitable[None]]
MediaHandler = Callable[[Path, str], Awaitable[str]]


class UserAccount:
    def __init__(self) -> None:
        self.client = None
        self.me = None
        self._phone_code_hash: str | None = None
        self._phone: str | None = None
        self._handlers_added = False
        self.last_error = ""
        self.on_customer: IncomingHandler | None = None
        self.on_owner: OwnerHandler | None = None
        self.voice_to_text: MediaHandler | None = None
        self.image_to_text: MediaHandler | None = None
        self.on_owner_wrote: Callable[[str, str], Awaitable[None]] | None = None  # (suhbatdosh id, matn)
        self._sent: dict[int, list[tuple[str, float]]] = {}  # Jarvis yuborgan xabarlar (egasinikidan ajratish uchun)
        self._lock = asyncio.Lock()

    # ---------- ulanish ----------
    def connected(self) -> bool:
        return self.me is not None and self.client is not None and self.client.is_connected()

    def status_text(self) -> str:
        if self.connected():
            name = " ".join(x for x in (self.me.first_name, self.me.last_name) if x)
            return f"Kirilgan: {name}" + (f" (@{self.me.username})" if self.me.username else "")
        if self._phone_code_hash:
            return "Kod yuborildi — Telegramga kelgan kodni kiriting"
        return "Kirilmagan" + (f" ({self.last_error})" if self.last_error else "")

    async def _client(self):
        from telethon import TelegramClient

        if not configured():
            raise TgUserError("Avval api_id va api_hash ni kiriting va saqlang (my.telegram.org).")
        if self.client is None:
            raw_id, api_hash = _api()
            try:
                api_id = int(raw_id)
            except ValueError as exc:
                raise TgUserError("api_id faqat raqamlardan iborat bo'lishi kerak.") from exc
            self.client = TelegramClient(str(SESSION), api_id, api_hash,
                                         device_model="Jarvis", system_version="Windows", app_version="Jarvis 1.0")
        if not self.client.is_connected():
            await self.client.connect()
        return self.client

    async def start(self) -> None:
        """Ishga tushganda: sessiya bo'lsa — ulanadi va xabarlarni tinglaydi."""
        while True:
            try:
                if configured() and Path(str(SESSION) + ".session").exists():
                    async with self._lock:
                        client = await self._client()
                        if await client.is_user_authorized():
                            await self._ready(client)
                    if self.connected():
                        await self.client.run_until_disconnected()
                        log.warning("Shaxsiy Telegram uzildi, qayta ulanmoqda…")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)[:200]
                log.warning("Shaxsiy Telegram xatosi: %s", exc)
            await asyncio.sleep(15)

    async def _ready(self, client) -> None:
        self.me = await client.get_me()
        self.last_error = ""
        if not self._handlers_added:
            from telethon import events

            client.add_event_handler(self._on_message, events.NewMessage(incoming=True))
            client.add_event_handler(self._on_saved, events.NewMessage(outgoing=True, chats="me"))
            client.add_event_handler(self._on_outgoing, events.NewMessage(outgoing=True))
            self._handlers_added = True
        log.info("Shaxsiy Telegram ulandi: %s", self.status_text())
        try:  # kiruvchi qo'ng'iroqlarni ko'tarish (py-tgcalls) — xato bo'lsa ham xabarlar ishlayveradi
            from .tg_answer import answerer

            await answerer.attach(client, self.me)
        except Exception as exc:  # noqa: BLE001
            log.warning("Qo'ng'iroqlarni ko'tarish ishga tushmadi: %s", exc)

    # ---------- kirish ----------
    async def send_code(self) -> str:
        phone = str(cfg().get("phone", "")).strip().replace(" ", "")
        if not phone.startswith("+") or len(phone) < 10:
            raise TgUserError("Telefon raqamini to'liq yozing va saqlang, masalan +998901234567.")
        async with self._lock:
            client = await self._client()
            if await client.is_user_authorized():
                await self._ready(client)
                return self.status_text()
            sent = await client.send_code_request(phone)
        self._phone, self._phone_code_hash = phone, sent.phone_code_hash
        return "Kod Telegram ilovangizga yuborildi. Uni pastdagi «Kod» maydoniga yozib, «Kirish» ni bosing."

    async def sign_in(self, code: str, password: str = "") -> str:
        from telethon.errors import PhoneCodeExpiredError, PhoneCodeInvalidError, SessionPasswordNeededError

        code = "".join(ch for ch in (code or "") if ch.isdigit())
        async with self._lock:
            client = await self._client()
            if not await client.is_user_authorized():
                if not self._phone_code_hash:
                    raise TgUserError("Avval «Kod yuborish» ni bosing.")
                try:
                    await client.sign_in(phone=self._phone, code=code, phone_code_hash=self._phone_code_hash)
                except SessionPasswordNeededError:
                    if not password:
                        raise TgUserError("Akkauntingizda 2 bosqichli parol bor — uni «Parol» maydoniga yozib, "
                                          "yana «Kirish» ni bosing.") from None
                    await client.sign_in(password=password)
                except PhoneCodeInvalidError:
                    raise TgUserError("Kod noto'g'ri. Qaytadan tekshirib yozing.") from None
                except PhoneCodeExpiredError:
                    self._phone_code_hash = None
                    raise TgUserError("Kod eskirdi. «Kod yuborish» ni qayta bosing.") from None
            self._phone_code_hash = None
            await self._ready(client)  # ulanib turgan mijoz yangilanishlarni o'zi qabul qiladi
        return "✓ " + self.status_text()

    async def logout(self) -> str:
        try:
            from .tg_answer import answerer

            answerer.detach()
        except Exception:  # noqa: BLE001
            pass
        async with self._lock:
            if self.client is not None:
                try:
                    if await self.client.is_user_authorized():
                        await self.client.log_out()
                finally:
                    await self.client.disconnect()
            self.client = None
            self.me = None
            self._handlers_added = False
        for suffix in (".session", ".session-journal"):
            Path(str(SESSION) + suffix).unlink(missing_ok=True)
        return "Chiqildi. Sessiya o'chirildi."

    # ---------- xabarlar ----------
    async def _message_text(self, event) -> str:
        msg = event.message
        text = (msg.message or "").strip()
        try:
            if msg.voice or msg.audio:
                path = await msg.download_media(file=str(MEDIA) + "/")
                if self.voice_to_text and path:
                    return await self.voice_to_text(Path(path), "")
            elif msg.photo:
                path = await msg.download_media(file=str(MEDIA) + "/")
                if self.image_to_text and path:
                    return await self.image_to_text(Path(path), text)
            elif msg.contact:
                return f"Telefon raqamim: {msg.contact.phone_number}"
            elif msg.geo:
                return f"[Joylashuv: {msg.geo.lat}, {msg.geo.long}]"
        except Exception as exc:  # noqa: BLE001
            log.warning("Media o'qilmadi: %s", exc)
        return text or "[Mijoz fayl/stiker yubordi]"

    async def _on_message(self, event) -> None:
        try:
            c = cfg()
            if not event.is_private or not c.get("seller_enabled") or not self.on_customer:
                return
            sender = await event.get_sender()
            if sender is None or getattr(sender, "bot", False) or sender.id == self.me.id:
                return
            if sender.id in SERVICE_IDS or getattr(sender, "support", False) or sender.id == _caller_id():
                return  # Telegram xizmati (kirish kodlari!) va Jarvisning o'z akkaunti — javob berilmaydi
            if c.get("only_non_contacts", True) and getattr(sender, "contact", False):
                return
            text = await self._message_text(event)
            name = " ".join(x for x in (getattr(sender, "first_name", ""), getattr(sender, "last_name", "")) if x)
            await self.on_customer(str(sender.id), text, name, getattr(sender, "username", "") or "")
        except Exception:  # noqa: BLE001
            log.exception("Shaxsiy Telegram xabarini qayta ishlashda xato")

    async def _on_saved(self, event) -> None:
        """«Saqlangan xabarlar» ga yozilgan buyruq → Jarvis."""
        try:
            if not cfg().get("saved_messages_commands", True) or not self.on_owner:
                return
            text = (event.message.message or "").strip()
            if event.message.voice and self.voice_to_text:
                path = await event.message.download_media(file=str(MEDIA) + "/")
                text = (await self.voice_to_text(Path(path), "")).removeprefix("🎤 ") if path else text
            if not text or text.startswith(JARVIS_PREFIX.strip()):
                return  # Jarvisning o'z javobi — aylanib qolmaslik uchun

            async def reply(answer: str) -> None:
                await self.send("me", answer or "Bajarildi.")

            await self.on_owner(text, reply)
        except Exception:  # noqa: BLE001
            log.exception("Saqlangan xabarlar buyrug'ida xato")

    def _is_jarvis_sent(self, peer: int, text: str) -> bool:
        now = time.time()
        items = [(t, ts) for t, ts in self._sent.get(peer, []) if now - ts < 120]
        self._sent[peer] = items
        for i, (t, _ts) in enumerate(items):
            if t == text:
                items.pop(i)
                return True
        return False

    async def _on_outgoing(self, event) -> None:
        """Egasi o'zi (telefonidan) biror suhbatga yozdi → Jarvis o'sha suhbatda bir muddat jim turadi."""
        try:
            if not event.is_private or not self.on_owner_wrote:
                return
            peer = int(event.chat_id)
            if self.me is not None and peer == self.me.id:
                return  # «Saqlangan xabarlar»
            text = (event.message.message or "").strip()
            await asyncio.sleep(0.5)  # send() o'z yozuvini qo'yib ulgursin
            if self._is_jarvis_sent(peer, text):
                return
            await self.on_owner_wrote(str(peer), text or "[fayl]")
        except Exception:  # noqa: BLE001
            log.exception("Egasining xabarini qayta ishlashda xato")

    async def send(self, peer: str | int, text: str) -> None:
        if not self.connected():
            raise TgUserError("Shaxsiy Telegram ulanmagan.")
        target: Any = "me" if peer == "me" else int(peer)
        body = (JARVIS_PREFIX + text) if peer == "me" else text
        for i in range(0, len(body), 4000):
            part = body[i:i + 4000]
            if target != "me":
                self._sent.setdefault(int(target), []).append((part.strip(), time.time()))
            await self.client.send_message(target, part, link_preview=False)

    async def send_file_to_self(self, path: str, caption: str = "") -> None:
        if not self.connected():
            raise TgUserError("Shaxsiy Telegram ulanmagan.")
        await self.client.send_file("me", path, caption=(JARVIS_PREFIX + caption) if caption else JARVIS_PREFIX.strip())

    async def notify_self(self, text: str) -> bool:
        if not self.connected():
            return False
        try:
            await self.send("me", text)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("Saqlangan xabarlarga yuborilmadi: %s", exc)
            return False


account = UserAccount()


def connected() -> bool:
    return account.connected()
