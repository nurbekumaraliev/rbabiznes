"""Meta: WhatsApp Cloud API va Instagram Messaging API (webhook + xabar yuborish)."""
from __future__ import annotations

import hashlib
import hmac
import logging
from pathlib import Path
from typing import Any

import httpx

from .. import settings

log = logging.getLogger("jarvis.meta")
VERSION = "v27.0"
FB_GRAPH = f"https://graph.facebook.com/{VERSION}"
IG_GRAPH = f"https://graph.instagram.com/{VERSION}"


class MetaError(Exception):
    pass


def cfg(name: str) -> dict[str, Any]:
    return settings.get("integrations", name) or {}


def wa_connected() -> bool:
    c = cfg("whatsapp")
    return bool(c.get("access_token") and c.get("phone_number_id"))


IG_SLOTS = (("access_token", "ig_user_id"), ("access_token_2", "ig_user_id_2"))


def ig_accounts() -> list[dict[str, str]]:
    """Ulangan Instagram akkauntlari: [{slot, token, user_id}] (1-chisi — asosiy)."""
    c = cfg("instagram")
    out = []
    for i, (tok_key, id_key) in enumerate(IG_SLOTS, 1):
        token = (c.get(tok_key) or "").strip()
        if token:
            out.append({"slot": str(i), "token": token, "user_id": str(c.get(id_key) or "")})
    return out


def ig_connected() -> bool:
    return bool(ig_accounts())


def verify(name: str, query: dict[str, str]) -> str | None:
    """Meta webhookni tasdiqlash (GET): hub.challenge ni qaytaradi."""
    if query.get("hub.mode") == "subscribe" and query.get("hub.verify_token") == cfg(name).get("verify_token"):
        return query.get("hub.challenge", "")
    return None


def signature_ok(name: str, body: bytes, header: str | None) -> bool:
    secret = (cfg(name).get("app_secret") or "").strip()
    if not secret:
        return True  # App secret kiritilmagan — imzo tekshirilmaydi (Integratsiyalar sahifasida tavsiya qilinadi)
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def _chunks(text: str, size: int) -> list[str]:
    out = []
    while text:
        cut = text.rfind("\n", 0, size) if len(text) > size else len(text)
        cut = cut if cut > size // 2 else min(size, len(text))
        out.append(text[:cut])
        text = text[cut:].lstrip()
    return out or ["…"]


async def _post(url: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(url, json=payload, headers={"Authorization": f"Bearer {token}"})
    data = r.json() if r.content else {}
    if r.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        raise MetaError(f"{err.get('message', r.status_code)} (kod {err.get('code', '')})")
    return data


# ---------------- WhatsApp ----------------
async def wa_send(to: str, text: str) -> None:
    c = cfg("whatsapp")
    for part in _chunks(text, 4000):
        await _post(f"{FB_GRAPH}/{c['phone_number_id']}/messages", c["access_token"], {
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": to,
            "type": "text", "text": {"body": part, "preview_url": False}})


def wa_parse(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value") or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                item = {"from": m.get("from"), "name": names.get(m.get("from"), ""), "id": m.get("id"),
                        "type": m.get("type"), "text": "", "media_id": None}
                t = m.get("type")
                if t == "text":
                    item["text"] = (m.get("text") or {}).get("body", "")
                elif t in ("audio", "voice"):
                    item["media_id"] = (m.get(t) or {}).get("id")
                elif t in ("image", "video", "document"):
                    item["media_id"] = (m.get(t) or {}).get("id")
                    item["text"] = (m.get(t) or {}).get("caption", "")
                elif t == "button":
                    item["text"] = (m.get("button") or {}).get("text", "")
                elif t == "interactive":
                    inter = m.get("interactive") or {}
                    item["text"] = ((inter.get("button_reply") or inter.get("list_reply") or {}).get("title", ""))
                elif t == "location":
                    loc = m.get("location") or {}
                    item["text"] = f"[Joylashuv: {loc.get('latitude')}, {loc.get('longitude')} {loc.get('address', '')}]"
                out.append(item)
    return out


async def wa_download(media_id: str, dest_dir: Path) -> Path:
    c = cfg("whatsapp")
    headers = {"Authorization": f"Bearer {c['access_token']}"}
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        meta = (await client.get(f"{FB_GRAPH}/{media_id}", headers=headers)).json()
        if "url" not in meta:
            raise MetaError(f"Media topilmadi: {meta}")
        r = await client.get(meta["url"], headers=headers)
        r.raise_for_status()
    ext = {"audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "image/jpeg": ".jpg",
           "image/png": ".png", "video/mp4": ".mp4"}.get((meta.get("mime_type") or "").split(";")[0], ".bin")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"wa-{media_id}{ext}"
    dest.write_bytes(r.content)
    return dest


async def wa_test() -> str:
    c = cfg("whatsapp")
    if not wa_connected():
        raise MetaError("Access token va Phone number ID kerak.")
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(f"{FB_GRAPH}/{c['phone_number_id']}",
                             params={"fields": "display_phone_number,verified_name,quality_rating"},
                             headers={"Authorization": f"Bearer {c['access_token']}"})
    data = r.json()
    if "error" in data:
        raise MetaError(data["error"].get("message", "xato"))
    return f"Ulandi: {data.get('verified_name', '')} {data.get('display_phone_number', '')}"


# ---------------- Instagram ----------------
_route: dict[str, str] = {}  # mijoz IGSID -> u yozgan akkauntimiz ID si (javob o'sha akkauntdan ketadi)


def _ig_token(account_id: str = "") -> str:
    accounts = ig_accounts()
    if not accounts:
        raise MetaError("Instagram access token kiritilmagan.")
    for acc in accounts:
        if account_id and acc["user_id"] == account_id:
            return acc["token"]
    return accounts[0]["token"]


async def ig_send(recipient: str, text: str) -> None:
    token = _ig_token(_route.get(recipient, ""))
    for part in _chunks(text, 950):
        await _post(f"{IG_GRAPH}/me/messages", token,
                    {"recipient": {"id": recipient}, "message": {"text": part}})


def ig_parse(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    own = {a["user_id"] for a in ig_accounts() if a["user_id"]}
    for entry in payload.get("entry", []):
        account = str(entry.get("id") or "")
        for ev in entry.get("messaging", []) or []:
            msg = ev.get("message") or {}
            sender = str((ev.get("sender") or {}).get("id", ""))
            if not msg or msg.get("is_echo") or sender in own:
                continue
            if account:
                _route[sender] = account
            item = {"from": sender, "id": msg.get("mid"), "text": msg.get("text", ""), "audio_url": None,
                    "image_url": None}
            for att in msg.get("attachments", []) or []:
                url = (att.get("payload") or {}).get("url")
                if att.get("type") == "audio":
                    item["audio_url"] = url
                elif att.get("type") in ("image", "share", "story_mention"):
                    item["image_url"] = url
                    item["text"] = item["text"] or "[Mijoz rasm/post yubordi]"
            if item["text"] or item["audio_url"]:
                out.append(item)
    return out


async def ig_profile_name(igsid: str) -> str:
    try:
        token = _ig_token(_route.get(igsid, ""))
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{IG_GRAPH}/{igsid}", params={"fields": "name,username",
                                                                  "access_token": token})
        data = r.json()
        return data.get("name") or data.get("username") or ""
    except Exception:  # noqa: BLE001
        return ""


async def download_url(url: str, dest: Path) -> Path:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        r = await client.get(url)
        r.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return dest


async def ig_me(token: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(f"{IG_GRAPH}/me", params={"fields": "user_id,username,name", "access_token": token})
    data = r.json()
    if "error" in data:
        raise MetaError(data["error"].get("message", "xato"))
    return data


async def ig_test() -> str:
    accounts = ig_accounts()
    if not accounts:
        raise MetaError("Access token kerak.")
    ok, bad = [], []
    for acc in accounts:
        try:
            data = await ig_me(acc["token"])
        except Exception as exc:  # noqa: BLE001
            bad.append(f"{acc['slot']}-akkaunt: {exc}")
            continue
        uid = str(data.get("user_id") or "")
        if uid and uid != acc["user_id"]:
            settings.update(["integrations", "instagram"], {IG_SLOTS[int(acc["slot"]) - 1][1]: uid})
        ok.append("@" + str(data.get("username", "")))
    if not ok:
        raise MetaError("; ".join(bad))
    return "Ulandi: " + ", ".join(ok) + (f" (xato: {'; '.join(bad)})" if bad else "")


# Instagram kaliti 60 kun yashaydi. Har 5 kunda yangilab turamiz (kaliti kamida 1 kunlik bo'lishi kerak).
REFRESH_EVERY = 5 * 86400


async def ig_refresh_due() -> None:
    import time

    c = cfg("instagram")
    now = time.time()
    for i, (tok_key, _id_key) in enumerate(IG_SLOTS, 1):
        token = (c.get(tok_key) or "").strip()
        stamp = f"refreshed_{i}"
        if not token or now - float(c.get(stamp) or 0) < REFRESH_EVERY:
            continue
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                r = await client.get("https://graph.instagram.com/refresh_access_token",
                                     params={"grant_type": "ig_refresh_token", "access_token": token})
            data = r.json()
        except Exception as exc:  # noqa: BLE001
            log.warning("Instagram kalitini yangilab bo'lmadi (%s-akkaunt): %s", i, type(exc).__name__)
            continue
        if data.get("access_token"):
            settings.update(["integrations", "instagram"], {tok_key: data["access_token"], stamp: now})
            log.info("Instagram kaliti yangilandi (%s-akkaunt)", i)
        else:
            # Kalit hali 1 kunlik emas yoki eskirgan — ertaga yana urinib ko'ramiz.
            settings.update(["integrations", "instagram"], {stamp: now - REFRESH_EVERY + 86400})
            log.warning("Instagram kaliti yangilanmadi (%s-akkaunt): %s", i,
                        (data.get("error") or {}).get("message", "noma'lum"))


async def ig_refresh_loop() -> None:
    import asyncio

    while True:
        try:
            await ig_refresh_due()
        except Exception as exc:  # noqa: BLE001
            log.warning("Instagram yangilash: %s", exc)
        await asyncio.sleep(6 * 3600)
