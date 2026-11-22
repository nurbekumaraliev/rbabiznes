"""AI sarfi vositasi: Jarvis qancha token ishlatdi va pullik bo'lsa qancha turardi."""
from __future__ import annotations

from .. import usage
from . import P, params, tool


@tool(
    "ai_usage", "AI sarfi",
    "How many AI tokens Jarvis used (per day, provider and purpose: jarvis chat, office teams, AI seller, phone, "
    "vision) and what it WOULD cost per month on paid plans (Groq Developer, Gemini Flash). Use when the owner asks "
    "about usage, limits, cost, or whether to switch to a paid plan.",
    params([], days=P("integer", "period in days, default 7")),
    timeout=20,
)
async def ai_usage(days: int = 7, ctx=None) -> str:
    return usage.text_report(days)
