"""Shaxsiy Telegramingizga QO'NG'IROQ kelsa — Jarvis ko'taradi va sizning o'rningizga gaplashadi (bepul).

Qanday ishlaydi:
1. Qo'ng'iroq kelishi bilan Jarvis ko'taradi va o'zini tanishtiradi: «Men …ning yordamchisi Jarvisman».
2. Suhbatdoshni jonli eshitadi (py-tgcalls ovoz kadrlari), gapi tugaganini jimlikdan biladi.
3. Gapni matnga aylantiradi (Groq Whisper yoki Gemini) → javobni o'ylaydi → ovozda aytadi
   (edge-tts: o'zbek — Sardor, rus — Dmitriy, ingliz — Guy).
4. Suhbat tugagach go'shakni qo'yadi, yozuv Sotuvchi bo'limiga tushadi va sizga hisobot keladi.

Jarvisning o'z (ikkinchi) akkaunti va Telegram xizmat akkauntlarining qo'ng'iroqlari ko'tarilmaydi.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import time
import wave
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config, settings

log = logging.getLogger("jarvis.answer")
WORK = config.DATA / "calls"
VOICES = {"uz": "uz-UZ-SardorNeural", "ru": "ru-RU-DmitryNeural", "en": "en-US-GuyNeural"}
MAX_TURNS = 14
MAX_SECONDS = 420          # bitta qo'ng'iroq ko'pi bilan 7 daqiqa
MIN_SPEECH = 0.3           # shundan qisqa ovoz — gap emas (shovqin)
END_SILENCE = 0.9          # gapdan keyin shuncha jimlik — gap tugadi
STD_RATES = (8000, 16000, 24000, 32000, 44100, 48000, 96000)


def cfg() -> dict[str, Any]:
    return settings.get("integrations", "telegram_user") or {}


def _rms(data: bytes) -> float:
    try:
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            import audioop  # Python 3.12 da bor, tez

        return float(audioop.rms(data, 2))
    except Exception:  # noqa: BLE001
        from array import array

        a = array("h")
        a.frombytes(data[: len(data) // 2 * 2])
        return (sum(x * x for x in a) / max(1, len(a))) ** 0.5


class _Call:
    def __init__(self, uid: int) -> None:
        self.uid = uid
        self.buf = bytearray()
        self.listening = False
        self.voiced = 0.0
        self.last_voice = 0.0
        self.noise = 250.0
        self.ended = False
        self.frames_seen = 0
        self.first_frame = 0.0
        self.total_bytes = 0

    def rate(self) -> float:
        """Soniyasiga keladigan namunalar (o'lchab topiladi; o'lchanmaguncha 24 kHz deb olinadi)."""
        span = time.monotonic() - self.first_frame if self.first_frame else 0
        return self.total_bytes / 2 / span if span > 1.0 else 24000.0


LISTENERS: dict[int, _Call] = {}  # suhbat → eshitish holati (ko'targan va o'zimiz qilgan qo'ng'iroqlar uchun umumiy)


def feed(update) -> None:
    """py-tgcalls ovoz kadrlari → gap/jimlikni aniqlash."""
    st = LISTENERS.get(int(update.chat_id))
    if st is None:
        return
    for f in update.frames:
        data = f.frame
        if not data:
            continue
        st.frames_seen += 1
        if not st.first_frame:
            st.first_frame = time.monotonic()
        st.total_bytes += len(data)
        if not st.listening:
            continue
        rms = _rms(data)
        now = time.monotonic()
        if rms > max(450.0, st.noise * 3.0):
            st.voiced += len(data) / 2 / st.rate()
            st.last_voice = now
        else:
            st.noise = st.noise * 0.97 + rms * 0.03
        st.buf += data


async def listen(st: _Call, max_wait: float = 9.0, max_len: float = 25.0,
                 end_silence: float = END_SILENCE) -> Path | None:
    """Gap boshlanishini kutadi; gapdan keyin `end_silence` soniya jimlik bo'lishi bilan darhol qaytadi."""
    st.buf, st.voiced, st.last_voice = bytearray(), 0.0, 0.0
    t0 = time.monotonic()
    st.listening = True
    try:
        while not st.ended:
            await asyncio.sleep(0.05)
            now = time.monotonic()
            if st.voiced >= MIN_SPEECH and now - st.last_voice > end_silence:
                break
            if st.voiced < MIN_SPEECH and now - t0 > max_wait:
                return None
            if now - t0 > max_len:
                break
    finally:
        st.listening = False
    elapsed = max(0.5, time.monotonic() - t0)
    if st.ended or st.voiced < MIN_SPEECH or len(st.buf) < 4000:
        return None
    # kelgan baytlar soniga qarab haqiqiy tezlikni aniqlaymiz (kutubxona sozlamasiga bog'liq bo'lmasin)
    measured = st.rate() if st.first_frame else len(st.buf) / 2 / elapsed
    rate = min(STD_RATES, key=lambda r: abs(r - measured))
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / f"in-{st.uid}-{int(time.time() * 1000)}.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(st.buf))
    return out


class Answerer:
    def __init__(self) -> None:
        self.calls = None
        self.client = None
        self.me = None
        self.active: dict[int, _Call] = {}
        self.last_error = ""

    def owner(self) -> str:
        return (getattr(self.me, "first_name", "") or "egam").strip()

    # ---------- ulanish ----------
    async def attach(self, client, me) -> None:
        if self.calls is not None and self.client is client:
            return
        from pytgcalls import PyTgCalls, filters
        from pytgcalls.types import ChatUpdate

        self.client, self.me = client, me
        calls = PyTgCalls(client)

        @calls.on_update(filters.chat_update(ChatUpdate.Status.INCOMING_CALL))
        async def _incoming(_, update) -> None:
            asyncio.create_task(self._handle(int(update.chat_id)), name="incoming-call")

        @calls.on_update(filters.chat_update(ChatUpdate.Status.LEFT_CALL))
        async def _left(_, update) -> None:
            st = LISTENERS.get(int(update.chat_id))
            if st:
                st.ended = True

        @calls.on_update(filters.stream_frame())
        async def _frames(_, update) -> None:
            feed(update)

        await calls.start()
        self.calls = calls
        log.info("Kiruvchi qo'ng'iroqlarni ko'tarish tayyor (%s)", self.owner())
        asyncio.create_task(self._warm())  # salomlashuv oldindan tayyor tursin — tez ko'tarish uchun

    def detach(self) -> None:
        self.calls = self.client = self.me = None

    # ---------- gapirish ----------
    async def _say(self, uid: int, text: str, lang: str, first: bool = False, path: Path | None = None) -> None:
        from pytgcalls.types import MediaStream

        from .tg_caller import _duration, _tts

        if path is None:
            path = WORK / f"out-{uid}-{int(time.time() * 1000)}.mp3"
            await _tts(text, VOICES.get(lang, VOICES["uz"]), path)
        stream = MediaStream(str(path), video_flags=MediaStream.Flags.IGNORE)
        if first:
            from pytgcalls.types import CallConfig

            await self.calls.play(uid, stream, CallConfig(timeout=30))  # shu bilan qo'ng'iroq ko'tariladi
        else:
            await self.calls.play(uid, stream)
        await asyncio.sleep(_duration(path) + 0.15)

    async def _say_fast(self, uid: int, text: str, lang: str) -> None:
        """Javobni gaplarga bo'lib, hammasining ovozini BIRDANIGA yasaydi va birinchisi tayyor bo'lishi bilan
        gapira boshlaydi (keyingilari shu orada tayyor bo'ladi)."""
        from .tg_caller import _tts

        parts = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip()] or [text]
        stamp = int(time.time() * 1000)
        voice = VOICES.get(lang, VOICES["uz"])
        paths = [WORK / f"out-{uid}-{stamp}-{i}.mp3" for i in range(len(parts))]
        jobs = [asyncio.create_task(_tts(p, voice, path)) for p, path in zip(parts, paths)]
        for job, path in zip(jobs, paths):
            try:
                await job
            except Exception as exc:  # noqa: BLE001
                log.warning("Ovoz yasalmadi: %s", exc)
                continue
            await self._say(uid, "", lang, path=path)

    def _filler(self, lang: str, n: int) -> str:
        words = {"ru": ["Понял.", "Так.", "Хорошо."], "en": ["Got it.", "Okay.", "I see."]}.get(
            lang, ["Tushundim.", "Xo'p.", "Ha."])
        return words[n % len(words)]

    def _greeting_text(self) -> str:
        o = self.owner()
        return f"Assalomu alaykum! Men {o}ning yordamchisi Jarvisman. Eshitaman."

    async def _greeting_file(self) -> Path:
        from .tg_caller import _tts

        WORK.mkdir(parents=True, exist_ok=True)
        text = self._greeting_text()
        path = WORK / f"greet-{hashlib.md5(text.encode()).hexdigest()[:10]}.mp3"
        if not path.exists() or path.stat().st_size < 1000:
            await _tts(text, VOICES["uz"], path)
        return path

    async def _warm(self) -> None:
        """Salomlashuv va qisqa "Tushundim." kabi so'zlar oldindan tayyor tursin (keshga) — tez javob uchun."""
        from .tg_caller import _tts

        with contextlib.suppress(Exception):
            await self._greeting_file()
        for lang in ("uz", "ru"):
            for n in range(3):
                with contextlib.suppress(Exception):
                    await _tts(self._filler(lang, n), VOICES[lang], WORK / "fill-warm.mp3")

    # ---------- suhbat ----------
    async def _handle(self, uid: int) -> None:
        from .telegram_user import SERVICE_IDS, _caller_id

        if not cfg().get("answer_calls", True) or self.calls is None:
            return
        if uid in SERVICE_IDS or uid == _caller_id():
            return  # Jarvisning o'z akkaunti egasiga hisobot bilan qo'ng'iroq qilyapti — egasi o'zi ko'taradi
        if self.active:
            return  # bir vaqtda bitta suhbat
        from .. import office

        async with office.work("telefon", "Kiruvchi qo'ng'iroqqa javob bermoqda"):
            await self._handle_inner(uid)

    async def _handle_inner(self, uid: int) -> None:
        st = _Call(uid)
        self.active[uid] = st
        LISTENERS[uid] = st
        kb_task = asyncio.create_task(self._kb())  # bilim bazasi suhbat boshida bir marta, fonda
        name, username = "", ""
        with contextlib.suppress(Exception):
            ent = await self.client.get_entity(uid)
            name = " ".join(x for x in (getattr(ent, "first_name", ""), getattr(ent, "last_name", "")) if x)
            username = getattr(ent, "username", "") or ""
        log.info("Kiruvchi qo'ng'iroq: %s (%s) — Jarvis ko'taradi", name or uid, uid)
        transcript: list[tuple[str, str]] = []
        started = time.monotonic()
        try:
            from pytgcalls.types import RecordStream
            from pytgcalls.types.stream import AudioQuality

            greet = await self._greeting_file()
            await self._say(uid, "", "uz", first=True, path=greet)
            transcript.append(("bot", self._greeting_text()))
            await self.calls.record(uid, RecordStream(audio=True, audio_parameters=AudioQuality.LOW))
            history: list[dict[str, str]] = []
            silent, lang = 0, "uz"
            for turn in range(MAX_TURNS):
                if st.ended or time.monotonic() - started > MAX_SECONDS:
                    break
                wav = await listen(st, max_wait=8.0, end_silence=0.7)
                if st.ended:
                    break
                if wav is None:
                    silent += 1
                    if silent == 1 and st.frames_seen == 0:
                        log.warning("Qo'ng'iroqda suhbatdosh ovozi kelmayapti (kadr yo'q)")
                    if silent >= 3:
                        bye = self._bye(lang)
                        await self._say(uid, bye, lang)
                        transcript.append(("bot", bye))
                        break
                    nudge = {"ru": "Я вас слушаю, говорите, пожалуйста.",
                             "en": "I'm listening, please go ahead."}.get(lang, "Eshityapman, gapiravering.")
                    await self._say(uid, nudge, lang)
                    continue
                silent = 0
                t_end = time.monotonic()

                async def process(wav=wav, lang=lang):
                    said = await self._transcribe(wav)
                    if not said:
                        return "", None
                    kb = await kb_task if kb_task.done() else ""
                    return said, await self._think(history + [{"role": "user", "content": said}], name, lang, kb)

                job = asyncio.create_task(process())
                # javob 1 soniyada tayyor bo'lmasa — qisqa "Tushundim." deymiz: suhbatdosh kutib qolmaydi
                done, _ = await asyncio.wait({job}, timeout=1.0)
                if not done:
                    from .tg_caller import _tts

                    fill = WORK / f"out-{uid}-fill.mp3"
                    with contextlib.suppress(Exception):
                        await _tts(self._filler(lang, turn), VOICES.get(lang, VOICES["uz"]), fill)
                        await self._say(uid, "", lang, path=fill)
                said, thought = await job
                if not said or thought is None:
                    continue
                reply, lang, end = thought
                log.info("Qo'ng'iroq: javobga %.1f s ketdi", time.monotonic() - t_end)
                transcript.append(("customer", said))
                history.append({"role": "user", "content": said})
                history.append({"role": "assistant", "content": reply})
                transcript.append(("bot", reply))
                await self._say_fast(uid, reply, lang)
                if end:
                    break
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)[:200]
            log.warning("Qo'ng'iroq suhbatida xato: %s", exc)
        finally:
            with contextlib.suppress(Exception):
                await self.calls.leave_call(uid)
            self.active.pop(uid, None)
            LISTENERS.pop(uid, None)
            kb_task.cancel()
            self._cleanup()
        if transcript:
            with contextlib.suppress(Exception):
                from ..seller import seller

                await seller.call_finished("telegram_user", str(uid), name, username, transcript,
                                           int(time.monotonic() - started))

    def _bye(self, lang: str) -> str:
        o = self.owner()
        return {"ru": f"Я вас не слышу. Передам {o}, что вы звонили. До свидания!",
                "en": f"I can't hear you. I'll tell {o} you called. Goodbye!"}.get(
            lang, f"Sizni eshitmayapman. {o}ga qo'ng'iroq qilganingizni aytaman. Xayr!")

    async def _transcribe(self, wav: Path) -> str:
        from ..llm import router

        try:
            text = (await asyncio.wait_for(router.transcribe(str(wav)), 15)).strip()
        except Exception as exc:  # noqa: BLE001
            log.warning("Qo'ng'iroqdagi gap matnga aylanmadi: %s", exc)
            return ""
        text = text.removeprefix("🎤").strip()
        log.info("Qo'ng'iroqda aytildi: %s", text[:200])
        return text

    async def _kb(self) -> str:
        with contextlib.suppress(Exception):
            from . import notion_api

            return (await asyncio.wait_for(notion_api.knowledge_base(), 10))[:8000]
        return ""

    async def _think(self, history: list[dict[str, str]], caller_name: str, lang: str,
                     kb: str = "") -> tuple[str, str, bool]:
        from ..llm import router

        o = self.owner()
        system = f"""Sen — {o}ning shaxsiy yordamchisi Jarvissan (sun'iy intellekt). Hozir {o}ning Telegramiga
qo'ng'iroq qilgan odam bilan TELEFONDA OVOZLI gaplashyapsan, {o} o'rniga.

# Qoidalar
- Javobing ovozda o'qiladi: 1–2 qisqa, sodda gap. Markdown, ro'yxat, emoji, havola yo'q. Raqamlarni so'z bilan yoz.
- Javobning BOSHIGA til belgisini qo'y: [uz] yoki [ru] yoki [en] — suhbatdosh qaysi tilda gapirsa, o'sha tilda
  javob ber (o'zbekcha — lotin yozuvida).
- Kimligini, nima uchun qo'ng'iroq qilganini bilib ol; savoliga bilganingcha yordam ber.
- Ish, mahsulot, narx haqida faqat quyidagi bilim bazasidan gapir; bilmasang o'ylab topma — "{o}ga yetkazaman" de.
- {o} nomidan va'da berma: uchrashuv, pul, qarz, kelishuvga rozilik berma — "{o}ga yetkazaman, o'zi bog'lanadi" de.
- Odam deb o'zingni ko'rsatma; "robotmisiz?" desa — rostini ayt. {o}ning manzili, qayerdaligi, telefon raqami
  kabi shaxsiy ma'lumotini aytma. Parol, kod, karta raqami so'rama.
- [END] ni FAQAT suhbatdosh o'zi xayrlashganda ("xayr", "rahmat, bo'ldi", "до свидания") javob oxiriga qo'y.
  Aks holda suhbatni davom ettir: qisqa savol ber (masalan, yana nima yetkazay).

# Bilim bazasi
{kb or "(ulanmagan)"}

Qo'ng'iroq qilgan: {caller_name or "noma'lum"}. Hozirgi vaqt: {datetime.now():%Y-%m-%d %H:%M}"""
        try:
            res = await router.race([{"role": "system", "content": system}, *history[-12:]],
                                    temperature=0.5, hedge=2.0, total=12.0)
            text = (res.text or "").strip()
        except Exception as exc:  # noqa: BLE001
            log.warning("Qo'ng'iroqda javob o'ylab bo'lmadi: %s", exc)
            text = {"ru": f"[ru] Извините, связь плохая. Я передам {o}, что вы звонили. [END]",
                    "en": f"[en] Sorry, I'll tell {o} you called. [END]"}.get(
                lang, f"[uz] Uzr, hozir javob bera olmayapman. {o}ga qo'ng'iroq qilganingizni aytaman. [END]")
        m = re.match(r"\s*\[(uz|ru|en)\]\s*", text, re.I)
        if m:
            lang = m.group(1).lower()
            text = text[m.end():]
        elif re.search(r"[а-яё]", text, re.I) and not re.search(r"[ўқғҳ]", text, re.I):
            lang = "ru"
        end = "[END]" in text.upper()
        text = re.sub(r"\[\s*END\s*\]", "", text, flags=re.I)
        text = re.sub(r"[*_#`>\[\]]", "", text).strip() or "Tushundim."
        return text, lang, end

    def _cleanup(self) -> None:
        """Eski ovoz fayllari diskni to'ldirmasin (1 kundan eski in-/out- fayllar o'chadi)."""
        cutoff = time.time() - 86400
        for p in list(WORK.glob("in-*.wav")) + list(WORK.glob("out-*.mp3")):
            with contextlib.suppress(OSError):
                if p.stat().st_mtime < cutoff:
                    p.unlink()


answerer = Answerer()
