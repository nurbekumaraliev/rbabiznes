"""Egasi bilan TELEFONDA ikki tomonlama suhbat (savol-javob va ovozli topshiriqlar).

- Jarvis hisobot bilan qo'ng'iroq qilganda: hisobotdan keyin "savolingiz bormi?" deb so'raydi va gaplashadi.
- Egasi Jarvisning raqamiga (ikkinchi akkaunt) qo'ng'iroq qilsa: Jarvis ko'tarib, xuddi shunday gaplashadi.
- Oddiy savolga darhol o'zi javob beradi; kompyuterda ish kerak bo'lsa (topish, yuborish, video, statistika…)
  topshiriqni Jarvisning asosiy miyasiga beradi va natijani ovozda aytadi (uzoq cho'zilsa — Telegramga yozadi).
Faqat egasining Telegram akkauntidan kelgan qo'ng'iroqqa javob beriladi.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from datetime import datetime
from pathlib import Path

from .tg_answer import WORK, VOICES, _Call, listen

log = logging.getLogger("jarvis.ownervoice")

ASK_MORE = {"uz": "Savolingiz yoki topshirig'ingiz bo'lsa, ayting.",
            "ru": "Если есть вопросы или поручения, говорите."}
GREET = {"uz": "Labbay, eshitaman.", "ru": "Да, слушаю."}
BYE = {"uz": "Xo'p, xayr!", "ru": "Хорошо, до свидания!"}
STILL = {"uz": "Hali ishlayapman, biroz kuting.", "ru": "Ещё работаю, секунду."}
LATER = {"uz": "Bu biroz vaqt oladi. Tugagach Telegramga yozib qo'yaman.",
         "ru": "Это займёт время. Когда закончу, напишу в Телеграм."}
FILL = {"uz": ["Tushundim.", "Xo'p.", "Ha."], "ru": ["Понял.", "Хорошо.", "Так."]}
GOODBYE_RE = re.compile(r"\b(xayr|hayr|bo'ldi rahmat|rahmat,? bo'ldi|gaplashamiz|до свидания|пока|всё,? спасибо)\b", re.I)


def _lang_of(text: str, fallback: str) -> str:
    if re.search(r"[а-яё]", text, re.I) and not re.search(r"[ўқғҳ]", text, re.I):
        return "ru"
    if re.search(r"[a-z]", text, re.I):
        return "uz"
    return fallback


async def play_file(calls, uid: int, path: Path) -> None:
    from pytgcalls.types import MediaStream

    from .tg_caller import _duration

    await calls.play(uid, MediaStream(str(path), video_flags=MediaStream.Flags.IGNORE))
    await asyncio.sleep(_duration(path) + 0.15)


async def say(calls, uid: int, text: str, lang: str) -> None:
    """Gaplarga bo'lib, ovozlarini birdaniga yasaydi; birinchisi tayyor bo'lishi bilan gapira boshlaydi."""
    from .tg_caller import _tts

    parts = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip()] or [text]
    stamp = int(time.time() * 1000)
    voice = VOICES.get(lang, VOICES["uz"])
    paths = [WORK / f"out-o{uid}-{stamp}-{i}.mp3" for i in range(len(parts))]
    jobs = [asyncio.create_task(_tts(p, voice, path)) for p, path in zip(parts, paths)]
    for job, path in zip(jobs, paths):
        try:
            await job
        except Exception as exc:  # noqa: BLE001
            log.warning("Ovoz yasalmadi: %s", exc)
            continue
        await play_file(calls, uid, path)


async def _think(history: list[dict[str, str]], lang: str, context: str) -> tuple[str, str, bool, str]:
    """→ (javob, til, tugadimi, topshiriq). Topshiriq bo'lsa — javob o'rniga asosiy miyaga beriladi."""
    from ..llm import router

    system = f"""Sen — Jarvis, egangning shaxsiy AI yordamchisisan. Hozir egang bilan TELEFONDA ovozli gaplashyapsan.

# Qoidalar
- Javob ovozda o'qiladi: 1–2 qisqa, sodda gap. Markdown, ro'yxat, emoji, havola yo'q.
- Javob BOSHIGA til belgisi: [uz] yoki [ru] — egang qaysi tilda gapirsa, o'sha tilda (o'zbekcha — lotin yozuvida).
- Oddiy savol, suhbat, quyidagi hisobot haqidagi savol — o'zing darhol javob ber.
- Agar egang kompyuterda biror ish qilishni yoki yangi ma'lumot topishni so'rasa (internetdan qidirish, YouTube/
  kanal statistikasi, Bitrix24, xabar yuborish, fayl, video yasash, eslatma qo'yish, dastur ochish va h.k.) —
  javob o'rniga FAQAT shunday yoz:  [TASK] <topshiriqning to'liq va aniq matni, o'zbekcha>
- [END] ni faqat egang xayrlashganda ("xayr", "bo'ldi, rahmat") qo'y.
- Bilmagan narsangni o'ylab topma.

# Shu qo'ng'iroqdagi hisobot / kontekst
{context or "(yo'q)"}

Hozirgi vaqt: {datetime.now():%Y-%m-%d %H:%M}"""
    try:
        res = await router.race([{"role": "system", "content": system}, *history[-14:]],
                                temperature=0.4, hedge=2.0, total=12.0, purpose="jarvis")
        text = (res.text or "").strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("Telefon suhbatida javob o'ylab bo'lmadi: %s", exc)
        return ("Uzr, hozir miyam band. Birozdan keyin qayta urinib ko'ring." if lang == "uz"
                else "Извините, сейчас не могу ответить. Попробуйте чуть позже."), lang, False, ""
    m = re.match(r"\s*\[(uz|ru|en)\]\s*", text, re.I)
    if m:
        lang = "ru" if m.group(1).lower() == "ru" else "uz"
        text = text[m.end():]
    task = ""
    t = re.search(r"\[TASK\]\s*(.+)", text, re.I | re.S)
    if t:
        task = t.group(1).strip()
        text = ""
    end = "[END]" in text.upper()
    text = re.sub(r"\[\s*END\s*\]", "", text, flags=re.I)
    text = re.sub(r"[*_#`>\[\]]", "", text).strip()
    return text, lang, end, task


async def _shorten(result: str, lang: str) -> str:
    """Jarvisning uzun (markdown) natijasini telefonda aytish uchun 1–3 gapga qisqartiradi."""
    from ..llm import router

    if len(result) < 260 and not re.search(r"[*#|`]", result):
        return result
    try:
        res = await router.race([{"role": "system", "content":
                                  "Quyidagi natijani telefonda ovozda aytish uchun 1-3 qisqa, sodda gapga qisqartir. "
                                  f"Til: {'rus' if lang == 'ru' else 'o‘zbek (lotin)'}. Markdown, havola, ro'yxat yo'q. "
                                  "Faqat qisqartirilgan matnni yoz."},
                                 {"role": "user", "content": result[:6000]}], temperature=0.2, total=10.0,
                                purpose="jarvis")
        return (res.text or "").strip() or result[:300]
    except Exception:  # noqa: BLE001
        return re.sub(r"[*_#`>|\[\]]", "", result)[:300]


async def _run_task(calls, uid: int, st: _Call, task: str, lang: str) -> str | None:
    """Topshiriqni Jarvisning asosiy miyasiga beradi. 45 s ichida tugasa — natija, aks holda None
    (natija tayyor bo'lganda Telegramga yoziladi)."""
    from .. import channels
    from . import telegram as tg

    loop = asyncio.get_running_loop()
    fut: asyncio.Future[str] = loop.create_future()
    gave_up = False

    async def reply(answer: str) -> None:
        if gave_up or fut.done():
            await tg.notify_owner("📞 Telefondagi topshiriq natijasi:\n" + (answer or "Bajarildi."))
        else:
            fut.set_result(answer or "Bajarildi.")

    handler = getattr(channels, "_owner_handler", None)
    if handler is None:
        return "Asosiy miya hozir ulanmagan."
    await handler(task, reply)
    for _ in range(3):
        try:
            return await asyncio.wait_for(asyncio.shield(fut), 15)
        except asyncio.TimeoutError:
            if st.ended:
                break
            await say(calls, uid, STILL.get(lang, STILL["uz"]), lang)
    gave_up = True
    return None


async def converse(calls, uid: int, st: _Call, lang: str = "uz", context: str = "",
                   first_wait: float = 10.0, max_minutes: float = 12.0) -> None:
    """Egasi bilan savol-javob: eshitadi → tushunadi → javob beradi yoki topshiriqni bajaradi."""
    from .. import office

    async with office.work("telefon", "Siz bilan telefonda gaplashmoqda"):
        await _converse(calls, uid, st, lang, context, first_wait, max_minutes)


async def _converse(calls, uid: int, st: _Call, lang: str = "uz", context: str = "",
                    first_wait: float = 10.0, max_minutes: float = 12.0) -> None:
    from ..llm import router

    history: list[dict[str, str]] = []
    started = time.monotonic()
    silent = 0
    for turn in range(40):
        if st.ended or time.monotonic() - started > max_minutes * 60:
            break
        wav = await listen(st, max_wait=first_wait if turn == 0 else 12.0, end_silence=0.7)
        if st.ended:
            break
        if wav is None:
            silent += 1
            if silent >= 2 or turn == 0:
                await say(calls, uid, BYE.get(lang, BYE["uz"]), lang)
                break
            await say(calls, uid, ASK_MORE.get(lang, ASK_MORE["uz"]), lang)
            continue
        silent = 0
        t_end = time.monotonic()

        async def process(wav=wav, lang=lang):
            try:
                said = (await asyncio.wait_for(router.transcribe(str(wav)), 15)).removeprefix("🎤").strip()
            except Exception as exc:  # noqa: BLE001
                log.warning("Egasining gapi matnga aylanmadi: %s", exc)
                return "", None
            if not said:
                return "", None
            lng = _lang_of(said, lang)
            return said, await _think(history + [{"role": "user", "content": said}], lng, context)

        job = asyncio.create_task(process())
        done, _ = await asyncio.wait({job}, timeout=1.0)
        if not done:  # 1 soniyada tayyor bo'lmasa — qisqa "Tushundim." (kutib qolmasin)
            with contextlib.suppress(Exception):
                await say(calls, uid, FILL.get(lang, FILL["uz"])[turn % 3], lang)
        said, thought = await job
        if not said or thought is None:
            continue
        log.info("Egasi telefonda: %s", said[:200])
        reply, lang, end, task = thought
        history.append({"role": "user", "content": said})
        if GOODBYE_RE.search(said) and not task:
            end = True
        if task:
            log.info("Telefondan topshiriq: %s", task[:200])
            await say(calls, uid, "Xo'p, bajaryapman." if lang == "uz" else "Хорошо, выполняю.", lang)
            result = await _run_task(calls, uid, st, task, lang)
            if st.ended:
                break
            reply = await _shorten(result, lang) if result else LATER.get(lang, LATER["uz"])
        log.info("Telefon javobi %.1f s da: %s", time.monotonic() - t_end, reply[:120])
        history.append({"role": "assistant", "content": reply or "..."})
        if reply:
            await say(calls, uid, reply, lang)
        if end:
            break
