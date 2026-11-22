"""Ko'rish va o'rganish vositalari (GitHub'dagi ochiq loyihalar g'oyasi asosida, hammasi bepul):

- watch_video    — videoni «ko'radi»: kadrlar + nutq matni → savolga javob (bradautomates/claude-video g'oyasi).
                   YouTube, Instagram Reels, TikTok havolasi yoki kompyuterdagi fayl.
                   YouTube'da avval youtube-transcript-api (jdepoix, MIT) bilan tez subtitr olinadi.
- browse_page    — Moli (lexmount/moli, Apache-2.0, asosiy: tez, to'liq JS, markdown) + Obscura (zaxira);
                   «article» rejimi — trafilatura (adbar, Apache-2.0) bilan reklamasiz toza maqola matni.
- read_document  — MarkItDown (microsoft/markitdown, MIT): PDF, Word, Excel, PowerPoint, HTML → toza matn.
- prompt_library — prompts.chat (CC0, 3 000+), Fabric patterns (danielmiessler/Fabric, MIT, 267 ta ekspert
                   vazifa-prompt) va marketingskills (coreyhaines31, MIT, 53 ta marketing playbook).
"""
from __future__ import annotations

import asyncio
import csv
import re
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from .. import config
from . import P, ToolError, params, tool
from .creative import _public, _run, _slug
from .files import resolve

OBSCURA = config.ROOT / "tools" / "obscura" / "obscura.exe"
MOLI = next(iter(sorted((config.ROOT / "tools" / "moli").glob("*/moli.exe"))), config.ROOT / "tools" / "moli" / "moli.exe")
PROMPTS = config.DATA / "prompts" / "prompts.csv"
FABRIC = config.DATA / "prompts" / "fabric"
MARKETING = config.DATA / "prompts" / "marketing"
WATCH_DIR = config.WORKSPACE / "kuzatuv"


# ---------------- watch_video ----------------
def _vtt_to_text(vtt: str) -> str:
    lines, last = [], ""
    for ln in vtt.splitlines():
        ln = re.sub(r"<[^>]+>", "", ln).strip()
        if not ln or "-->" in ln or ln.startswith(("WEBVTT", "Kind:", "Language:")) or ln.isdigit():
            continue
        if ln != last:
            lines.append(ln)
            last = ln
    return " ".join(lines)


async def _download(url: str, folder: Path) -> tuple[Path, str]:
    """yt-dlp: video (<=720p) + mavjud subtitr. (video yo'li, subtitr matni)."""
    out = folder / "video.%(ext)s"
    base = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "-o", str(out)]
    code, log = await _run(base + ["-f", "bv*[height<=720]+ba/b[height<=720]/b", "--merge-output-format", "mp4",
                                   "--max-filesize", "600M", url], cwd=folder, timeout=900)
    vids = [p for p in folder.glob("video.*") if p.suffix.lower() in (".mp4", ".webm", ".mkv", ".mov")]
    if not vids:
        raise ToolError("Videoni yuklab bo'lmadi: " + log.strip()[-400:])
    # subtitr — alohida va ixtiyoriy (YouTube cheklasa ham video tahlili davom etadi; nutqni o'zimiz yozamiz)
    await _run(base + ["--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "uz.*,ru.*,en.*",
                       "--sub-format", "vtt", "--ignore-errors", url], cwd=folder, timeout=120)
    subs = sorted(folder.glob("video*.vtt"))
    text = _vtt_to_text(subs[0].read_text(encoding="utf-8", errors="replace")) if subs else ""
    return vids[0], text


def _yt_id(url: str) -> str:
    m = re.search(r"(?:youtu\.be/|v=|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else ""


async def _yt_transcript(url: str) -> str:
    """youtube-transcript-api: videoni yuklamasdan subtitr (uz/ru/en, avtomatik ham). Bo'lmasa — bo'sh."""
    vid = _yt_id(url)
    if not vid:
        return ""

    def run() -> str:
        from youtube_transcript_api import YouTubeTranscriptApi

        api = YouTubeTranscriptApi()
        try:
            data = api.fetch(vid, languages=["uz", "ru", "en"])
        except Exception:  # noqa: BLE001 — boshqa tildagisini olamiz
            tl = api.list(vid)
            data = next(iter(tl)).fetch()
        return " ".join(s.text.replace("\n", " ").strip() for s in data if s.text.strip())

    try:
        return (await asyncio.wait_for(asyncio.to_thread(run), 40)).strip()
    except Exception:  # noqa: BLE001
        return ""


async def _transcribe(video: Path, folder: Path, duration: float) -> str:
    from ..llm import router
    from .media import ffmpeg_bin

    audio = folder / "audio.mp3"
    code, _ = await _run([ffmpeg_bin(), "-y", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
                          "-b:a", "48k", str(audio)], timeout=600)
    if code != 0 or not audio.exists():
        return ""
    if duration <= 900:  # 15 daqiqagacha — bepul AI (Groq → Cloudflare → Gemini)
        try:
            return (await asyncio.wait_for(router.transcribe(str(audio)), 240)).strip()
        except Exception:  # noqa: BLE001
            pass
    from ..yt_captions import _whisper  # uzun yoki AI ishlamasa — kompyuterning o'zida

    def run() -> str:
        segs, _ = _whisper().transcribe(str(audio), beam_size=1, vad_filter=True)
        return " ".join(s.text.strip() for s in segs)

    return await asyncio.to_thread(run)


@tool(
    "watch_video", "Videoni ko'rish",
    "WATCH a video and answer about it: downloads a YouTube / Instagram Reels / TikTok link (or uses a local file), "
    "takes timestamped frames, gets the speech (captions or speech-to-text) and shows both to a vision model. Use to "
    "analyze competitor videos (hook, structure, editing, why it went viral), summarize a tutorial, check what a "
    "video shows, or learn from Reels the user sends. `question` = what to find out (default: full breakdown).",
    params(["source"], source=P("string", "URL or local video path"), question=P("string"),
           frames=P("integer", "how many frames to look at, 6-16 (default 12)")),
    timeout=1500,
)
async def watch_video(source: str, question: str = "", frames: int = 12, ctx=None) -> str:
    from ..llm import router
    from .media import duration_of, ffmpeg_bin, probe

    frames = max(6, min(16, int(frames or 12)))
    is_url = bool(re.match(r"https?://", source.strip()))
    folder = WATCH_DIR / f"{datetime.now():%Y-%m-%d-%H%M%S}-{_slug(source)[:24]}"
    folder.mkdir(parents=True, exist_ok=True)
    subs = ""
    if is_url:
        if ctx:
            await ctx.progress("Video yuklab olinmoqda…")
        video, subs = await _download(source.strip(), folder)
        if not subs and _yt_id(source):
            subs = await _yt_transcript(source.strip())
    else:
        video = resolve(source)
        if not video.exists():
            raise ToolError(f"Fayl topilmadi: {video}")
    dur = duration_of(await probe(video)) or 60.0
    if ctx:
        await ctx.progress(f"Kadrlar olinmoqda ({frames} ta)…")
    shots: list[tuple[float, Path]] = []
    for i in range(frames):
        t = dur * (i + 0.5) / frames
        out = folder / f"kadr_{i:02d}_{int(t)}s.jpg"
        code, _ = await _run([ffmpeg_bin(), "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
                              "-frames:v", "1", "-vf", "scale='min(768,iw)':-2", "-q:v", "4", str(out)], timeout=60)
        if code == 0 and out.exists():
            shots.append((t, out))
    if not shots:
        raise ToolError("Videodan kadr olib bo'lmadi.")
    if not subs:
        if ctx:
            await ctx.progress("Nutq matnga aylantirilmoqda…")
        subs = await _transcribe(video, folder, dur)
    (folder / "nutq.txt").write_text(subs or "", encoding="utf-8")
    stamps = ", ".join(f"#{k + 1}={int(t // 60)}:{int(t % 60):02d}" for k, (t, _) in enumerate(shots))
    ask = (question.strip() or
           "To'liq tahlil: video nima haqida, hook (birinchi 3 soniya), tuzilishi, montaj va vizual uslub, matn/subtitr, "
           "nima uchun ishlaydi yoki ishlamaydi, bizning kanallar uchun nimani o'rganish mumkin.")
    prompt = (f"Sen video tahlilchisisan. Quyida bitta videodan vaqt bo'yicha olingan {len(shots)} ta kadr ({stamps}) "
              f"va videodagi nutq matni bor. Video uzunligi {int(dur // 60)}:{int(dur % 60):02d}.\n\nNUTQ:\n"
              f"{(subs or '(nutq topilmadi)')[:9000]}\n\nSAVOL: {ask}\n\nJavobni o'zbek tilida, aniq va amaliy yoz. "
              "Kadrlarda ko'rinmagan narsani o'ylab topma; kerak bo'lsa vaqtni (0:12 kabi) ko'rsat.")
    if ctx:
        await ctx.progress("AI videoni ko'ryapti…")
    answer = await router.vision([str(p) for _, p in shots], prompt)
    (folder / "tahlil.md").write_text(f"# {source}\n\n{answer}\n", encoding="utf-8")
    if is_url:  # katta video faylni saqlab o'tirmaymiz — kadrlar, nutq va tahlil qoladi
        try:
            video.unlink()
        except OSError:
            pass
    return f"{answer}\n\n(Kadrlar, nutq matni va tahlil: {folder})"


# ---------------- browse_page (Moli → Obscura) ----------------
def _clip(text: str, max_chars: int) -> str:
    return text[: max(1000, min(int(max_chars or 15000), 40000))]


async def _moli(url: str, dump: str, timeout: int = 75) -> tuple[int, bytes]:
    proc = await asyncio.create_subprocess_exec(str(MOLI), "fetch", "--dump", dump, url, cwd=str(MOLI.parent),
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 1, b""
    return proc.returncode or 0, out or b""


def _article(html: str, url: str) -> str:
    import trafilatura

    return trafilatura.extract(html, url=url, output_format="markdown", include_links=False,
                               include_tables=True, favor_recall=True) or ""


@tool(
    "browse_page", "Sahifani brauzerda ochish",
    "Open a web page in a real (headless, lightweight) browser that RUNS JavaScript — for sites where fetch_url "
    "returns empty/garbled text (shops, dashboards, single-page apps). mode: text (default, markdown with links), "
    "article (clean main text of a news/blog page, no menus/ads), links, html, screenshot (saves a PNG). "
    "Public pages only.",
    params(["url"], url=P("string"),
           mode=P("string", enum=["text", "article", "links", "html", "screenshot"]), max_chars=P("integer")),
    timeout=150,
)
async def browse_page(url: str, mode: str = "text", max_chars: int = 15000, ctx=None) -> str:
    url = url.strip()
    if not re.match(r"https?://", url):
        raise ToolError("To'liq manzil kerak (https://…).")
    mode = mode if mode in ("text", "article", "links", "html", "screenshot") else "text"
    # 1) Moli — tezroq va JS'ni to'liqroq bajaradi
    if MOLI.exists() and mode != "links":
        dump = {"text": "markdown", "article": "html", "html": "html", "screenshot": "screenshot_full"}[mode]
        code, raw = await _moli(url, dump)
        if code == 0 and raw:
            if mode == "screenshot" and raw[:8] == b"\x89PNG\r\n\x1a\n":
                shot = config.WORKSPACE / "skrinshotlar" / f"{datetime.now():%Y-%m-%d-%H%M%S}-{_slug(url)[:30]}.png"
                shot.parent.mkdir(parents=True, exist_ok=True)
                shot.write_bytes(raw)
                return f"Skrinshot: {shot}\nHavola: {_public(shot)}"
            text = raw.decode("utf-8", errors="replace")
            if mode == "article":
                text = await asyncio.to_thread(_article, text, url)
            elif mode == "text":
                text = re.sub(r"\n[ \t]*(?:\n[ \t]*){2,}", "\n\n", text)
            if text.strip():
                return _clip(f"Sahifa: {url}\n\n{text.strip()}", max_chars)
    # 2) Obscura — zaxira (va «links» rejimi)
    if not OBSCURA.exists():
        raise ToolError("Brauzer topilmadi (tools\\moli yoki tools\\obscura papkasi yo'q).")
    args = [str(OBSCURA), "fetch", url, "--wait-until", "networkidle0", "--timeout", "30"]
    if mode == "article":
        mode = "html"
        want_article = True
    else:
        want_article = False
    shot = None
    if mode == "screenshot":
        shot = config.WORKSPACE / "skrinshotlar" / f"{datetime.now():%Y-%m-%d-%H%M%S}-{_slug(url)[:30]}.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        args += ["--screenshot", str(shot)]
    else:
        args += ["--dump", mode if mode in ("text", "links", "html") else "text"]
    code, out = await _run(args, cwd=OBSCURA.parent, timeout=90)
    if shot is not None:
        if not shot.exists():
            raise ToolError("Skrinshot olinmadi: " + out.strip()[-300:])
        return f"Skrinshot: {shot}\nHavola: {_public(shot)}"
    log_line = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s+(TRACE|DEBUG|INFO|WARN|ERROR)\b")
    body = "\n".join(ln for ln in out.splitlines()
                     if not ln.startswith(("Fetching ", "Page loaded: ")) and not log_line.match(ln))
    body = re.sub(r"\n[ \t]*(?:\n[ \t]*){2,}", "\n\n", body)
    head = next((ln for ln in out.splitlines() if ln.startswith("Page loaded: ")), "")
    if code != 0 and not body.strip():
        raise ToolError("Sahifa ochilmadi: " + out.strip()[-300:])
    if want_article:
        body = await asyncio.to_thread(_article, body, url) or body
    return _clip(head + "\n\n" + body.strip(), max_chars)


# ---------------- read_document (MarkItDown) ----------------
@tool(
    "read_document", "Hujjatni o'qish",
    "Read a document and get its text as Markdown: PDF, Word (.docx), Excel (.xlsx), PowerPoint (.pptx), HTML, CSV, "
    "JSON — a local file path or a public https:// link to such a file. Use for contracts, price lists, reports, "
    "presentations the user sends. Big files: use offset (character position) to read further.",
    params(["source"], source=P("string", "file path or URL"), offset=P("integer", "start character, default 0"),
           max_chars=P("integer", "default 20000")),
    timeout=180,
)
async def read_document(source: str, offset: int = 0, max_chars: int = 20000, ctx=None) -> str:
    src = source.strip()
    is_url = bool(re.match(r"https?://", src))
    if not is_url:
        p = resolve(src)
        if not p.exists():
            raise ToolError(f"Fayl topilmadi: {p}")
        src = str(p)

    def run() -> str:
        from markitdown import MarkItDown

        return MarkItDown(enable_plugins=False).convert(src).text_content or ""

    try:
        text = await asyncio.wait_for(asyncio.to_thread(run), 170)
    except asyncio.TimeoutError:
        raise ToolError("Hujjat juda katta yoki sekin — vaqt tugadi.") from None
    except Exception as e:  # noqa: BLE001
        raise ToolError(f"Hujjatni o'qib bo'lmadi: {e}") from None
    text = re.sub(r"\n[ \t]*(?:\n[ \t]*){2,}", "\n\n", text).strip()
    if not text:
        return "Hujjatda matn topilmadi (skaner qilingan rasm bo'lishi mumkin — unda describe_image ishlating)."
    start = max(0, int(offset or 0))
    size = max(2000, min(int(max_chars or 20000), 60000))
    part = text[start:start + size]
    more = (f"\n\n… jami {len(text)} belgi; davomi uchun offset={start + size}" if start + size < len(text) else "")
    return f"{source} ({len(text)} belgi)\n\n{part}{more}"


# ---------------- prompt_library (prompts.chat) ----------------
@lru_cache(maxsize=1)
def _prompts() -> list[dict[str, str]]:
    csv.field_size_limit(10 ** 8)
    with PROMPTS.open(encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if (r.get("type") or "TEXT").upper() == "TEXT"]


@lru_cache(maxsize=1)
def _library() -> list[dict[str, str]]:
    """Hamma manbalar bitta ro'yxatda: {src, title, head (qidiruv uchun), body}."""
    items: list[dict[str, str]] = []
    if PROMPTS.exists():
        for r in _prompts():
            items.append({"src": "prompts", "title": r.get("act") or "", "head": "", "body": r.get("prompt") or ""})
    if FABRIC.exists():
        for f in sorted(FABRIC.glob("*/system.md")):
            body = f.read_text(encoding="utf-8", errors="replace")
            name = f.parent.name
            items.append({"src": "fabric", "title": name, "head": name.replace("_", " "), "body": body})
    if MARKETING.exists():
        for f in sorted(MARKETING.glob("*/SKILL.md")):
            body = f.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"^description:\s*\"?(.+?)\"?\s*$", body, re.M)
            name = f.parent.name
            items.append({"src": "marketing", "title": name,
                          "head": name.replace("-", " ") + " " + (m.group(1) if m else ""), "body": body})
    return items


_SRC_NOTE = {"prompts": "prompts.chat, CC0", "fabric": "Fabric pattern, MIT", "marketing": "marketingskills, MIT"}


@tool(
    "prompt_library", "Tayyor promptlar kutubxonasi",
    "Search ~3,400 expert prompts and playbooks. Sources: 'prompts' = prompts.chat role prompts (Social Media "
    "Manager, Copywriter, SEO Expert…); 'fabric' = 267 Fabric task patterns (extract_wisdom, summarize, "
    "create_youtube_summary, improve_writing, analyze_claims, create_threat_model…); 'marketing' = 53 professional "
    "marketing playbooks (copywriting, cro, seo-audit, ads, cold-email, pricing, launch, social, video, "
    "lead-magnets…). Returns the best matches with full text — follow them as instructions for the task.",
    params(["query"], query=P("string", "English keywords, e.g. 'youtube script', 'landing page copy', 'summarize'"),
           source=P("string", enum=["all", "prompts", "fabric", "marketing"]),
           limit=P("integer", "1-8, default 3")),
    timeout=30,
)
async def prompt_library(query: str, source: str = "all", limit: int = 3, ctx=None) -> str:
    items = await asyncio.to_thread(_library)
    if not items:
        raise ToolError("Promptlar kutubxonasi topilmadi (data\\prompts).")
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    if not words:
        raise ToolError("Qidiruv so'zi kerak (inglizcha).")
    exact = query.strip().lower().replace(" ", "_")
    scored = []
    for it in items:
        if source in ("prompts", "fabric", "marketing") and it["src"] != source:
            continue
        title = it["title"].lower().replace("-", " ").replace("_", " ")
        head, body = it["head"].lower(), it["body"][:6000].lower()
        s = sum(4 * title.count(w) + 2 * min(head.count(w), 3) + min(body.count(w), 3) for w in words)
        if it["title"].lower() in (exact, exact.replace("_", "-")):
            s += 50
        if s and it["src"] != "prompts":
            s += 2  # ekspert pattern/playbook'lar biroz ustun
        if s:
            scored.append((s, it))
    scored.sort(key=lambda x: -x[0])
    top = scored[: max(1, min(int(limit or 3), 8))]
    if not top:
        return "Mos prompt topilmadi — boshqa (inglizcha) so'z bilan qidiring."
    cap = 6000 if len(top) <= 2 else 3000
    return "\n\n".join(f"### {it['title']}  ({_SRC_NOTE[it['src']]})\n{it['body'][:cap]}" for _, it in top)
