"""Butun kompyuter bo'yicha fayllar: disklar, tezkor qidiruv (Windows Search indeksi), oxirgi fayllar."""
from __future__ import annotations

import asyncio
import os
import shutil
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import P, ToolError, params, tool

SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "program files", "program files (x86)",
             "programdata", "appdata", "node_modules", ".git", ".venv", "venv", "__pycache__", "site-packages"}


def _drives() -> list[str]:
    return [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]


@tool("list_drives", "Disklar", "List the computer's disks with free/total space.")
async def list_drives(ctx=None) -> str:
    rows = []
    for d in _drives():
        try:
            u = shutil.disk_usage(d)
            rows.append(f"{d}  bo'sh {u.free / 1e9:,.0f} GB / jami {u.total / 1e9:,.0f} GB")
        except OSError:
            rows.append(f"{d}  (o'qib bo'lmadi)")
    home = Path.home()
    rows.append(f"Foydalanuvchi papkasi: {home}")
    for name in ("Desktop", "OneDrive\\Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"):
        p = home / name
        if p.exists():
            rows.append(f"  {name}: {p}")
    return "\n".join(rows)


def _index_query(sql: str, limit: int) -> list[dict[str, Any]]:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        conn = win32com.client.Dispatch("ADODB.Connection")
        conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        rs = conn.Execute(sql)[0]
        out = []
        while not rs.EOF and len(out) < limit:
            row = {rs.Fields.Item(i).Name: rs.Fields.Item(i).Value for i in range(rs.Fields.Count)}
            out.append(row)
            rs.MoveNext()
        conn.Close()
        return out
    finally:
        pythoncom.CoUninitialize()


def _q(text: str) -> str:
    return text.replace("'", "''").replace("%", "[%]")


def _walk_search(pattern: str, roots: list[str], limit: int, deadline: float) -> list[str]:
    import fnmatch
    import time

    pat = pattern.lower()
    if "*" not in pat and "?" not in pat:
        pat = f"*{pat}*"
    found: list[str] = []
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            if time.monotonic() > deadline:
                return found
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for fn in filenames + dirnames:
                if fnmatch.fnmatch(fn.lower(), pat):
                    found.append(os.path.join(dirpath, fn))
                    if len(found) >= limit:
                        return found
    return found


def _local_time(value: Any) -> str:
    """Windows indeksi vaqtni UTC da beradi вЂ” mahalliy vaqtga o'giramiz."""
    try:
        dt = datetime(value.year, value.month, value.day, value.hour, value.minute, value.second,
                      tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return str(value)[:16]


def _fmt(rows: list[dict[str, Any]]) -> list[str]:
    out = []
    for r in rows:
        path = r.get("SYSTEM.ITEMPATHDISPLAY") or r.get("System.ItemPathDisplay") or ""
        size = r.get("SYSTEM.SIZE") or r.get("System.Size")
        mod = r.get("SYSTEM.DATEMODIFIED") or r.get("System.DateModified")
        extra = []
        if size:
            extra.append(f"{int(size) / 1024:,.0f} KB")
        if mod:
            extra.append(_local_time(mod))
        out.append(path + (f"  ({', '.join(extra)})" if extra else ""))
    return out


@tool(
    "search_computer", "Kompyuterdan qidirish",
    "Find files and folders ANYWHERE on the computer (all disks) by name, and optionally by text inside documents "
    "(content=true). Uses the fast Windows Search index; falls back to scanning disks. Examples: name='shartnoma', "
    "name='*.pdf', name='Toshkent', content=true + name='narxlar'. Optional folder limits the search.",
    params(["name"], name=P("string", "Part of the file name or a pattern like *.xlsx"),
           content=P("boolean", "Also search text inside files"), folder=P("string"), limit=P("integer")),
    timeout=120,
)
async def search_computer(name: str, content: bool = False, folder: str = "", limit: int = 50, ctx=None) -> str:
    limit = max(1, min(int(limit or 50), 300))
    term = name.strip()
    if not term:
        raise ToolError("Nima qidirish kerakligini yozing.")
    like = _q(term).replace("*", "%").replace("?", "_")
    if "%" not in like and "_" not in like:
        like = f"%{like}%"
    where = [f"System.FileName LIKE '{like}'"]
    if content and "*" not in term:
        where = [f"(System.FileName LIKE '{like}' OR CONTAINS(*, '\"{_q(term)}\"'))"]
    if folder:
        where.append(f"SCOPE='file:{_q(folder.rstrip(chr(92)))}'")
    sql = (f"SELECT TOP {limit} System.ItemPathDisplay, System.Size, System.DateModified FROM SystemIndex "
           f"WHERE {' AND '.join(where)} ORDER BY System.DateModified DESC")
    lines: list[str] = []
    try:
        lines = _fmt(await asyncio.to_thread(_index_query, sql, limit))
    except Exception:  # noqa: BLE001 вЂ” indeks o'chiq bo'lishi mumkin
        lines = []
    source = "Windows qidiruv indeksi"
    if not lines:
        import time

        roots = [folder] if folder else [str(Path.home())] + [d for d in _drives() if not d.upper().startswith("C")]
        lines = await asyncio.to_thread(_walk_search, term, roots, limit, time.monotonic() + 90)
        source = "disklarni ko'rib chiqish"
    if not lines:
        return f"Topilmadi: {term}"
    return f"{len(lines)} ta topildi ({source}):\n" + "\n".join(lines)


@tool(
    "recent_files", "Oxirgi fayllar",
    "Files the user changed recently on this computer (from the Windows Search index), newest first.",
    params([], days=P("integer", "How many days back, default 3"), kind=P("string", "e.g. .docx, .xlsx, .pdf, .mp4"),
           limit=P("integer")),
    timeout=60,
)
async def recent_files(days: int = 3, kind: str = "", limit: int = 40, ctx=None) -> str:
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(int(days or 3), 365)))).strftime(
        "%Y-%m-%d %H:%M:%S")
    where = [f"System.DateModified >= '{since}'", "System.ItemType <> 'Directory'",
             f"SCOPE='file:{_q(str(Path.home()))}'"]
    if kind:
        where.append(f"System.FileExtension = '{_q(kind if kind.startswith('.') else '.' + kind)}'")
    sql = ("SELECT TOP 300 System.ItemPathDisplay, System.Size, System.DateModified "
           f"FROM SystemIndex WHERE {' AND '.join(where)} ORDER BY System.DateModified DESC")
    try:
        rows = await asyncio.to_thread(_index_query, sql, 300)
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"Windows qidiruv indeksi ishlamadi: {exc}") from exc
    def visible(r: dict[str, Any]) -> bool:  # tizim va yashirin papkalardagi fayllar (.claude, AppDataвЂ¦) kerak emas
        path = str(r.get("SYSTEM.ITEMPATHDISPLAY") or r.get("System.ItemPathDisplay") or "")
        return "\\AppData\\" not in path and not any(part.startswith(".") for part in path.split("\\"))

    rows = [r for r in rows if visible(r)][: max(1, min(int(limit or 40), 200))]
    return "\n".join(_fmt(rows)) or "Bu davrda o'zgargan fayl topilmadi."
