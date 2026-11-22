"""Qayta aloqa sinovi: kunduzi jim qolgan mijozga yoziladi, 24 soatlik oyna va chegaralar ishlaydi."""
import asyncio
import datetime as real_dt
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
tmp = Path(tempfile.mkdtemp(prefix="rba-fu-"))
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
import jarvis.seller as sm  # noqa: E402

sm.DB_PATH = config.DATA / "seller.db"
sm.init_db()
from jarvis import crm, finance, tools  # noqa: E402
from jarvis.llm import ChatResult, router  # noqa: E402

crm.init_db()
finance.init_db()
tools.load_all()
NOON = real_dt.datetime.now().replace(hour=13, minute=0, second=0, microsecond=0)
NIGHT = [False]


class FakeDT(real_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return NOON.replace(hour=23) if NIGHT[0] else NOON


crm.datetime = FakeDT
ok = True


def check(name, cond, extra=""):
    global ok
    ok = ok and bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f" — {extra}" if extra else ""))


async def main():
    business.save({"onboarded": True, "name": "Sinov", "sector": "retail"})
    business.apply()

    async def fake_chat(messages, tool_schemas=None, **kw):
        return ChatResult("Yana bir savolingiz bormi? Rangini tanlab beraymi?", [], "fake", "fake")

    router.chat = fake_chat

    async def no_notify(text):
        return True

    sm.tg.notify_owner = no_notify
    s = sm.seller
    sent = {"telegram": [], "instagram": []}

    async def tg_send(ext, text):
        sent["telegram"].append((ext, text))

    async def ig_send(ext, text):
        sent["instagram"].append((ext, text))

    s.senders.update({"telegram": tg_send, "instagram": ig_send})
    for ch in ("telegram", "instagram", "telegram_user"):
        settings.update(["integrations", ch], {"seller_enabled": True})
    old = (NOON - real_dt.timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S")
    fresh = (NOON - real_dt.timedelta(hours=21)).strftime("%Y-%m-%d %H:%M:%S")

    def seed(channel, ext, ts_customer, ts_bot):
        c = sm.upsert_customer(channel, ext, name=ext)
        crm.ensure_deal(c)
        crm.advance(c["id"], "talk")
        with sm._db() as con:
            con.execute("INSERT INTO messages(customer_id, role, text, ts) VALUES(?,?,?,?)", (c["id"], "customer", "Narxi?", ts_customer))
            con.execute("INSERT INTO messages(customer_id, role, text, ts) VALUES(?,?,?,?)", (c["id"], "bot", "50 000 so'm", ts_bot))
        return c

    a = seed("telegram", "tg-old", old, old)          # 30 soat jim — yozish mumkin
    b = seed("instagram", "ig-old", old, old)          # Instagram, 30 soat — 24 soatlik oyna yopilgan, YOZILMAYDI
    c = seed("instagram", "ig-fresh", fresh, fresh)    # Instagram, 21 soat — oyna ochiq, yoziladi
    d = seed("telegram_user", "pers", old, old)        # shaxsiy akkaunt — o'zi birinchi yozmaydi
    recent = (NOON - real_dt.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    e = seed("telegram", "tg-recent", recent, recent)  # 2 soat oldin — hali erta

    due = {x["customer_id"] for x in crm.followup_due()}
    check("Telegram 30 soat → ro'yxatda", a["id"] in due)
    check("Instagram 30 soat → ro'yxatda EMAS (24 soat qoidasi)", b["id"] not in due)
    check("Instagram 21 soat → ro'yxatda", c["id"] in due)
    check("Shaxsiy Telegram → ro'yxatda EMAS", d["id"] not in due)
    check("2 soat oldingi suhbat → ro'yxatda EMAS", e["id"] not in due)
    done = await crm.run_followups(limit=10)
    check("2 ta qayta xabar yuborildi", len(done) == 2 and len(sent["telegram"]) == 1 and len(sent["instagram"]) == 1, str(done))
    check("hisoblagich oshdi", crm.open_deal(a["id"])["followups"] == 1)
    # ikkinchi marta: oxirgi xabar endi yangi (hozir) — qayta yozilmaydi
    check("darhol takror yozmaydi", not (await crm.run_followups(limit=10)))
    # chegaraga yetkazamiz: 2 marta yozilgan mijozga boshqa yozilmaydi
    with sm._db() as con:
        con.execute("UPDATE deals SET followups=2 WHERE customer_id=?", (a["id"],))
        con.execute("UPDATE messages SET ts=? WHERE customer_id=?", (old, a["id"]))
    check("2 martadan keyin yozmaydi", a["id"] not in {x["customer_id"] for x in crm.followup_due()})
    # 5 kundan ko'p jim + hamma urinish tugagan → yo'qotildi
    very_old = (NOON - real_dt.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    with sm._db() as con:
        con.execute("UPDATE messages SET ts=? WHERE customer_id=?", (very_old, a["id"]))
    n = crm.stale_to_lost()
    dl = crm.board("lost")
    check("7 kun jim → «yo'qotildi» (sabab bilan)", n == 1 and dl and dl[0]["lost_reason"] == "javob bermadi", f"{n}")
    # tunda yozmaydi
    NIGHT[0] = True
    with sm._db() as con:
        con.execute("UPDATE deals SET followups=0, stage='talk' WHERE customer_id=?", (a["id"],))
    check("tunda (23:00) hech kimga yozmaydi", not crm.followup_due())
    print("\nNATIJA:", "HAMMASI O'TDI" if ok else "XATO BOR")


try:
    asyncio.run(main())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
