"""AI video vositalari: uzun videodan Shorts kesish, video tarjima/dublyaj, pauzalarni kesish.

Hammasi bepul va lokal: faster-whisper (CPU, int8), ffmpeg, edge-tts, auto-editor, yt-dlp.
LLM (bepul model) faqat qisqa JSON so'rovlar uchun ishlatiladi.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import threading
import wave
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config
from ..llm import router
from . import P, ToolError, params, tool
from .files import resolve
from .media import VOICE_FX, duration_of, ffmpeg_bin, probe, public_url, slug, tts_with_words

OUT_DIR = config.WORKSPACE / "videolar"
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
LANG_NAMES = {"uz": "Uzbek (Latin script)", "ru": "Russian", "en": "English"}
DUB_VOICES = {"uz": "uz-UZ-SardorNeural", "ru": "ru-RU-DmitryNeural", "en": "en-US-GuyNeural"}
SR = 44100
_WHISPER_LOCK = threading.Lock()  # og'ir CPU ishi — bir vaqtda bitta transkripsiya
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------------- Umumiy yordamchilar ----------------
async def _exec(cmd: list[str], timeout: float, cwd: Path | None = None,
                capture: bool = False) -> tuple[int, bytes, bytes]:
    """Jarayonni shell'siz ishga tushiradi; vaqt tugasa yoki vosita bekor qilinsa — o'ldiradi."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=str(cwd) if cwd else None,
            stdout=asyncio.subprocess.PIPE if capture else asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE, creationflags=_NOWIN)
    except OSError as exc:
        raise ToolError(f"Dastur ishga tushmadi ({Path(cmd[0]).name}): {exc}") from exc
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise ToolError(f"{Path(cmd[0]).stem} {int(timeout)} soniyada tugamadi va to'xtatildi.") from None
    return proc.returncode or 0, out or b"", err or b""


async def _ffmpeg(args: list[str], timeout: float = 900, cwd: Path | None = None, capture: bool = False) -> bytes:
    rc, out, err = await _exec([ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error", *args], timeout, cwd,
                               capture)
    if rc != 0:
        raise ToolError("ffmpeg xatosi: " + err.decode("utf-8", errors="replace")[-700:])
    return out


def _is_url(text: str) -> bool:
    return bool(re.match(r"^https?://", (text or "").strip(), re.I))


async def _get_input(source: str, folder: Path, ctx=None) -> Path:
    """Lokal yo'l yoki URL (yt-dlp bilan yuklab olinadi) → mavjud video fayl."""
    source = (source or "").strip()
    if not source:
        raise ToolError("Video fayl yo'li yoki havolasi kerak.")
    if not _is_url(source):
        src = resolve(source)
        if not src.exists() or not src.is_file():
            raise ToolError(f"Fayl topilmadi: {src}")
        return src
    if ctx:
        await ctx.progress("Video yuklab olinmoqda (yt-dlp)…")
    dl = folder / "yuklama"
    dl.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "--restrict-filenames",
           "--socket-timeout", "30", "--retries", "3", "--max-filesize", "2G",
           "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/bv*+ba/b",
           "--merge-output-format", "mp4", "-o", str(dl / "%(title).70B.%(ext)s"), source]
    rc, _, err = await _exec(cmd, timeout=1200)
    files = [f for f in dl.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXT]
    if rc != 0 or not files:
        msg = err.decode("utf-8", errors="replace").strip().splitlines()
        tail = msg[-1][:300] if msg else ""
        raise ToolError(f"Videoni yuklab bo'lmadi. Havolani tekshiring. {tail}".strip())
    return max(files, key=lambda f: f.stat().st_size)


def _video_size(info: dict[str, Any]) -> tuple[int, int]:
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and s.get("width"):
            return int(s["width"]), int(s["height"])
    return 1920, 1080


def _has_audio(info: dict[str, Any]) -> bool:
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


async def _extract_wav(src: Path, wav: Path) -> None:
    await _ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], timeout=900)


def _transcribe_sync(wav: Path, language: str, words: bool) -> tuple[list[dict[str, Any]], str]:
    import numpy as np

    from ..yt_captions import _whisper

    # PyAV versiyasi faster-whisper bilan mos emas — audio'ni o'zimiz numpy massiv qilib beramiz.
    with wave.open(str(wav), "rb") as wf:
        audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    lang = (language or "").strip().lower()[:3] or None
    with _WHISPER_LOCK:
        model = _whisper()
        try:
            segs, info = model.transcribe(audio, language=lang, word_timestamps=words, vad_filter=True,
                                          beam_size=1)
            segs = list(segs)
        except ValueError:  # noto'g'ri til kodi — o'zi aniqlasin
            segs, info = model.transcribe(audio, word_timestamps=words, vad_filter=True, beam_size=1)
            segs = list(segs)
    out = []
    for s in segs:
        text = (s.text or "").strip()
        if not text:
            continue
        ws = [(float(w.start), float(w.end), w.word.strip()) for w in (s.words or []) if w.word.strip()]
        out.append({"start": float(s.start), "end": float(s.end), "text": text, "words": ws})
    return out, getattr(info, "language", "") or ""


async def _transcribe(src: Path, work: Path, language: str, words: bool, ctx=None) -> tuple[list[dict], str]:
    wav = work / "ovoz16k.wav"
    await _extract_wav(src, wav)
    if ctx:
        await ctx.progress("Nutq matnga aylantirilmoqda (faster-whisper)…")
    try:
        segs, lang = await asyncio.to_thread(_transcribe_sync, wav, language, words)
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"Nutqni aniqlab bo'lmadi (faster-whisper): {exc}") from exc
    if not segs:
        raise ToolError("Videoda nutq topilmadi (ovoz yo'q yoki juda past).")
    return segs, lang


def _parse_json(text: str) -> Any:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I | re.M).strip()
    candidates = [t]
    for open_c, close_c in (("[", "]"), ("{", "}")):
        a, b = t.find(open_c), t.rfind(close_c)
        if a >= 0 and b > a:
            candidates.append(t[a:b + 1])
    for c in candidates:
        for variant in (c, re.sub(r",\s*([\]}])", r"\1", c)):
            try:
                return json.loads(variant)
            except (json.JSONDecodeError, ValueError):
                continue
    return None


async def _llm_json(system: str, user: str, timeout: float = 150) -> Any:
    msgs: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    last = ""
    for _ in range(2):
        try:
            res = await asyncio.wait_for(router.chat(msgs, None, temperature=0.3, spread=True), timeout=timeout)
        except asyncio.TimeoutError:
            last = "AI javob bermadi"
            continue
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
            continue
        data = _parse_json(res.text or "")
        if data is not None:
            return data
        last = (res.text or "")[:200]
        msgs = msgs + [{"role": "assistant", "content": (res.text or "")[:3000]},
                       {"role": "user", "content": "Invalid. Reply with ONLY the raw JSON. No prose, no code fences."}]
    raise ToolError(f"AI javobini o'qib bo'lmadi: {last[:200]}")


# ---------------- ASS subtitrlar ----------------
def _ass_time(t: float) -> str:
    cs = int(round(max(0.0, t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def _ass_header(w: int, h: int, size: int, outline: int, margin_v: int) -> str:
    return (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,Arial,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,"
        f"{outline},{max(1, outline // 2)},2,{int(w * 0.06)},{int(w * 0.06)},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def _word_chunks(words: list[tuple[float, float, str]], max_words: int = 4) -> list[list[tuple[float, float, str]]]:
    chunks: list[list[tuple[float, float, str]]] = []
    cur: list[tuple[float, float, str]] = []
    for w in words:
        if cur and (len(cur) >= max_words or w[0] - cur[-1][1] > 0.6):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if w[2].endswith((".", "!", "?", ",", ";", ":")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def _shorts_ass(words: list[tuple[float, float, str]], clip_len: float) -> str:
    """So'zma-so'z sinxron, katta qalin subtitr; aytilayotgan so'z sariq rangda."""
    lines = [_ass_header(1080, 1920, 84, 7, 560)]
    chunks = _word_chunks(words)
    for ci, chunk in enumerate(chunks):
        chunk_end = min(chunks[ci + 1][0][0], chunk[-1][1] + 0.6) if ci + 1 < len(chunks) else \
            min(clip_len, chunk[-1][1] + 0.6)
        for wi, w in enumerate(chunk):
            start = w[0]
            end = chunk[wi + 1][0] if wi + 1 < len(chunk) else chunk_end
            if end <= start:
                continue
            parts = []
            for k, x in enumerate(chunk):
                word = _ass_escape(x[2]).upper()
                parts.append("{\\c&H0000E6FF&}" + word + "{\\c&H00FFFFFF&}" if k == wi else word)
            lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Default,,0,0,0,,{' '.join(parts)}\n")
    return "".join(lines)


def _wrap2(text: str, width: int = 42) -> str:
    text = " ".join(text.split())
    if len(text) <= width:
        return text
    mid = len(text) // 2
    cut = text.rfind(" ", 0, mid + 6)
    if cut <= 0:
        cut = text.find(" ", mid)
    return text if cut <= 0 else text[:cut] + "\n" + text[cut + 1:]


def _srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


# ---------------- 1. Shorts kesish ----------------
def _density_fallback(segs: list[dict], n: int, lo: float, hi: float) -> list[dict]:
    """AI ishlamasa: eng zich (ko'p gapirilgan) bo'laklarni tanlaymiz."""
    target = (lo + hi) / 2
    cands = []
    for i, s in enumerate(segs):
        j, words = i, 0
        while j < len(segs) and segs[j]["end"] - s["start"] < target:
            words += len(segs[j]["text"].split())
            j += 1
        end = segs[min(j, len(segs) - 1)]["end"]
        dur = max(1.0, end - s["start"])
        cands.append({"start": s["start"], "end": end, "score": words / dur})
    cands.sort(key=lambda c: -c["score"])
    picked: list[dict] = []
    for c in cands:
        if all(c["end"] <= p["start"] or c["start"] >= p["end"] for p in picked):
            picked.append({"start": c["start"], "end": c["end"], "title": f"Lavha {len(picked) + 1}", "hook": ""})
        if len(picked) >= n:
            break
    return sorted(picked, key=lambda c: c["start"])


def _snap(raw: list[dict], segs: list[dict], total: float, lo: float, hi: float, n: int) -> list[dict]:
    out: list[dict] = []
    for c in raw:
        try:
            s, e = float(c.get("start")), float(c.get("end"))
        except (TypeError, ValueError):
            continue
        if not (0 <= s < total) or e <= s:
            continue
        si = min(range(len(segs)), key=lambda k: (0 if segs[k]["start"] <= s <= segs[k]["end"] else 1,
                                                   abs(segs[k]["start"] - s)))
        ei = min(range(si, len(segs)), key=lambda k: abs(segs[k]["end"] - e))
        start = segs[si]["start"]
        while segs[ei]["end"] - start < lo and ei + 1 < len(segs):
            ei += 1
        while segs[ei]["end"] - start > hi and ei > si:
            ei -= 1
        end = segs[ei]["end"]
        if end - start > hi:
            end = start + hi
        if end - start < lo:
            end = min(total, start + lo)
        start, end = max(0.0, start - 0.15), min(total, end + 0.3)
        if end - start < min(lo, total) * 0.8:
            continue
        overlap = any(min(end, o["end"]) - max(start, o["start"]) > 0.3 * (end - start) for o in out)
        if overlap:
            continue
        out.append({"start": round(start, 2), "end": round(end, 2),
                    "title": str(c.get("title") or f"Lavha {len(out) + 1}")[:90],
                    "hook": str(c.get("hook") or "")[:200]})
        if len(out) >= n:
            break
    return out


@tool(
    "clip_shorts", "Shorts kesish",
    "Cut a long video (local file or YouTube/any URL) into vertical 9:16 Shorts/Reels/TikTok clips automatically: "
    "transcribes speech locally (faster-whisper), AI picks the most engaging self-contained moments, cuts them to "
    "1080x1920 with big word-synced burned-in captions. layout: blur = whole frame over blurred background (default), "
    "crop = center crop. Returns the clip files with titles and links.",
    params(
        ["input"],
        input=P("string", "Local video path or video URL"),
        count=P("integer", "How many clips, default 3, max 8"),
        min_seconds=P("integer", "Minimum clip length, default 15"),
        max_seconds=P("integer", "Maximum clip length, default 60"),
        language=P("string", "Spoken language hint: uz | ru | en ... (optional, auto-detect)"),
        captions=P("boolean", "Burn word-synced captions (default true)"),
        layout=P("string", enum=["blur", "crop"]),
    ),
    timeout=1800,
)
async def clip_shorts(input: str, count: int = 3, min_seconds: int = 15, max_seconds: int = 60,  # noqa: A002
                      language: str = "", captions: bool = True, layout: str = "blur", ctx=None) -> str:
    n = max(1, min(int(count or 3), 8))
    lo = max(3.0, float(min_seconds or 15))
    hi = max(lo + 2, min(float(max_seconds or 60), 180.0))
    layout = layout if layout in ("blur", "crop") else "blur"
    stem_hint = Path(input).stem if not _is_url(input) else "havola"
    folder = OUT_DIR / f"{datetime.now():%Y-%m-%d-%H%M%S}-shorts-{slug(stem_hint)}"
    work = folder / "ish"
    work.mkdir(parents=True, exist_ok=True)
    try:
        src = await _get_input(input, work, ctx)
        info = await probe(src)
        total = duration_of(info)
        if total <= 0:
            raise ToolError("Video davomiyligini aniqlab bo'lmadi (fayl buzilgan bo'lishi mumkin).")
        if not _has_audio(info):
            raise ToolError("Videoda ovoz yo'q — lavhalarni tanlash uchun nutq kerak.")
        lo = min(lo, max(3.0, total))
        hi = min(hi, total)
        segs, lang = await _transcribe(src, work, language, True, ctx)
        transcript = "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segs)
        if len(transcript) > 12000:
            transcript = transcript[:12000].rsplit("\n", 1)[0]
        if ctx:
            await ctx.progress("AI eng qiziq lavhalarni tanlamoqda…")
        system = ("You pick viral moments from video transcripts for TikTok/Shorts. Reply with ONLY a JSON array, "
                  "no prose.")
        user = (f"Transcript (seconds, language={lang or 'auto'}):\n{transcript}\n\n"
                f"Pick the {n} most engaging, self-contained moments. Each must be {int(lo)}-{int(hi)} seconds, "
                "start at a sentence start, end at a sentence end, no overlaps. "
                'Format: [{"start":12.3,"end":45.6,"title":"short catchy title","hook":"why it grabs attention"}] '
                "Write title and hook in the transcript's language.")
        try:
            raw = await _llm_json(system, user)
            if isinstance(raw, dict):
                raw = next((v for v in raw.values() if isinstance(v, list)), [raw])
            clips = _snap([c for c in raw if isinstance(c, dict)], segs, total, lo, hi, n)
        except ToolError:
            clips = []
        note = ""
        if not clips:
            clips = _snap(_density_fallback(segs, n, lo, hi), segs, total, lo, hi, n)
            note = "\n(AI javob bermadi — lavhalar nutq zichligi bo'yicha tanlandi.)"
        if not clips:
            raise ToolError("Mos lavha topilmadi (video juda qisqa yoki nutq kam).")
        clips.sort(key=lambda c: c["start"])

        all_words = [w for s in segs for w in s["words"]]
        if layout == "crop":
            vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1"
        else:
            vf = ("split[a][b];[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=10:2,"
                  "scale=1080:1920,eq=brightness=-0.08[bg];[b]scale=1080:1920:force_original_aspect_ratio=decrease"
                  "[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
        results = []
        for k, c in enumerate(clips, 1):
            if ctx:
                await ctx.progress(f"Shorts {k}/{len(clips)} kesilmoqda: {c['title']}")
            dur = c["end"] - c["start"]
            chain = vf
            if captions:
                words = [(max(0.0, w[0] - c["start"]), w[1] - c["start"], w[2]) for w in all_words
                         if w[1] > c["start"] and w[0] < c["end"]]
                ass = work / f"clip{k:02d}.ass"
                ass.write_text(_shorts_ass(words, dur), encoding="utf-8")
                chain += f",ass={ass.name}"
            out = folder / f"{k:02d}-{slug(c['title'])}.mp4"
            await _ffmpeg(["-ss", f"{c['start']:.2f}", "-t", f"{dur:.2f}", "-i", str(src),
                           "-filter_complex", f"[0:v]{chain}[v]", "-map", "[v]", "-map", "0:a:0?",
                           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", "30",
                           "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", str(out)],
                          timeout=900, cwd=work)
            results.append({**c, "duration": round(dur, 1), "file": str(out), "url": public_url(out)})
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        if not any(folder.iterdir()):
            shutil.rmtree(folder, ignore_errors=True)
        raise
    shutil.rmtree(work, ignore_errors=True)
    lines = [f"{len(results)} ta Shorts tayyor ({'blur fon' if layout == 'blur' else 'markazdan kesilgan'}, "
             f"1080x1920). Papka: {folder}"]
    for k, r in enumerate(results, 1):
        lines.append(f"{k}. {r['title']} — {r['duration']} s (asl videoda {r['start']:.1f}–{r['end']:.1f} s)\n"
                     f"   Nima uchun: {r['hook']}\n   Fayl: {r['file']}\n   Havola: {r['url']}")
    return "\n".join(lines) + note


# ---------------- 2. Video tarjima / dublyaj ----------------
async def _translate_segments(segs: list[dict], target: str, ctx=None) -> tuple[list[str], int]:
    lang_name = LANG_NAMES[target]
    system = (f"You are a professional video translator. Translate each numbered subtitle line into {lang_name}. "
              "Natural spoken style, keep the meaning, keep length similar (it will be dubbed). "
              "Return ONLY a JSON object with the same numeric keys.")
    result = [s["text"] for s in segs]
    missing = 0
    batches: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for i, s in enumerate(segs):
        if cur and (len(cur) >= 30 or size + len(s["text"]) > 3500):
            batches.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(s["text"])
    if cur:
        batches.append(cur)
    for b, idxs in enumerate(batches, 1):
        if ctx:
            await ctx.progress(f"Tarjima: {b}/{len(batches)} qism…")
        payload = json.dumps({str(i + 1): segs[i]["text"] for i in idxs}, ensure_ascii=False)
        try:
            data = await _llm_json(system, payload)
        except ToolError:
            data = None
        if isinstance(data, list):
            data = {str(idxs[k] + 1): v for k, v in enumerate(data) if k < len(idxs)}
        for i in idxs:
            val = data.get(str(i + 1)) if isinstance(data, dict) else None
            if isinstance(val, dict):
                val = next((v for v in val.values() if isinstance(v, str)), None)
            if isinstance(val, str) and val.strip():
                result[i] = val.strip()
            else:
                missing += 1
    return result, missing


async def _pcm(clip: Path, tempo: float) -> Any:
    import numpy as np

    af = f"atempo={tempo:.3f}," if abs(tempo - 1.0) > 0.01 else ""
    raw = await _ffmpeg(["-i", str(clip), "-af", f"{af}aresample={SR}", "-ac", "1", "-ar", str(SR),
                         "-f", "s16le", "pipe:1"], timeout=120, capture=True)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32)


@tool(
    "translate_video", "Video tarjima/dublyaj",
    "Translate a video's speech into Uzbek, Russian or English (local file or URL). mode=dub: replaces the voice "
    "with an AI voice-over in the target language (original audio kept quietly underneath) and burns translated "
    "subtitles; mode=subtitles: only burns translated subtitles. Always also writes an .srt file.",
    params(
        ["input"],
        input=P("string", "Local video path or video URL"),
        target=P("string", enum=["uz", "ru", "en"]),
        mode=P("string", enum=["dub", "subtitles"]),
        language=P("string", "Source language hint (optional, auto-detect)"),
        voice=P("string", "Optional edge-tts voice override, e.g. uz-UZ-MadinaNeural"),
        output=P("string", "Optional output .mp4 path"),
    ),
    timeout=1800,
)
async def translate_video(input: str, target: str = "uz", mode: str = "dub", language: str = "",  # noqa: A002
                          voice: str = "", output: str = "", ctx=None) -> str:
    import numpy as np

    target = (target or "uz").strip().lower()
    if target not in LANG_NAMES:
        raise ToolError("Maqsad til faqat: uz, ru yoki en.")
    mode = mode if mode in ("dub", "subtitles") else "dub"
    work = OUT_DIR / f"tarjima-ish-{datetime.now():%Y%m%d-%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        src = await _get_input(input, work, ctx)
        info = await probe(src)
        total = duration_of(info)
        if total <= 0:
            raise ToolError("Video davomiyligini aniqlab bo'lmadi.")
        if not _has_audio(info):
            raise ToolError("Videoda ovoz yo'q — tarjima qilinadigan nutq topilmadi.")
        w, h = _video_size(info)
        dest = resolve(output) if output else OUT_DIR / f"{slug(src.stem)}-{target}-{mode}.mp4"
        if dest.suffix.lower() != ".mp4":
            dest = dest.with_suffix(".mp4")
        dest.parent.mkdir(parents=True, exist_ok=True)

        segs, src_lang = await _transcribe(src, work, language, False, ctx)
        texts, missing = await _translate_segments(segs, target, ctx)

        srt = dest.with_suffix(".srt")
        srt.write_text("\n".join(f"{i}\n{_srt_time(s['start'])} --> {_srt_time(max(s['end'], s['start'] + 0.8))}\n"
                                 f"{_wrap2(t)}\n" for i, (s, t) in enumerate(zip(segs, texts), 1)), encoding="utf-8")
        size = max(18, int(min(w, h) * (0.05 if h > w else 0.06)))
        ass_lines = [_ass_header(w, h, size, max(2, size // 12), int(h * 0.05))]
        for s, t in zip(segs, texts):
            body = "\\N".join(_ass_escape(x) for x in _wrap2(t).split("\n"))
            ass_lines.append(f"Dialogue: 0,{_ass_time(s['start'])},{_ass_time(max(s['end'], s['start'] + 0.8))},"
                             f"Default,,0,0,0,,{body}\n")
        (work / "subs.ass").write_text("".join(ass_lines), encoding="utf-8")
        venc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart"]

        drift_max = 0.0
        if mode == "subtitles":
            if ctx:
                await ctx.progress("Subtitrlar videoga yozilmoqda…")
            await _ffmpeg(["-i", str(src), "-vf", "ass=subs.ass", "-map", "0:v:0", "-map", "0:a:0?", *venc,
                           "-c:a", "copy", str(dest)], timeout=1500, cwd=work)
        else:
            v = (voice or "").strip() or DUB_VOICES[target]
            if ctx:
                await ctx.progress(f"Dublyaj ovozi yozilmoqda ({len(segs)} ta jumla)…")
            sem = asyncio.Semaphore(3)
            done = 0

            async def speak(i: int, text: str) -> Path | None:
                nonlocal done
                if not text.strip():
                    return None
                p = work / f"t{i:04d}.mp3"
                async with sem:
                    await tts_with_words(text, v, p)
                done += 1
                if ctx and done % 15 == 0:
                    await ctx.progress(f"Dublyaj: {done}/{len(segs)}")
                return p if p.exists() and p.stat().st_size > 200 else None

            clips = await asyncio.gather(*(speak(i, t) for i, t in enumerate(texts)))
            track = np.zeros(int((total + 5) * SR), dtype=np.float32)
            cursor = 0.0
            for i, (s, clip) in enumerate(zip(segs, clips)):
                if clip is None:
                    continue
                slot_end = segs[i + 1]["start"] if i + 1 < len(segs) else total
                slot = max(0.3, slot_end - s["start"])
                d = duration_of(await probe(clip)) or 0.0
                # Faqat tezlashtiramiz (1.0–1.6): sekinlashtirilgan ovoz g'alati eshitiladi.
                tempo = min(1.6, max(1.0, d / slot)) if d else 1.0
                pcm = await _pcm(clip, tempo)
                start = max(s["start"], cursor + 0.05)  # sig'masa — biroz keyinroq (ustma-ust emas)
                drift_max = max(drift_max, start - s["start"])
                a = int(start * SR)
                if a >= len(track):
                    break
                seg = pcm[: len(track) - a]
                track[a:a + len(seg)] += seg
                cursor = start + len(pcm) / SR
            dub = work / "dub.wav"
            with wave.open(str(dub), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SR)
                wf.writeframes(np.clip(track[: int(max(total, cursor) * SR) + SR // 2], -32768, 32767)
                               .astype(np.int16).tobytes())
            if ctx:
                await ctx.progress("Ovoz va video birlashtirilmoqda…")
            fc = (f"[0:a]aresample={SR},volume=0.12[o];[1:a]aresample={SR},{VOICE_FX}volume=1.0[d];"
                  "[o][d]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a];[0:v]ass=subs.ass[v]")
            await _ffmpeg(["-i", str(src), "-i", str(dub), "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                           *venc, "-c:a", "aac", "-b:a", "160k", "-ar", str(SR), str(dest)], timeout=1500, cwd=work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    out_dur = duration_of(await probe(dest))
    extra = f"\nTarjima qilinmagan jumlalar: {missing} (asl matn qoldi)." if missing else ""
    if drift_max > 1.5:
        extra += f"\nEslatma: ba'zi joylarda tarjima ovozi {drift_max:.1f} s gacha kechikdi (tarjima uzunroq)."
    return (f"Video tarjima qilindi ({src_lang or '?'} → {target}, {'dublyaj' if mode == 'dub' else 'subtitr'}): "
            f"{dest}\nHavola: {public_url(dest)}\nSubtitr (SRT): {srt}\nDavomiyligi: {out_dur:.1f} s, "
            f"jumlalar: {len(segs)}.{extra}")


# ---------------- 3. Pauzalarni kesish ----------------
def _auto_editor_bin() -> str:
    for cand in (config.ROOT / ".venv" / "Scripts" / "auto-editor.exe", Path(sys.executable).parent / "auto-editor.exe"):
        if cand.exists():
            return str(cand)
    exe = shutil.which("auto-editor")
    if not exe:
        raise ToolError("auto-editor o'rnatilmagan. Buyruq: .venv\\Scripts\\pip install auto-editor")
    return exe


@tool(
    "auto_edit_silence", "Pauzalarni kesish",
    "Automatically remove silent parts / pauses from a video or audio (auto-editor). "
    "margin = extra time kept around speech (default 0.2sec). threshold = loudness below which audio counts as "
    "silence, e.g. -19dB, -30dB or 4% (default: auto-editor default 4%); a full edit method like "
    "'audio:threshold=0.04' or 'motion:threshold=0.02' is also accepted.",
    params(["input"], input=P("string", "Local video path or video URL"), margin=P("string"),
           threshold=P("string"), output=P("string", "Optional output path")),
    timeout=1800,
)
async def auto_edit_silence(input: str, margin: str = "0.2sec", threshold: str = "", output: str = "",  # noqa: A002
                            ctx=None) -> str:
    margin = (margin or "0.2sec").strip()
    if not re.fullmatch(r"-?\d+(\.\d+)?\s*(s|sec|secs|seconds?|ms)?|\d+", margin):
        raise ToolError("margin noto'g'ri. Masalan: 0.2sec yoki 0.5s")
    margin = margin.replace(" ", "")
    th = (threshold or "").strip()
    if not th:
        edit = "audio"
    elif re.match(r"^\(|^(audio|motion|none|all|subtitle)\b", th, re.I):
        edit = th
    elif re.fullmatch(r"-?\d+(\.\d+)?\s*(dB|db|%)?", th):
        edit = f"audio:threshold={th.replace(' ', '')}"
    else:
        raise ToolError("threshold noto'g'ri. Masalan: -19dB, 4% yoki audio:threshold=0.04")
    exe = _auto_editor_bin()
    tmp = OUT_DIR / f"pauza-ish-{datetime.now():%Y%m%d-%H%M%S}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        src = await _get_input(input, tmp, ctx)
        suffix = src.suffix.lower() if src.suffix.lower() in VIDEO_EXT + (".mp3", ".wav", ".m4a") else ".mp4"
        if output:
            dest = resolve(output)
        else:
            base = OUT_DIR if _is_url(input) else src.parent
            dest = base / f"{src.stem}-pauzasiz{suffix}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        before = duration_of(await probe(src))
        if ctx:
            await ctx.progress("Pauzalar kesilmoqda (auto-editor)…")
        rc, out, err = await _exec([exe, str(src), "--edit", edit, "--margin", margin, "-o", str(dest),
                                    "--no-open", "--progress", "none", "--temp-dir", str(tmp / "ae")],
                                   timeout=1700, capture=True)
        if rc != 0 or not dest.exists():
            msg = (err or out).decode("utf-8", errors="replace").strip()
            raise ToolError(f"auto-editor xatosi: {msg[-500:] or 'noma`lum'}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    after = duration_of(await probe(dest))
    saved = before - after
    pct = f" ({saved / before * 100:.0f}%)" if before > 0 else ""
    return (f"Pauzalar kesildi: {dest}\nHavola: {public_url(dest)}\n"
            f"Davomiyligi: {before:.1f} s → {after:.1f} s, {saved:.1f} s qisqardi{pct}.\n"
            f"Sozlama: edit={edit}, margin={margin}")
