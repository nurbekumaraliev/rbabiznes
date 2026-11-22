"""Video studiya vositalari: ritm (beat) montaji, rasmdan video, g'oyadan video.

Hammasi bepul va lokal (CPU): ritm topish — faqat numpy (librosa'siz), montaj — ffmpeg,
ssenariy va rasm tavsifi — Jarvisning bepul AI routeri.
"""
from __future__ import annotations

import asyncio
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from .. import config
from . import P, ToolError, params, tool
from .files import resolve
from .media import FPS, SIZES, duration_of, ffmpeg_bin, probe, public_url, run_ffmpeg, slug

IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VID = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
SR = 22050
HOP = 512

# ---------------------------------------------------------------- «inson yozgandek» ssenariy qoidalari
HUMAN_RULES = """WRITE LIKE A REAL PERSON, NOT LIKE AN AI:
- Mix sentence lengths. Some very short. Ask the viewer real questions. Use concrete numbers, names, places, dates.
- NEVER use: "delve", "in today's video", "let's dive in", "buckle up", "game-changer", "unleash", "in conclusion",
  "it's important to note", "fascinating", "journey", "tapestry", "testament", "elevate", "landscape of".
- One clear idea per scene. Show, don't announce. Leave a little curiosity gap before each answer.
- Only state facts you are confident about; if unsure, phrase it as uncertain or leave it out. No invented statistics.
- Every video must have its own angle and opinion — never a generic template."""


def _json_from(text: str) -> Any:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0] or [0])
    try:
        return json.loads(text[start:])
    except json.JSONDecodeError:
        end = max(text.rfind("}"), text.rfind("]"))
        return json.loads(text[start:end + 1])


async def _ask(prompt: str, temperature: float = 0.8) -> Any:
    from ..llm import AllProvidersFailed, NoProviderConfigured, router

    try:
        res = await router.chat([{"role": "user", "content": prompt}], temperature=temperature, spread=True)
    except (AllProvidersFailed, NoProviderConfigured) as exc:
        raise ToolError(f"AI javob bermadi: {exc}") from exc
    try:
        return _json_from(res.text or "")
    except (json.JSONDecodeError, ValueError) as exc:
        raise ToolError("AI ssenariyni JSON ko'rinishida qaytarmadi — qayta urinib ko'ring.") from exc


# ---------------------------------------------------------------- ritm (beat) topish
def _decode(path: Path) -> np.ndarray:
    out = subprocess.run([ffmpeg_bin(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, timeout=300,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # noqa: S603
    if out.returncode != 0 or not out.stdout:
        raise ToolError("Audio o'qilmadi: " + out.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(out.stdout, dtype=np.float32)


def _onset_env(y: np.ndarray) -> np.ndarray:
    n_fft = 2048
    if len(y) < n_fft * 4:
        raise ToolError("Audio juda qisqa.")
    frames = np.lib.stride_tricks.sliding_window_view(y, n_fft)[::HOP] * np.hanning(n_fft)
    mag = np.log1p(100 * np.abs(np.fft.rfft(frames, axis=1)))
    flux = np.maximum(0, np.diff(mag, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    win = 43  # ~1 s: qisqa oyna avtokorrelyatsiyada soxta tempo beradi
    local = np.convolve(flux, np.ones(win) / win, mode="same")
    env = np.maximum(0, flux - local)
    return env / (env.max() + 1e-9)


def _tempo(env: np.ndarray) -> float:
    """Avtokorrelyatsiya (o'rtacha ayirilgan, uzunlik bo'yicha me'yorlangan) + 120 BPM atrofida log-normal ehtimol."""
    fps = SR / HOP
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    ac = ac / (len(e) - np.arange(len(ac)))
    grid = np.arange(60, 190, 0.5)
    vals = np.interp(60 * fps / grid, np.arange(len(ac)), ac)
    prior = np.exp(-0.5 * np.log2(grid / 120) ** 2)
    return float(grid[int(np.argmax(vals * prior))])


def _beats(env: np.ndarray, bpm: float, tight: float = 100.0) -> np.ndarray:
    """Dinamik dasturlash bilan ritm nuqtalari (Ellis, 2007)."""
    period = 60 * (SR / HOP) / bpm
    n = len(env)
    score = env.copy()
    back = np.full(n, -1)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    offsets = np.arange(lo, hi + 1)
    penalty = -tight * np.log(offsets / period) ** 2
    for t in range(hi, n):
        prev = t - offsets
        cand = score[prev] + penalty
        k = int(np.argmax(cand))
        score[t] = env[t] + cand[k]
        back[t] = prev[k]
    t = int(np.argmax(score[-int(period * 2):])) + n - int(period * 2)
    out = []
    while t >= 0:
        out.append(t)
        t = back[t]
    return np.array(out[::-1]) * HOP / SR


def analyze_beats(path: Path, bpm_hint: float = 0) -> dict[str, Any]:
    y = _decode(path)
    env = _onset_env(y)
    bpm = float(bpm_hint) if bpm_hint else _tempo(env)
    beats = _beats(env, bpm)
    # kuchli zarba (downbeat): 4 fazadan qaysi biri eng baland
    idx = (beats * SR / HOP).astype(int).clip(0, len(env) - 1)
    phase = max(range(4), key=lambda p: env[idx[p::4]].sum() if len(idx[p::4]) else 0)
    return {"bpm": round(bpm, 1), "beats": [round(float(b), 3) for b in beats],
            "downbeats": [round(float(b), 3) for b in beats[phase::4]], "duration": round(len(y) / SR, 2)}


@tool(
    "beat_map", "Musiqa ritmini topish",
    "Find the tempo (BPM), every beat and the strong downbeats of a music/audio file. Use before cutting a montage "
    "to the music, or to time voice lines and on-screen text to the rhythm.",
    params(["audio"], audio=P("string", "Path to mp3/wav/m4a or a video with music")),
    timeout=300,
)
async def beat_map(audio: str, ctx=None) -> str:
    path = resolve(audio)
    if not path.exists():
        raise ToolError(f"Fayl topilmadi: {path}")
    info = await asyncio.to_thread(analyze_beats, path)
    out = path.with_suffix(".beats.json")
    out.write_text(json.dumps(info), encoding="utf-8")
    b = info["beats"]
    return (f"Temp: {info['bpm']} BPM, {len(b)} ta zarba, {len(info['downbeats'])} ta kuchli zarba, "
            f"davomiyligi {info['duration']} s. Birinchi zarbalar: {b[:8]}. To'liq ro'yxat: {out}")


# ---------------------------------------------------------------- ritmga montaj
def _collect_media(media: list[str]) -> list[Path]:
    files: list[Path] = []
    for m in media:
        p = resolve(m)
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.suffix.lower() in IMG | VID)
        elif p.exists() and p.suffix.lower() in IMG | VID:
            files.append(p)
    if not files:
        raise ToolError("Rasm yoki video topilmadi (media ro'yxati yoki papka bering).")
    return files


async def _render_segment(src: Path, out: Path, frames: int, size: tuple[int, int], i: int, flash: bool,
                          offset: float) -> None:
    w, h = size
    d = frames / FPS
    fit = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1")
    fx = [f"fade=t=in:st=0:d=0.10:color=white"] if flash else []
    if src.suffix.lower() in IMG:
        # rasm: har segmentda boshqacha yengil kamera harakati (zarbada «turtki»)
        z = ["min(1.0+0.0035*on,1.12)", "max(1.12-0.0035*on,1.0)", "1.10", "1.10"][i % 4]
        x = ["iw/2-(iw/zoom/2)", "iw/2-(iw/zoom/2)", f"(iw-iw/zoom)*on/{frames}", f"(iw-iw/zoom)*(1-on/{frames})"][i % 4]
        vf = ",".join([f"scale={int(w * 1.2)}:{int(h * 1.2)}:force_original_aspect_ratio=increase",
                       f"crop={int(w * 1.2)}:{int(h * 1.2)}",
                       f"zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={FPS}", "setsar=1"] + fx)
        args = ["-loop", "1", "-t", f"{d + 0.5:.3f}", "-i", str(src)]
    else:
        vf = ",".join([fit, f"fps={FPS}"] + fx)
        args = ["-ss", f"{offset:.3f}", "-t", f"{d + 0.5:.3f}", "-i", str(src)]
    await run_ffmpeg(args + ["-vf", vf, "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast",
                             "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS), str(out)], 300)


@tool(
    "beat_sync", "Ritmga montaj",
    "Cut a montage exactly on the music beats: every cut, camera push and flash lands on a beat, like a human editor "
    "would do it. media = images and/or video clips (or a folder). music = a track the owner may use (if empty, a "
    "royalty-free track is generated with make_music at a known tempo). Optional voice = a narration audio file: it "
    "starts on a strong beat and the music ducks under it automatically. Great for Reels/Shorts, intros, photo dumps.",
    params(["media"],
           media=P("array", "Image/video paths or folders, in order", items={"type": "string"}),
           music=P("string", "Music file path (optional)"),
           voice=P("string", "Narration audio file to place on the beat (optional)"),
           orientation=P("string", enum=["vertical", "horizontal", "square"]),
           seconds=P("number", "Target length in seconds (default: 30 for vertical, else music length up to 180)"),
           beats_per_cut=P("integer", "How many beats each shot lasts (1-8). Empty = automatic by tempo"),
           mood=P("string", "If music is generated: corporate | upbeat | chill | epic | etc."),
           output=P("string", "Output mp4 path (optional)")),
    timeout=1800,
)
async def beat_sync(media: list[str], music: str = "", voice: str = "", orientation: str = "vertical",
                    seconds: float = 0, beats_per_cut: int = 0, mood: str = "upbeat", output: str = "",
                    ctx=None) -> str:
    files = _collect_media(media)
    orientation = orientation if orientation in SIZES else "vertical"
    size = SIZES[orientation]
    target = float(seconds or (30 if orientation == "vertical" else 0))
    if music:
        mpath = resolve(music)
        if not mpath.exists():
            raise ToolError(f"Musiqa topilmadi: {mpath}")
    else:
        from .creative import make_music

        txt = await make_music(mood=mood, seconds=max(20, target or 60) + 4, bpm=120, ctx=ctx)
        m = re.search(r"([A-Za-z]:\\[^\n]+?\.(?:mp3|wav|m4a))", txt)
        if not m:
            raise ToolError("Musiqa yaratilmadi: " + txt[:200])
        mpath = Path(m.group(1))
    if ctx:
        await ctx.progress("Musiqa ritmi topilmoqda…")
    info = await asyncio.to_thread(analyze_beats, mpath, 0 if music else 120)
    beats = info["beats"]
    if len(beats) < 4:
        raise ToolError("Musiqada aniq ritm topilmadi — boshqa trek bering.")
    total = min(target or info["duration"], info["duration"] - 0.5, 180.0)
    bpc = int(beats_per_cut or (2 if info["bpm"] >= 100 else 1))
    bpc = max(1, min(8, bpc))
    downs = set(info["downbeats"])
    cuts = [b for b in beats[::bpc] if b <= total]
    start = cuts[0]
    cuts.append(min(total, cuts[-1] + bpc * 60 / info["bpm"]))
    folder = config.WORKSPACE / "videolar" / f"{datetime.now():%Y-%m-%d-%H%M}-ritm"
    work = folder / "ish"
    work.mkdir(parents=True, exist_ok=True)
    parts: list[Path] = []
    frame_pos = 0
    vid_pos: dict[Path, float] = {}
    for i in range(len(cuts) - 1):
        end_frame = int(round((cuts[i + 1] - start) * FPS))
        frames = max(3, end_frame - frame_pos)
        frame_pos += frames
        src = files[i % len(files)]
        offset = 0.0
        if src.suffix.lower() in VID:
            dur = vid_pos.get(src)
            if dur is None:
                dur = duration_of(await probe(src))
                vid_pos[src] = dur
            span = max(0.0, dur - frames / FPS - 0.1)
            offset = (i * 1.7) % span if span > 0 else 0.0
        seg = work / f"s{i:03d}.mp4"
        if ctx and i % 5 == 0:
            await ctx.progress(f"Montaj: {i + 1}/{len(cuts) - 1} kesim…")
        await _render_segment(src, seg, frames, size, i, cuts[i] in downs, offset)
        parts.append(seg)
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    silent = work / "video.mp4"
    await run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)], 600)
    vdur = frame_pos / FPS
    out = resolve(output) if output else folder / f"{slug(Path(files[0]).stem)}-ritm.mp4"
    fade = f"afade=t=out:st={max(0.0, vdur - 1.5):.2f}:d=1.5"
    if voice:
        vpath = resolve(voice)
        if not vpath.exists():
            raise ToolError(f"Ovoz fayli topilmadi: {vpath}")
        first_down = next((d for d in info["downbeats"] if d >= start), start) - start
        ms = int(first_down * 1000)
        fc = (f"[1:a]atrim={start:.3f}:{start + vdur:.3f},asetpts=PTS-STARTPTS,volume=0.9[m0];"
              f"[2:a]adelay={ms}|{ms},apad[v];[v]asplit=2[v1][sc];"
              "[m0][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[md];"
              f"[md][v1]amix=inputs=2:duration=first:normalize=0,{fade},loudnorm=I=-14:TP=-1.0[a]")
        args = ["-i", str(silent), "-i", str(mpath), "-i", str(vpath)]
    else:
        fc = (f"[1:a]atrim={start:.3f}:{start + vdur:.3f},asetpts=PTS-STARTPTS,{fade},"
              "loudnorm=I=-14:TP=-1.0[a]")
        args = ["-i", str(silent), "-i", str(mpath)]
    await run_ffmpeg(args + ["-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                             "-b:a", "192k", "-t", f"{vdur:.3f}", str(out)], 600)
    return (f"Ritmga montaj tayyor: {out}\nHavola: {public_url(out)}\nTemp {info['bpm']} BPM, {len(parts)} ta kesim "
            f"(har biri {bpc} zarba), {vdur:.1f} s, {len(files)} ta material.")


# ---------------------------------------------------------------- rasmdan video
@tool(
    "photo_to_video", "Rasmdan video",
    "Turn the owner's photo(s) into a finished video. mode=story: the AI looks at every photo, writes a human-sounding "
    "narration that connects them around the idea, and renders it with voice-over, subtitles, camera motion and "
    "music (each photo = one scene). mode=music: no voice — a beat-synced montage of the photos (uses beat_sync). "
    "Give idea = what the video should say or sell (optional but better).",
    params(["images"],
           images=P("array", "Photo paths or a folder", items={"type": "string"}),
           idea=P("string", "What the video is about / the message (optional)"),
           mode=P("string", enum=["story", "music"]),
           language=P("string", "Narration language: uz | ru | en (default: business language)"),
           orientation=P("string", enum=["vertical", "horizontal", "square"]),
           voice=P("string", "Voice, e.g. kokoro:am_michael, kokoro:af_heart, chatterbox:0.6"),
           music=P("string", "Music file (optional)")),
    timeout=2700,
)
async def photo_to_video(images: list[str], idea: str = "", mode: str = "story", language: str = "",
                         orientation: str = "vertical", voice: str = "", music: str = "", ctx=None) -> str:
    from .. import business

    language = language or business.lang()
    files = [f for f in _collect_media(images) if f.suffix.lower() in IMG][:15]
    if not files:
        raise ToolError("Rasm topilmadi (jpg/png/webp).")
    if mode == "music":
        return await beat_sync([str(f) for f in files], music=music, orientation=orientation, ctx=ctx)
    from ..llm import router

    if ctx:
        await ctx.progress(f"{len(files)} ta rasm ko'rib chiqilmoqda…")
    descs = []
    for i, f in enumerate(files):
        try:
            d = await router.vision([str(f)], "Describe this photo in 2 factual sentences: subject, setting, mood, "
                                              "anything notable. No guessing names.")
        except Exception as exc:  # noqa: BLE001
            d = f"(tavsif olinmadi: {exc})"
        descs.append(f"Photo {i + 1}: {d.strip()[:400]}")
    lang = {"uz": "Uzbek (Latin)", "ru": "Russian"}.get(language, "English")
    plan = await _ask(
        f"You are a top short-form video writer. Write a {lang} voice-over video from these photos, one scene per "
        f"photo, in the SAME order.\nIdea/message from the owner: {idea or '(none — find the most interesting story)'}"
        f"\n\n" + "\n".join(descs) + f"\n\n{HUMAN_RULES}\n\nScene 1 must be a strong hook (question or surprising "
        "fact). The last scene ends with a natural call to action. Return ONLY JSON: {\"title\": str, \"scenes\": "
        "[{\"text\": \"on-screen headline, max 6 words\", \"narration\": \"1-2 spoken sentences\"}], "
        "\"caption\": \"social caption with 3-6 hashtags\"}")
    scenes = plan.get("scenes") or []
    if len(scenes) < len(files):
        raise ToolError("AI hamma rasm uchun sahna yozmadi — qayta urinib ko'ring.")
    for s, f in zip(scenes, files):
        s["media"] = str(f)
    from .media import make_video

    v = voice or {"en": "kokoro:am_michael", "ru": "ru-RU-DmitryNeural"}.get(language, "")
    res = await make_video(title=plan.get("title") or (idea or "Video"), scenes=scenes[:len(files)],
                           orientation=orientation, voice=v, background="auto", music=music, ctx=ctx)
    return res + f"\nTaklif qilingan caption: {plan.get('caption', '')}"


# ---------------------------------------------------------------- g'oyadan video
@tool(
    "idea_to_video", "G'oyadan video",
    "From an idea or topic make a complete, publish-ready video: researched-facts-based script written like a "
    "human, voice-over, matching stock footage per scene, subtitles, music, cover frame, plus YouTube title, "
    "description, tags and an Instagram caption saved next to the video (meta.json). format=short: vertical "
    "35-55 s (Shorts/Reels). format=long: horizontal 4-8 min. Pass facts = verified facts with sources you collected "
    "first (web_search/fetch_url) — the script will only use them.",
    params(["idea"],
           idea=P("string", "Topic or idea, with the angle"),
           format=P("string", enum=["short", "long"]),
           facts=P("string", "Verified facts and sources to use (strongly recommended)"),
           channel=P("string", "Which channel this is for (name) — used for style and call to action"),
           language=P("string", "uz | ru | en (default: business language)"),
           voice=P("string", "Voice: kokoro:am_michael (default EN), kokoro:af_heart, chatterbox:0.6 (most human)"),
           music=P("string", "Music file (optional)")),
    timeout=3600,
)
async def idea_to_video(idea: str, format: str = "short", facts: str = "", channel: str = "",  # noqa: A002
                        language: str = "", voice: str = "", music: str = "", ctx=None) -> str:
    from .. import business

    language = language or business.lang()
    short = format != "long"
    lang = {"uz": "Uzbek (Latin)", "ru": "Russian"}.get(language, "English")
    n = "7-9 scenes, total 110-140 spoken words" if short else "18-28 scenes, total 700-1100 spoken words"
    if ctx:
        await ctx.progress("Ssenariy yozilmoqda…")
    plan = await _ask(
        f"Write a {lang} {'YouTube Short / Instagram Reel' if short else 'YouTube video'} script.\nIdea: {idea}\n"
        f"Channel: {channel or '(not set)'}\nVerified facts you may use (use ONLY these for numbers/dates/names):\n"
        f"{facts or '(none provided — avoid specific statistics, stay general but concrete)'}\n\n{HUMAN_RULES}\n\n"
        f"Structure: {n}. Scene 1 = hook in under 3 seconds (a question, a bold claim backed by the facts, or a "
        "visual surprise). Open a curiosity loop early and pay it off near the end. Last scene: a natural, "
        "non-begging call to action.\nFor each scene give English stock-footage search keywords (concrete visuals, "
        "2-4 words). Return ONLY JSON: {\"title\": \"YouTube title, max 60 chars, no clickbait lies\", "
        "\"description\": \"YouTube description, 2 short paragraphs + sources list\", \"tags\": [10-15 tags], "
        "\"ig_caption\": \"Instagram caption: hook line, 1-2 lines, CTA, 4-7 hashtags\", "
        "\"thumbnail_text\": \"max 4 words\", \"scenes\": [{\"text\": \"on-screen text max 6 words\", "
        "\"narration\": \"spoken lines\", \"keywords\": \"stock search words\"}]}")
    scenes = plan.get("scenes") or []
    if len(scenes) < 3:
        raise ToolError("Ssenariy juda qisqa chiqdi — qayta urinib ko'ring.")
    from .media import make_video

    v = voice or {"en": "kokoro:am_michael", "ru": "ru-RU-DmitryNeural"}.get(language, "")
    res = await make_video(title=plan.get("title") or idea, scenes=scenes[:30],
                           orientation="vertical" if short else "horizontal", voice=v, background="auto",
                           music=music, ctx=ctx)
    m = re.search(r"Video tayyor: (.+?\.mp4)", res)
    if m:
        meta = {k: plan.get(k) for k in ("title", "description", "tags", "ig_caption", "thumbnail_text")}
        meta.update({"idea": idea, "channel": channel, "format": format, "synthetic": True,
                     "script": [s.get("narration") for s in scenes]})
        mp = Path(m.group(1)).with_name("meta.json")
        mp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        res += f"\nMetadata (sarlavha, tavsif, teglar, Instagram caption): {mp}"
    return res


# ---------------------------------------------------------------- trendlar
async def _yt_suggest(client, q: str) -> list[str]:
    r = await client.get("https://suggestqueries.google.com/complete/search",
                         params={"client": "firefox", "ds": "yt", "hl": "en", "gl": "US", "q": q})
    try:
        return [s for s in r.json()[1] if isinstance(s, str)]
    except (ValueError, IndexError, TypeError):
        return []


@tool(
    "trend_ideas", "Trend g'oyalari",
    "Free idea radar for a niche or seed topic (no API keys): (1) YouTube search autocomplete — what people are "
    "typing now, expanded a-z; (2) Google Trends 'trending now' in the US; (3) recent YouTube uploads on the topic "
    "ranked by views per day (breakout videos). Use it to pick video topics with real demand, then verify facts "
    "before scripting.",
    params(["topic"], topic=P("string", "Seed topic, e.g. 'why companies fail' or 'strange borders'"),
           expand=P("boolean", "Expand autocomplete with a-z (default true)")),
    timeout=240,
)
async def trend_ideas(topic: str, expand: bool = True, ctx=None) -> str:
    import string
    import xml.etree.ElementTree as ET

    import httpx

    topic = topic.strip()
    out: list[str] = []
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "Mozilla/5.0"}) as client:
        sugg = await _yt_suggest(client, topic)
        if expand:
            for ch in string.ascii_lowercase[:14]:
                sugg += await _yt_suggest(client, f"{topic} {ch}")
                await asyncio.sleep(0.15)
        seen, uniq = set(), []
        for s in sugg:
            if s.lower() not in seen:
                seen.add(s.lower())
                uniq.append(s)
        out.append("## YouTube'da hozir qidirilayotganlar\n" + "\n".join(f"- {s}" for s in uniq[:40]))
        try:
            r = await client.get("https://trends.google.com/trending/rss", params={"geo": "US"})
            items = [(i.findtext("title") or "") for i in ET.fromstring(r.text).iter("item")][:20]
            out.append("## Google Trends (AQSh, hozir)\n" + ", ".join(items))
        except Exception:  # noqa: BLE001
            out.append("## Google Trends: olinmadi")
    try:
        from .yt_research import youtube_scan

        scan = await youtube_scan(topic, limit=15, sort="newest", ctx=ctx)
        out.append("## Shu mavzuda yangi videolar (ko'rish/kun bo'yicha solishtiring)\n" + str(scan)[:3500])
    except Exception as exc:  # noqa: BLE001
        out.append(f"## Yangi videolar: olinmadi ({exc})")
    return "\n\n".join(out)
