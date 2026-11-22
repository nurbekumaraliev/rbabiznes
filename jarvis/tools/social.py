"""YouTube / TikTok (yt-dlp) va Instagram (rasmiy Graph API) tahlili + HTML hisobot."""
from __future__ import annotations

import asyncio
import base64
import html
import io
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

import httpx

from .. import config, settings
from . import P, ToolError, params, tool
from .media import public_url, slug

WEEKDAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]
STOP = set("va bilan uchun bu u bir ham emas edi qanday nima nega men sen biz siz ular the a an and or of to in on "
           "for is are with how what why my your i you и в на с по для как что это не я ты мы вы из к о".split())


# ---------------- Ma'lumot yig'ish ----------------
def _ydl_flat(url: str, limit: int) -> dict[str, Any]:
    import yt_dlp

    opts = {"quiet": True, "skip_download": True, "extract_flat": "in_playlist", "playlistend": limit,
            "ignoreerrors": True, "no_warnings": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False) or {}


def _ydl_full(url: str) -> dict[str, Any]:
    import yt_dlp

    opts = {"quiet": True, "skip_download": True, "ignoreerrors": True, "no_warnings": True,
            "extractor_args": {"youtube": {"skip": ["dash", "hls"]}}}
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False) or {}


def _normalize_channel_url(url: str) -> list[str]:
    url = url.strip()
    if not url.startswith("http"):
        url = "https://www.youtube.com/@" + url.lstrip("@")
    if "youtube.com" in url and not re.search(r"/(videos|shorts|streams|playlist|watch)", url):
        base = url.rstrip("/")
        return [base + "/videos", base + "/shorts"]
    return [url]


async def collect(url: str, limit: int, ctx) -> tuple[str, list[dict[str, Any]]]:
    entries: list[dict[str, Any]] = []
    channel = ""
    for u in _normalize_channel_url(url):
        try:
            info = await asyncio.wait_for(asyncio.to_thread(_ydl_flat, u, limit), timeout=120)
        except Exception as exc:  # noqa: BLE001
            if ctx:
                await ctx.progress(f"{u}: o'qib bo'lmadi ({exc})")
            continue
        channel = channel or info.get("channel") or info.get("uploader") or info.get("title") or ""
        for e in info.get("entries") or []:
            if not e:
                continue
            e = dict(e)
            e["_kind"] = "shorts" if "/shorts" in u or "shorts" in (e.get("url") or "") else "video"
            entries.append(e)
        if info.get("_type") != "playlist" and info.get("id"):
            info["_kind"] = "video"
            entries.append(info)
    if not entries:
        raise ToolError("Hech qanday video topilmadi. Havolani tekshiring (yoki yt-dlp ni yangilang: "
                        "winget upgrade yt-dlp.yt-dlp).")
    entries = entries[: limit * 2]
    if ctx:
        await ctx.progress(f"{len(entries)} ta video topildi, batafsil statistika yig'ilmoqda…")
    sem = asyncio.Semaphore(4)

    async def detail(e: dict[str, Any]) -> dict[str, Any]:
        need = e.get("like_count") is None or not (e.get("upload_date") or e.get("timestamp"))
        link = e.get("webpage_url") or e.get("url") or ""
        if need and link.startswith("http"):
            async with sem:
                try:
                    full = await asyncio.wait_for(asyncio.to_thread(_ydl_full, link), timeout=60)
                    if full:
                        full["_kind"] = e.get("_kind")
                        return full
                except Exception:  # noqa: BLE001
                    pass
        return e

    detailed = await asyncio.gather(*(detail(e) for e in entries))
    return channel, [d for d in detailed if d]


def _row(e: dict[str, Any]) -> dict[str, Any]:
    ts = e.get("timestamp")
    date = datetime.fromtimestamp(ts) if ts else None
    if not date and e.get("upload_date"):
        try:
            date = datetime.strptime(e["upload_date"], "%Y%m%d")
        except ValueError:
            date = None
    views = e.get("view_count") or 0
    likes = e.get("like_count") or 0
    comments = e.get("comment_count") or 0
    dur = e.get("duration") or 0
    kind = e.get("_kind") or ("shorts" if dur and dur <= 60 else "video")
    days = max(1, (datetime.now() - date).days) if date else None
    return {
        "title": e.get("title") or "", "url": e.get("webpage_url") or e.get("url") or "", "views": int(views),
        "likes": int(likes), "comments": int(comments), "duration": float(dur or 0), "date": date, "kind": kind,
        "tags": e.get("tags") or [], "er": round(100 * (likes + comments) / views, 2) if views else 0.0,
        "per_day": round(views / days) if days else None,
    }


# ---------------- Tahlil ----------------
def analyze(rows: list[dict[str, Any]]) -> dict[str, Any]:
    views = [r["views"] for r in rows]
    out: dict[str, Any] = {
        "count": len(rows), "total_views": sum(views),
        "avg_views": round(statistics.mean(views)) if views else 0,
        "median_views": round(statistics.median(views)) if views else 0,
        "avg_er": round(statistics.mean([r["er"] for r in rows if r["views"]] or [0]), 2),
    }
    by_kind: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        by_kind[r["kind"]].append(r["views"])
    out["by_kind"] = {k: {"count": len(v), "median": round(statistics.median(v))} for k, v in by_kind.items()}
    dated = [r for r in rows if r["date"]]
    wd: dict[int, list[int]] = defaultdict(list)
    hours: dict[int, list[int]] = defaultdict(list)
    for r in dated:
        wd[r["date"].weekday()].append(r["views"])
        if r["date"].hour or r["date"].minute:
            hours[r["date"].hour].append(r["views"])
    out["weekday"] = {WEEKDAYS[k]: round(statistics.median(v)) for k, v in sorted(wd.items())}
    out["hours"] = {k: round(statistics.median(v)) for k, v in sorted(hours.items())}
    buckets = {"≤30 s": (0, 30), "31–60 s": (31, 60), "1–5 daq": (61, 300), "5–15 daq": (301, 900),
               "15+ daq": (901, 10 ** 7)}
    dur: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        if r["duration"]:
            for name, (lo, hi) in buckets.items():
                if lo <= r["duration"] <= hi:
                    dur[name].append(r["views"])
    out["duration"] = {k: {"count": len(v), "median": round(statistics.median(v))} for k, v in dur.items()}
    if len(dated) >= 2:
        span = (max(r["date"] for r in dated) - min(r["date"] for r in dated)).days or 1
        out["posts_per_week"] = round(len(dated) / span * 7, 1)
    median = out["median_views"] or 1
    word_views: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        for w in set(re.findall(r"[\w']{4,}", r["title"].lower())):
            if w not in STOP and not w.isdigit():
                word_views[w].append(r["views"])
    topics = [(w, len(v), round(statistics.median(v) / median, 2)) for w, v in word_views.items() if len(v) >= 2]
    out["topics"] = sorted(topics, key=lambda t: (-t[2], -t[1]))[:12]
    title_len: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        n = len(r["title"])
        title_len["qisqa (<40)" if n < 40 else "o'rta (40–70)" if n <= 70 else "uzun (>70)"].append(r["views"])
    out["title_len"] = {k: round(statistics.median(v)) for k, v in title_len.items()}
    return out


def insights(a: dict[str, Any]) -> list[str]:
    tips = []
    if len(a["by_kind"]) > 1:
        best = max(a["by_kind"].items(), key=lambda kv: kv[1]["median"])
        worst = min(a["by_kind"].items(), key=lambda kv: kv[1]["median"])
        if worst[1]["median"]:
            tips.append(f"{best[0].capitalize()} {best[1]['median'] / worst[1]['median']:.1f}× ko'proq ko'riladi "
                        f"(mediana {best[1]['median']:,} vs {worst[1]['median']:,}).")
    if len(a["weekday"]) >= 3:
        day = max(a["weekday"].items(), key=lambda kv: kv[1])
        tips.append(f"Eng yaxshi kun: {day[0]} (mediana {day[1]:,} ko'rish).")
    if len(a["hours"]) >= 3:
        hour = max(a["hours"].items(), key=lambda kv: kv[1])
        tips.append(f"Eng yaxshi joylash soati: {hour[0]:02d}:00 atrofi (yt-dlp vaqti, taxminiy).")
    if len(a["duration"]) >= 2:
        d = max(a["duration"].items(), key=lambda kv: kv[1]["median"])
        tips.append(f"Eng yaxshi davomiylik: {d[0]}.")
    strong = [t for t in a["topics"] if t[2] >= 1.3]
    if strong:
        tips.append("Kuchli mavzular (mediana ko'rishdan yuqori): "
                    + ", ".join(f"«{t[0]}» ({t[2]}×)" for t in strong[:5]) + ".")
    if a.get("posts_per_week") is not None:
        tips.append(f"Joylash chastotasi: haftasiga ~{a['posts_per_week']} ta.")
    return tips


def _chart(kind: str, labels: list[str], values: list[float], title: str) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=110)
    color = "#2f7fd8"
    if kind == "bar":
        ax.bar(labels, values, color=color)
        plt.xticks(rotation=30, ha="right", fontsize=8)
    elif kind == "barh":
        ax.barh(labels[::-1], values[::-1], color=color)
        ax.tick_params(axis="y", labelsize=8)
    else:
        ax.plot(labels, values, color=color, marker="o", markersize=3)
        step = max(1, len(labels) // 10)
        ax.set_xticks(range(0, len(labels), step))
        ax.set_xticklabels(labels[::step], rotation=30, ha="right", fontsize=8)
    ax.set_title(title, fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y" if kind != "barh" else "x", alpha=0.25)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def build_report(name: str, platform: str, rows: list[dict[str, Any]], a: dict[str, Any], tips: list[str]) -> str:
    esc = html.escape
    top = sorted(rows, key=lambda r: -r["views"])[:10]
    low = sorted([r for r in rows if r["views"]], key=lambda r: r["views"])[:5]
    charts = []
    dated = sorted([r for r in rows if r["date"]], key=lambda r: r["date"])
    if dated:
        charts.append(_chart("line", [r["date"].strftime("%d.%m") for r in dated], [r["views"] for r in dated],
                             "Ko'rishlar (har bir post)"))
    if a["weekday"]:
        charts.append(_chart("bar", list(a["weekday"]), list(a["weekday"].values()), "Hafta kuni bo'yicha mediana"))
    if a["duration"]:
        charts.append(_chart("bar", list(a["duration"]), [v["median"] for v in a["duration"].values()],
                             "Davomiylik bo'yicha mediana"))
    if top:
        charts.append(_chart("barh", [r["title"][:38] for r in top], [r["views"] for r in top], "TOP-10 post"))

    def table(items: list[dict[str, Any]]) -> str:
        body = "".join(
            f"<tr><td><a href='{esc(r['url'])}' target='_blank'>{esc(r['title'][:90])}</a></td>"
            f"<td>{r['views']:,}</td><td>{r['likes']:,}</td><td>{r['comments']:,}</td><td>{r['er']}%</td>"
            f"<td>{r['date'].strftime('%Y-%m-%d') if r['date'] else ''}</td></tr>" for r in items)
        return ("<table><tr><th>Sarlavha</th><th>Ko'rish</th><th>Layk</th><th>Izoh</th><th>ER</th><th>Sana</th></tr>"
                + body + "</table>")

    cards = [("Postlar", f"{a['count']}"), ("Jami ko'rish", f"{a['total_views']:,}"),
             ("O'rtacha", f"{a['avg_views']:,}"), ("Mediana", f"{a['median_views']:,}"),
             ("Faollik (ER)", f"{a['avg_er']}%")]
    return f"""<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(name)} — tahlil</title>
<style>
body{{font:15px/1.5 "Segoe UI",system-ui,sans-serif;margin:0;background:#f5f7fb;color:#1b2333}}
main{{max-width:1000px;margin:0 auto;padding:24px 16px}} h1{{margin:0 0 4px}} .muted{{color:#66718a}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}}
.card{{background:#fff;border:1px solid #e3e8f2;border-radius:12px;padding:14px}}
.card b{{display:block;font-size:22px}} .card span{{color:#66718a;font-size:13px}}
section{{background:#fff;border:1px solid #e3e8f2;border-radius:12px;padding:16px;margin:14px 0}}
img{{max-width:100%;height:auto}} table{{width:100%;border-collapse:collapse;font-size:14px}}
td,th{{border-bottom:1px solid #eef1f6;padding:6px 8px;text-align:left}} th{{background:#f7f9fc}}
a{{color:#2f6fd0}} li{{margin:4px 0}} .wrap{{overflow-x:auto}}
</style></head><body><main>
<h1>{esc(name)}</h1><div class="muted">{platform} · {datetime.now():%Y-%m-%d %H:%M} · RBA Biznes tahlili</div>
<div class="cards">{''.join(f'<div class="card"><b>{v}</b><span>{k}</span></div>' for k, v in cards)}</div>
<section><h2>Asosiy xulosalar</h2><ul>{''.join(f'<li>{esc(t)}</li>' for t in tips) or '<li>Ma’lumot kam.</li>'}</ul></section>
<section><h2>Grafiklar</h2>{''.join(f'<img src="{c}" alt="grafik">' for c in charts)}</section>
<section><h2>Eng yaxshi postlar</h2><div class="wrap">{table(top)}</div></section>
<section><h2>Eng kam ko'rilganlar</h2><div class="wrap">{table(low)}</div></section>
</main></body></html>"""


def _summary_text(name: str, a: dict[str, Any], tips: list[str], rows: list[dict[str, Any]], path) -> str:
    top = sorted(rows, key=lambda r: -r["views"])[:5]
    lines = [f"{name}: {a['count']} post, jami {a['total_views']:,} ko'rish, mediana {a['median_views']:,}, "
             f"ER {a['avg_er']}%", *tips, "TOP-5:"]
    lines += [f"- {r['title'][:80]} — {r['views']:,} ko'rish, ER {r['er']}%" for r in top]
    lines.append(f"Hisobot: {path}\nHavola: {public_url(path)}")
    return "\n".join(lines)


@tool(
    "analyze_channel", "Kanal tahlili",
    "Analyze a YouTube channel (url or @handle) or TikTok profile / any public video page using public data: "
    "views, likes, comments, engagement, best weekday/hour/duration, strong topics, top and weak posts. "
    "Saves an HTML report with charts. limit = number of recent videos (default 30).",
    params(["url"], url=P("string"), limit=P("integer")),
    timeout=900,
)
async def analyze_channel(url: str, limit: int = 30, ctx=None) -> str:
    limit = max(5, min(int(limit or 30), 100))
    name, entries = await collect(url, limit, ctx)
    rows = [_row(e) for e in entries]
    if not any(r["views"] for r in rows):
        raise ToolError("Statistika olinmadi (platforma ma'lumot bermadi). Keyinroq urinib ko'ring.")
    a = analyze(rows)
    tips = insights(a)
    platform = "TikTok" if "tiktok" in url else "YouTube" if "youtu" in url or url.startswith("@") else "Video"
    page = await asyncio.to_thread(build_report, name or url, platform, rows, a, tips)
    path = config.WORKSPACE / "hisobotlar" / f"{datetime.now():%Y-%m-%d}-{slug(name or url)}.html"
    path.write_text(page, encoding="utf-8")
    return _summary_text(name or url, a, tips, rows, path)


# ---------------- Instagram (rasmiy API, o'z akkauntingiz) ----------------
IG_API = "https://graph.instagram.com/v27.0"


async def ig_get(path: str, token: str, **params_: Any) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=40) as client:
        r = await client.get(f"{IG_API}/{path.lstrip('/')}", params={**params_, "access_token": token})
    data = r.json()
    if "error" in data:
        raise ToolError(f"Instagram API: {data['error'].get('message')}")
    return data


async def _pick_ig_account(account: str) -> tuple[str, dict[str, Any]]:
    """Qaysi akkaunt: bo'sh = 1-chi; '2' = ikkinchi; yoki username (masalan my.account)."""
    from ..integrations import meta

    accounts = meta.ig_accounts()
    if not accounts:
        raise ToolError("Instagram ulanmagan: Integratsiyalar → Instagram ga access token qo'ying.")
    want = (account or "").strip().lstrip("@").lower()
    if want in ("", "1", "2"):
        acc = accounts[min(int(want or 1), len(accounts)) - 1]
        return acc["token"], await ig_get("me", acc["token"], fields=ME_FIELDS)
    names = []
    for acc in accounts:
        me = await ig_get("me", acc["token"], fields=ME_FIELDS)
        if (me.get("username") or "").lower() == want:
            return acc["token"], me
        names.append("@" + (me.get("username") or "?"))
    raise ToolError(f"@{want} ulanmagan. Ulangan akkauntlar: {', '.join(names)}")


ME_FIELDS = "id,username,name,followers_count,follows_count,media_count"


def _ig_connected() -> bool:
    ig = settings.get("integrations", "instagram") or {}
    return bool((ig.get("access_token") or "").strip() or (ig.get("access_token_2") or "").strip())


@tool(
    "instagram_analysis", "Instagram tahlili",
    "Analyze the user's OWN Instagram professional account via the official API: followers, recent posts/reels "
    "with likes, comments, views, reach, saves, shares; best formats/days; HTML report. Up to two accounts can be "
    "connected: pass account='username' (or '2' for the second); empty = the first/main account.",
    params([], limit=P("integer", "Recent posts, default 30"),
           account=P("string", "Which connected account: username, '1' or '2'. Empty = main account")),
    available=lambda: _ig_connected(), timeout=600,
)
async def instagram_analysis(limit: int = 30, account: str = "", ctx=None) -> str:
    limit = max(5, min(int(limit or 30), 100))
    token, me = await _pick_ig_account(account)
    media: list[dict[str, Any]] = []
    after = None
    while len(media) < limit:
        extra = {"after": after} if after else {}
        page = await ig_get(f"{me['id']}/media", token, fields="id,caption,media_type,media_product_type,like_count,"
                            "comments_count,timestamp,permalink", limit=min(50, limit), **extra)
        media.extend(page.get("data", []))
        after = (page.get("paging") or {}).get("cursors", {}).get("after")
        if not after or not page.get("data"):
            break
    media = media[:limit]
    sem = asyncio.Semaphore(4)

    async def ins(m: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            try:
                data = await ig_get(f"{m['id']}/insights", token, metric="views,reach,saved,shares,total_interactions")
                for item in data.get("data", []):
                    vals = item.get("values") or [{}]
                    m[item["name"]] = vals[0].get("value", item.get("total_value", {}).get("value"))
            except ToolError:
                pass
        return m

    media = await asyncio.gather(*(ins(m) for m in media))
    rows = []
    for m in media:
        ts = datetime.strptime(m["timestamp"][:19], "%Y-%m-%dT%H:%M:%S") if m.get("timestamp") else None
        views = int(m.get("views") or m.get("reach") or 0)
        likes, comments = int(m.get("like_count") or 0), int(m.get("comments_count") or 0)
        kind = "reels" if m.get("media_product_type") == "REELS" else (m.get("media_type") or "post").lower()
        rows.append({"title": (m.get("caption") or "").split("\n")[0][:120] or kind, "url": m.get("permalink", ""),
                     "views": views, "likes": likes, "comments": comments, "duration": 0, "date": ts, "kind": kind,
                     "tags": [], "er": round(100 * (likes + comments) / views, 2) if views else 0.0,
                     "per_day": None, "saved": m.get("saved"), "shares": m.get("shares")})
    a = analyze(rows)
    tips = insights(a)
    followers = me.get("followers_count") or 0
    if followers and a["median_views"]:
        tips.insert(0, f"Obunachilar: {followers:,}; mediana ko'rish obunachilarning {100 * a['median_views'] / followers:.0f}% i.")
    saves = sorted((r for r in rows if r.get("saved")), key=lambda r: -(r["saved"] or 0))[:3]
    if saves:
        tips.append("Eng ko'p saqlangan: " + "; ".join(f"«{r['title'][:40]}» ({r['saved']})" for r in saves))
    name = "@" + (me.get("username") or "instagram")
    page = await asyncio.to_thread(build_report, name, "Instagram", rows, a, tips)
    path = config.WORKSPACE / "hisobotlar" / f"{datetime.now():%Y-%m-%d}-instagram-{slug(name)}.html"
    path.write_text(page, encoding="utf-8")
    return _summary_text(name, a, tips, rows, path)


_ = Counter  # (kelajakdagi kengaytmalar uchun)
