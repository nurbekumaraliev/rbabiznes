"""Ichki CRM: mijoz → bitim → bosqichlar → sotuv. AI sotuvchi va moliya bo'limi shu yerda uchrashadi.

Bosqichlar: new (yangi murojaat) → talk (muloqotda) → offer (taklif berildi) → order (buyurtma) →
payment (to'lov tekshiruvda) → won (sotildi) | lost (yo'qotildi).

- Mijoz birinchi marta yozganda bitim o'zi ochiladi; sotuvchi javob berganda «muloqotda» bo'ladi.
- Buyurtma (create_lead) → «buyurtma»; mijoz to'laganini aytsa → «to'lov tekshiruvda» va moliyaga yozuv tushadi.
- Moliya (egasi) to'lovni tasdiqlasa → «sotildi».
- Jim qolgan mijozga sotuvchi o'zi qayta yozadi (follow-up) — kanal qoidalari doirasida, ko'pi bilan N marta.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import Any

from . import business
from .seller import CHANNEL_TITLES, _db, _now

log = logging.getLogger("jarvis.crm")

STAGES: list[tuple[str, str, str]] = [
    ("new", "Yangi murojaat", "Новое обращение"),
    ("talk", "Muloqotda", "В диалоге"),
    ("offer", "Taklif berildi", "Предложение сделано"),
    ("order", "Buyurtma", "Заказ"),
    ("payment", "To'lov tekshiruvda", "Оплата на проверке"),
    ("won", "Sotildi", "Продано"),
    ("lost", "Yo'qotildi", "Потеряно"),
]
STAGE_IDS = [s[0] for s in STAGES]
OPEN = ("new", "talk", "offer", "order", "payment")
ORDER = {s: i for i, s in enumerate(STAGE_IDS)}
# Mijoz yozmagan bo'lsa, shu kanallarda 24 soatdan keyin yozish MUMKIN EMAS (Meta qoidasi).
WINDOW_24H = ("instagram", "whatsapp")
NO_AUTO_FOLLOWUP = ("telegram_user", "test")  # shaxsiy akkauntdan o'zi birinchi bo'lib yozmaydi (spam xavfi)


def stage_title(stage: str) -> str:
    for sid, uz, ru in STAGES:
        if sid == stage:
            return ru if business.lang() == "ru" else uz
    return stage


def init_db() -> None:
    with _db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS deals(
            id INTEGER PRIMARY KEY, customer_id INTEGER, title TEXT, stage TEXT DEFAULT 'new',
            amount REAL, currency TEXT, products TEXT, source TEXT, campaign TEXT, agent TEXT,
            next_action TEXT, next_action_at TEXT, followups INTEGER DEFAULT 0, lost_reason TEXT,
            name TEXT, phone TEXT, address TEXT, created TEXT, updated TEXT, closed TEXT);
        CREATE INDEX IF NOT EXISTS ix_deal_c ON deals(customer_id, stage);
        CREATE TABLE IF NOT EXISTS activities(
            id INTEGER PRIMARY KEY, deal_id INTEGER, ts TEXT, kind TEXT, text TEXT, who TEXT);
        CREATE INDEX IF NOT EXISTS ix_act_d ON activities(deal_id, id);
        """)


init_db()
_broadcast = None


def attach(broadcast) -> None:
    global _broadcast
    _broadcast = broadcast


async def _emit(deal_id: int) -> None:
    if _broadcast:
        try:
            await _broadcast({"type": "crm_deal", "deal": get(deal_id)})
        except Exception:  # noqa: BLE001
            pass


def _emit_soon(deal_id: int) -> None:
    try:
        asyncio.get_running_loop().create_task(_emit(deal_id))
    except RuntimeError:
        pass


def log_activity(deal_id: int, kind: str, text: str, who: str = "tizim") -> None:
    with _db() as con:
        con.execute("INSERT INTO activities(deal_id, ts, kind, text, who) VALUES(?,?,?,?,?)",
                    (deal_id, _now(), kind, (text or "")[:2000], who))


def get(deal_id: int) -> dict[str, Any] | None:
    with _db() as con:
        row = con.execute("""SELECT d.*, c.channel, c.ext_id, c.username, COALESCE(NULLIF(d.name,''), c.name) AS who
                             FROM deals d LEFT JOIN customers c ON c.id=d.customer_id WHERE d.id=?""",
                          (deal_id,)).fetchone()
    return dict(row) if row else None


def activities(deal_id: int, limit: int = 40) -> list[dict[str, Any]]:
    with _db() as con:
        rows = con.execute("SELECT * FROM activities WHERE deal_id=? ORDER BY id DESC LIMIT ?",
                           (deal_id, limit)).fetchall()
    return [dict(r) for r in rows]


def open_deal(customer_id: int) -> dict[str, Any] | None:
    with _db() as con:
        row = con.execute(f"SELECT * FROM deals WHERE customer_id=? AND stage IN ({','.join('?' * len(OPEN))}) "
                          "ORDER BY id DESC LIMIT 1", (customer_id, *OPEN)).fetchone()
    return dict(row) if row else None


def ensure_deal(customer: dict[str, Any], source: str = "") -> dict[str, Any]:
    """Mijozning ochiq bitimi bo'lmasa — yangisini ochadi."""
    d = open_deal(customer["id"])
    if d:
        return d
    who = customer.get("name") or customer.get("username") or customer.get("ext_id") or "mijoz"
    ch = customer.get("channel") or source or ""
    with _db() as con:
        cur = con.execute(
            "INSERT INTO deals(customer_id, title, stage, source, currency, name, created, updated) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (customer["id"], f"{who} — {CHANNEL_TITLES.get(ch, ch)}", "new", ch,
             business.get("currency", default="UZS"), customer.get("name") or "", _now(), _now()))
        did = cur.lastrowid
    log_activity(did, "system", f"Murojaat keldi ({CHANNEL_TITLES.get(ch, ch)})")
    _emit_soon(did)
    return get(did) or {}


def update(deal_id: int, who: str = "tizim", **fields: Any) -> dict[str, Any] | None:
    """Bitim maydonlarini yangilaydi. Bosqich o'zgarsa — tarixga yoziladi."""
    d = get(deal_id)
    if not d:
        return None
    allowed = ("title", "stage", "amount", "currency", "products", "campaign", "agent", "next_action",
               "next_action_at", "followups", "lost_reason", "name", "phone", "address")
    sets, vals = [], []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k == "stage":
            if v not in STAGE_IDS:
                raise ValueError(f"Bunday bosqich yo'q: {v}. Mavjud: {', '.join(STAGE_IDS)}")
            if v != d["stage"]:
                log_activity(deal_id, "stage", f"{stage_title(d['stage'])} → {stage_title(v)}", who)
                if v in ("won", "lost"):
                    sets.append("closed=?")
                    vals.append(_now())
        if k == "amount":
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
        sets.append(f"{k}=?")
        vals.append(v)
    if not sets:
        return d
    sets.append("updated=?")
    vals.append(_now())
    with _db() as con:
        con.execute(f"UPDATE deals SET {', '.join(sets)} WHERE id=?", (*vals, deal_id))
    _emit_soon(deal_id)
    return get(deal_id)


def advance(customer_id: int, stage: str, who: str = "sotuvchi", **fields: Any) -> dict[str, Any] | None:
    """Mijozning ochiq bitimini kamida shu bosqichga ko'taradi (orqaga qaytarmaydi)."""
    d = open_deal(customer_id)
    if not d:
        return None
    if ORDER.get(stage, 0) > ORDER.get(d["stage"], 0):
        fields["stage"] = stage
    return update(d["id"], who=who, **fields) if fields else d


def board(stage: str = "", limit: int = 200) -> list[dict[str, Any]]:
    q = """SELECT d.*, c.channel, c.username, c.mode, COALESCE(NULLIF(d.name,''), c.name) AS who, c.unread,
                  (SELECT text FROM messages m WHERE m.customer_id=d.customer_id ORDER BY id DESC LIMIT 1) AS last_text,
                  (SELECT role FROM messages m WHERE m.customer_id=d.customer_id ORDER BY id DESC LIMIT 1) AS last_role,
                  (SELECT ts FROM messages m WHERE m.customer_id=d.customer_id ORDER BY id DESC LIMIT 1) AS last_ts
           FROM deals d LEFT JOIN customers c ON c.id=d.customer_id"""
    args: tuple[Any, ...] = ()
    if stage:
        q += " WHERE d.stage=?"
        args = (stage,)
    else:
        q += " WHERE d.stage NOT IN ('won','lost') OR d.updated >= ?"
        args = ((datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d"),)
    q += " ORDER BY d.updated DESC LIMIT ?"
    with _db() as con:
        rows = con.execute(q, (*args, limit)).fetchall()
    return [dict(r) for r in rows if (dict(r).get("channel") or "") != "test"]


def stats(days: int = 30) -> dict[str, Any]:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    with _db() as con:
        by_stage = con.execute("""SELECT d.stage, COUNT(*) n, COALESCE(SUM(d.amount),0) s FROM deals d
                                  LEFT JOIN customers c ON c.id=d.customer_id
                                  WHERE d.created>=? AND COALESCE(c.channel,'')!='test' GROUP BY d.stage""",
                               (since,)).fetchall()
        by_src = con.execute("""SELECT d.source, COUNT(*) n, SUM(CASE WHEN d.stage='won' THEN 1 ELSE 0 END) w,
                                       COALESCE(SUM(CASE WHEN d.stage='won' THEN d.amount ELSE 0 END),0) s
                                FROM deals d WHERE d.created>=? AND COALESCE(d.source,'')!='test' GROUP BY d.source""",
                             (since,)).fetchall()
    st = {r["stage"]: {"count": r["n"], "amount": r["s"]} for r in by_stage}
    total = sum(v["count"] for v in st.values())
    won = st.get("won", {}).get("count", 0)
    return {"days": days, "total": total, "won": won,
            "conversion": round(100 * won / total, 1) if total else 0.0,
            "won_amount": st.get("won", {}).get("amount", 0),
            "pipeline_amount": sum(v["amount"] for k, v in st.items() if k in OPEN),
            "stages": [{"id": sid, "title": stage_title(sid), **st.get(sid, {"count": 0, "amount": 0})}
                       for sid in STAGE_IDS],
            "sources": [{"source": CHANNEL_TITLES.get(r["source"], r["source"] or "—"), "deals": r["n"],
                         "won": r["w"], "amount": r["s"]} for r in by_src]}


# ---------------- Qayta aloqa (follow-up) ----------------
def followup_due() -> list[dict[str, Any]]:
    """Sotuvchi oxirgi bo'lib yozgan va mijoz jim qolgan ochiq bitimlar."""
    cfg = business.get("sales") or {}
    if not cfg.get("followups", True):
        return []
    from .seller import seller

    hours = float(cfg.get("followup_hours") or 20)
    mx = _max_followups()
    now = datetime.now()
    out = []
    for d in board():
        if d["stage"] not in ("talk", "offer") or (d.get("followups") or 0) >= mx:
            continue
        ch = d.get("channel") or ""
        if ch in NO_AUTO_FOLLOWUP or d.get("last_role") != "bot" or not d.get("last_ts"):
            continue
        # operatorga o'tgan, egasi o'zi yozayotgan, o'chirilgan yoki ulanmagan kanal — yozilmaydi
        if (d.get("mode") == "human" or seller.paused(d["customer_id"]) or not seller.enabled(ch)
                or ch not in seller.senders):
            continue
        try:
            last = datetime.strptime(d["last_ts"], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        age = (now - last).total_seconds() / 3600
        if age < hours:
            continue
        if ch in WINDOW_24H and _hours_since_customer(d["customer_id"]) >= 23.5:
            continue  # 24 soatlik oyna yopilgan — yozib bo'lmaydi
        if not 9 <= now.hour < 21:
            continue  # tunda bezovta qilmaymiz
        out.append(d)
    return out


def _max_followups() -> int:
    v = (business.get("sales") or {}).get("max_followups")
    try:
        return max(0, int(v)) if v is not None and v != "" else 2
    except (TypeError, ValueError):
        return 2


def _hours_since_customer(cid: int) -> float:
    with _db() as con:
        row = con.execute("SELECT ts FROM messages WHERE customer_id=? AND role='customer' ORDER BY id DESC LIMIT 1",
                          (cid,)).fetchone()
    if not row:
        return 1e9
    try:
        return (datetime.now() - datetime.strptime(row["ts"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600
    except ValueError:
        return 1e9


def stale_to_lost() -> int:
    """Hamma qayta aloqadan keyin ham 5 kun jim qolgan bitimlar — «yo'qotildi» (sabab: javob bermadi)."""
    mx = _max_followups()
    n = 0
    for d in board():
        if d["stage"] not in ("new", "talk", "offer") or not d.get("last_ts"):
            continue
        try:
            last = datetime.strptime(d["last_ts"], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        days = (datetime.now() - last).days
        tried = (d.get("followups") or 0) >= mx
        # qayta aloqa tugagan va 5 kun jim; yoki qayta yozib bo'lmagan (24 soatlik oyna yopilgan) va 14 kun jim
        if d.get("last_role") != "customer" and ((tried and days >= 5) or days >= 14):
            update(d["id"], stage="lost", lost_reason="javob bermadi")
            n += 1
    return n


async def run_followups(limit: int = 5) -> list[str]:
    """Jim qolgan mijozlarga qisqa, foydali qayta xabar yuboradi. Natijalar ro'yxatini qaytaradi."""
    from . import office
    from .seller import add_message, get_customer, history, seller

    done: list[str] = []
    for d in followup_due()[:limit]:
        customer = get_customer(d["customer_id"])
        send = seller.senders.get(customer["channel"]) if customer else None
        if not customer or not send:
            continue
        convo = "\n".join(f"{'Mijoz' if m['role'] == 'customer' else 'Sotuvchi'}: {m['text'][:300]}"
                          for m in history(customer["id"], 12))
        text = await _followup_text(convo, int(d.get("followups") or 0) + 1)
        if not text:
            continue
        async with office.work("outbound", f"Qayta aloqa: {d.get('who') or 'mijoz'}"):
            try:
                await send(customer["ext_id"], text)
            except Exception as exc:  # noqa: BLE001
                # mijoz botni bloklagan yoki kanal uzilgan: urinish hisobga olinadi — cheksiz qayta urinmaymiz
                log.warning("Follow-up yuborilmadi: %s", exc)
                update(d["id"], who="outbound", followups=int(d.get("followups") or 0) + 1)
                log_activity(d["id"], "followup", f"Qayta xabar yuborilmadi: {exc}"[:300], "outbound")
                continue
        msg = add_message(customer["id"], "bot", text)
        update(d["id"], who="outbound", followups=int(d.get("followups") or 0) + 1)
        log_activity(d["id"], "followup", text, "outbound")
        await seller._emit({"type": "seller_message", "customer": get_customer(customer["id"]), "message": msg})
        done.append(f"{d.get('who') or customer['ext_id']}: {text[:80]}")
    return done


async def _followup_text(convo: str, number: int) -> str:
    from .llm import router

    lang = "ruscha" if business.lang() == "ru" else "o'zbekcha (lotin)"
    system = (f"Sen «{business.get('name', default='kompaniya')}» sotuv menejerisan. Mijoz suhbatda jim qoldi. "
              f"Unga {number}-qayta xabar yoz: 1-2 gap, samimiy, bosimsiz, suhbatdagi aniq narsaga tayangan "
              "(u so'ragan mahsulot/savol). Yangi foyda ber yoki bitta oson savol bilan tugat. Narx/chegirma — faqat "
              "suhbatda aytilgan bo'lsa. Mijoz qaysi tilda yozgan bo'lsa o'sha tilda (bo'lmasa "
              f"{lang}). Salom-alikni takrorlama. FAQAT xabar matnini qaytar.")
    try:
        res = await router.chat([{"role": "system", "content": system}, {"role": "user", "content": convo[-3000:]}],
                                None, temperature=0.6, purpose="seller")
    except Exception as exc:  # noqa: BLE001
        log.warning("Follow-up matni yozilmadi: %s", exc)
        return ""
    return (res.text or "").strip().strip('"')[:600]


async def loop() -> None:
    """Har 20 daqiqada: qayta aloqa va eskirgan bitimlarni yopish."""
    await asyncio.sleep(120)
    while True:
        try:
            await run_followups()
            stale_to_lost()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.warning("CRM sikli xatosi", exc_info=True)
        await asyncio.sleep(20 * 60)


def text_board(stage: str = "", limit: int = 30) -> str:
    rows = board(stage)[:limit]
    if not rows:
        return "Bitimlar yo'q."
    lines = []
    for d in rows:
        amt = f" | {d['amount']:,.0f} {d.get('currency') or ''}" if d.get("amount") else ""
        lines.append(f"#{d['id']} [{stage_title(d['stage'])}] {d.get('who') or '—'} "
                     f"({CHANNEL_TITLES.get(d.get('channel') or '', d.get('channel') or '—')}){amt}"
                     + (f" | {d['products'][:60]}" if d.get("products") else "")
                     + (f" | keyingi: {d['next_action']} {d.get('next_action_at') or ''}" if d.get("next_action") else ""))
    return "\n".join(lines)


_last_tick = time.time()
