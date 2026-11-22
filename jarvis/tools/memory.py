"""Xotira va eslatmalar vositalari."""
from __future__ import annotations

from datetime import datetime, timedelta

from .. import config
from ..store import WEEKDAYS, reminders
from . import P, ToolError, params, tool

MEMORY_FILE = config.WORKSPACE / "CLAUDE.md"
SECTION = "## Foydalanuvchi haqida"


def read_memory() -> str:
    try:
        return MEMORY_FILE.read_text(encoding="utf-8")
    except OSError:
        return ""


def now_text() -> str:
    now = datetime.now()
    return f"{now:%Y-%m-%d %H:%M} ({WEEKDAYS[now.weekday()]})"


@tool(
    "remember", "Eslab qolish",
    "Save a durable fact about the user or their business to long-term memory (name, business, products, "
    "preferences, accounts, goals). Never store passwords, card numbers or API keys.",
    params(["fact"], fact=P("string", "One short sentence")),
)
async def remember(fact: str, ctx=None) -> str:
    fact = " ".join(fact.split())
    low = fact.lower()
    if any(w in low for w in ("parol", "password", "karta raqam", "cvv", "api key", "token", "sk-")):
        raise ToolError("Maxfiy ma'lumotni xotiraga yozmayman.")
    text = read_memory() or f"# RBA Biznes xotirasi\n\n{SECTION}\n"
    if fact.lower() in text.lower():
        return "Bu allaqachon xotirada bor."
    if SECTION in text:
        head, tail = text.split(SECTION, 1)
        lines = tail.split("\n")
        insert_at = 1
        while insert_at < len(lines) and lines[insert_at].startswith("- "):
            insert_at += 1
        lines.insert(insert_at, f"- {fact}")
        text = head + SECTION + "\n".join(lines)
    else:
        text = text.rstrip() + f"\n\n{SECTION}\n- {fact}\n"
    MEMORY_FILE.write_text(text, encoding="utf-8")
    return f"Eslab qoldim: {fact}"


@tool("get_time", "Vaqt", "Current local date, time and weekday.")
async def get_time(ctx=None) -> str:
    return f"Hozir: {now_text()}"


@tool(
    "set_reminder", "Eslatma qo'yish",
    "Set a reminder. Give either 'time' (YYYY-MM-DD HH:MM local) or 'minutes_from_now'. "
    "It is spoken in the Jarvis window and sent to the owner's Telegram if connected.",
    params(["text"], text=P("string"), time=P("string", "YYYY-MM-DD HH:MM"),
           minutes_from_now=P("number")),
)
async def set_reminder(text: str, time: str | None = None, minutes_from_now: float | None = None,
                       ctx=None) -> str:
    if minutes_from_now is not None:
        when = datetime.now() + timedelta(minutes=float(minutes_from_now))
    elif time:
        try:
            when = datetime.strptime(time.strip(), "%Y-%m-%d %H:%M")
        except ValueError as exc:
            raise ToolError("time formati: YYYY-MM-DD HH:MM") from exc
    else:
        raise ToolError("time yoki minutes_from_now kerak")
    if when < datetime.now() - timedelta(minutes=1):
        raise ToolError(f"Bu vaqt o'tib ketgan. Hozir: {now_text()}")
    item = reminders.add(when, text)
    return f"Eslatma qo'yildi: {item['vaqt']} — {text} (id {item['id']})"


@tool("list_reminders", "Eslatmalar", "List pending reminders.")
async def list_reminders(ctx=None) -> str:
    if not reminders.items:
        return f"Eslatmalar yo'q. Hozir: {now_text()}"
    return f"Hozir: {now_text()}\n" + "\n".join(f"- [{i['id']}] {i['vaqt']} — {i['matn']}" for i in reminders.items)


@tool("delete_reminder", "Eslatmani o'chirish", "Delete a reminder by id.", params(["id"], id=P("string")))
async def delete_reminder(id: str, ctx=None) -> str:  # noqa: A002
    if reminders.remove(id):
        return "O'chirildi."
    raise ToolError("Bunday eslatma yo'q.")
