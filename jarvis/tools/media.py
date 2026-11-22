"""Video, rasm va ovoz vositalari (ffmpeg + edge-tts + Pillow + Pexels; hammasi bepul)."""
from __future__ import annotations

import asyncio
import json
import random
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import edge_tts
import httpx

from .. import config, settings
from ..llm import router
from . import P, ToolError, params, tool
from .files import resolve

FONT_BOLD = next((f for f in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf") if Path(f).exists()),
                 None)
SIZES = {"vertical": (1080, 1920), "horizontal": (1920, 1080), "square": (1080, 1080)}
PALETTES = [((15, 32, 67), (88, 28, 135)), ((7, 59, 76), (17, 138, 178)), ((40, 20, 60), (190, 60, 90)),
            ((10, 40, 30), (30, 140, 100)), ((60, 30, 10), (220, 120, 40)), ((20, 20, 30), (70, 80, 110))]
FPS = 30


def ffmpeg_bin() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise ToolError("ffmpeg o'rnatilmagan. PowerShell: winget install Gyan.FFmpeg")
    return exe


async def run_ffmpeg(args: list[str], timeout: float = 900) -> None:
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error", *args,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise ToolError("ffmpeg juda uzoq ishladi va to'xtatildi.") from None
    if proc.returncode != 0:
        raise ToolError("ffmpeg xatosi: " + err.decode("utf-8", errors="replace")[-800:])


async def probe(path: Path) -> dict[str, Any]:
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    proc = await asyncio.create_subprocess_exec(
        exe, "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,width,height",
        "-of", "json", str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
    try:
        return json.loads(out or b"{}")
    except json.JSONDecodeError:
        return {}


def duration_of(info: dict[str, Any]) -> float:
    try:
        return float(info.get("format", {}).get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


def slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:40] or "video"


def public_url(path: Path) -> str:
    try:
        rel = path.resolve().relative_to(config.WORKSPACE).as_posix()
        return f"http://{config.HOST}:{config.PORT}/workspace/{quote(rel)}"
    except ValueError:
        return str(path)


# ---------------- Ovoz ----------------
async def tts_with_words(text: str, voice: str, out: Path, rate: str = "+0%") -> list[tuple[float, float, str]]:
    """Ovoz faylini yozadi va so'zlar vaqtini qaytaradi [(boshlanish, tugash, so'z)] soniyalarda."""
    if voice.lower().startswith("chatterbox"):  # ifodali ovoz (sekin, ixtiyoriy)
        from ..integrations import chatterbox_tts

        level = voice.partition(":")[2]
        try:
            return await chatterbox_tts.speak_with_words(text, out, float(level) if level else 0.5)
        except (chatterbox_tts.ChatterboxError, ValueError, asyncio.TimeoutError) as exc:
            raise ToolError(f"Chatterbox: {exc}") from exc
    if voice.lower().startswith("kokoro"):  # lokal, bepul, juda tabiiy inglizcha ovoz
        from ..integrations import kokoro_tts

        m = re.match(r"([+-]\d+)%", rate or "")
        speed = max(0.7, min(1.4, 1 + int(m.group(1)) / 100)) if m else 1.0
        try:
            return await kokoro_tts.speak_with_words(text, voice.partition(":")[2], out, speed)
        except kokoro_tts.KokoroError as exc:
            raise ToolError(str(exc)) from exc
    words: list[tuple[float, float, str]] = []
    audio = bytearray()
    for attempt in range(3):
        try:
            comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary", receive_timeout=60)
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start = chunk["offset"] / 1e7
                    words.append((start, start + chunk["duration"] / 1e7, chunk["text"]))
            break
        except Exception as exc:  # noqa: BLE001
            audio.clear()
            words.clear()
            if attempt == 2:
                raise ToolError(f"Ovoz yaratilmadi (internetni tekshiring): {exc}") from exc
            await asyncio.sleep(2)
    out.write_bytes(bytes(audio))
    return words


# Subtitr shu so'zlar bilan TUGAMAYDI — ular keyingi so'zga bog'lanib turadi, yolg'iz qolsa g'alati ko'rinadi.
GLUE = {"a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "at", "for", "with", "that", "this",
        "it", "is", "was", "are", "were", "as", "by", "from", "into", "than", "then", "its", "his", "her",
        "their", "our", "my", "your", "no", "not", "one", "two", "so", "if", "when", "while", "after",
        "before", "over", "under", "about", "up", "out"}


def caption_chunks(words: list[tuple[float, float, str]], total: float, text: str, max_words: int = 4
                   ) -> list[tuple[float, float, str]]:
    if not words:  # vaqtlar kelmasa — matnni teng bo'laklarga bo'lamiz
        parts = text.split()
        groups = [" ".join(parts[i:i + max_words]) for i in range(0, len(parts), max_words)] or [text]
        step = total / max(1, len(groups))
        return [(i * step, (i + 1) * step, g) for i, g in enumerate(groups)]
    # So'zdan keyin matnda tinish belgisi bormi — gap chegarasida subtitrni bo'lamiz.
    pos = 0
    ends: list[bool] = []
    for w in words:
        at = text.find(w[2], pos)
        if at < 0:
            ends.append(False)
            continue
        pos = at + len(w[2])
        ends.append(pos < len(text) and text[pos] in ".!?,;:—")
    chunks = []
    cur: list[tuple[float, float, str]] = []
    for w, end in zip(words, ends):
        cur.append(w)
        # «seven and the tool» kabi yarim ibora chiqmasin: bog'lovchi/artikl bilan tugamasin
        osilib = cur[-1][2].strip(".,!?;:").lower() in GLUE and len(cur) < max_words + 2
        if end or (len(cur) >= max_words and not osilib):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    if len(chunks) > 1 and len(chunks[-1]) == 1:   # oxirida yolg'iz so'z qolmasin
        oxirgi = chunks.pop()
        chunks[-1] = chunks[-1] + oxirgi
    out = []
    for i, c in enumerate(chunks):
        start = c[0][0]
        end = chunks[i + 1][0][0] if i + 1 < len(chunks) else max(c[-1][1], total)
        out.append((start, end, " ".join(x[2] for x in c)))
    return out


# ---------------- Rasm chizish ----------------
def _font(size: int):
    from PIL import ImageFont

    return ImageFont.truetype(FONT_BOLD, size) if FONT_BOLD else ImageFont.load_default()


def _wrap(text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            trial = f"{cur} {word}".strip()
            if font.getlength(trial) <= max_width:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = word
        lines.append(cur)
    return [line for line in lines if line]


def draw_gradient(path: Path, size: tuple[int, int], seed: int) -> None:
    from PIL import Image, ImageDraw, ImageFilter

    w, h = size
    w2, h2 = int(w * 1.15), int(h * 1.15)
    rnd = random.Random(seed)
    top, bottom = PALETTES[seed % len(PALETTES)]
    img = Image.new("RGB", (w2, h2))
    px = ImageDraw.Draw(img)
    for y in range(h2):
        t = y / h2
        px.line([(0, y), (w2, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    glow = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    for _ in range(5):
        r = rnd.randint(w2 // 6, w2 // 2)
        x, y = rnd.randint(0, w2), rnd.randint(0, h2)
        g.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rnd.randint(12, 30)))
    glow = glow.filter(ImageFilter.GaussianBlur(w2 // 12))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    img.save(path)


def draw_title(path: Path, size: tuple[int, int], text: str) -> None:
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if text.strip():
        d = ImageDraw.Draw(img)
        fsize = int(min(w, h) * 0.075)
        font = _font(fsize)
        lines = _wrap(text.upper() if len(text) < 40 else text, font, int(w * 0.84))[:4]
        line_h = int(fsize * 1.18)
        box_h = line_h * len(lines) + int(fsize * 0.8)
        top = int(h * 0.12) if h > w else int(h * 0.08)
        d.rounded_rectangle([int(w * 0.05), top, int(w * 0.95), top + box_h], radius=int(fsize * 0.4),
                            fill=(0, 0, 0, 140))
        y = top + int(fsize * 0.4)
        for line in lines:
            lw = font.getlength(line)
            d.text(((w - lw) / 2, y), line, font=font, fill=(255, 255, 255, 255))
            y += line_h
    img.save(path)


def draw_subscribe(path: Path, size: tuple[int, int], text: str) -> None:
    """Obuna chaqiruvi: pastda qizil «SUBSCRIBE» tugmasi + qo'ng'iroqcha (katta kanallardagidek grafika)."""
    from PIL import Image, ImageDraw, ImageFilter

    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    top_text = text.upper().replace("SUBSCRIBE", "").strip(" -—")
    bf = _font(int(h * 0.05))
    sf = _font(int(h * 0.032))
    label = "SUBSCRIBE"
    bw, bh = int(bf.getlength(label) + h * 0.11), int(h * 0.095)
    x0, y0 = (w - bw) // 2, int(h * 0.78)
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x0 - 6, y0 + 8, x0 + bw + 6, y0 + bh + 14], radius=bh // 2,
                                             fill=(0, 0, 0, 170))
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=bh // 2, fill=(229, 9, 20, 255))
    d.text((x0 + (bw - bf.getlength(label)) / 2, y0 + (bh - bf.size * 1.2) / 2), label, font=bf,
           fill=(255, 255, 255, 255))
    if top_text:
        tw = sf.getlength(top_text)
        d.text(((w - tw) / 2, y0 - sf.size * 1.6), top_text, font=sf, fill=(255, 255, 255, 235),
               stroke_width=3, stroke_fill=(0, 0, 0, 200))
    img.save(path)


UPSCALER = config.ROOT / "tools" / "realesrgan" / "realesrgan-ncnn-vulkan.exe"
_UPSCALE_LOCK = __import__("threading").Lock()  # videokarta bitta — navbat bilan


def upscale(src: Path, target_w: int) -> Path:
    """Xira/kichik arxiv rasmini Real-ESRGAN (GitHub, bepul, videokartada ~3 s) bilan tiniqlashtirish.
    Dastur yo'q yoki xato bo'lsa — asl rasm qaytadi (video baribir yasaladi)."""
    import subprocess

    from PIL import Image

    if not UPSCALER.exists():
        return src
    out = src.with_name(src.stem + "_hd.png")
    if out.exists():
        return out
    try:
        w = Image.open(src).width
    except OSError:
        return src
    if w >= target_w * 0.75:
        return src
    scale = 2 if w * 2 >= target_w * 0.75 else (3 if w * 3 >= target_w * 0.75 else 4)
    try:
        with _UPSCALE_LOCK:
            subprocess.run([str(UPSCALER), "-i", str(src), "-o", str(out), "-n", f"realesr-animevideov3-x{scale}",
                            "-s", str(scale)], cwd=UPSCALER.parent, timeout=180, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return src
    return out if out.exists() and out.stat().st_size > 10_000 else src


def prep_still(src: Path, size: tuple[int, int]) -> Path:
    """Rasmni 16:9 kadrga professional joylash: tik/kvadrat rasm kesilmaydi (bosh/yuz qirqilmaydi) —
    orqada xiralashtirilgan nusxa, oldinda butun rasm soya bilan. Kichik rasm sifatli kattalashtiriladi."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    out = src.with_name(src.stem + "_169.jpg")
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    w, h = int(size[0] * 1.15), int(size[1] * 1.15)
    im = ImageOps.exif_transpose(Image.open(upscale(src, w))).convert("RGB")
    ratio = im.width / max(im.height, 1)
    if ratio >= 1.45:  # keng rasm — oddiy to'ldirish kifoya
        im = ImageOps.fit(im, (w, h), Image.LANCZOS)
        im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=3))
        im.save(out, quality=93)
        return out
    bg = ImageOps.fit(im, (w, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(40))
    bg = ImageEnhance.Brightness(bg).enhance(0.45)
    fh = int(h * 0.9)
    fw = int(fh * ratio)
    if fw > w * 0.9:
        fw = int(w * 0.9)
        fh = int(fw / ratio)
    fg = im.resize((fw, fh), Image.LANCZOS).filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=3))
    x, y = (w - fw) // 2, (h - fh) // 2
    shadow = Image.new("L", (w, h), 0)
    shadow.paste(200, (x + 10, y + 16, x + fw + 10, y + fh + 16))
    bg.paste((0, 0, 0), (0, 0, w, h), shadow.filter(ImageFilter.GaussianBlur(24)))
    bg.paste(fg, (x, y))
    bg.save(out, quality=93)
    return out


def draw_caption(path: Path, size: tuple[int, int], text: str) -> None:
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fsize = int(min(w, h) * (0.07 if h > w else 0.055))
    font = _font(fsize)
    lines = _wrap(text, font, int(w * 0.86))[:3]
    line_h = int(fsize * 1.2)
    y = int(h * (0.68 if h > w else 0.74))
    for line in lines:
        lw = font.getlength(line)
        d.text(((w - lw) / 2, y), line, font=font, fill=(255, 230, 80, 255),
               stroke_width=max(3, fsize // 12), stroke_fill=(0, 0, 0, 255))
        y += line_h
    img.save(path)


def draw_chapter_card(path: Path, size: tuple[int, int], text: str) -> None:
    """Bob kartasi: qorong'i fon, o'rtada katta sarlavha va ingichka sariq chiziq."""
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for y in range(h):  # qorong'i vinyetka-gradient
        a = int(235 - 40 * abs(y - h / 2) / (h / 2))
        d.line([(0, y), (w, y)], fill=(8, 9, 12, a))
    fsize = int(min(w, h) * 0.085)
    font = _font(fsize)
    lines = _wrap(text.upper(), font, int(w * 0.8))[:3]
    y = h / 2 - len(lines) * fsize * 0.6
    for line in lines:
        lw = font.getlength(line)
        d.text(((w - lw) / 2, y), line, font=font, fill=(240, 240, 240, 255))
        y += fsize * 1.2
    d.rectangle([w / 2 - w * 0.06, y + fsize * 0.3, w / 2 + w * 0.06, y + fsize * 0.3 + 5], fill=(255, 200, 40, 255))
    img.save(path)


def draw_lower_third(path: Path, size: tuple[int, int], text: str) -> None:
    """Hujjatli filmdagidek joy/sana/ism yozuvi: chap yuqorida, sariq chiziqli qora plashka."""
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fsize = int(min(w, h) * (0.05 if h > w else 0.042))
    font = _font(fsize)
    text = text.upper()[:40]
    tw = font.getlength(text)
    x, y = int(w * 0.05), int(h * (0.1 if h > w else 0.07))
    pad = int(fsize * 0.45)
    d.rectangle([x, y, x + int(tw) + pad * 2 + 10, y + fsize + pad * 2], fill=(10, 10, 12, 190))
    d.rectangle([x, y, x + 8, y + fsize + pad * 2], fill=(255, 200, 40, 255))
    d.text((x + 10 + pad, y + pad * 0.8), text, font=font, fill=(255, 255, 255, 255))
    img.save(path)


# ---------------- Ovoz effektlari va fon musiqalari (o'zimiz yaratamiz — mualliflik muammosi yo'q) ----------------
SFX_DIR = config.DATA / "sfx"
MUSIC_DIR = config.DATA / "music"
# Professional ko'rinish: barcha fotosuratlar bir xil «hujjatli film» rangida (sovuq soyalar, iliq yorug'lik),
# yumshoq vinyetka va mayda plyonka donachasi — turli manbadagi rasmlar bitta film kabi ko'rinadi
GRADE = ("eq=brightness=-0.03:contrast=1.08:saturation=0.8,"
         "colorbalance=rs=-0.04:bs=0.05:rh=0.05:bh=-0.04,vignette=PI/4.5,noise=alls=5:allf=t")
# Diktor ovozi: past shovqinni kesish, yumshoq kompressor, ravshanlik (studiya ovozi kabi)
VOICE_FX = ("highpass=f=70,acompressor=threshold=-21dB:ratio=2.5:attack=8:release=120:makeup=2,"
            "equalizer=f=3200:t=q:w=1.2:g=2,")
BOOM_WORDS = re.compile(r"^(collaps\w*|fell|fall\w*|explo\w*|crash\w*|gave|snapp\w*|sank|sink\w*|ruptur\w*|"
                        r"burst\w*|plung\w*|toppl\w*|crumbl\w*|tore|torn|shatter\w*|blew)\W*$", re.I)
_SFX_RECIPES = {
    "whoosh.wav": "anoisesrc=d=0.8:c=pink:a=0.7:r=44100,highpass=f=400,lowpass=f=4000,"
                  "afade=t=in:d=0.45:curve=exp,afade=t=out:st=0.45:d=0.35,aecho=0.6:0.5:40:0.3",
    "boom.wav": "aevalsrc='0.9*sin(2*PI*(48-20*t)*t)*exp(-2.2*t)+0.5*(random(0)-0.5)*exp(-6*t)':d=2.6:s=44100,"
                "lowpass=f=220,aecho=0.8:0.7:90|160:0.35|0.25,volume=1.6",
}
_MUSIC_RECIPES = {  # sekin akkordlar + titrash + aks-sado = hujjatli film foni
    "somber_pad.m4a": "aevalsrc='0.16*sin(2*PI*55*t)+0.12*sin(2*PI*65.41*t)+0.10*sin(2*PI*82.41*t)"
                      "+0.05*sin(2*PI*110*t)*(0.5+0.5*sin(2*PI*0.05*t))':d=90:s=44100,"
                      "tremolo=f=0.25:d=0.35,lowpass=f=900,aecho=0.8:0.8:300|700:0.4|0.25",
    "calm_pad.m4a": "aevalsrc='0.10*sin(2*PI*110*t)+0.08*sin(2*PI*138.59*t)+0.08*sin(2*PI*164.81*t)"
                    "+0.04*sin(2*PI*220*t)*(0.5+0.5*sin(2*PI*0.07*t))':d=90:s=44100,"
                    "tremolo=f=0.18:d=0.3,lowpass=f=1400,aecho=0.8:0.8:250|600:0.35|0.2",
}


def _synth(path: Path, recipe: str) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    codec = ["-c:a", "aac", "-b:a", "160k"] if path.suffix == ".m4a" else []
    subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-f", "lavfi", "-i", recipe, "-ac", "2", *codec, str(path)],
                   check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # noqa: S603


def ensure_sfx() -> None:
    for name, recipe in _SFX_RECIPES.items():
        _synth(SFX_DIR / name, recipe)


def music_bed(mood: str) -> Path:
    """mood: tension (keskin) | calm (xotirjam) | somber (og'ir, yakun)."""
    if mood == "tension":
        return MUSIC_DIR / "tension_pad.m4a"
    name = f"{mood}_pad.m4a"
    if name in _MUSIC_RECIPES:
        _synth(MUSIC_DIR / name, _MUSIC_RECIPES[name])
        return MUSIC_DIR / name
    return MUSIC_DIR / "tension_pad.m4a"


def plan_effects(scenes: list[dict[str, Any]]) -> None:
    """Qaysi sahnaga o'tish turi va ovoz effekti: har 6-sahnada «vush» bilan tez o'tish, qulash so'zlarida
    gumburlash (kamida 4 sahna oralig'ida — ko'p bo'lsa zerikarli)."""
    last_boom = -10
    for i, sc in enumerate(scenes):
        if i and i % 6 == 0 and not sc.get("transition"):
            sc["transition"], sc["_whoosh"] = "smoothleft", True
        words = (sc.get("narration") or "").split()
        if i - last_boom >= 4 and any(BOOM_WORDS.search(wd) for wd in words):
            sc["_boom"] = True
            last_boom = i


async def join_with_transitions(parts: list[Path], scenes: list[dict[str, Any]], out: Path, d: float = 0.3) -> None:
    """Sahnalarni yumshoq o'tish (xfade) bilan ulaydi. Har sahna oxiridagi 0.35 s jimlik o'tishga ketadi —
    ovoz va tasvir mos qoladi."""
    durs = [duration_of(await probe(p)) for p in parts]
    if len(parts) < 2 or min(durs) < d * 3:
        listing = out.with_suffix(".txt")
        listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
        await run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out)])
        return
    inputs: list[str] = []
    for p in parts:
        inputs += ["-i", str(p)]
    chain, last, acc = [], "0:v", 0.0
    for k in range(1, len(parts)):
        acc += durs[k - 1] - d
        kind = scenes[k].get("transition") or "fade"
        chain.append(f"[{last}][{k}:v]xfade=transition={kind}:duration={d}:offset={acc:.3f}[x{k}]")
        last = f"x{k}"
    for k in range(len(parts)):
        trim = f"atrim=0:{durs[k] - d:.3f}," if k < len(parts) - 1 else ""
        chain.append(f"[{k}:a]{trim}asetpts=PTS-STARTPTS[a{k}]")
    chain.append("".join(f"[a{k}]" for k in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[aout]")
    await run_ffmpeg(inputs + ["-filter_complex", ";".join(chain), "-map", f"[{last}]", "-map", "[aout]",
                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                               "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-ar", "44100", str(out)], 3600)


# ---------------- Stok rasm/video (Pexels, bepul kalit) ----------------
def pexels_key() -> str:
    return (settings.get("integrations", "pexels", "api_key") or "").strip()


async def pexels_media(query: str, orientation: str, folder: Path, idx: int) -> Path | None:
    key = pexels_key()
    if not key or not query.strip():
        return None
    orient = {"vertical": "portrait", "horizontal": "landscape", "square": "square"}[orientation]
    headers = {"Authorization": key}
    async with httpx.AsyncClient(timeout=40, follow_redirects=True) as client:
        try:
            r = await client.get("https://api.pexels.com/videos/search",
                                 params={"query": query, "orientation": orient, "per_page": 5, "size": "medium"},
                                 headers=headers)
            videos = r.json().get("videos", []) if r.status_code == 200 else []
            for v in videos:
                files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4"
                         and (f.get("height") or 0) >= 720]
                files.sort(key=lambda f: abs((f.get("height") or 0) - 1920))
                if files:
                    dest = folder / f"stock{idx:02d}.mp4"
                    data = await client.get(files[0]["link"])
                    if data.status_code == 200 and len(data.content) > 10000:
                        dest.write_bytes(data.content)
                        return dest
            r = await client.get("https://api.pexels.com/v1/search",
                                 params={"query": query, "orientation": orient, "per_page": 3}, headers=headers)
            photos = r.json().get("photos", []) if r.status_code == 200 else []
            if photos:
                dest = folder / f"stock{idx:02d}.jpg"
                data = await client.get(photos[0]["src"]["large2x"])
                if data.status_code == 200:
                    dest.write_bytes(data.content)
                    return dest
        except (httpx.HTTPError, ValueError, KeyError):
            return None
    return None


# ---------------- Video yasash ----------------
async def render_scene(i: int, scene: dict[str, Any], folder: Path, size: tuple[int, int], orientation: str,
                       voice: str, background: str, ctx) -> Path:
    w, h = size
    narration = (scene.get("narration") or scene.get("text") or "").strip()
    if not narration:
        raise ToolError(f"{i + 1}-sahnada diktor matni (narration) yo'q.")
    audio = folder / f"ovoz{i:02d}.mp3"
    if voice.lower().startswith("ovozxona"):
        # Foydalanuvchining o'z klonlangan ovozi (lokal Ovozxona studiyasi). So'z vaqtlari yo'q —
        # subtitrlar matn uzunligiga qarab taqsimlanadi.
        from ..integrations import ovozxona

        cyr = sum(1 for ch in narration if "а" <= ch.lower() <= "я")
        lang = "ru" if cyr > len(narration) * 0.3 else "uz"
        mode = settings.get("integrations", "ovozxona", "video_mode") or "expressive"
        try:
            await ovozxona.speak(narration, audio, voice=voice.partition(":")[2], lang=lang, mode=mode,
                                 progress=ctx.progress if ctx else None)
        except ovozxona.OvozxonaError as exc:
            raise ToolError(str(exc)) from exc
        words: list[tuple[float, float, str]] = []
    else:
        words = await tts_with_words(narration, voice, audio)
    dur = duration_of(await probe(audio)) or max(2.0, len(narration) / 14)
    total = dur + 0.35
    title_png = folder / f"title{i:02d}.png"
    if scene.get("chapter") and scene.get("text"):  # bob kartasi: butun ekran, katta sarlavha (hujjatli film uslubi)
        await asyncio.to_thread(draw_chapter_card, title_png, size, str(scene["text"]))
    elif "SUBSCRIBE" in str(scene.get("text") or "").upper():  # obuna chaqiruvi — qizil tugma grafikasi
        await asyncio.to_thread(draw_subscribe, title_png, size, str(scene["text"]))
    else:
        await asyncio.to_thread(draw_title, title_png, size, "" if scene.get("lower") else str(scene.get("text") or ""))
    caps = caption_chunks(words, dur, narration) if scene.get("subtitles", True) else []
    cap_pngs = []
    for j, (_, _, txt) in enumerate(caps):
        cp = folder / f"cap{i:02d}_{j:02d}.png"
        await asyncio.to_thread(draw_caption, cp, size, txt)
        cap_pngs.append(cp)

    media: Path | None = None
    user_media = (scene.get("media") or "").strip()
    if user_media:
        media = resolve(user_media)
        if not media.exists():
            raise ToolError(f"Fayl topilmadi: {media}")
    elif background in ("auto", "stock") and pexels_key():
        media = await pexels_media(scene.get("keywords") or scene.get("text") or narration[:40], orientation,
                                   folder, i)
    is_video = media is not None and media.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv", ".avi")
    frames = int(total * FPS)
    inputs: list[str] = []
    if is_video:
        if scene.get("media_start"):  # arxiv videoning kerakli lavhasidan boshlash
            inputs += ["-ss", f"{float(scene['media_start']):.2f}"]
        hold = bool(scene.get("hold_last"))  # animatsion chizma: oxirgi kadrda to'xtaydi, qaytadan boshlanmaydi
        inputs += (["-i", str(media)] if hold else ["-stream_loop", "-1", "-i", str(media)])
        pad = f",tpad=stop_mode=clone:stop_duration={total + 1:.2f}" if hold else ""
        grade = GRADE if scene.get("documentary") else "eq=brightness=-0.06:saturation=1.05"
        base = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={FPS},setsar=1,"
                f"{grade}{pad}[bg]")
    else:
        if media is None:
            media = folder / f"bg{i:02d}.png"
            await asyncio.to_thread(draw_gradient, media, size, i + len(narration))
        inputs += ["-i", str(media)]
        # Har sahnada boshqacha «kamera harakati» — bir xil zoom AI-videoga o'xshatadi
        n = max(frames, 1)
        motions = [
            ("min(zoom+0.0008,1.14)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),                      # yaqinlashish
            ("if(eq(on,1),1.14,max(zoom-0.0008,1))", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),     # uzoqlashish
            ("1.14", f"(iw-iw/zoom)*on/{n}", "ih/2-(ih/zoom/2)"),                                  # chapdan o'ngga
            ("1.14", f"(iw-iw/zoom)*(1-on/{n})", "ih/2-(ih/zoom/2)"),                              # o'ngdan chapga
            ("min(zoom+0.0008,1.14)", "iw/3-(iw/zoom/3)", "ih/3-(ih/zoom/3)"),                    # yuqori chapga
            ("1.12", "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*(1-on/{n})"),                              # pastdan yuqoriga
        ]
        grade = GRADE if scene.get("documentary") else "eq=brightness=-0.04:contrast=1.06"

        def ken(src: str, mi: int, label: str) -> str:
            z, x, y = motions[mi % len(motions)]
            return (f"[{src}]scale={int(w * 1.15)}:{int(h * 1.15)}:force_original_aspect_ratio=increase,"
                    f"crop={int(w * 1.15)}:{int(h * 1.15)},zoompan=z='{z}':x='{x}':y='{y}'"
                    f":d={frames}:s={w}x{h}:fps={FPS},setsar=1,{grade}[{label}]")

        mi = int(scene["motion"]) if scene.get("motion") is not None else i * 7 + len(narration)
        if scene.get("documentary") and media.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            media = await asyncio.to_thread(prep_still, media, size)
            inputs[-1] = str(media)
        extra: list[Path] = []  # B-roll: sahna ichida 2-3 kadr — tasvir ~4 s da yangilanadi (B1M uslubi)
        for key in ("media2", "media3"):
            if scene.get(key):
                mp = resolve(str(scene[key]))
                if mp.exists():
                    extra.append(await asyncio.to_thread(prep_still, mp, size) if scene.get("documentary") else mp)
        extra = extra[:max(0, int(total // 3.6) - 1)]  # har kadr kamida ~3.6 s tursin
        if extra:
            n_shots = len(extra) + 1
            same = scene.get("motion") is not None
            parts_v = [ken("0:v", mi, "bg0")] + [ken(f"MEDIA{k + 2}", mi if same else mi + 3 * (k + 1), f"bg{k + 1}")
                                                for k in range(len(extra))]
            prev = "bg0"
            for k in range(len(extra)):
                nxt = "bg" if k == len(extra) - 1 else f"x{k}"
                parts_v.append(f"[{prev}][bg{k + 1}]xfade=transition=fade:duration=0.4:"
                               f"offset={total * (k + 1) / n_shots:.2f}[{nxt}]")
                prev = nxt
            base = ";".join(parts_v)
        else:
            base = ken("0:v", mi, "bg")
        media2 = extra or None
    inputs += ["-i", str(audio), "-i", str(title_png)]
    for cp in cap_pngs:
        inputs += ["-i", str(cp)]
    if not is_video and media2:  # qo'shimcha kadrlar kirishi — oxirida, raqami shu yerda ma'lum bo'ladi
        for k, mp in enumerate(media2):
            base = base.replace(f"[MEDIA{k + 2}]", f"[{3 + len(cap_pngs) + k}:v]")
            inputs += ["-i", str(mp)]
        cap_offset = len(media2)
    else:
        cap_offset = 0
    if scene.get("chapter") and scene.get("text"):  # karta 2.2 s turadi, keyin yumshoq yo'qoladi
        chain = [base, f"[2:v]format=rgba,fade=t=out:st=1.8:d=0.5:alpha=1[ch];[bg][ch]overlay=0:0:enable='lt(t,2.4)'[v0]"]
    else:
        chain = [base, "[bg][2:v]overlay=0:0[v0]"]
    last = "v0"
    for j, (start, end, _) in enumerate(caps):
        nxt = f"v{j + 1}"
        chain.append(f"[{last}][{3 + j}:v]overlay=0:0:enable='between(t,{start:.2f},{end:.2f})'[{nxt}]")
        last = nxt
    nin = 3 + len(cap_pngs) + cap_offset
    if scene.get("lower"):  # ism/joy/sana yozuvi (hujjatli filmdagidek), sahna boshida 4 soniya
        lp = folder / f"lower{i:02d}.png"
        await asyncio.to_thread(draw_lower_third, lp, size, str(scene["lower"]))
        inputs += ["-loop", "1", "-t", f"{total:.2f}", "-i", str(lp)]
        end = min(total - 0.2, 4.8)
        chain.append(f"[{nin}:v]format=rgba,fade=t=in:st=0.4:d=0.4:alpha=1,"
                     f"fade=t=out:st={end - 0.4:.2f}:d=0.4:alpha=1[lt];"
                     f"[{last}][lt]overlay=0:0:enable='between(t,0.4,{end:.2f})'[vl]")
        last = "vl"
        nin += 1
    sfx: list[tuple[Path, float, float]] = []  # (fayl, vaqt, balandlik)
    if scene.get("_whoosh"):
        sfx.append((SFX_DIR / "whoosh.wav", 0.0, 0.45))
    if scene.get("_boom"):  # qulash/portlash so'zi aytilgan lahzada — gumburlash
        t = 0.3
        for ws, _we, wt in words:
            if BOOM_WORDS.search(wt):
                t = max(0.0, ws - 0.1)
                break
        sfx.append((SFX_DIR / "boom.wav", t, 0.6))
    if sfx:
        ensure_sfx()
        chain.append(f"[1:a]{VOICE_FX}apad=pad_dur=0.35,aresample=44100[va]")
        mix = ["[va]"]
        for k, (fp, t, vol) in enumerate(sfx):
            inputs += ["-i", str(fp)]
            ms = int(t * 1000)
            chain.append(f"[{nin}:a]aresample=44100,volume={vol},adelay={ms}|{ms}[s{k}]")
            mix.append(f"[s{k}]")
            nin += 1
        chain.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0[a]")
    else:
        chain.append(f"[1:a]{VOICE_FX}apad=pad_dur=0.35,aresample=44100[a]")
    out = folder / f"sahna{i:02d}.mp4"
    await run_ffmpeg(inputs + [
        "-filter_complex", ";".join(chain), "-map", f"[{last}]", "-map", "[a]", "-t", f"{total:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "44100", str(out)])
    if ctx:
        await ctx.progress(f"Video: {i + 1}-sahna tayyor")
    return out


@tool(
    "make_video", "Video yasash",
    "Create a finished video (Reels/Shorts/TikTok or YouTube) from a script: AI voice-over (Uzbek/Russian/English), "
    "background (stock footage from Pexels if connected, user's own photo/video, or animated gradient), title text "
    "and word-synced subtitles; optional background music. Write a strong hook in scene 1. "
    "Each scene: text = short on-screen headline (max ~8 words), narration = what the voice says (1-3 sentences), "
    "keywords = English stock-footage search words, media = optional path to the user's image/video.",
    params(
        ["title", "scenes"],
        title=P("string"),
        scenes=P("array", items={"type": "object", "properties": {
            "text": {"type": "string"}, "narration": {"type": "string"}, "keywords": {"type": "string"},
            "media": {"type": "string"}}, "required": ["narration"]}),
        orientation=P("string", enum=["vertical", "horizontal", "square"]),
        voice=P("string", "ovozxona:<voice name> = the user's OWN cloned voice (Uzbek/Russian, slow but natural) | "
                          "uz-UZ-SardorNeural | uz-UZ-MadinaNeural | ru-RU-DmitryNeural | ru-RU-SvetlanaNeural | "
                          "en-US-AndrewNeural | en-GB-RyanNeural | kokoro:af_heart / kokoro:am_michael / kokoro:bm_george = "
                          "BEST natural English voices (local, free) — prefer them for English videos | "
                          "chatterbox:0.6 = most expressive English voice (0.25-1.0 emotion), but ~10x slower"),
        background=P("string", enum=["auto", "stock", "gradient"]),
        music=P("string", "Path to a music file the user owns (optional)"),
        music_volume=P("number", "0.05..0.5, default 0.12"),
        effects=P("boolean", "Professional montage: smooth transitions, whoosh/impact sound effects (default true)"),
    ),
    timeout=2400,
)
async def make_video(title: str, scenes: list[dict[str, Any]], orientation: str = "vertical", voice: str = "",
                     background: str = "auto", music: str = "", music_volume: float = 0.12, effects: bool = True,
                     ctx=None) -> str:
    if not scenes:
        raise ToolError("Kamida bitta sahna kerak.")
    if len(scenes) > 30:
        raise ToolError("Juda ko'p sahna (30 tagacha).")
    orientation = orientation if orientation in SIZES else "vertical"
    size = SIZES[orientation]
    voice = voice or config.DEFAULT_VOICE
    folder = config.WORKSPACE / "videolar" / f"{datetime.now():%Y-%m-%d-%H%M}-{slug(title)}"
    work = folder / "ish"
    work.mkdir(parents=True, exist_ok=True)
    if ctx:
        await ctx.progress(f"Video yasalmoqda: {len(scenes)} sahna…")
    sem = asyncio.Semaphore(2)
    scenes = [dict(sc) for sc in scenes]
    if effects:
        plan_effects(scenes)

    async def one(i: int, sc: dict[str, Any]) -> Path:
        async with sem:
            return await render_scene(i, sc, work, size, orientation, voice, background, ctx)

    parts = await asyncio.gather(*(one(i, sc) for i, sc in enumerate(scenes)))
    joined = work / "joined.mp4"
    if effects:
        if ctx:
            await ctx.progress("Montaj: sahnalar o'tishlar bilan ulanmoqda…")
        await join_with_transitions(list(parts), scenes, joined)
    else:
        listing = work / "list.txt"
        listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
        await run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)])
    final = folder / f"{slug(title)}.mp4"
    if music:
        mpath = resolve(music)
        if not mpath.exists():
            raise ToolError(f"Musiqa fayli topilmadi: {mpath}")
        vol = max(0.02, min(float(music_volume or 0.12), 0.8))
        jd = duration_of(await probe(joined))
        fades = f"afade=t=in:d=1.5,afade=t=out:st={max(0.0, jd - 2.5):.2f}:d=2.5," if jd > 8 else ""
        # musiqa diktor gapirganda o'zi pasayadi (sidechain «ducking»), pauzalarda ko'tariladi;
        # yakuniy balandlik YouTube me'yori: -14 LUFS
        await run_ffmpeg(["-i", str(joined), "-stream_loop", "-1", "-i", str(mpath), "-filter_complex",
                          f"[0:a]asplit=2[vo][sc];[1:a]atrim=0:{jd + 1:.2f},{fades}volume={vol * 1.6:.3f}[m0];"
                          "[m0][sc]sidechaincompress=threshold=0.015:ratio=7:attack=40:release=600:makeup=1[m];"
                          "[vo][m]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
                          "loudnorm=I=-14:TP=-1.0:LRA=11,aresample=44100[a]",
                          "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                          "-shortest", str(final)])
    else:
        shutil.move(str(joined), final)
    info = await probe(final)
    dur = duration_of(info)
    thumb = folder / "muqova.jpg"
    try:
        await run_ffmpeg(["-ss", f"{min(1.0, dur / 2):.2f}", "-i", str(final), "-frames:v", "1", str(thumb)], 60)
    except ToolError:
        pass
    shutil.rmtree(work, ignore_errors=True)
    credit = " Stok videolar: Pexels." if background in ("auto", "stock") and pexels_key() else ""
    return (f"Video tayyor: {final}\nHavola: {public_url(final)}\nDavomiyligi: {dur:.1f} s, "
            f"o'lcham: {size[0]}x{size[1]}, sahnalar: {len(scenes)}.{credit}\nMuqova: {thumb}")


@tool(
    "edit_video", "Videoni tahrirlash",
    "Edit an existing video/audio with ffmpeg. op: cut (start,end like 00:00:05), compress (quality: telegram|720p|"
    "1080p), to_vertical, to_horizontal, to_square, extract_audio, add_music (music, volume), merge (inputs list), "
    "speed (factor 0.5..2), mute, thumbnail (start), info.",
    params(["op", "input"], op=P("string", enum=["cut", "compress", "to_vertical", "to_horizontal", "to_square",
                                                  "extract_audio", "add_music", "merge", "speed", "mute",
                                                  "thumbnail", "info"]),
           input=P("string"), output=P("string"), start=P("string"), end=P("string"),
           quality=P("string"), music=P("string"), volume=P("number"), factor=P("number"),
           inputs=P("array", items={"type": "string"})),
    timeout=1800,
)
async def edit_video(op: str, input: str, output: str = "", start: str = "", end: str = "",  # noqa: A002
                     quality: str = "telegram", music: str = "", volume: float = 0.15, factor: float = 1.0,
                     inputs: list[str] | None = None, ctx=None) -> str:
    src = resolve(input)
    if not src.exists():
        raise ToolError(f"Fayl topilmadi: {src}")
    stem = src.stem
    ext = ".mp3" if op == "extract_audio" else ".jpg" if op == "thumbnail" else ".mp4"
    dest = resolve(output) if output else config.WORKSPACE / "videolar" / f"{stem}-{op}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    venc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-b:a", "160k"]
    if op == "info":
        info = await probe(src)
        return json.dumps(info, ensure_ascii=False)
    if op == "cut":
        args = ["-i", str(src)] + (["-ss", start] if start else []) + (["-to", end] if end else []) + venc
    elif op == "compress":
        h = {"telegram": 720, "720p": 720, "1080p": 1080}.get(quality, 720)
        crf = "28" if quality == "telegram" else "24"
        args = ["-i", str(src), "-vf", f"scale=-2:'min({h},ih)'", "-c:v", "libx264", "-preset", "slow", "-crf", crf,
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"]
    elif op in ("to_vertical", "to_horizontal", "to_square"):
        w, h = SIZES[op.split("_")[1]]
        vf = (f"split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=20:5[bg];"
              f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
        args = ["-i", str(src), "-vf", vf] + venc
    elif op == "extract_audio":
        args = ["-i", str(src), "-vn", "-c:a", "libmp3lame", "-q:a", "2"]
    elif op == "add_music":
        m = resolve(music)
        if not m.exists():
            raise ToolError(f"Musiqa topilmadi: {m}")
        vol = max(0.02, min(float(volume or 0.15), 1.0))
        args = ["-i", str(src), "-stream_loop", "-1", "-i", str(m), "-filter_complex",
                f"[1:a]volume={vol}[m];[0:a][m]amix=inputs=2:duration=first[a]", "-map", "0:v", "-map", "[a]",
                "-c:v", "copy", "-c:a", "aac", "-shortest"]
    elif op == "merge":
        files = [src] + [resolve(x) for x in (inputs or [])]
        missing = [str(f) for f in files if not f.exists()]
        if missing:
            raise ToolError("Topilmadi: " + ", ".join(missing))
        n = len(files)
        args = []
        for f in files:
            args += ["-i", str(f)]
        w, h = (await _first_size(files[0])) or (1080, 1920)
        prep = ";".join(f"[{k}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
                        f"setsar=1,fps={FPS}[v{k}];[{k}:a]aresample=44100[a{k}]" for k in range(n))
        cat = "".join(f"[v{k}][a{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
        args += ["-filter_complex", prep + ";" + cat, "-map", "[v]", "-map", "[a]"] + venc
    elif op == "speed":
        f = max(0.5, min(float(factor or 1.0), 2.0))
        args = ["-i", str(src), "-filter_complex", f"[0:v]setpts=PTS/{f}[v];[0:a]atempo={f}[a]", "-map", "[v]",
                "-map", "[a]"] + venc
    elif op == "mute":
        args = ["-i", str(src), "-an", "-c:v", "copy"]
    elif op == "thumbnail":
        args = ["-ss", start or "00:00:01", "-i", str(src), "-frames:v", "1"]
    else:
        raise ToolError(f"Noma'lum amal: {op}")
    await run_ffmpeg(args + [str(dest)], timeout=1700)
    info = await probe(dest)
    return f"Tayyor: {dest}\nHavola: {public_url(dest)}\nDavomiyligi: {duration_of(info):.1f} s"


async def _first_size(path: Path) -> tuple[int, int] | None:
    info = await probe(path)
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and s.get("width"):
            return int(s["width"]) // 2 * 2, int(s["height"]) // 2 * 2
    return None


@tool(
    "text_to_speech", "Ovoz yozish",
    "Turn text into an MP3 voice-over file (free Microsoft neural voices, Uzbek/Russian/English; for English the "
    "most natural are local Kokoro voices: kokoro:af_heart, kokoro:am_michael, kokoro:bm_george).",
    params(["text"], text=P("string"), voice=P("string"), rate=P("string", "e.g. +10% or -10%"),
           output=P("string")),
    timeout=180,
)
async def text_to_speech(text: str, voice: str = "", rate: str = "+0%", output: str = "", ctx=None) -> str:
    dest = resolve(output) if output else config.WORKSPACE / "videolar" / f"ovoz-{datetime.now():%Y%m%d-%H%M%S}.mp3"
    dest.parent.mkdir(parents=True, exist_ok=True)
    await tts_with_words(text, voice or config.DEFAULT_VOICE, dest, rate=rate or "+0%")
    return f"Ovoz fayli: {dest}\nHavola: {public_url(dest)}"


@tool(
    "stock_media", "Stok rasm/video",
    "Download free stock photos or videos from Pexels by English keywords (needs free Pexels key).",
    params(["query"], query=P("string"), kind=P("string", enum=["video", "photo"]),
           orientation=P("string", enum=["vertical", "horizontal", "square"]), count=P("integer")),
    available=lambda: bool(pexels_key()), timeout=180,
)
async def stock_media(query: str, kind: str = "video", orientation: str = "vertical", count: int = 3,
                      ctx=None) -> str:
    folder = config.WORKSPACE / "yuklamalar" / f"pexels-{slug(query)}"
    folder.mkdir(parents=True, exist_ok=True)
    orient = {"vertical": "portrait", "horizontal": "landscape", "square": "square"}.get(orientation, "portrait")
    url = "https://api.pexels.com/videos/search" if kind == "video" else "https://api.pexels.com/v1/search"
    saved = []
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        r = await client.get(url, params={"query": query, "orientation": orient, "per_page": max(1, min(count, 10))},
                             headers={"Authorization": pexels_key()})
        if r.status_code != 200:
            raise ToolError(f"Pexels xatosi: HTTP {r.status_code}")
        data = r.json()
        items = data.get("videos" if kind == "video" else "photos", [])
        for n, it in enumerate(items[:count]):
            if kind == "video":
                files = sorted((f for f in it.get("video_files", []) if f.get("file_type") == "video/mp4"),
                               key=lambda f: abs((f.get("height") or 0) - 1080))
                if not files:
                    continue
                link, ext = files[0]["link"], ".mp4"
            else:
                link, ext = it["src"]["large2x"], ".jpg"
            content = (await client.get(link)).content
            dest = folder / f"{n + 1:02d}{ext}"
            dest.write_bytes(content)
            saved.append(f"{dest} (muallif: {it.get('user', {}).get('name') or it.get('photographer', '')})")
    return "Yuklandi (Pexels):\n" + "\n".join(saved) if saved else "Hech narsa topilmadi."


@tool(
    "analyze_image", "Rasmni ko'rish",
    "Look at an image file (screenshot, photo, chart, document scan) and answer a question about it.",
    params(["path"], path=P("string"), question=P("string")),
    timeout=120,
)
async def analyze_image(path: str, question: str = "Bu rasmda nima bor? Batafsil tasvirlab ber.", ctx=None) -> str:
    p = resolve(path)
    if not p.exists():
        raise ToolError(f"Rasm topilmadi: {p}")
    if p.stat().st_size > 15 * 1024 * 1024:
        raise ToolError("Rasm juda katta (15 MB dan oshmasin).")
    return await router.describe_image(str(p), question)
