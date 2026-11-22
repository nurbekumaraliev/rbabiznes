"""YouTube kanali (rasmiy YouTube Data API + Analytics API, OAuth orqali, bepul).

Egasi Integratsiyalar sahifasida Google Cloud'dagi OAuth mijoz (Desktop app) client_id/secret ni kiritadi,
«Google bilan kirish» ni bosadi va o'z kanalini tanlaydi. Kalit (refresh token) faqat shu kompyuterda,
data\\youtube-token.json faylida saqlanadi. Parol hech qachon Jarvisga kelmaydi.
"""
from __future__ import annotations

import base64
import contextlib
import contextvars
import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from .. import config, settings

LEGACY_TOKEN_FILE = config.DATA / "youtube-token.json"  # bitta kanalli eski fayl (o'qiladi, ko'chiriladi)
TOKENS_FILE = config.DATA / "youtube-tokens.json"  # {channel_id: {refresh_token, scope, channel_title}}
SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly",
          "https://www.googleapis.com/auth/youtube.force-ssl"]  # tahrirlash: tavsif, pleylist, izoh
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
CHUNK = 8 * 1024 * 1024
NEW = "__new__"  # kirish paytida kanal id si hali noma'lum: access token shu kalit ostida turadi

_pending: dict[str, tuple[str, str, float]] = {}  # state -> (verifier, redirect_uri, vaqt)
_access: dict[str, dict[str, Any]] = {}  # channel_id -> {token, exp}

# Qaysi kanal bilan ishlayotganimiz. ContextVar — global emas, har bir async vazifaning o'ziniki:
# ikkita pipeline bir vaqtda ishlasa ham bir-birining kanalini o'g'irlamaydi.
_active: contextvars.ContextVar[str] = contextvars.ContextVar("youtube_channel", default="")


class YouTubeError(Exception):
    pass


def _cfg() -> dict[str, Any]:
    return settings.get("integrations", "youtube") or {}


CLIENT_FILE = config.DATA / "youtube-client.json"  # zaxira nusxa (sozlamalar fayli qayta yozilsa ham yo'qolmaydi)


def _client() -> tuple[str, str]:
    c = _cfg()
    cid, secret = (c.get("client_id") or "").strip(), (c.get("client_secret") or "").strip()
    if not cid or not secret:
        try:
            saved = json.loads(CLIENT_FILE.read_text(encoding="utf-8"))
            cid, secret = saved.get("client_id", ""), saved.get("client_secret", "")
        except (OSError, json.JSONDecodeError):
            pass
    if not cid or not secret:
        raise YouTubeError("YouTube ulanmagan: Integratsiyalar → YouTube kartasida Client ID va Client secret ni kiriting.")
    return cid, secret


# ---------------- Kanallar ombori ----------------
def _store() -> dict[str, dict[str, Any]]:
    """Barcha ulangan kanallar: {channel_id: {refresh_token, scope, channel_title}}.

    Eski bitta kanalli fayl bo'lsa — bir marta ko'chiriladi. Eski fayl o'chirilmaydi (zaxira bo'lib qoladi).
    """
    try:
        data = json.loads(TOKENS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("refresh_token")}
    except (OSError, json.JSONDecodeError):
        pass
    try:
        old = json.loads(LEGACY_TOKEN_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    cid = (old.get("channel_id") or "").strip()
    if not old.get("refresh_token") or not cid:
        return {}
    moved = {cid: {"refresh_token": old["refresh_token"], "scope": old.get("scope", ""),
                   "channel_title": old.get("channel_title") or "kanal"}}
    _write_store(moved)
    return moved


def _write_store(data: dict[str, dict[str, Any]]) -> None:
    TOKENS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOKENS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(TOKENS_FILE)


def channels() -> list[dict[str, str]]:
    """Ulangan kanallar ro'yxati (interfeys uchun)."""
    return [{"id": cid, "title": rec.get("channel_title") or "kanal"} for cid, rec in _store().items()]


def find_channel(text: str) -> str:
    """Kanalni id yoki nomi bo'yicha topadi (nomi ham, "UC..." ham ishlaydi).

    Topilmasa YouTubeError — jim turib noto'g'ri kanalga yozib yuborgandan ko'ra xato aytgani yaxshi.
    """
    want = (text or "").strip()
    if not want:
        return ""
    st = _store()
    if want in st:
        return want
    low = want.casefold()
    exact = [cid for cid, rec in st.items() if (rec.get("channel_title") or "").casefold() == low]
    if len(exact) == 1:
        return exact[0]
    part = [cid for cid, rec in st.items() if low in (rec.get("channel_title") or "").casefold()]
    if len(part) == 1:
        return part[0]
    names = ", ".join(f"{rec.get('channel_title')}" for rec in st.values()) or "yo'q"
    if part:
        raise YouTubeError(f"«{want}» bir nechta kanalga mos keldi. Ulangan kanallar: {names}")
    raise YouTubeError(f"«{want}» degan ulangan kanal yo'q. Ulangan kanallar: {names}")


def default_channel() -> str:
    """Kanal aniq aytilmaganda ishlatiladigani."""
    st = _store()
    if not st:
        return ""
    want = (_cfg().get("default_channel") or "").strip()
    if want in st:
        return want
    return next(iter(st))


def role_channel(role: str) -> str:
    """Pipeline roli uchun kanal: integrations.youtube.roles = {"longform": "UC...", ...}."""
    roles = _cfg().get("roles") or {}
    cid = (roles.get(role) or "").strip() if isinstance(roles, dict) else ""
    return cid if cid in _store() else default_channel()


def _resolve(channel: str = "") -> str:
    """Aniq berilgan > shu vazifada tanlangan (use) > sozlamadagi > yagona kanal."""
    return (channel or "").strip() or _active.get() or default_channel()


@contextlib.contextmanager
def use(channel: str):
    """Shu blok ichidagi barcha YouTube chaqiruvlari aynan shu kanalga ketadi."""
    tok = _active.set((channel or "").strip())
    try:
        yield
    finally:
        _active.reset(tok)


@contextlib.contextmanager
def use_role(role: str):
    """use(), lekin kanal roli bo'yicha tanlanadi."""
    with use(role_channel(role)):
        yield


def _rec(channel: str = "") -> dict[str, Any]:
    return _store().get(_resolve(channel)) or {}


def connected(channel: str = "") -> bool:
    if channel or _active.get():
        return bool(_rec(channel).get("refresh_token"))
    return bool(_store())


def status_text() -> str:
    chs = channels()
    if not chs:
        return "Ulanmagan"
    cur = default_channel()
    return "Ulangan: " + ", ".join(
        f"{c['title']} ({c['id']})" + (" — asosiy" if c["id"] == cur and len(chs) > 1 else "") for c in chs)


# ---------------- Kirish (OAuth, PKCE) ----------------
def login_url(redirect_uri: str) -> str:
    cid, _ = _client()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    now = time.time()
    for k in [k for k, v in _pending.items() if now - v[2] > 900]:
        _pending.pop(k, None)
    _pending[state] = (verifier, redirect_uri, now)
    return AUTH_URL + "?" + urlencode({
        "client_id": cid, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent select_account", "include_granted_scopes": "true",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })


async def finish_login(code: str, state: str) -> str:
    pending = _pending.pop(state, None)
    if not pending:
        raise YouTubeError("Kirish muddati o'tgan yoki noto'g'ri. Integratsiyalar sahifasidan qayta «Google bilan kirish».")
    verifier, redirect_uri, _ = pending
    cid, secret = _client()
    async with httpx.AsyncClient(timeout=30) as http:
        r = await http.post(TOKEN_URL, data={"code": code, "client_id": cid, "client_secret": secret,
                                             "redirect_uri": redirect_uri, "grant_type": "authorization_code",
                                             "code_verifier": verifier})
    data = r.json()
    if r.status_code != 200 or not data.get("refresh_token"):
        raise YouTubeError(f"Google kalit bermadi: {data.get('error_description') or data.get('error') or r.status_code}")
    # Kalit kimniki ekanini bilish uchun avval kanalni so'raymiz: yangi access token vaqtincha
    # NEW kaliti ostida turadi, shuning uchun refresh token hali kerak emas.
    _access[NEW] = {"token": data["access_token"], "exp": time.time() + int(data.get("expires_in", 3600)) - 60}
    try:
        with use(NEW):
            ch = await my_channel()
    finally:
        got = _access.pop(NEW, None)
    store = _store()
    already = ch["id"] in store
    store[ch["id"]] = {"refresh_token": data["refresh_token"], "scope": data.get("scope", ""),
                       "channel_title": ch["title"]}
    _write_store(store)
    if got:
        _access[ch["id"]] = got
    if len(store) == 1:
        settings.update(["integrations", "youtube"], {"default_channel": ch["id"]})
    return ch["title"] + ("" if already else " (qo'shildi)")


def logout(channel: str = "") -> str:
    """Bitta kanalni uzadi. Kanal aytilmasa — hammasini."""
    store = _store()
    cid = (channel or "").strip()
    if cid:
        rec = store.pop(cid, None)
        if rec is None:
            return "Bunday ulangan kanal yo'q."
        _access.pop(cid, None)
        _write_store(store)
        if (_cfg().get("default_channel") or "") == cid:
            settings.update(["integrations", "youtube"], {"default_channel": next(iter(store), "")})
        return f"{rec.get('channel_title') or cid} uzildi (kalit shu kompyuterdan o'chirildi)."
    _access.clear()
    _write_store({})
    settings.update(["integrations", "youtube"], {"default_channel": ""})
    return "YouTube'dan chiqildi (barcha kanallar kaliti shu kompyuterdan o'chirildi)."


async def _access_token(http: httpx.AsyncClient, channel: str = "") -> str:
    """Shu kanalning access tokeni. Har kanalning kaliti va keshi alohida."""
    cid_key = _resolve(channel)
    if not cid_key:
        raise YouTubeError("YouTube ulanmagan: Integratsiyalar → YouTube → «Google bilan kirish».")
    cached = _access.get(cid_key) or {}
    if cached.get("token") and cached.get("exp", 0) > time.time():
        return cached["token"]
    refresh = (_store().get(cid_key) or {}).get("refresh_token")
    if not refresh:
        raise YouTubeError(f"Bu kanal ulanmagan ({cid_key}): Integratsiyalar → YouTube → «Google bilan kirish».")
    cid, secret = _client()
    r = await http.post(TOKEN_URL, data={"refresh_token": refresh, "client_id": cid, "client_secret": secret,
                                         "grant_type": "refresh_token"})
    data = r.json()
    if r.status_code != 200:
        if data.get("error") == "invalid_grant":
            title = (_store().get(cid_key) or {}).get("channel_title") or cid_key
            raise YouTubeError(f"Google ruxsati bekor bo'lgan ({title}). Integratsiyalar → YouTube → «Google bilan kirish» ni qayta bosing.")
        raise YouTubeError(f"Google xatosi: {data.get('error_description') or data.get('error') or r.status_code}")
    _access[cid_key] = {"token": data["access_token"], "exp": time.time() + int(data.get("expires_in", 3600)) - 60}
    return _access[cid_key]["token"]


async def _get(url: str, **params_: Any) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=40) as http:
        token = await _access_token(http)
        r = await http.get(url, params=params_, headers={"Authorization": f"Bearer {token}"})
    data = r.json() if r.content else {}
    if r.status_code != 200:
        err = (data.get("error") or {}) if isinstance(data, dict) else {}
        raise YouTubeError(f"YouTube xatosi {r.status_code}: {err.get('message') or r.text[:200]}")
    return data


# ---------------- O'qish ----------------
async def my_channel() -> dict[str, Any]:
    data = await _get(f"{API}/channels", part="snippet,statistics,contentDetails,status", mine="true")
    items = data.get("items") or []
    if not items:
        raise YouTubeError("Bu Google akkauntda YouTube kanali topilmadi. Kirishda kanalni (brand akkauntni) tanlang.")
    it = items[0]
    st = it.get("statistics", {})
    return {"id": it["id"], "title": it["snippet"]["title"],
            "subscribers": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0)),
            "views": int(st.get("viewCount", 0)), "videos": int(st.get("videoCount", 0)),
            "uploads": it.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", ""),
            "url": f"https://www.youtube.com/channel/{it['id']}"}


async def recent_videos(uploads: str, limit: int = 10) -> list[dict[str, Any]]:
    if not uploads:
        return []
    try:
        pl = await _get(f"{API}/playlistItems", part="contentDetails", playlistId=uploads, maxResults=min(limit, 50))
    except YouTubeError as exc:
        if "404" in str(exc):  # video yo'q bo'lsa ro'yxat hali yaratilmagan
            return []
        raise
    ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    if not ids:
        return []
    data = await _get(f"{API}/videos", part="snippet,statistics,status,contentDetails", id=",".join(ids))
    out = []
    for v in data.get("items", []):
        s = v.get("statistics", {})
        out.append({"id": v["id"], "title": v["snippet"]["title"], "published": v["snippet"].get("publishedAt", "")[:10],
                    "privacy": v.get("status", {}).get("privacyStatus", ""), "views": int(s.get("viewCount", 0)),
                    "likes": int(s.get("likeCount", 0)), "comments": int(s.get("commentCount", 0)),
                    "url": f"https://youtu.be/{v['id']}"})
    return out


async def analytics(days: int = 28) -> dict[str, Any]:
    end = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
    start = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400 * (days + 1)))
    data = await _get(ANALYTICS, ids="channel==MINE", startDate=start, endDate=end,
                      metrics="views,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost")
    rows = data.get("rows") or [[0, 0, 0, 0, 0]]
    v, minutes, avg, gained, lost = rows[0]
    return {"start": start, "end": end, "views": int(v), "watch_hours": round(minutes / 60, 1),
            "avg_view_seconds": int(avg), "subs_gained": int(gained), "subs_lost": int(lost)}


async def test() -> str:
    ch = await my_channel()
    subs = "yashirin" if ch["subscribers"] is None else ch["subscribers"]
    return f"Ishlayapti: {ch['title']} — obunachi {subs}, video {ch['videos']}, ko'rish {ch['views']}"


# ---------------- Yuklash ----------------
async def upload(path: Path, title: str, description: str = "", tags: list[str] | None = None,
                 privacy: str = "private", category: str = "27", made_for_kids: bool = False,
                 synthetic: bool = True, progress=None, publish_at: str = "",
                 channel: str = "") -> dict[str, Any]:
    """Resumable upload. category 27 = Education. synthetic = AI ovoz/kontent belgisi.

    Kanal shu yerda qotiriladi: yuklash daqiqalab davom etadi, orada tanlov o'zgarib ketmasin.
    """
    with use(_resolve(channel)):
        return await _upload(path, title, description, tags, privacy, category, made_for_kids,
                             synthetic, progress, publish_at)


async def _upload(path: Path, title: str, description: str, tags: list[str] | None,
                  privacy: str, category: str, made_for_kids: bool,
                  synthetic: bool, progress, publish_at: str) -> dict[str, Any]:
    size = path.stat().st_size
    body = {"snippet": {"title": title[:100], "description": description[:5000], "tags": (tags or [])[:30],
                        "categoryId": category, "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": made_for_kids,
                       "containsSyntheticMedia": synthetic}}
    if publish_at:  # rejalashtirilgan chiqish: video yopiq yuklanadi, YouTube o'zi shu vaqtda ochadi
        body["status"].update(privacyStatus="private", publishAt=publish_at)
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, write=300, read=300)) as http:
        token = await _access_token(http)
        r = await http.post(UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"}, json=body,
                            headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Length": str(size),
                                     "X-Upload-Content-Type": "video/*"})
        if r.status_code != 200 or "location" not in r.headers:
            raise YouTubeError(f"Yuklashni boshlab bo'lmadi ({r.status_code}): {r.text[:300]}")
        session = r.headers["location"]
        sent = 0
        with path.open("rb") as f:
            while sent < size:
                chunk = f.read(CHUNK)
                end = sent + len(chunk) - 1
                token = await _access_token(http)
                r = await http.put(session, content=chunk, headers={
                    "Authorization": f"Bearer {token}", "Content-Range": f"bytes {sent}-{end}/{size}"})
                if r.status_code in (200, 201):
                    sent = size
                    break
                if r.status_code != 308:
                    raise YouTubeError(f"Yuklashda xato ({r.status_code}): {r.text[:300]}")
                rng = r.headers.get("range", "")
                sent = int(rng.split("-")[-1]) + 1 if rng else 0
                f.seek(sent)
                if progress:
                    await progress(f"Yuklanmoqda: {sent * 100 // size}%")
    data = r.json()
    return {"id": data["id"], "url": f"https://youtu.be/{data['id']}",
            "studio": f"https://studio.youtube.com/video/{data['id']}/edit",
            "privacy": data.get("status", {}).get("privacyStatus", privacy),
            "publish_at": data.get("status", {}).get("publishAt", "")}


async def set_thumbnail(video_id: str, image: Path, channel: str = "") -> str:
    """Maxsus muqova qo'yadi. Kanal telefon orqali tasdiqlanmagan bo'lsa YouTube rad etadi — sababini qaytaradi."""
    try:
        async with httpx.AsyncClient(timeout=60) as http:
            token = await _access_token(http, channel)
            r = await http.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                                params={"videoId": video_id, "uploadType": "media"}, content=image.read_bytes(),
                                headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"})
    except (OSError, httpx.HTTPError, YouTubeError) as exc:
        return f"xato: {exc}"[:200]
    if r.status_code == 200:
        return "ok"
    try:
        msg = (r.json().get("error") or {}).get("message", "")
    except ValueError:
        msg = r.text[:150]
    return f"rad etildi ({r.status_code}): {msg}"[:200]


# ---------------- Tahrirlash (youtube.force-ssl ruxsati) ----------------
async def _send(method: str, url: str, params_: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=40) as http:
        token = await _access_token(http)
        r = await http.request(method, url, params=params_, json=body, headers={"Authorization": f"Bearer {token}"})
    data = r.json() if r.content else {}
    if r.status_code not in (200, 201):
        err = (data.get("error") or {}) if isinstance(data, dict) else {}
        raise YouTubeError(f"YouTube xatosi {r.status_code}: {err.get('message') or r.text[:200]}")
    return data


async def update_video(video_id: str, title: str | None = None, description: str | None = None,
                       tags: list[str] | None = None) -> dict[str, Any]:
    """Sarlavha/tavsif/teglarni yangilaydi (qolgan maydonlar o'zgarmaydi)."""
    cur = await _get(f"{API}/videos", part="snippet", id=video_id)
    if not cur.get("items"):
        raise YouTubeError(f"Video topilmadi: {video_id}")
    sn = cur["items"][0]["snippet"]
    body = {"id": video_id, "snippet": {"title": (title or sn["title"])[:100], "categoryId": sn.get("categoryId", "27"),
                                        "description": (description if description is not None else sn.get("description", ""))[:5000],
                                        "tags": tags if tags is not None else sn.get("tags", []),
                                        "defaultLanguage": sn.get("defaultLanguage", "en"),
                                        "defaultAudioLanguage": sn.get("defaultAudioLanguage", "en")}}
    return await _send("PUT", f"{API}/videos", {"part": "snippet"}, body)


async def unschedule(video_id: str) -> dict[str, Any]:
    """Rejadagi videoni rejadan oladi: yopiq (private) qoladi, o'z-o'zidan ochilmaydi. O'chirmaydi."""
    cur = await _get(f"{API}/videos", part="status", id=video_id)
    if not cur.get("items"):
        raise YouTubeError(f"Video topilmadi: {video_id}")
    stt = {k: v for k, v in cur["items"][0]["status"].items()
           if k in ("embeddable", "license", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia")}
    stt["privacyStatus"] = "private"
    return await _send("PUT", f"{API}/videos", {"part": "status"}, {"id": video_id, "status": stt})


async def ensure_playlist(title: str, description: str = "") -> str:
    """Shu nomli pleylist bo'lsa id sini qaytaradi, bo'lmasa ochiq pleylist yaratadi."""
    data = await _get(f"{API}/playlists", part="snippet", mine="true", maxResults=50)
    for it in data.get("items") or []:
        if it["snippet"]["title"].strip().lower() == title.strip().lower():
            return it["id"]
    res = await _send("POST", f"{API}/playlists", {"part": "snippet,status"},
                      {"snippet": {"title": title, "description": description, "defaultLanguage": "en"},
                       "status": {"privacyStatus": "public"}})
    return res["id"]


async def add_to_playlist(playlist_id: str, video_id: str) -> bool:
    data = await _get(f"{API}/playlistItems", part="contentDetails", playlistId=playlist_id, maxResults=50)
    if any(i["contentDetails"]["videoId"] == video_id for i in data.get("items") or []):
        return False
    await _send("POST", f"{API}/playlistItems", {"part": "snippet"},
                {"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}})
    return True


# Turkum pleylistlari HAR KANAL UCHUN alohida: bu mavzular aynan shu kanalniki.
# Kanali yo'q bo'lsa — video hech qaysi pleylistga qo'shilmaydi. Noto'g'ri turkumga
# tushgandan ko'ra umuman tushmagani yaxshi.
SERIES_BY_CHANNEL: dict[str, dict[str, tuple[str, str]]] = {}


def series_map(channel: str = "") -> dict[str, tuple[str, str]]:
    """Shu kanalning turkum pleylistlari.

    Avval kanal profillaridan qidiriladi (yt_channels — yangi kanal qo'shilsa
    faqat o'sha yerga yoziladi), topilmasa shu fayldagi ro'yxatdan.
    """
    cid = _resolve(channel)
    try:
        from .. import yt_channels

        for c in yt_channels.ALL.values():
            if c.series and yt_channels.channel_id(c) == cid:
                return c.series
    except Exception:  # noqa: BLE001 — profil tizimi bo'lmasa eski ro'yxat bilan ishlaymiz
        pass
    return SERIES_BY_CHANNEL.get(cid, {})


def series_of(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ("bridge", "gertie", "viaduct")):
        return "bridge"
    if any(k in t for k in ("dam", "flood", "reservoir")):
        return "dam"
    return "building"


async def file_video(video_id: str, kind: str, channel: str = "") -> str:
    """Videoni shu kanalning turkum pleylistiga qo'shadi.

    Kanalda bunday turkum belgilanmagan bo'lsa — hech narsa qilmaydi (boshqa kanalning
    pleylistiga qo'shib yubormaydi). Xato bo'lsa sababini qaytaradi, yuklashni to'xtatmaydi.
    """
    with use(_resolve(channel)):
        series = series_map()
        if kind not in series:
            return ""  # bu kanalda turkum yo'q — pleylistsiz qoladi, bu xato emas
        try:
            title, desc = series[kind]
            pid = await ensure_playlist(title, desc)
            await add_to_playlist(pid, video_id)
            return title
        except (YouTubeError, httpx.HTTPError) as exc:
            return f"pleylist xatosi: {exc}"[:150]


async def comment_threads(video_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Video ostidagi izohlar. Har biri: id, muallif, matn, layk, bizning javobimiz bor-yo'qligi."""
    try:
        data = await _get(f"{API}/commentThreads", part="snippet,replies", videoId=video_id,
                          maxResults=max(1, min(limit, 100)), order="time", textFormat="plainText")
    except YouTubeError as exc:
        if "disabled" in str(exc).lower() or "404" in str(exc):
            return []        # izohlar yopiq yoki video yo'q
        raise
    out = []
    for it in data.get("items") or []:
        top = it["snippet"]["topLevelComment"]
        sn = top["snippet"]
        replies = [r["snippet"] for r in (it.get("replies") or {}).get("comments", [])]
        out.append({"id": top["id"],
                    "author": sn.get("authorDisplayName", ""),
                    "author_id": (sn.get("authorChannelId") or {}).get("value", ""),
                    "text": sn.get("textOriginal", ""),
                    "likes": int(sn.get("likeCount") or 0),
                    "published": sn.get("publishedAt", ""),
                    "reply_count": int(it["snippet"].get("totalReplyCount") or 0),
                    "reply_authors": [r.get("authorChannelId", {}).get("value", "") for r in replies]})
    return out


async def reply_to_comment(parent_id: str, text: str) -> dict[str, Any]:
    """Izohga javob yozadi (kanal nomidan)."""
    return await _send("POST", f"{API}/comments", {"part": "snippet"},
                       {"snippet": {"parentId": parent_id, "textOriginal": text[:9000]}})
