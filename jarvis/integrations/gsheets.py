"""Google Sheets (xizmat akkaunti — service account — orqali, bepul)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from .. import config, settings

KEY_FILE = config.DATA / "google-service-account.json"


class SheetsError(Exception):
    pass


def key_path() -> Path:
    custom = settings.get("integrations", "google_sheets", "service_account_file") or ""
    return Path(custom) if custom else KEY_FILE


def connected() -> bool:
    return key_path().exists()


def service_email() -> str:
    try:
        return json.loads(key_path().read_text(encoding="utf-8")).get("client_email", "")
    except (OSError, json.JSONDecodeError):
        return ""


_client = None


def _gc():
    global _client
    if _client is None:
        import gspread

        if not connected():
            raise SheetsError("Google Sheets ulanmagan (Integratsiyalar → Google Sheets → JSON kalit fayl).")
        _client = gspread.service_account(filename=str(key_path()))
    return _client


def reset() -> None:
    global _client
    _client = None


def _open(sheet: str):
    import gspread

    gc = _gc()
    sheet = (sheet or settings.get("integrations", "google_sheets", "default_sheet_url") or "").strip()
    if not sheet:
        raise SheetsError("Jadval manzili (URL) berilmagan.")
    try:
        return gc.open_by_url(sheet) if sheet.startswith("http") else gc.open_by_key(sheet)
    except gspread.SpreadsheetNotFound as exc:
        raise SheetsError(f"Jadval topilmadi yoki ruxsat yo'q. Jadvalni {service_email()} manziliga "
                          "'Muharrir' (Editor) qilib ulashing.") from exc
    except gspread.exceptions.APIError as exc:
        raise SheetsError(f"Google xatosi: {exc}") from exc


def _ws(sh, tab: str | None):
    if tab:
        try:
            return sh.worksheet(tab)
        except Exception as exc:  # noqa: BLE001
            names = [w.title for w in sh.worksheets()]
            raise SheetsError(f"'{tab}' varag'i yo'q. Mavjud: {', '.join(names)}") from exc
    return sh.sheet1


async def read(sheet: str, tab: str | None = None, cell_range: str | None = None) -> dict[str, Any]:
    def _do():
        sh = _open(sheet)
        ws = _ws(sh, tab)
        values = ws.get(cell_range) if cell_range else ws.get_all_values()
        return {"title": sh.title, "tab": ws.title, "tabs": [w.title for w in sh.worksheets()],
                "rows": [list(r) for r in values]}
    return await asyncio.to_thread(_do)


async def write(sheet: str, cell_range: str, values: list[list[Any]], tab: str | None = None) -> str:
    def _do():
        ws = _ws(_open(sheet), tab)
        ws.update(values=values, range_name=cell_range, value_input_option="USER_ENTERED")
        return f"Yozildi: {ws.title}!{cell_range}"
    return await asyncio.to_thread(_do)


async def append(sheet: str, rows: list[list[Any]], tab: str | None = None) -> str:
    def _do():
        ws = _ws(_open(sheet), tab)
        ws.append_rows(rows, value_input_option="USER_ENTERED")
        return f"{len(rows)} qator qo'shildi: {ws.title}"
    return await asyncio.to_thread(_do)


async def add_tab(sheet: str, title: str, rows: int = 1000, cols: int = 26) -> str:
    def _do():
        sh = _open(sheet)
        sh.add_worksheet(title=title, rows=rows, cols=cols)
        return f"Yangi varaq: {title}"
    return await asyncio.to_thread(_do)


async def test() -> str:
    def _do():
        _gc()
        return f"Kalit o'qildi. Jadvallarni shu manzilga ulashing: {service_email()}"
    msg = await asyncio.to_thread(_do)
    url = settings.get("integrations", "google_sheets", "default_sheet_url") or ""
    if url:
        data = await read(url)
        msg += f"; '{data['title']}' jadvali ochildi ({len(data['rows'])} qator)"
    return msg
