"""RBA Biznes paneli uchun API: Tanishuv (biznes profili), CRM, Moliya, Marketing va sayt chati (vidjet)."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from . import business, config, crm, finance, growth, settings
from .seller import add_message, get_customer, history, seller, upsert_customer

log = logging.getLogger("jarvis.api_biznes")
router = APIRouter()
_bg: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    t = asyncio.get_running_loop().create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


# ---------------- Biznes profili / Tanishuv ----------------
def _state() -> dict[str, Any]:
    from . import office

    p = business.load()
    return {"profile": p, "missing": business.missing(p), "catalog": business.catalog(),
            "agents": [{"id": a.id, "name": a.name, "role": a.role, "team": office.TEAM_TITLES[a.team]}
                       for a in office.AGENTS.values()],
            "sellers": business.seller_count(p), "kb_chars": len(business.knowledge_base()),
            "media": [f.name for f in _media_files()], "platforms": growth.connected_platforms()}


def _media_files() -> list[Path]:
    from .tools.marketing import own_media

    return own_media(60)


@router.get("/api/business")
async def business_get() -> dict[str, Any]:
    from .llm import router as llm

    out = _state()
    out["llm_ready"] = bool(await llm.providers())
    return out


class BizSave(BaseModel):
    values: dict[str, Any] = {}
    finish: bool = False


async def _after_onboarding() -> None:
    """Tanishuv tugagach: marketing tayyorgarligi, birinchi kontent reja va Direktorning ilk rejasi (fon ishida)."""
    from . import org
    from .integrations import telegram as tg

    try:
        await business.enrich()
        business.apply()
        made = []
        try:
            if not [i for i in growth.items() if i.get("status") == "plan"]:
                made = await growth.make_plan(7)
        except Exception as exc:  # noqa: BLE001 — AI hali ulanmagan bo'lishi mumkin; avtopilot keyin o'zi tuzadi
            log.info("Kontent reja hozir tuzilmadi: %s", exc)
        p = business.load()
        plan_line = (f"• 7 kunlik kontent reja: {len(made)} ta post\n" if made
                     else "• Kontent reja: AI ulangach avtomatik tuziladi\n")
        await org.add_report("direktor", "ega", "Tizim ishga tushdi",
                             f"«{p.get('name')}» uchun RBA Biznes sozlandi.\n"
                             f"• Agentlar: {len(business.roster(p))} ta, sotuv menejerlari: {business.seller_count(p)} ta\n"
                             f"• Bilim bazasi: {len(business.knowledge_base())} belgi\n" + plan_line
                             + ("• Yetishmaydi: " + ", ".join(business.missing(p)) if business.missing(p) else
                                "• Asosiy ma'lumotlar to'liq"), kind="final")
        await tg.notify_owner(f"✅ RBA Biznes «{p.get('name')}» uchun ishga tushdi: {len(business.roster(p))} ta agent"
                              + (f", {len(made)} ta postli kontent reja tayyor." if made else "."))
    except Exception:  # noqa: BLE001
        log.warning("Tanishuvdan keyingi tayyorgarlik xatosi", exc_info=True)


@router.post("/api/business/save")
async def business_save(req: BizSave) -> dict[str, Any]:
    values = dict(req.values)
    was = bool(business.get("onboarded"))
    if req.finish:
        values["onboarded"] = True
    business.save(values)
    res = business.apply()
    if req.finish and not was:
        _spawn(_after_onboarding())
    return {"ok": True, **res, **_state()}


class BizImport(BaseModel):
    text: str = ""
    url: str = ""


@router.post("/api/business/import")
async def business_import(req: BizImport) -> dict[str, Any]:
    """Matn yoki sayt/Instagram havolasidan ma'lumot ajratadi (AI). Faqat bo'sh maydonlar to'ldiriladi."""
    from . import tools

    text = req.text.strip()
    if req.url.strip():
        url = req.url.strip()
        if not re.match(r"^https?://", url):
            url = "https://" + url
        got, err = await tools.run_tool("fetch_url", {"url": url}, tools.ToolContext())
        if err:
            got = ""   # xato matni bilim bazasiga tushib qolmasin
        if len(got) < 80:
            got2, err2 = await tools.run_tool("browse_page", {"url": url}, tools.ToolContext())
            got = got2 if not err2 and len(got2) > len(got) else got
        if len(got) < 80:
            raise HTTPException(400, "Sahifani o'qib bo'lmadi. Matnni nusxalab, «Matn» maydoniga qo'ying.")
        text = (text + "\n\n" + got).strip()
    if len(text) < 20:
        raise HTTPException(400, "Matn juda qisqa.")
    data = await business.extract(text)
    if not data:
        raise HTTPException(502, "AI ma'lumotni ajrata olmadi. AI kaliti ulanganini tekshiring (Integratsiyalar).")
    business.save({"extra": (business.get("extra", default="") + "\n\n" + text)[-30000:]})
    business.merge_extracted(data)
    business.apply()
    return {"ok": True, "found": {"products": len(data.get("products") or []), "faq": len(data.get("faq") or [])},
            **_state()}


DOC_EXT = {".pdf", ".docx", ".xlsx", ".xls", ".pptx", ".txt", ".csv", ".md"}
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov"}


@router.post("/api/business/upload")
async def business_upload(file: UploadFile = File(...)) -> dict[str, Any]:  # noqa: B008
    """Narxlar ro'yxati (PDF/Word/Excel/matn) → ma'lumot ajratiladi; rasm/video → reklama uchun mediaga."""
    from . import tools
    from .tools.marketing import MEDIA_DIR

    name = re.sub(r"[^\w.\- ]", "_", Path(file.filename or "fayl").name)[:120]
    ext = Path(name).suffix.lower()
    raw = await file.read()
    if len(raw) > 200 * 1024 * 1024:
        raise HTTPException(400, "Fayl 200 MB dan katta.")
    if ext in MEDIA_EXT:
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        (MEDIA_DIR / name).write_bytes(raw)
        return {"ok": True, "kind": "media", "message": f"«{name}» reklama videolari uchun saqlandi.", **_state()}
    if ext not in DOC_EXT:
        raise HTTPException(400, "Fayl turi qo'llanmaydi. Hujjat: PDF, Word, Excel, matn. Media: jpg, png, mp4.")
    business.FILES.mkdir(parents=True, exist_ok=True)
    path = business.FILES / name
    path.write_bytes(raw)
    if ext in (".txt", ".csv", ".md"):
        text = raw.decode("utf-8", "replace")
    else:
        text, err = await tools.run_tool("read_document", {"path": str(path)}, tools.ToolContext())
        if err:
            raise HTTPException(400, f"Faylni o'qib bo'lmadi: {text[:200]}")
    data = await business.extract(text)
    business.save({"extra": (business.get("extra", default="") + f"\n\n[{name}]\n" + text)[-30000:]})
    if data:
        business.merge_extracted(data)
    business.apply()
    return {"ok": True, "kind": "doc",
            "message": (f"«{name}» o'qildi: {len((data or {}).get('products') or [])} ta mahsulot topildi." if data else
                        f"«{name}» bilim bazasiga qo'shildi (AI ulanmagani uchun maydonlar avtomatik to'lmadi)."),
            **_state()}


# ---------------- CRM ----------------
@router.get("/api/crm")
async def crm_get(days: int = 30) -> dict[str, Any]:
    return {"stages": [{"id": s[0], "title": crm.stage_title(s[0])} for s in crm.STAGES], "deals": crm.board(),
            "stats": crm.stats(days)}


@router.get("/api/crm/deal/{deal_id}")
async def crm_deal(deal_id: int) -> dict[str, Any]:
    d = crm.get(deal_id)
    if not d:
        raise HTTPException(404, "Bitim topilmadi")
    return {"deal": d, "activities": crm.activities(deal_id, 60),
            "messages": history(d["customer_id"], 40) if d.get("customer_id") else []}


class DealMove(BaseModel):
    id: int
    stage: str | None = None
    amount: float | None = None
    note: str = ""
    lost_reason: str | None = None
    next_action: str | None = None
    next_action_at: str | None = None


@router.post("/api/crm/update")
async def crm_update(req: DealMove) -> dict[str, Any]:
    """Egasi panelda bitimni o'zgartiradi. «Sotildi»ga o'tkazsa — tasdiqlangan tushum ham yoziladi."""
    d = crm.get(req.id)
    if not d:
        raise HTTPException(404, "Bitim topilmadi")
    try:
        if req.note.strip():
            crm.log_activity(req.id, "note", req.note.strip(), "ega")
        if req.stage == "won":
            amount = req.amount if req.amount is not None else d.get("amount")
            if not amount:
                raise HTTPException(400, "«Sotildi» uchun summa kerak.")
            entry = finance.add("income", amount, category="Sotuv", deal_id=req.id, customer_id=d.get("customer_id"),
                                status="review", source="owner", ext_id=f"deal:{req.id}")
            finance.decide(entry["id"], True, who="ega")
        else:
            crm.update(req.id, who="ega", stage=req.stage, amount=req.amount, lost_reason=req.lost_reason,
                       next_action=req.next_action, next_action_at=req.next_action_at)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "deal": crm.get(req.id)}


# ---------------- Moliya ----------------
@router.get("/api/finance")
async def finance_get(days: int = 30) -> dict[str, Any]:
    return {"summary": finance.summary(days), "today": finance.summary(1),
            "review": finance.entries(status="review", days=120), "pending": finance.entries(status="pending", days=120),
            "recent": finance.entries(days=days, limit=80), "kinds": finance.KIND_TITLES,
            "statuses": finance.STATUS_TITLES, "settings": business.get("finance")}


class FinDecide(BaseModel):
    id: int
    approve: bool
    note: str = ""


@router.post("/api/finance/decide")
async def finance_decide(req: FinDecide) -> dict[str, Any]:
    e = finance.decide(req.id, req.approve, who="ega", note=req.note)
    if not e:
        raise HTTPException(404, "Yozuv topilmadi")
    return {"ok": True, "entry": e}


class FinAdd(BaseModel):
    kind: str
    amount: float
    category: str = ""
    note: str = ""


@router.post("/api/finance/add")
async def finance_add(req: FinAdd) -> dict[str, Any]:
    try:
        e = finance.add(req.kind, req.amount, category=req.category, note=req.note, source="owner", status="approved")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "entry": e}


@router.post("/api/finance/review")
async def finance_review() -> dict[str, Any]:
    await finance.sync_ad_spend()
    r = finance.review()
    return {"ok": True, "auto": len(r["auto_approved"]), "flagged": len(r["flagged"]), "waiting": len(r["waiting_owner"])}


# ---------------- Marketing ----------------
@router.get("/api/marketing")
async def marketing_get() -> dict[str, Any]:
    from .integrations import meta_ads, tiktok_api

    ads = business.get("ads") or {}
    out: dict[str, Any] = {"queue": growth.items()[-40:][::-1], "platforms": growth.connected_platforms(),
                           "content": business.get("content"), "ads": ads, "campaigns": meta_ads.registry()[::-1][:30],
                           "meta_connected": meta_ads.connected(), "tiktok_ads_connected": tiktok_api.ads_connected(),
                           "media": [f.name for f in _media_files()], "busy": growth._busy.locked()}
    if meta_ads.connected():
        try:
            out["spend_today"] = await asyncio.wait_for(meta_ads.spend_today(), timeout=20)
            out["insights"] = await asyncio.wait_for(meta_ads.insights("last_7d"), timeout=25)
        except Exception as exc:  # noqa: BLE001
            out["ads_error"] = str(exc)[:300]
    return out


class MkAction(BaseModel):
    id: str = ""
    days: int = 7
    campaign_id: str = ""


@router.post("/api/marketing/{action}")
async def marketing_action(action: str, req: MkAction) -> dict[str, Any]:
    """Egasi paneldan: reja tuzish, postni yasash, joylash (bu — egasining «ha»si), bekor qilish, reklamani yoqish/to'xtatish."""
    from .integrations import meta_ads

    try:
        if action == "plan":
            made = await growth.make_plan(max(1, min(30, req.days)))
            return {"ok": True, "message": f"{len(made)} ta post rejaga qo'shildi."}
        if action == "produce":
            if growth._busy.locked():
                return {"ok": False, "message": "Hozir boshqa video yasalmoqda — tugashini kuting."}

            async def job() -> None:
                async with growth._busy:
                    await growth.produce(req.id)
            _spawn(job())
            return {"ok": True, "message": "Video yasalmoqda (bir necha daqiqa). Sahifani keyinroq yangilang."}
        if action == "publish":
            it = await growth.publish(req.id)
            return {"ok": it.get("status") == "published", "message": it.get("result") or it.get("status")}
        if action == "skip":
            growth.update(req.id, status="skipped", result="egasi bekor qildi")
            return {"ok": True, "message": "Bekor qilindi."}
        if action == "ad_pause":
            from .tools.marketing import pause_campaign

            return {"ok": True, "message": await pause_campaign(req.campaign_id)}
        if action == "ad_resume":   # egasi o'zi bosdi — bu uning roziligi; baribir kunlik chegaradan oshmaydi
            from .tools.marketing import resume_campaign

            return {"ok": True, "message": await resume_campaign(req.campaign_id)}
        if action == "ad_pause_all":
            n = await meta_ads.pause_all()
            for x in meta_ads.registry():
                meta_ads.mark(x["campaign_id"], "PAUSED")
            return {"ok": True, "message": f"{n} ta kampaniya to'xtatildi."}
    except Exception as exc:  # noqa: BLE001 — AI ulanmagan, tarmoq xatosi va h.k.: egaga tushunarli matn
        return {"ok": False, "message": str(exc)[:400] or type(exc).__name__}
    raise HTTPException(404, "Noma'lum amal")


# ---------------- Sayt chati (vidjet) — ochiq, token bilan ----------------
_hits: dict[str, list[float]] = {}
_sends: list[float] = []          # hamma tashrif buyuruvchilar bo'yicha yuborilgan xabarlar (umumiy chegara)
SEND_PER_VISITOR = 8              # bitta tashrif buyuruvchi: daqiqasiga
SEND_GLOBAL = 60                  # hamma birga: daqiqasiga (AI limitini va egasining Telegramini himoya qiladi)


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "?"
    # «forwarded» sarlavhalariga faqat so'rov shu kompyuterdagi tunneldan kelganda ishonamiz —
    # aks holda har kim soxta manzil yozib, chegarani chetlab o'tardi
    if peer in ("127.0.0.1", "::1", "localhost"):
        fwd = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if fwd:
            return fwd[:60]
    return peer


def _limit(key: str, per_minute: int) -> None:
    now = time.time()
    hits = [t for t in _hits.get(key, []) if now - t < 60]
    if len(hits) >= per_minute:
        raise HTTPException(429, "Juda ko'p so'rov")
    hits.append(now)
    _hits[key] = hits
    if len(_hits) > 5000:   # faqat eskirganlarini tozalaymiz (hammasini emas)
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            _hits.pop(k, None)


def _widget_ok(token: str, request: Request, sending: bool = False) -> None:
    w = settings.get("integrations", "widget") or {}
    if not w.get("enabled") or not token or token != w.get("token"):
        raise HTTPException(403, "Vidjet o'chirilgan")
    ip = _client_ip(request)
    _limit("ip:" + ip, 60)
    if sending:
        _limit("send:" + ip, SEND_PER_VISITOR * 2)
        now = time.time()
        _sends[:] = [t for t in _sends if now - t < 60]
        if len(_sends) >= SEND_GLOBAL:
            raise HTTPException(429, "Hozir so'rovlar juda ko'p — bir daqiqadan keyin qayta urinib ko'ring")
        _sends.append(now)


def _vid(vid: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,40}", vid or ""):
        raise HTTPException(400, "vid noto'g'ri")
    return vid


class WidgetMsg(BaseModel):
    token: str
    vid: str
    text: str
    name: str = ""


@router.post("/api/widget/send")
async def widget_send(req: WidgetMsg, request: Request) -> dict[str, Any]:
    _widget_ok(req.token, request, sending=True)
    text = req.text.strip()[:1500]
    if not text:
        raise HTTPException(400, "Bo'sh xabar")
    vid = _vid(req.vid)
    _limit("vid:" + vid, SEND_PER_VISITOR)
    await seller.incoming("web", vid, text, name=req.name.strip()[:60])
    return {"ok": True}


@router.get("/api/widget/poll")
async def widget_poll(token: str, vid: str, request: Request, after: int = 0) -> dict[str, Any]:
    _widget_ok(token, request)
    from .seller import _db

    with _db() as con:   # faqat o'qiymiz: hali yozmagan tashrif buyuruvchi uchun bazada yozuv ochilmaydi
        row = con.execute("SELECT id FROM customers WHERE channel='web' AND ext_id=?", (_vid(vid),)).fetchone()
    if not row:
        return {"messages": []}
    msgs = [{"id": m["id"], "role": "you" if m["role"] == "customer" else "us", "text": m["text"]}
            for m in history(row["id"], 60) if m["id"] > after]
    return {"messages": msgs}


_WIDGET_JS = r"""(function(){var s=document.currentScript,t=s.getAttribute('data-token'),h=new URL(s.src).origin;
if(!t||document.getElementById('rba-chat'))return;var c=s.getAttribute('data-color')||'__COLOR__';
var b=document.createElement('button');b.id='rba-chat';b.setAttribute('aria-label','Chat');b.textContent='💬';
b.style.cssText='position:fixed;right:20px;bottom:20px;width:60px;height:60px;border-radius:50%;border:0;background:'+c+';color:#fff;font-size:26px;cursor:pointer;z-index:2147483646;box-shadow:0 6px 24px rgba(0,0,0,.25)';
var f=document.createElement('iframe');f.title='Chat';f.src=h+'/widget?token='+encodeURIComponent(t);
f.style.cssText='position:fixed;right:20px;bottom:92px;width:360px;max-width:calc(100vw - 24px);height:520px;max-height:calc(100vh - 110px);border:0;border-radius:16px;z-index:2147483647;display:none;box-shadow:0 12px 40px rgba(0,0,0,.3);background:#fff';
b.onclick=function(){f.style.display=f.style.display==='none'?'block':'none'};
document.body.appendChild(f);document.body.appendChild(b);})();"""

_WIDGET_HTML = r"""<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Chat</title><style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,Segoe UI,sans-serif;display:flex;flex-direction:column;height:100vh;background:#f6f7f9;color:#111}
header{background:__COLOR__;color:#fff;padding:14px 16px;font-weight:600}
#m{flex:1;overflow:auto;padding:12px;display:flex;flex-direction:column;gap:8px}
.b{max-width:82%;padding:9px 12px;border-radius:14px;font-size:14.5px;line-height:1.4;white-space:pre-wrap;word-wrap:break-word}
.us{background:#fff;align-self:flex-start;border:1px solid #e5e7eb}.you{background:__COLOR__;color:#fff;align-self:flex-end}
form{display:flex;gap:8px;padding:10px;background:#fff;border-top:1px solid #e5e7eb}
input{flex:1;padding:10px 12px;border:1px solid #d1d5db;border-radius:10px;font-size:15px}
button{background:__COLOR__;color:#fff;border:0;border-radius:10px;padding:0 16px;font-size:15px;cursor:pointer}
</style></head><body><header>__NAME__</header><div id="m"></div>
<form id="f"><input id="t" autocomplete="off" placeholder="Xabar yozing…" maxlength="1500"><button>➤</button></form>
<script>
const T=new URLSearchParams(location.search).get('token');let vid=null;
try{vid=localStorage.getItem('rba_vid')}catch(e){}
if(!vid){vid=(crypto.randomUUID?crypto.randomUUID():String(Date.now())+Math.random().toString(36).slice(2)).replace(/[^A-Za-z0-9_-]/g,'').slice(0,36);try{localStorage.setItem('rba_vid',vid)}catch(e){}}
const M=document.getElementById('m');let after=0,seen=new Set();
function add(role,text,id){if(id&&seen.has(id))return;if(id)seen.add(id);const d=document.createElement('div');d.className='b '+role;d.textContent=text;M.appendChild(d);M.scrollTop=M.scrollHeight}
add('us',__GREETING__);
async function poll(){try{const r=await fetch('/api/widget/poll?token='+encodeURIComponent(T)+'&vid='+vid+'&after='+after);
 if(r.ok){const d=await r.json();for(const m of d.messages){add(m.role,m.text,m.id);after=Math.max(after,m.id)}}}catch(e){}
 setTimeout(poll,document.hidden?8000:2500)}
poll();
document.getElementById('f').onsubmit=async e=>{e.preventDefault();const i=document.getElementById('t');const text=i.value.trim();if(!text)return;i.value='';
 try{const r=await fetch('/api/widget/send',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:T,vid:vid,text:text})});
  if(!r.ok)add('us','Xabar yuborilmadi. Birozdan keyin qayta urinib ko\'ring.')}catch(e){add('us','Aloqa yo\'q.')}};
</script></body></html>"""


def _color() -> str:
    c = str((settings.get("integrations", "widget") or {}).get("color") or "#2563eb").strip()
    return c if re.fullmatch(r"#[0-9a-fA-F]{3,8}", c) else "#2563eb"


@router.get("/widget.js")
async def widget_js() -> Response:
    return Response(_WIDGET_JS.replace("__COLOR__", _color()), media_type="text/javascript",
                    headers={"Cache-Control": "public, max-age=300", "Access-Control-Allow-Origin": "*"})


@router.get("/widget")
async def widget_page(token: str = "") -> HTMLResponse:
    import html
    import json

    w = settings.get("integrations", "widget") or {}
    if not w.get("enabled") or token != w.get("token"):
        return HTMLResponse("Chat hozir ishlamayapti.", status_code=403)
    greeting = w.get("greeting") or ("Здравствуйте! Чем могу помочь?" if business.lang() == "ru"
                                     else "Assalomu alaykum! Savolingiz bo'lsa yozing.")
    page = (_WIDGET_HTML.replace("__COLOR__", _color())
            .replace("__NAME__", html.escape(business.get("name", default="") or "Chat"))
            .replace("__GREETING__", json.dumps(greeting, ensure_ascii=False).replace("</", "<\\/")))
    return HTMLResponse(page, headers={"Content-Security-Policy": "frame-ancestors *"})


_ = (config, add_message, get_customer)
