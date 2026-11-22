"""Jarvis egasiga Telegram orqali QO'NG'IROQ qiladi va hisobotni ovozda aytadi (bepul).

Qanday ishlaydi:
1. Jarvisning ALOHIDA Telegram akkaunti (ikkinchi SIM) egasiga qo'ng'iroq qiladi (py-tgcalls, GitHub).
2. Ko'tarilgach so'raydi: «Hisobotni o'zbek tilida beraymi yoki rus tilida?» (ikki tilda).
3. Egasining javobini yozib oladi → matnga aylantiradi (Groq Whisper, bepul) → tilni aniqlaydi.
4. Hisobotni o'sha tilga o'giradi va ovozda aytadi (edge-tts: o'zbek — Sardor, rus — Dmitriy), so'ng go'shakni qo'yadi.
Ko'tarilmasa yoki xato bo'lsa — hisobot matn bo'lib yuboriladi (hech narsa yo'qolmaydi).

Sessiya faqat shu kompyuterda: data/telegram_caller.session. Kod va 2 bosqichli parol saqlanmaydi.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from pathlib import Path
from typing import Any

from .. import config, settings

log = logging.getLogger("jarvis.caller")
SESSION = config.DATA / "telegram_caller"
WORK = config.DATA / "calls"
VOICES = {"uz": "uz-UZ-SardorNeural", "ru": "ru-RU-DmitryNeural"}
ASK_UZ = "Assalomu alaykum, bu Jarvis. Hisobotni o'zbek tilida beraymi yoki rus tilida?"
ASK_RU = "Здравствуйте, это Джарвис. Отчёт рассказать на узбекском или на русском?"
RU_WORDS = re.compile(r"рус|russ|rus|ruscha|по-русски", re.I)
UZ_WORDS = re.compile(r"o['ʻ`’]?zbek|ozbek|узбек|uzbek|ўзбек", re.I)


class CallerError(Exception):
    pass


def cfg() -> dict[str, Any]:
    return settings.get("integrations", "telegram_caller") or {}


def _api() -> tuple[int, str]:
    """api_id/api_hash: o'zining maydonlari, bo'lmasa shaxsiy akkaunt bo'limidagisi (bitta ilova kaliti yetadi)."""
    c, u = cfg(), settings.get("integrations", "telegram_user") or {}
    api_id = str(c.get("api_id") or u.get("api_id") or "").strip()
    api_hash = str(c.get("api_hash") or u.get("api_hash") or "").strip()
    if not api_id or not api_hash:
        raise CallerError("api_id va api_hash kerak (my.telegram.org → API development tools).")
    try:
        return int(api_id), api_hash
    except ValueError as exc:
        raise CallerError("api_id faqat raqamlardan iborat bo'lishi kerak.") from exc


class Caller:
    def __init__(self) -> None:
        self.client = None
        self.calls = None
        self.me = None
        self._phone = ""
        self._hash: str | None = None
        self._lock = asyncio.Lock()
        self._call_lock = asyncio.Lock()
        self.last_error = ""

    # ---------- ulanish / kirish ----------
    def status_text(self) -> str:
        if self.me is not None:
            name = " ".join(x for x in (self.me.first_name, self.me.last_name) if x)
            return f"Kirilgan: {name}" + (f" (@{self.me.username})" if self.me.username else "")
        if self._hash:
            return "Kod yuborildi — ikkinchi akkauntga kelgan kodni kiriting"
        return "Kirilmagan" + (f" ({self.last_error})" if self.last_error else "")

    def connected(self) -> bool:
        return self.me is not None and self.client is not None and self.client.is_connected()

    async def _client(self):
        from telethon import TelegramClient

        if self.client is None:
            api_id, api_hash = _api()
            self.client = TelegramClient(str(SESSION), api_id, api_hash, device_model="Jarvis Caller",
                                         system_version="Windows", app_version="Jarvis 1.0")
        if not self.client.is_connected():
            await self.client.connect()
        return self.client

    async def ensure(self):
        """Sessiya bor bo'lsa ulanadi; py-tgcalls'ni ishga tushiradi."""
        async with self._lock:
            client = await self._client()
            if not await client.is_user_authorized():
                raise CallerError("Qo'ng'iroq akkaunti hali kirilmagan (Integratsiyalar → Jarvis qo'ng'irog'i).")
            if self.me is None:
                self.me = await client.get_me()
            if self.calls is None:
                from pytgcalls import PyTgCalls, filters
                from pytgcalls.types import ChatUpdate

                from .tg_answer import LISTENERS, feed

                calls = PyTgCalls(client)

                @calls.on_update(filters.stream_frame())
                async def _frames(_, update) -> None:  # egasining ovozi jonli — gapi tugashi bilan javob
                    feed(update)

                @calls.on_update(filters.chat_update(ChatUpdate.Status.LEFT_CALL))
                async def _left(_, update) -> None:
                    st = LISTENERS.get(int(update.chat_id))
                    if st:
                        st.ended = True

                @calls.on_update(filters.chat_update(ChatUpdate.Status.INCOMING_CALL))
                async def _incoming(_, update) -> None:  # egasi Jarvisning raqamiga qo'ng'iroq qildi
                    asyncio.create_task(self._owner_called(int(update.chat_id)))

                await calls.start()
                self.calls = calls
        return self.calls

    async def send_code(self) -> str:
        phone = str(cfg().get("phone", "")).strip().replace(" ", "")
        if not phone.startswith("+") or len(phone) < 10:
            raise CallerError("Jarvis akkauntining telefon raqamini to'liq yozing va saqlang (+998…).")
        async with self._lock:
            client = await self._client()
            if await client.is_user_authorized():
                self.me = await client.get_me()
                return self.status_text()
            sent = await client.send_code_request(phone)
        self._phone, self._hash = phone, sent.phone_code_hash
        return "Kod ikkinchi akkauntning Telegramiga yuborildi. Uni «Kod» maydoniga yozib, «Kirish» ni bosing."

    async def sign_in(self, code: str, password: str = "") -> str:
        from telethon.errors import PhoneCodeExpiredError, PhoneCodeInvalidError, SessionPasswordNeededError

        code = "".join(ch for ch in (code or "") if ch.isdigit())
        async with self._lock:
            client = await self._client()
            if not await client.is_user_authorized():
                if not self._hash:
                    raise CallerError("Avval «Kod yuborish» ni bosing.")
                try:
                    await client.sign_in(phone=self._phone, code=code, phone_code_hash=self._hash)
                except SessionPasswordNeededError:
                    if not password:
                        raise CallerError("2 bosqichli parol bor — «Parol» maydoniga yozib, yana «Kirish».") from None
                    await client.sign_in(password=password)
                except PhoneCodeInvalidError:
                    raise CallerError("Kod noto'g'ri.") from None
                except PhoneCodeExpiredError:
                    self._hash = None
                    raise CallerError("Kod eskirdi. «Kod yuborish» ni qayta bosing.") from None
            self._hash = None
            self.me = await client.get_me()
        return "✓ " + self.status_text()

    async def logout(self) -> str:
        async with self._lock:
            if self.client is not None:
                try:
                    if await self.client.is_user_authorized():
                        await self.client.log_out()
                finally:
                    await self.client.disconnect()
            self.client = self.calls = self.me = None
        return "Chiqildi."

    # ---------- qo'ng'iroq ----------
    async def _owner_id(self) -> int:
        target = str(cfg().get("owner", "")).strip()
        if not target:
            raise CallerError("Kimga qo'ng'iroq qilinsin? Egasining Telegram username yoki raqamini kiriting.")
        cached = getattr(self, "_owner_cache", None)
        if cached and cached[0] == target:
            return cached[1]
        # @username yoki +998… (raqam bo'yicha topish uchun egasi Jarvis akkauntining kontaktlarida bo'lishi kerak)
        entity = await self.client.get_entity(int(target) if target.isdigit() else target)
        self._owner_cache = (target, int(entity.id))
        return int(entity.id)

    async def send_to_owner(self, text: str = "", path: str = "") -> None:
        """Jarvisning ikkinchi akkauntidan egaga xabar yoki fayl (video) yuborish — bot ulanmagan bo'lsa zaxira yo'l."""
        if not self.connected():
            raise CallerError("Jarvisning Telegram akkaunti ulanmagan.")
        owner = await self._owner_id()
        if path:
            await self.client.send_file(owner, path, caption=text[:1000] or None, supports_streaming=True)
        else:
            await self.client.send_message(owner, text)

    async def listen_forever(self) -> None:
        """Fonda: sessiya bo'lsa ulanib turadi — egasi Jarvisning raqamiga qo'ng'iroq qilsa, ko'tariladi."""
        while True:
            try:
                if cfg().get("enabled") and Path(str(SESSION) + ".session").exists():
                    await self.ensure()
                    with contextlib.suppress(Exception):
                        await self._owner_id()
                    if self.client is not None and not self.client.is_connected():
                        await self.client.connect()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)[:200]
                log.debug("Qo'ng'iroq akkaunti ulanmadi: %s", exc)
            await asyncio.sleep(60)

    async def _owner_called(self, uid: int) -> None:
        """Egasi o'zi qo'ng'iroq qildi → Jarvis ko'tarib, savol-javob qiladi. Boshqalarning qo'ng'irog'i ko'tarilmaydi."""
        try:
            if uid != await self._owner_id():
                return
        except Exception:  # noqa: BLE001
            return
        if self._call_lock.locked():
            return
        from pytgcalls.types import CallConfig, MediaStream, RecordStream
        from pytgcalls.types.stream import AudioQuality

        from . import owner_voice as ov
        from .tg_answer import LISTENERS, _Call

        async with self._call_lock:
            st = _Call(uid)
            LISTENERS[uid] = st
            log.info("Egasi Jarvisga qo'ng'iroq qildi — ko'tarilmoqda")
            try:
                greet = WORK / "owner-greet.mp3"
                await _tts(ov.GREET["uz"], VOICES["uz"], greet)
                await self.calls.play(uid, MediaStream(str(greet), video_flags=MediaStream.Flags.IGNORE),
                                      CallConfig(timeout=30))
                await self.calls.record(uid, RecordStream(audio=True, audio_parameters=AudioQuality.LOW))
                await asyncio.sleep(_duration(greet) + 0.1)
                await ov.converse(self.calls, uid, st, "uz", context=_last_report(), first_wait=12.0)
            except Exception as exc:  # noqa: BLE001
                log.warning("Egasi bilan qo'ng'iroqda xato: %s", exc)
            finally:
                LISTENERS.pop(uid, None)
                with _quiet():
                    await self.calls.leave_call(uid)

    async def call_report(self, report_uz: str) -> str:
        """Egaga qo'ng'iroq: til so'raydi, shu tilda hisobot aytadi. Natija matni qaytadi."""
        global _LAST_REPORT
        _LAST_REPORT = report_uz
        await self._call_lock.acquire()  # bir vaqtda bitta qo'ng'iroq (suhbat fonda davom etsa — o'sha bo'shatadi)
        handed = False
        try:
            calls = await self.ensure()
            uid = await self._owner_id()
            from pytgcalls.types import CallConfig, MediaStream, RecordStream
            from pytgcalls.types.stream import AudioQuality

            from .tg_answer import LISTENERS, _Call, listen

            WORK.mkdir(parents=True, exist_ok=True)
            stamp = int(time.time())
            ask = WORK / f"ask-{stamp}.mp3"
            await _tts_pair(ask)  # keshdan — darhol
            # hisobot ovozini telefon jiringlab turgan paytda ikkala tilda ham oldindan tayyorlaymiz
            rep = {"uz": WORK / f"report-{stamp}-uz.mp3", "ru": WORK / f"report-{stamp}-ru.mp3"}

            async def _prep_ru() -> None:
                await _tts(await _translate_ru(report_uz), VOICES["ru"], rep["ru"])

            prep = {"uz": asyncio.create_task(_tts(report_uz, VOICES["uz"], rep["uz"])),
                    "ru": asyncio.create_task(_prep_ru())}
            audio_only = {"video_flags": MediaStream.Flags.IGNORE}
            st = _Call(uid)
            LISTENERS[uid] = st
            try:
                try:
                    await calls.play(uid, MediaStream(str(ask), **audio_only), CallConfig(timeout=45))
                except Exception as exc:  # noqa: BLE001 — ko'tarmadi / band / rad etdi
                    raise CallerError(f"Qo'ng'iroq ko'tarilmadi: {type(exc).__name__}") from exc
                await calls.record(uid, RecordStream(audio=True, audio_parameters=AudioQuality.LOW))
                await asyncio.sleep(_duration(ask) + 0.2)
                lang = ""
                for _attempt in range(2):
                    ans = await listen(st, max_wait=6.0, max_len=6.0, end_silence=0.6)
                    if st.ended:
                        return "Egasi go'shakni qo'ydi."
                    lang = await _detect_lang(ans) if ans else ""
                    if lang:
                        break
                    again = WORK / f"again-{stamp}.mp3"
                    await _tts_pair(again, short=True)
                    await calls.play(uid, MediaStream(str(again), **audio_only))
                    await asyncio.sleep(_duration(again) + 0.2)
                lang = lang or "uz"
                try:
                    await asyncio.wait_for(asyncio.shield(prep[lang]), 30)
                except Exception:  # noqa: BLE001 — tarjima/ovoz o'xshamadi: o'zbekchasi bilan
                    lang = "uz"
                    await prep["uz"]
                await calls.play(uid, MediaStream(str(rep[lang]), **audio_only))
                await asyncio.sleep(_duration(rep[lang]) + 0.3)
                if st.ended:
                    return "Hisobot aytildi, egasi go'shakni qo'ydi."

                # hisobotdan keyin — savol-javob. Fonda davom etadi: Jarvisning miyasi bo'sh qoladi va
                # egasining ovozli topshiriqlarini bajara oladi.
                async def _talk() -> None:
                    from . import owner_voice as ov

                    try:
                        await ov.say(calls, uid, ov.ASK_MORE[lang], lang)
                        await ov.converse(calls, uid, st, lang, context=report_uz, first_wait=7.0)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("Qo'ng'iroqdagi suhbatda xato: %s", exc)
                    finally:
                        LISTENERS.pop(uid, None)
                        with _quiet():
                            await calls.leave_call(uid)
                        self._call_lock.release()

                asyncio.create_task(_talk(), name="owner-call-talk")
                handed = True
                return (f"Qo'ng'iroq qilindi, hisobot {'o‘zbek' if lang == 'uz' else 'rus'} tilida aytildi; "
                        "egasi bilan telefonda suhbat davom etmoqda.")
            finally:
                for t in prep.values():
                    t.cancel()
                if not handed:
                    LISTENERS.pop(uid, None)
                    with _quiet():
                        await calls.leave_call(uid)
        finally:
            if not handed:
                self._call_lock.release()


_LAST_REPORT = ""


def _last_report() -> str:
    """Egasi o'zi qo'ng'iroq qilganda — oxirgi hisobot kontekst sifatida (u haqida so'rashi mumkin)."""
    return _LAST_REPORT


class _quiet:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return True  # xatoni yutadi


CACHE = WORK / "cache"


async def _tts(text: str, voice: str, out: Path) -> None:
    """Matn → ovoz. Tez: har urinish ko'pi bilan ~7 s (oldin 60 s kutardi); doimiy jumlalar keshdan olinadi."""
    import hashlib
    import shutil

    import edge_tts

    from ..speech import for_speech

    if voice.startswith("uz-"):   # o'zbek ovozi raqam va qisqartmani buzib o'qimasin
        text = for_speech(text, limit=4000)
    CACHE.mkdir(parents=True, exist_ok=True)
    key = CACHE / f"{hashlib.md5((voice + '|' + text).encode()).hexdigest()[:16]}.mp3"
    if key.exists() and key.stat().st_size > 1000:
        if key != out:
            shutil.copyfile(key, out)
        return
    # bepul ovoz serveri ba'zan bo'sh javob beradi yoki qotadi — tez qayta urinish, so'ng shu tilning ikkinchi ovozi
    backup = {"ru-RU-DmitryNeural": "ru-RU-SvetlanaNeural", "uz-UZ-SardorNeural": "uz-UZ-MadinaNeural",
              "en-US-GuyNeural": "en-US-JennyNeural"}
    last: Exception | None = None
    limit = max(6.0, len(text) / 25)  # uzun hisobotga ko'proq vaqt
    for attempt in range(4):
        v = voice if attempt < 2 else backup.get(voice, voice)
        try:
            await asyncio.wait_for(edge_tts.Communicate(text, v, receive_timeout=8).save(str(out)), limit)
            if out.exists() and out.stat().st_size > 1000:
                if len(text) < 300:  # qisqa jumlalar takrorlanadi — keshga
                    shutil.copyfile(out, key)
                return
        except Exception as exc:  # noqa: BLE001
            last = exc
        await asyncio.sleep(0.3)
    log.warning("edge-tts ishlamadi (%s) — Windows ichidagi ovoz ishlatiladi", last)
    await _sapi(text if voice.startswith("ru") else _uz_cyr(text), out)


_UZ = [("o'", "ў"), ("oʻ", "ў"), ("g'", "ғ"), ("gʻ", "ғ"), ("sh", "ш"), ("ch", "ч"), ("ng", "нг"), ("yo", "ё"),
       ("yu", "ю"), ("ya", "я"), ("ye", "е"), ("ts", "ц")]
_UZ1 = dict(zip("abdefghijklmnopqrstuvxyz'", "абдэфгҳижклмнопқрстувхйз ъ".replace(" ", "")))


def _uz_cyr(text: str) -> str:
    """O'zbek lotin → kirill: zaxira ovoz (ruscha Irina) o'zbekchani tushunarli o'qishi uchun."""
    out, i, low = [], 0, text.replace("’", "'").replace("`", "'")
    while i < len(low):
        two = low[i:i + 2]
        hit = next((c for l, c in _UZ if two.lower() == l), None)
        if hit:
            out.append(hit.upper() if two[0].isupper() else hit)
            i += 2
            continue
        ch = low[i]
        c = _UZ1.get(ch.lower())
        out.append((c.upper() if ch.isupper() else c) if c else ch)
        i += 1
    return "".join(out)


async def _sapi(text: str, out: Path) -> None:
    """Windows'ning o'z ovozi (Microsoft Irina, internet kerak emas) — zaxira."""
    from ..tools.media import run_ffmpeg

    wav = out.with_suffix(".wav")
    txt = out.with_suffix(".txt")
    txt.write_text(text, encoding="utf-8")
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'ru-RU' } | Select-Object -First 1; "
          "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; $s.Rate = 0; "
          f"$s.SetOutputToWaveFile('{wav}'); $s.Speak([IO.File]::ReadAllText('{txt}', [Text.Encoding]::UTF8)); $s.Dispose()")
    proc = await asyncio.create_subprocess_exec("powershell", "-NoProfile", "-Command", ps,
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    await asyncio.wait_for(proc.wait(), timeout=120)
    if not wav.exists():
        raise CallerError("Ovoz yasalmadi (internet ovozi ham, Windows ovozi ham ishlamadi).")
    await run_ffmpeg(["-i", str(wav), "-ar", "48000", str(out)], 60)
    wav.unlink(missing_ok=True)
    txt.unlink(missing_ok=True)


async def _tts_pair(out: Path, short: bool = False) -> None:
    """Ikki tilli savol: o'zbekcha + ruscha bitta faylga."""
    from ..tools.media import run_ffmpeg

    import shutil

    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / ("pair-short.mp3" if short else "pair-ask.mp3")
    if cached.exists() and cached.stat().st_size > 1000:  # savol har doim bir xil — bir marta yasaladi
        shutil.copyfile(cached, out)
        return
    uz, ru = out.with_suffix(".uz.mp3"), out.with_suffix(".ru.mp3")
    await asyncio.gather(
        _tts("Iltimos, «o'zbek» yoki «rus» deng." if short else ASK_UZ, VOICES["uz"], uz),
        _tts("Пожалуйста, скажите «узбекский» или «русский»." if short else ASK_RU, VOICES["ru"], ru))
    await run_ffmpeg(["-i", str(uz), "-i", str(ru), "-filter_complex",
                      "[0:a]apad=pad_dur=0.3[a];[a][1:a]concat=n=2:v=0:a=1[o]", "-map", "[o]", str(out)], 60)
    shutil.copyfile(out, cached)
    uz.unlink(missing_ok=True)
    ru.unlink(missing_ok=True)


def _duration(path: Path) -> float:
    import subprocess

    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              str(path)], capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return float(out.strip() or 3)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 4.0


def detect_lang_text(text: str) -> str:
    if RU_WORDS.search(text) and not UZ_WORDS.search(text):
        return "ru"
    if UZ_WORDS.search(text):
        return "uz"
    if re.search(r"[а-яё]", text, re.I) and not re.search(r"[ўқғҳ]", text, re.I):
        return ""  # ruscha gapirdi, lekin tilni aytmadi — qayta so'raymiz
    return ""


async def _detect_lang(path: Path) -> str:
    from ..llm import router

    if not path.exists() or path.stat().st_size < 2000:
        return ""
    try:
        text = await router.transcribe(str(path))
    except Exception as exc:  # noqa: BLE001
        log.warning("Javob matnga aylanmadi: %s", exc)
        return ""
    log.info("Egasi javobi: %s", text)
    return detect_lang_text(text)


async def _translate_ru(text: str) -> str:
    from ..llm import router

    try:
        res = await router.chat([{"role": "system", "content": "Translate the report into natural spoken Russian. "
                                  "Output only the translation."}, {"role": "user", "content": text}],
                                None, temperature=0.2, fast=True, first_token_timeout=8)
        return (res.text or "").strip() or text
    except Exception:  # noqa: BLE001
        return text


caller = Caller()


def connected() -> bool:
    return caller.connected() or Path(str(SESSION) + ".session").exists()


async def report(text_uz: str) -> str:
    """Hisobot: qo'ng'iroq yoqilgan bo'lsa — qo'ng'iroq; bo'lmasa yoki ko'tarilmasa — matn (Telegram)."""
    from . import telegram as tg

    if cfg().get("enabled") and Path(str(SESSION) + ".session").exists():
        try:
            res = await asyncio.wait_for(caller.call_report(text_uz), timeout=300)
            await tg.notify_owner("📞 " + res + "\n\n" + text_uz)
            return res
        except Exception as exc:  # noqa: BLE001
            log.warning("Qo'ng'iroq bo'lmadi: %s", exc)
            await tg.notify_owner(f"📞 Qo'ng'iroq bo'lmadi ({exc}). Hisobot:\n{text_uz}")
            return f"Qo'ng'iroq bo'lmadi: {exc}"
    await tg.notify_owner(text_uz)
    return "Hisobot matn bo'lib yuborildi."
