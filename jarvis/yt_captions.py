"""Subtitrlar: tayyor videodan aniq inglizcha SRT (faster-whisper, mahalliy) → YouTube'ga yuklash.

YouTube avtomatik subtitrlari ham bor, lekin o'zimizning aniq subtitr qidiruvda va ovozsiz ko'ruvchilarda yaxshiroq.
Ssenariy matni bo'lsa, Whisper xatolari ssenariydagi to'g'ri so'zlar bilan tuzatiladi (ism va atamalar).
"""
from __future__ import annotations

import asyncio
import difflib
import json
import re
from pathlib import Path

import httpx

_model = None
MAX_CHARS = 42
MAX_SECONDS = 5.5


def _whisper():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        _model = WhisperModel("small", device="cpu", compute_type="int8")
    return _model


def _fmt(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fix_words(words: list[tuple[float, float, str]], script: str) -> list[tuple[float, float, str]]:
    """Whisper so'zlarini ssenariy so'zlari bilan tekislaydi: vaqtlar Whisper'dan, yozilishi ssenariydan."""
    if not script:
        return words
    ref = script.split()
    norm = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())  # noqa: E731
    sm = difflib.SequenceMatcher(a=[norm(w[2]) for w in words], b=[norm(w) for w in ref], autojunk=False)
    out = list(words)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace" and (i2 - i1) == (j2 - j1):
            for k in range(i2 - i1):
                s, e, _ = out[i1 + k]
                out[i1 + k] = (s, e, ref[j1 + k])
    return out


def make_srt_sync(video: Path, script: str = "") -> Path:
    import subprocess

    import numpy as np

    from .tools.media import ffmpeg_bin

    pcm = subprocess.run([ffmpeg_bin(), "-v", "error", "-i", str(video), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout  # noqa: S603
    audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    segs, _ = _whisper().transcribe(audio, language="en", word_timestamps=True, vad_filter=False)
    words = [(w.start, w.end, w.word.strip()) for s in segs for w in (s.words or []) if w.word.strip()]
    words = _fix_words(words, script)
    cues, cur = [], []
    for w in words:
        text = " ".join(x[2] for x in cur + [w])
        if cur and (len(text) > MAX_CHARS * 2 or w[1] - cur[0][0] > MAX_SECONDS):
            cues.append(cur)
            cur = []
        cur.append(w)
        if w[2].endswith((".", "?", "!")) and w[1] - cur[0][0] > 1.2:
            cues.append(cur)
            cur = []
    if cur:
        cues.append(cur)
    lines = []
    for n, c in enumerate(cues, 1):
        text = " ".join(x[2] for x in c)
        if len(text) > MAX_CHARS:  # ikki qatorga bo'lamiz
            mid = len(text) // 2
            cut = text.rfind(" ", 0, mid + 8)
            text = text[:cut] + "\n" + text[cut + 1:] if cut > 0 else text
        lines += [str(n), f"{_fmt(c[0][0])} --> {_fmt(max(c[-1][1], c[0][0] + 0.6))}", text, ""]
    out = video.with_suffix(".en.srt")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


async def make_srt(video: Path, script: str = "") -> Path:
    return await asyncio.to_thread(make_srt_sync, video, script)


async def upload(video_id: str, srt: Path, name: str = "English") -> str:
    """captions.insert (youtube.force-ssl). Shu tildagi eski subtitr bo'lsa — qo'shimcha nom bilan qo'shiladi."""
    from .integrations import youtube

    meta = {"snippet": {"videoId": video_id, "language": "en", "name": name, "isDraft": False}}
    boundary = "jarvis-srt-boundary"
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
            f"--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n").encode() + srt.read_bytes() + \
        f"\r\n--{boundary}--\r\n".encode()
    try:
        async with httpx.AsyncClient(timeout=120) as http:
            token = await youtube._access_token(http)
            r = await http.post("https://www.googleapis.com/upload/youtube/v3/captions",
                                params={"part": "snippet", "uploadType": "multipart"}, content=body,
                                headers={"Authorization": f"Bearer {token}",
                                         "Content-Type": f"multipart/related; boundary={boundary}"})
    except (httpx.HTTPError, youtube.YouTubeError) as exc:
        return f"xato: {exc}"[:200]
    if r.status_code in (200, 201):
        return "ok"
    try:
        msg = (r.json().get("error") or {}).get("message", "")
    except ValueError:
        msg = r.text[:150]
    return f"rad etildi ({r.status_code}): {msg}"[:200]


async def caption_video(video_id: str, video: Path, script: str = "") -> str:
    try:
        srt = await make_srt(video, script)
    except Exception as exc:  # noqa: BLE001
        return f"subtitr yaratilmadi: {exc}"[:200]
    return await upload(video_id, srt)
