"""RBA Biznes vositalari: biznes profili, CRM (bitimlar), moliya (daftar, nazorat, hisobot)."""
from __future__ import annotations

import json
from typing import Any

from .. import business, crm, finance
from . import P, ToolError, params, tool


# ---------------- Biznes profili ----------------
SENSITIVE = ("ads", "content", "finance", "sales")   # pul va avtomatika qoidalari


def _profile_risk(args: dict[str, Any]) -> str:
    fields = args.get("fields")
    if args.get("action") == "update" and isinstance(fields, dict) and any(k in fields for k in SENSITIVE):
        return "ask"   # byudjet, «o'zi yoqsin», «o'zi joylasin», to'lov tasdig'i — agent o'zi o'zgartira olmaydi
    return "safe"


@tool(
    "business_profile", "Biznes profili",
    "Read or update the business profile that the whole system is configured from (name, sector, products and "
    "prices, address, hours, delivery, payment, FAQ, goals, ad budget, channels). action=get returns the profile "
    "summary and what is still missing; action=update saves `fields` (JSON object with any of: name, sector, about, "
    "city, address, hours, phone, owner_name, products[{name,price,desc}], price_text, delivery, payment, guarantee, "
    "discounts, audience, advantages, goals, tone, channels[], links{}, currency, daily_inquiries, faq[{q,a}]) and "
    "re-applies it; money/automation rules (ads{daily_budget,auto_launch}, content{auto_publish}, finance{}, sales{}) "
    "can also be set here but ALWAYS need the owner's explicit approval. After saving, the knowledge "
    "base, the AI seller and the agent roster are rebuilt. action=import reads raw text (a price list, a website "
    "text) in `text` and fills empty fields from it. When the owner tells you a new fact about the business "
    "(a price changed, new product, new address) — save it here immediately. Never invent facts.",
    params(["action"], action=P("string", enum=["get", "update", "import", "kb"]),
           fields=P("object", "Fields to update (for action=update)"),
           text=P("string", "Raw text to extract business facts from (for action=import)")),
    timeout=180, risk_fn=_profile_risk,
)
async def business_profile(action: str, fields: dict[str, Any] | None = None, text: str = "", ctx=None) -> str:
    if action == "get":
        p = business.load()
        gaps = business.missing(p)
        return (business.summary(4000) + f"\n\nTanishuv tugaganmi: {'ha' if p.get('onboarded') else 'yo`q'}"
                + f"\nAgentlar tarkibi: {len(business.roster(p))} ta; sotuv menejerlari: {business.seller_count(p)} ta"
                + (f"\nYETISHMAYDI: {', '.join(gaps)}" if gaps else "\nAsosiy ma'lumotlar to'liq."))
    if action == "kb":
        return business.knowledge_base()[:11000] or "Bilim bazasi bo'sh."
    if action == "update":
        if not isinstance(fields, dict) or not fields:
            raise ToolError("fields — yangilanadigan maydonlar (JSON obyekt) kerak.")
        if isinstance(fields.get("products"), str):
            try:
                fields["products"] = json.loads(fields["products"])
            except json.JSONDecodeError as exc:
                raise ToolError("products — ro'yxat bo'lishi kerak: [{name, price, desc}]") from exc
        business.save(fields)
        res = business.apply()
        return (f"Saqlandi va qo'llandi: bilim bazasi {res['kb_chars']} belgi, agentlar {res['agents']} ta."
                + (f" Yetishmaydi: {', '.join(res['missing'])}" if res["missing"] else ""))
    if action == "import":
        data = await business.extract(text)
        if not data:
            raise ToolError("Matndan ma'lumot ajratib bo'lmadi (matn juda qisqa yoki AI javob bermadi).")
        business.save({"extra": (business.get("extra", default="") + "\n\n" + text.strip())[-30000:]})
        business.merge_extracted(data)
        res = business.apply()
        return (f"Matndan olindi: {len(data.get('products') or [])} ta mahsulot, {len(data.get('faq') or [])} ta "
                f"savol-javob. Bilim bazasi {res['kb_chars']} belgi."
                + (f" Yetishmaydi: {', '.join(res['missing'])}" if res["missing"] else ""))
    raise ToolError("action: get | update | import | kb")


# ---------------- CRM ----------------
@tool(
    "crm_board", "CRM — bitimlar",
    "List deals of the built-in CRM pipeline. Stages: new, talk, offer, order, payment, won, lost. "
    "Use to see who is waiting, what is stuck and what to do next.",
    params([], stage=P("string", "Filter by stage id (empty = all open + recently closed)"),
           limit=P("integer", "Max rows, default 30")),
)
async def crm_board(stage: str = "", limit: int = 30, ctx=None) -> str:
    if stage and stage not in crm.STAGE_IDS:
        raise ToolError(f"Bunday bosqich yo'q. Mavjud: {', '.join(crm.STAGE_IDS)}")
    return crm.text_board(stage, max(1, min(100, int(limit or 30))))


def _deal_risk(args: dict[str, Any]) -> str:
    # «sotildi» ga o'tkazish pul tushganini bildiradi — buni moliya (egasi) tasdiqlaydi
    return "ask" if args.get("stage") == "won" else "safe"


@tool(
    "crm_deal", "CRM — bitim",
    "Get or change one deal. action=get shows the deal with its history; action=update changes fields (stage, "
    "amount, products, next_action, next_action_at 'YYYY-MM-DD HH:MM', lost_reason, phone, address, title); "
    "action=note adds a note to the deal history. Do not set stage=won yourself — a deal becomes won when "
    "finance approves the payment (finance_entry approve).",
    params(["action", "id"], action=P("string", enum=["get", "update", "note"]), id=P("integer", "Deal id"),
           stage=P("string", enum=crm.STAGE_IDS), amount=P("number"), products=P("string"), title=P("string"),
           next_action=P("string"), next_action_at=P("string"), lost_reason=P("string"), phone=P("string"),
           address=P("string"), note=P("string", "Text for action=note")),
    risk_fn=_deal_risk,
)
async def crm_deal(action: str, id: int, stage: str | None = None, amount: float | None = None,  # noqa: A002
                   products: str | None = None, title: str | None = None, next_action: str | None = None,
                   next_action_at: str | None = None, lost_reason: str | None = None, phone: str | None = None,
                   address: str | None = None, note: str = "", ctx=None) -> str:
    d = crm.get(int(id))
    if not d:
        raise ToolError(f"#{id} bitim topilmadi.")
    if action == "note":
        if not note.strip():
            raise ToolError("note matni kerak.")
        crm.log_activity(d["id"], "note", note, "agent")
        return "Eslatma yozildi."
    if action == "update":
        try:
            d = crm.update(d["id"], who="agent", stage=stage, amount=amount, products=products, title=title,
                           next_action=next_action, next_action_at=next_action_at, lost_reason=lost_reason,
                           phone=phone, address=address) or d
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
    hist = "\n".join(f"  {a['ts'][5:16]} [{a['who']}] {a['text'][:160]}" for a in reversed(crm.activities(d["id"], 15)))
    return (f"#{d['id']} {d.get('title') or ''}\nBosqich: {crm.stage_title(d['stage'])} | Summa: {d.get('amount') or '—'} "
            f"{d.get('currency') or ''} | Kanal: {d.get('channel') or '—'}\nMijoz: {d.get('who') or '—'} "
            f"tel: {d.get('phone') or '—'} manzil: {d.get('address') or '—'}\nMahsulot: {d.get('products') or '—'}\n"
            f"Keyingi qadam: {d.get('next_action') or '—'} {d.get('next_action_at') or ''} | Qayta aloqa: "
            f"{d.get('followups') or 0} marta\nTarix:\n{hist or '  —'}")


def _followup_risk(args: dict[str, Any]) -> str:
    return "ask" if args.get("action") == "send" else "safe"


@tool(
    "crm_followups", "CRM — qayta aloqa",
    "Customers who went silent after the seller's last message. action=list shows who is due for a follow-up; "
    "action=send sends short follow-up messages now (the system also does this automatically every 20 minutes "
    "within channel rules: max 2 follow-ups, 24h window on Instagram/WhatsApp, never at night).",
    params(["action"], action=P("string", enum=["list", "send"])),
    risk_fn=_followup_risk, timeout=300,
)
async def crm_followups(action: str, ctx=None) -> str:
    if action == "send":
        done = await crm.run_followups(limit=8)
        return ("Yuborildi:\n" + "\n".join(f"- {x}" for x in done)) if done else "Hozir qayta yozish kerak bo'lgan mijoz yo'q."
    due = crm.followup_due()
    if not due:
        return "Hozir qayta yozish kerak bo'lgan mijoz yo'q."
    return "\n".join(f"#{d['id']} {d.get('who') or '—'} ({d.get('channel')}) — oxirgi xabar {d.get('last_ts')}, "
                     f"qayta aloqa {d.get('followups') or 0} marta" for d in due)


@tool(
    "crm_stats", "CRM — statistika",
    "Sales funnel numbers for the last N days: deals per stage, conversion, won amount, results per channel.",
    params([], days=P("integer", "Period in days, default 30")),
)
async def crm_stats(days: int = 30, ctx=None) -> str:
    s = crm.stats(max(1, min(365, int(days or 30))))
    lines = [f"Oxirgi {s['days']} kun: {s['total']} ta bitim, sotildi {s['won']} ta (konversiya {s['conversion']}%), "
             f"sotuv summasi {s['won_amount']:,.0f}, voronkada {s['pipeline_amount']:,.0f}"]
    lines += [f"  {x['title']}: {x['count']} ta" + (f" ({x['amount']:,.0f})" if x["amount"] else "") for x in s["stages"]]
    if s["sources"]:
        lines.append("Kanallar bo'yicha:")
        lines += [f"  {x['source']}: {x['deals']} ta bitim, {x['won']} ta sotuv, {x['amount']:,.0f}" for x in s["sources"]]
    return "\n".join(lines)


# ---------------- Moliya ----------------
@tool(
    "finance_summary", "Moliya — hisobot",
    "Financial report for the last N days: approved income, income awaiting owner's confirmation, expected "
    "payments, expenses, ad spend, cost per sale, conversion. Only approved numbers count as income.",
    params([], days=P("integer", "Period in days (1 = today), default 30")),
)
async def finance_summary(days: int = 30, ctx=None) -> str:
    return finance.report_text(max(1, min(365, int(days or 30))))


def _fin_risk(args: dict[str, Any]) -> str:
    # pul tushganini tasdiqlash/rad etish — faqat egasining roziligi bilan
    return "ask" if args.get("action") in ("approve", "reject") else "safe"


@tool(
    "finance_entry", "Moliya — yozuv",
    "Ledger entries. action=list shows entries (filter by status: pending|review|approved|rejected, kind: "
    "income|expense|ad_spend|refund); action=add records an expense/income/refund told by the owner (amount, "
    "category, note); action=approve / reject decides an entry that is under review (payment confirmed or not) — "
    "approving an income entry moves its deal to 'won'. Never approve a payment the owner has not confirmed.",
    params(["action"], action=P("string", enum=["list", "add", "approve", "reject"]),
           id=P("integer", "Entry id (approve/reject)"), kind=P("string", enum=list(finance.KINDS)),
           amount=P("number"), category=P("string"), note=P("string"), status=P("string"),
           deal_id=P("integer", "Link to a deal (optional)"), days=P("integer", "Period for list, default 30")),
    risk_fn=_fin_risk,
)
async def finance_entry(action: str, id: int | None = None, kind: str = "", amount: float | None = None,  # noqa: A002
                        category: str = "", note: str = "", status: str = "", deal_id: int | None = None,
                        days: int = 30, ctx=None) -> str:
    if action == "list":
        rows = finance.entries(status=status, kind=kind, days=max(1, int(days or 30)), limit=40)
        if not rows:
            return "Yozuvlar yo'q."
        return "\n".join(
            f"#{e['id']} {e['day']} {finance.KIND_TITLES.get(e['kind'], e['kind'])} {e['amount']:,.0f} {e['currency']} "
            f"[{finance.STATUS_TITLES.get(e['status'], e['status'])}]"
            + (f" bitim #{e['deal_id']}" if e.get("deal_id") else "") + (f" — {e['category']}" if e.get("category") else "")
            + (f" ⚠️ {e['flags']}" if e.get("flags") else "") for e in rows)
    if action == "add":
        if kind not in finance.KINDS or not amount:
            raise ToolError("kind (income|expense|ad_spend|refund) va amount kerak.")
        try:
            # egasi aytgan xarajat — darhol tasdiqlangan; tushum esa nazoratdan o'tadi
            e = finance.add(kind, amount, category=category, note=note, deal_id=deal_id, source="owner",
                            status="review" if kind == "income" else "approved")
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return f"Yozildi: #{e['id']} {finance.KIND_TITLES[kind]} {e['amount']:,.0f} {e['currency']} [{finance.STATUS_TITLES[e['status']]}]"
    if action in ("approve", "reject"):
        if not id:
            raise ToolError("id kerak.")
        e = finance.decide(int(id), action == "approve", who="ega", note=note)
        if not e:
            raise ToolError(f"#{id} yozuv topilmadi.")
        return f"#{e['id']} — {finance.STATUS_TITLES[e['status']]}." + (" Bitim «sotildi» bo'ldi." if action == "approve" and e.get("deal_id") else "")
    raise ToolError("action: list | add | approve | reject")


@tool(
    "finance_review", "Moliya — nazorat",
    "Run the finance controller: re-check every entry that is pending or under review (duplicates, amount "
    "differs from the agreed deal amount, discount above the allowed limit, very large amount, ad spend above the "
    "daily budget), auto-approve what is clean and allowed, and list what needs the owner's decision.",
)
async def finance_review(ctx=None) -> str:
    await finance.sync_ad_spend()
    r = finance.review()
    lines = [f"Avtomatik tasdiqlandi: {len(r['auto_approved'])} ta."]
    if r["waiting_owner"]:
        lines.append("Egasining tasdig'ini kutmoqda:")
        lines += [f"  #{e['id']} {e['amount']:,.0f} {e['currency']} — {e.get('deal_title') or e.get('category') or ''}"
                  for e in r["waiting_owner"][:15]]
    if r["flagged"]:
        lines.append("Shubhali (sabab bilan):")
        lines += [f"  #{e['id']} {e['amount']:,.0f} {e['currency']} — {e['flags']}" for e in r["flagged"][:15]]
    if not r["waiting_owner"] and not r["flagged"]:
        lines.append("Tekshiruvda yozuv qolmadi.")
    return "\n".join(lines)
