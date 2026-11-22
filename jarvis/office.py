"""Agentlar ofisi: Jarvis ishini jamoalarga bo'lib beradi va kim ishlayotgani, kim dam olayotganini ko'rsatadi.

Har bir vosita (tool) chaqirig'i jamoadagi bitta agentga tegishli. Agent ish boshlaganda «ishlayapti»,
tugatganda «dam olyapti» holatiga o'tadi. Panel (Ofis bo'limi) bu holatlarni WebSocket orqali oladi va
odamchalarni stoliga yoki dam olish xonasiga yurgizadi.

Limitni tejash: `team_task` vositasi ko'p qadamli ishni bitta jamoaga beradi. Jamoa faqat o'z vositalari
(5–15 ta, Jarvisdagi 60 ta o'rniga) va qisqa ko'rsatma bilan ishlaydi, oraliq natijalar Jarvisning asosiy
suhbatiga tushmaydi — har qadamda AI ga yuboriladigan matn bir necha barobar kichik bo'ladi.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import config

log = logging.getLogger("jarvis.office")
STATE_FILE = config.DATA / "office.json"
MIN_WORK_SECONDS = 3.0   # juda qisqa ish ham panelda ko'rinsin


@dataclass
class Agent:
    id: str
    name: str
    role: str
    team: str
    look: str  # m | f — odamchaning ko'rinishi
    status: str = "rest"  # work | rest
    task: str = ""
    done: int = 0
    last: str = ""
    since: float = field(default_factory=time.time)
    busy: int = 0  # bir vaqtda nechta ish

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "role": self.role, "team": self.team, "look": self.look,
                "status": self.status, "task": self.task, "done": self.done, "last": self.last,
                "since": self.since}


TEAMS: list[dict[str, Any]] = [
    {"id": "boss", "title": "Rahbariyat", "emoji": "👑", "color": "#f5c542"},
    {"id": "marketing", "title": "Marketing va reklama", "emoji": "📣", "color": "#ff7a59"},
    {"id": "video", "title": "Kontent studiya", "emoji": "🎬", "color": "#c86bfa"},
    {"id": "sales", "title": "Sotuv bo'limi (CRM)", "emoji": "🤝", "color": "#4fd18b"},
    {"id": "it", "title": "Texnik bo'lim", "emoji": "🖥", "color": "#4fb7ff"},
    {"id": "eng", "title": "Xizmat va operatsiyalar", "emoji": "⚙", "color": "#7f8cff"},
    {"id": "finance", "title": "Moliya bo'limi", "emoji": "💰", "color": "#e8b04a"},
    {"id": "research", "title": "Tahlil va tadqiqot", "emoji": "🔎", "color": "#39c6c0"},
]
TEAM_TITLES = {t["id"]: t["title"] for t in TEAMS}

# To'liq katalog. Har bir biznes uchun shulardan keraklilari tanlanadi (business.roster → apply_roster).
_AGENTS_DEF = [
    ("direktor", "Bahodir", "Bosh direktor — reja tuzadi, bo'limlarni boshqaradi, egaga hisobot beradi", "boss", "m"),
    ("jarvis", "RBA", "Sizning yordamchingiz — topshiriqni Direktorga yoki bo'limlarga beradi", "boss", "m"),
    ("kotiba", "Malika", "Kotiba — eslatma, xotira, Telegram hisobotlari", "boss", "f"),
    ("osish", "Aziz", "Marketing rahbari — strategiya, voronka, o'sish", "marketing", "m"),
    ("kontent", "Dilnoza", "Kontent-menejer — kontent reja, postlar, matnlar", "marketing", "f"),
    ("reklama", "Nodira", "Targetolog — Instagram/Facebook/TikTok reklamasi, byudjet", "marketing", "f"),
    ("instagram", "Sardor", "Instagram (SMM) mutaxassisi", "marketing", "m"),
    ("tiktok", "Kamola", "TikTok mutaxassisi", "marketing", "f"),
    ("youtube", "Bekzod", "YouTube mutaxassisi", "marketing", "m"),
    ("muqova", "Zilola", "Dizayner — reklama banneri, muqova, sarlavha", "marketing", "f"),
    ("montaj", "Jasur", "Montajchi — reklama va Reels videolari", "video", "m"),
    ("ovoz", "Shahzoda", "Ovozchi (diktor)", "video", "f"),
    ("shorts", "Otabek", "Reels/Shorts ustasi — ritm, hook, qisqa video", "video", "m"),
    ("musiqa", "Rustam", "Musiqachi — fon musiqasi", "video", "m"),
    ("tarjimon", "Lola", "Tarjimon va dublyaj", "video", "f"),
    ("animator", "Feruza", "Animator — infografika va animatsion reklama", "video", "f"),
    ("crm", "Dilshod", "Sotuv bo'limi rahbari — CRM, voronka, bitimlar nazorati", "sales", "m"),
    ("sotuvchi", "Javohir", "Sotuv menejeri — mijozlar bilan yozishadi, buyurtma oladi", "sales", "m"),
    ("sotuvchi2", "Sarvar", "Sotuv menejeri — mijozlar bilan yozishadi, buyurtma oladi", "sales", "m"),
    ("sotuvchi3", "Dilfuza", "Sotuv menejeri — mijozlar bilan yozishadi, buyurtma oladi", "sales", "f"),
    ("telefon", "Madina", "Telefon operatori — qo'ng'iroqlar", "sales", "f"),
    ("taklif", "Ulug'bek", "Takliflar, aksiyalar va lid-magnitlar", "sales", "m"),
    ("outbound", "Gulnora", "Faol sotuv — jim qolgan va eski mijozlarni qaytarish", "sales", "f"),
    ("taklifnoma", "Akmal", "Tijoriy takliflar va smeta", "sales", "m"),
    ("admin", "Timur", "Tizim admini — ulanishlar, integratsiyalar, buyruqlar", "it", "m"),
    ("aimuhandis", "Kamron", "AI muhandis — sotuvchi bot, promptlar, bilim bazasi", "it", "m"),
    ("operator", "Sevara", "Kompyuter operatori — oynalar, ekran", "it", "f"),
    ("arxiv", "Doniyor", "Arxivchi — fayl va hujjatlar", "it", "m"),
    ("dasturchi", "Islom", "Dasturchi — sayt, bot, avtomatlashtirish", "it", "m"),
    ("frontend", "Laylo", "Sayt va chat-vidjet ustasi", "it", "f"),
    ("bitrix", "Sanjar", "Bitrix24 integratori", "it", "m"),
    ("yordam", "Zarina", "Mijozlarga xizmat rahbari — savollar, shikoyatlar, sifat", "eng", "f"),
    ("ombor", "Ravshan", "Ombor nazoratchisi — qoldiq va mavjudlik", "eng", "m"),
    ("yetkazish", "Behruz", "Yetkazib berish koordinatori", "eng", "m"),
    ("buyurtma", "Nilufar", "Buyurtmalar operatori — qabul, tasdiq, holat", "eng", "f"),
    ("bron", "Mohinur", "Qabul administratori — yozilish va bron", "eng", "f"),
    ("eslatuvchi", "Shoxrux", "Eslatuvchi — tashrif, to'lov va qayta xarid eslatmalari", "eng", "m"),
    ("qabul", "Jamshid", "Qabul menejeri — kurs va guruhlarga yozish", "eng", "m"),
    ("nazoratchi", "Farhod", "Moliya nazoratchisi — har bir sotuv va xarajatni tekshiradi, tasdiqlaydi", "finance", "m"),
    ("buxgalter", "Muxlisa", "Buxgalter — kirim-chiqim daftari", "finance", "f"),
    ("tahlilchi", "Farrux", "Moliyaviy tahlilchi — foyda, reklama samarasi (ROAS), hisobotlar", "finance", "m"),
    ("qidiruv", "Asal", "Tadqiqotchi — internet, bozor ma'lumotlari", "research", "f"),
    ("trend", "Sherzod", "Bozor, raqobatchilar va trendlar", "research", "m"),
    ("analitik", "Mohira", "Data analitik — sotuv va reklama raqamlari", "research", "f"),
]
AGENTS: dict[str, Agent] = {a[0]: Agent(*a) for a in _AGENTS_DEF}     # hozir faol tarkib
CATALOG: dict[str, Agent] = dict(AGENTS)                                 # hamma mavjud agentlar
TEAM_LEAD = {"boss": "direktor", "marketing": "osish", "video": "montaj", "sales": "crm", "it": "admin",
             "eng": "yordam", "finance": "nazoratchi", "research": "qidiruv"}
ALWAYS = set(TEAM_LEAD.values()) | {"jarvis", "kotiba", "sotuvchi"}
SELLERS = ("sotuvchi", "sotuvchi2", "sotuvchi3")


def apply_roster(ids: list[str]) -> list[str]:
    """Biznesga mos agentlar tarkibini o'rnatadi. Bo'lim rahbarlari va yordamchi doim qoladi."""
    want = set(ids) | ALWAYS
    keep = {i: CATALOG[i] for i in CATALOG if i in want}    # katalog tartibida
    AGENTS.clear()
    AGENTS.update(keep)
    return list(AGENTS)


def pick_seller() -> str:
    """Eng bo'sh sotuv menejeri (bir nechta bo'lsa, ish teng taqsimlanadi)."""
    pool = [AGENTS[i] for i in SELLERS if i in AGENTS] or [AGENTS["jarvis"]]
    return min(pool, key=lambda a: (a.busy, a.done)).id


# Vosita → agent. Ro'yxatda yo'q yoki tarkibda bo'lmagan agentning ishi bo'lim rahbariga tushadi.
TOOL_AGENT: dict[str, str] = {
    "remember": "kotiba", "get_time": "kotiba", "set_reminder": "kotiba", "list_reminders": "kotiba",
    "delete_reminder": "kotiba", "telegram_to_owner": "kotiba", "ai_usage": "analitik", "use_skill": "jarvis",
    "call_owner": "telefon", "business_profile": "kotiba",
    "analyze_channel": "trend", "instagram_analysis": "instagram", "youtube_my_channel": "youtube",
    "make_video": "montaj", "edit_video": "montaj", "stock_media": "montaj", "youtube_edit_video": "montaj",
    "youtube_upload": "youtube", "ad_video": "montaj", "beat_sync": "shorts", "beat_map": "shorts",
    "photo_to_video": "montaj", "idea_to_video": "montaj", "trend_ideas": "trend",
    "text_to_speech": "ovoz", "cloned_voice_list": "ovoz", "cloned_voice_speak": "ovoz",
    "cloned_voice_convert": "ovoz", "audio_denoise": "ovoz",
    "clip_shorts": "shorts", "auto_edit_silence": "montaj", "translate_video": "tarjimon",
    "make_music": "musiqa", "remotion_video": "animator", "tutorial_video": "animator", "kinocut": "montaj",
    "content_plan": "kontent", "social_publish": "kontent", "instagram_publish": "instagram",
    "ads_status": "reklama", "ads_create": "reklama", "ads_control": "reklama", "ads_report": "reklama",
    "crm_board": "crm", "crm_deal": "crm", "crm_followups": "outbound", "crm_stats": "crm",
    "finance_summary": "tahlilchi", "finance_entry": "buxgalter", "finance_review": "nazoratchi",
    "run_command": "admin", "list_drives": "arxiv", "search_computer": "arxiv", "recent_files": "arxiv",
    "read_file": "arxiv", "list_dir": "arxiv", "find_files": "arxiv", "search_text": "arxiv",
    "write_file": "dasturchi", "edit_file": "dasturchi", "code_agent": "dasturchi",
    "take_screenshot": "operator", "open_item": "operator", "set_volume": "operator",
    "list_windows": "operator", "window_controls": "operator", "click_control": "operator",
    "type_into": "operator", "press_keys": "operator", "window_action": "operator",
    "read_window_text": "operator", "mouse_click": "operator",
    "bitrix_call": "bitrix", "bitrix_sales_report": "tahlilchi", "sheets_read": "buxgalter",
    "sheets_write": "buxgalter", "sheets_append": "buxgalter", "sheets_add_tab": "buxgalter",
    "web_search": "qidiruv", "fetch_url": "qidiruv", "currency_rates": "qidiruv", "weather": "qidiruv",
    "analyze_image": "qidiruv", "watch_video": "analitik", "browse_page": "qidiruv", "prompt_library": "kontent",
    "read_document": "arxiv", "notion_search": "aimuhandis", "notion_read": "aimuhandis",
    "notion_add_row": "aimuhandis", "notion_append": "aimuhandis", "knowledge_search": "aimuhandis",
    "knowledge_read": "aimuhandis",
    "youtube_scan": "trend", "youtube_transcript": "trend", "youtube_comments": "trend",
    "github_search": "dasturchi", "github_repo": "dasturchi", "github_download": "admin",
    "github_install": "admin",
}
DEPT_AGENT = {
    "finance-bookkeeper-controller": "buxgalter",
    "finance-financial-analyst": "tahlilchi", "marketing-content-creator": "kontent",
    "marketing-growth-hacker": "osish", "marketing-instagram-curator": "instagram",
    "marketing-short-video-editing-coach": "shorts", "marketing-tiktok-strategist": "tiktok",
    "marketing-video-optimization-specialist": "youtube", "paid-media-paid-social-strategist": "reklama",
    "product-trend-researcher": "trend", "sales-offer-lead-gen-strategist": "taklif",
    "sales-outbound-strategist": "outbound", "sales-proposal-strategist": "taklifnoma",
    "support-analytics-reporter": "analitik", "support-support-responder": "yordam",
}
_COMMON = ["business_profile", "knowledge_search", "knowledge_read", "read_document", "read_file", "write_file",
           "web_search", "fetch_url"]
# Bo'lim topshiriq (team_task) bilan ishlaganda faqat shu vositalarni ko'radi.
TEAM_TOOLS: dict[str, list[str]] = {
    "marketing": _COMMON + ["content_plan", "social_publish", "instagram_publish", "ads_status", "ads_create",
                            "ads_control", "ads_report", "trend_ideas", "analyze_channel", "instagram_analysis",
                            "youtube_my_channel", "youtube_scan", "watch_video", "browse_page", "prompt_library",
                            "analyze_image", "crm_stats", "finance_summary", "remember"],
    "video": _COMMON + ["ad_video", "make_video", "edit_video", "beat_sync", "beat_map", "photo_to_video",
                        "idea_to_video", "text_to_speech", "stock_media", "analyze_image", "watch_video",
                        "clip_shorts", "auto_edit_silence", "translate_video", "make_music", "remotion_video",
                        "kinocut", "prompt_library", "list_dir", "find_files", "cloned_voice_list",
                        "cloned_voice_speak"],
    "sales": _COMMON + ["crm_board", "crm_deal", "crm_followups", "crm_stats", "prompt_library", "bitrix_call",
                        "sheets_read", "sheets_append", "telegram_to_owner"],
    "it": _COMMON + ["github_search", "github_repo", "github_download", "github_install", "code_agent",
                     "browse_page", "run_command", "list_drives", "search_computer", "recent_files", "edit_file",
                     "list_dir", "find_files", "search_text", "take_screenshot", "open_item", "list_windows",
                     "window_controls", "click_control", "type_into", "press_keys", "window_action",
                     "read_window_text", "bitrix_call"],
    "eng": _COMMON + ["crm_board", "crm_deal", "crm_followups", "sheets_read", "sheets_append", "set_reminder",
                      "list_reminders", "telegram_to_owner"],
    "finance": _COMMON + ["finance_summary", "finance_entry", "finance_review", "ads_report", "crm_stats",
                          "ai_usage", "bitrix_sales_report", "sheets_read", "sheets_write", "sheets_append",
                          "sheets_add_tab", "currency_rates"],
    "research": _COMMON + ["trend_ideas", "analyze_channel", "youtube_scan", "youtube_transcript",
                           "youtube_comments", "watch_video", "browse_page", "prompt_library", "currency_rates",
                           "weather", "analyze_image", "crm_stats", "ads_report", "remember"],
}

_broadcast: Callable[[dict[str, Any]], Awaitable[None]] | None = None
_brain: Any = None
_save_handle: asyncio.TimerHandle | None = None


def attach(broadcast: Callable[[dict[str, Any]], Awaitable[None]], brain: Any = None) -> None:
    global _broadcast, _brain
    _broadcast = broadcast
    _brain = brain
    _load()


def _load() -> None:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    today = date.today().isoformat()
    for aid, info in (data.get("agents") or {}).items():
        a = CATALOG.get(aid)
        if not a:
            continue
        a.last = info.get("last", "")
        a.done = info.get("done", 0) if data.get("date") == today else 0


def _save_now() -> None:
    data = {"date": date.today().isoformat(),
            "agents": {a.id: {"done": a.done, "last": a.last} for a in CATALOG.values()}}
    try:
        STATE_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        log.warning("office.json yozilmadi", exc_info=True)


def _save_later() -> None:
    global _save_handle
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _save_now()
        return
    if _save_handle:
        _save_handle.cancel()
    _save_handle = loop.call_later(5, _save_now)


def snapshot() -> dict[str, Any]:
    teams = [dict(t, agents=[a.id for a in AGENTS.values() if a.team == t["id"]]) for t in TEAMS]
    from . import org

    return {"type": "office", "teams": teams, "agents": [a.public() for a in AGENTS.values()],
            "org": org.org_chart(), "trained": org.trained(), "cfg": org.cfg(),
            "working": sum(1 for a in AGENTS.values() if a.status == "work")}


async def _emit(a: Agent) -> None:
    if _broadcast:
        try:
            await _broadcast({"type": "office_agent", **a.public()})
        except Exception:  # noqa: BLE001
            log.debug("office broadcast xatosi", exc_info=True)


def agent_for_tool(tool_name: str, team: str | None = None) -> str:
    aid = TOOL_AGENT.get(tool_name)
    if aid and aid not in AGENTS:  # bu biznes tarkibida yo'q — o'sha bo'lim rahbari bajaradi
        aid = TEAM_LEAD.get(CATALOG[aid].team) if aid in CATALOG else None
    if team and team in TEAM_LEAD and (not aid or AGENTS[aid].team != team):
        return TEAM_LEAD[team]
    return aid or "jarvis"


def agent_for_department(dept: str) -> str:
    aid = DEPT_AGENT.get(dept, "jarvis")
    if aid not in AGENTS:
        aid = TEAM_LEAD.get(CATALOG[aid].team, "jarvis") if aid in CATALOG else "jarvis"
    return aid


async def _finish(a: Agent, task: str, started: float) -> None:
    left = MIN_WORK_SECONDS - (time.monotonic() - started)
    if left > 0:
        await asyncio.sleep(left)
    a.busy = max(0, a.busy - 1)
    a.done += 1
    a.last = task
    if a.busy == 0:
        a.status, a.task, a.since = "rest", "", time.time()
    _save_later()
    await _emit(a)


@contextlib.asynccontextmanager
async def work(agent_id: str, task: str):
    """Shu blok davomida agent «ishlayapti». Hech qachon asosiy ishni to'xtatmaydi."""
    a = AGENTS.get(agent_id)
    if a is None:  # bu biznes tarkibida yo‘q agent — ishni bo‘lim rahbari oladi
        c = CATALOG.get(agent_id)
        a = (AGENTS.get(TEAM_LEAD.get(c.team, "jarvis")) if c else None) or AGENTS["jarvis"]
    task = " ".join((task or "").split())[:140]
    a.busy += 1
    a.status, a.task = "work", task
    if a.busy == 1:
        a.since = time.time()
    await _emit(a)
    started = time.monotonic()
    try:
        yield a
    finally:
        # dam olishga o'tish fon vazifasi: ish natijasi kutib qolmaydi
        asyncio.get_running_loop().create_task(_finish(a, task, started))


# ---------------- Jamoaga topshiriq (limitni tejaydigan kichik agent sikli) ----------------
TEAM_MAX_STEPS = 14
TEAM_RESULT_CHARS = 6_000


def _team_prompt(team: str, lead: str) -> str:
    from .org import persona

    members = [a for a in AGENTS.values() if a.team == team and a.id != lead]
    roster = "\n".join(f"- {a.id}: {a.name} — {a.role}" for a in members)
    return (
        persona(lead, 3200) +
        f"\n\n---\nSEN — {AGENTS[lead].name}, RBA Biznes ofisidagi «{TEAM_TITLES[team]}» rahbarisan va o'z sohangning "
        "jahon darajasidagi professionalisan (yuqoridagi yo'riqnoma — sening ish uslubing). Direktorga hisobot berasan.\n"
        f"Jamoang (har biri o'z sohasining professionali):\n{roster}\n"
        "Murakkab yoki mutaxassis fikri kerak bo'lgan savolni ask_member bilan tegishli xodimga ber — u o'z sohasi "
        "bo'yicha professional javob qaytaradi. Topshiriqni vositalar bilan oxirigacha bajar, natijani tekshir. "
        "Savol bera olmaysan — ma'lumot yetmasa, oqilona taxmin qil va hisobotda ayt. Raqam va faktlarni o'ylab topma.\n"
        "Oxirida Direktorga QISQA hisobot yoz (til: " + __import__("jarvis.business", fromlist=["x"]).reply_lang() + "): nima qilindi, natija (fayl yo'llari, havolalar, "
        "raqamlar), nima qolgan. Uzun matnni faylga yoz va faqat yo'lini ayt."
    )


def _ask_member_schema(team: str, lead: str) -> dict[str, Any]:
    ids = [a.id for a in AGENTS.values() if a.team == team and a.id != lead]
    return {"type": "function", "function": {
        "name": "ask_member", "description": "Ask a specialist in your team for a professional answer, draft, plan or review.",
        "parameters": {"type": "object", "properties": {
            "member": {"type": "string", "enum": ids},
            "question": {"type": "string", "description": "Full question with all context"}},
            "required": ["member", "question"]}}}


async def _ask_member(member: str, question: str) -> str:
    from .llm import router
    from .org import persona

    a = AGENTS.get(member)
    if not a:
        return "Bunday xodim yo'q."
    system = (persona(member, 3000) + f"\n\n---\nSEN — {a.name}, {a.role}, RBA Biznes ofisidagi «{TEAM_TITLES[a.team]}» "
              "xodimisan va o'z sohangning professionalisan. Rahbaring savoliga professional, amaliy, tayyor javob ber "
              "(til: " + __import__("jarvis.business", fromlist=["x"]).reply_lang() + "). Fakt va raqamlarni o'ylab topma; taxmin bo'lsa — ayt.")
    async with work(member, question):
        try:
            res = await asyncio.wait_for(router.chat([{"role": "system", "content": system},
                                                      {"role": "user", "content": question}],
                                                     None, temperature=0.5, spread=True), timeout=180)
        except Exception as exc:  # noqa: BLE001
            return f"{a.name} javob bera olmadi: {exc}"
    return f"[{a.name} — {a.role}]\n" + (res.text or "").strip()[:3000]


async def run_team_task(team: str, task: str, ctx: Any = None, autonomous: bool = False) -> str:
    from . import org, tools
    from .llm import AllProvidersFailed, NoProviderConfigured, assistant_message, router

    if team not in TEAM_TOOLS:
        raise ValueError(f"Bunday jamoa yo'q: {team}")
    lead = TEAM_LEAD[team]
    names = [n for n in TEAM_TOOLS[team] if n in tools.REGISTRY and tools.REGISTRY[n].is_available()]
    schemas = [tools.REGISTRY[n].schema() for n in names] + [_ask_member_schema(team, lead)]
    from .tools.memory import read_memory

    mem = (read_memory() or "")[:2000]
    user = (f"Kompaniya va egasi haqida qisqacha:\n{mem}\n\n" if mem else "") + f"Topshiriq:\n{task}"
    if autonomous:
        user += "\n\n(Mustaqil rejim: xavfli amallar — yuklash, yuborish, o'chirish, buyruq ishga tushirish — bajarilmaydi.)"
    messages: list[dict[str, Any]] = [{"role": "system", "content": _team_prompt(team, lead)},
                                      {"role": "user", "content": user}]
    last_text, result_text = "", ""
    async with work(lead, task):
        for _ in range(TEAM_MAX_STEPS):
            _shrink_old_tool_results(messages)
            try:
                result = await router.chat(messages, schemas, temperature=0.4, spread=True)
            except (AllProvidersFailed, NoProviderConfigured) as exc:
                result_text = f"{TEAM_TITLES[team]} ishni tugata olmadi: AI javob bermadi ({exc})."
                break
            messages.append(assistant_message(result))
            last_text = (result.text or "").strip() or last_text
            if not result.tool_calls:
                result_text = last_text or "Jamoa bo'sh hisobot qaytardi."
                break
            for call in result.tool_calls:
                text = await _team_tool(team, call, ctx, autonomous)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
        else:
            # qadamlar tugadi — vositasiz, yig'ilgan ma'lumot bilan yakuniy hisobot so'raymiz
            _shrink_old_tool_results(messages, keep=0)
            messages.append({"role": "user", "content": "Qadamlar tugadi. Endi hech qanday vosita chaqirma — shu "
                             "paytgacha topgan ma'lumotlaring bilan topshiriqqa yakuniy, aniq javob yoz; nima "
                             "qilinmay qolganini ham ayt."})
            try:
                final = await router.chat(messages, None, temperature=0.3, spread=True)
                result_text = (final.text or "").strip() or last_text
            except (AllProvidersFailed, NoProviderConfigured):
                result_text = last_text
            result_text = (result_text or "") + f"\n\n(Jamoa {TEAM_MAX_STEPS} qadam limitiga yetdi.)"
    await org.add_report(lead, org.reports_to(lead), task.split("\n", 1)[0][:140], result_text)
    return result_text


def _shrink_old_tool_results(messages: list[dict[str, Any]], keep: int = 2, limit: int = 1500) -> None:
    """Eski vosita natijalarini qisqartiradi — bepul modellarning daqiqalik token limitiga sig'ish uchun."""
    idx = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    for i in (idx[:-keep] if keep else idx):
        c = messages[i].get("content") or ""
        if isinstance(c, str) and len(c) > limit:
            messages[i]["content"] = c[:limit] + "\n…(qisqartirildi)"


async def _team_tool(team: str, call: Any, ctx: Any, autonomous: bool = False) -> str:
    from . import tools

    try:
        args = call.parsed_args()
    except json.JSONDecodeError:
        return "Xato: arguments JSON noto'g'ri. To'g'ri JSON bilan qayta chaqiring."
    if call.name == "ask_member":
        if ctx:
            m = AGENTS.get(args.get("member", ""))
            await ctx.progress(f"{AGENTS[TEAM_LEAD[team]].name} → {m.name if m else '?'}: maslahat")
        return await _ask_member(str(args.get("member", "")), str(args.get("question", "")))
    if call.name not in TEAM_TOOLS[team]:
        return f"Bu vosita jamoangizda yo'q: {call.name}."
    aid = agent_for_tool(call.name, team)
    label = tools.label_of(call.name)
    if ctx:
        await ctx.progress(f"{AGENTS[aid].name} ({TEAM_TITLES[team]}): {label}")
    t = tools.REGISTRY.get(call.name)
    if t and t.risk_for(args) == "ask":
        if autonomous:
            return "Mustaqil rejimda bu amal bajarilmaydi (egasining ruxsati kerak). Natijani hisobotda taklif sifatida yoz."
        if _brain is not None:
            ok, why = await _brain.allow(call.name, args)
            if not ok:
                return why
    async with work(aid, f"{label}: {tools.describe_args(args, 90)}"):
        text, _err = await tools.run_tool(call.name, args, tools.ToolContext(notify=ctx.notify if ctx else None))
    return text[:TEAM_RESULT_CHARS]
