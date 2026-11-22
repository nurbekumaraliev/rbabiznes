"""Ofis tuzilmasi: Direktor, professional bilimlar, hisobotlar va mustaqil ish.

- Har bir agentning professional "yo'riqnomasi" — GitHub'dagi The Agency to'plamidan (MIT, 169k+ yulduz):
  jarvis/agents/source/<agent>.md. Ishlaganda undan eng muhim bo'limlar (kimligi, vazifasi, qoidalari, ish
  jarayoni, natija mezonlari) qisqartirib olinadi — bepul AI limitini tejash uchun.
- Tuzilma: Ega → Jarvis (yordamchi) → Direktor → jamoa rahbarlari → xodimlar. Har kim o'z rahbariga hisobot beradi.
- Direktor katta maqsadni jamoalarga bo'lib beradi (director_task), natijalarni yig'ib egaga yakuniy hisobot yozadi.
- Mustaqil ish: har kuni ertalab Direktor kun rejasini tuzib jamoalarga xavfsiz ishlarni beradi, kechqurun
  kunlik hisobotni egaga (Telegram + panel) yuboradi. Xavfli amallar mustaqil rejimda bajarilmaydi.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import config, settings

log = logging.getLogger("jarvis.org")
AGENTS_DIR = Path(__file__).parent / "agents" / "source"
REPORTS_FILE = config.DATA / "office_reports.jsonl"
STATE_FILE = config.DATA / "office_org.json"
REPORT_DIR = config.WORKSPACE / "hisobotlar" / "ofis"

# kim kimga hisobot beradi (rahbarlar — Direktorga, Direktor va Jarvis — egaga)
def reports_to(aid: str) -> str:
    from .office import AGENTS, TEAM_LEAD

    if aid in ("direktor", "jarvis"):
        return "ega"
    a = AGENTS.get(aid)
    if not a:
        return "direktor"
    lead = TEAM_LEAD.get(a.team)
    if a.team == "boss" or aid == lead:
        return "direktor"
    return lead or "direktor"


def org_chart() -> dict[str, Any]:
    from .office import AGENTS, TEAM_LEAD, TEAMS

    return {"owner": "ega", "assistant": "jarvis", "director": "direktor",
            "teams": [{"id": t["id"], "title": t["title"], "emoji": t["emoji"], "color": t["color"],
                       "lead": TEAM_LEAD.get(t["id"]),
                       "members": [a.id for a in AGENTS.values() if a.team == t["id"] and a.id != TEAM_LEAD.get(t["id"])]}
                      for t in TEAMS if t["id"] != "boss"],
            "staff": [a.id for a in AGENTS.values() if a.team == "boss" and a.id not in ("direktor", "jarvis")],
            "reports_to": {aid: reports_to(aid) for aid in AGENTS}}


# ---------------- professional bilim (persona) ----------------
_KEEP = ("identity", "core mission", "mission", "critical rules", "rules", "workflow", "process", "success metrics",
         "decision framework", "communication style", "core capabilities", "specialized skills", "deliverables")
_cache: dict[tuple[str, int], str] = {}


def persona(aid: str, budget: int = 4200) -> str:
    """Agentning professional yo'riqnomasidan eng muhim qismlar (budget belgigacha)."""
    key = (aid, budget)
    if key in _cache:
        return _cache[key]
    path = AGENTS_DIR / f"{aid}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    if text.startswith("---"):
        parts = text.split("---", 2)
        text = parts[2] if len(parts) == 3 else text
    sections = re.split(r"\n(?=#{1,3} )", text)
    head, picked, used = sections[0].strip()[:600], [], 0
    order = sorted(sections[1:], key=lambda s: next((i for i, k in enumerate(_KEEP) if k in s.split("\n", 1)[0].lower()), 99))
    for s in order:
        title = s.split("\n", 1)[0].lower()
        if not any(k in title for k in _KEEP):
            continue
        s = re.sub(r"```.*?```", "", s, flags=re.S).strip()        # uzun kod namunalarini tashlaymiz
        s = re.sub(r"\n{3,}", "\n\n", s)
        room = budget - used - len(head)
        if room < 300:
            break
        picked.append(s[:room])
        used += min(len(s), room)
    out = (head + "\n\n" + "\n\n".join(picked)).strip()
    _cache[key] = out
    return out


def trained() -> dict[str, bool]:
    from .office import AGENTS

    return {aid: (AGENTS_DIR / f"{aid}.md").exists() for aid in AGENTS}


# ---------------- hisobotlar ----------------
_reports: list[dict[str, Any]] = []
_broadcast = None


def attach(broadcast) -> None:
    global _broadcast
    _broadcast = broadcast
    try:
        for line in REPORTS_FILE.read_text(encoding="utf-8").splitlines()[-300:]:
            _reports.append(json.loads(line))
    except (OSError, json.JSONDecodeError):
        pass


async def add_report(frm: str, to: str, title: str, text: str, kind: str = "team") -> dict[str, Any]:
    r = {"id": f"{int(time.time() * 1000)}", "time": time.time(), "from": frm, "to": to, "title": title[:160],
         "text": (text or "").strip()[:12000], "kind": kind}
    _reports.append(r)
    del _reports[:-300]
    try:
        with REPORTS_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    except OSError:
        log.warning("hisobot yozilmadi", exc_info=True)
    if _broadcast:
        try:
            await _broadcast({"type": "office_report", **{k: v for k, v in r.items() if k != "text"},
                              "preview": r["text"][:300]})
        except Exception:  # noqa: BLE001
            pass
    return r


def reports(limit: int = 50, since: float = 0) -> list[dict[str, Any]]:
    return [r for r in _reports if r["time"] >= since][-limit:][::-1]


def _save_md(name: str, text: str) -> Path:
    folder = REPORT_DIR / f"{date.today():%Y-%m-%d}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{datetime.now():%H%M}-{name}.md"
    path.write_text(text, encoding="utf-8")
    return path


# ---------------- Direktor ----------------
def _parse_json(text: str) -> Any:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip(), flags=re.I | re.M).strip()
    for c in (t, t[t.find("{"): t.rfind("}") + 1] if "{" in t else "", t[t.find("["): t.rfind("]") + 1] if "[" in t else ""):
        if not c:
            continue
        for v in (c, re.sub(r",\s*([\]}])", r"\1", c)):
            try:
                return json.loads(v)
            except (json.JSONDecodeError, ValueError):
                continue
    return None


def _director_system() -> str:
    from .office import AGENTS, TEAM_LEAD, TEAM_TITLES, TEAM_TOOLS

    teams = "\n".join(
        f"- {tid}: {TEAM_TITLES[tid]} (rahbari {AGENTS[TEAM_LEAD[tid]].name}); a'zolar: "
        + ", ".join(f"{a.name} — {a.role}" for a in AGENTS.values() if a.team == tid)
        + f". Vositalari: {', '.join(TEAM_TOOLS[tid][:8])}…"
        for tid in TEAM_TOOLS)
    return (persona("direktor", 3500) + "\n\n---\nSEN — RBA Biznes ofisining BOSH DIREKTORI (isming Bahodir). Egasi (biznes rahbari) "
            "va uning yordamchisi RBA senga maqsad beradi; sen uni jamoalarga aniq topshiriqlarga bo'lib berasan, "
            "natijalarni tekshirib, egaga qisqa va aniq yakuniy hisobot yozasan. Jamoalar:\n" + teams +
            "\nQoidalar: raqam va faktlarni o'ylab topma; har topshiriqqa kerakli barcha kontekstni yoz (jamoa savol bera "
            "olmaydi); keraksiz ish berma — bepul AI limiti cheklangan. Javoblar tili: " + __import__("jarvis.business", fromlist=["x"]).reply_lang() + ". Egaga 'Hurmatli rahbar' "
            "deb (yoki xotiradagi ismi bilan) murojaat qil; Bahodir — bu SENING isming, egani shunday atama.")


async def _llm(messages: list[dict[str, Any]], temperature: float = 0.3) -> str:
    from .llm import router

    res = await asyncio.wait_for(router.chat(messages, None, temperature=temperature, spread=True), timeout=180)
    return (res.text or "").strip()


async def director_task(goal: str, ctx: Any = None, autonomous: bool = False, max_steps: int = 4,
                        title: str | None = None) -> str:
    from . import office
    from .tools.memory import read_memory

    mem = (read_memory() or "")[:2500]
    title = title or goal.split("\n", 1)[0][:120]
    async with office.work("direktor", f"Reja tuzyapti: {title}"):
        plan_raw = await _llm([
            {"role": "system", "content": _director_system()},
            {"role": "user", "content": (f"Kompaniya va egasi haqida:\n{mem}\n\n" if mem else "") +
             f"MAQSAD:\n{goal}\n\nShu maqsad uchun {max_steps} tagacha ketma-ket topshiriq rejasini tuz. FAQAT JSON qaytar: "
             '{"steps":[{"team":"<jamoa id>","task":"<to\'liq topshiriq, kontekst bilan>","why":"<qisqa sabab>"}]}. '
             "Bitta jamoa yetarli bo'lsa — bitta qadam."}])
    plan = _parse_json(plan_raw) or {}
    steps = [s for s in (plan.get("steps") or []) if isinstance(s, dict) and s.get("team") in office.TEAM_TOOLS][:max_steps]
    if not steps:
        return "Direktor reja tuza olmadi (AI javobi tushunarsiz). Maqsadni aniqroq yozing yoki keyinroq urinib ko'ring."
    plan_txt = "\n".join(f"{i + 1}. [{office.TEAM_TITLES[s['team']]}] {s.get('task', '')[:220]}" for i, s in enumerate(steps))
    await add_report("direktor", "ega", f"Reja: {title}", plan_txt, kind="plan")
    if ctx:
        await ctx.progress(f"Direktor reja tuzdi: {len(steps)} ta topshiriq")
    results: list[str] = []
    for i, s in enumerate(steps):
        prev = "\n\n".join(results)[-3500:]
        task = s["task"] + (f"\n\nOldingi jamoalar natijalari (foydalan):\n{prev}" if prev else "")
        if ctx:
            await ctx.progress(f"Direktor → {office.TEAM_TITLES[s['team']]}: {i + 1}/{len(steps)}")
        try:
            out = await office.run_team_task(s["team"], task, ctx, autonomous=autonomous)
        except Exception as exc:  # noqa: BLE001
            out = f"Xato: {exc}"
        results.append(f"### {office.TEAM_TITLES[s['team']]}\n{out[:2500]}")
    async with office.work("direktor", f"Yakuniy hisobot: {title}"):
        try:
            final = await _llm([
                {"role": "system", "content": _director_system()},
                {"role": "user", "content": f"MAQSAD: {goal}\n\nJamoalar hisobotlari:\n" + "\n\n".join(results)[-9000:] +
                 "\n\nEgaga YAKUNIY HISOBOT yoz (til: " + __import__("jarvis.business", fromlist=["x"]).reply_lang() + "): 1) natija (3-6 band, fayl/havolalar bilan), 2) muammolar, "
                 "3) keyingi qadamlar. Qisqa va aniq."}], 0.3)
        except Exception as exc:  # noqa: BLE001
            final = "Yakuniy hisobotni yozib bo'lmadi: " + str(exc) + "\n\n" + "\n\n".join(results)
    path = _save_md("direktor-" + re.sub(r"[^a-z0-9]+", "-", title.lower())[:30], f"# {title}\n\n{goal}\n\n## Reja\n{plan_txt}\n\n"
                    f"## Yakuniy hisobot\n{final}\n\n## Jamoalar hisobotlari\n" + "\n\n".join(results))
    await add_report("direktor", "ega", f"Yakuniy hisobot: {title}", final + f"\n\n📄 {path}", kind="final")
    return f"{final}\n\n(To'liq hisobot: {path})"


# ---------------- mustaqil ish (har kuni) ----------------
DEFAULT_CFG = {"autonomy": True, "morning": "09:00", "evening": "18:30", "max_tasks": 3, "telegram_report": True}


def cfg() -> dict[str, Any]:
    return {**DEFAULT_CFG, **(settings.get("office") or {})}


def _state() -> dict[str, Any]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _set_state(**kw: Any) -> None:
    s = _state()
    s.update(kw)
    STATE_FILE.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")


async def morning_run() -> str:
    from .llm import router
    from .tools.memory import read_memory

    if not await router.providers():
        return "AI ulanmagan — ertalabki reja o'tkazib yuborildi."
    from . import business

    if not business.get("onboarded"):
        return "Tanishuv hali tugamagan — ertalabki reja o'tkazib yuborildi."
    c = cfg()
    yesterday = "\n".join(f"- {r['title']}" for r in reports(15) if r["kind"] in ("final", "daily"))[:1500]
    goal = ("Bugungi kun uchun kompaniyaga eng foydali " + str(c["max_tasks"]) + " ta mustaqil ishni bajar. Faqat XAVFSIZ "
            "ishlar: tahlil, internetdan tadqiqot, kontent g'oyalari va matnlar, hisobotlar (o'qish), fayl yozish. "
            "Hech narsa yuklama, o'chirma, yuborma, sotib olma. Ustuvor: biznesning maqsadlari — ko'proq mijoz va "
            "sotuv. Avval raqamlarga qara (crm_stats, finance_summary, ads_report), keyin eng katta to'siqni tanla: "
            "murojaat kam bo'lsa — kontent va reklama g'oyalari; murojaat bor-u sotuv kam bo'lsa — sotuvchi skripti, "
            "e'tirozlar, qayta aloqa; ma'lumot yetishmasa — egadan nimani so'rash kerakligini yoz.\n"
            f"BIZNES:\n{__import__('jarvis.business', fromlist=['x']).summary(1800)}\n" + (f"Kecha qilinganlar:\n{yesterday}" if yesterday else ""))
    out = await director_task(goal, None, autonomous=True, max_steps=int(c["max_tasks"]),
                              title=f"Ertalabki kun rejasi — {date.today():%d.%m}")
    _set_state(morning=date.today().isoformat())
    return out


async def weekly_review() -> str:
    """Dushanba: Direktor o'tgan haftani raqamlar bilan ko'rib chiqadi va yangi haftaga aniq reja beradi."""
    from . import business

    goal = ("HAFTALIK BIZNES TAHLILI. Moliya bo'limi: finance_summary(7) va crm_stats(7) bilan o'tgan hafta raqamlari "
            "(tushum, sotuvlar, konversiya, qaysi kanal sotuv berdi). Marketing: ads_report('last_7d') va kontent "
            "natijalari — qaysi reklama/post mijoz olib keldi, qaysi biri pulni behuda sarfladi. Natija: 1) o'tgan hafta "
            "3-5 raqamda, 2) eng katta to'siq (murojaat kammi, sotuvga aylanmayaptimi, to'lov kechikyaptimi), "
            "3) yangi haftaga 5 ta ANIQ ish (kim, nima), 4) egadan kerak bo'ladigan qarorlar.\n"
            f"BIZNES:\n{business.summary(1800)}")
    out = await director_task(goal, None, autonomous=True, max_steps=2,
                              title=f"Haftalik biznes tahlili — {date.today():%d.%m}")
    iso = date.today().isocalendar()
    _set_state(council=f"{iso[0]}-{iso[1]}")
    return out


async def evening_run() -> str:
    from .integrations import telegram as tg
    from .llm import router

    from . import business, crm, finance

    start = datetime.combine(date.today(), datetime.min.time()).timestamp()
    todays = [r for r in reports(200, since=start) if r["kind"] in ("team", "final", "plan")]
    numbers = ""
    if business.get("onboarded"):
        try:
            finance.review()
            st = crm.stats(1)
            numbers = (finance.report_text(1) + f"\n🆕 Bugungi murojaatlar: {st['total']} ta; voronkada "
                       f"{st['pipeline_amount']:,.0f} {finance.currency()}")
        except Exception:  # noqa: BLE001
            log.warning("Kunlik raqamlar olinmadi", exc_info=True)
    if not todays and not numbers:
        _set_state(evening=date.today().isoformat())
        return "Bugun hisobot yo'q."
    body = "\n\n".join(f"[{r['from']} → {r['to']}] {r['title']}\n{r['text'][:900]}" for r in todays[::-1])[-10000:]
    if numbers:
        body = "MOLIYA NAZORATCHISI TASDIQLAGAN RAQAMLAR (o'zgartirma, aynan shularni keltir):\n" + numbers + "\n\n" + body
    text = ""
    if await router.providers():
        try:
            from . import office

            async with office.work("direktor", "Kunlik hisobot yozyapti"):
                text = await _llm([{"role": "system", "content": _director_system()},
                                   {"role": "user", "content": "Bugungi barcha hisobotlar:\n" + body +
                                    "\n\nEgaga KUNLIK HISOBOT yoz (Telegram uchun, 10-15 qator): avval raqamlar (tushum, "
                                    "kutilayotgan to'lov, reklama, bitimlar — aynan yuqoridagidek), keyin nima qilindi, "
                                    "muammolar, egadan nima kerak, ertangi taklif. Til: "
                                    + ("ruscha" if business.lang() == "ru" else "o'zbekcha (lotin)") + "."}])
        except Exception as exc:  # noqa: BLE001
            text = f"(AI hisobot yoza olmadi: {exc})\n" + numbers + "\n" + "\n".join(f"• {r['title']}" for r in todays)
    else:
        text = numbers + "\n" + "\n".join(f"• {r['title']}" for r in todays)
    path = _save_md("kunlik-hisobot", f"# Kunlik hisobot — {date.today():%Y-%m-%d}\n\n{text}\n\n---\n\n{body}")
    await add_report("direktor", "ega", f"Kunlik hisobot — {date.today():%d.%m.%Y}", text + f"\n\n📄 {path}", kind="daily")
    if cfg().get("telegram_report"):
        try:
            await tg.notify_owner(f"📊 Ofis — kunlik hisobot ({date.today():%d.%m})\n\n{text[:3500]}")
        except Exception:  # noqa: BLE001
            log.warning("Kunlik hisobot Telegramga ketmadi", exc_info=True)
    _set_state(evening=date.today().isoformat())
    return text


def _due(hhmm: str) -> bool:
    try:
        h, m = (int(x) for x in hhmm.split(":"))
    except ValueError:
        return False
    now = datetime.now()
    return (now.hour, now.minute) >= (h, m)


_running: asyncio.Task | None = None


def run_now(what: str) -> bool:
    """Panel tugmasi: ertalabki reja yoki kunlik hisobotni hozir ishga tushirish."""
    global _running
    if _running and not _running.done():
        return False
    job = {"morning": morning_run, "evening": evening_run, "council": weekly_review}.get(what, evening_run)
    _running = asyncio.get_running_loop().create_task(job())
    return True


async def autonomy_loop() -> None:
    await asyncio.sleep(60)  # ishga tushgandan keyin biroz kutamiz
    while True:
        try:
            c = cfg()
            st = _state()
            today = date.today().isoformat()
            busy = _running and not _running.done()
            if c.get("autonomy") and not busy:
                week = f"{date.today().isocalendar()[0]}-{date.today().isocalendar()[1]}"
                if st.get("morning") != today and _due(c["morning"]) and not _due(c["evening"]):
                    run_now("morning")
                elif (date.today().weekday() == 0 and st.get("council") != week and st.get("morning") == today
                      and not _due(c["evening"])):
                    run_now("council")
                elif st.get("evening") != today and _due(c["evening"]):
                    run_now("evening")
        except Exception:  # noqa: BLE001
            log.warning("Mustaqil ish tsikli xatosi", exc_info=True)
        await asyncio.sleep(120)
