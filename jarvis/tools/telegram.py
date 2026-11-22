"""Telegram vositasi: egasiga (foydalanuvchining o'ziga) xabar yoki fayl yuborish."""
from __future__ import annotations

from ..integrations import telegram as tg
from ..integrations.telegram_user import account
from . import P, ToolError, params, tool
from .files import resolve


def _bot_ready() -> bool:
    return tg.connected() and bool(tg.owner_chat())


def _caller_ok() -> bool:
    from ..integrations import tg_caller

    return tg_caller.connected()


def _ready() -> bool:
    return _bot_ready() or account.connected() or _caller_ok()


@tool(
    "telegram_to_owner", "Telegramga yuborish",
    "Send a message and/or a file (video, report, image) to the USER's own Telegram — via the Jarvis bot, or to "
    "their «Saved Messages» if their personal account is connected. Use when the user asks to send something "
    "to their phone/Telegram.",
    params([], text=P("string"), file_path=P("string")),
    available=_ready, timeout=320,
)
async def telegram_to_owner(text: str = "", file_path: str = "", ctx=None) -> str:
    if not text and not file_path:
        raise ToolError("text yoki file_path kerak")
    path = str(resolve(file_path)) if file_path else ""
    if _bot_ready():
        chat = tg.owner_chat()
        if path:
            await tg.send_file(chat, path, caption=text)
        else:
            await tg.send_message(chat, text)
        return "Telegram botingiz orqali yuborildi."
    if account.connected():
        if path:
            await account.send_file_to_self(path, caption=text)
        else:
            await account.send("me", text)
        return "Telegramdagi «Saqlangan xabarlar» ga yuborildi."
    from ..integrations.tg_caller import caller

    await caller.send_to_owner(text, path)
    return "Yordamchining Telegram akkauntidan sizga (shaxsiy chatga) yuborildi."


def _caller_ready() -> bool:
    from ..integrations import tg_caller

    return tg_caller.connected()


@tool(
    "call_owner", "Egaga qo'ng'iroq qilish",
    "Phone the USER via Telegram voice call from Jarvis's own account and say a report out loud. Jarvis first asks "
    "whether to speak Uzbek or Russian, then reads the report in that language. The call is TWO-WAY: after the "
    "report Jarvis asks 'any questions or tasks?' and keeps talking — the user can ask questions by voice and give "
    "voice tasks, which Jarvis executes on the PC and answers out loud. The user can also phone Jarvis's own Telegram "
    "number at any time to talk the same way. So if the user asks 'can you talk with me on the phone / Q&A by "
    "phone?' — the answer is YES: call them with this tool (a short greeting as `report` is fine). Write `report` in "
    "Uzbek. Use when the user asks to be called, or for important news. Falls back to text if not answered.",
    params(["report"], report=P("string")),
    available=_caller_ready, timeout=320,
)
async def call_owner(report: str, ctx=None) -> str:
    from ..integrations import tg_caller

    if not report.strip():
        raise ToolError("report bo'sh")
    return await tg_caller.report(report.strip())
