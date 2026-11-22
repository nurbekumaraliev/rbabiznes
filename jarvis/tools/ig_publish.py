"""Instagram Reels joylash — rasmiy Instagram API (Instagram Login), o'z akkauntlaringizga.

Oqim (Meta hujjati: Content Publishing, resumable upload):
  1) POST /{ig-user-id}/media  media_type=REELS, upload_type=resumable  -> {id, uri}
  2) POST {uri} (rupload.facebook.com) — mp4 baytlari, sarlavhalar: Authorization: OAuth <token>, offset, file_size
  3) GET /{container-id}?fields=status_code — FINISHED bo'lguncha kutish
  4) POST /{ig-user-id}/media_publish  creation_id=<container-id>
Video ommaviy havolaga yuklanishi shart emas — fayl to'g'ridan-to'g'ri Meta serveriga yuboriladi.
Limit: 24 soatda 50 ta API orqali post (content_publishing_limit bilan tekshiriladi).
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx

from .. import config, settings
from . import P, ToolError, params, tool
from .social import IG_API, _ig_connected, _pick_ig_account, ig_get


def _auto() -> bool:
    from .. import business

    return bool((business.get("content") or {}).get("auto_publish"))


def _risk(_args: dict[str, Any]) -> str:
    # Egasi «avtomatik joylash» ni yoqsa — so'ramasdan; aks holda har safar ruxsat so'raladi
    return "safe" if _auto() else "ask"


def _resolve(path: str) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = config.WORKSPACE / path
    if not p.exists():
        raise ToolError(f"Video topilmadi: {p}")
    if p.suffix.lower() not in (".mp4", ".mov"):
        raise ToolError("Reels uchun .mp4 (H.264 + AAC) fayl kerak.")
    if p.stat().st_size > 300 * 1024 * 1024:
        raise ToolError("Fayl 300 MB dan katta — avval siqing (edit_video).")
    return p


async def _post(client: httpx.AsyncClient, url: str, data: dict[str, Any]) -> dict[str, Any]:
    r = await client.post(url, data=data)
    try:
        out = r.json()
    except ValueError as exc:
        raise ToolError(f"Instagram javobi tushunarsiz (HTTP {r.status_code}).") from exc
    if "error" in out:
        raise ToolError(f"Instagram API: {out['error'].get('message')}")
    return out


@tool(
    "instagram_publish", "Instagram Reels joylash",
    "Publish a vertical video as an Instagram Reel to the business's connected Instagram account (official "
    "API, direct file upload). Video: 9:16 mp4, 3–90 s recommended (max 15 min), H.264/AAC. Write a caption that "
    "fits Instagram (hook in the first line, 1–3 short lines, call to action, 3–8 relevant hashtags at the end). "
    "account: '1' or '2' or the username. share_to_feed=true also shows it on the profile grid. "
    "Returns the permalink.",
    params(["video", "caption"],
           video=P("string", "Path to the mp4 (absolute or relative to the workspace)"),
           caption=P("string", "Caption with hashtags (max 2200 characters)"),
           account=P("string", "'1', '2' or username. Empty = 1st account"),
           share_to_feed=P("boolean", "Also show on the profile grid (default true)"),
           thumb_offset_ms=P("integer", "Cover frame position in milliseconds (optional)")),
    risk_fn=_risk, available=lambda: _ig_connected(), timeout=1200,
)
async def instagram_publish(video: str, caption: str, account: str = "", share_to_feed: bool = True,
                            thumb_offset_ms: int = 0, ctx=None) -> str:
    path = _resolve(video)
    if len(caption) > 2200:
        raise ToolError("Caption 2200 belgidan oshmasin.")
    token, me = await _pick_ig_account(account)
    uid = me.get("id")
    # 24 soatlik limit
    try:
        lim = await ig_get(f"{uid}/content_publishing_limit", token, fields="quota_usage,config")
        row = (lim.get("data") or [{}])[0]
        used, total = row.get("quota_usage", 0), (row.get("config") or {}).get("quota_total", 50)
        if used >= total:
            raise ToolError(f"@{me.get('username')}: 24 soatlik joylash limiti tugagan ({used}/{total}).")
    except ToolError as exc:
        if "limit" in str(exc):
            raise
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=600, write=600)) as client:
        data: dict[str, Any] = {"media_type": "REELS", "upload_type": "resumable", "caption": caption,
                                "share_to_feed": "true" if share_to_feed else "false", "access_token": token}
        if thumb_offset_ms:
            data["thumb_offset"] = str(int(thumb_offset_ms))
        cont = await _post(client, f"{IG_API}/{uid}/media", data)
        cid, uri = cont.get("id"), cont.get("uri")
        if not cid or not uri:
            # Ba'zi ilovalarda to'g'ridan-to'g'ri yuklash faqat «Facebook Login» yo'lida ochiq
            raise ToolError(f"Instagram yuklash manzilini bermadi: {cont}. Instagram akkaunt Facebook sahifaga bog'langan Business/Creator bo'lishi va kalitda instagram_business_content_publish ruxsati bo'lishi kerak.")
        if ctx:
            await ctx.progress(f"@{me.get('username')}: video yuklanmoqda ({path.stat().st_size // 1048576} MB)…")
        # moov atom boshida bo'lishi shart (+faststart) — nusxa tez, qayta kodlamasdan
        fast = path.with_name(path.stem + '.ig.mp4')
        try:
            from .media import run_ffmpeg

            await run_ffmpeg(['-i', str(path), '-c', 'copy', '-movflags', '+faststart', str(fast)], 300)
            body = await asyncio.to_thread(fast.read_bytes)
        finally:
            fast.unlink(missing_ok=True)
        r = await client.post(uri, content=body, headers={"Authorization": f"OAuth {token}", "offset": "0",
                                                          "file_size": str(len(body))})
        if r.status_code >= 400:
            raise ToolError(f"Video yuklanmadi (HTTP {r.status_code}): {r.text[:300]}")
        # Meta videoni qayta ishlaydi — FINISHED ni kutamiz (eng ko'pi ~10 daqiqa)
        status = ""
        for _ in range(120):
            st = await ig_get(cid, token, fields="status_code,status")
            status = st.get("status_code", "")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise ToolError(f"Instagram videoni qabul qilmadi: {st.get('status') or status}. "
                                "Format: 9:16, H.264 + AAC, 30 fps, 3 soniyadan uzun.")
            await asyncio.sleep(5)
        else:
            raise ToolError(f"Instagram videoni 10 daqiqada tayyorlamadi (holat: {status}). Keyinroq qayta urining.")
        pub = await _post(client, f"{IG_API}/{uid}/media_publish", {"creation_id": cid, "access_token": token})
    media_id = pub.get("id")
    link = ""
    try:
        link = (await ig_get(str(media_id), token, fields="permalink")).get("permalink", "")
    except ToolError:
        pass
    return f"Reels joylandi: @{me.get('username')} — {link or media_id}"
