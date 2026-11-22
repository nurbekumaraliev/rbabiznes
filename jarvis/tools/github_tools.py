"""GitHub: kerakli dastur/kutubxonani topish, o'qish, yuklab olish va (ruxsat bilan) o'rnatish.

Xavfsizlik chizig'i:
  - qidirish, README o'qish, yuklab olish — so'ramasdan (yuklangan kod ISHGA TUSHIRILMAYDI,
    alohida papkaga tushadi: tools/github/<egasi>__<repo>);
  - o'rnatish (pip/npm — begona kod kompyuterda ishlaydi) — har safar egadan bitta «ha».
Kalit shart emas (GitHub ochiq API: qidiruv 10/daqiqa, qolgani 60/soat). GITHUB_TOKEN muhit
o'zgaruvchisi bo'lsa — limit kattaroq.
"""
from __future__ import annotations

import asyncio
import base64
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

from .. import config
from . import P, ToolError, params, tool

API = "https://api.github.com"
ROOT = config.ROOT / "tools" / "github"
RISKY_LICENSES = {"agpl-3.0": "AGPL — kodni o'zgartirib boshqalarga xizmat qilsangiz, manbani ochishingiz shart",
                  "gpl-3.0": "GPL — o'z dasturingizga qo'shib tarqatsangiz, manbani ochishingiz shart",
                  "gpl-2.0": "GPL — o'z dasturingizga qo'shib tarqatsangiz, manbani ochishingiz shart"}


def _headers() -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "User-Agent": "rba-biznes",
         "X-GitHub-Api-Version": "2022-11-28"}
    tok = os.getenv("GITHUB_TOKEN", "").strip()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


async def _get(path: str, **params_: Any) -> Any:
    async with httpx.AsyncClient(timeout=30, headers=_headers(), follow_redirects=True) as client:
        r = await client.get(f"{API}/{path.lstrip('/')}", params=params_ or None)
    if r.status_code == 403 and "rate limit" in r.text.lower():
        raise ToolError("GitHub so'rov limiti tugadi (kalitsiz: soatiga 60 ta). Bir oz kutib qayta urining.")
    if r.status_code == 404:
        raise ToolError("GitHub'da topilmadi (repo nomi to'g'rimi? shakl: egasi/nomi).")
    if r.status_code >= 400:
        raise ToolError(f"GitHub xatosi {r.status_code}: {r.text[:200]}")
    return r.json()


def _repo_name(repo: str) -> str:
    repo = repo.strip().removesuffix(".git").rstrip("/")
    m = re.search(r"github\.com[/:]([\w.-]+)/([\w.-]+)", repo)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    if re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return repo
    raise ToolError("Repo nomini «egasi/nomi» yoki github.com havolasi shaklida bering.")


def _lic(d: dict[str, Any]) -> str:
    return ((d.get("license") or {}).get("spdx_id") or "litsenziya ko'rsatilmagan")


@tool(
    "github_search", "GitHub'dan qidirish",
    "Search GitHub for open-source projects that solve a need (a tool, library, app, model, script). Returns the "
    "best repositories with stars, license, last update and description. Use it whenever the owner wants a new "
    "capability and before writing something from scratch. Then use github_repo to read the README of the best one.",
    params(["query"], query=P("string", "What you need, in English keywords, e.g. 'beat detection python'"),
           language=P("string", "Programming language filter, e.g. Python (optional)"),
           limit=P("integer", "How many results (default 8)")),
    timeout=60,
)
async def github_search(query: str, language: str = "", limit: int = 8, ctx=None) -> str:
    # mazmun bo'yicha eng mos (GitHub best-match), juda kichik/tashlab ketilgan loyihalarsiz
    q = query.strip() + " stars:>15 archived:false" + (f" language:{language.strip()}" if language.strip() else "")
    data = await _get("search/repositories", q=q, per_page=max(1, min(20, limit)))
    items = data.get("items") or []
    if not items:
        return f"«{query}» bo'yicha GitHub'da hech narsa topilmadi. Boshqa kalit so'zlar bilan urining."
    rows = []
    for i, it in enumerate(items, 1):
        rows.append(f"{i}. {it['full_name']} — ⭐ {it.get('stargazers_count', 0):,} · {_lic(it)} · "
                    f"oxirgi yangilanish {str(it.get('pushed_at', ''))[:10]} · {it.get('language') or '-'}\n"
                    f"   {(it.get('description') or '').strip()[:200]}\n   {it['html_url']}")
    return "\n".join(rows)


@tool(
    "github_repo", "GitHub repo'ni o'qish",
    "Read a GitHub repository before using it: description, stars, license (with a warning if it restricts use), "
    "last update, latest release files, how it installs (requirements.txt / pyproject / package.json / releases) "
    "and the README text. Decide from this whether it fits, is maintained and runs on Windows without a big GPU.",
    params(["repo"], repo=P("string", "owner/name or a github.com URL"),
           readme_chars=P("integer", "How much README to return (default 6000)")),
    timeout=90,
)
async def github_repo(repo: str, readme_chars: int = 6000, ctx=None) -> str:
    name = _repo_name(repo)
    d = await _get(f"repos/{name}")
    lic = _lic(d)
    out = [f"{d['full_name']} — ⭐ {d.get('stargazers_count', 0):,}, fork {d.get('forks_count', 0):,}",
           f"Tavsif: {d.get('description') or '-'}",
           f"Til: {d.get('language') or '-'} · Litsenziya: {lic} · Oxirgi yangilanish: {str(d.get('pushed_at'))[:10]}"
           + (" · ⚠️ ARXIVLANGAN (endi yangilanmaydi)" if d.get("archived") else "")]
    warn = RISKY_LICENSES.get(lic.lower())
    if warn:
        out.append(f"⚠️ Litsenziya: {warn}.")
    if lic == "litsenziya ko'rsatilmagan" or lic == "NOASSERTION":
        out.append("⚠️ Litsenziya aniq emas — qonuniy ishlatish huquqi noma'lum.")
    try:
        files = {f["name"].lower() for f in await _get(f"repos/{name}/contents")}
        how = [k for k in ("requirements.txt", "pyproject.toml", "setup.py", "package.json", "dockerfile",
                           "install.bat", "install.ps1", "makefile") if k in files]
        out.append(f"O'rnatish fayllari: {', '.join(how) or 'topilmadi'}")
    except ToolError:
        pass
    try:
        rel = await _get(f"repos/{name}/releases/latest")
        assets = [f"{a['name']} ({a.get('size', 0) // 1048576} MB)" for a in rel.get("assets") or []][:12]
        out.append(f"Oxirgi reliz: {rel.get('tag_name')} ({str(rel.get('published_at'))[:10]}); fayllar: "
                   f"{', '.join(assets) or 'faqat manba kod'}")
    except ToolError:
        out.append("Reliz yo'q (faqat manba kod).")
    try:
        rd = await _get(f"repos/{name}/readme")
        text = base64.b64decode(rd.get("content", "")).decode("utf-8", errors="replace")
        out.append("\n--- README ---\n" + text[: max(500, min(20000, readme_chars))])
    except ToolError:
        out.append("README yo'q.")
    return "\n".join(out)


async def _run(cmd: list[str], cwd: Path | None = None, timeout: float = 900) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(cwd) if cwd else None, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT,
                                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise ToolError(f"Buyruq {int(timeout)} soniyada tugamadi va to'xtatildi.") from None
    return proc.returncode or 0, out.decode("utf-8", errors="replace")


@tool(
    "github_download", "GitHub'dan yuklab olish",
    "Download a GitHub project to the computer WITHOUT running it: what=source makes a shallow git clone; "
    "what=release downloads one file from the latest release (choose it with asset, e.g. a Windows .zip/.exe). "
    "Files go to the app folder: tools\\github\\<owner>__<repo>. Read the README first (github_repo). Nothing is "
    "executed here; installing is a separate step (github_install) that asks the owner.",
    params(["repo"], repo=P("string", "owner/name or github.com URL"),
           what=P("string", enum=["source", "release"]),
           asset=P("string", "For what=release: part of the file name to pick (e.g. 'windows', 'win64.zip')")),
    timeout=1200,
)
async def github_download(repo: str, what: str = "source", asset: str = "", ctx=None) -> str:
    name = _repo_name(repo)
    dest = ROOT / name.replace("/", "__")
    ROOT.mkdir(parents=True, exist_ok=True)
    if what == "release":
        rel = await _get(f"repos/{name}/releases/latest")
        assets = rel.get("assets") or []
        if not assets:
            raise ToolError("Relizda yuklanadigan fayl yo'q — what=source bilan manba kodni oling.")
        want = asset.lower().strip()
        pick = next((a for a in assets if want and want in a["name"].lower()), None)
        if not pick:
            pick = next((a for a in assets if re.search(r"win|windows|x86_64-pc|\.exe$|\.msi$", a["name"], re.I)), None)
        if not pick:
            names = ", ".join(a["name"] for a in assets[:15])
            raise ToolError(f"Qaysi faylni olay? asset= bilan tanlang. Bor fayllar: {names}")
        if pick.get("size", 0) > 1500 * 1048576:
            raise ToolError(f"{pick['name']} juda katta ({pick['size'] // 1048576} MB).")
        target = dest / "release" / pick["name"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if ctx:
            await ctx.progress(f"Yuklanmoqda: {pick['name']} ({pick.get('size', 0) // 1048576} MB)…")
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=600), follow_redirects=True,
                                     headers={"User-Agent": "rba-biznes"}) as client:
            async with client.stream("GET", pick["browser_download_url"]) as r:
                r.raise_for_status()
                with target.open("wb") as f:
                    async for chunk in r.aiter_bytes(1 << 20):
                        f.write(chunk)
        return (f"Yuklandi (ishga tushirilmadi): {target}\nReliz: {rel.get('tag_name')}. Ishga tushirish yoki "
                f"o'rnatish — egasining ruxsati bilan (github_install yoki run_command).")
    if not shutil.which("git"):
        raise ToolError("git o'rnatilmagan.")
    if (dest / ".git").exists():
        code, log = await _run(["git", "-C", str(dest), "pull", "--ff-only", "--depth", "1"], timeout=600)
        state = "yangilandi"
    else:
        code, log = await _run(["git", "clone", "--depth", "1", f"https://github.com/{name}.git", str(dest)],
                               timeout=1200)
        state = "yuklandi"
    if code != 0:
        raise ToolError("git xatosi: " + log[-400:])
    size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file()) // 1048576
    top = ", ".join(sorted(p.name for p in dest.iterdir() if not p.name.startswith("."))[:25])
    return f"Manba kod {state} (ishga tushirilmadi): {dest} · {size} MB\nIchida: {top}"


def _install_risk(_args: dict[str, Any]) -> str:
    return "ask"  # begona kod kompyuterda ishlaydi — har doim egadan bitta «ha»


@tool(
    "github_install", "GitHub'dan o'rnatish",
    "Install a GitHub project into Jarvis so its features can be used. method=pip installs a Python package into "
    "Jarvis's own environment (from PyPI name, or from the GitHub repo); method=requirements installs the "
    "requirements.txt of a downloaded repo; method=npm runs 'npm install --ignore-scripts' in a downloaded Node "
    "project. ALWAYS read github_repo first (license, maintenance, Windows/CPU support) and tell the owner what "
    "will be installed and why. Never run unknown installers or .exe files with this tool.",
    params(["repo", "method"], repo=P("string", "owner/name, github URL, or a PyPI package name for method=pip"),
           method=P("string", enum=["pip", "requirements", "npm"]),
           package=P("string", "For method=pip: PyPI package name if different from the repo (preferred)")),
    risk_fn=_install_risk, timeout=1800,
)
async def github_install(repo: str, method: str, package: str = "", ctx=None) -> str:
    py = str(config.VENV_SCRIPTS / "python.exe") if (config.VENV_SCRIPTS / "python.exe").exists() else sys.executable
    if method == "pip":
        spec = package.strip()
        if not spec:
            spec = f"git+https://github.com/{_repo_name(repo)}.git" if "/" in repo else repo.strip()
        if ctx:
            await ctx.progress(f"pip install {spec} …")
        code, log = await _run([py, "-m", "pip", "install", "--no-input", spec], timeout=1800)
    elif method == "requirements":
        dest = ROOT / _repo_name(repo).replace("/", "__")
        req = dest / "requirements.txt"
        if not req.exists():
            raise ToolError("requirements.txt topilmadi — avval github_download(what=source).")
        code, log = await _run([py, "-m", "pip", "install", "--no-input", "-r", str(req)], cwd=dest, timeout=1800)
    elif method == "npm":
        dest = ROOT / _repo_name(repo).replace("/", "__")
        if not (dest / "package.json").exists():
            raise ToolError("package.json topilmadi — avval github_download(what=source).")
        npm = shutil.which("npm") or shutil.which("npm.cmd")
        if not npm:
            raise ToolError("Node.js (npm) o'rnatilmagan.")
        code, log = await _run([npm, "install", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=dest, timeout=1800)
    else:
        raise ToolError("method: pip | requirements | npm")
    tail = "\n".join(log.strip().splitlines()[-12:])
    if code != 0:
        raise ToolError(f"O'rnatishda xato:\n{tail}")
    return f"O'rnatildi ({method}).\n{tail}"
