"""Jarvis veb-serveri: chat, AI sotuvchi, dashbord, integratsiyalar, webhooklar, ovoz, eslatmalar."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import time
import webbrowser
from datetime import datetime
from typing import Any

import edge_tts
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, channels, config, dashboard, office, org, settings
from .agent import FreeBrain
from .integrations import cards, connected_map, gsheets, meta, seller_card, tests
from .integrations import telegram as tg
from .integrations import youtube
from . import api_biznes, business, crm, finance, growth
from .llm import router
from .seller import conversations, get_customer, history, mark_read, seller, set_mode, stats
from .speech import for_speech
from .store import reminders

log = logging.getLogger("jarvis.server")
sockets: set[WebSocket] = set()


async def broadcast(message: dict[str, Any]) -> None:
    dead = []
    for ws in list(sockets):
        try:
            await asyncio.wait_for(ws.send_json(message), timeout=5)
        except Exception:  # noqa: BLE001
            dead.append(ws)
    for ws in dead:
        sockets.discard(ws)


free_brain = FreeBrain(broadcast)
office.attach(broadcast, free_brain)
org.attach(broadcast)
_claude_brain = None


def claude_brain():
    global _claude_brain
    if _claude_brain is None:
        from .brain import Brain

        _claude_brain = Brain(broadcast)
        asyncio.get_running_loop().create_task(_claude_brain.run())
    return _claude_brain


def brain():
    if settings.get("engine") == "claude" and config.has_credentials():
        return claude_brain()
    return free_brain


seller.broadcast = broadcast


async def owner_command(text: str, reply) -> None:
    b = free_brain
    if b.busy:
        await reply("Hozir boshqa vazifa bajaryapman, tugagach yozing.")
        return
    await broadcast({"type": "user_echo", "text": f"📱 {text}"})
    await b.inbox.put({"type": "user", "text": text, "reply": reply})


channels.set_owner_handler(owner_command)


async def reminder_loop() -> None:
    while True:
        await asyncio.sleep(10)
        owner = tg.can_notify()
        if not sockets and not owner:
            continue  # hech kim eshitmaydi — ochilganda aytiladi
        for item in reminders.pop_due(datetime.now()):
            if sockets:
                await broadcast({"type": "reminder", "text": item["matn"], "time": item["vaqt"]})
            if owner:
                await tg.notify_owner(f"⏰ Eslatma: {item['matn']}")


# ---------------- Tunnel (cloudflared) ----------------
_tunnel: subprocess.Popen | None = None


async def start_tunnel() -> str:
    global _tunnel
    exe = shutil.which("cloudflared") or next(
        (p for p in (r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
                     r"C:\Program Files\cloudflared\cloudflared.exe") if os.path.exists(p)), None)
    if not exe:
        raise HTTPException(400, "cloudflared o'rnatilmagan. PowerShell: winget install Cloudflare.cloudflared")
    if _tunnel and _tunnel.poll() is None:
        _tunnel.terminate()
    _tunnel = subprocess.Popen(  # noqa: S603
        [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{config.PORT}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    loop = asyncio.get_running_loop()
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        line = await loop.run_in_executor(None, _tunnel.stdout.readline)  # type: ignore[union-attr]
        if not line:
            break
        m = re.search(rb"https://[a-z0-9-]+\.trycloudflare\.com", line)
        if m:
            url = m.group(0).decode()
            settings.update(["integrations", "tunnel"], {"public_url": url})
            loop.run_in_executor(None, _drain_tunnel)
            return url
    raise HTTPException(500, "Tunnel manzili olinmadi. Internetni tekshiring.")


def _drain_tunnel() -> None:
    while _tunnel and _tunnel.poll() is None and _tunnel.stdout:
        if not _tunnel.stdout.readline():
            break


# ---------------- Ilova ----------------
def open_window() -> None:
    url = f"http://{config.HOST}:{config.PORT}/"
    edge = shutil.which("msedge") or next(
        (p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                     r"C:\Program Files\Microsoft\Edge\Application\msedge.exe") if os.path.exists(p)), None)
    try:
        if edge:
            subprocess.Popen([edge, f"--app={url}", "--window-size=1200,880"])  # noqa: S603
            return
    except OSError:
        pass
    webbrowser.open(url)


async def _code_watch() -> None:
    """Jarvis kodi o'zgarsa va video ishi ketmayotgan bo'lsa — 3-kod bilan chiqadi; kuzatuvchi (__main__)
    Jarvisni yangi kod bilan o'zi qayta ishga tushiradi. Foydalanuvchi oynani yopib-ochishi shart emas."""
    import os
    from pathlib import Path

    root = Path(__file__).parent

    def snap() -> dict[str, float]:
        return {str(p): p.stat().st_mtime for p in root.rglob("*.py")}

    base = snap()
    while True:
        await asyncio.sleep(60)
        try:
            if snap() == base:
                continue
        except OSError:
            continue
        await asyncio.sleep(20)  # bir nechta fayl ketma-ket yozilishini kutamiz
        if growth._busy.locked():
            continue  # video yasalayotgan payt — tugashini kutamiz
        with contextlib.suppress(Exception):  # qo'riqchi: yangi kodda ulanmay qolgan nom bormi
            from . import selfcheck

            now = snap()
            changed = [Path(p) for p, m in now.items() if base.get(p) != m]
            found = selfcheck.check(changed)
            if found:
                log.error("Kod qo'riqchisi xato topdi: %s", "; ".join(found))
                await tg.notify_owner("⚠️ Jarvis kodida xato topildi (yangi o'zgarishdan keyin):\n"
                                      + "\n".join(found[:10]))
        print("\n  Jarvis kodi yangilandi — yangi kod bilan qayta ishga tushmoqda…\n")
        os._exit(3)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    import os

    business.boot()               # saqlangan biznes profili bo'yicha agentlar tarkibi
    crm.attach(broadcast)
    finance.attach(broadcast)
    tasks = [asyncio.create_task(free_brain.run(), name="brain"),
             asyncio.create_task(reminder_loop(), name="reminders"),
             asyncio.create_task(org.autonomy_loop(), name="office_autonomy"),
             asyncio.create_task(crm.loop(), name="crm"),            # jim qolgan mijozlarga qayta aloqa
             asyncio.create_task(finance.loop(), name="finance"),    # nazoratchi: to'lovlar va reklama xarajati
             asyncio.create_task(growth.loop(), name="growth")]      # kontent avtopiloti va reklama qo'riqchisi
    if os.environ.get("JARVIS_CHILD") == "1":
        tasks.append(asyncio.create_task(_code_watch(), name="code_watch"))
    tasks += channels.start_background()
    if config.OPEN_WINDOW and not os.environ.get("JARVIS_RESTARTED"):
        asyncio.get_running_loop().call_later(1.0, open_window)
    print(f"\n  RBA Biznes tayyor:  http://{config.HOST}:{config.PORT}/\n")
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        from . import usage

        usage.flush()
        if _tunnel and _tunnel.poll() is None:
            _tunnel.terminate()


app = FastAPI(lifespan=lifespan, title="RBA Biznes")
app.include_router(api_biznes.router)


@app.middleware("http")
async def _fresh_static(request: Request, call_next):
    """Oyna (WebView) eski app.js/views.js ni keshdan olmasin — har safar tekshirsin (o'zgarmagan bo'lsa 304, tez)."""
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response

@app.middleware("http")
async def _password_gate(request: Request, call_next):
    """Parol: egasidan boshqa hech kim Jarvis oynasiga kira olmaydi (kompyuterda ham, telefondan ham)."""
    path = request.url.path
    host = request.client.host if request.client else None
    if (auth.is_public(path) or auth.token_ok(request.cookies.get(auth.COOKIE))
            or (path in ("/api/youtube/login", "/api/youtube/callback") and auth.is_local(host, request.headers))):
        return await call_next(request)
    if path.startswith(("/api/", "/workspace/")):
        return JSONResponse({"detail": "Parol kerak"}, status_code=401)
    return RedirectResponse("/login", status_code=303)


@app.get("/manifest.webmanifest")
async def pwa_manifest() -> FileResponse:
    return FileResponse(config.STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
async def pwa_worker() -> FileResponse:
    return FileResponse(config.STATIC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/login")
async def login_form(request: Request) -> HTMLResponse:
    if not auth.has_password():
        if not auth.is_local(request.client.host if request.client else None, request.headers):
            return HTMLResponse("RBA Biznes paroli hali o'rnatilmagan. Uni faqat kompyuterning o'zida o'rnatish mumkin.",
                                status_code=403)
        return HTMLResponse(auth.login_page(setup=True))
    return HTMLResponse(auth.login_page(setup=False))


@app.post("/api/login")
async def login_submit(request: Request) -> Response:
    from urllib.parse import parse_qs

    form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
    host = request.client.host if request.client else None
    cid = auth.client_id(host, request.headers)
    pw = form.get("password", "")
    if not auth.has_password():
        if not auth.is_local(host, request.headers):
            raise HTTPException(403, "Parolni faqat shu kompyuterda o'rnatish mumkin")
        if len(pw) < 6:
            return HTMLResponse(auth.login_page(True, "Parol kamida 6 belgi bo'lsin."))
        if pw != form.get("password2", ""):
            return HTMLResponse(auth.login_page(True, "Ikkala parol bir xil emas."))
        auth.set_password(pw)
    else:
        if auth.blocked(cid):
            return HTMLResponse(auth.login_page(False, "Ko'p xato urinish. 10 daqiqadan keyin qayta urining."),
                                status_code=429)
        if not auth.check_password(pw):
            auth.note_fail(cid)
            await asyncio.sleep(1.0)
            return HTMLResponse(auth.login_page(False, "Parol noto'g'ri."), status_code=401)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(auth.COOKIE, auth.make_token(), max_age=auth.MAX_AGE, httponly=True, samesite="lax")
    return resp


app.mount("/static", StaticFiles(directory=config.STATIC), name="static")
app.mount("/workspace", StaticFiles(directory=config.WORKSPACE), name="workspace")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(config.STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/dashboard")
async def dashboard_page() -> FileResponse:
    return FileResponse(config.STATIC / "index.html", headers={"Cache-Control": "no-store"})


# ---------------- Ovoz ----------------
@app.get("/api/voices")
async def voices() -> dict[str, Any]:
    return {"voices": config.VOICES, "default": config.DEFAULT_VOICE}


class SpeakRequest(BaseModel):
    text: str
    voice: str | None = None


def clean_for_speech(text: str, limit: int = 1200) -> str:
    text = re.sub(r"```.*?```", " Kod faylda. ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " havola ", text)
    text = re.sub(r"[A-Za-z]:\\[^\s,;)]+", " fayl ", text)
    text = re.sub(r"^\s*\|.*\|\s*$", " ", text, flags=re.M)
    text = re.sub(r"[#*_>~|]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        text = cut[: max(cut.rfind(". "), limit // 2) + 1]
    return text


@app.post("/api/tts")
async def tts(req: SpeakRequest) -> Response:
    voice = req.voice if req.voice in config.VOICES else config.DEFAULT_VOICE
    text = for_speech(req.text)
    if not text:
        raise HTTPException(status_code=400, detail="bo'sh matn")
    audio = bytearray()
    for attempt in range(2):  # edge-tts ba'zan bir lahza javob bermaydi — yana bir urinamiz
        audio = bytearray()
        try:
            async for chunk in edge_tts.Communicate(text, voice, receive_timeout=30).stream():
                if chunk.get("type") == "audio":
                    audio.extend(chunk["data"])
            if audio:
                break
        except Exception as exc:  # noqa: BLE001
            log.warning("TTS xatosi (%d-urinish): %s", attempt + 1, exc)
            if attempt:
                raise HTTPException(status_code=502, detail="ovoz xizmati ishlamadi (internetni tekshiring)") from exc
    if not audio:
        raise HTTPException(status_code=502, detail="ovoz xizmati bo'sh javob qaytardi")
    return Response(bytes(audio), media_type="audio/mpeg")


# ---------------- Sozlamalar va integratsiyalar ----------------
def _section_values(section: list[str]) -> dict[str, Any]:
    node = settings.get(*section) or {}
    return settings.masked(node) if isinstance(node, dict) else {}


@app.get("/api/integrations")
async def integrations_state() -> dict[str, Any]:
    conn = connected_map()
    items = []
    for card in cards() + [seller_card()]:
        card = dict(card)
        card["values"] = _section_values(card["section"])
        card["connected"] = conn.get(card["id"], False)
        items.append(card)
    return {"cards": items, "engine": settings.get("engine"), "claude_key": config.has_credentials(),
            "llm": await router.status(), "telegram_poller": {"username": channels.poller.username,
                                                              "error": channels.poller.last_error}}


class SaveRequest(BaseModel):
    section: list[str]
    values: dict[str, Any]


ALLOWED_SECTIONS = {("llm", p) for p in ("gemini", "groq", "cloudflare", "nvidia", "mistral", "openrouter", "ollama")} | {
    ("seller",)} | {
    ("integrations", k) for k in ("telegram", "telegram_user", "whatsapp", "instagram", "bitrix24",
                                  "google_sheets", "notion", "pexels", "tunnel", "ovozxona", "youtube", "telegram_caller",
                                  "facebook", "meta_ads", "tiktok", "tiktok_ads", "widget")}


@app.post("/api/integrations/save")
async def save_integration(req: SaveRequest) -> dict[str, Any]:
    if tuple(req.section) not in ALLOWED_SECTIONS:
        raise HTTPException(400, "Noma'lum bo'lim")
    values = {k: v for k, v in req.values.items() if not k.startswith("_") and k not in ("verify_token", "token")}
    if tuple(req.section) == ("seller",) and "reply_delay_seconds" in values:
        try:
            values["reply_delay_seconds"] = max(0, min(float(values["reply_delay_seconds"] or 0), 30))
        except (TypeError, ValueError):
            values["reply_delay_seconds"] = 2
    settings.update(req.section, values)
    if req.section == ["integrations", "google_sheets"]:
        gsheets.reset()
    await broadcast(free_brain.status())
    return {"ok": True}


@app.post("/api/integrations/test/{name}")
async def test_integration(name: str) -> dict[str, Any]:
    fn = tests().get(name)
    if not fn:
        raise HTTPException(404, "Bu integratsiyani tekshirib bo'lmaydi")
    try:
        msg = await asyncio.wait_for(fn(), timeout=100)
        return {"ok": True, "message": msg}
    except asyncio.TimeoutError:
        return {"ok": False, "message": "Javob kelmadi (100 soniya). Internetni tekshiring yoki birozdan keyin qayta urinib ko'ring."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)[:500] or type(exc).__name__}


@app.post("/api/integrations/google-key")
async def upload_google_key(file: UploadFile = File(...)) -> dict[str, Any]:  # noqa: B008
    raw = await file.read()
    try:
        data = json.loads(raw)
        assert data.get("type") == "service_account" and data.get("client_email")
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Bu service account JSON fayli emas.") from None
    gsheets.KEY_FILE.write_bytes(raw)
    settings.update(["integrations", "google_sheets"], {"service_account_file": ""})
    gsheets.reset()
    return {"ok": True, "email": data["client_email"]}


@app.post("/api/engine")
async def set_engine(payload: dict[str, Any]) -> dict[str, Any]:
    engine = "claude" if payload.get("engine") == "claude" else "free"
    settings.set_top("engine", engine)
    await broadcast(brain().status())
    return {"ok": True, "engine": engine}


@app.post("/api/tunnel/start")
async def tunnel_start() -> dict[str, Any]:
    url = await start_tunnel()
    return {"ok": True, "url": url}


class ActionRequest(BaseModel):
    values: dict[str, Any] = {}


@app.post("/api/integrations/action/{action}")
async def integration_action(action: str, req: ActionRequest) -> dict[str, Any]:
    """Bir martalik amallar (kod yuborish, kirish...). Kod va parol hech qayerga saqlanmaydi."""
    from .integrations.telegram_user import TgUserError, account

    try:
        if action == "tguser_send_code":
            msg = await asyncio.wait_for(account.send_code(), timeout=60)
        elif action == "tguser_sign_in":
            msg = await asyncio.wait_for(account.sign_in(str(req.values.get("login_code", "")),
                                                          str(req.values.get("login_password", ""))), timeout=60)
        elif action == "tguser_logout":
            msg = await asyncio.wait_for(account.logout(), timeout=30)
        elif action.startswith("caller_"):
            from .integrations.tg_caller import CallerError, caller

            try:
                if action == "caller_send_code":
                    msg = await asyncio.wait_for(caller.send_code(), timeout=60)
                elif action == "caller_sign_in":
                    msg = await asyncio.wait_for(caller.sign_in(str(req.values.get("login_code", "")),
                                                                str(req.values.get("login_password", ""))), timeout=60)
                elif action == "caller_test":
                    msg = await asyncio.wait_for(caller.call_report(
                        "Bu sinov qo'ng'irog'i. RBA Biznes ishlayapti, hammasi joyida."), timeout=240)
                else:
                    msg = await asyncio.wait_for(caller.logout(), timeout=30)
            except CallerError as exc:
                raise HTTPException(400, str(exc)) from None
        elif action == "tunnel_start":
            msg = "Ommaviy manzil: " + await start_tunnel()
        elif action == "youtube_login":
            youtube.login_url("http://127.0.0.1/")  # Client ID kiritilganini tekshiradi
            webbrowser.open(f"http://127.0.0.1:{config.PORT}/api/youtube/login")
            msg = ("Brauzerda Google oynasi ochildi: kanalingizni tanlang va ruxsat bering. "
                   "Boshqa kanalni tanlasangiz — eskisi o'chmaydi, yangisi qo'shiladi. "
                   "Keyin shu sahifaga qaytib «Tekshirish» ni bosing.")
        elif action == "youtube_logout":
            msg = youtube.logout()  # kanal aytilmadi → hammasi uziladi
        else:
            raise HTTPException(404, "Noma'lum amal")
    except HTTPException:
        raise
    except (TgUserError, youtube.YouTubeError, asyncio.TimeoutError) as exc:
        return {"ok": False, "message": str(exc) or "Javob kelmadi, qayta urinib ko'ring."}
    except Exception as exc:  # noqa: BLE001
        log.warning("Amal xatosi %s: %s", action, exc)
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}"[:400]}
    return {"ok": True, "message": msg}


# ---------------- YouTube kirish (OAuth) ----------------
def _yt_page(title: str, text: str) -> HTMLResponse:
    import html as _html

    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>Jarvis — YouTube</title>"
                        f"<body style='font-family:sans-serif;background:#0b1220;color:#e6edf6;padding:48px'>"
                        f"<h2>{_html.escape(title)}</h2><p>{_html.escape(text)}</p></body>")


@app.get("/api/youtube/login", response_model=None)
async def youtube_login(request: Request) -> Response:
    redirect = f"http://127.0.0.1:{request.url.port or config.PORT}/api/youtube/callback"
    try:
        return RedirectResponse(youtube.login_url(redirect))
    except youtube.YouTubeError as exc:
        return _yt_page("YouTube ulanmadi", str(exc))


@app.get("/api/youtube/callback", response_model=None)
async def youtube_callback(code: str = "", state: str = "", error: str = "") -> Response:
    if error or not code:
        return _yt_page("YouTube ulanmadi", f"Google ruxsat bermadi ({error or 'kod yo‘q'}). Qayta urinib ko‘ring.")
    try:
        title = await youtube.finish_login(code, state)
    except Exception as exc:  # noqa: BLE001
        return _yt_page("YouTube ulanmadi", str(exc))
    await broadcast(free_brain.status())
    others = [c["title"] for c in youtube.channels()]
    extra = f" Ulangan kanallar: {', '.join(others)}." if len(others) > 1 else ""
    return _yt_page("✓ YouTube ulandi", f"Kanal: {title}.{extra} Bu oynani yopib, Jarvisga qayting.")


# ---------------- Dashbord ----------------
_dash_cache: dict[tuple[int, str], tuple[float, dict[str, Any]]] = {}
_dash_jobs: dict[tuple[int, str], asyncio.Task] = {}
DASH_FRESH = 300  # 5 daqiqa


async def _dash_refresh(key: tuple[int, str]) -> dict[str, Any]:
    days, category = key
    data = await asyncio.wait_for(dashboard.compute(days, None if category == "all" else category), timeout=240)
    data["connected"] = True
    _dash_cache[key] = (time.monotonic(), data)
    return data


def _dash_job(key: tuple[int, str]) -> asyncio.Task:
    job = _dash_jobs.get(key)
    if job is None or job.done():
        job = asyncio.create_task(_dash_refresh(key))
        _dash_jobs[key] = job
    return job


@app.get("/api/office")
async def office_state() -> JSONResponse:
    return JSONResponse(office.snapshot())


@app.get("/api/office/reports")
async def office_reports(limit: int = 60) -> JSONResponse:
    return JSONResponse({"reports": org.reports(max(1, min(limit, 300)))})


@app.post("/api/office/settings")
async def office_settings(request: Request) -> JSONResponse:
    body = await request.json()
    allowed = {"autonomy", "morning", "evening", "max_tasks", "telegram_report"}
    vals = {k: v for k, v in (body or {}).items() if k in allowed}
    if "max_tasks" in vals:
        vals["max_tasks"] = max(1, min(5, int(vals["max_tasks"])))
    for k in ("morning", "evening"):
        if k in vals and not re.fullmatch(r"\d{1,2}:\d{2}", str(vals[k])):
            raise HTTPException(400, "Vaqt HH:MM ko'rinishida bo'lsin")
    settings.update(["office"], vals)
    return JSONResponse({"cfg": org.cfg()})


@app.post("/api/office/run/{what}")
async def office_run(what: str) -> JSONResponse:
    if what not in ("morning", "evening", "council"):
        raise HTTPException(404)
    return JSONResponse({"started": org.run_now(what)})


@app.get("/api/usage")
async def usage_data(days: int = 7) -> dict[str, Any]:
    from . import usage

    return usage.summary(days)


@app.get("/api/dashboard")
async def dashboard_data(days: int = 30, demo: int = 0, refresh: int = 0, category: str = "all") -> JSONResponse:
    days = max(1, min(days, 365))
    from .integrations import bitrix24

    seller_stats = await asyncio.to_thread(stats, days)
    if demo or not bitrix24.connected():
        data = dashboard.demo(days)
        data["connected"] = bitrix24.connected()
    else:
        key = (days, category or "all")
        hit = _dash_cache.get(key)
        age = time.monotonic() - hit[0] if hit else None
        if hit and not refresh and age < DASH_FRESH:
            data = hit[1]
        elif hit and not refresh:
            _dash_job(key)  # eskirgan — fonda yangilaymiz, hozircha eskisini ko'rsatamiz
            data = dict(hit[1])
            data["refreshing"] = True
        else:
            try:
                data = await asyncio.shield(_dash_job(key))
            except Exception as exc:  # noqa: BLE001
                msg = str(exc) or "Bitrix24 javob bermadi (vaqt tugadi)."
                if hit:
                    data = dict(hit[1])
                    data["warning"] = msg
                else:
                    return JSONResponse({"error": msg, "seller": seller_stats}, status_code=200)
    data = dict(data)
    data["seller"] = seller_stats
    return JSONResponse(data)


# ---------------- AI sotuvchi ----------------
@app.get("/api/seller/conversations")
async def seller_conversations() -> dict[str, Any]:
    return {"items": await asyncio.to_thread(conversations), "enabled": {
        ch: bool(settings.get("integrations", ch, "seller_enabled"))
        for ch in ("telegram", "telegram_user", "whatsapp", "instagram")}}


@app.get("/api/seller/messages/{cid}")
async def seller_messages(cid: int) -> dict[str, Any]:
    await asyncio.to_thread(mark_read, cid)
    return {"customer": get_customer(cid), "messages": await asyncio.to_thread(history, cid, 200)}


class ReplyRequest(BaseModel):
    customer_id: int
    text: str


@app.post("/api/seller/reply")
async def seller_reply(req: ReplyRequest) -> dict[str, Any]:
    try:
        await seller.owner_reply(req.customer_id, req.text.strip())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


class ModeRequest(BaseModel):
    customer_id: int
    mode: str


@app.post("/api/seller/mode")
async def seller_mode(req: ModeRequest) -> dict[str, Any]:
    set_mode(req.customer_id, "human" if req.mode == "human" else "bot")
    await broadcast({"type": "seller_message", "customer": get_customer(req.customer_id), "message": None})
    return {"ok": True}


class TestMessage(BaseModel):
    text: str
    reset: bool = False


@app.post("/api/seller/test")
async def seller_test(req: TestMessage) -> dict[str, Any]:
    """Sotuvchini o'zingiz mijoz sifatida sinab ko'rish."""
    if req.reset:
        from .seller import _db

        with _db() as con:
            con.execute("DELETE FROM messages WHERE customer_id IN (SELECT id FROM customers WHERE channel='test')")
            con.execute("UPDATE customers SET mode='bot' WHERE channel='test'")
        return {"ok": True}
    await seller.incoming("test", "sinov", req.text.strip(), name="Sinov mijoz")
    return {"ok": True}


# ---------------- Meta webhooklari ----------------
@app.get("/hook/{name}")
async def hook_verify(name: str, request: Request) -> PlainTextResponse:
    if name not in ("whatsapp", "instagram"):
        raise HTTPException(404)
    challenge = meta.verify(name, dict(request.query_params))
    if challenge is None:
        raise HTTPException(403, "verify token mos emas")
    return PlainTextResponse(challenge)


@app.post("/hook/{name}")
async def hook_receive(name: str, request: Request, background: BackgroundTasks) -> dict[str, Any]:
    if name not in ("whatsapp", "instagram"):
        raise HTTPException(404)
    body = await request.body()
    if not meta.signature_ok(name, body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(401, "imzo noto'g'ri")
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "JSON emas") from None
    handler = channels.whatsapp_payload if name == "whatsapp" else channels.instagram_payload
    background.add_task(_safe, handler, payload)  # Meta'ga darhol 200 qaytaramiz
    return {"ok": True}


async def _safe(fn, payload) -> None:
    try:
        await fn(payload)
    except Exception:  # noqa: BLE001
        log.exception("Webhookni qayta ishlashda xato")


# ---------------- WebSocket (chat) ----------------
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    if not auth.token_ok(ws.cookies.get(auth.COOKIE)):  # parolsiz chat/buyruq yo'q
        await ws.close(code=4401)
        return
    await ws.accept()
    sockets.add(ws)
    await ws.send_json(brain().status())
    try:
        while True:
            msg = await ws.receive_json()
            kind = msg.get("type")
            if kind == "ping":  # telefon ilovasi ulanish tirikligini tekshiradi
                await ws.send_json({"type": "pong"})
                continue
            b = brain()
            if kind == "user":
                text = str(msg.get("text", "")).strip()
                if not text:
                    continue
                if b.busy:
                    await ws.send_json({"type": "notice", "text": "Hozir band. Tugashini kuting yoki To'xtatish ni bosing."})
                    continue
                await broadcast({"type": "user_echo", "text": text})
                await b.inbox.put({"type": "user", "text": text})
            elif kind == "interrupt":
                await b.interrupt()
            elif kind == "permission":
                b.answer_permission(str(msg.get("id")), str(msg.get("decision", "deny")))
            elif kind == "set_auto":
                await b.set_auto(bool(msg.get("value")))
            elif kind == "new_session":
                if b.busy:
                    await b.interrupt()
                await b.inbox.put({"type": "new_session"})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.debug("ws xato", exc_info=True)
    finally:
        sockets.discard(ws)
