"""Oynalar va dasturlarni boshqarish — Windows UI Automation (pywinauto) orqali, skrinshotsiz.

Jarvis oynalar ro'yxatini, oyna ichidagi tugma/maydonlarni (nomi va turi bilan) ko'radi, ularni bosadi, matn yozadi,
klaviatura tugmalarini bosadi. Hamma chaqiruvlar bitta alohida oqimda (COM uchun) bajariladi.
"""
from __future__ import annotations

import asyncio
import ctypes
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import P, ToolError, params, tool

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="uia")
_cache: dict[int, list[Any]] = {}  # oyna handle → oxirgi window_controls ro'yxati (raqam bilan bosish uchun)
MAX_CONTROLS = 250


async def _run(fn, *args, timeout: float = 45):
    loop = asyncio.get_running_loop()
    try:
        return await asyncio.wait_for(loop.run_in_executor(_executor, fn, *args), timeout=timeout)
    except asyncio.TimeoutError:
        raise ToolError("Oyna javob bermadi (dastur qotib qolgan bo'lishi mumkin).") from None


def _desktop():
    from pywinauto import Desktop  # birinchi chaqiruvda shu oqimda COM ishga tushadi

    return Desktop(backend="uia")


def _process_name(pid: int) -> str:
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(512)
        size = ctypes.c_ulong(512)
        ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        ctypes.windll.kernel32.CloseHandle(h)
        return buf.value.rsplit("\\", 1)[-1] if ok else ""
    except Exception:  # noqa: BLE001
        return ""


def _windows() -> list[Any]:
    out = []
    for w in _desktop().windows():
        try:
            if w.is_visible() and w.window_text().strip():
                out.append(w)
        except Exception:  # noqa: BLE001
            continue
    return out


def _find_window(window: str):
    wins = _windows()
    key = (window or "").strip()
    if not key:
        raise ToolError("Qaysi oyna? Avval list_windows bilan ro'yxatni ko'ring.")
    if key.isdigit():
        for w in wins:
            if w.handle == int(key):
                return w
    low = key.lower()
    exact = [w for w in wins if w.window_text().strip().lower() == low]
    if exact:
        return exact[0]
    part = [w for w in wins if low in w.window_text().lower()
            or low in _process_name(w.element_info.process_id).lower()]
    if part:
        return part[0]
    raise ToolError(f"«{key}» oynasi topilmadi. Ochiq oynalar: "
                    + "; ".join(w.window_text()[:40] for w in wins[:15]))


def _describe(el) -> str:
    info = el.element_info
    name = (info.name or "").strip().replace("\n", " ")
    parts = [info.control_type or "?", f"'{name[:60]}'" if name else ""]
    if info.automation_id:
        parts.append(f"id={info.automation_id}")
    try:
        if not el.is_enabled():
            parts.append("(o'chiq)")
    except Exception:  # noqa: BLE001
        pass
    return " ".join(p for p in parts if p)


INTERESTING = {"Button", "Edit", "Document", "MenuItem", "CheckBox", "RadioButton", "ComboBox", "ListItem",
               "TabItem", "Hyperlink", "TreeItem", "Text", "SplitButton", "DataItem", "Menu", "List", "Tab"}


def _sync_list_windows() -> str:
    rows = []
    for w in _windows():
        info = w.element_info
        rows.append(f"[{w.handle}] {w.window_text()[:80]} — {_process_name(info.process_id) or '?'}")
    return "\n".join(rows) or "Ochiq oyna yo'q."


def _sync_controls(window: str, depth: int, filter_text: str) -> str:
    w = _find_window(window)
    found: list[Any] = []
    lines: list[str] = []
    flt = (filter_text or "").lower()
    level = [w]
    for _ in range(max(1, min(int(depth or 6), 12))):
        nxt = []
        for el in level:
            try:
                kids = el.children()
            except Exception:  # noqa: BLE001
                continue
            for k in kids:
                nxt.append(k)
                info = k.element_info
                if info.control_type not in INTERESTING:
                    continue
                if not (info.name or info.automation_id) and info.control_type not in ("Edit", "Document"):
                    continue
                desc = _describe(k)
                if flt and flt not in desc.lower():
                    continue
                found.append(k)
                lines.append(f"#{len(found)} {desc}")
                if len(found) >= MAX_CONTROLS:
                    break
            if len(found) >= MAX_CONTROLS:
                break
        level = nxt
        if not level or len(found) >= MAX_CONTROLS:
            break
    _cache[w.handle] = found
    head = f"Oyna [{w.handle}] {w.window_text()[:80]}: {len(found)} ta element" + (
        " (ko'p — filter bilan toraytiring)" if len(found) >= MAX_CONTROLS else "")
    return head + "\n" + "\n".join(lines)


def _resolve(w, name: str, auto_id: str, control_type: str, index: int | None):
    if index:
        items = _cache.get(w.handle) or []
        if not 1 <= int(index) <= len(items):
            raise ToolError("Bunday raqamli element yo'q. Avval window_controls ni qayta chaqiring.")
        return items[int(index) - 1]
    crit: dict[str, Any] = {}
    if auto_id:
        crit["auto_id"] = auto_id
    if control_type:
        crit["control_type"] = control_type
    if name:
        crit["title"] = name
    if crit:
        try:
            return w.child_window(**crit).wrapper_object()
        except Exception:  # noqa: BLE001
            pass
    if name:  # nomi qisman mos kelsa
        low = name.lower()
        for el in w.descendants():
            info = el.element_info
            if low in (info.name or "").lower() and (not control_type or info.control_type == control_type):
                return el
    raise ToolError("Element topilmadi. window_controls bilan aniq nomini yoki raqamini ko'ring.")


def _sync_click(window, name, auto_id, control_type, index, double, right) -> str:
    w = _find_window(window)
    el = _resolve(w, name, auto_id, control_type, index)
    desc = _describe(el)
    if not double and not right:
        try:
            el.invoke()  # tugmani sichqonchasiz bosish (eng ishonchli)
            return f"Bosildi: {desc}"
        except Exception:  # noqa: BLE001
            pass
    try:
        w.set_focus()
    except Exception:  # noqa: BLE001
        pass
    if right:
        el.click_input(button="right")
    elif double:
        el.double_click_input()
    else:
        el.click_input()
    return f"{'Ikki marta bosildi' if double else 'O‘ng tugma bosildi' if right else 'Bosildi'}: {desc}"


def _escape_keys(text: str) -> str:
    return re.sub(r"([{}()+^%~])", r"{\1}", text)


def _sync_type(window, text, name, auto_id, control_type, index, clear, enter) -> str:
    w = _find_window(window)
    el = _resolve(w, name, auto_id, control_type, index) if (name or auto_id or control_type or index) else None
    target = el or w
    if el is not None and clear:
        try:
            el.set_edit_text(text)
            if enter:
                el.type_keys("{ENTER}")
            return f"Yozildi ({len(text)} belgi): {_describe(el)}"
        except Exception:  # noqa: BLE001
            pass
    try:
        w.set_focus()
        if el is not None:
            el.set_focus()
    except Exception:  # noqa: BLE001
        pass
    if clear:
        target.type_keys("^a{BACKSPACE}")
    target.type_keys(_escape_keys(text), with_spaces=True, with_newlines=True, with_tabs=True, pause=0.005)
    if enter:
        target.type_keys("{ENTER}")
    return f"Yozildi ({len(text)} belgi) → {_describe(el) if el is not None else w.window_text()[:60]}"


KEYMAP = {"ctrl": "^", "control": "^", "alt": "%", "shift": "+"}
NAMED = {"enter": "{ENTER}", "esc": "{ESC}", "escape": "{ESC}", "tab": "{TAB}", "backspace": "{BACKSPACE}",
         "delete": "{DELETE}", "del": "{DELETE}", "space": "{SPACE}", "up": "{UP}", "down": "{DOWN}",
         "left": "{LEFT}", "right": "{RIGHT}", "home": "{HOME}", "end": "{END}", "pageup": "{PGUP}",
         "pagedown": "{PGDN}", "insert": "{INSERT}", "printscreen": "{PRTSC}"}


def _to_pywinauto(combo: str) -> str:
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        return ""
    *mods, key = parts
    win = "win" in mods or "windows" in mods
    prefix = "".join(KEYMAP.get(m, "") for m in mods)
    if key in NAMED:
        k = NAMED[key]
    elif re.fullmatch(r"f\d{1,2}", key):
        k = "{" + key.upper() + "}"
    elif len(key) == 1:
        k = _escape_keys(key)
    else:
        raise ToolError(f"Noma'lum tugma: {key}")
    if win:
        return "{VK_LWIN down}" + prefix + k + "{VK_LWIN up}"
    return prefix + (f"({k})" if prefix and len(k) > 1 and not k.startswith("{") else k)


def _sync_keys(keys: str, window: str) -> str:
    from pywinauto.keyboard import send_keys

    if window:
        try:
            _find_window(window).set_focus()
        except ToolError:
            raise
        except Exception:  # noqa: BLE001
            pass
    seq = "".join(_to_pywinauto(c) for c in keys.split())
    if not seq:
        raise ToolError("Tugmalar ko'rsatilmagan. Masalan: ctrl+s, alt+f4, enter, win+r")
    send_keys(seq, pause=0.03)
    return f"Bosildi: {keys}"


def _sync_window_action(window: str, action: str) -> str:
    w = _find_window(window)
    title = w.window_text()[:60]
    if action == "focus":
        w.set_focus()
    elif action == "minimize":
        w.minimize()
    elif action == "maximize":
        w.maximize()
    elif action == "restore":
        w.restore()
    elif action == "close":
        w.close()
    else:
        raise ToolError("action: focus, minimize, maximize, restore, close")
    return f"{action}: {title}"


def _sync_read(window: str, max_chars: int) -> str:
    w = _find_window(window)
    chunks: list[str] = []
    total = 0
    for el in w.descendants():
        info = el.element_info
        if info.control_type not in ("Edit", "Document", "Text", "DataItem", "ListItem"):
            continue
        text = ""
        try:
            iface = getattr(el, "iface_value", None)
            text = iface.CurrentValue if iface else ""
        except Exception:  # noqa: BLE001
            text = ""
        text = (text or info.name or "").strip()
        if text and (not chunks or chunks[-1] != text):
            chunks.append(text)
            total += len(text)
            if total > max_chars:
                break
    body = "\n".join(chunks)
    return f"[{w.window_text()[:80]}]\n" + (body[:max_chars] or "(matn topilmadi)")


def _sync_mouse(x: int, y: int, button: str, double: bool) -> str:
    from pywinauto import mouse

    if double:
        mouse.double_click(button=button, coords=(int(x), int(y)))
    else:
        mouse.click(button=button, coords=(int(x), int(y)))
    return f"Sichqoncha: {button} {'ikki marta ' if double else ''}({x}, {y})"


# ---------------- Vositalar ----------------
@tool("list_windows", "Ochiq oynalar",
      "List all open windows on the user's screen: [handle] title — program. First step for controlling any app.",
      timeout=60)
async def list_windows(ctx=None) -> str:
    return await _run(_sync_list_windows)


@tool(
    "window_controls", "Oyna ichini ko'rish",
    "See the buttons, text fields, menus, tabs, links and texts inside a window (no screenshot needed). "
    "window = title part, program name (e.g. 'notepad', 'Telegram') or [handle]. Returns numbered elements "
    "(#1, #2…) that you can click/type into by index. Use filter to narrow (e.g. 'Button', 'Saqlash').",
    params(["window"], window=P("string"), depth=P("integer", "Tree depth 1-12, default 6"),
           filter=P("string", "Only elements containing this text/type")),
    timeout=90,
)
async def window_controls(window: str, depth: int = 6, filter: str = "", ctx=None) -> str:  # noqa: A002
    return await _run(_sync_controls, window, depth, filter, timeout=80)


@tool(
    "click_control", "Tugmani bosish",
    "Click a button / menu item / link / checkbox / tab inside a window — by index from window_controls (best), "
    "or by exact name, automation id or control type. double=true for double click, right=true for right click.",
    params(["window"], window=P("string"), index=P("integer"), name=P("string"), auto_id=P("string"),
           control_type=P("string"), double=P("boolean"), right=P("boolean")),
    risk="ask", timeout=60,
)
async def click_control(window: str, index: int | None = None, name: str = "", auto_id: str = "",
                        control_type: str = "", double: bool = False, right: bool = False, ctx=None) -> str:
    return await _run(_sync_click, window, name, auto_id, control_type, index, double, right)


@tool(
    "type_into", "Matn yozish",
    "Type text into a window or into a specific field (by index/name from window_controls). clear=true replaces "
    "the field's content; enter=true presses Enter after typing. Works with Uzbek/Russian letters.",
    params(["window", "text"], window=P("string"), text=P("string"), index=P("integer"), name=P("string"),
           auto_id=P("string"), control_type=P("string"), clear=P("boolean"), enter=P("boolean")),
    risk="ask", timeout=120,
)
async def type_into(window: str, text: str, index: int | None = None, name: str = "", auto_id: str = "",
                    control_type: str = "", clear: bool = False, enter: bool = False, ctx=None) -> str:
    return await _run(_sync_type, window, text, name, auto_id, control_type, index, clear, enter, timeout=110)


@tool(
    "press_keys", "Klaviatura",
    "Press keyboard keys/shortcuts, separated by spaces: e.g. 'ctrl+s', 'alt+f4', 'ctrl+shift+n', 'enter', "
    "'win+r', 'ctrl+c ctrl+v', 'f5'. Optional window to focus first.",
    params(["keys"], keys=P("string"), window=P("string")),
    risk="ask", timeout=60,
)
async def press_keys(keys: str, window: str = "", ctx=None) -> str:
    return await _run(_sync_keys, keys, window)


@tool(
    "window_action", "Oyna",
    "Do something with a whole window: focus (bring to front), minimize, maximize, restore, close.",
    params(["window", "action"], window=P("string"),
           action=P("string", enum=["focus", "minimize", "maximize", "restore", "close"])),
    risk_fn=lambda a: "ask" if a.get("action") == "close" else "safe", timeout=60,
)
async def window_action(window: str, action: str, ctx=None) -> str:
    return await _run(_sync_window_action, window, action)


@tool(
    "read_window_text", "Oyna matnini o'qish",
    "Read the visible text content of a window (documents, messages, tables, fields) without a screenshot.",
    params(["window"], window=P("string"), max_chars=P("integer")),
    timeout=90,
)
async def read_window_text(window: str, max_chars: int = 8000, ctx=None) -> str:
    return await _run(_sync_read, window, max(500, min(int(max_chars or 8000), 30000)), timeout=80)


@tool(
    "mouse_click", "Sichqoncha",
    "Click at screen coordinates (last resort when an element can't be found by name). button: left/right.",
    params(["x", "y"], x=P("integer"), y=P("integer"), button=P("string", enum=["left", "right"]),
           double=P("boolean")),
    risk="ask", timeout=30,
)
async def mouse_click(x: int, y: int, button: str = "left", double: bool = False, ctx=None) -> str:
    return await _run(_sync_mouse, x, y, button or "left", double)
