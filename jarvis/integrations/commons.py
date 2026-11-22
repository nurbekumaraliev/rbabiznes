"""Erkin litsenziyali rasmlar: avval Wikimedia Commons (haqiqiy tarixiy suratlar), keyin Openverse.

Faqat tijoriy foydalanish va o'zgartirishga ruxsat berilgan litsenziyalar (Public domain, CC0, CC BY,
CC BY-SA) olinadi — monetizatsiyali kanalda ham ishlatish mumkin. Muallif va litsenziya qaytariladi,
video tavsifiga «Image credits» sifatida yoziladi.

Wikimedia qoidasi so'rovda aloqa manzilini talab qiladi — egasining roziligi bilan (2026-11-19) kanalning
ochiq havolasi User-Agent'ga yozilgan. Boshqa shaxsiy ma'lumot yuborilmaydi.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import httpx

OPENVERSE = "https://api.openverse.org/v1/images/"
COMMONS = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "JarvisShorts/1.0 (https://www.youtube.com/@YourChannel) httpx"}
PAUSE = 1.2
OK_LICENSE = re.compile(r"public domain|^pd\b|^pd-|cc0|cc[ -]by(?![ -]?nc)(?![ -]?nd)", re.I)


async def _get(http: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
    """429/5xx bo'lsa kutib qayta urinadi."""
    r = None
    for attempt in range(4):
        await asyncio.sleep(PAUSE)
        r = await http.get(url, **kw)
        if r.status_code not in (429, 500, 502, 503, 504):
            r.raise_for_status()
            return r
        wait = float(r.headers.get("retry-after") or 0) or 5 * 2 ** attempt
        await asyncio.sleep(min(wait, 60))
    assert r is not None
    r.raise_for_status()
    return r


def _clean(html: str) -> str:
    import html as _html

    text = _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or ""))).strip()
    if text.lower().startswith("unknown author"):
        return "Unknown author"
    return text[:80]


async def search_commons(query: str, limit: int = 10) -> list[dict[str, Any]]:
    params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
              "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": limit, "prop": "imageinfo",
              "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 1600}
    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as http:
        r = await _get(http, COMMONS, params=params)
    pages = (r.json().get("query") or {}).get("pages") or {}
    out = []
    for p in sorted(pages.values(), key=lambda x: x.get("index", 99)):
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not OK_LICENSE.search(lic) or info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if min(info.get("width", 0), info.get("height", 0)) < 450:
            continue
        out.append({"title": p.get("title", "").removeprefix("File:").rsplit(".", 1)[0],
                    "url": info.get("thumburl") or info.get("url"), "page": info.get("descriptionurl", ""),
                    "license": lic, "author": _clean((meta.get("Artist") or {}).get("value", "")) or "Unknown",
                    "id": "wm:" + str(p.get("pageid"))})
    return out


async def article_images(wiki: str, limit: int = 50) -> list[dict[str, Any]]:
    """Wikipedia maqolasining o'zidagi rasmlar — mavzuga eng mos (o'sha ko'prik/bino/odamlar)."""
    params = {"action": "query", "format": "json", "generator": "images", "titles": wiki, "redirects": 1,
              "gimlimit": limit, "prop": "imageinfo", "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 1600}
    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as http:
        r = await _get(http, "https://en.wikipedia.org/w/api.php", params=params)
    out = []
    for p in ((r.json().get("query") or {}).get("pages") or {}).values():
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        title = p.get("title", "").split(":", 1)[-1].rsplit(".", 1)[0]
        if not OK_LICENSE.search(lic) or info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if min(info.get("width", 0), info.get("height", 0)) < 450 or re.search(r"logo|icon|flag|map|seal|coat", title, re.I):
            continue
        out.append({"title": title, "url": info.get("thumburl") or info.get("url"),
                    "page": info.get("descriptionurl", ""), "license": lic,
                    "author": _clean((meta.get("Artist") or {}).get("value", "")) or "Unknown",
                    "id": "wm:" + str(p.get("pageid") if p.get("pageid", -1) > 0 else title)})
    return out


async def download(item: dict[str, Any], dest: Path) -> dict[str, Any] | None:
    async with httpx.AsyncClient(timeout=60, headers=HEADERS, follow_redirects=True) as http:
        try:
            r = await _get(http, item["url"])
        except httpx.HTTPError:
            return None
    if not r.headers.get("content-type", "").startswith("image/") or len(r.content) < 15_000:
        return None
    path = dest.with_suffix(".png" if "png" in r.headers.get("content-type", "") else ".jpg")
    path.write_bytes(r.content)
    return {**item, "path": str(path)}


async def search_openverse(query: str, limit: int = 12) -> list[dict[str, Any]]:
    params = {"q": query, "license_type": "commercial,modification", "page_size": limit, "mature": "false"}
    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as http:
        r = await _get(http, OPENVERSE, params=params)
    out = []
    keys = [w for w in re.findall(r"[a-z]+", query.lower()) if len(w) > 3]
    for x in r.json().get("results") or []:
        if x.get("source") == "wikimedia" or min(x.get("width") or 0, x.get("height") or 0) < 450:
            continue
        # mavzuga moslik: so'rovdagi so'zlarning kamida yarmi sarlavha yoki teglarda bo'lsin
        hay = (x.get("title") or "").lower() + " " + " ".join(t.get("name", "") for t in x.get("tags") or []).lower()
        if keys and sum(k in hay for k in keys) * 2 < len(keys):
            continue
        lic = f"CC {x.get('license', '').upper()} {x.get('license_version') or ''}".strip()
        if x.get("license") in ("cc0", "pdm"):
            lic = "Public domain" if x["license"] == "pdm" else "CC0"
        out.append({"title": x.get("title") or "Untitled", "url": x.get("url"),
                    "page": x.get("foreign_landing_url") or "", "license": lic,
                    "author": (x.get("creator") or "Unknown")[:80], "id": "ov:" + str(x.get("id"))})
    return out


async def search(query: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for fn in (search_commons, search_openverse):
        try:
            out += await fn(query)
        except (httpx.HTTPError, ValueError):
            continue
    return out


async def fetch(query: str, dest: Path, skip: set[str] | None = None) -> dict[str, Any] | None:
    """Birinchi mos rasmni yuklab oladi. skip — shu videoda allaqachon ishlatilganlar (id)."""
    skip = skip or set()
    results = await search(query)
    async with httpx.AsyncClient(timeout=60, headers=HEADERS, follow_redirects=True) as http:
        for item in results:
            if item["id"] in skip or not item["url"]:
                continue
            try:
                r = await _get(http, item["url"])
            except httpx.HTTPError:
                continue
            if not r.headers.get("content-type", "").startswith("image/") or len(r.content) < 15_000:
                continue
            path = dest.with_suffix(".png" if "png" in r.headers.get("content-type", "") else ".jpg")
            path.write_bytes(r.content)
            return {**item, "path": str(path)}
    return None


# ---------------- arxiv video lavhalari (Wikimedia Commons, erkin litsenziya) ----------------
STOP_WORDS = {"the", "and", "of", "collapse", "disaster", "failure", "bridge", "dam", "building", "video", "film"}


async def search_videos(query: str, max_seconds: float = 600) -> list[dict[str, Any]]:
    params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
              "gsrsearch": f"{query} filetype:video", "gsrlimit": 10, "prop": "videoinfo",
              "viprop": "url|size|mime|extmetadata|derivatives"}
    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as http:
        r = await _get(http, COMMONS, params=params)
    keys = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2 and w not in STOP_WORDS]
    out = []
    for p in sorted(((r.json().get("query") or {}).get("pages") or {}).values(), key=lambda x: x.get("index", 99)):
        vi = (p.get("videoinfo") or [{}])[0]
        meta = vi.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        dur = float(vi.get("duration") or 0)
        title = p.get("title", "").removeprefix("File:")
        if not OK_LICENSE.search(lic) or not 8 <= dur <= max_seconds:
            continue
        if keys and not any(k in title.lower() for k in keys):  # mavzuga aloqasiz (matbuot anjumani va h.k.)
            continue
        ders = {d.get("transcodekey"): d.get("src") for d in vi.get("derivatives") or []}
        src = (ders.get("720p.vp9.webm") or ders.get("480p.vp9.webm") or ders.get("360p.mpeg4.mov")
               or ders.get("240p.vp9.webm"))
        if not src:
            continue
        out.append({"title": title.rsplit(".", 1)[0], "url": src, "page": vi.get("descriptionurl", ""),
                    "license": lic, "author": _clean((meta.get("Artist") or {}).get("value", "")) or "Unknown",
                    "id": "wv:" + str(p.get("pageid")), "duration": dur, "kind": "video"})
    return out


async def fetch_video(query: str, dest: Path, skip: set[str] | None = None) -> dict[str, Any] | None:
    """Mavzuga mos birinchi erkin litsenziyali arxiv videoni yuklab oladi (720p/480p)."""
    skip = skip or set()
    try:
        results = await search_videos(query)
    except (httpx.HTTPError, ValueError):
        return None
    async with httpx.AsyncClient(timeout=300, headers=HEADERS, follow_redirects=True) as http:
        for item in results:
            if item["id"] in skip:
                continue
            try:
                r = await _get(http, item["url"])
            except httpx.HTTPError:
                continue
            if len(r.content) < 100_000:
                continue
            path = dest.with_suffix(".mov" if item["url"].endswith(".mov") else ".webm")
            path.write_bytes(r.content)
            return {**item, "path": str(path)}
    return None


def best_shots(path: str, want: int = 6, min_len: float = 3.0) -> list[tuple[float, float]]:
    """PySceneDetect: videodagi alohida kadrlarni (shot) topadi; eng uzunlari — eng mazmunli lavhalar."""
    try:
        from scenedetect import ContentDetector, detect
    except ImportError:
        return []
    try:
        scenes = detect(path, ContentDetector(threshold=27.0))
    except Exception:  # noqa: BLE001
        return []
    shots = [(s.get_seconds(), e.get_seconds()) for s, e in scenes if e.get_seconds() - s.get_seconds() >= min_len]
    if not shots:
        return []
    shots.sort(key=lambda x: x[1] - x[0], reverse=True)
    return sorted(shots[:want])
