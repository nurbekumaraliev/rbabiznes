"""Egasining o'z YouTube kanali: statistika (rasmiy API) va video yuklash."""
from __future__ import annotations

from . import P, ToolError, params, tool
from .files import resolve


def _yt():
    from ..integrations import youtube

    return youtube


@tool(
    "youtube_my_channel", "Mening YouTube kanalim",
    "The owner's own connected YouTube channel via the official API: subscribers, total views, video count, "
    "the last 28 days (views, watch hours, average view duration, subscribers gained/lost) and recent videos "
    "with their privacy status. Includes private and unlisted videos. Use for 'my channel' questions. "
    "The owner may have SEVERAL channels connected (for example 'the business channel' — engineering failures, and "
    "'My Automation Channel' — AI/business automation). Pass channel to pick one by name; leave it empty to get the "
    "default channel and a list of every connected channel, which is how you discover the exact names.",
    params([], days=P("integer", "Analytics period in days, default 28"), limit=P("integer", "Recent videos, default 10"),
           channel=P("string", "Channel name or id, e.g. 'My Automation Channel'. Empty = the default channel")),
    timeout=90,
    available=lambda: _yt().connected(),
)
async def youtube_my_channel(days: int = 28, limit: int = 10, channel: str = "", ctx=None) -> str:
    """Kanal bo'yicha hisobot. Kanal aytilmasa - ULANGAN HAMMA kanal bo'yicha.

    Ilgari kanal aytilmasa faqat standart kanal ko'rsatilardi, shuning uchun Jarvis
    «bitta kanal ulangan» deb noto'g'ri javob berib qo'yardi.
    """
    yt = _yt()
    try:
        if channel:
            with yt.use(yt.find_channel(channel)):
                return await _one_channel(yt, days, limit)
        chans = yt.channels()
        if len(chans) <= 1:
            with yt.use(yt.default_channel()):
                return await _one_channel(yt, days, limit)
        parts = [f"ULANGAN KANALLAR: {len(chans)} ta - " + ", ".join(c.get("title") or c["id"] for c in chans)]
        for c in chans:
            with yt.use(c["id"]):
                parts.append(await _one_channel(yt, days, limit))
        return ("\n\n").join(parts)
    except yt.YouTubeError as exc:
        raise ToolError(str(exc)) from exc


async def _one_channel(yt, days: int, limit: int) -> str:
    try:
        ch = await yt.my_channel()
        vids = await yt.recent_videos(ch["uploads"], max(1, min(int(limit or 10), 50)))
        try:
            a = await yt.analytics(max(1, min(int(days or 28), 365)))
            stats = (f"{a['start']}…{a['end']}: ko'rish {a['views']}, tomosha {a['watch_hours']} soat, o'rtacha "
                     f"{a['avg_view_seconds']} s, obunachi +{a['subs_gained']} / -{a['subs_lost']}")
        except yt.YouTubeError as exc:
            stats = f"Analytics olinmadi: {exc}"
    except yt.YouTubeError as exc:
        raise ToolError(str(exc)) from exc
    subs = "yashirin" if ch["subscribers"] is None else ch["subscribers"]
    lines = [f"Kanal: {ch['title']} ({ch['url']})", f"Obunachi: {subs} · jami ko'rish: {ch['views']} · video: {ch['videos']}",
             stats]
    if vids:
        lines.append("Oxirgi videolar:")
        lines += [f"- {v['published']} [{v['privacy']}] {v['title']} — {v['views']} ko'rish, {v['likes']} layk, "
                  f"{v['comments']} izoh · {v['url']}" for v in vids]
    else:
        lines.append("Kanalda hali video yo'q.")
    all_ch = yt.channels()
    if len(all_ch) > 1:  # agent qaysi nomlarni berishi mumkinligini shu yerdan biladi
        lines.append("Ulangan kanallar (channel= parametriga shu nomlarni bering): "
                     + ", ".join(c["title"] for c in all_ch))
    return "\n".join(lines)


@tool(
    "youtube_upload", "YouTube'ga video yuklash",
    "Upload a video file to one of the owner's connected YouTube channels. Default privacy is 'private' so the "
    "owner can review it in YouTube Studio first; use 'public' or 'unlisted' ONLY if the owner explicitly asked. "
    "The owner may have SEVERAL channels, each with its own subject and audience — for example 'the business channel' "
    "(engineering failures) and 'My Automation Channel' (AI and business automation). ALWAYS pass channel when more "
    "than one is connected; run youtube_my_channel with no channel first if you are unsure of the exact names. "
    "Write the title/description/tags in that channel's language (both of the above: English). ai_content=true "
    "marks AI voice or AI-generated visuals (YouTube requires this disclosure for realistic AI content).",
    params(["path", "title"], path=P("string", "Video file path"), title=P("string", "Title, max 100 chars"),
           description=P("string"), tags=P("array", "Tags", items={"type": "string"}),
           privacy=P("string", "private | unlisted | public", enum=["private", "unlisted", "public"]),
           ai_content=P("boolean", "Contains AI voice/visuals, default true"),
           channel=P("string", "Which channel to upload to, by name or id, e.g. 'My Automation Channel'")),
    risk="ask", timeout=3600,
    available=lambda: _yt().connected(),
)
async def youtube_upload(path: str, title: str, description: str = "", tags: list[str] | None = None,
                         privacy: str = "private", ai_content: bool = True, channel: str = "", ctx=None) -> str:
    yt = _yt()
    file = resolve(path)
    if not file.is_file():
        raise ToolError(f"Fayl topilmadi: {file}")
    if privacy not in ("private", "unlisted", "public"):
        privacy = "private"
    try:
        target = yt.find_channel(channel) if channel else yt.default_channel()
    except yt.YouTubeError as exc:
        raise ToolError(str(exc)) from exc
    where = next((c["title"] for c in yt.channels() if c["id"] == target), target)
    if ctx:
        await ctx.progress(f"«{where}» kanaliga yuklanmoqda: {file.name} ({file.stat().st_size // 1_048_576} MB)")
    try:
        res = await yt.upload(file, title, description, tags, privacy, synthetic=bool(ai_content),
                              progress=ctx.progress if ctx else None, channel=target)
    except yt.YouTubeError as exc:
        raise ToolError(str(exc)) from exc
    note = ""
    if res["privacy"] == "private" and privacy != "private":
        note = (" YouTube tasdiqlanmagan ilovadan yuklangan videoni yopiq qoldirdi — Studio'da o'zingiz "
                "«Public» qilasiz.")
    return (f"«{where}» kanaliga yuklandi ({res['privacy']}): {res['url']} · tahrirlash: {res['studio']}.{note} "
            "Muqova (thumbnail) va ommaga chiqarishni Studio'da tekshiring.")


@tool(
    "youtube_edit_video", "YouTube videoni tahrirlash",
    "Change the title, description or tags of a video on one of the owner's channels (video id or youtu.be link). "
    "Only fields you pass are changed. Use for fixing descriptions, better titles after analysis, adding links. "
    "If the owner has several channels connected (for example 'the business channel' and 'My Automation Channel'), pass "
    "channel — the one that OWNS the video, otherwise the edit is rejected as not yours.",
    params(["video"], video=P("string", "Video id or URL"), title=P("string"), description=P("string"),
           tags=P("array", items={"type": "string"}),
           channel=P("string", "Channel that owns the video, by name or id, e.g. 'My Automation Channel'")),
    risk="ask", timeout=60,
    available=lambda: _yt().connected(),
)
async def youtube_edit_video(video: str, title: str = "", description: str = "", tags: list[str] | None = None,
                             channel: str = "", ctx=None) -> str:
    import re as _re

    yt = _yt()
    m = _re.search(r"(?:v=|youtu\.be/|shorts/|video/)([\w-]{11})", video)
    vid = m.group(1) if m else video.strip()
    try:
        with yt.use(yt.find_channel(channel) if channel else yt.default_channel()):
            await yt.update_video(vid, title or None, description or None, tags)
    except yt.YouTubeError as exc:
        raise ToolError(str(exc)) from exc
    return f"Yangilandi: https://youtu.be/{vid}"
