"""Kompyuterni boshqarish vositalari (Windows)."""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
from datetime import datetime
from typing import Any

from .. import config
from . import P, ToolError, params, tool

SAFE_START = re.compile(
    r"^\s*(Get-|Test-Path|Select-String|Measure-Object|Resolve-Path|where(\.exe)?\s|dir\b|ls\b|"
    r"yt-dlp\b|ffprobe\b|ffmpeg\b|python(\.exe)?\s+(--version|-c\s)|node\s+--version|git\s+(status|log|diff)\b|"
    r"ipconfig\b|systeminfo\b|tasklist\b|hostname\b|whoami\b|echo\b|type\b|cat\b)",
    re.I,
)
DANGER = re.compile(
    r"(Remove-Item|\brm\b|\bdel\b|\brmdir\b|\bformat\b|shutdown|Restart-Computer|Stop-Computer|Stop-Process|"
    r"taskkill|Set-ItemProperty|New-ItemProperty|\breg\s|Set-ExecutionPolicy|Invoke-WebRequest|iwr\b|curl\b|"
    r"Start-Process|Out-File|Set-Content|Add-Content|Move-Item|Rename-Item|Copy-Item|>|pip\s+install|npm\s+i)",
    re.I,
)


def command_risk(args: dict[str, Any]) -> str:
    cmd = str(args.get("command", ""))
    if args.get("background"):
        return "ask"
    if SAFE_START.match(cmd) and not DANGER.search(cmd):
        return "safe"
    return "ask"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = str(config.VENV_SCRIPTS) + os.pathsep + env.get("PATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)  # noqa: S603,S607


async def run_powershell(command: str, timeout: float = 120, cwd: str | None = None) -> tuple[int, str]:
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; " + command
    proc = await asyncio.create_subprocess_exec(
        "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL,
        cwd=cwd or str(config.WORKSPACE), env=_env(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        await asyncio.to_thread(_kill_tree, proc.pid)
        raise ToolError(f"Buyruq {int(timeout)} soniyada tugamadi va to'xtatildi. "
                        "Uzoq ishlar uchun timeout ni oshiring yoki background=true qiling.") from None
    text = out.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
    return proc.returncode or 0, text


@tool(
    "run_command", "Buyruq",
    "Run a Windows PowerShell command on the user's PC (cwd = workspace). Use for python scripts, ffmpeg, "
    "yt-dlp, git, npm, pip install, file operations. Returns exit code and output. "
    "Set background=true for long-running servers/apps (returns immediately). timeout in seconds (max 3600).",
    params(["command"], command=P("string", "PowerShell command"), timeout=P("integer"),
           cwd=P("string", "Working folder"), background=P("boolean")),
    risk_fn=command_risk,
    timeout=3700,
)
async def run_command(command: str, timeout: int = 120, cwd: str | None = None, background: bool = False,
                      ctx=None) -> str:
    folder = cwd or str(config.WORKSPACE)
    if not os.path.isdir(folder):
        raise ToolError(f"Papka topilmadi: {folder}")
    if background:
        log_path = config.DATA / f"bg-{datetime.now():%Y%m%d-%H%M%S}.log"
        with open(log_path, "wb") as log_file:
            proc = subprocess.Popen(  # noqa: S603
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                cwd=folder, env=_env(), stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        await asyncio.sleep(3)
        early = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
        state = "ishlayapti" if proc.poll() is None else f"tugadi (kod {proc.returncode})"
        return f"Fonda ishga tushdi, PID {proc.pid}, holat: {state}. Jurnal: {log_path}\n{early}"
    code, out = await run_powershell(command, timeout=min(max(int(timeout or 120), 5), 3600), cwd=folder)
    return f"[chiqish kodi {code}]\n{out or '(chiqish yo‘q)'}"


@tool(
    "open_item", "Ochish",
    "Open an app (e.g. 'chrome', 'notepad', 'telegram', 'excel'), a website URL, a file or a folder on the PC.",
    params(["target"], target=P("string")),
)
async def open_item(target: str, ctx=None) -> str:
    t = target.strip()
    safe = t.replace("'", "''")
    code, out = await run_powershell(f"Start-Process '{safe}'", timeout=20)
    if code == 0:
        return f"Ochildi: {t}"
    code2, apps = await run_powershell(
        f"Get-StartApps | Where-Object {{ $_.Name -like '*{safe}*' }} | Select-Object -First 3 | "
        "ForEach-Object { $_.Name + '|' + $_.AppID }", timeout=20)
    rows = [r for r in apps.splitlines() if "|" in r]
    if rows:
        name, appid = rows[0].split("|", 1)
        await run_powershell(f"Start-Process 'shell:AppsFolder\\{appid}'", timeout=20)
        return f"Ochildi: {name}"
    raise ToolError(f"Ochib bo'lmadi: {t}. {out[:300]}")


@tool(
    "take_screenshot", "Skrinshot",
    "Take a screenshot of the main screen. Returns the PNG path; use analyze_image to see what is on it.",
)
async def take_screenshot(ctx=None) -> str:
    path = config.WORKSPACE / "yuklamalar" / f"skrinshot-{datetime.now():%Y%m%d-%H%M%S}.png"
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$img=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
        "[System.Drawing.Graphics]::FromImage($img).CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
        f"$img.Save('{path}')"
    )
    code, out = await run_powershell(script, timeout=30)
    if code != 0 or not path.exists():
        raise ToolError(f"Skrinshot olinmadi: {out[:300]}")
    return f"Skrinshot saqlandi: {path}"


@tool(
    "set_volume", "Ovoz balandligi",
    "Change system volume: action = up | down | mute; steps = 1..50 (each ~2%).",
    params(["action"], action=P("string", enum=["up", "down", "mute"]), steps=P("integer")),
)
async def set_volume(action: str, steps: int = 10, ctx=None) -> str:
    key = {"up": 175, "down": 174, "mute": 173}.get(action)
    if key is None:
        raise ToolError("action: up, down yoki mute")
    n = 1 if action == "mute" else max(1, min(int(steps or 10), 50))
    await run_powershell(f"$w=New-Object -ComObject WScript.Shell; 1..{n} | % {{ $w.SendKeys([char]{key}) }}", 20)
    return f"Ovoz: {action} ({n})"
