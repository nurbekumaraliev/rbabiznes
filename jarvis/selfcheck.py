"""Kod qo'riqchisi: Jarvis kodi o'zgarganda «ulanmay qolgan» nomlarni (import qilinmagan funksiya va h.k.) topadi.

Masalan: server.py for_speech() ni chaqiradi, lekin import qilmagan — Jarvis ishga tushadi, lekin ovoz
so'ralganda «Internal Server Error» beradi. Bu tekshiruv shunday xatoni qayta ishga tushishdan OLDIN ushlaydi.
"""
from __future__ import annotations

import ast
import builtins
from pathlib import Path

_BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__", "__path__", "__builtins__"}


def problems(path: Path) -> list[str]:
    """Fayldagi sintaksis xatosi va hech qayerda aniqlanmagan nomlar ro'yxati (bo'sh — hammasi joyida)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except SyntaxError as exc:
        return [f"{path.name}:{exc.lineno}: sintaksis xatosi — {exc.msg}"]
    except OSError:
        return []
    defined = set(_BUILTINS)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name == "*":
                    return []  # «import *» — aniq bilib bo'lmaydi
                defined.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            defined.add(n.id)
        elif isinstance(n, ast.arg):
            defined.add(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            defined.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            defined.update(n.names)
        elif isinstance(n, ast.MatchAs) and n.name:
            defined.add(n.name)
    seen, out = set(), []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in defined and n.id not in seen:
            seen.add(n.id)
            out.append(f"{path.name}:{n.lineno}: «{n.id}» aniqlanmagan (import yo'q?)")
    return out


def check(paths: list[Path]) -> list[str]:
    out: list[str] = []
    for p in paths:
        if p.suffix == ".py":
            out += problems(p)
    return out
