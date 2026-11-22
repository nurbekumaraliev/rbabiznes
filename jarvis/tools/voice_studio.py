"""Ovozxona (foydalanuvchining lokal ovoz studiyasi) vositalari."""
from __future__ import annotations

from datetime import datetime

from .. import config
from ..integrations import ovozxona
from . import P, ToolError, params, tool
from .files import resolve
from .media import public_url


def _out(name: str) -> object:
    return config.WORKSPACE / "ovozlar" / f"{datetime.now():%Y%m%d-%H%M%S}-{name}"


@tool(
    "cloned_voice_list", "Klon ovozlar",
    "List the user's own cloned voices in Ovozxona (their local voice studio).",
    available=ovozxona.reachable, timeout=30,
)
async def cloned_voice_list(ctx=None) -> str:
    items = await ovozxona.voices()
    if not items:
        return "Ovozxona'da hali ovoz yo'q."
    return "\n".join(f"- {v.get('name')} (id {v.get('id')}, namuna {v.get('duration')} s)" for v in items)


@tool(
    "cloned_voice_speak", "Klon ovozda gapirish",
    "Turn text into speech in the USER'S OWN cloned voice using Ovozxona (local, private, Uzbek or Russian only). "
    "mode: 'expressive' = natural (slow: ~5-7 min per 1 min of audio on this PC), 'fast' = draft quality "
    "(~1.5 min per minute, sounds more robotic). Use for voice-overs in the user's voice; for quick replies use "
    "text_to_speech instead.",
    params(["text"], text=P("string"), voice=P("string", "Voice name or id; empty = default/newest"),
           lang=P("string", enum=["uz", "ru"]), mode=P("string", enum=["expressive", "fast"]),
           speed=P("number", "0.5..2"), output=P("string", "Optional output path")),
    available=ovozxona.reachable, timeout=3600,
)
async def cloned_voice_speak(text: str, voice: str = "", lang: str = "uz", mode: str = "expressive",
                             speed: float = 1.0, output: str = "", ctx=None) -> str:
    if len(text) > 20000:
        raise ToolError("Matn juda uzun (20 000 belgigacha).")
    dest = resolve(output) if output else _out("klon")
    est = ovozxona.estimate_seconds(text, lang, mode, None)
    if ctx and est > 60:
        await ctx.progress(f"Ovozxona ishlayapti, taxminan {int(est // 60) + 1} daqiqa…")
    meta = await ovozxona.speak(text, dest, voice=voice, lang=lang, mode=mode, speed=speed,
                                progress=ctx.progress if ctx else None)
    path = meta["path"]
    return (f"Tayyor ({meta.get('voice_name')} ovozi, {meta.get('duration')} s): {path}\n"
            f"Havola: {public_url(resolve(path))}")


@tool(
    "cloned_voice_convert", "Ovozdan ovozga",
    "Convert speech in an audio/video file into the user's cloned voice (keeps intonation and pauses), via Ovozxona.",
    params(["input"], input=P("string", "Audio or video file path"), voice=P("string")),
    available=ovozxona.reachable, timeout=3600,
)
async def cloned_voice_convert(input: str, voice: str = "", ctx=None) -> str:  # noqa: A002
    src = resolve(input)
    if not src.exists():
        raise ToolError(f"Fayl topilmadi: {src}")
    meta = await ovozxona.convert(src, _out("ovozdan-ovozga"), voice=voice, progress=ctx.progress if ctx else None)
    return f"Tayyor: {meta['path']}\nHavola: {public_url(resolve(meta['path']))}"


@tool(
    "audio_denoise", "Shovqinni tozalash",
    "Remove background noise from a voice recording (neural RNNoise in Ovozxona). Returns a clean MP3.",
    params(["input"], input=P("string")),
    available=ovozxona.reachable, timeout=600,
)
async def audio_denoise(input: str, ctx=None) -> str:  # noqa: A002
    src = resolve(input)
    if not src.exists():
        raise ToolError(f"Fayl topilmadi: {src}")
    meta = await ovozxona.denoise(src, _out("toza"))
    return f"Tozalandi: {meta['path']}\nHavola: {public_url(resolve(meta['path']))}"
