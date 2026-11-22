"""Kokoro — kompyuterning o'zida ishlaydigan, bepul va juda tabiiy inglizcha ovoz (Apache-2.0 model).

Model fayllari: data\\kokoro\\kokoro-v1.0.onnx va voices-v1.0.bin (github.com/thewh1teagle/kokoro-onnx).
Ovoz nomlari: af_heart (eng sifatli, ayol), am_michael, am_fenrir, am_puck (erkak), bm_george, bm_fable
(britaniya erkak), bf_emma (britaniya ayol) va boshqalar. Videoda: voice="kokoro:af_heart".
So'z vaqtlari: har bir gap alohida yaratiladi, gap ichida so'zlar harf soniga qarab taqsimlanadi.
"""
from __future__ import annotations

import asyncio
import re
import threading
from pathlib import Path

from .. import config

MODEL = config.DATA / "kokoro" / "kokoro-v1.0.onnx"
VOICES = config.DATA / "kokoro" / "voices-v1.0.bin"
DEFAULT = "af_heart"
GAP = 0.18  # gaplar orasidagi tanaffus (soniya)

_model = None
_lock = threading.Lock()


class KokoroError(Exception):
    pass


def available() -> bool:
    return MODEL.exists() and VOICES.exists()


def _get():
    global _model
    if _model is None:
        if not available():
            raise KokoroError("Kokoro modeli topilmadi (data\\kokoro). Inglizcha ovoz uchun edge ovozidan foydalaning.")
        from kokoro_onnx import Kokoro

        _model = Kokoro(str(MODEL), str(VOICES))
    return _model


def voices() -> list[str]:
    return sorted(_get().get_voices())


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    return [p for p in parts if p.strip()] or [text]


def _pauza(sent: str) -> float:
    """Gapdan keyingi tanaffus. Bir xil 0.18 soniya robotga o'xshatadi - odam gapning
    og'irligiga qarab to'xtaydi: savol va qisqa zarba gapdan keyin uzoqroq, vergulda deyarli yo'q."""
    s = sent.strip()
    if not s:
        return GAP
    oxiri = s[-1]
    if oxiri in "?!":
        return 0.42          # savol va zarba - javob o'ylanadigan joy
    if oxiri in ",;:":
        return 0.10          # fikr davom etmoqda
    if len(s.split()) <= 5:
        return 0.36          # qisqa gap ataylab aytilgan - yangrasin
    if len(s.split()) >= 28:
        return 0.26          # uzun gapdan keyin nafas
    return 0.20


def _synth(text: str, voice: str, speed: float):
    import numpy as np

    k = _get()
    lang = "en-gb" if voice.startswith("b") else "en-us"
    chunks, words, t = [], [], 0.0
    sr = 24000
    with _lock:  # ONNX sessiyasi bitta — navbat bilan
        for sent in _sentences(text):
            audio, sr = k.create(sent, voice=voice, speed=speed, lang=lang)
            dur = len(audio) / sr
            toks = sent.split()
            total_chars = sum(len(w) + 1 for w in toks) or 1
            pos = t
            for w in toks:
                wd = dur * (len(w) + 1) / total_chars
                words.append((pos, pos + wd, w))
                pos += wd
            pauza = _pauza(sent)   # tirik diktor har gapdan keyin bir xil to'xtamaydi
            chunks += [audio, np.zeros(int(pauza * sr), dtype=audio.dtype)]
            t += dur + pauza
    return master(np.concatenate(chunks), sr), sr, words


async def speak_with_words(text: str, voice: str, out: Path, speed: float = 1.0) -> list[tuple[float, float, str]]:
    """Matnni ovozga aylantiradi (mp3 yoki wav, out kengaytmasiga qarab) va so'z vaqtlarini qaytaradi."""
    import soundfile as sf

    from ..tools.media import run_ffmpeg

    voice = voice or DEFAULT
    if voice not in voices():
        raise KokoroError(f"Bunday Kokoro ovozi yo'q: {voice}. Mavjud: {', '.join(voices()[:12])}…")
    audio, sr, words = await asyncio.to_thread(_synth, text, voice, speed)
    wav = out.with_suffix(".wav")
    await asyncio.to_thread(sf.write, str(wav), audio, sr)
    if out.suffix.lower() != ".wav":
        await run_ffmpeg(["-i", str(wav), "-ar", "44100", "-b:a", "160k", str(out)], 120)
        wav.unlink(missing_ok=True)
    return words


def master(audio, sr: int):
    """Diktor ovozini «radio-hujjatli film» ovoziga yaqinlashtiradi (Spotify Pedalboard, mahalliy, bepul)."""
    try:
        from pedalboard import (Compressor, HighpassFilter, Limiter, LowShelfFilter, Pedalboard, PeakFilter,
                                Reverb)
    except ImportError:
        return audio
    import numpy as np

    board = Pedalboard([
        HighpassFilter(cutoff_frequency_hz=80),
        LowShelfFilter(cutoff_frequency_hz=180, gain_db=2.5, q=0.7),     # iliqlik
        PeakFilter(cutoff_frequency_hz=3200, gain_db=2.0, q=1.0),         # aniqlik (so'zlar ravshan)
        PeakFilter(cutoff_frequency_hz=7500, gain_db=-1.5, q=1.2),        # «s» tovushlarini yumshatish
        Compressor(threshold_db=-20, ratio=3, attack_ms=5, release_ms=120),
        Reverb(room_size=0.12, damping=0.6, wet_level=0.05, dry_level=0.95, width=0.6),
        Limiter(threshold_db=-1.5, release_ms=100),
    ])
    out = board(np.asarray(audio, dtype=np.float32).reshape(1, -1), sr)
    return out.reshape(-1)
