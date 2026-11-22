"""Internet vositalari: qidiruv, sahifa o'qish, valyuta kursi, ob-havo (hammasi bepul, kalitsiz)."""
from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

from . import P, ToolError, params, tool

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/130.0 Safari/537.36"}


def _search(query: str, max_results: int, kind: str, region: str) -> list[dict[str, Any]]:
    from ddgs import DDGS

    ddgs = DDGS()
    if kind == "news":
        return list(ddgs.news(query, region=region, max_results=max_results))
    return list(ddgs.text(query, region=region, max_results=max_results))


@tool(
    "web_search", "Internetda qidirish",
    "Search the web (DuckDuckGo). kind='news' for fresh news. Returns titles, links and snippets. "
    "Then use fetch_url to read a page fully.",
    params(["query"], query=P("string"), kind=P("string", enum=["web", "news"]),
           max_results=P("integer"), region=P("string", "e.g. wt-wt, ru-ru, us-en")),
    timeout=40,
)
async def web_search(query: str, kind: str = "web", max_results: int = 8, region: str = "wt-wt", ctx=None) -> str:
    try:
        rows = await asyncio.to_thread(_search, query, max(1, min(int(max_results or 8), 20)), kind, region)
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"Qidiruv ishlamadi: {exc}") from exc
    if not rows:
        return "Natija topilmadi."
    out = []
    for i, r in enumerate(rows, 1):
        url = r.get("href") or r.get("url") or r.get("link") or ""
        date = f" ({r['date']})" if r.get("date") else ""
        out.append(f"{i}. {r.get('title', '')}{date}\n   {url}\n   {r.get('body', '')[:300]}")
    return "\n".join(out)


def html_to_text(html: str) -> tuple[str, str]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title else ""
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    lines = []
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "li", "td", "th", "pre", "blockquote"]):
        text = el.get_text(" ", strip=True)
        if not text:
            continue
        if el.name in ("h1", "h2", "h3", "h4"):
            text = "## " + text
        elif el.name == "li":
            text = "- " + text
        lines.append(text)
    text = "\n".join(dict.fromkeys(lines)) or main.get_text("\n", strip=True)
    return title, re.sub(r"\n{3,}", "\n\n", text)


@tool(
    "fetch_url", "Sahifani o'qish",
    "Download a web page (or JSON/text API) and return its readable text.",
    params(["url"], url=P("string"), max_chars=P("integer")),
    timeout=45,
)
async def fetch_url(url: str, max_chars: int = 15000, ctx=None) -> str:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=25, headers=UA) as client:
            r = await client.get(url)
    except httpx.HTTPError as exc:
        raise ToolError(f"Sahifani ochib bo'lmadi: {exc}") from exc
    ctype = r.headers.get("content-type", "")
    if r.status_code >= 400:
        raise ToolError(f"Sahifa xato qaytardi: HTTP {r.status_code}")
    if "html" in ctype:
        title, text = await asyncio.to_thread(html_to_text, r.text)
        text = f"# {title}\n{text}"
    else:
        text = r.text
    limit = max(1000, min(int(max_chars or 15000), 60000))
    return text[:limit] + ("\n…(qisqartirildi)" if len(text) > limit else "")


@tool(
    "currency_rates", "Valyuta kursi",
    "Official Central Bank of Uzbekistan exchange rates (UZS) for today. codes e.g. ['USD','EUR','RUB'].",
    params([], codes=P("array", items={"type": "string"})),
    timeout=25,
)
async def currency_rates(codes: list[str] | None = None, ctx=None) -> str:
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get("https://cbu.uz/uz/arkhiv-kursov-valyut/json/")
    r.raise_for_status()
    want = {c.upper() for c in (codes or ["USD", "EUR", "RUB", "KZT", "CNY"])}
    rows = [x for x in r.json() if x.get("Ccy") in want]
    if not rows:
        raise ToolError("Bunday valyuta topilmadi.")
    return "\n".join(
        f"1 {x['Ccy']} = {x['Rate']} so'm (o'zgarish {x['Diff']}), sana {x['Date']}" for x in rows
    ) + "\nManba: O'zbekiston Markaziy banki (cbu.uz)"


WMO = {0: "ochiq osmon", 1: "asosan ochiq", 2: "qisman bulutli", 3: "bulutli", 45: "tuman", 48: "qirov tumani",
       51: "yengil shivalama", 53: "shivalama", 55: "kuchli shivalama", 61: "yengil yomg'ir", 63: "yomg'ir",
       65: "kuchli yomg'ir", 66: "muzli yomg'ir", 71: "yengil qor", 73: "qor", 75: "kuchli qor",
       77: "qor donalari", 80: "jala", 81: "kuchli jala", 82: "juda kuchli jala", 85: "qor jala",
       86: "kuchli qor jala", 95: "momaqaldiroq", 96: "do'l bilan momaqaldiroq", 99: "kuchli do'l"}


@tool(
    "weather", "Ob-havo",
    "Current weather and forecast for a city (default Tashkent). days 1..7.",
    params([], city=P("string"), days=P("integer")),
    timeout=25,
)
async def weather(city: str = "Tashkent", days: int = 3, ctx=None) -> str:
    async with httpx.AsyncClient(timeout=15) as client:
        g = await client.get("https://geocoding-api.open-meteo.com/v1/search",
                             params={"name": city, "count": 1, "language": "en"})
        res = (g.json().get("results") or [])
        if not res:
            raise ToolError(f"Shahar topilmadi: {city}")
        loc = res[0]
        w = await client.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": loc["latitude"], "longitude": loc["longitude"], "timezone": "auto",
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": max(1, min(int(days or 3), 7)),
        })
    data = w.json()
    cur = data["current"]
    lines = [f"{loc['name']}: hozir {cur['temperature_2m']}°C (his qilinishi {cur['apparent_temperature']}°C), "
             f"{WMO.get(cur['weather_code'], '')}, namlik {cur['relative_humidity_2m']}%, "
             f"shamol {cur['wind_speed_10m']} km/soat"]
    d = data["daily"]
    for i, day in enumerate(d["time"]):
        lines.append(f"{day}: {d['temperature_2m_min'][i]}…{d['temperature_2m_max'][i]}°C, "
                     f"{WMO.get(d['weather_code'][i], '')}, yog'in ehtimoli {d['precipitation_probability_max'][i]}%")
    return "\n".join(lines)
