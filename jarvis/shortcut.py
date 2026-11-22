"""Ish stolida «RBA Biznes» yorlig'ini yaratish:  .venv\\Scripts\\python.exe -m jarvis.shortcut"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import config

ICON = config.ROOT / "jarvis" / "static" / "jarvis.ico"


def make_icon() -> Path:
    from PIL import Image, ImageDraw, ImageFilter

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([8, 8, size - 8, size - 8], fill=(7, 14, 24, 255))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse([78, 78, 178, 178], fill=(61, 220, 151, 170))
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img)
    d.arc([30, 30, 226, 226], start=-60, end=230, fill=(61, 220, 151, 255), width=14)
    d.arc([62, 62, 194, 194], start=120, end=400, fill=(245, 197, 66, 220), width=9)
    d.ellipse([100, 100, 156, 156], fill=(225, 255, 240, 255))
    img.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return ICON


def desktop() -> Path:
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                         capture_output=True, text=True, check=True)  # noqa: S603,S607
    return Path(out.stdout.strip())


def make_shortcut() -> Path:
    icon = make_icon()
    link = desktop() / "RBA Biznes.lnk"
    target = config.ROOT / "start.bat"
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LINK);"
        "$s.TargetPath=$env:J_TARGET; $s.WorkingDirectory=$env:J_DIR; $s.IconLocation=$env:J_ICON;"
        "$s.WindowStyle=7; $s.Description='RBA Biznes — biznesingizning onlayn jamoasi'; $s.Save()"
    )
    env = {"J_LINK": str(link), "J_TARGET": str(target), "J_DIR": str(config.ROOT), "J_ICON": f"{icon},0"}
    import os

    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True,  # noqa: S603,S607
                   env={**os.environ, **env})
    return link


if __name__ == "__main__":
    path = make_shortcut()
    print(f"Yorliq yaratildi: {path}")
    sys.exit(0)
