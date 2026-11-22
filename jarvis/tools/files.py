"""Fayllar bilan ishlash vositalari."""
from __future__ import annotations

import asyncio
import fnmatch
import os
import re
from pathlib import Path
from typing import Any

from .. import config
from . import P, ToolError, params, tool

TEXT_LIMIT = 200_000


def resolve(path: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(path.strip().strip('"'))))
    if not p.is_absolute():
        p = config.WORKSPACE / p
    return p.resolve()


def inside_workspace(path: str) -> bool:
    try:
        resolve(path).relative_to(config.WORKSPACE)
        return True
    except ValueError:
        return False


def _write_risk(args: dict[str, Any]) -> str:
    return "safe" if inside_workspace(str(args.get("path", ""))) else "ask"


def _read_text(p: Path) -> str:
    data = p.read_bytes()[:TEXT_LIMIT * 4]
    for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


@tool(
    "read_file", "Fayl o'qish",
    "Read a text file (code, txt, csv, json, md, html...). Relative paths are inside the workspace. "
    "Returns numbered lines. Use offset/limit for big files.",
    params(["path"], path=P("string", "File path"), offset=P("integer", "First line (1-based)"),
           limit=P("integer", "Max lines, default 400")),
)
async def read_file(path: str, offset: int = 1, limit: int = 400, ctx=None) -> str:
    p = resolve(path)
    if not p.exists():
        raise ToolError(f"Fayl topilmadi: {p}")
    if p.is_dir():
        raise ToolError(f"Bu papka, fayl emas: {p}. list_dir dan foydalaning.")
    text = await asyncio.to_thread(_read_text, p)
    lines = text.splitlines()
    start = max(1, int(offset or 1))
    end = min(len(lines), start - 1 + max(1, int(limit or 400)))
    body = "\n".join(f"{i:>5}| {lines[i - 1]}" for i in range(start, end + 1))
    more = f"\n… jami {len(lines)} qator; davomi uchun offset={end + 1}" if end < len(lines) else ""
    return f"{p} ({len(lines)} qator)\n{body}{more}"


@tool(
    "write_file", "Fayl yozish",
    "Create or overwrite a file with the given full content. Creates parent folders. "
    "Relative paths go into the workspace (e.g. 'loyihalar/app/main.py').",
    params(["path", "content"], path=P("string"), content=P("string", "Full file content")),
    risk_fn=_write_risk,
)
async def write_file(path: str, content: str, ctx=None) -> str:
    p = resolve(path)

    def _do() -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="\n")

    await asyncio.to_thread(_do)
    return f"Yozildi: {p} ({len(content)} belgi)"


@tool(
    "edit_file", "Faylni tahrirlash",
    "Replace an exact text fragment in a file. old_text must match exactly (including spaces) and be unique "
    "unless replace_all=true. Read the file first.",
    params(["path", "old_text", "new_text"], path=P("string"), old_text=P("string"), new_text=P("string"),
           replace_all=P("boolean")),
    risk_fn=_write_risk,
)
async def edit_file(path: str, old_text: str, new_text: str, replace_all: bool = False, ctx=None) -> str:
    p = resolve(path)
    if not p.exists():
        raise ToolError(f"Fayl topilmadi: {p}")
    text = await asyncio.to_thread(_read_text, p)
    count = text.count(old_text)
    if count == 0:
        raise ToolError("old_text faylda topilmadi. Avval read_file bilan aniq matnni ko'ring.")
    if count > 1 and not replace_all:
        raise ToolError(f"old_text {count} marta uchradi. Ko'proq kontekst qo'shing yoki replace_all=true.")
    new = text.replace(old_text, new_text) if replace_all else text.replace(old_text, new_text, 1)
    await asyncio.to_thread(p.write_text, new, "utf-8")
    return f"Tahrirlandi: {p} ({count if replace_all else 1} joy)"


@tool(
    "list_dir", "Papkani ko'rish",
    "List files and folders in a directory (with sizes). Default: workspace.",
    params([], path=P("string", "Folder path")),
)
async def list_dir(path: str = ".", ctx=None) -> str:
    p = resolve(path or ".")
    if not p.is_dir():
        raise ToolError(f"Papka topilmadi: {p}")

    def _do() -> str:
        rows = []
        for child in sorted(p.iterdir(), key=lambda c: (c.is_file(), c.name.lower()))[:300]:
            if child.is_dir():
                rows.append(f"[papka] {child.name}")
            else:
                size = child.stat().st_size
                rows.append(f"{child.name}  ({size / 1024:.1f} KB)")
        return f"{p}\n" + ("\n".join(rows) or "(bo'sh)")

    return await asyncio.to_thread(_do)


@tool(
    "find_files", "Fayl qidirish",
    "Find files by name pattern (e.g. '*.pdf', '*hisobot*') recursively under a folder.",
    params(["pattern"], pattern=P("string"), root=P("string", "Folder, default workspace"),
           max_results=P("integer")),
    timeout=90,
)
async def find_files(pattern: str, root: str = ".", max_results: int = 100, ctx=None) -> str:
    base = resolve(root or ".")
    skip = {".git", "node_modules", ".venv", "__pycache__", "AppData", "$Recycle.Bin", "Windows"}

    def _do() -> list[str]:
        found: list[str] = []
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
            for fn in filenames:
                if fnmatch.fnmatch(fn.lower(), pattern.lower()):
                    found.append(os.path.join(dirpath, fn))
                    if len(found) >= max_results:
                        return found
        return found

    found = await asyncio.to_thread(_do)
    return "\n".join(found) if found else f"Topilmadi: {pattern} ({base})"


@tool(
    "search_text", "Matn qidirish",
    "Search a regex/text inside files under a folder. Returns file:line: text.",
    params(["pattern"], pattern=P("string"), root=P("string"), file_glob=P("string", "e.g. *.py")),
    timeout=90,
)
async def search_text(pattern: str, root: str = ".", file_glob: str = "*", ctx=None) -> str:
    base = resolve(root or ".")
    try:
        rx = re.compile(pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(pattern), re.I)

    def _do() -> list[str]:
        hits: list[str] = []
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", ".venv", "__pycache__"}]
            for fn in filenames:
                if not fnmatch.fnmatch(fn, file_glob):
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    if os.path.getsize(fp) > 3_000_000:
                        continue
                    with open(fp, encoding="utf-8", errors="ignore") as fh:
                        for no, line in enumerate(fh, 1):
                            if rx.search(line):
                                hits.append(f"{fp}:{no}: {line.strip()[:200]}")
                                if len(hits) >= 200:
                                    return hits
                except OSError:
                    continue
        return hits

    hits = await asyncio.to_thread(_do)
    return "\n".join(hits) if hits else "Hech narsa topilmadi."
