"""Biznes profili: RBA Biznes shu ma'lumotga qarab o'zini sozlaydi.

Tanishuv (onboarding) paytida biznes egasidan ma'lumot olinadi → `data/business.json` ga yoziladi →
`apply()` shu ma'lumotdan: bilim bazasini yozadi (AI sotuvchi faqat shundan javob beradi), sotuvchini sozlaydi,
sohaga mos agentlar tarkibini tanlaydi (office.apply_roster) va Direktorga maqsadlarni beradi.

Hech narsa o'ylab topilmaydi: narx, manzil, shartlar — faqat egasi bergan ma'lumotdan.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
from datetime import datetime
from typing import Any

from . import config, settings

log = logging.getLogger("jarvis.business")
PATH = config.DATA / "business.json"
DIR = config.DATA / "biznes"
KB_FILE = DIR / "bilim.md"
FILES = DIR / "fayllar"
_lock = threading.RLock()
_cache: dict[str, Any] | None = None

DEFAULT: dict[str, Any] = {
    "onboarded": False,
    "language": "uz",            # uz | ru — egasi bilan muloqot tili
    "name": "", "sector": "", "sector_other": "", "about": "",
    "city": "", "address": "", "hours": "", "phone": "", "owner_name": "",
    "products": [],              # [{"name","price","desc"}]
    "price_text": "",            # erkin shakldagi narxlar ro'yxati (nusxalab qo'yilgan matn)
    "delivery": "", "payment": "", "guarantee": "", "discounts": "",
    "audience": "", "advantages": "", "goals": "", "tone": "samimiy",
    "channels": [],              # telegram | telegram_user | instagram | whatsapp | tiktok | youtube | website | facebook
    "links": {"instagram": "", "telegram": "", "tiktok": "", "youtube": "", "website": "", "facebook": ""},
    "currency": "UZS",
    "daily_inquiries": "",       # kuniga taxminan nechta mijoz yozadi (sotuvchilar sonini tanlash uchun)
    "ads": {"daily_budget": 0, "currency": "USD", "auto_launch": False, "objective": "messages",
            "countries": ["UZ"], "cities": "", "age_min": 18, "age_max": 55},
    "content": {"posts_per_week": 3, "auto_publish": False},
    "sales": {"followups": True, "followup_hours": 20, "max_followups": 2},
    "finance": {"owner_confirms_payment": True, "max_discount_percent": 10, "big_amount": 0},
    "faq": [],                   # [{"q","a"}]
    "extra": "",                 # fayl/saytdan o'qilgan qo'shimcha ma'lumot
    "ai": {},                    # AI tayyorlagan qo'shimchalar: content_pillars, hooks, objections
    "updated": "",
}

# ---------------- Sohalar ----------------
# agents — shu sohada asosiy tarkibga QO'SHILADIGAN agentlar; ask — tanishuvda so'raladigan soha savollari.
SECTORS: dict[str, dict[str, Any]] = {
    "retail": {"uz": "Do'kon / onlayn savdo", "ru": "Магазин / онлайн-торговля", "emoji": "🛍",
               "agents": ["ombor", "yetkazish", "muqova"],
               "ask": {"uz": ["Mahsulotlar omborda doim bormi yoki buyurtmaga keltiriladimi?",
                              "Qaytarish va almashtirish shartlari qanday?"],
                       "ru": ["Товар всегда в наличии или под заказ?", "Какие условия возврата и обмена?"]}},
    "food": {"uz": "Restoran / kafe / taom yetkazish", "ru": "Ресторан / кафе / доставка еды", "emoji": "🍽",
             "agents": ["buyurtma", "yetkazish", "muqova"],
             "ask": {"uz": ["Yetkazib berish hududi va minimal buyurtma summasi?", "Stol bron qilish bormi?"],
                     "ru": ["Зона доставки и минимальная сумма заказа?", "Есть ли бронь столов?"]}},
    "beauty": {"uz": "Go'zallik saloni / barbershop", "ru": "Салон красоты / барбершоп", "emoji": "💇",
               "agents": ["bron", "eslatuvchi", "muqova"],
               "ask": {"uz": ["Ustalar va ularning ish jadvali?", "Yozilishni bekor qilish qoidasi?"],
                       "ru": ["Мастера и их график?", "Правило отмены записи?"]}},
    "clinic": {"uz": "Klinika / stomatologiya", "ru": "Клиника / стоматология", "emoji": "🏥",
               "agents": ["bron", "eslatuvchi", "yordam"],
               "ask": {"uz": ["Shifokorlar va qabul vaqtlari?", "Birinchi ko'rik narxi?"],
                       "ru": ["Врачи и часы приёма?", "Стоимость первичного осмотра?"]}},
    "education": {"uz": "O'quv markaz / kurslar", "ru": "Учебный центр / курсы", "emoji": "🎓",
                  "agents": ["qabul", "eslatuvchi", "outbound"],
                  "ask": {"uz": ["Kurslar, davomiyligi va guruhlar jadvali?", "Sinov darsi bormi, narxi?"],
                          "ru": ["Курсы, длительность и расписание групп?", "Есть ли пробный урок, цена?"]}},
    "services": {"uz": "Xizmat ko'rsatish (ta'mirlash, tozalash, yuridik va h.k.)",
                 "ru": "Услуги (ремонт, клининг, юристы и т.д.)", "emoji": "🧰",
                 "agents": ["bron", "taklifnoma", "outbound"],
                 "ask": {"uz": ["Qaysi hududlarga xizmat ko'rsatasiz?", "Narx qanday hisoblanadi (soat, hajm, ko'rikdan keyin)?"],
                         "ru": ["В каких районах работаете?", "Как считается цена (час, объём, после осмотра)?"]}},
    "realestate": {"uz": "Ko'chmas mulk / qurilish", "ru": "Недвижимость / строительство", "emoji": "🏗",
                   "agents": ["taklifnoma", "outbound", "telefon"],
                   "ask": {"uz": ["Obyektlar, narx oralig'i va to'lov shartlari (ipoteka, bo'lib to'lash)?",
                                  "Ko'rsatuvga qanday yoziladi?"],
                           "ru": ["Объекты, диапазон цен и условия оплаты (ипотека, рассрочка)?", "Как записаться на показ?"]}},
    "auto": {"uz": "Avtoservis / ehtiyot qismlar", "ru": "Автосервис / запчасти", "emoji": "🚗",
             "agents": ["bron", "ombor", "eslatuvchi"],
             "ask": {"uz": ["Qaysi markalar bilan ishlaysiz?", "Diagnostika narxi va kafolat?"],
                     "ru": ["С какими марками работаете?", "Цена диагностики и гарантия?"]}},
    "tourism": {"uz": "Turizm / mehmonxona", "ru": "Туризм / гостиница", "emoji": "✈",
                "agents": ["bron", "taklifnoma", "tarjimon"],
                "ask": {"uz": ["Yo'nalishlar yoki xonalar, narxlar va mavsum?", "Bronni bekor qilish shartlari?"],
                        "ru": ["Направления или номера, цены и сезон?", "Условия отмены брони?"]}},
    "b2b": {"uz": "Ulgurji savdo / ishlab chiqarish (B2B)", "ru": "Опт / производство (B2B)", "emoji": "🏭",
            "agents": ["taklifnoma", "outbound", "ombor", "telefon"],
            "ask": {"uz": ["Minimal partiya va ulgurji narxlar?", "Yetkazib berish muddati va shartnoma tartibi?"],
                    "ru": ["Минимальная партия и оптовые цены?", "Сроки поставки и порядок договора?"]}},
    "online": {"uz": "Onlayn xizmat / IT / infobiznes", "ru": "Онлайн-услуги / IT / инфобизнес", "emoji": "💻",
               "agents": ["taklif", "outbound", "dasturchi"],
               "ask": {"uz": ["Tariflar va ularga nima kiradi?", "Sinov muddati yoki pulni qaytarish kafolati bormi?"],
                       "ru": ["Тарифы и что в них входит?", "Есть ли пробный период или возврат денег?"]}},
    "other": {"uz": "Boshqa soha", "ru": "Другая сфера", "emoji": "🏢", "agents": ["taklif", "yordam"],
              "ask": {"uz": ["Mijoz sizdan xarid qilishi uchun qanday qadamlar bor?"],
                      "ru": ["Какие шаги проходит клиент, чтобы купить у вас?"]}},
}

# Har bir biznesda bo'ladigan asosiy tarkib
CORE_AGENTS = ["direktor", "jarvis", "kotiba",               # rahbariyat
               "osish", "kontent", "reklama",               # marketing va reklama
               "montaj", "ovoz", "shorts",                  # kontent studiya
               "sotuvchi", "crm", "yordam",                 # sotuv
               "admin", "aimuhandis",                       # texnik
               "nazoratchi", "buxgalter", "tahlilchi",      # moliya
               "qidiruv", "trend", "analitik"]              # tahlil
CHANNEL_AGENTS = {"instagram": ["instagram"], "tiktok": ["tiktok"], "youtube": ["youtube"],
                  "website": ["frontend"], "telegram_user": ["telefon"]}


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict[str, Any]:
    global _cache
    with _lock:
        if _cache is None:
            raw: dict[str, Any] = {}
            if PATH.exists():
                try:
                    raw = json.loads(PATH.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    raw = {}
            _cache = _merge(DEFAULT, raw)
        return _cache


def get(*path: str, default: Any = None) -> Any:
    node: Any = load()
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()[:40000]
    if isinstance(value, list):
        return [_clean(v) for v in value][:500]
    if isinstance(value, dict):
        return {str(k)[:60]: _clean(v) for k, v in value.items()}
    return value


def _as_bool(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "ha", "yes", "on", "да")
    return bool(v)


def _typed(default: Any, value: Any) -> Any:
    """Qiymatni standart qiymat turiga keltiradi (AI yoki oyna matn yuborsa ham son/ha-yo'q to'g'ri saqlansin)."""
    if isinstance(default, bool):
        return _as_bool(value)
    if isinstance(default, (int, float)):
        try:
            num = float(str(value).replace(" ", "").replace(",", ".") or 0)
        except (TypeError, ValueError):
            return default
        num = max(0.0, num)
        return int(num) if num == int(num) else num
    if isinstance(default, list):
        if isinstance(value, str):
            value = [x.strip() for x in value.split(",") if x.strip()]
        return value if isinstance(value, list) else default
    if isinstance(default, str):
        return "" if value is None else str(value)
    return value


def save(values: dict[str, Any]) -> dict[str, Any]:
    """Profilni yangilaydi (faqat ma'lum maydonlar). Diskka yozadi."""
    global _cache
    with _lock:
        data = load()
        for key, value in (values or {}).items():
            if key not in DEFAULT or key in ("updated",):
                continue
            value = _clean(value)
            if isinstance(DEFAULT[key], dict):
                if not isinstance(value, dict):
                    continue
                if DEFAULT[key]:   # ma'lum tuzilmali bo'lim (ads, content, sales, finance, links): turi bo'yicha
                    value = {k: _typed(DEFAULT[key][k], v) for k, v in value.items() if k in DEFAULT[key]}
                data[key] = _merge(data.get(key) or {}, value)
            elif key in ("products", "faq"):
                data[key] = value if isinstance(value, list) else data.get(key, [])
            else:
                data[key] = _typed(DEFAULT[key], value)
        data["products"] = [p for p in (_product(x) for x in data.get("products") or []) if p]
        data["faq"] = [f for f in (_faq(x) for x in data.get("faq") or []) if f]
        if data.get("language") not in ("uz", "ru"):
            data["language"] = "uz"
        data["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        DIR.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, PATH)
        _cache = data
        return data


def _product(x: Any) -> dict[str, str] | None:
    if isinstance(x, str):
        x = {"name": x}
    if not isinstance(x, dict) or not str(x.get("name") or "").strip():
        return None
    return {"name": str(x.get("name")).strip()[:200], "price": str(x.get("price") or "").strip()[:80],
            "desc": str(x.get("desc") or "").strip()[:600]}


def _faq(x: Any) -> dict[str, str] | None:
    if not isinstance(x, dict) or not str(x.get("q") or "").strip() or not str(x.get("a") or "").strip():
        return None
    return {"q": str(x["q"]).strip()[:300], "a": str(x["a"]).strip()[:1200]}


def lang() -> str:
    return load().get("language") or "uz"


def reply_lang() -> str:
    """Egasi bilan muloqot tili — promptlar uchun so'z bilan."""
    return "ruscha (русский)" if lang() == "ru" else "o'zbekcha (lotin)"


def sector_title(p: dict[str, Any] | None = None) -> str:
    p = p or load()
    s = SECTORS.get(p.get("sector") or "")
    if not s:
        return p.get("sector_other") or ""
    title = s[p.get("language") or "uz"]
    return f"{title} ({p['sector_other']})" if p.get("sector") == "other" and p.get("sector_other") else title


def missing(p: dict[str, Any] | None = None) -> list[str]:
    """Sotuvchi ishlashi uchun yetishmayotgan muhim ma'lumotlar (egaga ko'rsatiladi)."""
    p = p or load()
    out = []
    if not p.get("name"):
        out.append("biznes nomi")
    if not p.get("sector"):
        out.append("soha")
    if not p.get("about"):
        out.append("biznes haqida qisqacha")
    if not p.get("products") and not p.get("price_text"):
        out.append("mahsulot/xizmatlar va narxlar")
    if not p.get("phone"):
        out.append("aloqa telefoni")
    if not p.get("payment"):
        out.append("to'lov usullari")
    return out


# ---------------- Bilim bazasi ----------------
def build_kb(p: dict[str, Any] | None = None) -> str:
    """AI sotuvchi javob beradigan yagona manba. Faqat egasi bergan faktlar."""
    p = p or load()
    L: list[str] = [f"# {p.get('name') or 'Kompaniya'} — bilim bazasi", ""]

    def sec(title: str, body: str) -> None:
        body = (body or "").strip()
        if body:
            L.extend([f"## {title}", body, ""])

    sec("Kompaniya haqida", "\n".join(x for x in (
        f"Soha: {sector_title(p)}" if sector_title(p) else "",
        p.get("about") or "",
        f"Afzalliklarimiz: {p['advantages']}" if p.get("advantages") else "") if x))
    sec("Manzil va ish vaqti", "\n".join(x for x in (
        f"Shahar: {p['city']}" if p.get("city") else "",
        f"Manzil: {p['address']}" if p.get("address") else "",
        f"Ish vaqti: {p['hours']}" if p.get("hours") else "",
        f"Telefon: {p['phone']}" if p.get("phone") else "") if x))
    if p.get("products"):
        rows = []
        for it in p["products"]:
            row = f"- {it['name']}"
            if it.get("price"):
                row += f" — {it['price']}"
            if it.get("desc"):
                row += f". {it['desc']}"
            rows.append(row)
        sec("Mahsulot va xizmatlar (narxlar)", "\n".join(rows))
    sec("Narxlar ro'yxati (egasi bergan matn)", p.get("price_text") or "")
    sec("Yetkazib berish", p.get("delivery") or "")
    sec("To'lov usullari", p.get("payment") or "")
    sec("Kafolat va qaytarish", p.get("guarantee") or "")
    sec("Chegirma va aksiyalar", p.get("discounts") or "")
    if p.get("faq"):
        sec("Ko'p beriladigan savollar", "\n".join(f"Savol: {f['q']}\nJavob: {f['a']}\n" for f in p["faq"]))
    links = {k: v for k, v in (p.get("links") or {}).items() if v}
    if links:
        sec("Havolalar", "\n".join(f"- {k}: {v}" for k, v in links.items()))
    sec("Qo'shimcha ma'lumot (fayl va saytdan)", (p.get("extra") or "")[:30000])
    return "\n".join(L).strip() + "\n"


def knowledge_base() -> str:
    """Sotuvchi uchun bilim bazasi matni (fayl bo'lmasa — profildan yig'iladi)."""
    try:
        if KB_FILE.exists():
            return KB_FILE.read_text(encoding="utf-8")
    except OSError:
        pass
    p = load()
    return build_kb(p) if (p.get("name") or p.get("products") or p.get("price_text")) else ""


def summary(limit: int = 2500) -> str:
    """Jarvis/Direktor ko'rsatmasiga qo'shiladigan qisqa biznes tavsifi."""
    p = load()
    if not p.get("name") and not p.get("about"):
        return "(Biznes ma'lumoti hali kiritilmagan — egadan «Tanishuv» ni to'ldirishni so'ra.)"
    parts = [f"Biznes: {p.get('name') or '—'} | Soha: {sector_title(p) or '—'} | Shahar: {p.get('city') or '—'}",
             f"Tavsif: {p.get('about') or '—'}"]
    if p.get("products"):
        parts.append("Mahsulot/xizmatlar: " + "; ".join(
            f"{x['name']}" + (f" ({x['price']})" if x.get("price") else "") for x in p["products"][:25]))
    for key, title in (("audience", "Mijozlar"), ("advantages", "Afzalliklar"), ("goals", "Maqsadlar"),
                       ("delivery", "Yetkazish"), ("payment", "To'lov")):
        if p.get(key):
            parts.append(f"{title}: {p[key]}")
    if p.get("channels"):
        parts.append("Kanallar: " + ", ".join(p["channels"]))
    ads = p.get("ads") or {}
    parts.append(f"Reklama byudjeti: kuniga {ads.get('daily_budget') or 0} {ads.get('currency') or 'USD'} "
                 f"({'avtomatik yoqish ruxsat etilgan' if ads.get('auto_launch') else 'har kampaniya egadan tasdiq so`raydi'})")
    gaps = missing(p)
    if gaps:
        parts.append("Yetishmayotgan ma'lumot: " + ", ".join(gaps))
    return "\n".join(parts)[:limit]


# ---------------- Agentlar tarkibi ----------------
def seller_count(p: dict[str, Any] | None = None) -> int:
    p = p or load()
    m = re.search(r"\d+", str(p.get("daily_inquiries") or ""))
    n = int(m.group()) if m else 0
    return 3 if n > 100 else 2 if n > 30 else 1


def roster(p: dict[str, Any] | None = None) -> list[str]:
    """Shu biznesga kerakli agentlar ro'yxati (id). Soha, kanallar va mijoz oqimiga qarab."""
    p = p or load()
    ids = list(CORE_AGENTS)
    ids += SECTORS.get(p.get("sector") or "other", SECTORS["other"])["agents"]
    for ch in p.get("channels") or []:
        ids += CHANNEL_AGENTS.get(ch, [])
    n = seller_count(p)
    if n >= 2:
        ids.append("sotuvchi2")
    if n >= 3:
        ids.append("sotuvchi3")
    if (p.get("ads") or {}).get("daily_budget"):
        ids.append("muqova")
    seen: list[str] = []
    for i in ids:
        if i not in seen:
            seen.append(i)
    return seen


# ---------------- Qo'llash ----------------
def apply(p: dict[str, Any] | None = None) -> dict[str, Any]:
    """Profil bo'yicha tizimni sozlaydi. Xavfsiz: tashqariga hech narsa yubormaydi."""
    from . import office

    p = p or load()
    DIR.mkdir(parents=True, exist_ok=True)
    KB_FILE.write_text(build_kb(p), encoding="utf-8")
    settings.update(["seller"], {"business_name": p.get("name") or "", "about": _about(p),
                                 "language": p.get("language") or "auto"})
    active = office.apply_roster(roster(p))
    return {"kb_chars": KB_FILE.stat().st_size, "agents": len(active), "sellers": seller_count(p),
            "missing": missing(p)}


def _about(p: dict[str, Any]) -> str:
    bits = [p.get("about") or "", f"Soha: {sector_title(p)}" if sector_title(p) else "",
            f"Muloqot ohangi: {p['tone']}" if p.get("tone") else "",
            f"Afzalliklar: {p['advantages']}" if p.get("advantages") else ""]
    return "\n".join(b for b in bits if b)


def boot() -> None:
    """Dastur ishga tushganda: saqlangan profil bo'yicha agentlar tarkibini tiklaydi."""
    from . import office

    try:
        p = load()
        office.apply_roster(roster(p))
        if p.get("onboarded") and not KB_FILE.exists():
            DIR.mkdir(parents=True, exist_ok=True)
            KB_FILE.write_text(build_kb(p), encoding="utf-8")
    except Exception:  # noqa: BLE001
        log.warning("Biznes profilini qo'llab bo'lmadi", exc_info=True)


# ---------------- AI yordami: matndan ma'lumot ajratish va boyitish ----------------
_EXTRACT = """Sen biznes ma'lumotlarini ajratib oluvchi yordamchisan. Quyidagi matn — biznes egasi bergan ma'lumot
(narxlar ro'yxati, sayt matni, Instagram tavsifi yoki erkin hikoya). Undan FAQAT matnda bor faktlarni ajrat.
Hech narsani o'ylab topma: matnda yo'q maydonni bo'sh qoldir.
FAQAT JSON qaytar:
{"name":"","about":"","city":"","address":"","hours":"","phone":"","delivery":"","payment":"","guarantee":"",
 "discounts":"","advantages":"","audience":"",
 "products":[{"name":"","price":"","desc":""}],
 "faq":[{"q":"","a":""}]}
"products" — har bir mahsulot/xizmat alohida, narxi matnda qanday yozilgan bo'lsa shunday (valyutasi bilan).
"faq" — faqat matnda javobi aniq bor savollar."""


async def extract(text: str) -> dict[str, Any]:
    """Erkin matndan profil maydonlarini ajratadi (AI). Xato bo'lsa — bo'sh lug'at."""
    from .llm import router
    from .org import _parse_json

    text = (text or "").strip()
    if len(text) < 20:
        return {}
    try:
        res = await router.chat([{"role": "system", "content": _EXTRACT},
                                 {"role": "user", "content": text[:24000]}], None, temperature=0.1)
    except Exception as exc:  # noqa: BLE001
        log.warning("Ma'lumot ajratilmadi: %s", exc)
        return {}
    data = _parse_json(res.text or "")
    return data if isinstance(data, dict) else {}


def merge_extracted(data: dict[str, Any], overwrite: bool = False) -> dict[str, Any]:
    """Ajratilgan maydonlarni profilga qo'shadi: bo'sh maydonlar to'ldiriladi, mahsulotlar birlashtiriladi."""
    p = load()
    upd: dict[str, Any] = {}
    for key in ("name", "about", "city", "address", "hours", "phone", "delivery", "payment", "guarantee",
                "discounts", "advantages", "audience"):
        val = str(data.get(key) or "").strip()
        if val and (overwrite or not p.get(key)):
            upd[key] = val
    known = {x["name"].lower() for x in p.get("products") or []}
    new = [x for x in (_product(i) for i in data.get("products") or []) if x and x["name"].lower() not in known]
    if new:
        upd["products"] = (p.get("products") or []) + new
    knownq = {x["q"].lower() for x in p.get("faq") or []}
    newq = [x for x in (_faq(i) for i in data.get("faq") or []) if x and x["q"].lower() not in knownq]
    if newq:
        upd["faq"] = (p.get("faq") or []) + newq
    return save(upd) if upd else p


_ENRICH = """Sen kichik biznes marketologisan. Quyida biznes profili (faktlar). Shu faktlar asosida marketing
uchun tayyorgarlik materiallarini yoz. Narx, manzil, kafolat kabi FAKTLARNI o'ylab topma — faqat profildagini ishlat.
FAQAT JSON qaytar:
{"content_pillars":["5 ta kontent yo'nalishi (har biri 3-6 so'z)"],
 "hooks":["8 ta qisqa video/post boshlanishi (hook), shu biznes mijoziga mos"],
 "objections":[{"objection":"mijoz e'tirozi","answer":"faktlarga tayangan javob"}],
 "ad_angles":["4 ta reklama burchagi: muammo → yechim → taklif"],
 "ideal_customer":"ideal mijoz tavsifi (2-3 gap)"}
Til: {lang}."""


async def enrich() -> dict[str, Any]:
    """Marketing uchun AI tayyorgarligi (kontent yo'nalishlari, hook'lar, e'tirozlarga javob)."""
    from .llm import router
    from .org import _parse_json

    p = load()
    try:
        res = await router.chat([
            {"role": "system", "content": _ENRICH.replace("{lang}", "ruscha" if p.get("language") == "ru" else "o'zbekcha (lotin)")},
            {"role": "user", "content": summary(4000) + "\n\n" + build_kb(p)[:12000]}], None, temperature=0.6)
    except Exception as exc:  # noqa: BLE001
        log.warning("Boyitib bo'lmadi: %s", exc)
        return {}
    data = _parse_json(res.text or "")
    if isinstance(data, dict) and data:
        clean: dict[str, Any] = {}
        for k in ("content_pillars", "hooks", "ad_angles"):
            if isinstance(data.get(k), list):
                clean[k] = [str(x)[:300] for x in data[k] if isinstance(x, (str, int, float))][:12]
        if isinstance(data.get("objections"), list):
            clean["objections"] = [{"objection": str(o.get("objection") or "")[:300], "answer": str(o.get("answer") or "")[:600]}
                                   for o in data["objections"] if isinstance(o, dict) and o.get("objection")][:10]
        if isinstance(data.get("ideal_customer"), str):
            clean["ideal_customer"] = data["ideal_customer"][:600]
        if clean:
            save({"ai": clean})
        return clean
    return {}


def catalog() -> dict[str, Any]:
    """Tanishuv oynasi uchun: sohalar ro'yxati va ularning savollari."""
    return {"sectors": [{"id": k, "uz": v["uz"], "ru": v["ru"], "emoji": v["emoji"], "ask": v["ask"]}
                        for k, v in SECTORS.items()]}
