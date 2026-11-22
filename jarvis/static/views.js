"use strict";
/* Jarvis: bo'limlar — Sotuvchi, Dashbord, Integratsiyalar (chat — app.js da). */
(() => {
  const $ = (id) => document.getElementById(id);
  function h(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return n;
  }
  async function api(url, opts = {}) {
    const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
    let data = {};
    try { data = await r.json(); } catch { /* bo'sh */ }
    if (!r.ok) throw new Error(data.detail || data.message || r.statusText);
    return data;
  }
  const num = (n) => (n == null ? "—" : Math.round(Number(n)).toLocaleString("ru-RU"));
  function money(n, cur) {
    if (n == null) return "—";
    const v = Number(n);
    const unit = cur && cur !== "UZS" ? " " + cur : " so'm";
    if (Math.abs(v) >= 1e9) return (v / 1e9).toFixed(2).replace(/\.?0+$/, "") + " mlrd" + unit;
    if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, "") + " mln" + unit;
    return num(v) + unit;
  }
  const prefs = {
    get(k, d) { try { const v = localStorage.getItem("jarvis." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("jarvis." + k, JSON.stringify(v)); } catch { /* yo'q */ } },
  };

  /* ================= Bo'limlar ================= */
  let current = "chat";
  function show(view) {
    current = view;
    document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    document.querySelectorAll("section.view").forEach((sec) => (sec.hidden = sec.id !== "view-" + view));
    if (window.JVOffice) { if (view === "office") window.JVOffice.show(); else window.JVOffice.hide(); }
    document.querySelectorAll(".chat-only").forEach((e) => e.classList.toggle("off", view !== "chat"));
    if (view === "seller") { Seller.load(); $("sellerUnread").hidden = true; }
    if (window.RBA) window.RBA.onShow(view);
    if (view === "int") Int.load();
    prefs.set("view", view);
    history.replaceState(null, "", "/");
  }
  document.querySelectorAll("#tabs button").forEach((b) => (b.onclick = () => show(b.dataset.view)));
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-goto]");
    if (t) { e.preventDefault(); show(t.dataset.goto); }
  });

  /* ================= AI SOTUVCHI ================= */
  const CH = { telegram: ["TG", "Telegram bot"], telegram_user: ["TG", "Telegram (shaxsiy)"], whatsapp: ["WA", "WhatsApp"],
    instagram: ["IG", "Instagram"], web: ["🌐", "Sayt chati"], test: ["🧪", "Sinov"] };
  const Seller = {
    convs: [], selected: null, customer: null, listTimer: null,
    async load() {
      try {
        const data = await api("/api/seller/conversations");
        this.convs = data.items;
        this.renderChans(data.enabled);
        this.renderList();
      } catch (err) { $("convList").replaceChildren(h("p", { class: "muted pad", text: err.message })); }
    },
    renderChans(enabled) {
      $("sellerChans").replaceChildren(...Object.entries(enabled).map(([ch, on]) =>
        h("button", { class: "chan " + (on ? "on" : ""), "data-goto": "int", title: on ? "AI sotuvchi yoqilgan" : "Ulanmagan yoki o'chirilgan" },
          CH[ch][1])));
    },
    renderList() {
      const items = this.convs.filter((c) => c.channel !== "test");
      if (!items.length) {
        $("convList").replaceChildren(h("p", { class: "muted pad" },
          "Hali mijozlar yo'q. Telegram botni ulang yoki yuqoridagi «Sinov suhbati» da sinab ko'ring."));
        return;
      }
      $("convList").replaceChildren(...items.map((c) => h("button", {
        class: "conv" + (c.id === this.selected ? " active" : ""), onclick: () => this.select(c.id),
      },
      h("span", { class: "ch ch-" + c.channel, text: (CH[c.channel] || [c.channel])[0] }),
      h("span", { class: "cn" },
        h("b", { text: c.name || (c.username ? "@" + c.username : c.ext_id) }),
        h("small", { text: (c.mode === "human" ? "👤 operator · " : "") + (c.last_text || "") })),
      c.unread ? h("span", { class: "badge", text: c.unread }) : null,
      c.leads ? h("span", { class: "lead", title: "Buyurtmalar", text: "🛒" + c.leads }) : null)));
    },
    async select(cid) {
      this.selected = cid;
      $("testConv").classList.toggle("active", cid === "test");
      this.renderList();
      $("threadForm").hidden = false;
      $("threadText").placeholder = cid === "test" ? "Mijoz sifatida yozing…" : "Mijozga o'zingiz javob yozing…";
      if (cid === "test") {
        const t = this.convs.find((c) => c.channel === "test");
        this.customer = t || null;
        this.renderHead();
        if (t) await this.loadMessages(t.id); else $("threadBody").replaceChildren(
          h("p", { class: "muted pad" }, "Mijoz sifatida yozing: masalan «Salom, narxlar qanday?». AI sotuvchi «Biznes» bo'limida kiritgan ma'lumotlaringiz asosida javob beradi; bitim CRM'da ochiladi."));
        return;
      }
      await this.loadMessages(cid);
    },
    async loadMessages(cid) {
      const data = await api("/api/seller/messages/" + cid);
      this.customer = data.customer;
      this.renderHead();
      $("threadBody").replaceChildren(...data.messages.map((m) => this.bubble(m)));
      $("threadBody").scrollTop = $("threadBody").scrollHeight;
      const c = this.convs.find((x) => x.id === cid);
      if (c) { c.unread = 0; this.renderList(); }
    },
    renderHead() {
      const c = this.customer;
      const head = $("threadHead");
      if (!c && this.selected === "test") { head.replaceChildren(h("b", { text: "🧪 Sinov suhbati" })); return; }
      if (!c) { head.replaceChildren(h("span", { class: "muted", text: "Ro'yxatdan suhbatni tanlang" })); return; }
      const human = c.mode === "human";
      head.replaceChildren(
        h("div", { class: "who" },
          h("b", { text: c.channel === "test" ? "🧪 Sinov suhbati" : (c.name || c.username || c.ext_id) }),
          h("small", { class: "muted", text: [CH[c.channel]?.[1], c.username ? "@" + c.username : "", c.phone].filter(Boolean).join(" · ") })),
        h("button", {
          class: "ghost " + (human ? "warnbtn" : ""),
          title: human ? "Hozir siz javob beryapsiz" : "AI javob beryapti",
          onclick: async () => {
            await api("/api/seller/mode", { method: "POST", body: JSON.stringify({ customer_id: c.id, mode: human ? "bot" : "human" }) });
            c.mode = human ? "bot" : "human";
            this.renderHead();
          },
        }, human ? "👤 Siz javob beryapsiz — AI'ni yoqish" : "🤖 AI javob beryapti — o'zim javob beraman"),
        c.channel === "test" ? h("button", {
          class: "ghost", onclick: async () => {
            await api("/api/seller/test", { method: "POST", body: JSON.stringify({ text: "", reset: true }) });
            $("threadBody").replaceChildren();
          },
        }, "Tozalash") : null);
    },
    bubble(m) {
      const who = { customer: "Mijoz", bot: "AI sotuvchi", owner: "Siz" }[m.role] || m.role;
      return h("div", { class: "sm " + m.role },
        h("div", { class: "sb", text: m.text }),
        h("small", { text: `${who} · ${(m.ts || "").slice(11, 16)}` }));
    },
    onEvent(ev) {
      if (ev.type === "seller_message") {
        const c = ev.customer;
        if (c) {
          const i = this.convs.findIndex((x) => x.id === c.id);
          const merged = { ...(i >= 0 ? this.convs[i] : {}), ...c, last_text: ev.message ? ev.message.text : (i >= 0 ? this.convs[i].last_text : "") };
          if (i >= 0) this.convs.splice(i, 1);
          this.convs.unshift(merged);
          const open = current === "seller" && (this.selected === c.id || (this.selected === "test" && c.channel === "test"));
          if (open) {
            this.customer = merged;
            this.renderHead();
            if (ev.message) {
              $("threadBody").querySelectorAll(":scope > p.muted").forEach((p) => p.remove());
              $("threadBody").append(this.bubble(ev.message));
              $("threadBody").scrollTop = $("threadBody").scrollHeight;
            }
          }
          if (current === "seller") this.renderList();
          else if (ev.message && ev.message.role === "customer" && c.channel !== "test") $("sellerUnread").hidden = false;
        }
      } else if (ev.type === "seller_event" && current === "seller" && this.customer && this.customer.id === ev.customer_id) {
        $("threadBody").append(h("div", { class: "sys", text: "⚙ " + ev.text }));
        $("threadBody").scrollTop = $("threadBody").scrollHeight;
      }
    },
  };
  $("testConv").onclick = () => Seller.select("test");
  $("threadForm").onsubmit = async (e) => {
    e.preventDefault();
    const text = $("threadText").value.trim();
    if (!text || !Seller.selected) return;
    $("threadText").value = "";
    try {
      if (Seller.selected === "test") await api("/api/seller/test", { method: "POST", body: JSON.stringify({ text }) });
      else await api("/api/seller/reply", { method: "POST", body: JSON.stringify({ customer_id: Seller.selected, text }) });
    } catch (err) {
      $("threadBody").append(h("div", { class: "sys err", text: "Yuborilmadi: " + err.message }));
    }
  };
  window.JVSeller = Seller;

  /* ===== Jadval/panel yordamchilari (jadval va panel) ===== */
  const Dash = {
    days: prefs.get("dashDays", 30), category: prefs.get("dashCat", "all"), timer: null, loading: false, rendered: false,
    async load(refresh = false) {
      if (this.loading) return;
      this.loading = true;
      document.querySelectorAll("#dashPeriod button").forEach((b) => b.classList.toggle("active", +b.dataset.days === this.days));
      const slow = setTimeout(() => {
        const msg = h("p", { class: "muted", text: "Bitrix24 dan yuklanmoqda… Katta CRM'da birinchi marta 30–60 soniya ketadi, keyin 5 daqiqa keshda turadi." });
        if (!this.rendered) $("dashBody").replaceChildren(msg); else $("dashRefresh").textContent = "↻ Yuklanmoqda…";
      }, 1200);
      try {
        const d = await api(`/api/dashboard?days=${this.days}&category=${encodeURIComponent(this.category)}${refresh ? "&refresh=1" : ""}`);
        this.render(d);
        this.rendered = true;
      } catch (err) {
        $("dashBody").replaceChildren(h("p", { class: "muted", text: "Xato: " + err.message }));
      } finally {
        clearTimeout(slow);
        $("dashRefresh").textContent = "↻ Yangilash";
        this.loading = false;
      }
      clearTimeout(this.timer);
      this.timer = setTimeout(() => { if (current === "dash") this.load(); }, 60000);
    },
    render(d) {
      const banner = $("dashBanner");
      if (d.error) {
        banner.hidden = false;
        banner.replaceChildren("Bitrix24 dan ma'lumot olinmadi: " + d.error);
        $("dashBody").replaceChildren(this.sellerBlock(d.seller));
        return;
      }
      banner.hidden = !d.demo;
      if (d.demo) banner.replaceChildren("Bitrix24 ulanmagan — bu NAMUNA ma'lumot. Haqiqiy raqamlar uchun ",
        h("button", { class: "link", "data-goto": "int", text: "Integratsiyalar → Bitrix24" }), " ni ulang.");
      const notes = [];
      if (d.refreshing) notes.push("Ma'lumot fonda yangilanmoqda — bir daqiqadan keyin o'zi yangilanadi.");
      if (d.warning) notes.push("Yangilab bo'lmadi, oxirgi ma'lumot ko'rsatilmoqda: " + d.warning);
      if (!d.demo && notes.length) { banner.hidden = false; banner.replaceChildren(notes.join(" ")); }
      const sel = $("dashCat");
      if (d.categories && d.categories.length > 1) {
        sel.hidden = false;
        sel.replaceChildren(new Option("Barcha voronkalar", "all"), ...d.categories.map((c) => new Option(c.name, c.id)));
        sel.value = this.category;
      } else sel.hidden = true;
      const k = d.kpi;
      const cur = d.currency;
      const cards = [
        ["Tushum", money(k.won_sum, cur), `${num(k.won)} ta sotuv`],
        ["Yangi bitimlar", num(k.new), `oxirgi ${d.days} kun`],
        ["Konversiya", k.conversion == null ? "—" : k.conversion + "%", "sotildi / yopildi"],
        ["O'rtacha chek", money(k.avg_check, cur), ""],
        ["Jarayonda", num(k.open), k.open_sum == null ? "ochiq bitimlar (hammasi)" : money(k.open_sum, cur)],
        ["Yo'qotildi", num(k.lost), `oxirgi ${d.days} kun`],
      ];
      const body = [
        h("div", { class: "kpis" }, cards.map(([t, v, s]) => h("div", { class: "kpi" }, h("span", { text: t }), h("b", { text: v }), h("small", { text: s })))),
        h("div", { class: "grid2" },
          this.panel("Kunlik tushum", this.bars(d.daily.map((x) => x.date.slice(5)), d.daily.map((x) => x.won_sum), (v) => money(v, cur), "var(--ok)")),
          this.panel("Kunlik yangi bitimlar", this.bars(d.daily.map((x) => x.date.slice(5)), d.daily.map((x) => x.new), num, "var(--accent)"))),
        h("div", { class: "grid2" },
          this.panel("Voronka (jarayondagi bitimlar)", this.funnel(d.funnel, cur)),
          this.panel("Manbalar", this.table(["Manba", "Yangi", "Sotildi"], d.sources.map((s) => [s.source, num(s.new), num(s.won)])))),
        this.panel("Menejerlar reytingi", this.table(["Menejer", "Yangi", "Sotildi", "Tushum", "Konversiya", "Jarayonda"],
          d.managers.map((m) => [m.name, num(m.new), num(m.won), money(m.won_sum, cur), m.conversion == null ? "—" : m.conversion + "%", num(m.open)]))),
        this.panel("Eng katta ochiq bitimlar", this.table(["Bitim", "Bosqich", "Menejer", "Summa"],
          d.top_open.map((x) => [x.title, x.stage, x.manager, money(x.sum, cur)]))),
        this.sellerBlock(d.seller),
        h("p", { class: "muted small", text: `Yangilandi: ${d.updated}` + (d.note ? ` · ${d.note}` : "") }),
      ];
      $("dashBody").replaceChildren(...body);
    },
    sellerBlock(s) {
      if (!s) return h("span");
      const chans = ["telegram", "telegram_user", "whatsapp", "instagram"];
      return this.panel("AI sotuvchi", this.table(["Kanal", "Yangi mijozlar", "Buyurtmalar", "Buyurtma summasi"],
        chans.map((c) => [CH[c][1], num(s.customers[c] || 0), num((s.leads[c] || {}).count || 0), money((s.leads[c] || {}).amount || 0)])),
      h("p", { class: "muted small", text: `AI sotuvchi yuborgan xabarlar: ${num(s.bot_messages)}` }));
    },
    panel(title, ...content) { return h("section", { class: "panel" }, h("h3", { text: title }), ...content); },
    table(head, rows) {
      if (!rows.length) return h("p", { class: "muted", text: "Ma'lumot yo'q" });
      return h("div", { class: "tablewrap" }, h("table", {},
        h("thead", {}, h("tr", {}, head.map((x) => h("th", { text: x })))),
        h("tbody", {}, rows.map((r) => h("tr", {}, r.map((x) => h("td", { text: x })))))));
    },
    funnel(rows, cur) {
      if (!rows.length) return h("p", { class: "muted", text: "Ochiq bitimlar yo'q" });
      const max = Math.max(...rows.map((r) => r.count), 1);
      return h("div", { class: "funnel" }, rows.map((r) => h("div", { class: "frow" },
        h("span", { class: "fl", text: r.stage }),
        h("span", { class: "fb" }, h("i", { style: `width:${Math.max(3, (100 * r.count) / max)}%` })),
        h("span", { class: "fv", text: r.sum == null ? `${num(r.count)} ta` : `${num(r.count)} · ${money(r.sum, cur)}` }))));
    },
    bars(labels, values, fmtv, color) {
      const NS = "http://www.w3.org/2000/svg";
      const W = 600, H = 180, pad = 22;
      const max = Math.max(...values, 1);
      const svg = document.createElementNS(NS, "svg");
      svg.setAttribute("viewBox", `0 0 ${W} ${H + pad}`);
      svg.setAttribute("class", "bars");
      const bw = (W - 10) / Math.max(values.length, 1);
      values.forEach((v, i) => {
        const bh = (H - 10) * (v / max);
        const r = document.createElementNS(NS, "rect");
        r.setAttribute("x", 5 + i * bw + bw * 0.15);
        r.setAttribute("y", H - bh);
        r.setAttribute("width", Math.max(1, bw * 0.7));
        r.setAttribute("height", Math.max(v ? 1 : 0, bh));
        r.setAttribute("rx", 2);
        r.setAttribute("fill", color);
        const t = document.createElementNS(NS, "title");
        t.textContent = `${labels[i]}: ${fmtv(v)}`;
        r.append(t);
        svg.append(r);
      });
      const step = Math.ceil(labels.length / 8);
      labels.forEach((l, i) => {
        if (i % step) return;
        const t = document.createElementNS(NS, "text");
        t.setAttribute("x", 5 + i * bw + bw / 2);
        t.setAttribute("y", H + 16);
        t.setAttribute("text-anchor", "middle");
        t.textContent = l;
        svg.append(t);
      });
      const total = values.reduce((a, b) => a + b, 0);
      return h("div", {}, h("p", { class: "muted small", text: "Jami: " + fmtv(total) }), svg);
    },
  };

  /* ================= INTEGRATSIYALAR ================= */
  const TESTABLE = new Set(["gemini", "groq", "cloudflare", "nvidia", "mistral", "openrouter", "ollama", "telegram", "ovozxona",
    "whatsapp", "instagram", "bitrix24", "google_sheets", "notion", "youtube", "meta_ads", "tiktok_ads", "facebook", "tiktok"]);
  const Int = {
    async load() {
      try { this.render(await api("/api/integrations")); }
      catch (err) { $("intBody").replaceChildren(h("p", { class: "muted", text: "Xato: " + err.message })); }
    },
    render(data) {
      const llm = data.llm || {};
      $("llmStatus").textContent = llm.last_used ? "Oxirgi javob: " + llm.last_used : "";
      const out = [];
      out.push(h("section", { class: "panel engine" },
        h("h3", { text: "Tizimning miyasi (AI)" }),
        h("div", { class: "seg" },
          h("button", { class: data.engine !== "claude" ? "active" : "", onclick: () => this.engine("free") }, "Bepul modellar (Gemini, Groq…)"),
          h("button", { class: data.engine === "claude" ? "active" : "", disabled: !data.claude_key, onclick: () => this.engine("claude"),
            title: data.claude_key ? "" : ".env faylida ANTHROPIC_API_KEY yo'q" }, "Claude (pullik, eng kuchli)")),
        h("p", { class: "muted small", text: (llm.active || []).length
          ? "Navbatdagi bepul modellar: " + llm.active.slice(0, 6).join(" → ")
          : "Hali bepul model ulanmagan — pastda Google Gemini kalitini kiriting." }),
        Object.keys(llm.errors || {}).length ? h("p", { class: "small err", text: "Oxirgi xatolar: " + Object.entries(llm.errors).map(([k, v]) => `${k}: ${v}`).join("; ") }) : null));
      const usageBox = h("section", { class: "panel engine" }, h("h3", { text: "AI sarfi — oxirgi 7 kun" }),
        h("p", { class: "muted small", text: "Yuklanmoqda…" }));
      out.push(usageBox);
      this.usage(usageBox);
      let group = "";
      for (const card of data.cards) {
        if (card.id === "seller") continue;
        if (card.group !== group) { group = card.group; out.push(h("h3", { class: "group", text: group })); }
        out.push(this.card(card));
        if (card.id === "tiktok") {
          const sc = data.cards.find((c) => c.id === "seller");
          if (sc) out.push(this.card({ ...sc, group, badge: "", desc: "Bilim bazasi Notion'dan o'qiladi. Bu yerda kompaniya haqida qisqa ma'lumot bering.", connected: true }));
        }
      }
      $("intBody").replaceChildren(...out);
    },
    async usage(box) {
      const fmt = (n) => Number(n || 0).toLocaleString("ru-RU");
      try {
        const u = await api("/api/usage?days=7");
        const t = u.total || {};
        const rows = [h("h3", { text: "AI sarfi — oxirgi 7 kun" })];
        if (!t.calls) {
          rows.push(h("p", { class: "muted small", text: "Hisoblagich yangi yoqildi — tizim ishlagan sari bu yerda so'rovlar soni va «pullik bo'lsa qancha turardi» ko'rinadi." }));
        } else {
          const who = Object.entries(u.by_purpose || {}).sort((a, b) => b[1].calls - a[1].calls)
            .map(([k, v]) => `${k} ${fmt(v.calls)}`).join(" · ");
          const prov = Object.entries(u.by_provider || {}).sort((a, b) => b[1].calls - a[1].calls)
            .map(([k, v]) => `${k} ${fmt(v.calls)}`).join(" · ");
          rows.push(h("p", { class: "small", text: `So'rovlar: ${fmt(t.calls)} · kiruvchi token: ${fmt(t.in)} · chiquvchi: ${fmt(t.out)}` }));
          rows.push(h("p", { class: "muted small", text: "Kim ishlatdi: " + who }));
          rows.push(h("p", { class: "muted small", text: "Provayderlar: " + prov }));
          rows.push(h("p", { class: "small", text: "Agar pullik bo'lsa, oyiga taxminan:" }));
          for (const s of Object.values(u.scenarios || {})) {
            rows.push(h("p", { class: "small", text: `• ${s.title}: $${s.month_usd} (~${fmt(s.month_uzs)} so'm)` }));
          }
          rows.push(h("p", { class: "muted small", text: "Hozir hammasi BEPUL ishlayapti — bu faqat taqqoslash uchun. Hisob bor kunlar: " + u.active_days }));
        }
        box.replaceChildren(...rows);
      } catch (err) {
        box.replaceChildren(h("h3", { text: "AI sarfi" }), h("p", { class: "muted small", text: "Hisobni o'qib bo'lmadi: " + err.message }));
      }
    },
    async engine(e) {
      await api("/api/engine", { method: "POST", body: JSON.stringify({ engine: e }) });
      this.load();
    },
    card(c) {
      const inputs = {};
      const transient = {}; // kod/parol — saqlanmaydi, faqat amal bilan yuboriladi
      const result = h("div", { class: "result" });
      const fields = (c.fields || []).map((f) => {
        const cur = (c.values || {})[f.key];
        if (f.type === "transient" || f.type === "transient_secret") {
          const inp = h("input", { type: f.type === "transient_secret" ? "password" : "text", autocomplete: f.type === "transient_secret" ? "new-password" : "off",
            inputmode: f.type === "transient" ? "numeric" : null });
          transient[f.key] = inp;
          return h("label", { class: "field" }, h("span", { text: f.label }), inp);
        }
        if (f.type === "toggle") {
          const inp = h("input", { type: "checkbox" });
          inp.checked = cur === undefined ? false : !!cur;
          inp.onchange = () => this.save(c, { [f.key]: inp.checked }, result);
          inputs[f.key] = inp;
          return h("label", { class: "switch" }, inp, h("span", { text: f.label }));
        }
        if (f.type === "readonly" || f.type === "copy") {
          const value = f.type === "copy" ? f.value : (cur || "");
          return h("div", { class: "field" }, h("span", { text: f.label }),
            h("div", { class: "copyrow" }, h("code", { text: value || "—" }),
              value ? h("button", { class: "ghost sm", type: "button", onclick: () => navigator.clipboard.writeText(value).then(() => { result.textContent = "Nusxalandi ✓"; }) }, "Nusxa") : null));
        }
        if (f.type === "file") {
          const inp = h("input", { type: "file", accept: ".json,application/json" });
          inp.onchange = async () => {
            const fd = new FormData();
            fd.append("file", inp.files[0]);
            result.textContent = "Yuklanmoqda…";
            try {
              const r = await fetch("/api/integrations/google-key", { method: "POST", body: fd });
              const d = await r.json();
              if (!r.ok) throw new Error(d.detail || "xato");
              result.textContent = "Kalit saqlandi ✓  Jadvallarni shu email'ga ulashing: " + d.email;
              this.load();
            } catch (err) { result.textContent = "Xato: " + err.message; }
          };
          return h("label", { class: "field" }, h("span", { text: f.label }), inp,
            f.value ? h("small", { class: "muted", text: "Ulangan: " + f.value + " — jadvallarni shu manzilga «Editor» qilib ulashing" }) : null);
        }
        const isSecret = f.type === "secret";
        const inp = f.type === "textarea"
          ? h("textarea", { rows: 3 })
          : h("input", { type: isSecret ? "password" : f.type === "number" ? "number" : "text", autocomplete: isSecret ? "new-password" : "off",
            placeholder: isSecret ? (cur ? cur + " (saqlangan)" : "kiritilmagan") : (f.placeholder || "") });
        if (!isSecret && cur != null) inp.value = cur;
        inputs[f.key] = inp;
        return h("label", { class: "field" }, h("span", { text: f.label }), inp);
      });
      const hasInputs = Object.values(inputs).some((i) => i.type !== "checkbox");
      const buttons = h("div", { class: "row" },
        hasInputs ? h("button", { class: "primary", type: "button", onclick: () => {
          const values = {};
          for (const [k, inp] of Object.entries(inputs)) {
            if (inp.type === "checkbox") continue;
            if (inp.type === "password" && !inp.value.trim()) continue;
            values[k] = inp.type === "number" ? Number(inp.value) : inp.value;
          }
          this.save(c, values, result);
        } }, "Saqlash") : null,
        TESTABLE.has(c.id) ? h("button", { class: "ghost", type: "button", onclick: () => this.test(c, result) }, "Tekshirish") : null,
        ...(c.actions || []).map((a) => h("button", { class: "ghost", type: "button", disabled: !a.available,
          title: a.available ? "" : (a.hint || ""),
          onclick: () => this.action(a, transient, result) }, a.label)));
      return h("section", { class: "panel icard" + (c.connected ? " on" : "") },
        h("div", { class: "ihead" },
          h("span", { class: "sdot" + (c.connected ? " on" : ""), title: c.connected ? "Ulangan" : "Ulanmagan" }),
          h("h4", { text: c.title }),
          c.badge ? h("span", { class: "pill", text: c.badge }) : null),
        c.desc ? h("p", { class: "desc", text: c.desc }) : null,
        (c.steps || []).length ? h("details", { open: !c.connected && ["gemini", "telegram"].includes(c.id) },
          h("summary", { text: "Qanday ulash kerak" }), h("ol", {}, c.steps.map((s) => h("li", { text: s })))) : null,
        c.note ? h("p", { class: "note", text: "ℹ " + c.note }) : null,
        h("div", { class: "fields" }, fields),
        buttons, result);
    },
    async save(c, values, result) {
      result.textContent = "Saqlanmoqda…";
      try {
        await api("/api/integrations/save", { method: "POST", body: JSON.stringify({ section: c.section, values }) });
        result.textContent = "Saqlandi ✓";
        setTimeout(() => this.load(), 400);
      } catch (err) { result.textContent = "Xato: " + err.message; }
    },
    async test(c, result) {
      result.textContent = "Tekshirilmoqda…";
      try {
        const r = await api("/api/integrations/test/" + c.id, { method: "POST" });
        result.textContent = (r.ok ? "✓ " : "✕ ") + r.message;
        result.className = "result " + (r.ok ? "ok" : "err");
      } catch (err) { result.textContent = "✕ " + err.message; result.className = "result err"; }
    },
    async action(a, transient, result) {
      const values = {};
      for (const key of a.with || []) if (transient[key]) values[key] = transient[key].value.trim();
      result.textContent = "Bajarilmoqda…";
      result.className = "result";
      try {
        const r = await api("/api/integrations/action/" + a.id, { method: "POST", body: JSON.stringify({ values }) });
        result.textContent = (r.ok ? "✓ " : "✕ ") + r.message;
        result.className = "result " + (r.ok ? "ok" : "err");
        if (r.ok) {
          for (const key of a.with || []) if (transient[key]) transient[key].value = "";
          // Kod yuborilgach sahifani yangilamaymiz — foydalanuvchi kodni yozayotgan bo'ladi
          if (a.id !== "tguser_send_code") setTimeout(() => this.load(), 1500);
        }
      } catch (err) { result.textContent = "✕ " + err.message; result.className = "result err"; }
    },
  };

  const start = prefs.get("view", "chat");
  window.JVShow = show;
  show(document.getElementById("view-" + start) ? start : "chat");
})();
