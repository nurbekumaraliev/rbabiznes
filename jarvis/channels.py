"""Kanallarni AI sotuvchi va Jarvisga ulash: Telegram (polling), WhatsApp va Instagram (webhook)."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from . import config
from .integrations import meta
from .integrations import telegram as tg
from .integrations.telegram_user import account as tg_user
from .llm import router
from .seller import seller

log = logging.getLogger("jarvis.channels")
MEDIA = config.DATA / "media"


async def _voice_to_text(path: Path) -> str:
    try:
        text = await router.transcribe(str(path))
        return f"🎤 {text}" if text else "[Ovozli xabar — tushunarsiz]"
    except Exception as exc:  # noqa: BLE001
        log.warning("Ovoz matnga aylanmadi: %s", exc)
        return "[Mijoz ovozli xabar yubordi, lekin uni o'qib bo'lmadi — yozib yuborishini so'ra]"


async def _image_to_text(path: Path, caption: str) -> str:
    try:
        desc = await router.describe_image(
            str(path), "Bu rasmni sotuvchi uchun 1-2 gapda tasvirla (qanday mahsulot, rang, matn bo'lsa o'qi).")
        return f"[Mijoz rasm yubordi: {desc.strip()}] {caption}".strip()
    except Exception:  # noqa: BLE001
        return f"[Mijoz rasm yubordi] {caption}".strip()


# ---------------- Telegram ----------------
async def telegram_customer(msg: dict[str, Any]) -> None:
    chat_id = str(msg["chat"]["id"])
    user = msg.get("from") or {}
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x)
    username = user.get("username") or ""
    text = (msg.get("text") or "").strip()
    if text.startswith("/start"):
        text = "Assalomu alaykum"
    if not text:
        if msg.get("voice") or msg.get("audio"):
            fid = (msg.get("voice") or msg.get("audio"))["file_id"]
            text = await _voice_to_text(await tg.download_file(fid, MEDIA))
        elif msg.get("photo"):
            path = await tg.download_file(msg["photo"][-1]["file_id"], MEDIA)
            text = await _image_to_text(path, msg.get("caption") or "")
        elif msg.get("contact"):
            c = msg["contact"]
            text = f"Telefon raqamim: {c.get('phone_number')}"
        elif msg.get("location"):
            loc = msg["location"]
            text = f"[Joylashuv yubordi: {loc.get('latitude')}, {loc.get('longitude')}]"
        else:
            text = msg.get("caption") or "[Mijoz fayl/stiker yubordi]"
    await seller.incoming("telegram", chat_id, text, name=name, username=username)


OwnerHandler = Callable[[str, Callable[[str], Awaitable[None]]], Awaitable[None]]
_owner_handler: OwnerHandler | None = None


def set_owner_handler(fn: OwnerHandler) -> None:
    global _owner_handler
    _owner_handler = fn


async def telegram_owner(msg: dict[str, Any]) -> None:
    """Egasi botga yozsa — bu Jarvisga telefondan buyruq."""
    chat_id = str(msg["chat"]["id"])
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if not text and (msg.get("voice") or msg.get("audio")):
        fid = (msg.get("voice") or msg.get("audio"))["file_id"]
        text = (await _voice_to_text(await tg.download_file(fid, MEDIA))).removeprefix("🎤 ")
    # Video/rasm fayl qilib yuborilsa (Instagram/YouTube'dan saqlangan yoki forward) — Jarvis «ko'radi»
    vid = msg.get("video") or msg.get("video_note") or msg.get("animation")
    doc = msg.get("document") or {}
    if not vid and str(doc.get("mime_type", "")).startswith("video/"):
        vid = doc
    photo = (msg.get("photo") or [None])[-1]
    media = vid or photo
    if media:
        if int(media.get("file_size") or 0) > 20 * 1024 * 1024:
            await tg.send_message(chat_id, "Bu fayl 20 MB dan katta — Telegram bot uni yuklab bera olmaydi. "
                                           "Videoning havolasini (YouTube/Instagram) yuboring.")
            return
        try:
            path = await tg.download_file(media["file_id"], MEDIA)
        except Exception as exc:  # noqa: BLE001
            await tg.send_message(chat_id, f"Faylni yuklab bo'lmadi: {exc}")
            return
        kind = "video" if vid else "rasm"
        text = f"[Egasi {kind} yubordi: {path}] " + (text or ("Ko'rib, nima ekanini aytib ber." if vid else
                                                                "Rasmda nima bor? Aytib ber."))
    if not text or text.lower() in ("/start", "/help"):
        await tg.send_message(chat_id, "Men RBA Biznes yordamchisiman. Shu yerga buyruq yozing yoki ovozli xabar yuboring — "
                                       "kompyuterdagi tizim bajaradi. Xavfli amallar kompyuterda tasdiqlanadi.")
        return
    if not _owner_handler:
        await tg.send_message(chat_id, "Tizim hali tayyor emas.")
        return
    await tg.send_typing(chat_id)

    async def reply(answer: str) -> None:
        await tg.send_message(chat_id, answer or "Bajarildi.")

    await _owner_handler(text, reply)


poller = tg.Poller(on_customer=telegram_customer, on_owner=telegram_owner)


# ---------------- WhatsApp ----------------
async def whatsapp_payload(payload: dict[str, Any]) -> None:
    for item in meta.wa_parse(payload):
        text = item["text"]
        try:
            if item["media_id"] and item["type"] in ("audio", "voice"):
                text = await _voice_to_text(await meta.wa_download(item["media_id"], MEDIA))
            elif item["media_id"] and item["type"] == "image":
                text = await _image_to_text(await meta.wa_download(item["media_id"], MEDIA), text)
        except Exception as exc:  # noqa: BLE001
            log.warning("WhatsApp media: %s", exc)
        if not text:
            text = f"[Mijoz {item['type']} yubordi]"
        await seller.incoming("whatsapp", item["from"], text, name=item.get("name", ""))


# ---------------- Instagram ----------------
async def instagram_payload(payload: dict[str, Any]) -> None:
    for item in meta.ig_parse(payload):
        text = item["text"]
        try:
            if item.get("audio_url"):
                path = await meta.download_url(item["audio_url"], MEDIA / f"ig-{item['id'] or 'audio'}.mp4")
                text = await _voice_to_text(path)
            elif item.get("image_url"):
                path = await meta.download_url(item["image_url"], MEDIA / f"ig-{item['id'] or 'img'}.jpg")
                text = await _image_to_text(path, "" if text.startswith("[") else text)
        except Exception as exc:  # noqa: BLE001
            log.warning("Instagram media: %s", exc)
        name = await meta.ig_profile_name(item["from"])
        await seller.incoming("instagram", item["from"], text, name=name)


def register_senders() -> None:
    async def tg_send(ext_id: str, text: str) -> None:
        await tg.send_message(ext_id, text)

    async def test_send(ext_id: str, text: str) -> None:
        return None  # sinov suhbati faqat Jarvis oynasida ko'rinadi

    seller.senders.update({"telegram": tg_send, "whatsapp": meta.wa_send, "instagram": meta.ig_send,
                           "telegram_user": tg_user.send, "test": test_send, "web": test_send})


# ---------------- Shaxsiy Telegram akkaunt ----------------
async def _tg_user_customer(sender_id: str, text: str, name: str, username: str) -> None:
    await seller.incoming("telegram_user", sender_id, text, name=name, username=username)


async def _tg_user_owner(text: str, reply) -> None:
    if _owner_handler:
        await _owner_handler(text, reply)


async def _voice_hook(path: Path, _caption: str) -> str:
    return await _voice_to_text(path)


async def _tg_user_owner_wrote(peer_id: str, text: str) -> None:
    await seller.owner_wrote("telegram_user", peer_id, text)


tg_user.on_customer = _tg_user_customer
tg_user.on_owner = _tg_user_owner
tg_user.on_owner_wrote = _tg_user_owner_wrote
tg_user.voice_to_text = _voice_hook
tg_user.image_to_text = _image_to_text


def start_background() -> list[asyncio.Task]:
    from .integrations.tg_caller import caller

    register_senders()
    return [asyncio.create_task(poller.run(), name="telegram-poller"),
            asyncio.create_task(tg_user.start(), name="telegram-user"),
            asyncio.create_task(caller.listen_forever(), name="telegram-caller"),
            asyncio.create_task(meta.ig_refresh_loop(), name="instagram-token-refresh")]
