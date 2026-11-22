"""Bitrix24 vositalari."""
from __future__ import annotations

import json
from typing import Any

from ..integrations import bitrix24
from . import P, params, tool

READ_SUFFIXES = (".list", ".get", ".fields", ".search")


def _risk(args: dict[str, Any]) -> str:
    method = str(args.get("method", "")).lower()
    if method in ("profile", "user.current", "batch") or method.endswith(READ_SUFFIXES):
        return "safe" if method != "batch" else "ask"
    return "ask"


@tool(
    "bitrix_call", "Bitrix24",
    "Call any Bitrix24 REST method, e.g. crm.deal.list {filter, select, order}, crm.lead.add {fields}, "
    "crm.contact.list, crm.deal.update {id, fields}, tasks.task.add {fields}, user.get, crm.status.list. "
    "Read methods return up to 50 rows per page (use 'start').",
    params(["method"], method=P("string"), params=P("object", "Method parameters as JSON object")),
    risk_fn=_risk,
    available=bitrix24.connected,
    timeout=60,
)
async def bitrix_call(method: str, params: dict[str, Any] | None = None, ctx=None) -> str:  # noqa: A002
    data = await bitrix24.call(method, params or {})
    result = data.get("result")
    extra = f"\n(jami: {data['total']}, keyingi start: {data.get('next')})" if "total" in data else ""
    return json.dumps(result, ensure_ascii=False, default=str)[:11000] + extra


@tool(
    "bitrix_sales_report", "Sotuv hisoboti",
    "Sales summary from Bitrix24 for the last N days: new/won/lost deals, revenue, conversion, average check, "
    "funnel by stage, managers ranking, sources.",
    params([], days=P("integer", "Period in days, default 30")),
    available=bitrix24.connected,
    timeout=120,
)
async def bitrix_sales_report(days: int = 30, ctx=None) -> str:
    from ..dashboard import compute

    d = await compute(max(1, min(int(days or 30), 365)))
    k = d["kpi"]
    cur = d["currency"]
    lines = [
        f"Davr: oxirgi {d['days']} kun",
        f"Yangi bitimlar: {k['new']}; sotildi: {k['won']} ({k['won_sum']:,.0f} {cur}); rad: {k['lost']}; "
        f"jarayonda: {k['open']} ({k['open_sum']:,.0f} {cur})",
        f"Konversiya: {k['conversion']}%; o'rtacha chek: {k['avg_check'] or 0:,.0f} {cur}",
        "Voronka: " + "; ".join(f"{f['stage']} {f['count']}" for f in d["funnel"]),
        "Menejerlar: " + "; ".join(f"{m['name']}: {m['won']} sotuv, {m['won_sum']:,.0f}, konv. {m['conversion']}%"
                                   for m in d["managers"][:8]),
        "Manbalar: " + "; ".join(f"{s['source']} {s['new']}→{s['won']}" for s in d["sources"][:8]),
    ]
    return "\n".join(lines)
