"""Jarvis miyasi: Claude Agent SDK sessiyasini boshqaradi."""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ClaudeSDKError,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolPermissionContext,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from . import claude_bridge, config
from . import tools as registry
from .persona import build_persona

log = logging.getLogger("jarvis.brain")
Broadcast = Callable[[dict[str, Any]], Awaitable[None]]

STATE_FILE = config.DATA / "state.json"

# Ruxsat so'ramasdan bajariladigan vositalar (faqat o'qish, internet, eslatmalar,
# hamda video/tahlil uchun xavfsiz buyruqlar).
AUTO_ALLOWED = [
    "Read", "Glob", "Grep", "WebSearch", "WebFetch", "TodoWrite", "Skill", "Task", "Agent",
    "Bash(yt-dlp *)", "Bash(ffprobe *)", "Bash(ffmpeg *)", "Bash(edge-tts *)",
]
# Jarvis vositalari (mcp__jt__*) bu ro'yxatda emas: ularni _can_use_tool har biri uchun xavf darajasiga
# qarab o'zi hal qiladi (xavfsiz — darhol, xavfli — foydalanuvchidan so'raydi).

TOOL_LABELS = {
    "Bash": "Buyruq",
    "PowerShell": "PowerShell",
    "Read": "Fayl o'qish",
    "Write": "Fayl yozish",
    "Edit": "Faylni tahrirlash",
    "MultiEdit": "Faylni tahrirlash",
    "NotebookEdit": "Notebook tahrirlash",
    "Glob": "Fayl qidirish",
    "Grep": "Matn qidirish",
    "WebSearch": "Internetda qidirish",
    "WebFetch": "Sahifani o'qish",
    "TodoWrite": "Reja",
    "Skill": "Ko'nikma",
    "Task": "Yordamchi agent",
    "Agent": "Yordamchi agent",
    "ToolSearch": "Vosita qidirish",
}


def tool_label(name: str) -> str:
    reg_name = claude_bridge.registry_name(name)
    if reg_name:
        return registry.label_of(reg_name)
    return TOOL_LABELS.get(name, name.replace("mcp__", "").replace("__", " › "))


def tool_detail(name: str, data: dict[str, Any], limit: int = 220) -> str:
    if claude_bridge.registry_name(name):
        return registry.describe_args(data, limit)
    for key in ("command", "file_path", "path", "url", "query", "pattern", "skill",
                "description", "matn", "prompt"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            text = value.strip()
            break
    else:
        if name == "TodoWrite":
            todos = data.get("todos") or []
            text = "; ".join(t.get("content", "") for t in todos if isinstance(t, dict))
        else:
            text = json.dumps(data, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _load_state() -> dict[str, Any]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state(state: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


class Brain:
    def __init__(self, broadcast: Broadcast):
        self.broadcast = broadcast
        self.inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.client: ClaudeSDKClient | None = None
        state = _load_state()
        self.session_id: str | None = state.get("session_id")
        self.auto_approve: bool = bool(state.get("auto_approve", False))
        self.busy = False
        self.always_allowed: set[str] = set()
        self.pending: dict[str, asyncio.Future[str]] = {}
        self._ids = itertools.count(1)

    # ---------- holat ----------
    def status(self) -> dict[str, Any]:
        return {
            "type": "status",
            "engine": "claude",
            "busy": self.busy,
            "auto": self.auto_approve,
            "session": self.session_id,
            "has_key": config.has_credentials(),
            "model": config.MODEL,
            "workspace": str(config.WORKSPACE),
            "pending": [
                {"id": rid} for rid in self.pending
            ],
        }

    def _persist(self) -> None:
        _save_state({"session_id": self.session_id, "auto_approve": self.auto_approve})

    async def set_auto(self, value: bool) -> None:
        self.auto_approve = value
        self._persist()
        if value:
            for rid in list(self.pending):
                self.answer_permission(rid, "allow")
        await self.broadcast(self.status())

    # ---------- ruxsatlar ----------
    async def _can_use_tool(
        self, tool_name: str, tool_input: dict[str, Any], context: ToolPermissionContext
    ) -> PermissionResultAllow | PermissionResultDeny:
        from . import tools as _tools

        money = tool_name.split("__")[-1] in _tools.NEVER_AUTO  # pul/ommaviy amal — umumiy avto rejim o'tkazmaydi
        if (self.auto_approve or tool_name in self.always_allowed) and not (
                money and claude_bridge.risk(tool_name, tool_input) != "safe"):
            return PermissionResultAllow()
        if claude_bridge.risk(tool_name, tool_input) == "safe":
            return PermissionResultAllow()
        rid = str(next(self._ids))
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self.pending[rid] = future
        await self.broadcast({
            "type": "permission",
            "id": rid,
            "tool": tool_name,
            "label": tool_label(tool_name),
            "detail": tool_detail(tool_name, tool_input, limit=3000),
        })
        try:
            decision = await asyncio.wait_for(future, timeout=900)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            decision = "deny"
        finally:
            self.pending.pop(rid, None)
            await self.broadcast({"type": "permission_closed", "id": rid})
        if decision == "always":
            if not money:
                self.always_allowed.add(tool_name)
            return PermissionResultAllow()
        if decision == "allow":
            return PermissionResultAllow()
        return PermissionResultDeny(
            message="Foydalanuvchi bu amalga ruxsat bermadi. Uni bajarma; boshqa yo'l taklif qil "
            "yoki nima qilish kerakligini so'ra."
        )

    async def _notify(self, text: str) -> None:
        await self.broadcast({"type": "phase", "text": text})

    def answer_permission(self, rid: str, decision: str) -> None:
        future = self.pending.get(rid)
        if future and not future.done():
            future.set_result(decision)

    def _deny_all_pending(self) -> None:
        for rid in list(self.pending):
            self.answer_permission(rid, "deny")

    # ---------- ulanish ----------
    def _options(self, resume: str | None) -> ClaudeAgentOptions:
        path = str(config.VENV_SCRIPTS) + os.pathsep + os.environ.get("PATH", "")
        return ClaudeAgentOptions(
            model=config.MODEL,
            effort=config.EFFORT,
            cwd=str(config.WORKSPACE),
            system_prompt={"type": "preset", "preset": "claude_code", "append": build_persona()},
            setting_sources=["project"],
            skills="all",
            permission_mode="acceptEdits",
            allowed_tools=AUTO_ALLOWED,
            disallowed_tools=["AskUserQuestion"],
            mcp_servers={claude_bridge.SERVER_KEY: claude_bridge.build(self._notify)},
            can_use_tool=self._can_use_tool,
            include_partial_messages=True,
            resume=resume,
            env={"PATH": path, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
            stderr=lambda line: log.debug("cli: %s", line.rstrip()),
        )

    async def _connect(self) -> None:
        resume = self.session_id
        try:
            self.client = ClaudeSDKClient(self._options(resume))
            await self.client.connect()
        except Exception:
            self.client = None
            if not resume:
                raise
            log.warning("Eski suhbatni tiklab bo'lmadi, yangisi boshlanadi", exc_info=True)
            self.session_id = None
            self._persist()
            self.client = ClaudeSDKClient(self._options(None))
            await self.client.connect()

    async def _disconnect(self) -> None:
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:  # noqa: BLE001
                log.debug("disconnect xatosi", exc_info=True)
            self.client = None

    async def interrupt(self) -> None:
        self._deny_all_pending()
        if self.client is not None and self.busy:
            try:
                await self.client.interrupt()
            except Exception:  # noqa: BLE001
                log.warning("interrupt xatosi", exc_info=True)

    # ---------- asosiy sikl ----------
    async def run(self) -> None:
        """Bitta vazifa (task) mijozni ulaydi, ishlatadi va uzadi."""
        try:
            while True:
                item = await self.inbox.get()
                kind = item.get("type")
                if kind == "new_session":
                    await self._disconnect()
                    self.session_id = None
                    self.always_allowed.clear()
                    self._persist()
                    await self.broadcast({"type": "cleared"})
                    await self.broadcast(self.status())
                    continue
                if kind != "user":
                    continue
                if not config.has_credentials():
                    await self.broadcast({
                        "type": "error",
                        "text": "API kalit topilmadi. Dastur papkasidagi .env faylidagi ANTHROPIC_API_KEY= "
                                "qatoriga kalitingizni qo'ying, saqlang va xabarni qayta yuboring.",
                    })
                    await self.broadcast({"type": "done", "result": "", "error": True})
                    continue
                await self._turn(item["text"])
        finally:
            self._deny_all_pending()
            await self._disconnect()

    async def _turn(self, text: str) -> None:
        self.busy = True
        await self.broadcast(self.status())
        try:
            if self.client is None:
                await self.broadcast({"type": "phase", "text": "Miya ishga tushirilmoqda…"})
                await self._connect()
            assert self.client is not None
            await self.client.query(text)
            await self._consume()
        except ClaudeSDKError as exc:
            log.exception("SDK xatosi")
            await self._disconnect()
            await self.broadcast({"type": "error", "text": f"Ichki xato: {exc}"})
            await self.broadcast({"type": "done", "result": "", "error": True})
        except Exception as exc:  # noqa: BLE001
            log.exception("Kutilmagan xato")
            await self._disconnect()
            await self.broadcast({"type": "error", "text": f"Kutilmagan xato: {exc!r}"})
            await self.broadcast({"type": "done", "result": "", "error": True})
        finally:
            self.busy = False
            self._persist()
            await self.broadcast(self.status())

    async def _consume(self) -> None:
        assert self.client is not None
        streamed_text = False
        async for msg in self.client.receive_response():
            if isinstance(msg, StreamEvent):
                ev = msg.event or {}
                if ev.get("type") == "content_block_delta":
                    delta = ev.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        streamed_text = True
                        await self.broadcast({"type": "delta", "text": delta["text"]})
            elif isinstance(msg, AssistantMessage):
                sub = msg.parent_tool_use_id is not None
                for block in msg.content:
                    if isinstance(block, TextBlock) and not sub and not streamed_text and block.text:
                        await self.broadcast({"type": "delta", "text": block.text})
                    elif isinstance(block, ToolUseBlock):
                        await self.broadcast({
                            "type": "tool",
                            "id": block.id,
                            "name": block.name,
                            "label": tool_label(block.name),
                            "detail": tool_detail(block.name, block.input or {}),
                            "sub": sub,
                        })
                streamed_text = False
                if msg.error:
                    await self.broadcast({"type": "error", "text": _assistant_error(msg.error)})
            elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
                for block in msg.content:
                    if isinstance(block, ToolResultBlock):
                        await self.broadcast({
                            "type": "tool_done", "id": block.tool_use_id, "error": bool(block.is_error),
                        })
            elif isinstance(msg, SystemMessage):
                if msg.subtype == "init":
                    sid = (msg.data or {}).get("session_id")
                    if sid:
                        self.session_id = sid
                        self._persist()
            elif isinstance(msg, ResultMessage):
                self.session_id = msg.session_id or self.session_id
                self._persist()
                error_text = ""
                if msg.is_error:
                    if msg.stop_reason == "refusal":
                        error_text = "Bu so'rovni bajara olmayman (xavfsizlik cheklovi)."
                    elif msg.subtype == "error_max_turns":
                        error_text = "Vazifa juda uzun bo'lib ketdi, to'xtatildi."
                    elif msg.terminal_reason in ("aborted_streaming", "aborted_tools"):
                        error_text = ""
                    else:
                        error_text = msg.result or "; ".join(msg.errors or []) or "Noma'lum xato."
                if error_text:
                    await self.broadcast({"type": "error", "text": error_text})
                await self.broadcast({
                    "type": "done",
                    "result": msg.result or "",
                    "error": bool(msg.is_error),
                    "cost": msg.total_cost_usd,
                    "seconds": round((msg.duration_ms or 0) / 1000, 1),
                })


def _assistant_error(code: str) -> str:
    return {
        "authentication_failed": "API kalit noto'g'ri yoki bekor qilingan. .env faylini tekshiring.",
        "billing_error": "Anthropic hisobingizda mablag' yo'q. console.anthropic.com da to'ldiring.",
        "rate_limit": "So'rovlar chegarasiga yetildi, biroz kuting.",
        "server_error": "Anthropic serverida vaqtinchalik xato. Qayta urinib ko'ring.",
        "invalid_request": "So'rov noto'g'ri tuzilgan.",
    }.get(code, f"Xato: {code}")
