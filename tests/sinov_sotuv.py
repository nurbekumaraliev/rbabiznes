"""Sotuv oqimi sinovi (soxta AI bilan): mijoz yozadi → bitim → buyurtma → to'lov → nazorat → tasdiq → sotildi.
Alohida vaqtinchalik data papkada ishlaydi."""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
tmp = Path(tempfile.mkdtemp(prefix="rba-flow-"))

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

import jarvis.seller as seller_mod  # noqa: E402

seller_mod.DB_PATH = config.DATA / "seller.db"
seller_mod.init_db()
from jarvis import crm, finance, office, tools  # noqa: E402
from jarvis.llm import ChatResult, ToolCall, router  # noqa: E402

crm.init_db()
finance.init_db()
tools.load_all()
ok = True


def check(name, cond, extra=""):
    global ok
    ok = ok and bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f" — {extra}" if extra else ""))


async def main():
    # 1) Tanishuv
    business.save({"onboarded": True, "name": "Sinov Do'kon", "sector": "retail", "about": "Telefon aksessuarlari",
                   "phone": "+998900000000", "payment": "Click, naqd", "daily_inquiries": "120",
                   "products": [{"name": "G'ilof", "price": "50 000 so'm"}],
                   "channels": ["telegram", "instagram", "tiktok"], "ads": {"daily_budget": 5},
                   "finance": {"owner_confirms_payment": True, "max_discount_percent": 10}})
    res = business.apply()
    check("profil qo'llandi", res["kb_chars"] > 100 and res["agents"] >= 20, str(res))
    check("3 ta sotuvchi (120 murojaat/kun)", res["sellers"] == 3 and "sotuvchi3" in office.AGENTS)
    check("soha agentlari (ombor, yetkazish)", "ombor" in office.AGENTS and "yetkazish" in office.AGENTS)
    check("soha bo'lmagan agent yo'q (bron)", "bron" not in office.AGENTS)
    check("bilim bazasida narx bor", "50 000" in business.knowledge_base())
    check("yo'q agent ishi rahbarga tushadi", office.agent_for_tool("crm_followups") in office.AGENTS)

    # 2) Soxta AI: 1-xabar → javob; 2-xabar → create_lead; 3-xabar → payment_reported
    script = []

    async def fake_chat(messages, tool_schemas=None, **kw):
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        if messages[-1]["role"] == "tool":
            return ChatResult("Rahmat! Qabul qildik.", [], "fake", "fake")
        script.append(last_user)
        if "olaman" in last_user:
            return ChatResult("", [ToolCall("c1", "create_lead", json.dumps(
                {"name": "Ali", "phone": "+998901112233", "products": "G'ilof x2", "amount": 100000}))], "fake", "fake")
        if "to'ladim" in last_user:
            return ChatResult("", [ToolCall("c2", "payment_reported", json.dumps(
                {"amount": 80000, "method": "Click"}))], "fake", "fake")
        return ChatResult("Assalomu alaykum! G'ilof 50 000 so'm.", [], "fake", "fake")

    router.chat = fake_chat
    notes = []

    async def fake_notify(text):
        notes.append(text)
        return True

    seller_mod.tg.notify_owner = fake_notify
    s = seller_mod.seller
    sent = []

    async def send(ext, text):
        sent.append(text)

    s.senders["telegram"] = send
    settings.update(["integrations", "telegram"], {"seller_enabled": True})
    settings.update(["seller"], {"reply_delay_seconds": 0})

    async def say(text):
        await s.incoming("telegram", "u1", text, name="Ali")
        for _ in range(100):
            await asyncio.sleep(0.1)
            if not any(not t.done() for t in s._timers.values()):
                break
        await asyncio.sleep(0.3)

    await say("Salom, g'ilof bormi?")
    cust = seller_mod.upsert_customer("telegram", "u1")
    d = crm.open_deal(cust["id"])
    check("murojaat → bitim ochildi", d is not None)
    check("javobdan keyin «muloqotda»", d and d["stage"] == "talk", d and d["stage"])
    check("mijozga javob yuborildi", len(sent) == 1, str(sent))

    await say("Ikkita olaman, raqamim 901112233")
    d = crm.open_deal(cust["id"])
    check("buyurtma → «order», summa 100000", d["stage"] == "order" and d["amount"] == 100000, f"{d['stage']} {d['amount']}")
    led = finance.entries(status="pending")
    check("moliyada kutilayotgan tushum", len(led) == 1 and led[0]["amount"] == 100000)
    check("egaga buyurtma xabari", any("Yangi buyurtma" in n for n in notes))

    await say("to'ladim, chekni yubordim")
    d = crm.open_deal(cust["id"])
    check("to'lov → «payment»", d["stage"] == "payment", d["stage"])
    rev = finance.entries(status="review")
    check("yozuv tekshiruvda, summa 80000", len(rev) == 1 and rev[0]["amount"] == 80000, str([(e['status'], e['amount']) for e in finance.entries()]))
    flags = finance.check(rev[0])
    check("nazoratchi kam summani ushladi (20% < kelishilgan)", any("kam" in f for f in flags), str(flags))
    r = finance.review()
    check("nazoratchi o'zi tasdiqlamadi (shubhali)", not r["auto_approved"] and len(r["flagged"]) == 1)
    sm = finance.summary(1)
    check("tasdiqlanmagan pul tushum emas", sm["income"] == 0 and sm["awaiting"] == 80000, f"{sm['income']} {sm['awaiting']}")

    # 3) Egasi tasdiqlaydi
    finance.decide(rev[0]["id"], True, who="ega")
    d = crm.get(d["id"])
    check("tasdiq → bitim «won»", d["stage"] == "won")
    sm = finance.summary(1)
    check("endi tushum 80000", sm["income"] == 80000 and sm["deals_won"] == 1, f"{sm['income']} {sm['deals_won']}")
    print(finance.report_text(1))

    # 4) Vositalar (agentlar ishlatadigan)
    ctx = tools.ToolContext()
    for name, args in (("business_profile", {"action": "get"}), ("crm_board", {}), ("crm_stats", {"days": 7}),
                       ("crm_deal", {"action": "get", "id": d["id"]}), ("finance_summary", {"days": 7}),
                       ("finance_entry", {"action": "list"}), ("finance_review", {}), ("crm_followups", {"action": "list"}),
                       ("content_plan", {"action": "list"}),
                       ("finance_entry", {"action": "add", "kind": "expense", "amount": 30000, "category": "ijara"})):
        text, err = await tools.run_tool(name, args, ctx)
        check(f"vosita {name}({args.get('action', '')})", not err, text[:90].replace("\n", " | "))
    text, err = await tools.run_tool("business_profile", {"action": "update", "fields": {
        "products": [{"name": "G'ilof", "price": "60 000 so'm"}]}}, ctx)
    check("narx yangilandi → bilim bazasi", not err and "60 000" in business.knowledge_base(), text[:80])
    # reklama: chegara va ruxsat
    t = tools.REGISTRY["ads_create"]
    check("reklamani yoqish — ruxsat so'raydi", t.risk_for({"activate": True}) == "ask")
    check("PAUSED yaratish — ruxsatsiz", t.risk_for({"activate": False}) == "safe")
    check("to'xtatish — ruxsatsiz", tools.REGISTRY["ads_control"].risk_for({"action": "pause"}) == "safe")
    check("yoqish (resume) — ruxsat so'raydi", tools.REGISTRY["ads_control"].risk_for({"action": "resume"}) == "ask")
    check("to'lovni tasdiqlash — ruxsat so'raydi", tools.REGISTRY["finance_entry"].risk_for({"action": "approve"}) == "ask")
    check("joylash — ruxsat so'raydi", tools.REGISTRY["social_publish"].risk_for({}) == "ask")
    business.save({"content": {"auto_publish": True}, "ads": {"auto_launch": True}})
    check("avtomatik joylash yoqilsa — ruxsatsiz", tools.REGISTRY["social_publish"].risk_for({}) == "safe")
    check("avto-reklama yoqilsa — ruxsatsiz", t.risk_for({"activate": True}) == "safe")

    # 5) Qayta aloqa (follow-up): eski suhbat
    await s.incoming("telegram", "u2", "Narxi qancha?", name="Vali")
    for _ in range(50):
        await asyncio.sleep(0.1)
        if not any(not x.done() for x in s._timers.values()):
            break
    c2 = seller_mod.upsert_customer("telegram", "u2")
    with seller_mod._db() as con:
        con.execute("UPDATE messages SET ts='2020-01-01 10:00:00' WHERE customer_id=?", (c2["id"],))
    due = crm.followup_due()
    import datetime as _dt
    hour = _dt.datetime.now().hour
    if 9 <= hour < 21:
        check("jim qolgan mijoz qayta aloqa ro'yxatida", any(x["customer_id"] == c2["id"] for x in due), str(len(due)))
        done = await crm.run_followups()
        check("qayta xabar yuborildi", len(done) == 1 and crm.open_deal(c2["id"])["followups"] == 1, str(done))
    else:
        check("tunda qayta aloqa yo'q", not due)
    print("\nNATIJA:", "HAMMASI O'TDI" if ok else "XATO BOR")


try:
    asyncio.run(main())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
sys.exit(0 if ok else 1)
