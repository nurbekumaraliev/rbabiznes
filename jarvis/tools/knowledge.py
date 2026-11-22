"""Bilim bazasi (data/knowledge): Bitrix24 REST rasmiy hujjatlari, 1C, dasturlash yo'riqnomalari, Jarvis ichki tuzilishi.

Qidiruv SQLite FTS5 (BM25) indeksida — yengil, internetsiz, bir marta quriladi va fayllar o'zgarsa yangilanadi.
Manbalar (hammasi MIT): bitrix24/b24restdocs, Nikolay-Shirokov/cc-1c-skills, Aleksandr-Litvinenko/1c-ai-guide,
msitarzewski/agency-agents, affaan-m/ECC.
"""
from __future__ import annotations

import asyncio
import re
import sqlite3
import threading
from pathlib import Path

from .. import config
from . import P, ToolError, params, tool

KB = config.DATA / "knowledge"
INDEX = config.DATA / "knowledge_index.db"
AREAS = ("business", "writing")
_lock = threading.Lock()
_ready = False


def _files() -> list[Path]:
    return sorted(p for p in KB.rglob("*.md") if p.is_file())


def _signature(files: list[Path]) -> str:
    return f"{len(files)}:{sum(int(p.stat().st_mtime) for p in files)}"


def _clean(text: str) -> str:
    text = re.sub(r"\{%.*?%\}", " ", text)                 # yfm teglar ({% note %} …)
    text = text.replace("#|", "").replace("|#", "").replace("||", "\n").replace("**", "")  # yfm jadvallar → ixcham
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)      # rasmlar
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)   # havolalar → matn
    return re.sub(r"[ \t]+", " ", text)


def _title(text: str, path: Path) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return (m.group(1).strip() if m else path.stem)[:200]


def _build() -> None:
    global _ready
    with _lock:
        if _ready:
            return
        files = _files()
        sig = _signature(files)
        con = sqlite3.connect(INDEX)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
            row = con.execute("SELECT v FROM meta WHERE k='sig'").fetchone()
            if row and row[0] == sig:
                _ready = True
                return
            con.execute("DROP TABLE IF EXISTS docs")
            con.execute("CREATE VIRTUAL TABLE docs USING fts5(path UNINDEXED, area UNINDEXED, title, keys, body, "
                        "tokenize='unicode61 remove_diacritics 2')")
            rows = []
            for p in files:
                rel = p.relative_to(KB).as_posix()
                area = rel.split("/", 1)[0]
                text = p.read_text(encoding="utf-8", errors="replace")
                title = _title(text, p)
                # metod nomlari (crm.deal.add) va fayl nomi (crm-deal-add) — aniq topish uchun
                methods = " ".join(sorted(set(re.findall(r"\b[a-z][a-z0-9]*(?:\.[a-z0-9_]+){1,4}\b", title + " " + text[:600]))))
                keys = f"{p.stem.replace('-', ' ').replace('_', ' ')} {methods} {methods.replace('.', ' ')}"
                rows.append((rel, area, title, keys, _clean(text)))
            con.executemany("INSERT INTO docs VALUES (?,?,?,?,?)", rows)
            con.execute("INSERT OR REPLACE INTO meta VALUES ('sig', ?)", (sig,))
            con.commit()
            _ready = True
        finally:
            con.close()


def _query(q: str) -> str:
    words = [w for w in re.findall(r"[\w.]+", q.lower()) if len(w) > 1]
    terms = []
    for w in words:
        parts = [x for x in w.split(".") if x]
        terms.append('"' + " ".join(parts) + '"' if len(parts) > 1 else f'"{parts[0]}"*' if parts else "")
    return " OR ".join(t for t in terms if t)


def search(query: str, area: str = "all", limit: int = 6) -> list[dict[str, str]]:
    _build()
    fts = _query(query)
    if not fts:
        return []
    con = sqlite3.connect(INDEX)
    try:
        sql = ("SELECT path, area, title, snippet(docs, 4, '«', '»', ' … ', 24) FROM docs WHERE docs MATCH ? "
               + ("AND area = ? " if area in AREAS else "")
               + "ORDER BY bm25(docs, 0, 0, 12.0, 8.0, 1.0) LIMIT ?")
        args = [fts] + ([area] if area in AREAS else []) + [limit]
        rows = con.execute(sql, args).fetchall()
    finally:
        con.close()
    return [{"path": r[0], "area": r[1], "title": r[2], "snippet": re.sub(r"\s+", " ", r[3])} for r in rows]


@tool(
    "knowledge_search", "Bilim bazasidan qidirish",
    "Search the local playbook library: 'business' = founder playbooks (offer, pricing, unit economics, competitors, "
    "marketing plan, brand, operations, launch, 100-buyer consumer panel, board review); 'writing' = unslop (remove "
    "AI-sounding phrasing from scripts, posts, ad texts). Returns titles, paths and snippets — then read the best "
    "file with knowledge_read. For the BUSINESS'S OWN facts (products, prices, FAQ) use business_profile instead.",
    params(["query"], query=P("string", "keywords or exact method name, e.g. 'pricing strategy', 'irresistible offer', "
                                        "'pricing', 'offer'"),
           area=P("string", enum=["all", *AREAS]), limit=P("integer", "1-12, default 6")),
    timeout=180,
)
async def knowledge_search(query: str, area: str = "all", limit: int = 6, ctx=None) -> str:
    if not KB.exists():
        raise ToolError("Bilim bazasi topilmadi (data\\knowledge).")
    if ctx and not _ready and not INDEX.exists():
        await ctx.progress("Bilim bazasi indekslanmoqda (faqat birinchi marta, ~1 daqiqa)…")
    hits = await asyncio.to_thread(search, query, area, max(1, min(int(limit or 6), 12)))
    if not hits:
        return "Hech narsa topilmadi — boshqa (inglizcha yoki metod nomi bilan) so'z bilan qidiring."
    return "\n\n".join(f"{i + 1}. [{h['area']}] {h['title']}\n   fayl: {h['path']}\n   {h['snippet']}"
                       for i, h in enumerate(hits)) + "\n\nTo'liq o'qish: knowledge_read(path)."


@tool(
    "knowledge_read", "Bilim bazasidan o'qish",
    "Read one file from the knowledge base by the path that knowledge_search returned (e.g. "
    "'bitrix24/api-reference/crm/deals/crm-deal-add.md'). Use offset to continue long files.",
    params(["path"], path=P("string"), offset=P("integer", "start character, default 0"),
           max_chars=P("integer", "default 6000")),
    timeout=30,
)
async def knowledge_read(path: str, offset: int = 0, max_chars: int = 6000, ctx=None) -> str:
    rel = path.strip().replace("\\", "/").lstrip("/")
    rel = rel.split("knowledge/", 1)[-1]
    p = (KB / rel).resolve()
    if KB.resolve() not in p.parents or not p.is_file():
        raise ToolError(f"Fayl topilmadi: {rel} — avval knowledge_search bilan to'g'ri yo'lni toping.")
    text = _clean(p.read_text(encoding="utf-8", errors="replace"))
    text = re.sub(r"[ \t]*\n[ \t]*(?:\n[ \t]*)+", "\n\n", text)
    start = max(0, int(offset or 0))
    size = max(2000, min(int(max_chars or 6000), 20000))
    more = f"\n\n… jami {len(text)} belgi; davomi: offset={start + size}" if start + size < len(text) else ""
    return f"{rel}\n\n{text[start:start + size]}{more}"
