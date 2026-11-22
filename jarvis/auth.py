"""Jarvis oynasiga parol — egasidan boshqa hech kim kira olmasin (kompyuterda ham, telefondan ham).

- Parol faqat xesh ko'rinishida saqlanadi (PBKDF2-SHA256 + tuz), ochiq holda hech qayerda yo'q.
- Kirgandan keyin brauzerda 90 kunlik imzolangan cookie turadi.
- Birinchi parolni faqat shu kompyuterning o'zidan o'rnatish mumkin (internet orqali emas).
- 5 marta xato kiritilsa, o'sha manzil 10 daqiqaga bloklanadi.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from . import settings

COOKIE = "jarvis_auth"
MAX_AGE = 90 * 24 * 3600
_fails: dict[str, list[float]] = {}

# parolsiz ochiq qoladigan yo'llar: Meta webhooklari (o'z imzosi bor), YouTube ulanishi (tizim brauzerida ochiladi)
PUBLIC_PREFIXES = ("/login", "/api/login", "/hook/", "/static/jarvis.ico", "/widget", "/api/widget/",
                   "/manifest.webmanifest", "/static/icon-", "/sw.js")  # ilova o'rnatish fayllari — sirsiz


def _cfg() -> dict:
    return settings.get("security") or {}


def has_password() -> bool:
    return bool(_cfg().get("password_hash"))


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()


def set_password(password: str) -> None:
    salt = secrets.token_hex(16)
    # yangi sir — eski barcha kirishlar (boshqa qurilmalardagi cookie) bekor bo'ladi
    settings.update(["security"], {"password_hash": _hash(password, salt), "salt": salt,
                                   "secret": secrets.token_hex(32)})


def check_password(password: str) -> bool:
    c = _cfg()
    if not c.get("password_hash"):
        return False
    return hmac.compare_digest(_hash(password, c["salt"]), c["password_hash"])


def make_token() -> str:
    exp = str(int(time.time()) + MAX_AGE)
    sig = hmac.new(bytes.fromhex(_cfg()["secret"]), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def token_ok(token: str | None) -> bool:
    c = _cfg()
    if not token or not c.get("secret") or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    good = hmac.new(bytes.fromhex(c["secret"]), exp.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, good) and exp.isdigit() and int(exp) > time.time()


def is_local(host: str | None, headers) -> bool:
    """Shu kompyuterning o'zidan (tunnel orqali emas)."""
    proxied = any(h in headers for h in ("cf-connecting-ip", "x-forwarded-for", "cf-ray", "x-forwarded-proto",
                                         "x-forwarded-host", "tailscale-funnel-request", "tailscale-user-login"))
    return host in ("127.0.0.1", "::1", "localhost") and not proxied


def client_id(host: str | None, headers) -> str:
    return headers.get("cf-connecting-ip") or headers.get("x-forwarded-for") or host or "?"


def blocked(cid: str) -> bool:
    now = time.time()
    _fails[cid] = [t for t in _fails.get(cid, []) if now - t < 600]
    return len(_fails[cid]) >= 5


def note_fail(cid: str) -> None:
    _fails.setdefault(cid, []).append(time.time())


def is_public(path: str) -> bool:
    return path.startswith(PUBLIC_PREFIXES)


LOGIN_HTML = """<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>RBA Biznes — kirish</title>
<style>
:root{color-scheme:dark}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b1220;
font-family:system-ui,Segoe UI,sans-serif;color:#e2e8f0}
form{width:min(380px,92vw);box-sizing:border-box;background:#111c30;padding:28px;border-radius:16px;box-shadow:0 10px 40px #0008}
h1{margin:0 0 6px;font-size:22px}p{margin:0 0 18px;color:#94a3b8;font-size:14px}
input{width:100%;box-sizing:border-box;padding:12px;margin:0 0 10px;border-radius:10px;border:1px solid #334155;
background:#0b1220;color:#e2e8f0;font-size:16px}
button{width:100%;padding:12px;border:0;border-radius:10px;background:#e53935;color:#fff;font-size:16px;cursor:pointer}
.err{color:#f87171;font-size:14px;min-height:18px}
</style></head><body>
<form method="post" action="/api/login">
<h1>🔒 RBA Biznes</h1><p>__HINT__</p>
<input type="password" name="password" placeholder="Parol" autocomplete="current-password" autofocus required minlength="6">
__SECOND__
<div class="err">__ERR__</div><button type="submit">__BTN__</button></form></body></html>"""


def login_page(setup: bool, error: str = "") -> str:
    if setup:
        return (LOGIN_HTML.replace("__HINT__", "RBA Biznes oynasi uchun yangi parol o'ylab toping (kamida 6 belgi). "
                                               "Uni hech kimga aytmang.")
                .replace("__SECOND__", '<input type="password" name="password2" placeholder="Parolni takrorlang" '
                                       'autocomplete="new-password" required minlength="6">')
                .replace("__BTN__", "Parolni o'rnatish").replace("__ERR__", error))
    return (LOGIN_HTML.replace("__HINT__", "Kirish uchun parolni kiriting.").replace("__SECOND__", "")
            .replace("__BTN__", "Kirish").replace("__ERR__", error))
