"""Moliya bo'limi: har bir sotuv va xarajat tekshiruvdan o'tadi, tasdiqlanadi va rahbarga hisobot beriladi.

Daftar (ledger) yozuvi holatlari:
  pending  — kutilmoqda (buyurtma bor, pul hali tushmagan)
  review   — tekshiruvda (mijoz to'ladim dedi / shubhali yozuv) → egasi tasdiqlaydi
  approved — tasdiqlangan (faqat shu hisobotga «tushum» bo'lib kiradi)
  rejected — rad etilgan

Nazoratchi (qoidalar, AI emas — xato qilmasligi uchun):
  • takror to'lov  • summa kelishilgandan farq qiladi  • chegirma ruxsat etilgandan katta
  • juda katta summa  • reklama xarajati kunlik byudjetdan oshgan
Pul tushganini tizim o'zi «taxmin» qilmaydi: sozlamada «to'lovni egasi tasdiqlaydi» yoqilgan bo'lsa (standart),
har bir tushum egasining tasdig'ini kutadi.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from . import business
from .seller import _db, _now

log = logging.getLogger("jarvis.finance")
KINDS = ("income", "expense", "ad_spend", "refund")
KIND_TITLES = {"income": "Tushum", "expense": "Xarajat", "ad_spend": "Reklama xarajati", "refund": "Qaytarilgan pul"}
STATUS_TITLES = {"pending": "Kutilmoqda", "review": "Tekshiruvda", "approved": "Tasdiqlangan", "rejected": "Rad etilgan"}


def init_db() -> None:
    with _db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS ledger(
            id INTEGER PRIMARY KEY, ts TEXT, day TEXT, kind TEXT, amount REAL, currency TEXT, category TEXT,
            deal_id INTEGER, customer_id INTEGER, method TEXT, note TEXT, status TEXT DEFAULT 'pending',
            flags TEXT DEFAULT '', source TEXT, checked_by TEXT, checked_ts TEXT, ext_id TEXT UNIQUE);
        CREATE INDEX IF NOT EXISTS ix_led_day ON ledger(day, kind, status);
        """)


init_db()
_broadcast = None


def attach(broadcast) -> None:
    global _broadcast
    _broadcast = broadcast


def _emit_soon() -> None:
    if not _broadcast:
        return
    try:
        asyncio.get_running_loop().create_task(_broadcast({"type": "finance_changed"}))
    except RuntimeError:
        pass


def currency() -> str:
    return business.get("currency", default="UZS") or "UZS"


def get(entry_id: int) -> dict[str, Any] | None:
    with _db() as con:
        row = con.execute("SELECT * FROM ledger WHERE id=?", (entry_id,)).fetchone()
    return dict(row) if row else None


def add(kind: str, amount: float, *, category: str = "", deal_id: int | None = None, customer_id: int | None = None,
        method: str = "", note: str = "", status: str = "pending", source: str = "manual", cur: str = "",
        ext_id: str | None = None, day: str = "") -> dict[str, Any]:
    """Daftarga yozuv qo'shadi. ext_id berilsa — takror yozilmaydi (yangilanadi)."""
    if kind not in KINDS:
        raise ValueError(f"Yozuv turi noto'g'ri: {kind}. Mavjud: {', '.join(KINDS)}")
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError) as exc:
        raise ValueError("Summa son bo'lishi kerak") from exc
    if amount <= 0:
        raise ValueError("Summa musbat bo'lishi kerak")
    day = day or datetime.now().strftime("%Y-%m-%d")
    with _db() as con:
        if ext_id:
            row = con.execute("SELECT id FROM ledger WHERE ext_id=?", (ext_id,)).fetchone()
            if row:
                # reklama xarajati kun davomida o'sadi: summa o'zgarsa, yozuv yana nazoratga qaytadi
                # (aks holda ertalab kichik summa bilan tasdiqlanib, byudjetdan oshgani ko'rinmay qolardi)
                con.execute("UPDATE ledger SET status=CASE WHEN kind='ad_spend' AND amount!=? THEN 'review' ELSE status END, "
                            "amount=?, note=?, ts=? WHERE id=?", (amount, amount, note, _now(), row["id"]))
                eid = row["id"]
            else:
                eid = con.execute(
                    "INSERT INTO ledger(ts, day, kind, amount, currency, category, deal_id, customer_id, method, note, "
                    "status, source, ext_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (_now(), day, kind, amount, cur or currency(), category, deal_id, customer_id, method, note,
                     status, source, ext_id)).lastrowid
        else:
            eid = con.execute(
                "INSERT INTO ledger(ts, day, kind, amount, currency, category, deal_id, customer_id, method, note, "
                "status, source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (_now(), day, kind, amount, cur or currency(), category, deal_id, customer_id, method, note,
                 status, source)).lastrowid
    _emit_soon()
    return get(eid) or {}


def entries(status: str = "", kind: str = "", days: int = 30, limit: int = 200) -> list[dict[str, Any]]:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    q = """SELECT l.*, d.title AS deal_title, d.amount AS deal_amount, d.products AS deal_products
           FROM ledger l LEFT JOIN deals d ON d.id=l.deal_id WHERE l.day>=?"""
    args: list[Any] = [since]
    if status:
        q += " AND l.status=?"
        args.append(status)
    if kind:
        q += " AND l.kind=?"
        args.append(kind)
    q += " ORDER BY l.id DESC LIMIT ?"
    with _db() as con:
        rows = con.execute(q, (*args, limit)).fetchall()
    return [dict(r) for r in rows]


# ---------------- Nazorat ----------------
def check(entry: dict[str, Any]) -> list[str]:
    """Yozuvdagi shubhali joylar ro'yxati (bo'sh — hammasi joyida)."""
    flags: list[str] = []
    cfg = business.get("finance") or {}
    amount = float(entry.get("amount") or 0)
    if entry.get("kind") == "income":
        if entry.get("deal_id"):
            with _db() as con:
                dup = con.execute("SELECT COUNT(*) FROM ledger WHERE deal_id=? AND kind='income' AND status='approved' "
                                  "AND id!=?", (entry["deal_id"], entry["id"])).fetchone()[0]
                deal = con.execute("SELECT amount FROM deals WHERE id=?", (entry["deal_id"],)).fetchone()
            if dup:
                flags.append("bu bitim bo'yicha tasdiqlangan to'lov allaqachon bor (takror bo'lishi mumkin)")
            agreed = float(deal["amount"] or 0) if deal else 0
            if agreed:
                diff = (agreed - amount) / agreed * 100
                mx = float(cfg.get("max_discount_percent") or 0)
                if diff > max(mx, 1):
                    flags.append(f"summa kelishilganidan {diff:.0f}% kam ({agreed:,.0f} o'rniga {amount:,.0f}); "
                                 f"ruxsat etilgan chegirma {mx:.0f}%")
                elif diff < -1:
                    flags.append(f"summa kelishilganidan ko'p ({agreed:,.0f} o'rniga {amount:,.0f})")
            else:
                flags.append("bitimda kelishilgan summa ko'rsatilmagan")
        else:
            flags.append("bitimga bog'lanmagan tushum")
        big = float(cfg.get("big_amount") or 0)
        if big and amount >= big:
            flags.append(f"katta summa ({amount:,.0f} ≥ {big:,.0f})")
    elif entry.get("kind") == "ad_spend":
        ads = business.get("ads") or {}
        cap = float(ads.get("daily_budget") or 0)
        if cap and (entry.get("currency") or "") == (ads.get("currency") or "USD") and amount > cap * 1.15:
            flags.append(f"reklama xarajati kunlik byudjetdan oshgan ({amount:,.2f} > {cap:,.2f})")
    return flags


def decide(entry_id: int, approve: bool, who: str = "ega", note: str = "") -> dict[str, Any] | None:
    """Yozuvni tasdiqlaydi yoki rad etadi. Tushum tasdiqlansa — bitim «sotildi» bo'ladi."""
    from . import crm

    e = get(entry_id)
    if not e:
        return None
    if e["status"] not in ("pending", "review"):
        return e   # allaqachon hal qilingan yozuv qayta o'zgartirilmaydi
    status = "approved" if approve else "rejected"
    today = datetime.now().strftime("%Y-%m-%d")
    with _db() as con:
        # tushum tasdiqlangan KUNI hisobga kiradi (buyurtma ochilgan kuni emas) — kunlik hisobot to'g'ri bo'lishi uchun
        con.execute("UPDATE ledger SET status=?, checked_by=?, checked_ts=?, note=TRIM(COALESCE(note,'') || ?), "
                    "day=CASE WHEN ?=1 AND kind='income' THEN ? ELSE day END WHERE id=?",
                    (status, who, _now(), f" | {note}" if note else "", 1 if approve else 0, today, entry_id))
    if e.get("deal_id") and e["kind"] == "income":
        deal = crm.get(e["deal_id"]) or {}
        if approve:
            crm.update(e["deal_id"], who=who, stage="won", amount=e["amount"])
            crm.log_activity(e["deal_id"], "payment", f"To'lov tasdiqlandi: {e['amount']:,.0f} {e['currency']}", who)
        else:
            if deal.get("stage") == "payment":   # yopilgan bitimni qayta ochib yubormaymiz
                crm.update(e["deal_id"], who=who, stage="order")
            crm.log_activity(e["deal_id"], "payment", f"To'lov rad etildi: {note or 'sabab ko`rsatilmagan'}", who)
    _emit_soon()
    return get(entry_id)


def review() -> dict[str, Any]:
    """Nazoratchi: kutilayotgan yozuvlarni tekshiradi. Toza va tasdiq talab qilmaydiganini o'zi tasdiqlaydi."""
    owner_confirms = bool((business.get("finance") or {}).get("owner_confirms_payment", True))
    auto, flagged, waiting = [], [], []
    for e in entries(status="review", days=90) + entries(status="pending", days=90):
        flags = check(e)
        with _db() as con:
            con.execute("UPDATE ledger SET flags=? WHERE id=?", ("; ".join(flags), e["id"]))
        if e["kind"] == "income":
            if e["status"] == "pending":
                continue  # pul hali tushmagan — kutamiz
            if flags or owner_confirms:
                (flagged if flags else waiting).append({**e, "flags": "; ".join(flags)})
            else:
                decide(e["id"], True, who="nazoratchi")
                auto.append(e)
        elif not flags:
            decide(e["id"], True, who="nazoratchi")
            auto.append(e)
        else:
            flagged.append({**e, "flags": "; ".join(flags)})
    _emit_soon()
    return {"auto_approved": auto, "flagged": flagged, "waiting_owner": waiting}


# ---------------- Hisobot ----------------
def summary(days: int = 30) -> dict[str, Any]:
    from . import crm

    since = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    with _db() as con:
        rows = con.execute("SELECT kind, status, currency, COUNT(*) n, COALESCE(SUM(amount),0) s FROM ledger "
                           "WHERE day>=? GROUP BY kind, status, currency", (since,)).fetchall()
        daily = con.execute("""SELECT day,
                                      SUM(CASE WHEN kind='income' AND status='approved' THEN amount ELSE 0 END) income,
                                      SUM(CASE WHEN kind IN ('expense','refund') AND status='approved' THEN amount ELSE 0 END) expense
                               FROM ledger WHERE day>=? AND currency=? GROUP BY day ORDER BY day""",
                            (since, currency())).fetchall()
    cur = currency()
    ad_cur = (business.get("ads") or {}).get("currency") or "USD"

    def total(kind: str, status: str, c: str) -> float:
        return sum(r["s"] for r in rows if r["kind"] == kind and r["status"] == status and r["currency"] == c)

    def count(kind: str, status: str) -> int:
        return sum(r["n"] for r in rows if r["kind"] == kind and r["status"] == status)

    income = total("income", "approved", cur)
    expense = total("expense", "approved", cur) + total("refund", "approved", cur)
    ad_spend = total("ad_spend", "approved", ad_cur) + total("ad_spend", "review", ad_cur)
    st = crm.stats(days)
    won = st["won"]
    return {"days": days, "currency": cur, "ad_currency": ad_cur,
            "income": income, "income_count": count("income", "approved"),
            "awaiting": total("income", "review", cur), "awaiting_count": count("income", "review"),
            "expected": total("income", "pending", cur), "expected_count": count("income", "pending"),
            "expense": expense, "ad_spend": ad_spend,
            "ad_spend_same_currency": ad_cur == cur,
            "profit": income - expense - (ad_spend if ad_cur == cur else 0),
            "deals_total": st["total"], "deals_won": won, "conversion": st["conversion"],
            "cost_per_sale": round(ad_spend / won, 2) if won and ad_spend else None,
            "avg_check": round(income / count("income", "approved"), 2) if count("income", "approved") else None,
            "daily": [{"day": r["day"], "income": r["income"], "expense": r["expense"]} for r in daily],
            "review_count": count("income", "review") + count("ad_spend", "review") + count("expense", "review")}


def report_text(days: int = 1) -> str:
    """Rahbarga qisqa moliyaviy hisobot (faqat tasdiqlangan raqamlar alohida, kutilayotgani alohida)."""
    s = summary(days)
    cur = s["currency"]
    period = "Bugun" if days == 1 else f"Oxirgi {days} kun"
    lines = [f"💰 Moliya — {period}",
             f"✅ Tasdiqlangan tushum: {s['income']:,.0f} {cur} ({s['income_count']} ta to'lov)"]
    if s["awaiting_count"]:
        lines.append(f"🕒 Tasdig'ingizni kutmoqda: {s['awaiting']:,.0f} {cur} ({s['awaiting_count']} ta)")
    if s["expected_count"]:
        lines.append(f"📦 Buyurtma bor, to'lov kutilmoqda: {s['expected']:,.0f} {cur} ({s['expected_count']} ta)")
    if s["expense"]:
        lines.append(f"➖ Xarajatlar: {s['expense']:,.0f} {cur}")
    if s["ad_spend"]:
        lines.append(f"📣 Reklama: {s['ad_spend']:,.2f} {s['ad_currency']}"
                     + (f" | 1 ta sotuv narxi: {s['cost_per_sale']:,.2f} {s['ad_currency']}" if s["cost_per_sale"] else ""))
    if s["ad_spend_same_currency"] or not s["ad_spend"]:
        lines.append(f"📈 Sof natija: {s['profit']:,.0f} {cur}")
    lines.append(f"🤝 Bitimlar: {s['deals_total']} ta, sotildi {s['deals_won']} ta (konversiya {s['conversion']}%)")
    flagged = [e for e in entries(status="review", days=90) if e.get("flags")]
    if flagged:
        lines.append("⚠️ Shubhali yozuvlar:")
        lines += [f"  #{e['id']} {e['amount']:,.0f} {e['currency']} — {e['flags']}" for e in flagged[:6]]
    return "\n".join(lines)


async def sync_ad_spend() -> str:
    """Reklama kabinetlaridan kechagi va bugungi xarajatni daftarga yozadi (takrorlanmaydi)."""
    out = []
    try:
        from .integrations import meta_ads

        if meta_ads.connected():
            for row in await meta_ads.daily_spend(days=3):
                add("ad_spend", row["spend"], category="Meta (Instagram/Facebook)", status="review", source="ads",
                    cur=row["currency"], ext_id=f"meta:{row['day']}", day=row["day"],
                    note=f"{row.get('impressions', 0)} ko'rsatish, {row.get('clicks', 0)} bosish") if row["spend"] > 0 else None
            out.append("Meta")
    except Exception as exc:  # noqa: BLE001
        log.warning("Meta reklama xarajati olinmadi: %s", exc)
    try:
        from .integrations import tiktok_api

        if tiktok_api.ads_connected():
            for row in await tiktok_api.daily_spend(days=3):
                add("ad_spend", row["spend"], category="TikTok", status="review", source="ads", cur=row["currency"],
                    ext_id=f"tiktok:{row['day']}", day=row["day"]) if row["spend"] > 0 else None
            out.append("TikTok")
    except Exception as exc:  # noqa: BLE001
        log.warning("TikTok reklama xarajati olinmadi: %s", exc)
    return ", ".join(out) or "reklama kabineti ulanmagan"


async def loop() -> None:
    """Har soatda: reklama xarajatini yangilash va nazorat. Shubhali yozuv chiqsa — egaga xabar."""
    from .integrations import telegram as tg

    await asyncio.sleep(180)
    told: set[int] = set()
    while True:
        try:
            await sync_ad_spend()
            res = review()
            fresh = [e for e in res["flagged"] + res["waiting_owner"] if e["id"] not in told]
            if fresh:
                told.update(e["id"] for e in fresh)
                lines = ["🧾 Moliya nazoratchisi: tasdig'ingiz kerak"]
                for e in fresh[:8]:
                    lines.append(f"#{e['id']} {KIND_TITLES.get(e['kind'], e['kind'])}: {e['amount']:,.0f} {e['currency']}"
                                 + (f" — {e.get('deal_title')}" if e.get("deal_title") else "")
                                 + (f"\n   ⚠️ {e['flags']}" if e.get("flags") else ""))
                lines.append("Tasdiqlash: RBA Biznes → «Moliya» bo'limi (yoki menga yozing: «#raqam to'lovni tasdiqla»).")
                await tg.notify_owner("\n".join(lines))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.warning("Moliya sikli xatosi", exc_info=True)
        await asyncio.sleep(3600)
