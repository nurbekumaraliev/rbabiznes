"""Bepul Jarvis miyasi: o'z agent sikli (OpenAI formatidagi bepul modellar + Jarvis vositalari)."""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from . import config, office, settings, tools
from .llm import AllProvidersFailed, NoProviderConfigured, assistant_message, router
from .prompts import jarvis_system_prompt

log = logging.getLogger("jarvis.agent")
Broadcast = Callable[[dict[str, Any]], Awaitable[None]]

HISTORY_FILE = config.DATA / "history.json"
STATE_FILE = config.DATA / "state.json"
MAX_STEPS = 30
HISTORY_BUDGET_CHARS = 45_000
OLD_TOOL_RESULT_CHARS = 1_500


def _load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _size(msg: dict[str, Any]) -> int:
    n = len(msg.get("content") or "") if isinstance(msg.get("content"), str) else 200
    for c in msg.get("tool_calls") or []:
        n += len(c.get("function", {}).get("arguments", "")) + 40
    return n + 20


class FreeBrain:
    engine = "free"

    def __init__(self, broadcast: Broadcast):
        self.broadcast = broadcast
        self.inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.history: list[dict[str, Any]] = _load_json(HISTORY_FILE, [])
        state = _load_json(STATE_FILE, {})
        self.auto_approve = bool(state.get("auto_approve", False))
        self.busy = False
        self.always_allowed: set[str] = set()
        self.pending: dict[str, asyncio.Future[str]] = {}
        self._ids = itertools.count(1)
        self._task: asyncio.Task | None = None
        tools.load_all()
        self._repair_history()

    # ---------- holat ----------
    def status(self) -> dict[str, Any]:
        configured = any((settings.get("llm", p, "api_key") or "")
                         for p in ("gemini", "groq", "cloudflare", "nvidia", "mistral", "openrouter"))
        return {
            "type": "status",
            "engine": "free",
            "busy": self.busy,
            "auto": self.auto_approve,
            "session": "free" if self.history else None,
            "has_key": configured,
            "model": router.last_used or "bepul modellar",
            "workspace": str(config.WORKSPACE),
        }

    def _persist(self) -> None:
        state = _load_json(STATE_FILE, {})
        state["auto_approve"] = self.auto_approve
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp = HISTORY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.history[-400:], ensure_ascii=False), encoding="utf-8")
        tmp.replace(HISTORY_FILE)

    async def set_auto(self, value: bool) -> None:
        self.auto_approve = value
        self._persist()
        if value:
            for rid in list(self.pending):
                self.answer_permission(rid, "allow")
        await self.broadcast(self.status())

    # ---------- ruxsatlar ----------
    async def _permission(self, name: str, args: dict[str, Any]) -> bool:
        if (self.auto_approve or name in self.always_allowed) and name not in tools.NEVER_AUTO:
            return True
        rid = str(next(self._ids))
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self.pending[rid] = future
        detail = args.get("command") or args.get("path") or json.dumps(args, ensure_ascii=False, indent=1)
        await self.broadcast({"type": "permission", "id": rid, "tool": name, "label": tools.label_of(name),
                              "detail": str(detail)[:3000]})
        try:
            decision = await asyncio.wait_for(future, timeout=900)
        except asyncio.TimeoutError:
            decision = "deny"
        finally:
            self.pending.pop(rid, None)
            await self.broadcast({"type": "permission_closed", "id": rid})
        if decision == "always" and name not in tools.NEVER_AUTO:
            self.always_allowed.add(name)
        return decision in ("allow", "always")

    async def allow(self, name: str, args: dict[str, Any]) -> tuple[bool, str]:
        """Xavfli amal uchun ruxsat (asosiy Jarvis ham, jamoa agentlari ham shu orqali so'raydi)."""
        if getattr(self, "_remote", False) and (name in tools.NEVER_AUTO
                                                or not (self.auto_approve or name in self.always_allowed)):
            return False, ("Bu buyruq telefondan keldi. Bu amal xavfli bo'lishi mumkin va faqat kompyuterdagi "
                           "RBA Biznes oynasida tasdiqlanadi (yoki Avto rejim yoqilgan bo'lsa). Foydalanuvchiga shuni "
                           "ayt yoki xavfsiz yo'l bilan bajar.")
        if await self._permission(name, args):
            return True, ""
        return False, "Foydalanuvchi bu amalga ruxsat bermadi. Bajarma; boshqa yo'l taklif qil yoki so'ra."

    def answer_permission(self, rid: str, decision: str) -> None:
        future = self.pending.get(rid)
        if future and not future.done():
            future.set_result(decision)

    async def interrupt(self) -> None:
        for rid in list(self.pending):
            self.answer_permission(rid, "deny")
        if self._task and not self._task.done():
            self._task.cancel()

    # ---------- tarix ----------
    def _repair_history(self) -> None:
        """Har bir tool_call ga javob borligini ta'minlaydi (to'xtatilgan ishlardan keyin)."""
        fixed: list[dict[str, Any]] = []
        i = 0
        h = self.history
        while i < len(h):
            msg = h[i]
            fixed.append(msg)
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                ids = [c["id"] for c in msg["tool_calls"]]
                j = i + 1
                seen = set()
                while j < len(h) and h[j].get("role") == "tool":
                    seen.add(h[j].get("tool_call_id"))
                    fixed.append(h[j])
                    j += 1
                for cid in ids:
                    if cid not in seen:
                        fixed.append({"role": "tool", "tool_call_id": cid, "content": "To'xtatildi."})
                i = j
                continue
            i += 1
        self.history = fixed

    def _context(self) -> list[dict[str, Any]]:
        """Modelga yuboriladigan tarix: oxiridan byudjet bo'yicha, eski vosita natijalari qisqartiriladi."""
        last_user = max((i for i, m in enumerate(self.history) if m.get("role") == "user"), default=0)
        recent = len(self.history) - 6
        picked: list[dict[str, Any]] = []
        total = 0
        for idx in range(len(self.history) - 1, -1, -1):
            msg = self.history[idx]
            if msg.get("role") == "tool" and idx < recent:
                cap = OLD_TOOL_RESULT_CHARS if idx < last_user else 4_000
                if len(msg.get("content") or "") > cap:
                    msg = dict(msg)
                    msg["content"] = msg["content"][:cap] + "\n…(qisqartirildi)"
            size = _size(msg)
            if total + size > HISTORY_BUDGET_CHARS and idx < last_user:
                break
            picked.append(msg)
            total += size
        picked.reverse()
        while picked and picked[0].get("role") != "user":  # boshlanish faqat foydalanuvchi xabaridan
            picked.pop(0)
        return picked

    # ---------- asosiy sikl ----------
    async def run(self) -> None:
        while True:
            item = await self.inbox.get()
            kind = item.get("type")
            if kind == "new_session":
                self.history = []
                self.always_allowed.clear()
                self._persist()
                await self.broadcast({"type": "cleared"})
                await self.broadcast(self.status())
                continue
            if kind != "user":
                continue
            self._task = asyncio.create_task(self._turn(item["text"], item.get("reply")))
            try:
                await self._task
            except asyncio.CancelledError:
                if not self._task.cancelled():
                    raise
            finally:
                self._task = None

    async def _turn(self, text: str, reply: Callable[[str], Awaitable[None]] | None = None) -> None:
        self.busy = True
        self._remote = reply is not None
        started = time.monotonic()
        await self.broadcast(self.status())
        self.history.append({"role": "user", "content": text})
        final_text = ""
        error = False
        boss = office.work("jarvis", text)
        await boss.__aenter__()
        try:
            schemas = tools.schemas("jarvis")
            for step in range(MAX_STEPS):
                messages = [{"role": "system", "content": jarvis_system_prompt()}] + self._context()

                async def on_text(t: str) -> None:
                    await self.broadcast({"type": "delta", "text": t})

                async def on_reset(reason: str) -> None:
                    await self.broadcast({"type": "retract"})
                    await self.broadcast({"type": "notice", "text": reason})

                result = await router.chat(messages, schemas, on_text=on_text, on_reset=on_reset)
                self.history.append(assistant_message(result))
                if not result.tool_calls:
                    final_text = result.text
                    break
                for call in result.tool_calls:
                    await self._execute(call)
                self._persist()
            else:
                await self.broadcast({"type": "notice", "text": "Juda ko'p qadam bo'ldi, to'xtatdim. Davom etaymi?"})
        except asyncio.CancelledError:
            self._repair_history()
            await self.broadcast({"type": "notice", "text": "To'xtatildi."})
            error = True
            raise
        except NoProviderConfigured as exc:
            self.history.pop() if self.history and self.history[-1].get("role") == "user" else None
            await self.broadcast({"type": "error", "text": str(exc)})
            error = True
        except AllProvidersFailed as exc:
            await self.broadcast({"type": "error", "text": f"Bepul modellar hozir javob bermadi: {exc}. "
                                                           "Bir daqiqadan keyin qayta urinib ko'ring."})
            error = True
        except Exception as exc:  # noqa: BLE001
            log.exception("Kutilmagan xato")
            await self.broadcast({"type": "error", "text": f"Kutilmagan xato: {exc!r}"})
            error = True
        finally:
            with __import__("contextlib").suppress(Exception):
                await boss.__aexit__(None, None, None)
            self._repair_history()
            self.busy = False
            self._persist()
            if reply is not None:
                answer = final_text or ("Xatolik bo'ldi, kompyuterdagi RBA Biznes oynasini tekshiring." if error else "")
                try:
                    await reply(answer)
                except Exception:  # noqa: BLE001
                    log.warning("Telegramga javob yuborilmadi", exc_info=True)
            await self.broadcast({"type": "done", "result": final_text, "error": error,
                                  "seconds": round(time.monotonic() - started, 1),
                                  "model": router.last_used, "cost": None})
            await self.broadcast(self.status())

    async def _execute(self, call) -> None:
        try:
            args = call.parsed_args()
        except json.JSONDecodeError:
            await self.broadcast({"type": "tool", "id": call.id, "name": call.name,
                                  "label": tools.label_of(call.name), "detail": "noto'g'ri parametrlar"})
            await self.broadcast({"type": "tool_done", "id": call.id, "error": True})
            self.history.append({"role": "tool", "tool_call_id": call.id,
                                 "content": "Xato: arguments JSON noto'g'ri. To'g'ri JSON bilan qayta chaqiring."})
            return
        await self.broadcast({"type": "tool", "id": call.id, "name": call.name, "label": tools.label_of(call.name),
                              "detail": tools.describe_args(args)})
        t = tools.REGISTRY.get(call.name)
        allowed, why = (await self.allow(call.name, args)) if t and t.risk_for(args) == "ask" else (True, "")
        if not allowed:
            text, is_error = why, True
        else:
            async def notify(msg: str) -> None:  # jarayon xabari (masalan, "2-sahna tayyor") — vaqtinchalik
                await self.broadcast({"type": "phase", "text": msg})

            # ask_department va team_task o'z agentlarini o'zlari ko'rsatadi
            if call.name in ("ask_department", "team_task", "director_task"):
                text, is_error = await tools.run_tool(call.name, args, tools.ToolContext(notify=notify))
            else:
                async with office.work(office.agent_for_tool(call.name),
                                       f"{tools.label_of(call.name)}: {tools.describe_args(args, 90)}"):
                    text, is_error = await tools.run_tool(call.name, args, tools.ToolContext(notify=notify))
        await self.broadcast({"type": "tool_done", "id": call.id, "error": is_error})
        self.history.append({"role": "tool", "tool_call_id": call.id, "content": text})
