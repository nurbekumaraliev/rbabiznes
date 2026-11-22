"""Marketing vositalari: reklama videosi, kontent reja, tarmoqlarga joylash, pullik reklama (target).

Pul va ommaviy amallar bo'yicha qoida:
  • joylash (social_publish) — egasi «avtomatik joylash» ni yoqmagan bo'lsa, har safar ruxsat so'raladi;
  • reklama PAUSED yaratiladi (pul sarflamaydi); YOQISH va byudjetni oshirish — egasi «reklamani o'zi yoqsin» ni
    yoqmagan bo'lsa, har safar ruxsat so'raladi; hech qachon profildagi kunlik byudjetdan oshmaydi;
  • to'xtatish — har doim ruxsatsiz (pulni tejash tomoniga).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import business, config, growth, settings
from . import P, ToolError, params, tool
from .files import resolve

MEDIA_DIR = config.WORKSPACE / "biznes-media"   # egasi mahsulot rasmlari/videolarini shu yerga tashlaydi
MEDIA_DIR.mkdir(parents=True, exist_ok=True)
IMG = {".jpg", ".jpeg", ".png", ".webp"}
VID = {".mp4", ".mov"}
VOICES = {"uz": "uz-UZ-SardorNeural", "ru": "ru-RU-DmitryNeural", "en": "en-US-AndrewNeural"}
TEMPLATES = {
    "offer": "hook (product visible) → problem → offer/solution → proof → CTA",
    "before_after": "show the result first → the 'before' → how it is done → CTA",
    "price": "price/discount hook (ONLY if a real price or discount is in FACTS) → what you get → deadline if in FACTS → CTA",
    "faq": "a real customer question as the hook → clear answer → why us → CTA",
    "story": "first-person, lo-fi, like the owner talking: a small story → the product → CTA",
}


def _auto_publish() -> bool:
    return bool((business.get("content") or {}).get("auto_publish"))


def _auto_ads() -> bool:
    return bool((business.get("ads") or {}).get("auto_launch"))


def own_media(limit: int = 12) -> list[Path]:
    files = [p for p in sorted(MEDIA_DIR.rglob("*")) if p.suffix.lower() in IMG | VID and p.is_file()]
    return files[:limit]


# ---------------- reklama videosi ----------------
_SCRIPT = """You write a {seconds}-second vertical ad video (Reels/TikTok/Shorts) for a local business.
Language of ALL text: {lang}.
Use ONLY facts from FACTS. Never invent prices, discounts, guarantees, deadlines, addresses, phone numbers or reviews.
If FACTS has no price — do not mention any price.
Structure: {template}.
Budget: total voiceover about {words} words; on_screen max 6 words, no trailing punctuation.
Scene 1 = the hook in under 2 seconds, concrete, about the customer's situation. Last scene = call to action using a
contact from FACTS (phone, Telegram, Instagram, address) — or "write to us in Direct" if none.
Write like a real person talking, not like an ad agency: short sentences, no clichés ("eng yaxshi", "sifat kafolati",
"hamyonbop narxlar" without a fact behind them).
ASSETS are the owner's own photos/videos — prefer them (use "asset": index). If none fits, give "stock": 2-4 English
words for a stock footage search.
BRIEF: {brief}
ASSETS: {assets}
FACTS:
{facts}

Return ONLY JSON:
{{"title":"short working title","hooks":["3 alternative hook lines"],
 "scenes":[{{"on_screen":"","voiceover":"","asset":null,"stock":""}}],
 "caption":"post text: hook line, 1-2 lines of value, call to action","hashtags":["5 hashtags"]}}"""


def _numbers_ok(script: dict[str, Any], facts: str) -> list[str]:
    """Ssenariydagi har bir yirik raqam biznes faktlarida bo'lishi shart (narx/chegirma o'ylab topilmasin)."""
    known = set(re.findall(r"\d+", re.sub(r"[\s  .,]", "", facts)))
    flat = re.sub(r"[\s  .,]", "", facts)
    bad = []
    for sc in script.get("scenes") or []:
        for field in ("on_screen", "voiceover"):
            for num in re.findall(r"\d[\d\s  .,]*\d|\d", str(sc.get(field) or "")):
                digits = re.sub(r"\D", "", num)
                if len(digits) >= 2 and digits not in known and digits not in flat:
                    bad.append(num.strip())
    return bad


@tool(
    "ad_video", "Reklama videosi",
    "Make a short vertical ad/promo video for the business (Reels/TikTok/Shorts, 15-30 s): the script is written "
    "from the business profile and knowledge base (no invented prices), uses the owner's own product photos/videos "
    "(from the workspace folder 'biznes-media' or `media`) or stock footage, voice-over, word-synced subtitles, "
    "music ducking. Saves caption, hashtags and 3 hook variants next to the video (meta.json). Use it for organic "
    "posts and as the creative for ads_create.",
    params(["brief"],
           brief=P("string", "What this video should sell or say (product, angle, audience)"),
           seconds=P("integer", "Target length: 15, 20 or 30 (default 20)"),
           template=P("string", enum=list(TEMPLATES)),
           media=P("array", "Own photo/video paths to use (optional; default: files in biznes-media)",
                   items={"type": "string"}),
           language=P("string", "uz | ru | en (default: business language)"),
           voice=P("string", "Voice id (default by language)"),
           music=P("string", "Music file path (optional)")),
    timeout=2700,
)
async def ad_video(brief: str, seconds: int = 20, template: str = "offer", media: list[str] | None = None,
                   language: str = "", voice: str = "", music: str = "", ctx=None) -> str:
    from ..llm import router
    from .media import make_video
    from .studio import _ask

    seconds = max(10, min(45, int(seconds or 20)))
    language = language or business.lang()
    lang = {"uz": "Uzbek (Latin script)", "ru": "Russian", "en": "English"}.get(language, "Uzbek (Latin script)")
    files = [resolve(m) for m in (media or [])] or own_media()
    files = [f for f in files if f.exists()][:10]
    assets = []
    if files and ctx:
        await ctx.progress(f"{len(files)} ta rasm/video ko'rib chiqilmoqda…")
    for i, f in enumerate(files):
        desc = f.stem.replace("_", " ").replace("-", " ")
        if f.suffix.lower() in IMG:
            try:
                desc = (await router.vision([str(f)], "Describe this photo in one factual sentence: what product or "
                                                      "scene it shows.")).strip()[:200]
            except Exception:  # noqa: BLE001
                pass
        assets.append(f"{i}: {desc} ({'video' if f.suffix.lower() in VID else 'photo'})")
    facts = (business.summary(2500) + "\n\n" + business.knowledge_base())[:9000]
    prompt = _SCRIPT.format(seconds=seconds, lang=lang, template=TEMPLATES.get(template, TEMPLATES["offer"]),
                            words=int(seconds * 2.4), brief=brief, assets="\n".join(assets) or "(none)", facts=facts)
    if ctx:
        await ctx.progress("Reklama ssenariysi yozilmoqda…")
    plan = await _ask(prompt, temperature=0.8)
    bad = _numbers_ok(plan, facts)
    if bad:  # o'ylab topilgan raqam — bir marta tuzatishni so'raymiz
        plan = await _ask(prompt + f"\n\nYour previous draft used numbers that are NOT in FACTS: {', '.join(bad[:8])}. "
                          "Rewrite without any number that is not in FACTS.", temperature=0.5)
        bad = _numbers_ok(plan, facts)
        if bad:
            raise ToolError("AI ssenariyga biznes ma'lumotida yo'q raqam yozdi (" + ", ".join(bad[:5]) + "). "
                            "Narx/chegirmani biznes profiliga kiriting yoki brief'ni aniqroq yozing.")
    scenes = []
    for sc in (plan.get("scenes") or [])[:10]:
        if not str(sc.get("voiceover") or "").strip():
            continue
        item: dict[str, Any] = {"text": str(sc.get("on_screen") or "")[:60], "narration": str(sc["voiceover"])[:400],
                                "keywords": str(sc.get("stock") or "")[:60]}
        idx = sc.get("asset")
        if isinstance(idx, int) and 0 <= idx < len(files):
            item["media"] = str(files[idx])
        scenes.append(item)
    if len(scenes) < 3:
        raise ToolError("Ssenariy juda qisqa chiqdi — qayta urinib ko'ring.")
    res = await make_video(title=str(plan.get("title") or brief)[:60], scenes=scenes, orientation="vertical",
                           voice=voice or VOICES.get(language, ""), background="auto", music=music, ctx=ctx)
    m = re.search(r"Video tayyor: (.+?\.mp4)", res)
    caption = str(plan.get("caption") or "").strip()
    tags = " ".join("#" + str(t).lstrip("#").replace(" ", "") for t in (plan.get("hashtags") or [])[:6])
    if m:
        meta = {"brief": brief, "caption": (caption + "\n\n" + tags).strip(), "hooks": plan.get("hooks") or [],
                "script": [s["narration"] for s in scenes], "ai_generated": True}
        Path(m.group(1)).with_name("meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                                                           encoding="utf-8")
    return res + f"\nPost matni: {caption}\n{tags}\nBoshqa hook variantlari: " + " | ".join(plan.get("hooks") or [])


# ---------------- kontent reja ----------------
@tool(
    "content_plan", "Kontent reja",
    "Content queue of the business. action=make builds a plan for N days from the business profile (one short "
    "video per slot, captions included) and puts it in the queue — the autopilot then produces one post per day and "
    "publishes it (automatically if the owner enabled auto-publish, otherwise after the owner's yes). action=list "
    "shows the queue; action=produce makes the video for one planned post now; action=skip cancels a post.",
    params(["action"], action=P("string", enum=["make", "list", "produce", "skip"]),
           days=P("integer", "Plan length in days (default 7)"), id=P("string", "Post id (produce/skip)")),
    timeout=2700,
)
async def content_plan(action: str, days: int = 7, id: str = "", ctx=None) -> str:  # noqa: A002
    if action == "make":
        made = await growth.make_plan(max(1, min(30, int(days or 7))))
        if not made:
            raise ToolError("Reja tuzilmadi (AI javob bermadi yoki biznes ma'lumoti yetarli emas).")
        return "Reja navbatga qo'yildi:\n" + "\n".join(f"{p['day']} [{p['id']}] {p['topic']}" for p in made)
    if action == "list":
        rows = growth.items()[-25:]
        if not rows:
            return "Navbat bo'sh. content_plan(action='make') bilan reja tuzing."
        return "\n".join(f"{p.get('day')} [{p['id']}] {p.get('status')}: {p.get('topic')}"
                         + (f" → {p['result'][:120]}" if p.get("result") else "") for p in rows)
    if not id or not growth.find(id):
        raise ToolError("Post id noto'g'ri (content_plan(action='list') dan oling).")
    if action == "skip":
        growth.update(id, status="skipped", result="bekor qilindi")
        return "Bekor qilindi."
    if action == "produce":
        it = await growth.produce(id, ctx)
        return f"{it.get('status')}: {it.get('media') or it.get('result')}"
    raise ToolError("action: make | list | produce | skip")


# ---------------- joylash ----------------
async def publish_to(platform: str, path: Path, caption: str, title: str = "") -> str:
    """Bitta tarmoqqa joylaydi. Xato bo'lsa — tushunarli matn bilan exception."""
    from ..integrations import social_api, youtube

    is_video = path.suffix.lower() in VID
    if platform == "instagram":
        if not is_video:
            raise ToolError("Instagram: hozircha faqat video (Reels) joylanadi.")
        from .ig_publish import instagram_publish

        return await instagram_publish(str(path), caption[:2200])
    if platform == "facebook":
        if not social_api.fb_connected():
            raise ToolError("Facebook sahifa ulanmagan.")
        return "Facebook: " + (await social_api.fb_video(path, title or caption[:80], caption) if is_video
                               else await social_api.fb_photo(path, caption))
    if platform == "tiktok":
        if not is_video:
            raise ToolError("TikTok: faqat video.")
        if not social_api.tiktok_connected():
            raise ToolError("TikTok ulanmagan.")
        direct = bool(settings.get("integrations", "tiktok", "direct_post"))
        return await social_api.tiktok_post(path, caption, direct=direct)
    if platform == "telegram":
        return await social_api.tg_channel_post(caption[:1000], path)
    if platform == "youtube":
        if not is_video:
            raise ToolError("YouTube: faqat video.")
        if not youtube.connected():
            raise ToolError("YouTube ulanmagan.")
        out = await youtube.upload(path, (title or caption.split("\n")[0])[:95], caption, privacy="public")
        return f"YouTube: https://youtu.be/{out.get('id')}"
    raise ToolError(f"Noma'lum tarmoq: {platform}")


def _publish_risk(_args: dict[str, Any]) -> str:
    return "safe" if _auto_publish() else "ask"


@tool(
    "social_publish", "Tarmoqlarga joylash",
    "Publish a video or photo with a caption to the business's connected social networks through official APIs: "
    "instagram (Reels), facebook (Page), tiktok, telegram (channel), youtube (Shorts/video). platform='all' = every "
    "connected network. Public action: asks the owner unless auto-publish is enabled in the business profile.",
    params(["media", "caption"],
           media=P("string", "Path to the mp4 or image"), caption=P("string", "Post text with hashtags"),
           platform=P("string", "instagram | facebook | tiktok | telegram | youtube | all (default all)"),
           title=P("string", "Short title (YouTube/Facebook)")),
    risk_fn=_publish_risk, timeout=1800,
)
async def social_publish(media: str, caption: str, platform: str = "all", title: str = "", ctx=None) -> str:
    path = resolve(media)
    if not path.exists():
        raise ToolError(f"Fayl topilmadi: {path}")
    have = growth.connected_platforms()
    targets = have if platform in ("", "all") else [platform]
    if not targets:
        raise ToolError("Hech bir tarmoq ulanmagan. Integratsiyalar bo'limida Instagram, Facebook, TikTok, Telegram "
                        "kanal yoki YouTube ni ulang.")
    out = []
    for plat in targets:
        if ctx:
            await ctx.progress(f"Joylanmoqda: {plat}…")
        try:
            out.append(await publish_to(plat, path, caption, title))
        except Exception as exc:  # noqa: BLE001
            out.append(f"{plat}: joylanmadi — {exc}")
    return "\n".join(out)


# ---------------- pullik reklama ----------------
def _ads_any() -> bool:
    from ..integrations import meta_ads, tiktok_api

    return meta_ads.connected() or tiktok_api.ads_connected()


def _cap() -> tuple[float, str]:
    ads = business.get("ads") or {}
    return float(ads.get("daily_budget") or 0), str(ads.get("currency") or "USD")


def _active_budget(exclude: str = "") -> float:
    """Hozir faol (Meta va TikTok) kampaniyalarning kunlik byudjetlari yig'indisi — ro'yxat bo'yicha."""
    from ..integrations import meta_ads

    return sum(float(x.get("daily_budget") or 0) for x in meta_ads.registry()
               if x.get("status") == "ACTIVE" and x.get("campaign_id") != exclude)


def campaign(campaign_id: str) -> dict[str, Any] | None:
    from ..integrations import meta_ads

    return next((x for x in meta_ads.registry() if x.get("campaign_id") == str(campaign_id)), None)


def check_cap(budget: float, item_currency: str, exclude: str = "", with_active: bool = True) -> None:
    """Chegaradan oshsa — ToolError. Valyuta mos kelmasa ham rad etiladi (solishtirib bo'lmaydi).
    with_active=False — to'xtatilgan holda yaratish: faqat shu kampaniyaning o'zi chegaradan oshmasligi tekshiriladi."""
    cap, cur = _cap()
    if cap <= 0:
        raise ToolError("Kunlik reklama byudjeti belgilanmagan (Biznes → Avtomatika va pul). Usiz reklama yoqilmaydi.")
    if (item_currency or "").upper() != cur.upper():
        raise ToolError(f"Reklama kabineti valyutasi {item_currency}, profil chegarasi esa {cur} da. Biznes profilida "
                        f"reklama valyutasini {item_currency} ga o'zgartiring.")
    active = _active_budget(exclude) if with_active else 0.0
    if budget <= 0 or budget + active > cap + 1e-9:
        raise ToolError(f"Kunlik chegara yetmaydi: bu kampaniya {budget:g} + faol {active:g} > chegara {cap:g} {cur}.")


async def resume_campaign(campaign_id: str) -> str:
    """Kampaniyani yoqadi — faqat RBA Biznes yaratgan (ro'yxatdagi) kampaniyani va faqat chegara ichida."""
    from ..integrations import meta_ads, tiktok_api

    item = campaign(campaign_id)
    if not item:
        raise ToolError("Bu kampaniya RBA Biznes yaratganlar ro'yxatida yo'q — byudjeti noma'lum, shuning uchun bu yerdan "
                        "yoqilmaydi. Uni reklama kabinetining o'zida boshqaring.")
    check_cap(float(item.get("daily_budget") or 0), str(item.get("currency") or ""), exclude=str(campaign_id))
    if item.get("platform") == "tiktok":
        await tiktok_api.enable(item)
    else:
        await meta_ads.set_status(campaign_id, True)
    meta_ads.mark(campaign_id, "ACTIVE")
    return "Kampaniya yoqildi."


async def pause_campaign(campaign_id: str) -> str:
    from ..integrations import meta_ads, tiktok_api

    item = campaign(campaign_id)
    if item and item.get("platform") == "tiktok":
        await tiktok_api.set_status(campaign_id, False)
    else:
        await meta_ads.set_status(campaign_id, False)
    meta_ads.mark(campaign_id, "PAUSED")
    return "Kampaniya to'xtatildi."


@tool(
    "ads_status", "Reklama holati",
    "Paid ads overview: which ad accounts are connected (Meta = Instagram+Facebook, TikTok), the owner's daily "
    "budget limit and whether auto-launch is allowed, campaigns with their status, and today's spend.",
    available=_ads_any,
)
async def ads_status(ctx=None) -> str:
    from ..integrations import meta_ads, tiktok_api

    cap, cur = _cap()
    lines = [f"Kunlik byudjet chegarasi: {cap:g} {cur} | reklamani o'zi yoqishi: {'ruxsat berilgan' if _auto_ads() else 'har safar egadan so`raladi'}"]
    if meta_ads.connected():
        try:
            acc = await meta_ads.account(force=True)
            today = await meta_ads.spend_today()
            lines.append(f"Meta kabineti «{acc.get('name')}» ({acc.get('currency')}): bugun {today['spend']:.2f} sarflandi")
            for c in (await meta_ads.campaigns())[:20]:
                lines.append(f"  [{c.get('effective_status') or c.get('status')}] {c.get('name')} — id {c.get('id')}")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"Meta: {exc}")
    if tiktok_api.ads_connected():
        try:
            for c in (await tiktok_api.campaigns())[:20]:
                lines.append(f"  TikTok [{c.get('operation_status')}] {c.get('campaign_name')} — id {c.get('campaign_id')}")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"TikTok: {exc}")
    return "\n".join(lines)


def _create_risk(args: dict[str, Any]) -> str:
    if not args.get("activate"):
        return "safe"   # PAUSED yaratish pul sarflamaydi
    return "safe" if _auto_ads() else "ask"


@tool(
    "ads_create", "Reklama yaratish",
    "Create a paid ad campaign from a video or image creative (make it first with ad_video). platform=meta shows it "
    "on Instagram and Facebook; goal: instagram (people write to Instagram Direct — best for the AI seller), "
    "whatsapp, messenger, or website (needs link). platform=tiktok needs link. The campaign is created PAUSED "
    "(spends nothing); activate=true also turns it on — this spends real money from the owner's ad account, so it "
    "asks the owner unless auto-launch is enabled. daily_budget is in the ad account currency and can never exceed "
    "the owner's daily limit from the business profile (sum of active campaigns included). Ad text: hook first "
    "line, 1-2 lines of value, call to action; only facts from the knowledge base.",
    params(["name", "media", "text", "daily_budget"],
           name=P("string", "Campaign name"), media=P("string", "Path to mp4 or image"),
           text=P("string", "Ad primary text"), daily_budget=P("number", "Daily budget in account currency"),
           platform=P("string", enum=["meta", "tiktok"]),
           goal=P("string", enum=["instagram", "whatsapp", "messenger", "website"]),
           link=P("string", "Landing link (website goal / TikTok)"), headline=P("string"),
           welcome=P("string", "Greeting the customer sees when the chat opens (messaging goals)"),
           activate=P("boolean", "Also turn the campaign on now (spends money). Default false")),
    risk_fn=_create_risk, available=_ads_any, timeout=1800,
)
async def ads_create(name: str, media: str, text: str, daily_budget: float, platform: str = "meta",
                     goal: str = "instagram", link: str = "", headline: str = "", welcome: str = "",
                     activate: bool = False, ctx=None) -> str:
    from ..integrations import meta_ads, tiktok_api

    path = resolve(media)
    if not path.exists():
        raise ToolError(f"Fayl topilmadi: {path}")
    cap, cur = _cap()
    if cap <= 0:
        raise ToolError("Kunlik reklama byudjeti belgilanmagan. Egasi biznes profilida (Tanishuv → Reklama) kunlik "
                        "chegarani ko'rsatishi kerak — usiz reklama yaratilmaydi.")
    daily_budget = float(daily_budget)
    if daily_budget <= 0:
        raise ToolError("daily_budget musbat bo'lishi kerak.")
    ads = business.get("ads") or {}
    if platform == "tiktok":
        if not tiktok_api.ads_connected():
            raise ToolError("TikTok reklama kabineti ulanmagan.")
        try:
            tt_cur = await tiktok_api.currency()
            check_cap(daily_budget, tt_cur, with_active=activate)   # valyuta + chegara (Meta bilan umumiy)
            item = await tiktok_api.create(name, path, text, daily_budget, link, business.get("name", default=""))
            item.update(currency=tt_cur, status="PAUSED")
            meta_ads._remember(item)
            if activate:
                await tiktok_api.enable(item)
                meta_ads.mark(item["campaign_id"], "ACTIVE")
        except tiktok_api.TikTokAdsError as exc:
            raise ToolError(str(exc)) from exc
        return (f"TikTok kampaniya yaratildi: id {item['campaign_id']}, kuniga {daily_budget:g}. "
                + ("YOQILDI." if activate else "Hozir o'chirilgan — yoqish: ads_control(action='resume')."))
    if not meta_ads.ready_to_create():
        raise ToolError("Meta reklama to'liq ulanmagan: token, reklama kabineti ID va Facebook sahifa ID kerak.")
    try:
        acc_cur = (await meta_ads.account()).get("currency") or "USD"
        check_cap(daily_budget, acc_cur, with_active=activate)   # valyuta + chegara (yoqilsa — faollar bilan birga)
        item = await meta_ads.create(
            name, path, text, daily_budget, goal=goal, link=link, headline=headline, welcome=welcome,
            countries=ads.get("countries") or ["UZ"], age_min=int(ads.get("age_min") or 18),
            age_max=int(ads.get("age_max") or 55), progress=ctx.progress if ctx else None)
        if activate:
            await meta_ads.set_status(item["campaign_id"], True)
            meta_ads.mark(item["campaign_id"], "ACTIVE")
    except meta_ads.AdsError as exc:
        raise ToolError(str(exc)) from exc
    return (f"Meta kampaniya yaratildi: «{name}», id {item['campaign_id']}, kuniga {daily_budget:g} {item['currency']}, "
            f"maqsad: {goal}. " + ("YOQILDI — Meta tekshiruvidan (odatda 1 soatgacha) keyin ko'rsatila boshlaydi."
                                   if activate else "Hozir PAUSED (pul sarflamaydi). Yoqish: ads_control(action='resume')."))


def _control_risk(args: dict[str, Any]) -> str:
    if args.get("action") in ("pause", "pause_all"):
        return "safe"
    return "safe" if _auto_ads() else "ask"


@tool(
    "ads_control", "Reklamani boshqarish",
    "Turn a campaign on or off, change its daily budget, or stop everything. pause / pause_all never ask "
    "(they save money); resume and budget spend money — they ask the owner unless auto-launch is enabled, and never "
    "exceed the owner's daily limit.",
    params(["action"], action=P("string", enum=["pause", "resume", "budget", "pause_all"]),
           campaign_id=P("string"), platform=P("string", enum=["meta", "tiktok"]),
           daily_budget=P("number", "New daily budget (action=budget)")),
    risk_fn=_control_risk, available=_ads_any, timeout=300,
)
async def ads_control(action: str, campaign_id: str = "", platform: str = "meta", daily_budget: float = 0, ctx=None) -> str:
    from ..integrations import meta_ads, tiktok_api

    cap, cur = _cap()
    try:
        if action == "pause_all":
            n = (await meta_ads.pause_all() if meta_ads.connected() else 0)
            n += (await tiktok_api.pause_all() if tiktok_api.ads_connected() else 0)
            for x in meta_ads.registry():
                meta_ads.mark(x["campaign_id"], "PAUSED")
            return f"Hamma reklama to'xtatildi ({n} ta kampaniya)."
        if not campaign_id:
            raise ToolError("campaign_id kerak (ads_status dan oling).")
        item = campaign(campaign_id)
        if action == "pause":
            if platform == "tiktok" and not item:   # ro'yxatda yo'q TikTok kampaniyasini ham to'xtatish mumkin
                await tiktok_api.set_status(campaign_id, False)
                return "TikTok kampaniya to'xtatildi."
            return await pause_campaign(campaign_id)
        if action == "resume":
            return await resume_campaign(campaign_id)
        if action == "budget":
            if not item or item.get("platform") == "tiktok":
                raise ToolError("Byudjetni bu yerdan faqat RBA Biznes yaratgan Meta kampaniyasida o'zgartirish mumkin.")
            if daily_budget <= 0:
                raise ToolError("daily_budget kerak.")
            if item.get("status") == "ACTIVE":
                check_cap(float(daily_budget), str(item.get("currency") or ""), exclude=str(campaign_id))
            elif float(daily_budget) > cap + 1e-9:
                raise ToolError(f"Chegaradan oshadi: {daily_budget:g} > {cap:g} {cur}.")
            await meta_ads.set_budget(campaign_id, daily_budget)
            meta_ads.mark(campaign_id, None, daily_budget=daily_budget)
            return f"Kunlik byudjet {daily_budget:g} {cur} ga o'zgartirildi."
    except (meta_ads.AdsError, tiktok_api.TikTokAdsError) as exc:
        raise ToolError(str(exc)) from exc
    raise ToolError("action: pause | resume | budget | pause_all")


@tool(
    "ads_report", "Reklama hisoboti",
    "Ad results per campaign: spend, impressions, clicks, CTR, conversations started / leads, cost per result. "
    "period: today | yesterday | last_7d | last_30d. Compare with crm_stats and finance_summary to see which ads "
    "bring real sales, pause the ones that only burn money.",
    params([], period=P("string", enum=["today", "yesterday", "last_7d", "last_30d"])),
    available=_ads_any, timeout=120,
)
async def ads_report(period: str = "last_7d", ctx=None) -> str:
    from ..integrations import meta_ads, tiktok_api

    lines = []
    if meta_ads.connected():
        try:
            cur = (await meta_ads.account()).get("currency") or ""
            rows = await meta_ads.insights(period)
            lines.append(f"Meta ({period}), valyuta {cur}:")
            if not rows:
                lines.append("  bu davrda ko'rsatish bo'lmagan.")
            for r in rows:
                res = (f"{r['messages']:.0f} ta yozishma" if r["messages"] else f"{r['leads']:.0f} ta lid" if r["leads"]
                       else f"{r['link_clicks']:.0f} ta o'tish")
                lines.append(f"  {r['name']}: {r['spend']:.2f} sarf, {r['impressions']} ko'rsatish, CTR {r['ctr']}%, {res}"
                             + (f", 1 natija {r['cost_per_result']:.2f}" if r["cost_per_result"] else "")
                             + f" (id {r['campaign_id']})")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"Meta: {exc}")
    if tiktok_api.ads_connected():
        try:
            days = {"today": 1, "yesterday": 2, "last_7d": 7, "last_30d": 30}.get(period, 7)
            agg: dict[str, dict[str, Any]] = {}
            for r in await tiktok_api.report(days):
                a = agg.setdefault(r["campaign_id"], {"name": r["name"], "spend": 0.0, "impressions": 0, "clicks": 0})
                a["spend"] += r["spend"]
                a["impressions"] += r["impressions"]
                a["clicks"] += r["clicks"]
            lines.append(f"TikTok ({period}):")
            lines += [f"  {a['name']}: {a['spend']:.2f} sarf, {a['impressions']} ko'rsatish, {a['clicks']} bosish (id {cid})"
                      for cid, a in agg.items()] or ["  ma'lumot yo'q."]
        except Exception as exc:  # noqa: BLE001
            lines.append(f"TikTok: {exc}")
    return "\n".join(lines) or "Reklama kabineti ulanmagan."
