"""Google Sheets vositalari."""
from __future__ import annotations

from typing import Any

from ..integrations import gsheets
from . import P, params, tool


@tool(
    "sheets_read", "Google Sheets o'qish",
    "Read a Google Sheet (URL or key). Optional tab name and A1 range like 'A1:F50'. "
    "Empty sheet = default sheet from settings.",
    params([], sheet=P("string"), tab=P("string"), cell_range=P("string")),
    available=gsheets.connected, timeout=60,
)
async def sheets_read(sheet: str = "", tab: str | None = None, cell_range: str | None = None, ctx=None) -> str:
    data = await gsheets.read(sheet, tab, cell_range)
    rows = data["rows"]
    body = "\n".join(" | ".join(str(c) for c in r) for r in rows[:300])
    more = f"\n… jami {len(rows)} qator" if len(rows) > 300 else ""
    return f"Jadval: {data['title']} / varaq: {data['tab']} (varaqlar: {', '.join(data['tabs'])})\n{body}{more}"


@tool(
    "sheets_write", "Google Sheets yozish",
    "Overwrite cells in a Google Sheet starting at A1 range, values = 2D array (rows).",
    params(["cell_range", "values"], sheet=P("string"), cell_range=P("string"),
           values=P("array", items={"type": "array", "items": {}}), tab=P("string")),
    risk="ask", available=gsheets.connected, timeout=60,
)
async def sheets_write(cell_range: str, values: list[list[Any]], sheet: str = "", tab: str | None = None,
                       ctx=None) -> str:
    return await gsheets.write(sheet, cell_range, values, tab)


@tool(
    "sheets_append", "Google Sheets qator qo'shish",
    "Append rows to the end of a Google Sheet tab. rows = 2D array.",
    params(["rows"], sheet=P("string"), rows=P("array", items={"type": "array", "items": {}}), tab=P("string")),
    available=gsheets.connected, timeout=60,
)
async def sheets_append(rows: list[list[Any]], sheet: str = "", tab: str | None = None, ctx=None) -> str:
    return await gsheets.append(sheet, rows, tab)


@tool(
    "sheets_add_tab", "Yangi varaq",
    "Add a new tab (worksheet) to a Google Sheet.",
    params(["title"], sheet=P("string"), title=P("string")),
    available=gsheets.connected, timeout=60,
)
async def sheets_add_tab(title: str, sheet: str = "", ctx=None) -> str:
    return await gsheets.add_tab(sheet, title)
