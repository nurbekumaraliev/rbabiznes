"""Dastur va video yasash uchun qo'shimcha bepul vositalar.

- code_agent      — OpenCode (bepul dasturchi-AI, kalitsiz bepul modellar) dastur/sayt yozadi.
- remotion_video  — Remotion: animatsion matn/raqam/ro'yxatli professional videolar.
- kinocut         — Kinocut: 200+ tayyor video tahrirlash buyruqlari.
- make_music      — kompyuterning o'zida fon musiqasi (mualliflik huquqisiz, internet kerak emas).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import time
import wave
from datetime import datetime
from pathlib import Path

from .. import config
from . import P, ToolError, params, tool
from .files import resolve

TOOLS_DIR = config.ROOT / "tools"
OPENCODE = TOOLS_DIR / "opencode" / "node_modules" / "opencode-windows-x64" / "bin" / "opencode.exe"
REMOTION_DIR = TOOLS_DIR / "remotion"
REMOTION_CLI = REMOTION_DIR / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
KINO = TOOLS_DIR / "kinocut-venv" / "Scripts" / "kino.exe"
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# OpenCode Zen'ning kalitsiz bepul modellari (biri band bo'lsa — keyingisi)
CODE_MODELS = ["opencode/big-pickle", "opencode/deepseek-v4.1-flash-free", "opencode/glm-5.3-flash-free",
               "opencode/mimo-v2.6-flash-free"]


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:36] or "ish"


async def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(Exception):
        killer = await asyncio.create_subprocess_exec(
            "taskkill", "/T", "/F", "/PID", str(proc.pid),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(killer.wait(), 15)


async def _run(args: list[str], cwd: Path | None = None, timeout: float = 600,
               env: dict[str, str] | None = None) -> tuple[int, str]:
    """Dasturni ishga tushiradi (shell'siz), osilib qolsa — butun jarayon daraxtini o'chiradi."""
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd) if cwd else None, env=env,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        creationflags=getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0))
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        await _kill_tree(proc)
        raise ToolError(f"{Path(args[0]).name} {int(timeout)} soniyada tugamadi va to'xtatildi.") from None
    except asyncio.CancelledError:
        await _kill_tree(proc)
        raise
    return proc.returncode or 0, ANSI.sub("", out.decode("utf-8", "replace"))


def _public(path: Path) -> str:
    from .media import public_url

    return public_url(path)


# ---------------- Dasturchi: OpenCode ----------------
def _changed_files(folder: Path, since: float) -> list[str]:
    out = []
    for p in folder.rglob("*"):
        if any(part in (".git", "node_modules", "__pycache__", ".venv") for part in p.parts):
            continue
        with contextlib.suppress(OSError):
            if p.is_file() and p.stat().st_mtime >= since - 1:
                out.append(str(p.relative_to(folder)))
    return sorted(out)[:60]


@tool(
    "code_agent", "Dasturchi-AI (OpenCode)",
    "Give a programming job to a free coding agent (OpenCode, free models, no key needed): it creates or edits a "
    "whole project in a folder — Python scripts, websites (HTML/CSS/JS), bots, Excel automation, fixing bugs — "
    "reads the files, writes code and runs commands/tests by itself. Use for any real programming task bigger than a "
    "few lines. `folder`: project folder (existing project to edit, or empty for a new one under "
    "workspace\\dasturlar). Write `task` in detail: what to build, language/framework, how to run it, what "
    "'done' means. Returns the agent's report and the list of changed files. Do not send secrets in the task.",
    params(["task"], task=P("string"), folder=P("string"), model=P("string", "optional provider/model")),
    risk="ask", timeout=1300, available=lambda: OPENCODE.exists(),
)
async def code_agent(task: str, folder: str = "", model: str = "", ctx=None) -> str:
    if not OPENCODE.exists():
        raise ToolError("OpenCode o'rnatilmagan (tools\\opencode papkasi yo'q).")
    target = resolve(folder) if folder.strip() else (
        config.WORKSPACE / "dasturlar" / f"{datetime.now():%Y-%m-%d-%H%M}-{_slug(task)}")
    target.mkdir(parents=True, exist_ok=True)
    rules = config.DATA / "prompts" / "ponytail-AGENTS.md"  # Ponytail (MIT): eng kichik to'liq yechim, ortiqcha kodsiz
    if rules.exists() and not (target / "AGENTS.md").exists():
        try:
            (target / "AGENTS.md").write_text(rules.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass
    env = dict(os.environ)
    env["OPENCODE_DISABLE_AUTOUPDATE"] = "1"
    started = time.time()
    models = [model] if model.strip() else CODE_MODELS
    errors: list[str] = []
    prompt = (task.strip() + "\n\nIsh tugagach qisqa hisobot yoz: nima qilindi, qanday ishga tushiriladi, "
              "qaysi fayllar. Javobni o'zbek tilida (lotin) yoz.")
    for m in models:
        if ctx:
            await ctx.progress(f"Dasturchi-AI ishlayapti ({m.split('/')[-1]})…")
        try:
            code, out = await _run([str(OPENCODE), "run", "--auto", "--dir", str(target), "-m", m, prompt],
                                   cwd=target, timeout=1200, env=env)
        except ToolError as exc:
            errors.append(f"{m}: {exc}")
            continue
        low = out.lower()
        failed = code != 0 or any(k in low for k in ("rate limit", "429", "model not found", "quota", "unauthorized"))
        if failed and not _changed_files(target, started):
            errors.append(f"{m}: {out.strip()[-300:]}")
            continue
        files = _changed_files(target, started)
        report = out.strip()[-3500:]
        return (f"Papka: {target}\nModel: {m}\nO'zgargan/yangi fayllar ({len(files)}): "
                + (", ".join(files) if files else "yo'q") + f"\n\nDasturchi-AI hisoboti:\n{report}")
    raise ToolError("Dasturchi-AI ishlamadi: " + " | ".join(errors[-3:]))


# ---------------- Animatsion video: Remotion ----------------
@tool(
    "remotion_video", "Animatsion video (Remotion)",
    "Render a polished ANIMATED motion-graphics video with Remotion (no stock footage): animated titles, text, "
    "bullet lists that slide in, count-up numbers (stat), emoji, animated gradient background, progress bar, "
    "optional voice-over and background music. Great for promos, ads, explainers, infographic Reels/Shorts, "
    "YouTube intros. Each scene: title (short), optional text, bullets (2-5 short items), stat (number) with "
    "prefix/suffix, emoji, seconds. If `voiceover` is given, scene timing stretches to the narration. "
    "themes: night, sunset, ocean, forest, gold, light.",
    params(["title", "scenes"], title=P("string"),
           scenes=P("array", items={"type": "object", "properties": {
               "title": {"type": "string"}, "text": {"type": "string"},
               "bullets": {"type": "array", "items": {"type": "string"}}, "stat": {"type": "number"},
               "prefix": {"type": "string"}, "suffix": {"type": "string"}, "emoji": {"type": "string"},
               "seconds": {"type": "number"}}, "required": ["title"]}),
           orientation=P("string", enum=["vertical", "horizontal", "square"]),
           theme=P("string", enum=["night", "sunset", "ocean", "forest", "gold", "light"]),
           brand=P("string", "small brand name at the top"), voiceover=P("string", "narration text to speak"),
           voice=P("string"), music=P("string", "path to a music file, or 'auto' to generate one")),
    timeout=1500, available=lambda: REMOTION_DIR.exists(),
)
async def remotion_video(title: str, scenes: list[dict], orientation: str = "vertical", theme: str = "night",
                         brand: str = "", voiceover: str = "", voice: str = "", music: str = "", ctx=None) -> str:
    from .media import probe, duration_of, tts_with_words

    if not REMOTION_CLI.exists():
        raise ToolError("Remotion o'rnatilmagan (tools\\remotion papkasi yo'q).")
    if not scenes or len(scenes) > 25:
        raise ToolError("1 tadan 25 tagacha sahna kerak.")
    node = shutil.which("node")
    if not node:
        raise ToolError("Node.js topilmadi.")
    folder = config.WORKSPACE / "videolar" / f"{datetime.now():%Y-%m-%d-%H%M}-{_slug(title)}-anim"
    folder.mkdir(parents=True, exist_ok=True)
    job = f"job-{int(time.time())}"
    public = REMOTION_DIR / "public"
    public.mkdir(exist_ok=True)
    clean: list[Path] = []
    clean_scenes = []
    for s in scenes:
        d = {k: s[k] for k in ("title", "text", "bullets", "stat", "prefix", "suffix", "emoji", "seconds") if s.get(k) not in (None, "", [])}
        d["title"] = str(d.get("title", ""))[:80]
        clean_scenes.append(d)
    props: dict = {"orientation": orientation if orientation in ("vertical", "horizontal", "square") else "vertical",
                   "theme": theme or "night", "brand": brand, "scenes": clean_scenes}
    try:
        if voiceover.strip():
            if ctx:
                await ctx.progress("Ovoz yozilmoqda…")
            vo = public / f"{job}-voice.mp3"
            await tts_with_words(voiceover.strip(), voice or config.DEFAULT_VOICE, vo)
            clean.append(vo)
            props["audio"] = vo.name
            vdur = duration_of(await probe(vo)) + 0.8
            base = [s.get("seconds") or 3.0 for s in clean_scenes]
            k = vdur / max(1.0, sum(base) - 0.4 * (len(base) - 1))
            for s, b in zip(clean_scenes, base):
                s["seconds"] = round(max(1.5, b * k), 2)
        if music.strip():
            src = None
            if music.strip().lower() == "auto":
                total = sum(s.get("seconds") or 3.5 for s in clean_scenes) + 2
                src = folder / "musiqa.mp3"
                await make_music(mood="upbeat" if theme in ("sunset", "gold") else "corporate",
                                 seconds=min(300, total), output=str(src))
            else:
                src = resolve(music)
            if src and src.exists():
                dst = public / f"{job}-music{src.suffix}"
                shutil.copyfile(src, dst)
                clean.append(dst)
                props["music"] = dst.name
                props["musicVolume"] = 0.12 if voiceover.strip() else 0.35
        props_file = folder / "props.json"
        props_file.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
        out = folder / f"{_slug(title)}.mp4"
        if ctx:
            await ctx.progress(f"Remotion animatsiyani chizyapti ({len(clean_scenes)} sahna)…")
        code, log = await _run([node, str(REMOTION_CLI), "render", "src/index.ts", "Promo", str(out),
                                f"--props={props_file}", "--concurrency=4", "--log=error"],
                               cwd=REMOTION_DIR, timeout=1400)
        if code != 0 or not out.exists():
            raise ToolError("Remotion render xatosi: " + log.strip()[-600:])
    finally:
        for p in clean:
            with contextlib.suppress(OSError):
                p.unlink()
    dur = duration_of(await probe(out))
    return f"Animatsion video tayyor: {out}\nHavola: {_public(out)}\nDavomiyligi: {dur:.1f} s, sahnalar: {len(clean_scenes)}."


# ---------------- Kinocut ----------------
@tool(
    "kinocut", "Kinocut (video tahrir)",
    "Run one Kinocut video-editing command (local, ffmpeg-based, 200+ commands). Useful commands: trim, merge, "
    "resize, crop, rotate, speed, fade, add-text, video-text-animated (fade|slide-up|typewriter|glitch), add-audio, "
    "watermark, color-grade, filter, effect-vignette, effect-glow, effect-noise, transition-glitch, "
    "transition-pixelate, stabilize, chroma-key, overlay-video, split-screen, thumbnail, storyboard, "
    "detect-scenes, normalize-audio, duck-audio, audio-bed, audio-preset, generate-subtitles, subtitles, "
    "video-auto-chapters, video-quality-check, export, info. `args` is the argument list exactly as on the "
    "command line (e.g. ['input.mp4', '-o', 'out.mp4', ...]); use command='help' with args=['<command>'] to "
    "see a command's options first. Relative paths are inside the workspace.",
    params(["command"], command=P("string"), args=P("array", items={"type": "string"})),
    timeout=1500, available=lambda: KINO.exists(),
)
async def kinocut(command: str, args: list[str] | None = None, ctx=None) -> str:
    if not KINO.exists():
        raise ToolError("Kinocut o'rnatilmagan (tools\\kinocut-venv papkasi yo'q).")
    command = command.strip()
    args = [str(a) for a in (args or [])]
    if command in ("help", "--help"):
        code, out = await _run([str(KINO), *(args[:1]), "--help"], cwd=config.WORKSPACE, timeout=60)
        return out.strip()[-6000:]
    if not re.fullmatch(r"[a-z0-9-]+", command):
        raise ToolError("Noto'g'ri buyruq nomi.")
    if command in ("review-ui", "edit-session", "revideo-install", "hyperframes-init"):
        raise ToolError("Bu buyruq interaktiv yoki o'rnatish qiladi — ishlatilmaydi.")
    if ctx:
        await ctx.progress(f"Kinocut: {command}…")
    code, out = await _run([str(KINO), "--overwrite", command, *args], cwd=config.WORKSPACE, timeout=1400)
    text = out.strip()[-5000:] or "(natija bo'sh)"
    if code != 0:
        raise ToolError(f"Kinocut xatosi ({code}): {text[-1500:]}")
    paths = [m for m in re.findall(r"[A-Za-z]:[\\/][^\s\"'│]+\.(?:mp4|mov|mkv|webm|mp3|wav|png|jpg|srt|vtt|json)", text)]
    links = "\n".join(f"Havola: {_public(Path(p))}" for p in dict.fromkeys(paths) if Path(p).exists())
    return text + ("\n" + links if links else "")


# ---------------- Musiqa: kompyuterda sintez ----------------
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
MOODS = {
    # (bpm, tonika, akkordlar [ildiz yarim-ton, tur], barabanlar, arpedjio)
    "upbeat": (118, "C", [(0, "maj"), (7, "maj"), (9, "min"), (5, "maj")], "pop", True),
    "corporate": (108, "D", [(0, "maj"), (9, "min"), (5, "maj"), (7, "maj")], "light", True),
    "calm": (72, "F", [(0, "maj7"), (5, "maj7"), (9, "min7"), (7, "sus")], None, True),
    "sad": (70, "A", [(0, "min"), (8, "maj"), (3, "maj"), (10, "maj")], None, False),
    "epic": (90, "D", [(0, "min"), (8, "maj"), (3, "maj"), (10, "maj")], "epic", False),
    "lofi": (80, "E", [(2, "min7"), (7, "dom7"), (0, "maj7"), (9, "min7")], "lofi", True),
    "tense": (100, "C", [(0, "min"), (1, "maj"), (0, "min"), (6, "dim")], "light", True),
}
CHORD = {"maj": [0, 4, 7], "min": [0, 3, 7], "maj7": [0, 4, 7, 11], "min7": [0, 3, 7, 10], "dom7": [0, 4, 7, 10],
         "sus": [0, 5, 7], "dim": [0, 3, 6]}


def _synth_music(mood: str, seconds: float, bpm: int | None, seed: int):
    import numpy as np

    sr = 44100
    tempo, key, prog, drums, arp = MOODS.get(mood, MOODS["corporate"])
    tempo = bpm or tempo
    rng = np.random.default_rng(seed)
    n = int(sr * seconds)
    left = np.zeros(n, np.float32)
    right = np.zeros(n, np.float32)
    beat = 60.0 / tempo
    bar = beat * 4
    root = 48 + NOTE[key]  # C3 atrofi

    def hz(m):
        return 440.0 * 2 ** ((m - 69) / 12)

    def env(length, a, r):
        e = np.ones(length, np.float32)
        ai, ri = min(length, int(a * sr)), min(length, int(r * sr))
        if ai:
            e[:ai] = np.linspace(0, 1, ai)
        if ri:
            e[-ri:] *= np.linspace(1, 0, ri)
        return e

    def add(buf_l, buf_r, start, sig, pan=0.0):
        s = int(start * sr)
        if s >= n:
            return
        sig = sig[: n - s]
        buf_l[s:s + len(sig)] += sig * (1 - pan) * 0.5
        buf_r[s:s + len(sig)] += sig * (1 + pan) * 0.5

    t_bar = np.arange(int(bar * sr)) / sr
    bars = int(np.ceil(seconds / bar))
    for b in range(bars):
        deg, kind = prog[b % len(prog)]
        notes = [root + deg + iv for iv in CHORD[kind]]
        start = b * bar
        # pad (yumshoq akkord)
        pad = np.zeros_like(t_bar, dtype=np.float32)
        for m in notes:
            for det in (-0.08, 0.08):
                f = hz(m + 12) * (1 + det / 100)
                pad += (np.sin(2 * np.pi * f * t_bar) + 0.3 * np.sin(4 * np.pi * f * t_bar)).astype(np.float32)
        pad *= env(len(pad), 0.4 * bar, 0.35 * bar) * (0.05 / len(notes))
        add(left, right, start, pad, -0.2)
        add(left, right, start, pad, 0.2)
        # bas
        for k in range(4 if drums else 2):
            ln = int((beat if drums else bar / 2) * sr)
            tt = np.arange(ln) / sr
            f = hz(root + deg - 12)
            sig = (np.sin(2 * np.pi * f * tt) + 0.25 * np.sign(np.sin(2 * np.pi * f * tt))).astype(np.float32)
            sig *= env(ln, 0.01, 0.6 * ln / sr) * 0.16
            add(left, right, start + k * (beat if drums else bar / 2), sig)
        # arpedjio
        if arp:
            step = beat / 2
            for k in range(8):
                m = notes[(k if mood != "calm" else k // 2) % len(notes)] + 24
                ln = int(step * 1.6 * sr)
                tt = np.arange(ln) / sr
                sig = np.sin(2 * np.pi * hz(m) * tt).astype(np.float32) * np.exp(-tt * 7).astype(np.float32) * 0.07
                add(left, right, start + k * step, sig, 0.35 if k % 2 else -0.35)
        # barabanlar
        if drums:
            for k in range(8):
                tstart = start + k * beat / 2
                if k % 4 == 0 or (drums == "pop" and k == 5) or (drums == "epic" and k in (3, 6)):
                    ln = int(0.25 * sr)
                    tt = np.arange(ln) / sr
                    f = 50 + 90 * np.exp(-tt * 30)
                    kick = np.sin(2 * np.pi * np.cumsum(f) / sr).astype(np.float32) * np.exp(-tt * 9).astype(np.float32)
                    add(left, right, tstart, kick * (0.38 if drums != "lofi" else 0.28))
                if k in (2, 6):
                    ln = int(0.18 * sr)
                    noise = rng.standard_normal(ln).astype(np.float32) * np.exp(-np.arange(ln) / sr * 22).astype(np.float32)
                    add(left, right, tstart, noise * (0.12 if drums != "light" else 0.07))
                if drums in ("pop", "light", "lofi"):
                    ln = int(0.05 * sr)
                    hat = np.diff(rng.standard_normal(ln + 1)).astype(np.float32) * np.exp(-np.arange(ln) / sr * 80).astype(np.float32)
                    add(left, right, tstart, hat * 0.035, 0.3)
    # aks-sado (oddiy kechikish)
    d = int(beat * 0.75 * sr)
    for buf in (left, right):
        buf[d:] += buf[:-d] * 0.22
    if mood == "lofi":  # boʻgʻiq, issiq ovoz
        k = np.ones(9, np.float32) / 9
        left, right = np.convolve(left, k, "same"), np.convolve(right, k, "same")
    mix = np.stack([left, right], 1)
    mix /= max(1e-6, float(np.abs(mix).max())) / 0.85
    fade = int(min(2.5, seconds / 6) * sr)
    mix[:fade] *= np.linspace(0, 1, fade)[:, None]
    mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return (mix * 32767).astype(np.int16), sr


@tool(
    "make_music", "Fon musiqasi yasash",
    "Generate royalty-free background music on this PC (no internet, no key): moods upbeat, corporate, calm, sad, "
    "epic, lofi, tense. Simple synth music beds for Reels/Shorts/YouTube/ads — safe from copyright claims because "
    "it is generated here. Returns an mp3 path to use as `music` in make_video/remotion_video/edit_video add_music.",
    params(["mood"], mood=P("string", enum=list(MOODS)), seconds=P("number", "10..300, default 60"),
           bpm=P("integer"), output=P("string")),
    timeout=300,
)
async def make_music(mood: str = "corporate", seconds: float = 60, bpm: int | None = None, output: str = "",
                     ctx=None) -> str:
    from .media import ffmpeg_bin

    seconds = float(max(10, min(300, seconds or 60)))
    mood = mood if mood in MOODS else "corporate"
    out = resolve(output) if output else (config.WORKSPACE / "musiqa" / f"{datetime.now():%Y-%m-%d-%H%M%S}-{mood}.mp3")
    out.parent.mkdir(parents=True, exist_ok=True)
    if ctx:
        await ctx.progress(f"Musiqa yaratilmoqda ({mood}, {int(seconds)} s)…")
    pcm, sr = await asyncio.to_thread(_synth_music, mood, seconds, bpm, int(time.time()))
    wav = out.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    if out.suffix.lower() == ".wav":
        return f"Musiqa tayyor: {wav}\nHavola: {_public(wav)}"
    code, log = await _run([ffmpeg_bin(), "-y", "-loglevel", "error", "-i", str(wav), "-b:a", "192k", str(out)],
                           timeout=120)
    with contextlib.suppress(OSError):
        wav.unlink()
    if code != 0:
        raise ToolError("MP3 ga aylantirib bo'lmadi: " + log[-300:])
    return f"Musiqa tayyor ({mood}, {int(seconds)} s): {out}\nHavola: {_public(out)}"


# ---------------- O'quv (tutorial) video: Remotion «Tutorial» + ovoz ----------------
@tool(
    "tutorial_video", "O'quv video (qo'llanma)",
    "Render a polished step-by-step TUTORIAL video (1920x1080) from a JSON script file: each step has kind (intro, "
    "login, dept, employee, face, kiosk, today, tabel, salary, manager, telegram, tips, outro — animated app "
    "screens), title, caption and narration. Narration is voiced (default Uzbek male voice Sardor), with word-synced "
    "subtitles and soft music. Use for product tutorials / training videos for clients.",
    params(["script_path"], script_path=P("string", "JSON file: {title, steps:[{kind,title,caption,narration}]}"),
           voice=P("string", "edge-tts voice, default uz-UZ-SardorNeural"), music=P("boolean")),
    timeout=3000,
)
async def tutorial_video(script_path: str, voice: str = "", music: bool = True, ctx=None) -> str:
    from .media import duration_of, probe, tts_with_words

    src = resolve(script_path)
    if not src.exists():
        raise ToolError(f"Ssenariy topilmadi: {src}")
    data = json.loads(src.read_text(encoding="utf-8"))
    steps_in = data.get("steps") or []
    if not steps_in:
        raise ToolError("Ssenariyda qadamlar yo'q.")
    node = shutil.which("node")
    if not node or not REMOTION_CLI.exists():
        raise ToolError("Remotion/Node topilmadi.")
    title = data.get("title") or "Qo'llanma"
    folder = config.WORKSPACE / "videolar" / f"{datetime.now():%Y-%m-%d-%H%M}-{_slug(title)}"
    folder.mkdir(parents=True, exist_ok=True)
    public = REMOTION_DIR / "public"
    public.mkdir(exist_ok=True)
    job = f"tut-{int(time.time())}"
    voice = voice or "uz-UZ-SardorNeural"
    clean: list[Path] = []
    steps = []
    try:
        for i, s in enumerate(steps_in):
            if ctx:
                await ctx.progress(f"Ovoz yozilmoqda: {i + 1}/{len(steps_in)}")
            step = {k: s[k] for k in ("kind", "title", "caption") if s.get(k)}
            text = (s.get("narration") or "").strip()
            secs = float(s.get("seconds") or 3)
            if text:
                mp3 = public / f"{job}-{i:02d}.mp3"
                words = await tts_with_words(text, voice, mp3, rate=s.get("rate", "+0%"))
                clean.append(mp3)
                dur = duration_of(await probe(mp3))
                pad = 1.2 if s.get("kind") in ("intro", "outro") else 0.8
                secs = max(secs, dur + pad)
                # subtitrda asl yozuv (apostrof, tinish belgilari) — TTS so'zlarini matndagi so'zlarga moslaymiz
                toks = [t for t in text.split() if re.search(r"\w", t)]
                if len(toks) == len(words):
                    words = [(a, b, t) for (a, b, _w), t in zip(words, toks)]
                step.update(audio=mp3.name, words=[[round(a, 2), round(b, 2), w] for a, b, w in words])
            step["seconds"] = round(secs, 2)
            steps.append(step)
        props: dict = {"brand": data.get("brand", ""), "steps": steps}
        if music:
            total = sum(s["seconds"] for s in steps) + 2
            mfile = folder / "musiqa.mp3"
            await make_music(mood="corporate", seconds=min(300, total), output=str(mfile))
            dst = public / f"{job}-music.mp3"
            shutil.copyfile(mfile, dst)
            clean.append(dst)
            props["music"] = dst.name
        props_file = folder / "props.json"
        props_file.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
        out = folder / f"{_slug(title)}.mp4"
        if ctx:
            await ctx.progress(f"Video chizilmoqda: {len(steps)} qadam, ~{int(sum(s['seconds'] for s in steps))} s…")
        code, log = await _run([node, str(REMOTION_CLI), "render", "src/index.ts", "Tutorial", str(out),
                                f"--props={props_file}", "--concurrency=4", "--crf=24", "--log=error"],
                               cwd=REMOTION_DIR, timeout=2900)
        if code != 0 or not out.exists():
            raise ToolError("Render xatosi: " + log.strip()[-600:])
        # ovoz balandligini standartga keltirish (telefonda ham aniq eshitilsin)
        from .media import ffmpeg_bin

        loud = out.with_name(out.stem + "-final.mp4")
        code, _ = await _run([ffmpeg_bin(), "-y", "-loglevel", "error", "-i", str(out), "-c:v", "copy",
                              "-af", "loudnorm=I=-15:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", str(loud)], timeout=600)
        if code == 0 and loud.exists():
            loud.replace(out)
    finally:
        for p in clean:
            with contextlib.suppress(OSError):
                p.unlink()
    dur = duration_of(await probe(out))
    size = out.stat().st_size / 1e6
    return (f"O'quv video tayyor: {out}\nHavola: {_public(out)}\nDavomiyligi: {int(dur // 60)} daq {int(dur % 60)} s, "
            f"hajmi {size:.1f} MB, {len(steps)} qadam.")
