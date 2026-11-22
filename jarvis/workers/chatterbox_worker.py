"""Chatterbox ovoz ishchisi (.venv-tts muhitida). Kirish: JSON fayl {"items": [{"text", "out"}], "exaggeration", "cfg"}.
Har bir gap uchun wav yozadi. Jarvis asosiy muhitiga og'ir PyTorch kerak bo'lmasligi uchun alohida jarayon."""
import json
import sys
import time

import torch
import torchaudio as ta
from chatterbox.tts import ChatterboxTTS

torch.set_num_threads(max(1, torch.get_num_threads()))
job = json.load(open(sys.argv[1], encoding="utf-8"))
t0 = time.time()
model = ChatterboxTTS.from_pretrained(device="cpu")
print(f"model {time.time() - t0:.1f}s", flush=True)
for it in job["items"]:
    t = time.time()
    wav = model.generate(it["text"], audio_prompt_path=job.get("voice_ref"),
                         exaggeration=job.get("exaggeration", 0.5), cfg_weight=job.get("cfg", 0.5))
    ta.save(it["out"], wav, model.sr)
    print(f"ok {it['out']} {wav.shape[-1] / model.sr:.1f}s audio in {time.time() - t:.1f}s", flush=True)
