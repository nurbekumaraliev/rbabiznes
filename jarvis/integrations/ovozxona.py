"""Ovozxona — foydalanuvchining o'z lokal ovoz studiyasi (D:\\Ovozxona, http://127.0.0.1:7860).

Klonlangan ovozlarda matndan nutq (o'zbek/rus), ovozdan ovozga, shovqin tozalash. Hammasi kompyuterda ishlaydi.
"""
from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .. import settings

DEFAULT_URL = "http://127.0.0.1:7860"
LETTERS_PER_SEC = 12.0  # Ovozxona README: o'zbek/rus nutqida o'rtacha


class OvozxonaError(Exception):
    pass


def base_url() -> str:
    return (settings.get("integrations", "ovozxona", "url") or DEFAULT_URL).rstrip("/")


_reach: tuple[float, bool] = (0.0, False)


def reachable() -> bool:
    """Ovozxona ishlab turibdimi (tez, 30 s keshlanadi)."""
    global _reach
    if time.monotonic() - _reach[0] < 30:
        return _reach[1]
    u = urlparse(base_url())
    try:
        with socket.create_connection((u.hostname or "127.0.0.1", u.port or 80), timeout=0.4):
            ok = True
    except OSError:
        ok = False
    _reach = (time.monotonic(), ok)
    return ok


async def _get(path: str, timeout: float = 15) -> Any:
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.get(base_url() + path)
    except httpx.HTTPError as exc:
        raise OvozxonaError("Ovozxona ishlamayapti. D:\\Ovozxona\\Ovozxona.bat ni ishga tushiring.") from exc
    if r.status_code >= 400:
        raise OvozxonaError(f"Ovozxona: {_detail(r)}")
    return r.json()


def _detail(r: httpx.Response) -> str:
    try:
        return str(r.json().get("detail") or r.status_code)
    except ValueError:
        return f"HTTP {r.status_code}"


async def status() -> dict[str, Any]:
    return await _get("/api/status", timeout=8)


async def voices() -> list[dict[str, Any]]:
    data = await _get("/api/voices")
    return data if isinstance(data, list) else []


async def find_voice(name: str = "") -> dict[str, Any]:
    items = await voices()
    if not items:
        raise OvozxonaError("Ovozxona'da hali ovoz yo'q. Avval u yerda ovozingizni klonlang (10 s – 3 daq yozuv).")
    want = (name or settings.get("integrations", "ovozxona", "default_voice") or "").strip().lower()
    if want:
        for v in items:
            if want in (v.get("id", "").lower(), v.get("name", "").lower()):
                return v
        for v in items:
            if want in v.get("name", "").lower():
                return v
        raise OvozxonaError("Bunday ovoz topilmadi. Mavjud ovozlar: " + ", ".join(v.get("name", "") for v in items))
    return items[0]  # eng yangi ovoz


Progress = Callable[[str], Awaitable[None]] | None


async def _wait_job(jid: str, expected: float, progress: Progress) -> dict[str, Any]:
    deadline = time.monotonic() + max(120.0, expected * 3 + 60)
    last = ""
    while time.monotonic() < deadline:
        job = await _get(f"/api/jobs/{jid}", timeout=10)
        st = job.get("status")
        if st == "tayyor":
            return job.get("result") or {}
        if st in ("xato", "bekor"):
            raise OvozxonaError(f"Ovozxona: {job.get('error') or job.get('stage') or st}")
        if progress:
            note = f"Ovozxona: {job.get('stage') or st} {int(100 * float(job.get('progress') or 0))}%"
            if job.get("ahead"):
                note += f" (navbatda oldinda {job['ahead']} ta ish)"
            if note != last:
                last = note
                await progress(note)
        await asyncio.sleep(2)
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            await c.post(f"{base_url()}/api/jobs/{jid}/cancel")
    except httpx.HTTPError:
        pass
    raise OvozxonaError("Ovozxona juda uzoq ishladi, ish bekor qilindi.")


async def download(hid: str, dest: Path, fmt: str = "mp3") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.get(f"{base_url()}/api/history/{hid}/audio", params={"fmt": fmt})
    if r.status_code >= 400:
        raise OvozxonaError(f"Audio olinmadi: {_detail(r)}")
    dest.write_bytes(r.content)
    return dest


def estimate_seconds(text: str, lang: str, mode: str, st: dict[str, Any] | None) -> float:
    audio = len("".join(text.split())) / LETTERS_PER_SEC
    rtf = ((st or {}).get("rtf") or {}).get(f"{lang}_{mode}") or (6.7 if mode == "expressive" else 1.6)
    return audio * float(rtf)


async def speak(text: str, dest: Path, voice: str = "", lang: str = "uz", mode: str = "expressive",
                speed: float = 1.0, exaggeration: float = 0.5, progress: Progress = None) -> dict[str, Any]:
    """Matn → klonlangan ovozda audio fayl. Natija meta (id, duration, voice_name...) + path."""
    if lang not in ("uz", "ru"):
        raise OvozxonaError("Ovozxona faqat o'zbek (uz) va rus (ru) tilida gapiradi.")
    if mode not in ("fast", "expressive"):
        mode = "expressive"
    v = await find_voice(voice)
    st = await status()
    engines = st.get("engines") or {}
    if engines.get(mode) != "tayyor" or engines.get("vc") != "tayyor":
        raise OvozxonaError("Ovozxona modellari hali yuklanmoqda (taxminan 40 s). Birozdan keyin qayta urinib ko'ring.")
    payload = {"voice_id": v["id"], "text": text, "lang": lang, "mode": mode, "speed": speed,
               "exaggeration": exaggeration}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{base_url()}/api/tts", json=payload)
    if r.status_code >= 400:
        raise OvozxonaError(f"Ovozxona: {_detail(r)}")
    meta = await _wait_job(r.json()["job_id"], estimate_seconds(text, lang, mode, st), progress)
    meta["voice_name"] = meta.get("voice_name") or v.get("name")
    meta["path"] = str(await download(meta["id"], dest.with_suffix(".mp3")))
    return meta


async def convert(src: Path, dest: Path, voice: str = "", progress: Progress = None) -> dict[str, Any]:
    """Ovozdan ovozga: yozuvdagi nutqni tanlangan klon ovozga aylantiradi (ohang saqlanadi)."""
    v = await find_voice(voice)
    async with httpx.AsyncClient(timeout=120) as c:
        with src.open("rb") as fh:
            r = await c.post(f"{base_url()}/api/s2s", data={"voice_id": v["id"]}, files={"file": (src.name, fh)})
    if r.status_code >= 400:
        raise OvozxonaError(f"Ovozxona: {_detail(r)}")
    meta = await _wait_job(r.json()["job_id"], 120, progress)
    meta["path"] = str(await download(meta["id"], dest.with_suffix(".mp3")))
    return meta


async def denoise(src: Path, dest: Path) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=300) as c:
        with src.open("rb") as fh:
            r = await c.post(f"{base_url()}/api/isolate", files={"file": (src.name, fh)})
    if r.status_code >= 400:
        raise OvozxonaError(f"Ovozxona: {_detail(r)}")
    meta = r.json()
    meta["path"] = str(await download(meta["id"], dest.with_suffix(".mp3")))
    return meta


async def test() -> str:
    st = await status()
    items = await voices()
    engines = st.get("engines") or {}
    ready = all(engines.get(k) == "tayyor" for k in ("fast", "vc"))
    return (f"Ulandi: modellar {'tayyor' if ready else 'yuklanmoqda'}, ovozlar: "
            + (", ".join(v.get("name", "") for v in items) or "hali yo'q"))
