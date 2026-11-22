"""Bo'limlar: workspace\\.claude\\agents\\*.md dagi mutaxassis agentlarga bepul model orqali savol berish.

Har bir agent fayli — mutaxassisning ko'rsatmasi (The Agency, Agent Skills). Bu vosita shu ko'rsatmani
tizim xabari qilib, vazifani bepul modelga (Gemini va boshqalar) beradi. Pul ketmaydi.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from .. import config
from . import P, ToolError, params, tool
from .memory import read_memory

log = logging.getLogger("jarvis.departments")

AGENTS_DIR = config.WORKSPACE / ".claude" / "agents"
MAX_PROMPT_CHARS = 14_000  # juda uzun ko'rsatmalar bepul modelni sekinlashtiradi
MAX_MEMORY_CHARS = 3_000


def _parse(path: Path) -> tuple[str, str, str] | None:
    """(nomi, qisqa tavsif, ko'rsatma matni) — frontmatter bo'lmasa None."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    _, head, body = text.split("---", 2)
    meta: dict[str, str] = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip().strip('"').strip("'")
    name = meta.get("name") or path.stem
    desc = meta.get("description", "")
    return name, desc, body.strip()


@lru_cache(maxsize=1)
def _catalog(_mtime: float) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for path in sorted(AGENTS_DIR.glob("*.md")):
        try:
            parsed = _parse(path)
        except (OSError, ValueError):
            log.warning("Agent faylini o'qib bo'lmadi: %s", path, exc_info=True)
            continue
        if parsed:
            name, desc, body = parsed
            out[name] = (desc, body)
    return out


def catalog() -> dict[str, tuple[str, str]]:
    try:
        mtime = AGENTS_DIR.stat().st_mtime
    except OSError:
        return {}
    return _catalog(mtime)


def _short(desc: str) -> str:
    """'Sotuv bo'limi — Expert ...' → 'Sotuv bo'limi'; yorliq bo'lmasa — tavsif boshi."""
    label, sep, _ = desc.partition(" — ")
    return label if sep else desc[:60]


def _menu() -> str:
    cat = catalog()
    if not cat:
        return "(hozircha bo'lim yo'q)"
    return "; ".join(f"{name} = {_short(desc)}" for name, (desc, _) in cat.items())


def _user_context() -> str:
    mem = read_memory()
    return mem[:MAX_MEMORY_CHARS] if mem else ""


def _specialists() -> str:
    from .. import office

    return "; ".join(f"{a.id} = {a.role.split(' — ')[0]}" for a in office.CATALOG.values() if a.id not in ("jarvis",))


@tool(
    "ask_department", "Mutaxassisdan so'rash",
    "Ask ONE specialist of the office for a professional answer, draft, plan or review (no tools — give all facts "
    "in `task`): e.g. reklama (ads strategy/targeting), kontent (post texts), osish (marketing strategy), sotuvchi "
    "(sales scripts, objection handling), taklif (offers), nazoratchi/buxgalter/tahlilchi (finance), yordam (support "
    "replies), trend (market). For multi-step work with tools use team_task instead. Specialists: " + _specialists(),
    params(
        ["department", "task"],
        department=P("string", "Specialist id exactly as listed, e.g. reklama"),
        task=P("string", "The full task with all context and the facts already collected"),
    ),
    timeout=240.0,
)
async def ask_department(department: str, task: str, ctx=None) -> str:
    from .. import business, office

    key = department.strip().lower()
    if key not in office.CATALOG:
        matches = [n for n in office.CATALOG if key and key in n]
        if len(matches) != 1:
            raise ToolError(f"Bunday mutaxassis yo'q: {department}. Mavjudlari: {', '.join(office.CATALOG)}")
        key = matches[0]
    if key not in office.AGENTS:  # bu biznes tarkibida yo'q — shu bo'lim rahbari javob beradi
        key = office.TEAM_LEAD.get(office.CATALOG[key].team, "direktor")
    if ctx:
        await ctx.progress(f"{office.AGENTS[key].name} ishlayapti…")
    return await office._ask_member(key, f"BIZNES:\n{business.summary(2000)}\n\nVAZIFA:\n{task}")


_TEAM_IDS = ["marketing", "video", "sales", "it", "eng", "finance", "research"]


@tool(
    "team_task", "Jamoaga topshiriq",
    "Delegate a whole multi-step job to one office team; the team works with its own small tool set and returns "
    "only a short report. PREFER this for longer jobs (3+ tool steps) inside one area — it uses far fewer AI tokens "
    "than doing every step yourself. Teams: marketing (content plan, posts, publishing, paid ads: create/check/"
    "pause campaigns, competitor and trend analysis), video (ad videos and Reels from the business facts and the "
    "owner's photos, beat-synced montage, voice-over, editing, Shorts cutting, translation), sales (CRM pipeline: "
    "deals, follow-ups, offers, sales scripts), it (integrations, computer, files, small programs via the code "
    "agent), eng = service & operations (orders, bookings, reminders, support quality), finance (ledger, payment "
    "control, ad spend, reports), research (web/market/competitor research). Write `task` with ALL context the team "
    "needs (goal, files, numbers, language, output format) — the team cannot ask questions. Do simple 1-2 step "
    "things yourself.",
    params(["team", "task"], team=P("string", enum=_TEAM_IDS),
           task=P("string", "Complete task with all context, facts and the expected result")),
    timeout=1500.0,
)
async def team_task(team: str, task: str, ctx=None) -> str:
    from .. import office

    try:
        return await office.run_team_task(team.strip(), task, ctx)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc



@tool(
    "director_task", "Direktorga topshiriq",
    "Give a BIG goal to the office Director (Bahodir). He plans it, splits it into tasks for several teams "
    "(marketing, video, sales, it, eng, finance, research), runs them one after another (each team uses its "
    "professional specialists), checks the results and returns a final report for the owner (also saved as a file). "
    "Use for goals that need 2+ teams or planning (e.g. 'bring 50 new customers this month: research, content plan, "
    "ad campaign', 'weekly sales and marketing review'). For a job inside one team use team_task.",
    params(["goal"], goal=P("string", "The goal with all context: what, why, constraints, expected result"),
           max_steps=P("integer", "Max team tasks (1-5), default 4")),
    timeout=3600.0,
)
async def director_task(goal: str, max_steps: int = 4, ctx=None) -> str:
    from .. import org

    return await org.director_task(goal.strip(), ctx, autonomous=False, max_steps=max(1, min(5, int(max_steps or 4))))
