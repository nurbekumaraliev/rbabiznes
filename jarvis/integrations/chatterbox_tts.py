"""Chatterbox (Resemble AI, MIT) — ifodali, his-tuyg'uli inglizcha ovoz. Alohida .venv-tts muhitida ishlaydi.

Bu kompyuterda (faqat protsessor) sekin: 1 soniya ovoz ≈ 10–12 soniya. Shuning uchun ixtiyoriy:
videoda voice="chatterbox" yoki "chatterbox:0.6" (hayajon darajasi 0.25–1.0).
Ovozga Kokoro bilan bir xil Pedalboard ishlovi beriladi; so'z vaqtlari gap ichida harf soniga qarab taqsimlanadi.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import tempfile
from pathlib import Path

from .. import config

PY = config.ROOT / ".venv-tts" / "Scripts" / "python.exe"
WORKER = Path(__file__).resolve().parent.parent / "workers" / "chatterbox_worker.py"
GAP = 0.2
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ChatterboxError(Exception):
    pass


def available() -> bool:
    return PY.exists() and WORKER.exists()


async def speak_with_words(text: str, out: Path, exaggeration: float = 0.5) -> list[tuple[float, float, str]]:
    import numpy as np
    import soundfile as sf

    from ..tools.media import run_ffmpeg
    from .kokoro_tts import _sentences, master

    if not available():
        raise ChatterboxError("Chatterbox o'rnatilmagan (.venv-tts).")
    sents = _sentences(text)
    tmp = Path(tempfile.mkdtemp(prefix="cb-"))
    job = {"items": [{"text": s, "out": str(tmp / f"s{i:03d}.wav")} for i, s in enumerate(sents)],
           "exaggeration": max(0.25, min(float(exaggeration), 1.0)), "cfg": 0.45}
    (tmp / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    proc = await asyncio.create_subprocess_exec(str(PY), str(WORKER), str(tmp / "job.json"),
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                creationflags=NO_WINDOW)
    _, err = await asyncio.wait_for(proc.communicate(), timeout=60 + 40 * len(text.split()))
    chunks, words, t, sr = [], [], 0.0, 24000
    for it, sent in zip(job["items"], sents):
        p = Path(it["out"])
        if not p.exists():
            raise ChatterboxError("Chatterbox ovoz yaratmadi: " + err.decode("utf-8", "replace")[-300:])
        audio, sr = sf.read(str(p), dtype="float32")
        audio = audio if audio.ndim == 1 else audio.mean(axis=1)
        dur = len(audio) / sr
        toks = sent.split()
        total = sum(len(w) + 1 for w in toks) or 1
        pos = t
        for w in toks:
            wd = dur * (len(w) + 1) / total
            words.append((pos, pos + wd, w))
            pos += wd
        chunks += [audio, np.zeros(int(GAP * sr), dtype="float32")]
        t += dur + GAP
    wav = out.with_suffix(".wav")
    sf.write(str(wav), master(np.concatenate(chunks), sr), sr)
    if out.suffix.lower() != ".wav":
        await run_ffmpeg(["-i", str(wav), "-ar", "44100", "-b:a", "160k", str(out)], 300)
        wav.unlink(missing_ok=True)
    return words
