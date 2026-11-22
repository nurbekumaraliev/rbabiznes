"""API sinovi (soxta AI): matn/fayldan ma'lumot ajratish, rasm yuklash, kontent reja, marketing amallari."""
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
tmp = Path(tempfile.mkdtemp(prefix="rba-api-"))
from jarvis import config  # noqa: E402

config.DATA = tmp / "data"
config.WORKSPACE = tmp / "ws"
for d in (config.DATA, config.WORKSPACE):
    d.mkdir(parents=True)
from jarvis import business, settings  # noqa: E402

settings.PATH = config.DATA / "settings.json"
business.PATH = config.DATA / "business.json"
business.DIR = config.DATA / "biznes"
business.KB_FILE = business.DIR / "bilim.md"
business.FILES = business.DIR / "fayllar"
import jarvis.seller as sm  # noqa: E402

sm.DB_PATH = config.DATA / "seller.db"
sm.init_db()
from jarvis import api_biznes, crm, finance, growth, tools  # noqa: E402
from jarvis.llm import ChatResult, router  # noqa: E402

growth.QUEUE = business.DIR / "kontent.json"
crm.init_db()
finance.init_db()
tools.load_all()
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

app = FastAPI()
app.include_router(api_biznes.router)
ok = True


def check(name, cond, extra=""):
    global ok
    ok = ok and bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f" — {extra}" if extra else ""))


async def fake_chat(messages, tool_schemas=None, **kw):
    text = messages[0]["content"] + "\n" + messages[-1]["content"]
    if "ajratib oluvchi" in text:
        return ChatResult(json.dumps({"name": "Oltin Non", "phone": "+998 71 200 00 00", "address": "Yunusobod 4",
                                      "products": [{"name": "Patir", "price": "8 000 so'm", "desc": ""},
                                                   {"name": "Somsa", "price": "7 000 so'm", "desc": "go'shtli"}],
                                      "faq": [{"q": "Yetkazib berasizmi?", "a": "Ha, shahar ichida."}]}), [], "fake", "fake")
    if "kontent-menejersan" in text:
        return ChatResult(json.dumps({"posts": [{"day": 1, "kind": "video", "topic": "Issiq patir", "hook": "Hidini sezdingizmi?", "caption": "Issiq patir #non"},
                                                {"day": 1, "kind": "video", "topic": "Somsa", "hook": "Tushlikka nima?", "caption": "Somsa #somsa"},
                                                {"day": 3, "kind": "video", "topic": "Ertalabki non", "hook": "6:00 da tayyor", "caption": "Non"}]}), [], "fake", "fake")
    if "marketologisan" in text:
        return ChatResult(json.dumps({"content_pillars": ["Mahsulot", "Jarayon"], "hooks": ["a"], "objections": [{"objection": "qimmat", "answer": "yangi pishgan"}],
                                      "ad_angles": ["x"], "ideal_customer": "oilalar"}), [], "fake", "fake")
    return ChatResult("ok", [], "fake", "fake")


router.chat = fake_chat


async def fake_providers(*a, **k):
    return [object()]


router.providers = fake_providers
c = TestClient(app)
r = c.get("/api/business")
check("GET /api/business (toza o'rnatish)", r.status_code == 200 and r.json()["profile"]["onboarded"] is False)
check("sohalar katalogi", len(r.json()["catalog"]["sectors"]) == 12)
r = c.post("/api/business/save", json={"values": {"sector": "food", "language": "ru", "ads": {"daily_budget": "7"}, "channels": ["instagram"]}})
p = r.json()["profile"]
check("saqlash: til ru, byudjet son", r.status_code == 200 and p["language"] == "ru" and p["ads"]["daily_budget"] == 7, str(p["ads"]))
check("ichki sozlamalar saqlanib qoldi (ads.currency)", p["ads"].get("currency") == "USD")
r = c.post("/api/business/import", json={"text": "Oltin Non nonvoyxonasi. Patir 8 000 so'm, somsa 7 000 so'm. Yunusobod 4. Tel +998 71 200 00 00"})
j = r.json()
check("matndan import", r.status_code == 200 and j["found"]["products"] == 2 and j["profile"]["name"] == "Oltin Non", str(j.get("found")))
check("bilim bazasiga tushdi", "8 000" in business.knowledge_base() and "Yetkazib berasizmi" in business.knowledge_base())
r = c.post("/api/business/upload", files={"file": ("narxlar.txt", io.BytesIO("Lavash 12 000 so'm".encode()), "text/plain")})
check("matn fayl yuklash", r.status_code == 200 and r.json()["kind"] == "doc", r.text[:120])
from PIL import Image  # noqa: E402

buf = io.BytesIO()
Image.new("RGB", (400, 600), (200, 150, 90)).save(buf, "JPEG")
r = c.post("/api/business/upload", files={"file": ("patir rasmi.jpg", io.BytesIO(buf.getvalue()), "image/jpeg")})
check("rasm yuklash → media", r.status_code == 200 and r.json()["kind"] == "media" and r.json()["media"], r.text[:120])
r = c.post("/api/business/upload", files={"file": ("virus.exe", io.BytesIO(b"MZ"), "application/octet-stream")})
check("noma'lum fayl turi rad etiladi", r.status_code == 400)
r = c.post("/api/business/upload", files={"file": ("..\\..\\evil.txt", io.BytesIO(b"x" * 30), "text/plain")})
check("fayl nomi tozalanadi (papkadan chiqmaydi)", not (tmp / "evil.txt").exists() and not (config.DATA / "evil.txt").exists())
r = c.post("/api/business/save", json={"values": {}, "finish": True})
check("ishga tushirish", r.status_code == 200 and r.json()["profile"]["onboarded"] is True and len(r.json()["agents"]) >= 20, str(len(r.json()["agents"])))
ag = {a["id"] for a in r.json()["agents"]}
check("taom sohasi agentlari (buyurtma, yetkazish) + instagram", {"buyurtma", "yetkazish", "instagram"} <= ag)
r = c.post("/api/marketing/plan", json={"days": 7})
q = growth.items()
check("kontent reja: har kuni bittadan post", r.json().get("ok") and len(q) >= 3 and len({i["day"] for i in q}) == len(q), str([i["day"] for i in q]))
r = c.post("/api/marketing/skip", json={"id": q[0]["id"]})
check("postni bekor qilish", growth.find(q[0]["id"])["status"] == "skipped")
r = c.post("/api/marketing/publish", json={"id": q[1]["id"]})
check("yasalmagan postni joylab bo'lmaydi", r.json()["ok"] is False, r.json()["message"][:60])
r = c.post("/api/marketing/ad_resume", json={"campaign_id": "999"})
check("noma'lum kampaniyani yoqib bo'lmaydi", r.json()["ok"] is False)
r = c.get("/api/marketing")
check("GET /api/marketing", r.status_code == 200 and "queue" in r.json())
r = c.get("/api/finance")
check("GET /api/finance", r.status_code == 200 and r.json()["summary"]["income"] == 0)
r = c.post("/api/finance/add", json={"kind": "expense", "amount": -5})
check("manfiy summa rad etiladi", r.status_code == 400)
r = c.get("/api/crm")
check("GET /api/crm", r.status_code == 200 and len(r.json()["stages"]) == 7)
r = c.get("/widget.js")
check("widget.js", r.status_code == 200 and "rba-chat" in r.text)
r = c.get("/widget?token=x")
check("vidjet o'chiq bo'lsa sahifa ochilmaydi", r.status_code == 403)
print("\nNATIJA:", "HAMMASI O'TDI" if ok else "XATO BOR")
shutil.rmtree(tmp, ignore_errors=True)
