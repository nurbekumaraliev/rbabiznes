"""Ko'nikmalar (skills): workspace\\.claude\\skills\\<nom>\\SKILL.md — bepul miya ham ulardan foydalanadi.

Claude miyasi skill'larni o'zi yuklaydi. Bepul miya (Gemini va boshqalar) esa shu vosita orqali kerakli
skill ko'rsatmasini o'qiydi va unga amal qiladi (skript va qo'shimcha fayllar yo'li bilan birga).
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from .. import config
from . import P, ToolError, params, tool

log = logging.getLogger("jarvis.skills")

SKILLS_DIR = config.WORKSPACE / ".claude" / "skills"
MAX_BODY = 16_000
MAX_FILES = 40


def _meta(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    _, head, body = text.split("---", 2)
    try:
        import yaml

        meta = yaml.safe_load(head) or {}
    except Exception:  # noqa: BLE001
        meta = {}
    return {k: str(v) for k, v in meta.items() if isinstance(v, (str, int, float))}, body.strip()


@lru_cache(maxsize=1)
def _catalog(_mtime: float) -> dict[str, tuple[str, Path]]:
    out: dict[str, tuple[str, Path]] = {}
    for f in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        try:
            meta, _ = _meta(f.read_text(encoding="utf-8"))
        except OSError:
            continue
        out[meta.get("name") or f.parent.name] = (meta.get("description", ""), f.parent)
    return out


def catalog() -> dict[str, tuple[str, Path]]:
    try:
        return _catalog(SKILLS_DIR.stat().st_mtime)
    except OSError:
        return {}


def _find(name: str) -> str:
    cat = catalog()
    key = name.strip().lower()
    if key in cat:
        return key
    matches = [n for n in cat if key in n.lower()]
    if len(matches) == 1:
        return matches[0]
    raise ToolError(f"Bunday skill yo'q: {name}. use_skill(name='list') bilan ro'yxatni ko'ring.")


@tool(
    "use_skill", "Skill (ko'nikma)",
    "Load expert instructions (a skill) before doing a specialised task, then FOLLOW them: Word/PDF/PowerPoint/"
    "Excel files (docx, pdf, pptx, xlsx), websites and web apps (frontend-design, web-artifacts-builder, "
    "webapp-testing, playwright, vercel-deploy, netlify-deploy), building programs (spec-driven-development, "
    "planning-and-task-breakdown, incremental-implementation, test-driven-development, debugging-and-error-"
    "recovery, code-review-and-quality, cli-creator, winui-app, mcp-builder, jupyter-notebook), security "
    "(security-and-hardening, security-best-practices), design (canvas-design, algorithmic-art, theme-factory), "
    "writing docs (doc-coauthoring), video (video-yasash), social analytics (ijtimoiy-tarmoq-tahlili), computer "
    "control (kompyuter-boshqaruvi), making new skills (skill-creator). name='list' shows all skills with "
    "descriptions. The result includes the skill folder path: read its reference files with read_file and run "
    "its scripts with run_command when the instructions say so.",
    params(["name"], name=P("string", "Skill name, or 'list'")),
    timeout=30,
    available=lambda: bool(catalog()),
)
async def use_skill(name: str, ctx=None) -> str:
    cat = catalog()
    if name.strip().lower() in ("list", "ro'yxat", "all"):
        return "\n".join(f"- {n}: {d[:160]}" for n, (d, _) in cat.items())
    key = _find(name)
    desc, folder = cat[key]
    _, body = _meta((folder / "SKILL.md").read_text(encoding="utf-8"))
    if len(body) > MAX_BODY:
        body = body[:MAX_BODY] + "\n…(qisqartirildi — to'liq matn: SKILL.md)"
    files = [p.relative_to(folder).as_posix() for p in sorted(folder.rglob("*"))
             if p.is_file() and p.name not in ("SKILL.md", "LICENSE.txt") and "__pycache__" not in p.parts]
    listing = "\n".join(f"  {f}" for f in files[:MAX_FILES])
    more = f"\n  …yana {len(files) - MAX_FILES} ta fayl" if len(files) > MAX_FILES else ""
    return (f"# Skill: {key}\n{desc}\n\nPapka: {folder}\n"
            + (f"Fayllar (yo'llar shu papkaga nisbatan):\n{listing}{more}\n" if files else "")
            + f"\n---\n{body}")
