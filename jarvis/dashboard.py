"""Sotuv dashbordi: Bitrix24 bitimlari + AI sotuvchi statistikasi."""
from __future__ import annotations

import random
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

from .integrations import bitrix24


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


SELECT = ["ID", "TITLE", "STAGE_ID", "STAGE_SEMANTIC_ID", "OPPORTUNITY", "CURRENCY_ID", "ASSIGNED_BY_ID",
          "DATE_CREATE", "DATE_MODIFY", "SOURCE_ID", "CATEGORY_ID"]


async def compute(days: int = 30, category: str | None = None) -> dict[str, Any]:
    """Katta portallar uchun: sonlar Bitrix24 dan (aniq), ro'yxatlar batch bilan (2500 yozuv/so'rov)."""
    since_dt = datetime.now() - timedelta(days=days)
    since = since_dt.strftime("%Y-%m-%dT00:00:00")
    base: dict[str, Any] = {} if category in (None, "", "all") else {"CATEGORY_ID": category}
    stages = await bitrix24.deal_stages()
    users = await bitrix24.users()
    cats = await bitrix24.categories()
    try:
        sources = await bitrix24.sources()
    except bitrix24.BitrixError:
        sources = {}

    counts = await bitrix24.count_many("crm.deal.list", {
        "new": {**base, ">=DATE_CREATE": since},
        "won": {**base, "STAGE_SEMANTIC_ID": "S", ">=DATE_MODIFY": since},
        "lost": {**base, "STAGE_SEMANTIC_ID": "F", ">=DATE_MODIFY": since},
        "open": {**base, "STAGE_SEMANTIC_ID": "P"},
    })
    created, _ = await bitrix24.fetch_all("crm.deal.list", {
        "filter": {**base, ">=DATE_CREATE": since}, "select": SELECT, "order": {"ID": "DESC"}}, cap=30000)
    closed, _ = await bitrix24.fetch_all("crm.deal.list", {
        "filter": {**base, "@STAGE_SEMANTIC_ID": ["S", "F"], ">=DATE_MODIFY": since},
        "select": SELECT, "order": {"ID": "DESC"}}, cap=30000)
    won = [d for d in closed if d.get("STAGE_SEMANTIC_ID") == "S"]
    lost = [d for d in closed if d.get("STAGE_SEMANTIC_ID") == "F"]
    currency = Counter(d.get("CURRENCY_ID") or "UZS" for d in created + won).most_common(1)
    currency = currency[0][0] if currency else "UZS"
    won_sum = sum(_num(d.get("OPPORTUNITY")) for d in won)

    # Voronka: har bir ochiq bosqichdagi bitimlar soni
    open_stages = {sid: st for sid, st in stages.items() if st["semantic"] == "P"
                   and (not base or st.get("category") == str(category))}
    stage_counts = await bitrix24.count_many("crm.deal.list", {
        sid: {**base, "STAGE_ID": sid} for sid in open_stages}) if open_stages else {}
    funnel = []
    for sid, n in stage_counts.items():
        if not n:
            continue
        st = open_stages[sid]
        name = st["name"] if base else f"{cats.get(st.get('category', '0'), '')} · {st['name']}".strip(" ·")
        funnel.append({"stage": name, "sort": st["sort"], "count": n, "sum": None, "category": st.get("category")})
    funnel.sort(key=(lambda r: r["sort"]) if base else (lambda r: -r["count"]))
    funnel = funnel[:20]

    # Menejerlar
    mgr: dict[str, dict[str, Any]] = defaultdict(lambda: {"new": 0, "won": 0, "won_sum": 0.0, "lost": 0, "open": 0})
    for d in created:
        mgr[str(d.get("ASSIGNED_BY_ID"))]["new"] += 1
    for d in won:
        m = mgr[str(d.get("ASSIGNED_BY_ID"))]
        m["won"] += 1
        m["won_sum"] += _num(d.get("OPPORTUNITY"))
    for d in lost:
        mgr[str(d.get("ASSIGNED_BY_ID"))]["lost"] += 1
    top_ids = sorted(mgr, key=lambda u: -(mgr[u]["new"] + mgr[u]["won"] * 10))[:60]
    open_by_mgr = await bitrix24.count_many("crm.deal.list", {
        f"u{uid}": {**base, "ASSIGNED_BY_ID": uid, "STAGE_SEMANTIC_ID": "P"} for uid in top_ids if uid not in ("None", "")})
    managers = []
    for uid in top_ids:
        m = mgr[uid]
        m["open"] = open_by_mgr.get(f"u{uid}", 0)
        closed_n = m["won"] + m["lost"]
        managers.append({"name": users.get(uid, f"#{uid}"), **m,
                         "conversion": round(100 * m["won"] / closed_n, 1) if closed_n else None})
    managers.sort(key=lambda r: (-r["won_sum"], -r["won"], -r["new"]))

    # Manbalar
    src = Counter(d.get("SOURCE_ID") or "—" for d in created)
    src_won = Counter(d.get("SOURCE_ID") or "—" for d in won)
    source_rows = [{"source": sources.get(k, k if k != "—" else "Ko'rsatilmagan"), "new": v, "won": src_won.get(k, 0)}
                   for k, v in src.most_common(12)]

    # Kunlik
    daily: dict[str, dict[str, float]] = {}
    for i in range(days):
        daily[(since_dt + timedelta(days=i + 1)).strftime("%Y-%m-%d")] = {"new": 0, "won": 0, "won_sum": 0.0}
    for d in created:
        key = (_dt(d.get("DATE_CREATE")) or since_dt).strftime("%Y-%m-%d")
        if key in daily:
            daily[key]["new"] += 1
    for d in won:
        key = (_dt(d.get("DATE_MODIFY")) or since_dt).strftime("%Y-%m-%d")
        if key in daily:
            daily[key]["won"] += 1
            daily[key]["won_sum"] += _num(d.get("OPPORTUNITY"))

    top = await bitrix24.call("crm.deal.list", {"filter": {**base, "STAGE_SEMANTIC_ID": "P"},
                                                "order": {"OPPORTUNITY": "DESC"}, "select": SELECT, "start": -1})
    top_open = [{"title": d.get("TITLE"), "sum": _num(d.get("OPPORTUNITY")),
                 "stage": stages.get(d.get("STAGE_ID"), {}).get("name", d.get("STAGE_ID")),
                 "manager": users.get(str(d.get("ASSIGNED_BY_ID")), ""), "id": d.get("ID")}
                for d in (top.get("result") or [])[:10]]

    closed_n = counts.get("won", 0) + counts.get("lost", 0)
    return {
        "days": days,
        "currency": currency,
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "category": category or "all",
        "categories": [{"id": k, "name": v} for k, v in sorted(cats.items(), key=lambda kv: int(kv[0]))],
        "kpi": {
            "new": counts.get("new", len(created)),
            "won": counts.get("won", len(won)),
            "won_sum": won_sum,
            "lost": counts.get("lost", len(lost)),
            "open": counts.get("open", 0),
            "open_sum": None,
            "conversion": round(100 * counts.get("won", 0) / closed_n, 1) if closed_n else None,
            "avg_check": round(won_sum / len(won)) if won else None,
        },
        "funnel": funnel,
        "managers": managers[:40],
        "sources": source_rows,
        "daily": [{"date": k, **v} for k, v in daily.items()],
        "top_open": top_open,
        "note": "Sotilgan/yo'qotilgan bitimlar sanasi — bitim oxirgi o'zgargan kun bo'yicha.",
    }


def summarize(deals: list[dict[str, Any]], stages: dict[str, dict[str, Any]], users: dict[str, str],
              sources: dict[str, str], days: int) -> dict[str, Any]:
    start = datetime.now() - timedelta(days=days)
    currency = Counter(d.get("CURRENCY_ID") or "UZS" for d in deals).most_common(1)
    currency = currency[0][0] if currency else "UZS"

    def closed_at(d: dict[str, Any]) -> datetime | None:
        return _dt(d.get("CLOSEDATE")) if d.get("CLOSED") == "Y" else None

    created = [d for d in deals if (_dt(d.get("DATE_CREATE")) or datetime.min) >= start]
    won = [d for d in deals if d.get("STAGE_SEMANTIC_ID") == "S" and
           ((_dt(d.get("CLOSEDATE")) or _dt(d.get("DATE_MODIFY")) or datetime.min) >= start)]
    lost = [d for d in deals if d.get("STAGE_SEMANTIC_ID") == "F" and
            ((_dt(d.get("CLOSEDATE")) or _dt(d.get("DATE_MODIFY")) or datetime.min) >= start)]
    open_ = [d for d in deals if d.get("STAGE_SEMANTIC_ID") not in ("S", "F")]
    won_sum = sum(_num(d.get("OPPORTUNITY")) for d in won)
    closed_n = len(won) + len(lost)

    funnel: dict[str, dict[str, Any]] = {}
    for d in open_:
        sid = d.get("STAGE_ID") or "?"
        st = stages.get(sid, {"name": sid, "sort": 9999})
        row = funnel.setdefault(sid, {"stage": st["name"], "sort": st.get("sort", 0), "count": 0, "sum": 0.0})
        row["count"] += 1
        row["sum"] += _num(d.get("OPPORTUNITY"))

    managers: dict[str, dict[str, Any]] = defaultdict(lambda: {"new": 0, "won": 0, "won_sum": 0.0, "lost": 0,
                                                               "open": 0})
    for d in created:
        managers[str(d.get("ASSIGNED_BY_ID"))]["new"] += 1
    for d in won:
        m = managers[str(d.get("ASSIGNED_BY_ID"))]
        m["won"] += 1
        m["won_sum"] += _num(d.get("OPPORTUNITY"))
    for d in lost:
        managers[str(d.get("ASSIGNED_BY_ID"))]["lost"] += 1
    for d in open_:
        managers[str(d.get("ASSIGNED_BY_ID"))]["open"] += 1
    manager_rows = []
    for uid, m in managers.items():
        closed = m["won"] + m["lost"]
        manager_rows.append({"name": users.get(uid, f"#{uid}"), **m,
                             "conversion": round(100 * m["won"] / closed, 1) if closed else None})
    manager_rows.sort(key=lambda r: (-r["won_sum"], -r["won"]))

    src = Counter(d.get("SOURCE_ID") or "—" for d in created)
    src_won = Counter(d.get("SOURCE_ID") or "—" for d in won)
    source_rows = [{"source": sources.get(k, k if k != "—" else "Ko'rsatilmagan"), "new": v, "won": src_won.get(k, 0)}
                   for k, v in src.most_common(12)]

    daily: dict[str, dict[str, float]] = {}
    for i in range(days):
        day = (start + timedelta(days=i + 1)).strftime("%Y-%m-%d")
        daily[day] = {"new": 0, "won": 0, "won_sum": 0.0}
    for d in created:
        key = (_dt(d.get("DATE_CREATE")) or start).strftime("%Y-%m-%d")
        if key in daily:
            daily[key]["new"] += 1
    for d in won:
        key = ((_dt(d.get("CLOSEDATE")) or _dt(d.get("DATE_MODIFY")) or start)).strftime("%Y-%m-%d")
        if key in daily:
            daily[key]["won"] += 1
            daily[key]["won_sum"] += _num(d.get("OPPORTUNITY"))

    return {
        "days": days,
        "currency": currency,
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kpi": {
            "new": len(created),
            "won": len(won),
            "won_sum": won_sum,
            "lost": len(lost),
            "open": len(open_),
            "open_sum": sum(_num(d.get("OPPORTUNITY")) for d in open_),
            "conversion": round(100 * len(won) / closed_n, 1) if closed_n else None,
            "avg_check": round(won_sum / len(won)) if won else None,
        },
        "funnel": sorted(funnel.values(), key=lambda r: r["sort"]),
        "managers": manager_rows,
        "sources": source_rows,
        "daily": [{"date": k, **v} for k, v in daily.items()],
        "top_open": sorted(
            ({"title": d.get("TITLE"), "sum": _num(d.get("OPPORTUNITY")),
              "stage": stages.get(d.get("STAGE_ID"), {}).get("name", d.get("STAGE_ID")),
              "manager": users.get(str(d.get("ASSIGNED_BY_ID")), ""), "id": d.get("ID")} for d in open_),
            key=lambda r: -r["sum"])[:10],
    }


def demo(days: int = 30) -> dict[str, Any]:
    """Bitrix24 ulanmaganda ko'rinishni ko'rsatish uchun namuna ma'lumot."""
    rnd = random.Random(42)
    stage_list = [("NEW", "Yangi", 10, "P"), ("PREPARATION", "Muzokara", 20, "P"),
                  ("PREPAYMENT_INVOICE", "Hisob yuborildi", 30, "P"), ("EXECUTING", "To'lov kutilmoqda", 40, "P"),
                  ("WON", "Sotildi", 50, "S"), ("LOSE", "Rad etildi", 60, "F")]
    stages = {s[0]: {"name": s[1], "sort": s[2], "semantic": s[3]} for s in stage_list}
    users = {"1": "Aziz Karimov", "2": "Dilnoza Rahimova", "3": "Javohir Toshev", "4": "AI sotuvchi"}
    sources = {"WEB": "Sayt", "CALL": "Qo'ng'iroq", "TELEGRAM": "Telegram", "INSTAGRAM": "Instagram",
               "WHATSAPP": "WhatsApp"}
    deals = []
    now = datetime.now()
    for i in range(260):
        created = now - timedelta(days=rnd.uniform(0, days), hours=rnd.uniform(0, 10))
        sid = rnd.choices([s[0] for s in stage_list], weights=[14, 12, 8, 6, 34, 26])[0]
        sem = stages[sid]["semantic"]
        closed = created + timedelta(days=rnd.uniform(0.2, 6)) if sem in ("S", "F") else None
        if closed and closed > now:
            closed = now
        deals.append({
            "ID": str(1000 + i), "TITLE": f"Buyurtma #{1000 + i}", "STAGE_ID": sid, "STAGE_SEMANTIC_ID": sem,
            "OPPORTUNITY": str(rnd.choice([350, 520, 780, 1200, 1900, 2600, 4100]) * 1000), "CURRENCY_ID": "UZS",
            "ASSIGNED_BY_ID": rnd.choices(list(users), weights=[30, 28, 20, 22])[0],
            "DATE_CREATE": created.isoformat(timespec="seconds"),
            "CLOSEDATE": closed.isoformat(timespec="seconds") if closed else "",
            "DATE_MODIFY": (closed or created).isoformat(timespec="seconds"),
            "CLOSED": "Y" if closed else "N", "SOURCE_ID": rnd.choice(list(sources)),
        })
    data = summarize(deals, stages, users, sources, days)
    data["demo"] = True
    return data
