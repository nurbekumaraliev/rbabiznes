"""Notion vositalari."""
from __future__ import annotations

import json
from typing import Any

from ..integrations import notion_api
from . import P, params, tool


@tool(
    "notion_search", "Notion qidirish",
    "Search pages/databases in the connected Notion workspace by title.",
    params(["query"], query=P("string"), kind=P("string", enum=["page", "data_source", "all"])),
    available=notion_api.connected, timeout=45,
)
async def notion_search(query: str, kind: str = "all", ctx=None) -> str:
    rows = await notion_api.search(query, kind)
    return "\n".join(f"- [{r['type']}] {r['title']} — {r['url']} (id {r['id']})" for r in rows) or "Topilmadi."


@tool(
    "notion_read", "Notion o'qish",
    "Read a Notion page (URL or id): its text and all databases inside it (rows). "
    "Use 'knowledge_base' = true to read the configured sales knowledge base.",
    params([], page=P("string"), knowledge_base=P("boolean")),
    available=notion_api.connected, timeout=90,
)
async def notion_read(page: str = "", knowledge_base: bool = False, ctx=None) -> str:
    if knowledge_base or not page:
        kb = await notion_api.knowledge_base(force=True)
        return kb or "Bilim bazasi sahifasi sozlanmagan (Integratsiyalar → Notion)."
    text, dbs = await notion_api.page_text(notion_api.page_id(page))
    parts = [text]
    for db_id, title in dbs:
        rows = await notion_api.database_rows(db_id, limit=300)
        parts.append(f"## {title} (database id {db_id})\n" + json.dumps(rows, ensure_ascii=False, default=str))
    return "\n\n".join(parts)


@tool(
    "notion_add_row", "Notion jadvaliga qo'shish",
    "Add a row to a Notion database. values = {column name: value}. database = database URL or id.",
    params(["database", "values"], database=P("string"), values=P("object")),
    available=notion_api.connected, timeout=60,
)
async def notion_add_row(database: str, values: dict[str, Any], ctx=None) -> str:
    url = await notion_api.add_row(notion_api.page_id(database), values)
    return f"Qo'shildi: {url}"


@tool(
    "notion_append", "Notion sahifasiga yozish",
    "Append text paragraphs to the end of a Notion page.",
    params(["page", "text"], page=P("string"), text=P("string")),
    available=notion_api.connected, timeout=60,
)
async def notion_append(page: str, text: str, ctx=None) -> str:
    await notion_api.append_text(notion_api.page_id(page), text)
    return "Yozildi."
