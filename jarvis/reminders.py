"""Claude rejimi uchun eslatma vositalari (Claude Agent SDK formatida)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool

from .store import TIME_FMT, WEEKDAYS
from .store import reminders as store


def _text(msg: str, error: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"content": [{"type": "text", "text": msg}]}
    if error:
        out["is_error"] = True
    return out


def _now_str() -> str:
    now = datetime.now()
    return f"{now.strftime(TIME_FMT)} ({WEEKDAYS[now.weekday()]})"


@tool(
    "get_time",
    "Kompyuterning hozirgi mahalliy sanasi, vaqti va hafta kunini qaytaradi.",
    {"type": "object", "properties": {}},
)
async def get_time(args: dict[str, Any]) -> dict[str, Any]:
    return _text(f"Hozir: {_now_str()}")


@tool(
    "set_reminder",
    "Foydalanuvchiga eslatma qo'yadi. Vaqt kelganda Jarvis oynasida ovoz bilan aytiladi. "
    "Yoki 'vaqt' (YYYY-MM-DD HH:MM, mahalliy vaqt), yoki 'daqiqadan_keyin' ni bering.",
    {
        "type": "object",
        "properties": {
            "matn": {"type": "string", "description": "Nimani eslatish kerak"},
            "vaqt": {"type": "string", "description": "YYYY-MM-DD HH:MM formatida mahalliy vaqt"},
            "daqiqadan_keyin": {"type": "number", "description": "Hozirdan necha daqiqa keyin"},
        },
        "required": ["matn"],
    },
)
async def set_reminder(args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("matn", "")).strip()
    if not text:
        return _text("Eslatma matni bo'sh.", error=True)
    if args.get("daqiqadan_keyin") is not None:
        when = datetime.now() + timedelta(minutes=float(args["daqiqadan_keyin"]))
    elif args.get("vaqt"):
        try:
            when = datetime.strptime(str(args["vaqt"]).strip(), TIME_FMT)
        except ValueError:
            return _text("Vaqt formati noto'g'ri. YYYY-MM-DD HH:MM bo'lishi kerak.", error=True)
    else:
        return _text("'vaqt' yoki 'daqiqadan_keyin' kerak.", error=True)
    if when < datetime.now() - timedelta(minutes=1):
        return _text(f"Bu vaqt o'tib ketgan. Hozir: {_now_str()}", error=True)
    item = store.add(when, text)
    return _text(f"Eslatma qo'yildi: {item['vaqt']} — {text} (id: {item['id']})")


@tool(
    "list_reminders",
    "Barcha kutilayotgan eslatmalarni ro'yxatini qaytaradi.",
    {"type": "object", "properties": {}},
)
async def list_reminders(args: dict[str, Any]) -> dict[str, Any]:
    if not store.items:
        return _text(f"Eslatmalar yo'q. Hozir: {_now_str()}")
    lines = [f"- [{i['id']}] {i['vaqt']} — {i['matn']}" for i in store.items]
    return _text(f"Hozir: {_now_str()}\n" + "\n".join(lines))


@tool(
    "delete_reminder",
    "Eslatmani id bo'yicha o'chiradi.",
    {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
)
async def delete_reminder(args: dict[str, Any]) -> dict[str, Any]:
    if store.remove(str(args.get("id", ""))):
        return _text("Eslatma o'chirildi.")
    return _text("Bunday id li eslatma topilmadi.", error=True)


server = create_sdk_mcp_server(
    name="jarvis",
    version="1.0.0",
    tools=[get_time, set_reminder, list_reminders, delete_reminder],
)
TOOL_NAMES = [f"mcp__jarvis__{n}" for n in ("get_time", "set_reminder", "list_reminders", "delete_reminder")]
