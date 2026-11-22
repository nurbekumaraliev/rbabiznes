"""Meta reklama (Instagram + Facebook) — rasmiy Marketing API (v27.0), biznesning O'Z reklama kabineti.

Nima qiladi: kampaniya → reklama guruhi → kreativ (video yoki rasm) → e'lon yaratadi (har doim PAUSED holatda),
yoqadi/to'xtatadi, xarajat va natijalarni o'qiydi.

Pul xavfsizligi:
  • har bir kampaniya PAUSED yaratiladi — yoqish alohida qadam (egasi tasdiqlaydi yoki sozlamada ruxsat bergan);
  • kunlik byudjet biznes profilidagi chegaradan oshmaydi (ads.daily_budget);
  • Meta kunlik byudjetni bir kunda 75% gacha oshirishi mumkin — shuning uchun growth.ads_guard har soatda
    xarajatni tekshiradi va chegaradan oshsa reklamani to'xtatadi.
To'lov kartasi Meta kabinetida — uni faqat egasi kiritadi; bu modul kartaga tegmaydi.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from .. import business, settings

log = logging.getLogger("jarvis.meta_ads")
VERSION = "v27.0"  # Meta har ~4 oyda yangilaydi; eskirsa (xato 2635) shu yerni o'zgartiring
GRAPH = f"https://graph.facebook.com/{VERSION}"
REGISTRY = business.DIR / "reklama.json"
ZERO_DECIMAL = {"JPY", "KRW", "VND", "CLP", "COP", "CRC", "HUF", "IDR", "ISK", "PYG", "TWD", "UGX", "XAF", "XOF"}
HINTS = {
    190: "Kalit (token) eskirgan yoki noto'g'ri — Integratsiyalar → Meta reklama ga yangi token qo'ying.",
    200: "Ruxsat yetishmaydi: tokenda ads_management, pages_manage_ads bo'lishi va reklama kabineti, sahifa hamda "
         "Instagram shu tizim foydalanuvchisiga biriktirilgan bo'lishi kerak (Business settings).",
    10: "Ruxsat yetishmaydi (ads_management / pages_manage_ads).",
    294: "Ruxsat yetishmaydi (ads_management).",
    17: "Meta so'rovlar limitiga yetildi — 5 daqiqadan keyin qayta urinadi.",
    80004: "Meta so'rovlar limitiga yetildi — biroz kuting.",
    2635: "API versiyasi eskirgan — dasturni yangilang.",
    368: "Meta bu akkauntga vaqtincha cheklov qo'ygan.",
}
SUBHINTS = {
    1885183: "Meta ilovangiz «Development» rejimida — developers.facebook.com da uni «Live» ga o'tkazing.",
    1885272: "Kunlik byudjet Meta minimal talabidan kam.",
    1815199: "Reklama kabinetiga Instagram akkaunt biriktirilmagan (Business settings → Instagram accounts).",
    2446880: "WhatsApp raqami sahifadan uzilgan — qayta bog'lang.",
}


class AdsError(Exception):
    pass


def cfg() -> dict[str, Any]:
    return settings.get("integrations", "meta_ads") or {}


def account_id() -> str:
    a = str(cfg().get("ad_account_id") or "").strip()
    return a if not a or a.startswith("act_") else f"act_{a}"


def connected() -> bool:
    c = cfg()
    return bool((c.get("access_token") or "").strip() and account_id())


def ready_to_create() -> bool:
    return connected() and bool(str(cfg().get("page_id") or "").strip())


def _err(data: dict[str, Any], status: int) -> AdsError:
    e = data.get("error") or {}
    code, sub = e.get("code"), e.get("error_subcode")
    hint = SUBHINTS.get(sub) or HINTS.get(code) or ""
    msg = e.get("error_user_msg") or e.get("message") or f"HTTP {status}"
    return AdsError(f"Meta reklama: {msg}" + (f" ({hint})" if hint else "") + f" [kod {code}/{sub}]")


async def _call(method: str, path: str, *, params: dict[str, Any] | None = None, data: dict[str, Any] | None = None,
                files: dict[str, Any] | None = None, timeout: float = 60) -> dict[str, Any]:
    token = (cfg().get("access_token") or "").strip()
    if not token:
        raise AdsError("Meta reklama ulanmagan (Integratsiyalar → Meta reklama).")
    url = path if path.startswith("http") else f"{GRAPH}/{path.lstrip('/')}"
    payload = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in (data or {}).items() if v is not None}
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, read=max(timeout, 300), write=max(timeout, 300))) as client:
        if method == "GET":
            r = await client.get(url, params={**(params or {}), "access_token": token})
        else:
            payload["access_token"] = token
            r = await client.post(url, data=payload, files=files)
    try:
        out = r.json()
    except ValueError as exc:
        raise AdsError(f"Meta javobi tushunarsiz (HTTP {r.status_code}).") from exc
    if isinstance(out, dict) and out.get("error"):
        raise _err(out, r.status_code)
    return out


_account_cache: dict[str, Any] = {}


async def account(force: bool = False) -> dict[str, Any]:
    if force or _account_cache.get("id") != account_id():
        out = await _call("GET", account_id(), params={
            "fields": "id,account_id,name,account_status,currency,timezone_name,amount_spent,balance,spend_cap,disable_reason"})
        _account_cache.clear()
        _account_cache.update(out)
    return dict(_account_cache)


async def accounts() -> list[dict[str, Any]]:
    out = await _call("GET", "me/adaccounts", params={"fields": "id,name,account_status,currency", "limit": 50})
    return out.get("data") or []


def _minor(amount: float, currency: str) -> int:
    return int(round(amount if currency.upper() in ZERO_DECIMAL else amount * 100))


# ---------------- ro'yxat (biz yaratgan kampaniyalar) ----------------
def registry() -> list[dict[str, Any]]:
    try:
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _remember(item: dict[str, Any]) -> None:
    data = registry()
    data.append(item)
    business.DIR.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_suffix(".tmp")
    tmp.write_text(json.dumps(data[-200:], ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, REGISTRY)


def mark(campaign_id: str, status: str | None, **fields: Any) -> None:
    """Ro'yxatdagi kampaniya holatini/byudjetini yangilaydi (chegarani hisoblash uchun)."""
    data = registry()
    hit = False
    for x in data:
        if x.get("campaign_id") == str(campaign_id):
            if status:
                x["status"] = status
            x.update(fields)
            hit = True
    if hit:
        tmp = REGISTRY.with_suffix(".tmp")
        tmp.write_text(json.dumps(data[-200:], ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, REGISTRY)


# ---------------- media ----------------
async def _upload_video(path: Path, title: str) -> tuple[str, str]:
    with path.open("rb") as fh:
        out = await _call("POST", f"{account_id()}/advideos", data={"title": title[:100]},
                          files={"source": (path.name, fh, "video/mp4")}, timeout=900)
    vid = out.get("id")
    if not vid:
        raise AdsError(f"Meta videoni qabul qilmadi: {out}")
    thumb = ""
    for _ in range(60):  # Meta videoni qayta ishlaydi — tayyor bo'lishini kutamiz (~5 daqiqagacha)
        st = await _call("GET", str(vid), params={"fields": "status,picture,thumbnails"})
        thumb = st.get("picture") or (((st.get("thumbnails") or {}).get("data") or [{}])[0].get("uri") or "")
        state = ((st.get("status") or {}).get("video_status") or "").lower()
        if state == "ready":
            break
        if state == "error":
            raise AdsError("Meta videoni qayta ishlay olmadi. Format: mp4, H.264 + AAC, 9:16.")
        await asyncio.sleep(5)
    return str(vid), thumb


async def _upload_image(path: Path) -> str:
    import base64

    raw = await asyncio.to_thread(path.read_bytes)
    out = await _call("POST", f"{account_id()}/adimages", data={"bytes": base64.b64encode(raw).decode()}, timeout=300)
    images = out.get("images") or {}
    first = next(iter(images.values()), {}) if isinstance(images, dict) else {}
    if not first.get("hash"):
        raise AdsError(f"Meta rasmni qabul qilmadi: {out}")
    return first["hash"]


# ---------------- kampaniya yaratish ----------------
GOALS = {
    # maqsad: (objective, destination_type, optimization_goal, CTA turi, CTA value)
    "instagram": ("OUTCOME_ENGAGEMENT", "INSTAGRAM_DIRECT", "CONVERSATIONS", "INSTAGRAM_MESSAGE",
                  {"app_destination": "INSTAGRAM_DIRECT"}),
    "whatsapp": ("OUTCOME_ENGAGEMENT", "WHATSAPP", "CONVERSATIONS", "WHATSAPP_MESSAGE", {"app_destination": "WHATSAPP"}),
    "messenger": ("OUTCOME_ENGAGEMENT", "MESSENGER", "CONVERSATIONS", "MESSAGE_PAGE", {"app_destination": "MESSENGER"}),
    "website": ("OUTCOME_TRAFFIC", "WEBSITE", "LINK_CLICKS", "LEARN_MORE", None),
}


async def create(name: str, media: Path, text: str, daily_budget: float, goal: str = "instagram", link: str = "",
                 headline: str = "", welcome: str = "", countries: list[str] | None = None, age_min: int = 18,
                 age_max: int = 55, progress=None) -> dict[str, Any]:
    """To'liq zanjir: kampaniya → guruh → media → kreativ → e'lon. Hammasi PAUSED. Qaytadi: id'lar."""
    if goal not in GOALS:
        raise AdsError(f"Maqsad noto'g'ri: {goal}. Mavjud: {', '.join(GOALS)}")
    c = cfg()
    page = str(c.get("page_id") or "").strip()
    if not page:
        raise AdsError("Facebook sahifa ID kiritilmagan (Integratsiyalar → Meta reklama).")
    if goal == "website" and not link:
        raise AdsError("Sayt reklamasi uchun havola (link) kerak.")
    acc = await account()
    cur = acc.get("currency") or "USD"
    objective, dest, opt, cta_type, cta_value = GOALS[goal]
    act = account_id()

    async def say(msg: str) -> None:
        if progress:
            await progress(msg)

    await say("Reklama: kampaniya yaratilmoqda…")
    camp = await _call("POST", f"{act}/campaigns", data={
        "name": name[:200], "objective": objective, "status": "PAUSED", "special_ad_categories": [],
        "is_adset_budget_sharing_enabled": "false"})
    targeting: dict[str, Any] = {"geo_locations": {"countries": [x.upper() for x in (countries or ["UZ"])]},
                                 "age_min": max(18, int(age_min)), "age_max": min(65, int(age_max)),
                                 "targeting_automation": {"advantage_audience": 0}}
    adset_data: dict[str, Any] = {
        "name": f"{name[:150]} — guruh", "campaign_id": camp["id"], "daily_budget": _minor(daily_budget, cur),
        "billing_event": "IMPRESSIONS", "optimization_goal": opt, "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
        "destination_type": dest, "targeting": targeting, "status": "PAUSED"}
    if goal != "website":
        adset_data["promoted_object"] = {"page_id": page}
    adset = await _call("POST", f"{act}/adsets", data=adset_data)

    is_video = media.suffix.lower() in (".mp4", ".mov")
    await say("Reklama: " + ("video" if is_video else "rasm") + " Meta'ga yuklanmoqda…")
    spec: dict[str, Any] = {"page_id": page}
    ig = str(c.get("instagram_user_id") or "").strip()
    if ig:
        spec["instagram_user_id"] = ig
    cta: dict[str, Any] = {"type": cta_type}
    if goal == "website":
        cta["value"] = {"link": link}
    elif cta_value:
        cta["value"] = cta_value
    if is_video:
        vid, thumb = await _upload_video(media, name)
        vd: dict[str, Any] = {"video_id": vid, "message": text, "call_to_action": cta}
        if thumb:
            vd["image_url"] = thumb
        if headline:
            vd["title"] = headline[:80]
        if welcome and goal != "website":
            vd["page_welcome_message"] = welcome[:300]
        spec["video_data"] = vd
    else:
        ld: dict[str, Any] = {"image_hash": await _upload_image(media), "message": text, "call_to_action": cta}
        ld["link"] = link if goal == "website" else ("https://api.whatsapp.com/send" if goal == "whatsapp"
                                                       else f"https://www.facebook.com/{page}")
        if headline:
            ld["name"] = headline[:80]
        if welcome and goal != "website":
            ld["page_welcome_message"] = welcome[:300]
        spec["link_data"] = ld
    await say("Reklama: kreativ va e'lon yaratilmoqda…")
    creative = await _call("POST", f"{act}/adcreatives", data={"name": f"{name[:150]} — kreativ",
                                                              "object_story_spec": spec})
    ad = await _call("POST", f"{act}/ads", data={"name": f"{name[:150]} — e'lon", "adset_id": adset["id"],
                                                 "creative": {"creative_id": creative["id"]}, "status": "PAUSED"})
    item = {"platform": "meta", "name": name, "campaign_id": camp["id"], "adset_id": adset["id"],
            "creative_id": creative["id"], "ad_id": ad["id"], "daily_budget": daily_budget, "currency": cur,
            "goal": goal, "media": str(media), "created": datetime.now().strftime("%Y-%m-%d %H:%M"), "status": "PAUSED"}
    _remember(item)
    return item


async def set_status(campaign_id: str, active: bool) -> str:
    """Kampaniya, guruh va e'lonni birga yoqadi/to'xtatadi."""
    status = "ACTIVE" if active else "PAUSED"
    item = next((x for x in registry() if x.get("campaign_id") == str(campaign_id)), None)
    ids = [str(campaign_id)] + ([item["adset_id"], item["ad_id"]] if item and active else [])
    for oid in ids:
        await _call("POST", oid, data={"status": status})
    return status


async def set_budget(campaign_id: str, daily_budget: float) -> None:
    item = next((x for x in registry() if x.get("campaign_id") == str(campaign_id)), None)
    if not item:
        raise AdsError("Bu kampaniya RBA Biznes yaratganlar ro'yxatida yo'q.")
    cur = (await account()).get("currency") or "USD"
    await _call("POST", item["adset_id"], data={"daily_budget": _minor(daily_budget, cur)})


async def campaigns() -> list[dict[str, Any]]:
    out = await _call("GET", f"{account_id()}/campaigns", params={
        "fields": "id,name,status,effective_status,objective,daily_budget,created_time", "limit": 100})
    return out.get("data") or []


async def pause_all() -> int:
    n = 0
    for c in await campaigns():
        if c.get("status") == "ACTIVE":
            try:
                await _call("POST", c["id"], data={"status": "PAUSED"})
                n += 1
            except AdsError as exc:
                log.warning("Kampaniya to'xtatilmadi %s: %s", c.get("id"), exc)
    return n


# ---------------- natijalar ----------------
def _num(x: Any) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _results(actions: list[dict[str, Any]] | None) -> dict[str, float]:
    out = {"messages": 0.0, "leads": 0.0, "link_clicks": 0.0}
    for a in actions or []:
        t = str(a.get("action_type") or "")
        v = _num(a.get("value"))
        if "messaging_conversation_started" in t:
            out["messages"] = max(out["messages"], v)
        elif t in ("lead", "onsite_conversion.lead_grouped") or t.endswith(".lead"):
            out["leads"] = max(out["leads"], v)
        elif t == "link_click":
            out["link_clicks"] = v
    return out


async def insights(preset: str = "last_7d", level: str = "campaign") -> list[dict[str, Any]]:
    out = await _call("GET", f"{account_id()}/insights", params={
        "level": level, "date_preset": preset, "limit": 200, "use_unified_attribution_setting": "true",
        "fields": "campaign_id,campaign_name,spend,impressions,clicks,inline_link_clicks,ctr,cpm,cpc,reach,actions"})
    rows = []
    for r in out.get("data") or []:
        res = _results(r.get("actions"))
        spend = _num(r.get("spend"))
        main = res["messages"] or res["leads"] or res["link_clicks"]
        rows.append({"campaign_id": r.get("campaign_id"), "name": r.get("campaign_name"), "spend": spend,
                     "impressions": int(_num(r.get("impressions"))), "clicks": int(_num(r.get("clicks"))),
                     "ctr": round(_num(r.get("ctr")), 2), "cpm": round(_num(r.get("cpm")), 2), **res,
                     "cost_per_result": round(spend / main, 2) if main else None})
    return rows


async def daily_spend(days: int = 3) -> list[dict[str, Any]]:
    cur = (await account()).get("currency") or "USD"
    out = await _call("GET", f"{account_id()}/insights", params={
        "level": "account", "date_preset": "last_7d" if days > 3 else "last_3d", "time_increment": 1,
        "fields": "spend,impressions,clicks", "limit": 50})
    rows = [{"day": r.get("date_start"), "spend": _num(r.get("spend")), "currency": cur,
             "impressions": int(_num(r.get("impressions"))), "clicks": int(_num(r.get("clicks")))}
            for r in out.get("data") or []]
    today = await spend_today()
    if today["spend"] and not any(r["day"] == today["day"] for r in rows):
        rows.append({"day": today["day"], "spend": today["spend"], "currency": cur, "impressions": 0, "clicks": 0})
    return rows


async def spend_today() -> dict[str, Any]:
    cur = (await account()).get("currency") or "USD"
    out = await _call("GET", f"{account_id()}/insights", params={"level": "account", "date_preset": "today",
                                                                 "fields": "spend"})
    row = (out.get("data") or [{}])[0]
    return {"day": row.get("date_start") or datetime.now().strftime("%Y-%m-%d"), "spend": _num(row.get("spend")),
            "currency": cur}


async def test() -> str:
    acc = await account(force=True)
    status = {1: "faol", 2: "o'chirilgan", 3: "to'lov muammosi", 7: "tekshiruvda", 9: "imtiyozli davr"}.get(
        acc.get("account_status"), str(acc.get("account_status")))
    extra = "" if str(cfg().get("page_id") or "").strip() else " ⚠️ Reklama yaratish uchun Facebook sahifa ID ham kerak."
    return f"Ulandi: «{acc.get('name')}» reklama kabineti, valyuta {acc.get('currency')}, holati: {status}.{extra}"
