"""YouTube'ni ko'rish va o'rganish (ochiq ma'lumot, API kaliti/OAuth kerak emas, faqat o'qish).

- youtube_scan: kanal videolari yoki qidiruv natijalari (yt-dlp flat ro'yxat) — ko'rish, davomiylik.
- youtube_comments: istalgan videoning izohlari (egbertbouman/youtube-comment-downloader, MIT).
- youtube_transcript: videoning to'liq matni (youtube-transcript-api) — yuklamasdan, arzon.
Videoni kadrlar bilan "ko'rish" uchun mavjud watch_video vositasi ishlatiladi.
"""
from __future__ import annotations

import asyncio
import itertools
import re
from typing import Any

from . import P, ToolError, params, tool


def _vid(text: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([\w-]{11})", text or "")
    if m:
        return m.group(1)
    t = (text or "").strip()
    if re.fullmatch(r"[\w-]{11}", t):
        return t
    raise ToolError("Video havolasi yoki 11 belgili video id kerak.")


def _dur(sec: Any) -> str:
    try:
        s = int(sec or 0)
    except (TypeError, ValueError):
        return "?"
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _num(n: Any) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}K" if n >= 1e3 else str(n)


def _scan(target: str, limit: int, sort: str, shorts: bool) -> str:
    import yt_dlp

    t = target.strip()
    is_channel = t.startswith("@") or "youtube.com/" in t and any(k in t for k in ("/@", "/channel/", "/c/", "/user/"))
    fetch = limit if (not is_channel or sort == "newest") else max(limit, 60)
    if is_channel:
        base = ("https://www.youtube.com/" + t) if t.startswith("@") else t.split("?")[0].rstrip("/")
        base = re.sub(r"/(videos|shorts|streams|featured)$", "", base)
        url = base + ("/shorts" if shorts else "/videos")
    else:
        url = f"ytsearch{fetch}:{t}"
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
            "playlistend": fetch}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=False)
    items = [e for e in (info.get("entries") or []) if e and e.get("id")]
    if sort == "popular":
        items.sort(key=lambda e: int(e.get("view_count") or 0), reverse=True)
    items = items[:limit]
    head = (f"Kanal: {info.get('channel') or info.get('uploader') or t} · obunachi {_num(info.get('channel_follower_count'))}"
            if is_channel else f"Qidiruv: «{t}»")
    if not items:
        return head + "\nVideo topilmadi (kanalda ochiq video yo'q bo'lishi mumkin)."
    lines = [head + f" · {len(items)} ta ({'eng ko‘p ko‘rilgan' if sort == 'popular' else 'eng yangi'})"]
    for i, e in enumerate(items, 1):
        who = "" if is_channel else f" · {e.get('channel') or e.get('uploader') or ''}"
        lines.append(f"{i}. {e.get('title')} — {_num(e.get('view_count'))} ko'rish · {_dur(e.get('duration'))}{who}"
                     f" · https://youtu.be/{e['id']}")
    return "\n".join(lines)


@tool(
    "youtube_scan", "YouTube kanal/qidiruvni ko'rish",
    "List videos of ANY public YouTube channel (@handle or channel URL) or search YouTube by keywords, without an "
    "API key: title, views, length, link. sort=popular finds a channel's top videos (what works in the niche); "
    "newest shows what they publish now; shorts=true lists Shorts. Use for competitor research for My Engineering Channel "
    "(engineering failures) and My Automation Channel (AI agents / business automation), topic ideas and title study. "
    "Then use watch_video / youtube_transcript / youtube_comments on the best videos.",
    params(["target"], target=P("string", "@handle, channel URL, or search words"),
           limit=P("integer", "1-50, default 15"), sort=P("string", enum=["popular", "newest"]),
           shorts=P("boolean", "Channel Shorts instead of long videos")),
    timeout=180,
)
async def youtube_scan(target: str, limit: int = 15, sort: str = "popular", shorts: bool = False, ctx=None) -> str:
    if not (target or "").strip():
        raise ToolError("Kanal yoki qidiruv so'zi kerak.")
    try:
        return await asyncio.wait_for(asyncio.to_thread(
            _scan, target, max(1, min(int(limit or 15), 50)), "newest" if sort == "newest" else "popular",
            bool(shorts)), timeout=170)
    except asyncio.TimeoutError:
        raise ToolError("YouTube javob bermadi (vaqt tugadi).") from None
    except Exception as exc:  # noqa: BLE001 — yt-dlp xatolari turlicha
        raise ToolError(f"YouTube ro'yxatini olib bo'lmadi: {str(exc)[:200]}") from exc


def _comments(vid: str, limit: int, sort: str) -> list[dict[str, Any]]:
    from youtube_comment_downloader import SORT_BY_POPULAR, SORT_BY_RECENT, YoutubeCommentDownloader

    gen = YoutubeCommentDownloader().get_comments_from_url(
        f"https://www.youtube.com/watch?v={vid}", sort_by=SORT_BY_RECENT if sort == "recent" else SORT_BY_POPULAR)
    return list(itertools.islice(gen, limit))


@tool(
    "youtube_comments", "YouTube izohlarini o'qish",
    "Read the comments of ANY public YouTube video (no API key): text, likes, reply flag. Use to learn what viewers "
    "of competitor videos ask, complain about or want next (video ideas, hooks, objections), or to see the latest "
    "comments on our own public videos. Read-only: it never posts. sort=popular (top) or recent.",
    params(["video"], video=P("string", "Video URL or id"), limit=P("integer", "1-200, default 40"),
           sort=P("string", enum=["popular", "recent"])),
    timeout=150,
)
async def youtube_comments(video: str, limit: int = 40, sort: str = "popular", ctx=None) -> str:
    vid = _vid(video)
    try:
        rows = await asyncio.wait_for(asyncio.to_thread(
            _comments, vid, max(1, min(int(limit or 40), 200)), sort), timeout=140)
    except asyncio.TimeoutError:
        raise ToolError("Izohlar kelmadi (vaqt tugadi).") from None
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"Izohlarni olib bo'lmadi: {str(exc)[:200]}") from exc
    if not rows:
        return f"https://youtu.be/{vid}: izoh yo'q yoki izohlar o'chirilgan."
    out = [f"https://youtu.be/{vid} — {len(rows)} ta izoh ({'eng mashhur' if sort != 'recent' else 'eng yangi'}):"]
    for c in rows:
        text = re.sub(r"\s+", " ", c.get("text") or "")[:400]
        out.append(f"- {'↳ ' if c.get('reply') else ''}[{c.get('votes') or 0}👍, {c.get('time') or ''}] {text}")
    return "\n".join(out)


@tool(
    "youtube_transcript", "YouTube video matni",
    "Get the full spoken text of a YouTube video from its captions (uz/ru/en, auto captions too) WITHOUT downloading "
    "the video — fast and cheap. Use to study a competitor's script structure, hook and pacing, or to summarize a "
    "video. If you also need to SEE the visuals, use watch_video instead.",
    params(["video"], video=P("string", "Video URL or id"), max_chars=P("integer", "Default 12000")),
    timeout=90,
)
async def youtube_transcript(video: str, max_chars: int = 12000, ctx=None) -> str:
    from .insight import _yt_transcript

    vid = _vid(video)
    text = await _yt_transcript(f"https://www.youtube.com/watch?v={vid}")
    if not text:
        raise ToolError("Bu videoda subtitr yo'q. Ovozini eshitib olish uchun watch_video ishlating.")
    lim = max(1000, min(int(max_chars or 12000), 40000))
    return f"https://youtu.be/{vid} matni ({len(text)} belgi):\n" + (text[:lim] + (" …[qisqartirildi]" if len(text) > lim else ""))
