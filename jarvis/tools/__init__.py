"""Jarvis vositalari (tools) reyestri — bepul modellar uchun OpenAI formatidagi funksiyalar."""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("jarvis.tools")

MAX_RESULT_CHARS = 12000


class ToolError(Exception):
    """Foydalanuvchiga/modelga tushunarli xato."""


@dataclass
class ToolContext:
    """Vosita bajarilayotganda kerak bo'ladigan narsalar."""
    notify: Callable[[str], Awaitable[None]] | None = None
    channel: str = "jarvis"  # jarvis | seller
    extra: dict[str, Any] = field(default_factory=dict)

    async def progress(self, text: str) -> None:
        if self.notify:
            try:
                await self.notify(text)
            except Exception:  # noqa: BLE001
                pass


@dataclass
class Tool:
    name: str
    label: str
    description: str
    parameters: dict[str, Any]
    func: Callable[..., Awaitable[Any]]
    risk: str = "safe"  # safe | ask
    risk_fn: Callable[[dict[str, Any]], str] | None = None
    timeout: float = 120.0
    available: Callable[[], bool] | None = None
    groups: tuple[str, ...] = ("jarvis",)

    def risk_for(self, args: dict[str, Any]) -> str:
        if self.risk_fn:
            try:
                return self.risk_fn(args)
            except Exception:  # noqa: BLE001
                return "ask"
        return self.risk

    def is_available(self) -> bool:
        if self.available is None:
            return True
        try:
            return bool(self.available())
        except Exception:  # noqa: BLE001
            return False

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


REGISTRY: dict[str, Tool] = {}
# Pul sarflaydigan, to'lovni tasdiqlaydigan yoki ommaga chiqadigan vositalar. Ularning o'z alohida sozlamasi bor
# (biznes profili: reklamani o'zi yoqsin / avtomatik joylash). Umumiy «Avto rejim» va «doim ruxsat» ularni chetlab
# o'tmaydi — har safar egasidan so'raladi.
NEVER_AUTO = frozenset({"finance_entry", "ads_create", "ads_control", "business_profile", "social_publish",
                        "instagram_publish", "crm_deal"})


def P(type_: str, description: str = "", **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"type": type_}
    if description:
        out["description"] = description
    out.update(extra)
    return out


def params(required: list[str] | None = None, **props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or []}


def tool(
    name: str,
    label: str,
    description: str,
    parameters: dict[str, Any] | None = None,
    *,
    risk: str = "safe",
    risk_fn: Callable[[dict[str, Any]], str] | None = None,
    timeout: float = 120.0,
    available: Callable[[], bool] | None = None,
    groups: tuple[str, ...] = ("jarvis",),
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    def deco(fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        REGISTRY[name] = Tool(
            name=name, label=label, description=description,
            parameters=parameters or {"type": "object", "properties": {}, "required": []},
            func=fn, risk=risk, risk_fn=risk_fn, timeout=timeout, available=available, groups=groups,
        )
        return fn
    return deco


def schemas(group: str = "jarvis") -> list[dict[str, Any]]:
    return [t.schema() for t in REGISTRY.values() if group in t.groups and t.is_available()]


def label_of(name: str) -> str:
    t = REGISTRY.get(name)
    return t.label if t else name


def describe_args(args: dict[str, Any], limit: int = 220) -> str:
    for key in ("command", "path", "url", "query", "title", "method", "text", "fact", "name"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            text = value.strip()
            break
    else:
        text = json.dumps(args, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _clip(text: str) -> str:
    if len(text) <= MAX_RESULT_CHARS:
        return text
    head = text[: MAX_RESULT_CHARS - 1500]
    tail = text[-1200:]
    return f"{head}\n\n…[{len(text) - len(head) - len(tail)} belgi qisqartirildi]…\n\n{tail}"


async def run_tool(name: str, args: dict[str, Any], ctx: ToolContext) -> tuple[str, bool]:
    """Vositani bajaradi. (natija matni, xato_mi) qaytaradi. Hech qachon osilib qolmaydi."""
    t = REGISTRY.get(name)
    if t is None:
        return f"Bunday vosita yo'q: {name}. Mavjud vositalardan foydalaning.", True
    if not t.is_available():
        return f"'{name}' hozir ishlamaydi: tegishli integratsiya ulanmagan (Integratsiyalar sahifasi).", True
    try:
        result = await asyncio.wait_for(t.func(ctx=ctx, **args), timeout=t.timeout)
    except TypeError as exc:
        return f"Noto'g'ri parametrlar: {exc}", True
    except asyncio.TimeoutError:
        return f"Vosita {int(t.timeout)} soniyada tugamadi va to'xtatildi.", True
    except ToolError as exc:
        return str(exc), True
    except Exception as exc:  # noqa: BLE001
        log.warning("Vosita xatosi %s: %s", name, traceback.format_exc())
        return f"Xato ({type(exc).__name__}): {exc}", True
    if isinstance(result, (dict, list)):
        text = json.dumps(result, ensure_ascii=False, indent=1, default=str)
    else:
        text = str(result if result is not None else "Bajarildi.")
    return _clip(text), False


def load_all() -> None:
    """Barcha vosita modullarini yuklaydi (ro'yxatdan o'tkazadi)."""
    from . import (  # noqa: F401
        bitrix, computer, departments, desktop, files, media, memory, notion, sheets, social, system,
        telegram,
        skills, video_ai, voice_studio, web, youtube, creative, insight, knowledge, usage_tool, yt_research,
        github_tools, studio, ig_publish, biznes, marketing,
    )

    # Boshqa mahsulotga tegishli (shaxsiy YouTube avtopiloti) vositalar bu yerda kerak emas
    for name in ("youtube_autopilot", "youtube_longform", "tutorial_video"):
        REGISTRY.pop(name, None)
