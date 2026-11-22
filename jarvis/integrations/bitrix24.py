"""Bitrix24 REST (kiruvchi webhook orqali)."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from typing import Any

import httpx

from .. import settings


class BitrixError(Exception):
    pass


_lock = asyncio.Lock()
_last_call = 0.0
_cache: dict[str, tuple[float, Any]] = {}


def webhook() -> str:
    url = (settings.get("integrations", "bitrix24", "webhook_url") or "").strip()
    return url.rstrip("/") + "/" if url else ""


def connected() -> bool:
    return bool(webhook())


async def call(method: str, params: dict[str, Any] | None = None, timeout: float = 30) -> dict[str, Any]:
    """Bitta REST chaqiruv. Bitrix24 limiti (~2 so'rov/soniya) ga rioya qiladi."""
    global _last_call
    base = webhook()
    if not base:
        raise BitrixError("Bitrix24 ulanmagan (Integratsiyalar → Bitrix24 → webhook manzili).")
    async with _lock:
        wait = 0.55 - (time.monotonic() - _last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call = time.monotonic()
    url = f"{base}{method}.json"
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(url, json=params or {})
        except httpx.HTTPError as exc:
            if attempt == 2:
                raise BitrixError(f"Bitrix24 bilan aloqa yo'q: {exc}") from exc
            await asyncio.sleep(1.5 * (attempt + 1))
            continue
        try:
            data = r.json()
        except ValueError:
            raise BitrixError(f"Bitrix24 noto'g'ri javob qaytardi (HTTP {r.status_code}).") from None
        if isinstance(data, dict) and data.get("error"):
            code = data.get("error")
            if code == "QUERY_LIMIT_EXCEEDED" and attempt < 2:
                await asyncio.sleep(2 * (attempt + 1))
                continue
            raise BitrixError(f"Bitrix24 xatosi: {code} — {data.get('error_description', '')}")
        if r.status_code >= 400:
            raise BitrixError(f"Bitrix24 HTTP {r.status_code}")
        return data
    raise BitrixError("Bitrix24 javob bermadi.")


async def list_all(method: str, params: dict[str, Any] | None = None, limit: int = 2000) -> list[dict[str, Any]]:
    """Sahifalab (50 tadan) hamma yozuvlarni oladi."""
    params = dict(params or {})
    out: list[dict[str, Any]] = []
    start = 0
    while True:
        params["start"] = start
        data = await call(method, params)
        result = data.get("result")
        if isinstance(result, dict) and "items" in result:
            result = result["items"]
        if not isinstance(result, list):
            break
        out.extend(result)
        nxt = data.get("next")
        if nxt is None or len(out) >= limit:
            break
        start = int(nxt)
    return out[:limit]


def _flatten(value: Any, prefix: str) -> list[tuple[str, str]]:
    """PHP http_build_query uslubi: filter[>=DATE_CREATE]=...&select[0]=ID"""
    out: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for k, v in value.items():
            out += _flatten(v, f"{prefix}[{k}]" if prefix else str(k))
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            out += _flatten(v, f"{prefix}[{i}]")
    else:
        out.append((prefix, "" if value is None else str(value)))
    return out


def command(method: str, params: dict[str, Any]) -> str:
    from urllib.parse import urlencode

    return f"{method}?{urlencode(_flatten(params, ''))}"


async def batch(cmds: dict[str, str]) -> dict[str, Any]:
    """Bitta so'rovda 50 tagacha buyruq. {result, result_error, result_total, result_next} qaytaradi."""
    if len(cmds) > 50:
        raise BitrixError("batch: 50 tadan ortiq buyruq")
    data = await call("batch", {"halt": 0, "cmd": cmds}, timeout=90)
    res = data.get("result") or {}
    errors = res.get("result_error") or {}
    if errors and len(errors) == len(cmds):
        first = next(iter(errors.values())) if isinstance(errors, dict) else errors[0]
        raise BitrixError(f"Bitrix24 batch xatosi: {first}")
    return res


async def fetch_all(method: str, params: dict[str, Any], cap: int = 30000) -> tuple[list[dict[str, Any]], int]:
    """Katta ro'yxatlarni tez yuklash: birinchi sahifa, keyin 50 ta sahifadan batch (2500 yozuv/so'rov)."""
    first = await call(method, {**params, "start": 0})
    rows = list(first.get("result") or [])
    total = int(first.get("total") or len(rows))
    starts = list(range(50, min(total, cap), 50))
    for i in range(0, len(starts), 50):
        chunk = starts[i:i + 50]
        res = await batch({f"p{s}": command(method, {**params, "start": s}) for s in chunk})
        result = res.get("result") or {}
        for s in chunk:
            part = result.get(f"p{s}") if isinstance(result, dict) else None
            if isinstance(part, list):
                rows.extend(part)
    return rows, total


async def count_many(method: str, filters: dict[str, dict[str, Any]]) -> dict[str, int]:
    """Bir nechta filtr bo'yicha yozuvlar sonini batch bilan oladi (yozuvlarning o'zini yuklamasdan)."""
    out: dict[str, int] = {}
    keys = list(filters)
    for i in range(0, len(keys), 50):
        chunk = keys[i:i + 50]
        res = await batch({k: command(method, {"filter": filters[k], "select": ["ID"], "start": 0}) for k in chunk})
        totals = res.get("result_total") or {}
        result = res.get("result") or {}
        for k in chunk:
            if isinstance(totals, dict) and k in totals:
                out[k] = int(totals[k])
            else:
                part = result.get(k) if isinstance(result, dict) else None
                out[k] = len(part) if isinstance(part, list) else 0
    return out


async def categories() -> dict[str, str]:
    async def load():
        try:
            data = await call("crm.category.list", {"entityTypeId": 2})
            cats = (data.get("result") or {}).get("categories") or []
            out = {str(c["id"]): c.get("name") or f"Voronka {c['id']}" for c in cats}
        except BitrixError:
            out = {}
        out.setdefault("0", "Asosiy voronka")
        return out
    return await cached("categories", 600, load)


async def cached(key: str, ttl: float, factory):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = await factory()
    _cache[key] = (time.monotonic(), value)
    return value


async def users() -> dict[str, str]:
    async def load():
        rows, _ = await fetch_all("user.get", {"FILTER": {"ACTIVE": "Y"}}, cap=3000)
        return {str(u["ID"]): " ".join(x for x in (u.get("NAME"), u.get("LAST_NAME")) if x) or u.get("EMAIL", "")
                for u in rows}
    return await cached("users", 600, load)


def _semantic(raw: str) -> str:
    raw = (raw or "").lower()
    if raw in ("s", "success"):
        return "S"
    if raw in ("f", "failure", "fail"):
        return "F"
    return "P"


async def deal_stages() -> dict[str, dict[str, Any]]:
    """STATUS_ID → {name, semantic(S/F/P), sort, category}"""
    async def load():
        rows, _ = await fetch_all("crm.status.list", {"order": {"SORT": "ASC"}}, cap=5000)
        out = {}
        for s in rows:
            entity = s.get("ENTITY_ID", "")
            if entity == "DEAL_STAGE" or entity.startswith("DEAL_STAGE_"):
                cat = entity.removeprefix("DEAL_STAGE").lstrip("_") or "0"
                out[s["STATUS_ID"]] = {
                    "name": s.get("NAME", s["STATUS_ID"]),
                    "semantic": _semantic((s.get("EXTRA") or {}).get("SEMANTICS") or s.get("SEMANTICS") or ""),
                    "sort": int(s.get("SORT") or 0),
                    "category": cat,
                }
        return out
    return await cached("stages", 600, load)


async def sources() -> dict[str, str]:
    async def load():
        rows, _ = await fetch_all("crm.status.list", {"filter": {"ENTITY_ID": "SOURCE"}}, cap=1000)
        return {s["STATUS_ID"]: s.get("NAME", s["STATUS_ID"]) for s in rows}
    return await cached("sources", 600, load)


async def deals_since(days: int) -> list[dict[str, Any]]:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00")
    select = ["ID", "TITLE", "STAGE_ID", "STAGE_SEMANTIC_ID", "OPPORTUNITY", "CURRENCY_ID", "ASSIGNED_BY_ID",
              "DATE_CREATE", "CLOSEDATE", "CLOSED", "SOURCE_ID", "CATEGORY_ID", "DATE_MODIFY"]
    return await list_all("crm.deal.list", {
        "filter": {">=DATE_MODIFY": since}, "select": select, "order": {"DATE_CREATE": "DESC"},
    }, limit=5000)


async def leads_since(days: int) -> list[dict[str, Any]]:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00")
    return await list_all("crm.lead.list", {
        "filter": {">=DATE_CREATE": since},
        "select": ["ID", "TITLE", "STATUS_ID", "SOURCE_ID", "ASSIGNED_BY_ID", "DATE_CREATE", "OPPORTUNITY"],
    }, limit=5000)


async def add_lead(title: str, name: str = "", phone: str = "", comment: str = "", source: str = "",
                   amount: float | None = None) -> int:
    fields: dict[str, Any] = {"TITLE": title, "NAME": name, "COMMENTS": comment, "OPENED": "Y"}
    if phone:
        fields["PHONE"] = [{"VALUE": phone, "VALUE_TYPE": "WORK"}]
    if source:
        fields["SOURCE_DESCRIPTION"] = source
    if amount:
        fields["OPPORTUNITY"] = amount
    data = await call("crm.lead.add", {"fields": fields, "params": {"REGISTER_SONET_EVENT": "Y"}})
    return int(data.get("result") or 0)


async def test() -> str:
    data = await call("profile")
    r = data.get("result") or {}
    return f"Ulandi: {r.get('NAME', '')} {r.get('LAST_NAME', '')}".strip()
