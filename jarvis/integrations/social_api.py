"""Ijtimoiy tarmoqlarga joylash: Facebook sahifa, TikTok (Content Posting API), Telegram kanal.

Instagram Reels — tools/ig_publish.py da, YouTube — integrations/youtube.py da.
Hammasi rasmiy API: parol so'ralmaydi, faqat egasi o'zi olgan kalit (token) ishlatiladi.
"""
from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import httpx

from .. import settings
from . import telegram as tg

GRAPH = "https://graph.facebook.com/v27.0"
GRAPH_VIDEO = "https://graph-video.facebook.com/v27.0"
TIKTOK = "https://open.tiktokapis.com"


class SocialError(Exception):
    pass


def _cfg(name: str) -> dict[str, Any]:
    return settings.get("integrations", name) or {}


# ---------------- Facebook sahifa ----------------
def fb_connected() -> bool:
    c = _cfg("facebook")
    return bool((c.get("page_id") or "").strip() and (c.get("page_access_token") or "").strip())


def _fb_check(r: httpx.Response) -> dict[str, Any]:
    try:
        data = r.json()
    except ValueError as exc:
        raise SocialError(f"Facebook javobi tushunarsiz (HTTP {r.status_code}).") from exc
    if isinstance(data, dict) and data.get("error"):
        raise SocialError(f"Facebook: {data['error'].get('message')}")
    return data


async def fb_post(text: str, link: str = "") -> str:
    c = _cfg("facebook")
    data = {"message": text, "access_token": c["page_access_token"]}
    if link:
        data["link"] = link
    async with httpx.AsyncClient(timeout=60) as client:
        out = _fb_check(await client.post(f"{GRAPH}/{c['page_id']}/feed", data=data))
    return f"https://facebook.com/{out.get('id')}"


async def fb_photo(path: Path, caption: str = "") -> str:
    c = _cfg("facebook")
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=300, write=300)) as client:
        with path.open("rb") as fh:
            out = _fb_check(await client.post(f"{GRAPH}/{c['page_id']}/photos",
                                              data={"caption": caption, "access_token": c["page_access_token"]},
                                              files={"source": (path.name, fh)}))
    return f"https://facebook.com/{out.get('post_id') or out.get('id')}"


async def fb_video(path: Path, title: str = "", description: str = "") -> str:
    c = _cfg("facebook")
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=900, write=900)) as client:
        with path.open("rb") as fh:
            out = _fb_check(await client.post(
                f"{GRAPH_VIDEO}/{c['page_id']}/videos",
                data={"title": title[:250], "description": description, "access_token": c["page_access_token"]},
                files={"source": (path.name, fh, "video/mp4")}))
    return f"https://facebook.com/{out.get('id')}"


async def fb_test() -> str:
    c = _cfg("facebook")
    if not fb_connected():
        raise SocialError("Sahifa ID va sahifa tokeni kiritilmagan.")
    async with httpx.AsyncClient(timeout=30) as client:
        out = _fb_check(await client.get(f"{GRAPH}/{c['page_id']}",
                                         params={"fields": "name,fan_count", "access_token": c["page_access_token"]}))
    return f"Ulandi: «{out.get('name')}» sahifasi ({out.get('fan_count', 0)} obunachi)"


# ---------------- TikTok (Content Posting API) ----------------
def tiktok_connected() -> bool:
    return bool((_cfg("tiktok").get("access_token") or "").strip())


def _tt_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_cfg('tiktok')['access_token'].strip()}",
            "Content-Type": "application/json; charset=UTF-8"}


def _tt_check(r: httpx.Response) -> dict[str, Any]:
    try:
        data = r.json()
    except ValueError as exc:
        raise SocialError(f"TikTok javobi tushunarsiz (HTTP {r.status_code}).") from exc
    err = data.get("error") or {}
    if err.get("code") not in (None, "", "ok"):
        code = err.get("code")
        hint = ""
        if code == "unaudited_client_can_only_post_to_private_accounts":
            hint = (" TikTok ilovangiz hali tekshiruvdan (audit) o'tmagan: to'g'ridan-to'g'ri ochiq post mumkin emas. "
                    "«Qoralamaga yuborish» rejimini ishlating — video TikTok ilovangizdagi xabarnomaga tushadi.")
        elif code in ("access_token_invalid", "scope_not_authorized"):
            hint = " Token eskirgan yoki ruxsat (video.upload / video.publish) berilmagan."
        raise SocialError(f"TikTok: {code} — {err.get('message')}.{hint}")
    return data.get("data") or {}


async def tiktok_creator() -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30) as client:
        return _tt_check(await client.post(f"{TIKTOK}/v2/post/publish/creator_info/query/", headers=_tt_headers()))


async def tiktok_post(path: Path, caption: str, direct: bool = False) -> str:
    """direct=False — video egasining TikTok «inbox»iga qoralama bo'lib tushadi (u o'zi bir bosishda joylaydi).
    direct=True — to'g'ridan-to'g'ri post (faqat TikTok tekshiruvidan o'tgan ilova uchun ochiq bo'ladi)."""
    size = path.stat().st_size
    chunk = size if size <= 64 * 1024 * 1024 else 10 * 1024 * 1024
    count = 1 if chunk == size else max(1, math.floor(size / chunk))
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=900, write=900)) as client:
        if direct:
            info = await tiktok_creator()
            levels = info.get("privacy_level_options") or ["SELF_ONLY"]
            level = "PUBLIC_TO_EVERYONE" if "PUBLIC_TO_EVERYONE" in levels else levels[0]
            body = {"post_info": {"title": caption[:2200], "privacy_level": level, "disable_duet": False,
                                  "disable_comment": False, "disable_stitch": False, "is_aigc": True},
                    "source_info": source}
            init = _tt_check(await client.post(f"{TIKTOK}/v2/post/publish/video/init/", headers=_tt_headers(),
                                               json=body))
        else:
            init = _tt_check(await client.post(f"{TIKTOK}/v2/post/publish/inbox/video/init/", headers=_tt_headers(),
                                               json={"source_info": source}))
        url, pid = init.get("upload_url"), init.get("publish_id")
        if not url:
            raise SocialError(f"TikTok yuklash manzilini bermadi: {init}")
        data = await asyncio.to_thread(path.read_bytes)
        for i in range(count):
            first = i * chunk
            last = size - 1 if i == count - 1 else first + chunk - 1
            r = await client.put(url, content=data[first:last + 1], headers={
                "Content-Type": "video/mp4", "Content-Length": str(last - first + 1),
                "Content-Range": f"bytes {first}-{last}/{size}"})
            if r.status_code >= 400:
                raise SocialError(f"TikTok videoni qabul qilmadi (HTTP {r.status_code}): {r.text[:200]}")
        status = ""
        for _ in range(40):
            await asyncio.sleep(5)
            st = _tt_check(await client.post(f"{TIKTOK}/v2/post/publish/status/fetch/", headers=_tt_headers(),
                                             json={"publish_id": pid}))
            status = st.get("status", "")
            if status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
                break
            if status == "FAILED":
                raise SocialError(f"TikTok: joylash muvaffaqiyatsiz ({st.get('fail_reason')}).")
    if status == "SEND_TO_USER_INBOX":
        return "TikTok: video akkauntingiz xabarnomasiga (inbox) yuborildi — TikTok ilovasida ochib, «Post» ni bosing."
    if status == "PUBLISH_COMPLETE":
        return "TikTok: video joylandi."
    return f"TikTok: video yuklandi, holat: {status or 'qayta ishlanmoqda'} (publish_id {pid})."


async def tiktok_test() -> str:
    info = await tiktok_creator()
    return f"Ulandi: @{info.get('creator_username') or info.get('creator_nickname') or 'akkaunt'}"


# ---------------- Telegram kanal ----------------
def tg_channel() -> str:
    return str(_cfg("telegram").get("channel") or "").strip()


def tg_channel_connected() -> bool:
    return tg.connected() and bool(tg_channel())


async def tg_channel_post(text: str = "", media: Path | None = None) -> str:
    """Bot kanalda admin bo'lishi kerak (post yozish huquqi bilan)."""
    ch = tg_channel()
    if not ch:
        raise SocialError("Telegram kanal ko'rsatilmagan (Integratsiyalar → Telegram bot → Kanal).")
    if not ch.startswith(("@", "-")):
        ch = "@" + ch
    try:
        if media is not None:
            await tg.send_file(ch, str(media), caption=text)
        else:
            await tg.api("sendMessage", chat_id=ch, text=text[:4096])
    except tg.TelegramError as exc:
        raise SocialError(f"{exc}. Botni kanalga admin qilib qo'shganingizni tekshiring.") from exc
    return f"Telegram kanal: joylandi ({ch})"
