"""Jarvis vositalarini (tools reyestri) Claude rejimiga ulash: Claude Agent SDK MCP serveri sifatida."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server
from claude_agent_sdk import tool as sdk_tool

from . import tools as reg

SERVER_KEY = "jt"
PREFIX = f"mcp__{SERVER_KEY}__"

# Claude'ning o'zida bor (Read/Write/Edit/Glob/Grep/Bash/WebSearch/WebFetch, rasmni o'zi ko'radi).
SKIP = {"read_file", "write_file", "edit_file", "list_dir", "find_files", "search_text", "run_command",
        "web_search", "fetch_url", "analyze_image"}


def registry_name(tool_name: str) -> str | None:
    return tool_name[len(PREFIX):] if tool_name.startswith(PREFIX) else None


def _wrap(t: reg.Tool, notify: Callable[[str], Awaitable[None]] | None):
    @sdk_tool(t.name, t.description, t.parameters)
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        text, is_error = await reg.run_tool(t.name, dict(args or {}), reg.ToolContext(notify=notify))
        out: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        if is_error:
            out["is_error"] = True
        return out

    return handler


def build(notify: Callable[[str], Awaitable[None]] | None = None):
    reg.load_all()
    wrapped = [_wrap(t, notify) for t in reg.REGISTRY.values() if "jarvis" in t.groups and t.name not in SKIP]
    return create_sdk_mcp_server(name="jarvis-tools", version="2.0.0", tools=wrapped)


def risk(tool_name: str, args: dict[str, Any]) -> str | None:
    """Jarvis vositasi bo'lsa — 'safe' yoki 'ask'; aks holda None."""
    name = registry_name(tool_name)
    if not name:
        return None
    t = reg.REGISTRY.get(name)
    return t.risk_for(args) if t else "ask"
