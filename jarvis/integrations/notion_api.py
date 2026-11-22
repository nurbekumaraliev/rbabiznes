"""Notion API (ichki integratsiya tokeni orqali). Bilim bazasini o'qish va yozish."""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any

import httpx

from .. import settings

API = "https://api.notion.com/v1"
VERSION = "2025-09-03"


class NotionError(Exception):
    pass


def token() -> str:
    return (settings.get("integrations", "notion", "token") or "").strip()


def connected() -> bool:
    return bool(token())


def page_id(value: str) -> str:
    """URL yoki ID dan 32 belgili Notion ID ni ajratadi."""
    value = (value or "").strip()
    found = re.findall(r"[0-9a-fA-F]{32}", value.replace("-", ""))
    if not found:
        raise NotionError("Notion sahifa manzili/ID noto'g'ri.")
    raw = found[-1].lower()
    return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"


async def request(method: str, path: str, json: dict[str, Any] | None = None,
                  params: dict[str, Any] | None = None) -> dict[str, Any]:
    if not token():
        raise NotionError("Notion ulanmagan (Integratsiyalar → Notion → token).")
    headers = {"Authorization": f"Bearer {token()}", "Notion-Version": VERSION, "Content-Type": "application/json"}
    for attempt in range(4):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.request(method, API + path, json=json, params=params, headers=headers)
        except httpx.HTTPError as exc:
            if attempt == 3:
                raise NotionError(f"Notion bilan aloqa yo'q: {exc}") from exc
            await asyncio.sleep(1 + attempt)
            continue
        if r.status_code == 429:
            await asyncio.sleep(float(r.headers.get("retry-after", "1")) + attempt)
            continue
        data = r.json() if r.content else {}
        if r.status_code >= 400:
            msg = data.get("message", r.text[:200])
            if r.status_code == 404:
                msg += " — sahifani integratsiyaga ulaganmisiz? (Sahifa → ••• → Connections → integratsiyangiz)"
            raise NotionError(f"Notion xatosi {r.status_code}: {msg}")
        return data
    raise NotionError("Notion javob bermadi.")


def plain(rich: list[dict[str, Any]] | None) -> str:
    return "".join(x.get("plain_text", "") for x in (rich or []))


def prop_value(prop: dict[str, Any]) -> Any:
    t = prop.get("type")
    v = prop.get(t)
    if t in ("title", "rich_text"):
        return plain(v)
    if t in ("number", "checkbox", "url", "email", "phone_number", "created_time", "last_edited_time"):
        return v
    if t in ("select", "status"):
        return (v or {}).get("name")
    if t == "multi_select":
        return [x.get("name") for x in v or []]
    if t == "date":
        return (v or {}).get("start")
    if t == "people":
        return [x.get("name") or x.get("id") for x in v or []]
    if t == "files":
        return [(x.get("file") or x.get("external") or {}).get("url") for x in v or []]
    if t == "relation":
        return [x.get("id") for x in v or []]
    if t == "formula":
        return (v or {}).get((v or {}).get("type"))
    if t == "unique_id":
        return f"{(v or {}).get('prefix') or ''}{(v or {}).get('number')}"
    if t == "rollup":
        return (v or {}).get((v or {}).get("type"))
    return None


def row_dict(page: dict[str, Any]) -> dict[str, Any]:
    out = {name: prop_value(p) for name, p in (page.get("properties") or {}).items()}
    out["_id"] = page.get("id")
    out["_url"] = page.get("url")
    return out


async def children(block_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cursor = None
    while True:
        params = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        data = await request("GET", f"/blocks/{block_id}/children", params=params)
        out.extend(data.get("results", []))
        if not data.get("has_more"):
            return out
        cursor = data.get("next_cursor")


BLOCK_PREFIX = {"heading_1": "# ", "heading_2": "## ", "heading_3": "### ", "bulleted_list_item": "- ",
                "numbered_list_item": "1. ", "to_do": "☐ ", "quote": "> ", "callout": "💡 ", "toggle": "▸ "}


async def page_text(pid: str, depth: int = 0) -> tuple[str, list[tuple[str, str]]]:
    """Sahifa matni va ichidagi bazalar ro'yxati [(database_id, nomi)]."""
    lines: list[str] = []
    dbs: list[tuple[str, str]] = []
    for b in await children(pid):
        t = b.get("type")
        if t == "child_database":
            dbs.append((b["id"], b["child_database"].get("title", "")))
            continue
        if t == "child_page":
            lines.append(f"[Ichki sahifa: {b['child_page'].get('title', '')}]")
            if depth < 1:
                sub_text, sub_dbs = await page_text(b["id"], depth + 1)
                lines.append(sub_text)
                dbs.extend(sub_dbs)
            continue
        body = b.get(t) or {}
        text = plain(body.get("rich_text"))
        if t == "code":
            text = "```\n" + text + "\n```"
        if t == "table_row":
            text = " | ".join(plain(cell) for cell in body.get("cells", []))
        if text:
            lines.append(BLOCK_PREFIX.get(t, "") + text)
        if b.get("has_children") and t not in ("child_page", "child_database") and depth < 2:
            sub_text, sub_dbs = await page_text(b["id"], depth + 1)
            if sub_text:
                lines.append(sub_text)
            dbs.extend(sub_dbs)
    return "\n".join(lines), dbs


async def data_sources(database_id: str) -> list[dict[str, Any]]:
    data = await request("GET", f"/databases/{database_id}")
    return data.get("data_sources") or []


async def query(data_source_id: str, limit: int = 500, filter_: dict[str, Any] | None = None
                ) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor = None
    while len(rows) < limit:
        body: dict[str, Any] = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        if filter_:
            body["filter"] = filter_
        data = await request("POST", f"/data_sources/{data_source_id}/query", json=body)
        rows.extend(row_dict(p) for p in data.get("results", []) if p.get("object") == "page")
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return rows[:limit]


async def database_rows(database_id: str, limit: int = 500) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for ds in await data_sources(database_id):
        rows.extend(await query(ds["id"], limit=limit))
    return rows


async def search(text: str, kind: str = "page", limit: int = 20) -> list[dict[str, Any]]:
    body: dict[str, Any] = {"query": text, "page_size": min(limit, 100)}
    if kind in ("page", "data_source"):
        body["filter"] = {"property": "object", "value": kind}
    data = await request("POST", "/search", json=body)
    out = []
    for r in data.get("results", []):
        title = ""
        if r.get("object") == "page":
            for p in (r.get("properties") or {}).values():
                if p.get("type") == "title":
                    title = plain(p.get("title"))
        else:
            title = plain(r.get("title"))
        out.append({"id": r.get("id"), "type": r.get("object"), "title": title, "url": r.get("url")})
    return out


def _prop_payload(ptype: str, value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    if ptype == "title":
        return {"title": [{"text": {"content": text[:2000]}}]}
    if ptype == "rich_text":
        return {"rich_text": [{"text": {"content": text[:2000]}}]}
    if ptype == "number":
        try:
            return {"number": float(str(value).replace(" ", "").replace(",", "."))}
        except ValueError:
            return None
    if ptype == "select":
        return {"select": {"name": text[:100]}}
    if ptype == "status":
        return {"status": {"name": text[:100]}}
    if ptype == "multi_select":
        items = value if isinstance(value, list) else [x.strip() for x in text.split(",") if x.strip()]
        return {"multi_select": [{"name": str(x)[:100]} for x in items]}
    if ptype == "date":
        return {"date": {"start": text}}
    if ptype == "checkbox":
        return {"checkbox": str(value).lower() in ("true", "1", "ha", "yes")}
    if ptype in ("url", "email", "phone_number"):
        return {ptype: text}
    return None


async def add_row(database_id: str, values: dict[str, Any]) -> str:
    sources = await data_sources(database_id)
    if not sources:
        raise NotionError("Bazada data source topilmadi.")
    ds_id = sources[0]["id"]
    schema = (await request("GET", f"/data_sources/{ds_id}")).get("properties") or {}
    props: dict[str, Any] = {}
    lowered = {k.lower(): k for k in schema}
    for key, value in values.items():
        real = schema.get(key) and key or lowered.get(key.lower())
        if not real:
            continue
        payload = _prop_payload(schema[real]["type"], value)
        if payload:
            props[real] = payload
    if not any(schema[k]["type"] == "title" for k in props):
        title_key = next((k for k, v in schema.items() if v["type"] == "title"), None)
        if title_key:
            props[title_key] = _prop_payload("title", next(iter(values.values()), "Yangi"))
    page = await request("POST", "/pages", json={"parent": {"type": "data_source_id", "data_source_id": ds_id},
                                                 "properties": props})
    return page.get("url", "")


async def append_text(pid: str, text: str) -> None:
    blocks = [{"object": "block", "type": "paragraph",
               "paragraph": {"rich_text": [{"type": "text", "text": {"content": chunk[:1900]}}]}}
              for chunk in [p for p in text.split("\n") if p.strip()][:90]]
    await request("PATCH", f"/blocks/{pid}/children", json={"children": blocks})


# ---------- Bilim bazasi (AI sotuvchi uchun) ----------
_kb_cache: tuple[float, str] = (0.0, "")


def _format_rows(title: str, rows: list[dict[str, Any]]) -> str:
    out = [f"## {title} ({len(rows)} ta)"]
    for r in rows:
        parts = []
        for k, v in r.items():
            if k.startswith("_") or v in (None, "", [], False):
                continue
            if isinstance(v, list):
                v = ", ".join(str(x) for x in v if x)
            parts.append(f"{k}: {v}")
        if parts:
            out.append("- " + "; ".join(parts))
    return "\n".join(out)


async def knowledge_base(force: bool = False, ttl: float = 300) -> str:
    """Bilim bazasi sahifasi + ichidagi barcha jadvallar matni (5 daqiqa keshlanadi)."""
    global _kb_cache
    url = settings.get("integrations", "notion", "kb_page_url") or ""
    if not (connected() and url):
        return ""
    if not force and time.monotonic() - _kb_cache[0] < ttl and _kb_cache[1]:
        return _kb_cache[1]
    text, dbs = await page_text(page_id(url))
    parts = [text]
    for db_id, title in dbs:
        try:
            parts.append(_format_rows(title or "Jadval", await database_rows(db_id, limit=1000)))
        except NotionError as exc:
            parts.append(f"## {title}: o'qib bo'lmadi ({exc})")
    kb = "\n\n".join(p for p in parts if p.strip())
    _kb_cache = (time.monotonic(), kb)
    return kb


async def test() -> str:
    me = await request("GET", "/users/me")
    msg = f"Ulandi: {me.get('name') or 'integratsiya'}"
    url = settings.get("integrations", "notion", "kb_page_url") or ""
    if url:
        kb = await knowledge_base(force=True)
        msg += f"; bilim bazasi o'qildi ({len(kb)} belgi)"
    return msg
