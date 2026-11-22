"""Marketing avtopiloti: kontent navbati va kundalik ish.

Kontent navbati (data/biznes/kontent.json):
  plan      — reja tuzilgan, hali yasalmagan
  ready     — video/post tayyor, egasining «ha»sini kutmoqda (avtomatik joylash o'chiq bo'lsa)
  published — joylangan    error — xato (sababi yozilgan)    skipped — egasi bekor qilgan

Har kuni:  1) bugungi rejadagi postni yasaydi (video — biznes ma'lumoti asosida)
           2) «avtomatik joylash» yoqilgan bo'lsa — ulangan tarmoqlarga joylaydi; aks holda egadan so'raydi
           3) reklama xarajatini tekshiradi: kunlik byudjetdan oshsa — reklamani to'xtatadi va egaga aytadi
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import business

log = logging.getLogger("jarvis.growth")
QUEUE = business.DIR / "kontent.json"
_lock = threading.RLock()
_busy = asyncio.Lock()


# ---------------- navbat ----------------
def items() -> list[dict[str, Any]]:
    try:
        data = json.loads(QUEUE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _write(data: list[dict[str, Any]]) -> None:
    business.DIR.mkdir(parents=True, exist_ok=True)
    tmp = QUEUE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data[-400:], ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, QUEUE)


def add(item: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        data = items()
        item = {"id": f"p{int(time.time() * 1000) % 10 ** 10}{len(data) % 100:02d}", "status": "plan", "media": "",
                "result": "", "created": datetime.now().strftime("%Y-%m-%d %H:%M"), **item}
        data.append(item)
        _write(data)
        return item


def update(pid: str, **fields: Any) -> dict[str, Any] | None:
    with _lock:
        data = items()
        for it in data:
            if it.get("id") == pid:
                it.update(fields)
                _write(data)
                return it
    return None


def find(pid: str) -> dict[str, Any] | None:
    return next((i for i in items() if i.get("id") == pid), None)


def connected_platforms() -> list[str]:
    """Hozir joylash mumkin bo'lgan tarmoqlar."""
    from .integrations import social_api, youtube

    out = []
    try:
        from .tools.social import _ig_connected

        if _ig_connected():
            out.append("instagram")
    except Exception:  # noqa: BLE001
        pass
    if social_api.fb_connected():
        out.append("facebook")
    if social_api.tiktok_connected():
        out.append("tiktok")
    if social_api.tg_channel_connected():
        out.append("telegram")
    try:
        if youtube.connected():
            out.append("youtube")
    except Exception:  # noqa: BLE001
        pass
    return out


# ---------------- kontent reja ----------------
_PLAN = """Sen kichik biznes uchun kontent-menejersan. Quyidagi biznes uchun {days} kunlik kontent reja tuz:
jami {count} ta post. Har biri qisqa vertikal video (Reels/TikTok/Shorts, 15–30 soniya) yoki rasm-post.
Maqsad — mijoz yozishi (Direct/Telegram) va sotuv. Har post boshqa burchakdan: muammo→yechim, mahsulot foydasi,
narx/aksiya (faqat ma'lumotda bor bo'lsa), mijoz savoli-javob, «qanday ishlaydi», ishonch (kafolat, tajriba).
Narx, chegirma, kafolat, manzil — FAQAT biznes ma'lumotidagi faktlar. Hech narsa o'ylab topma.
Til: {lang}.
FAQAT JSON qaytar: {{"posts":[{{"day":1,"kind":"video","topic":"nima haqida (1 gap)","hook":"birinchi 2 soniyadagi gap",
"caption":"post matni: hook qatori, 1-2 qator foyda, harakatga chaqiriq, 3-6 heshteg"}}]}}
"day" — 1 dan {days} gacha (qaysi kuni chiqadi).

BIZNES:
{biz}"""


async def make_plan(days: int = 7, count: int = 0) -> list[dict[str, Any]]:
    from .llm import router
    from .org import _parse_json

    p = business.load()
    per_week = int((p.get("content") or {}).get("posts_per_week") or 3)
    count = count or max(1, round(per_week * days / 7))
    lang = "ruscha" if p.get("language") == "ru" else "o'zbekcha (lotin)"
    pillars = ", ".join(str(x) for x in ((p.get("ai") or {}).get("content_pillars") or [])
                        if isinstance(x, (str, int, float)))
    res = await router.chat([{"role": "user", "content": _PLAN.format(
        days=days, count=count, lang=lang,
        biz=business.summary(3000) + ("\nKontent yo'nalishlari: " + pillars if pillars else "") + "\n\n"
        + business.knowledge_base()[:6000])}], None, temperature=0.8, spread=True)
    data = _parse_json(res.text or "") or {}
    posts = [x for x in (data.get("posts") or []) if isinstance(x, dict) and x.get("topic")][:count]
    platforms = connected_platforms()
    out = []
    planned = {i.get("day") for i in items() if i.get("status") == "plan"}
    for x in posts:
        try:
            offset = max(1, min(days, int(x.get("day") or 1))) - 1
        except (TypeError, ValueError):
            offset = 0
        day = (date.today() + timedelta(days=offset)).isoformat()
        while day in planned:  # bir kunga bitta post
            offset += 1
            day = (date.today() + timedelta(days=offset)).isoformat()
        planned.add(day)
        out.append(add({"day": day, "kind": "photo" if x.get("kind") == "photo" else "video",
                        "topic": str(x.get("topic"))[:300], "hook": str(x.get("hook") or "")[:200],
                        "caption": str(x.get("caption") or "")[:2000], "platforms": platforms}))
    return out


# ---------------- yasash va joylash ----------------
async def produce(pid: str, ctx: Any = None) -> dict[str, Any]:
    """Rejadagi postni yasaydi (video). Natija: status=ready va media yo'li."""
    from .tools.marketing import ad_video

    it = find(pid)
    if not it:
        raise ValueError("Post topilmadi")
    try:
        res = await ad_video(brief=f"{it['topic']}. Hook: {it.get('hook') or ''}", seconds=20, ctx=ctx)
        m = re.search(r"Video tayyor: (.+?\.mp4)", res)
        if not m:
            raise RuntimeError(res[:300])
        return update(pid, status="ready", media=m.group(1), result="") or it
    except Exception as exc:  # noqa: BLE001
        log.warning("Post yasalmadi: %s", exc)
        return update(pid, status="error", result=f"Yasab bo'lmadi: {exc}"[:500]) or it


async def publish(pid: str, platforms: list[str] | None = None) -> dict[str, Any]:
    """Tayyor postni tarmoqlarga joylaydi. Har tarmoq natijasi alohida yoziladi."""
    from .tools.marketing import publish_to

    it = find(pid)
    if not it:
        raise ValueError("Post topilmadi")
    if not it.get("media") or not Path(it["media"]).exists():
        raise ValueError("Post hali yasalmagan (media yo'q)")
    if it.get("status") not in ("ready", "error"):
        raise ValueError("Bu post allaqachon joylangan yoki hozir joylanmoqda.")
    update(pid, status="publishing")   # ikki marta bosilsa ham bir marta joylanadi
    targets = [p for p in (platforms or it.get("platforms") or connected_platforms()) if p in connected_platforms()]
    if not targets:
        return update(pid, status="ready", result="Hech bir tarmoq ulanmagan (Integratsiyalar).") or it
    results, ok = [], 0
    for plat in targets:
        try:
            results.append(await publish_to(plat, Path(it["media"]), it.get("caption") or it.get("topic") or "",
                                            title=(it.get("topic") or "")[:90]))
            ok += 1
        except Exception as exc:  # noqa: BLE001
            results.append(f"{plat}: xato — {exc}")
    return update(pid, status="published" if ok else "ready", result="\n".join(results)[:1500],
                  published=datetime.now().strftime("%Y-%m-%d %H:%M")) or it


async def content_tick() -> str:
    """Bugungi (yoki kechikkan) bitta postni yasaydi; avtomatik joylash yoqilgan bo'lsa — joylaydi."""
    from .integrations import telegram as tg
    from .llm import router

    p = business.load()
    if not p.get("onboarded") or not await router.providers():
        return "o'tkazildi"
    if _busy.locked():
        return "band"
    if not p.get("ai"):  # tanishuv AI ulanmasdan tugagan bo'lsa — marketing tayyorgarligi endi qilinadi
        await business.enrich()
        business.apply()
    async with _busy:
        today = date.today().isoformat()
        cand = [i for i in items() if i.get("status") == "plan" and (i.get("day") or "") <= today]
        if not cand:
            upcoming = [i for i in items() if i.get("status") == "plan"]
            if not upcoming and int((p.get("content") or {}).get("posts_per_week") or 0) > 0:
                await make_plan(7)  # reja tugadi — keyingi haftaga yangisi
                return "yangi reja tuzildi"
            return "bugun post yo'q"
        it = await produce(sorted(cand, key=lambda i: i.get("day") or "")[-1]["id"])
        for old in cand:  # kechikib ketgan eski rejalar to'planib qolmasin
            if old["id"] != it["id"] and (old.get("day") or "") < today:
                update(old["id"], status="skipped", result="kuni o'tib ketdi")
        if it.get("status") != "ready":
            return f"xato: {it.get('result')}"
        if (p.get("content") or {}).get("auto_publish"):
            it = await publish(it["id"])
            await tg.notify_owner(f"📣 Kontent joylandi: {it.get('topic')}\n{it.get('result')}")
            return "joylandi"
        await tg.notify_owner(f"🎬 Yangi post tayyor: {it.get('topic')}\nVideo: {it.get('media')}\n"
                              "Joylash uchun: RBA Biznes → «Marketing» bo'limi → «Joylash» (yoki menga «postni joyla» deb yozing).")
        return "tayyor, tasdiq kutmoqda"


async def ads_guard() -> str:
    """Reklama xarajati kunlik byudjetdan oshsa — faol reklamalarni to'xtatadi (pulni tejash tomoniga)."""
    from .integrations import meta_ads
    from .integrations import telegram as tg

    ads = business.get("ads") or {}
    cap = float(ads.get("daily_budget") or 0)
    if not cap or not meta_ads.connected():
        return "o'tkazildi"
    today = await meta_ads.spend_today()
    if today["currency"] != (ads.get("currency") or "USD"):
        log.warning("Reklama qo'riqchisi: kabinet valyutasi (%s) profildagi (%s) bilan mos emas — chegarani solishtirib "
                    "bo'lmaydi", today["currency"], ads.get("currency"))
        return "valyuta mos emas"
    if today["spend"] > cap * 1.15:
        paused = await meta_ads.pause_all()
        for item in meta_ads.registry():
            meta_ads.mark(item["campaign_id"], "PAUSED")
        await tg.notify_owner(f"🛑 Reklama to'xtatildi: bugungi xarajat {today['spend']:.2f} {today['currency']} — "
                              f"kunlik byudjet {cap:.2f} dan oshdi. To'xtatilgan kampaniyalar: {paused}. "
                              "Qayta yoqish: «Marketing» bo'limi yoki menga yozing.")
        return f"to'xtatildi ({paused})"
    return "joyida"


async def loop() -> None:
    """Soatiga bir marta reklama qo'riqchisi; kunduzi (10:00–20:00) kontent ishi."""
    await asyncio.sleep(240)
    last_content = ""
    while True:
        try:
            await ads_guard()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.warning("Reklama qo'riqchisi xatosi", exc_info=True)
        try:
            now = datetime.now()
            if 10 <= now.hour < 20 and last_content != now.strftime("%Y-%m-%d"):
                res = await content_tick()
                if res not in ("band",):
                    last_content = now.strftime("%Y-%m-%d")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.warning("Kontent avtopiloti xatosi", exc_info=True)
        await asyncio.sleep(3600)
