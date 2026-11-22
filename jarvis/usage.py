"""AI sarfi hisoblagichi: har bir so'rovda nechta token ketganini kunlar, provayderlar va maqsad bo'yicha yozadi.

Hozir hammasi bepul — bu hisob «agar pullik bo'lsa, qancha turardi?» degan savolga aniq raqam beradi.
Narxlar 2026-11 holatiga ko'ra (1 mln token uchun, AQSh dollari) — rasmiy narx sahifalarida tekshirib turing.
"""
from __future__ import annotations

import contextvars
import json
import threading
import time
from datetime import date, timedelta
from typing import Any

from . import config

FILE = config.DATA / "llm_usage.json"
KEEP_DAYS = 120

# so'rov maqsadi (jarvis / seller / ofis / vision …) — llm.Router.chat() o'rnatadi
purpose_var: contextvars.ContextVar[str] = contextvars.ContextVar("llm_purpose", default="jarvis")

# Pullik bo'lsa qancha turardi — taqqoslash uchun stsenariylar (kirish $/1M, chiqish $/1M)
SCENARIOS: dict[str, dict[str, Any]] = {
    "groq": {"title": "Groq Developer (gpt-oss-120b)", "in": 0.15, "out": 0.60},
    "gemini": {"title": "Gemini Flash (2026-yil oxirigacha)", "in": 0.75, "out": 3.75},
    "gemini_2027": {"title": "Gemini Flash (2027-yildan)", "in": 1.50, "out": 7.50},
}
CF_NEURON_PRICE = 0.011 / 1000      # Cloudflare: 1 000 neyron = $0.011 (kuniga 10 000 neyron bepul)
CF_FREE_NEURONS = 10_000
USD_UZS = 12_500                     # taxminiy kurs — faqat ko'rsatish uchun

_lock = threading.Lock()
_pending: dict[str, dict[str, dict[str, float]]] = {}   # hali faylga yozilmagan qo'shimchalar (delta)
_last_save = 0.0


def _read_file() -> dict[str, Any]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _merge(base: dict[str, Any], add: dict[str, Any]) -> dict[str, Any]:
    for day, rows in add.items():
        d = base.setdefault(day, {})
        for key, r in rows.items():
            row = d.setdefault(key, {"calls": 0, "in": 0, "out": 0, "neurons": 0.0, "est": 0})
            for k, v in r.items():
                row[k] = round(row.get(k, 0) + v, 3) if k == "neurons" else row.get(k, 0) + v
    return base


def _save(force: bool = False) -> None:
    """Faylni qayta o'qib, ustiga qo'shib yozadi — bir nechta jarayon yozsa ham raqamlar yo'qolmaydi."""
    global _last_save
    if not _pending or (not force and time.monotonic() - _last_save < 15):
        return
    data = _merge(_read_file(), _pending)
    cutoff = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    for d in [d for d in data if d < cutoff]:
        data.pop(d, None)
    tmp = FILE.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(FILE)
    _pending.clear()
    _last_save = time.monotonic()


def _load() -> dict[str, Any]:
    return _merge(_read_file(), json.loads(json.dumps(_pending)))


def _get(u: Any, key: str) -> Any:
    if u is None:
        return None
    if isinstance(u, dict):
        return u.get(key)
    v = getattr(u, key, None)
    if v is None:
        v = (getattr(u, "model_extra", None) or {}).get(key)
    return v


def record(provider: str, model: str, usage: Any = None, *, est_in: int = 0, est_out: int = 0) -> None:
    """Bitta muvaffaqiyatli so'rovni yozadi. usage bo'lmasa — matn uzunligidan taxmin (~4 belgi = 1 token)."""
    try:
        pin = _get(usage, "prompt_tokens")
        total = _get(usage, "total_tokens")
        pout = _get(usage, "completion_tokens")
        estimated = pin is None
        tin = int(pin if pin is not None else est_in)
        # Gemini fikrlash tokenlari total'da bor, completion'da yo'q — ular ham chiqish sifatida hisoblanadi
        tout = int(max(int(pout or 0), int(total or 0) - tin) if not estimated else est_out)
        neurons = float(_get(usage, "neurons") or 0)
        day = date.today().isoformat()
        purpose = purpose_var.get()
        with _lock:
            key = f"{provider}|{model}|{purpose}"
            _merge(_pending, {day: {key: {"calls": 1, "in": tin, "out": tout, "neurons": neurons,
                                          "est": 1 if estimated else 0}}})
            _save()
    except Exception:  # noqa: BLE001 — hisoblagich hech qachon asosiy ishni buzmasin
        pass


def flush() -> None:
    with _lock:
        _save(force=True)


def summary(days: int = 7) -> dict[str, Any]:
    days = max(1, min(int(days or 7), KEEP_DAYS))
    with _lock:
        data = _load()
    start = date.today() - timedelta(days=days - 1)
    per_day, by_provider, by_purpose = [], {}, {}
    tot = {"calls": 0, "in": 0, "out": 0, "neurons": 0.0, "est": 0}
    cf_paid_neurons = 0.0
    for i in range(days):
        day = (start + timedelta(days=i)).isoformat()
        rows = data.get(day, {})
        dsum = {"date": day, "calls": 0, "in": 0, "out": 0}
        day_neurons = 0.0
        for key, r in rows.items():
            prov, _model, purpose = (key.split("|") + ["", "", ""])[:3]
            for k in ("calls", "in", "out"):
                dsum[k] += r[k]
                tot[k] += r[k]
            tot["neurons"] += r.get("neurons", 0)
            tot["est"] += r.get("est", 0)
            day_neurons += r.get("neurons", 0)
            bp = by_provider.setdefault(prov, {"calls": 0, "in": 0, "out": 0})
            bu = by_purpose.setdefault(purpose, {"calls": 0, "in": 0, "out": 0})
            for k in ("calls", "in", "out"):
                bp[k] += r[k]
                bu[k] += r[k]
        cf_paid_neurons += max(0.0, day_neurons - CF_FREE_NEURONS)
        per_day.append(dsum)
    active = max(1, sum(1 for d in per_day if d["calls"]))
    scen = {}
    for sid, s in SCENARIOS.items():
        cost = tot["in"] / 1e6 * s["in"] + tot["out"] / 1e6 * s["out"]
        month = cost / active * 30
        scen[sid] = {"title": s["title"], "period_usd": round(cost, 2), "month_usd": round(month, 2),
                     "month_uzs": int(round(month * USD_UZS, -3))}
    return {"days": days, "active_days": active, "total": tot, "per_day": per_day,
            "by_provider": by_provider, "by_purpose": by_purpose, "scenarios": scen,
            "cloudflare_over_free_usd": round(cf_paid_neurons * CF_NEURON_PRICE, 2),
            "note": "Hozir hammasi bepul. Narxlar 2026-11 holatiga ko'ra taxminiy; so'm — taxminiy kurs bilan."}


def text_report(days: int = 7) -> str:
    s = summary(days)
    t = s["total"]
    if not t["calls"]:
        return "Hali hisob yo'q — hisoblagich endigina yoqildi. Bir-ikki kundan keyin so'rang."
    lines = [f"AI sarfi — oxirgi {s['days']} kun (hisob bor kunlar: {s['active_days']}):",
             f"• So'rovlar: {t['calls']:,}; kiruvchi token: {t['in']:,}; chiquvchi: {t['out']:,}"
             + (f" ({t['est']} tasi taxminiy)" if t["est"] else ""),
             "• Provayderlar: " + "; ".join(f"{p or '?'} {v['calls']} so'rov" for p, v in
                                         sorted(s["by_provider"].items(), key=lambda x: -x[1]["calls"])),
             "• Kim ishlatdi: " + "; ".join(f"{p or '?'} {v['calls']}" for p, v in
                                         sorted(s["by_purpose"].items(), key=lambda x: -x[1]["calls"])),
             "", "Agar pullik bo'lsa, OYIGA taxminan:"]
    for sc in s["scenarios"].values():
        lines.append(f"• {sc['title']}: ${sc['month_usd']} (~{sc['month_uzs']:,} so'm)")
    lines.append("Hozir hammasi BEPUL ishlayapti — bu faqat taqqoslash uchun.")
    return "\n".join(lines)
