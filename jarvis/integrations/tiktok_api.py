"""TikTok reklama — TikTok Marketing API v1.3 (business-api.tiktok.com), biznesning O'Z reklama kabineti.

Ishlaydi: kampaniyalar ro'yxati, yoqish/to'xtatish, xarajat hisoboti, saytga yo'naltiruvchi video reklama yaratish.
Eslatma: TikTok serverlari ba'zi tarmoqlardan (jumladan O'zbekistondan) ochilmasligi mumkin — shunda
Integratsiyalardagi «Proxy» maydoniga proksi manzilini yozish kerak. TikTok ilovasi TikTok tekshiruvidan
(app review) o'tgan bo'lishi shart. Yaratish qismi rasmiy SDK hujjati bo'yicha yozilgan, lekin jonli kabinetda
sinalmagan — birinchi kampaniyani PAUSED holatda tekshirib ko'ring.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from .. import settings

BASE = "https://business-api.tiktok.com/open_api/v1.3"


class TikTokAdsError(Exception):
    pass


def cfg() -> dict[str, Any]:
    return settings.get("integrations", "tiktok_ads") or {}


def ads_connected() -> bool:
    c = cfg()
    return bool((c.get("access_token") or "").strip() and str(c.get("advertiser_id") or "").strip())


def _client(timeout: float = 60) -> httpx.AsyncClient:
    proxy = (cfg().get("proxy") or (settings.get("integrations", "tiktok", "proxy") or "")).strip() or None
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, read=max(timeout, 300), write=max(timeout, 300)), proxy=proxy)


async def _call(method: str, path: str, *, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None,
                files: dict[str, Any] | None = None, data: dict[str, Any] | None = None, timeout: float = 60) -> dict[str, Any]:
    headers = {"Access-Token": (cfg().get("access_token") or "").strip()}
    try:
        async with _client(timeout) as client:
            if method == "GET":
                q = {k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in (params or {}).items()}
                r = await client.get(f"{BASE}{path}", params=q, headers=headers)
            elif files:
                r = await client.post(f"{BASE}{path}", data=data, files=files, headers=headers)
            else:
                r = await client.post(f"{BASE}{path}", json=body or {}, headers=headers)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise TikTokAdsError("TikTok serveriga ulanib bo'lmadi. Bu tarmoqdan TikTok ochilmasligi mumkin — "
                             "Integratsiyalar → TikTok reklama → «Proxy» ga proksi manzilini yozing.") from exc
    try:
        out = r.json()
    except ValueError as exc:
        raise TikTokAdsError(f"TikTok javobi tushunarsiz (HTTP {r.status_code}).") from exc
    if out.get("code") != 0:
        hint = {40105: " Token noto'g'ri yoki bekor qilingan — qayta ruxsat bering.",
                40100: " So'rovlar limiti — biroz kuting."}.get(out.get("code"), "")
        raise TikTokAdsError(f"TikTok reklama: {out.get('message')} [kod {out.get('code')}].{hint}")
    return out.get("data") or {}


def _adv() -> str:
    return str(cfg().get("advertiser_id") or "").strip()


async def campaigns() -> list[dict[str, Any]]:
    out = await _call("GET", "/campaign/get/", params={"advertiser_id": _adv(), "page_size": 100})
    return out.get("list") or []


async def set_status(campaign_id: str, active: bool) -> str:
    await _call("POST", "/campaign/status/update/", body={
        "advertiser_id": _adv(), "campaign_ids": [str(campaign_id)],
        "operation_status": "ENABLE" if active else "DISABLE"})
    return "ENABLE" if active else "DISABLE"


async def enable(item: dict[str, Any]) -> None:
    """Biz yaratgan kampaniyani to'liq yoqadi: kampaniya, reklama guruhi va e'lonlar."""
    adv = _adv()
    await set_status(item["campaign_id"], True)
    if item.get("adgroup_id"):
        await _call("POST", "/adgroup/status/update/", body={"advertiser_id": adv, "adgroup_ids": [str(item["adgroup_id"])],
                                                             "operation_status": "ENABLE"})
    if item.get("ad_ids"):
        await _call("POST", "/ad/status/update/", body={"advertiser_id": adv, "ad_ids": [str(x) for x in item["ad_ids"]],
                                                        "operation_status": "ENABLE"})


async def pause_all() -> int:
    n = 0
    for c in await campaigns():
        if c.get("operation_status") == "ENABLE":
            await set_status(c["campaign_id"], False)
            n += 1
    return n


async def report(days: int = 7) -> list[dict[str, Any]]:
    out = await _call("GET", "/report/integrated/get/", params={
        "advertiser_id": _adv(), "report_type": "BASIC", "data_level": "AUCTION_CAMPAIGN",
        "dimensions": ["campaign_id", "stat_time_day"],
        "metrics": ["campaign_name", "spend", "impressions", "clicks", "ctr", "cpm", "conversion"],
        "start_date": (date.today() - timedelta(days=days - 1)).isoformat(), "end_date": date.today().isoformat(),
        "page": 1, "page_size": 1000})
    rows = []
    for r in out.get("list") or []:
        d, m = r.get("dimensions") or {}, r.get("metrics") or {}
        rows.append({"campaign_id": d.get("campaign_id"), "day": str(d.get("stat_time_day") or "")[:10],
                     "name": m.get("campaign_name"), "spend": float(m.get("spend") or 0),
                     "impressions": int(float(m.get("impressions") or 0)), "clicks": int(float(m.get("clicks") or 0)),
                     "conversions": float(m.get("conversion") or 0)})
    return rows


async def currency() -> str:
    try:
        out = await _call("GET", "/advertiser/info/", params={"advertiser_ids": [_adv()]})
        return ((out.get("list") or [{}])[0].get("currency")) or "USD"
    except TikTokAdsError:
        return "USD"


async def daily_spend(days: int = 3) -> list[dict[str, Any]]:
    cur = await currency()
    per_day: dict[str, float] = {}
    for r in await report(days):
        per_day[r["day"]] = per_day.get(r["day"], 0.0) + r["spend"]
    return [{"day": d, "spend": round(s, 2), "currency": cur} for d, s in sorted(per_day.items())]


async def create(name: str, video: Path, text: str, daily_budget: float, link: str, display_name: str = "",
                 location_ids: list[str] | None = None) -> dict[str, Any]:
    """Saytga (yoki Telegram/WhatsApp havolasiga) olib boruvchi video reklama. Hammasi o'chirilgan (DISABLE) holatda."""
    if not link:
        raise TikTokAdsError("TikTok reklamasi uchun havola kerak (sayt, Telegram yoki WhatsApp havolasi).")
    adv = _adv()
    stamp = datetime.now().strftime("%m%d-%H%M")
    camp = await _call("POST", "/campaign/create/", body={
        "advertiser_id": adv, "campaign_name": f"{name[:80]} {stamp}", "objective_type": "TRAFFIC",
        "budget_mode": "BUDGET_MODE_INFINITE", "operation_status": "DISABLE"})
    group_body: dict[str, Any] = {
        "advertiser_id": adv, "campaign_id": camp["campaign_id"], "adgroup_name": f"{name[:80]} {stamp}",
        "promotion_type": "WEBSITE", "placement_type": "PLACEMENT_TYPE_NORMAL", "placements": ["PLACEMENT_TIKTOK"],
        "budget_mode": "BUDGET_MODE_DAY", "budget": float(daily_budget), "schedule_type": "SCHEDULE_FROM_NOW",
        "schedule_start_time": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), "optimization_goal": "CLICK",
        "billing_event": "CPC", "bid_type": "BID_TYPE_NO_BID", "pacing": "PACING_MODE_SMOOTH",
        "operation_status": "DISABLE"}
    if location_ids:
        group_body["location_ids"] = location_ids
    group = await _call("POST", "/adgroup/create/", body=group_body)
    raw = video.read_bytes()
    with video.open("rb") as fh:
        up = await _call("POST", "/file/video/ad/upload/", files={"video_file": (video.name, fh, "video/mp4")},
                         data={"advertiser_id": adv, "upload_type": "UPLOAD_BY_FILE",
                               "video_signature": hashlib.md5(raw).hexdigest(),  # noqa: S324 — TikTok talabi
                               "file_name": f"{stamp}-{video.name}"}, timeout=900)
    info = (up if isinstance(up, list) else [up])[0]
    creative: dict[str, Any] = {"ad_name": f"{name[:80]} {stamp}", "ad_format": "SINGLE_VIDEO",
                                "video_id": info.get("video_id"), "ad_text": text[:100], "call_to_action": "LEARN_MORE",
                                "landing_page_url": link, "display_name": (display_name or name)[:40]}
    ad = await _call("POST", "/ad/create/", body={"advertiser_id": adv, "adgroup_id": group["adgroup_id"],
                                                  "creatives": [creative]})
    return {"platform": "tiktok", "name": name, "campaign_id": camp["campaign_id"], "adgroup_id": group["adgroup_id"],
            "ad_ids": ad.get("ad_ids"), "daily_budget": daily_budget, "status": "DISABLE"}


async def test() -> str:
    cs = await campaigns()
    return f"Ulandi: reklama kabineti {_adv()}, kampaniyalar: {len(cs)} ta, valyuta {await currency()}."
