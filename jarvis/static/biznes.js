"use strict";
/* RBA Biznes: Tanishuv (biznes profili), CRM, Moliya, Marketing bo'limlari. O'zbekcha va ruscha. */
(() => {
  const $ = (id) => document.getElementById(id);
  function h(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k === "value") n.value = v;
      else if (k === "checked") n.checked = !!v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat(3)) {
      if (kid === null || kid === undefined || kid === false) continue;
      n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return n;
  }
  async function api(url, opts = {}) {
    const r = await fetch(url, { headers: opts.body instanceof FormData ? {} : { "Content-Type": "application/json" }, ...opts });
    let data = {};
    try { data = await r.json(); } catch { /* bo'sh */ }
    if (!r.ok) throw new Error(data.detail || data.message || r.statusText);
    return data;
  }
  function put(el, ...kids) { el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); }
  const post = (url, body) => api(url, { method: "POST", body: JSON.stringify(body || {}) });
  let lang = "uz";
  try { lang = localStorage.getItem("rba.lang") || "uz"; } catch { /* yo'q */ }
  const tr = (uz, ru) => (lang === "ru" ? ru : uz);
  const num = (n) => (n == null || n === "" ? "—" : Math.round(Number(n)).toLocaleString("ru-RU"));
  const money = (n, cur) => (n == null ? "—" : num(n) + " " + (cur === "UZS" || !cur ? tr("so'm", "сум") : cur));
  function toast(text, bad) {
    const t = h("div", { class: "rtoast" + (bad ? " bad" : ""), text });
    document.body.append(t);
    setTimeout(() => t.remove(), 4200);
  }

  /* ---------- tab nomlari (til almashganda) ---------- */
  const TABS = { chat: ["RBA", "RBA"], biz: ["Biznes", "Бизнес"], office: ["Ofis", "Офис"], seller: ["Sotuvchi", "Продавец"],
    crm: ["CRM", "CRM"], fin: ["Moliya", "Финансы"], mkt: ["Marketing", "Маркетинг"], int: ["Integratsiyalar", "Интеграции"] };
  function applyLang() {
    document.documentElement.lang = lang;
    document.querySelectorAll("#tabs button").forEach((b) => {
      const pair = TABS[b.dataset.view];
      if (!pair) return;
      const dot = b.querySelector(".dot");
      b.textContent = tr(pair[0], pair[1]) + " ";
      if (dot) b.append(dot);
    });
    for (const [q, uz, ru, attr] of STATIC) {
      const el = document.querySelector(q);
      if (!el) continue;
      if (attr) el.setAttribute(attr, tr(uz, ru)); else el.textContent = tr(uz, ru);
    }
    const chips = document.querySelectorAll("#empty .chip");
    CHIPS.forEach(([uz, ru], i) => { if (chips[i]) chips[i].textContent = tr(uz, ru); });
    const sel = $("langSel");
    if (sel) sel.value = lang;
  }
  const STATIC = [
    ["#view-biz h2", "Biznes — tanishuv va sozlamalar", "Бизнес — знакомство и настройки"],
    ["#view-crm h2", "CRM — bitimlar voronkasi", "CRM — воронка сделок"],
    ["#view-fin h2", "Moliya — nazorat va hisobot", "Финансы — контроль и отчёт"],
    ["#view-mkt h2", "Marketing — kontent va reklama", "Маркетинг — контент и реклама"],
    ["#view-office h2", "Ofis — biznesingiz jamoasi", "Офис — команда вашего бизнеса"],
    ["#view-int h2", "Integratsiyalar", "Интеграции"],
    ["#empty .hello", "Salom! Men RBA — biznesingizning onlayn jamoasi. Nima qilamiz?", "Здравствуйте! Я RBA — онлайн-команда вашего бизнеса. Что делаем?"],
    ["#input", "RBA'ga yozing yoki mikrofonni bosib gapiring…", "Напишите RBA или нажмите микрофон и говорите…", "placeholder"],
    ["#send", "Yuborish", "Отправить"],
    ["#testConv b", "Sinov suhbati", "Тестовый чат"],
    ["#testConv small", "O'zingiz mijoz bo'lib sinab ko'ring", "Попробуйте сами в роли клиента"],
    [".convs-head b", "Mijozlar", "Клиенты"],
  ];
  const CHIPS = [
    ["Bugun ishlar qalay? Sotuv, to'lovlar va reklama bo'yicha qisqa hisobot ber", "Как дела сегодня? Короткий отчёт по продажам, оплатам и рекламе"],
    ["Shu mahsulotimiz uchun 20 soniyalik reklama videosi yasa: ", "Сделай 20-секундное рекламное видео для товара: "],
    ["7 kunlik kontent reja tuz", "Составь контент-план на 7 дней"],
    ["Instagram uchun reklama kampaniyasi tayyorla (to'xtatilgan holatda)", "Подготовь рекламную кампанию для Instagram (на паузе)"],
    ["Jim qolgan mijozlar kim? Ularga nima yozamiz?", "Кто из клиентов замолчал? Что им написать?"],
    ["Narx o'zgardi: ", "Изменилась цена: "],
    ["Raqobatchimni tahlil qil: ", "Проанализируй конкурента: "],
  ];

  /* ====================== BIZNES / TANISHUV ====================== */
  const Biz = {
    st: null, step: 0, p: null,
    steps() {
      return [tr("Biznes", "Бизнес"), tr("Mahsulot va narxlar", "Товары и цены"), tr("Shartlar", "Условия"),
        tr("Mijozlar va maqsad", "Клиенты и цель"), tr("Kanallar", "Каналы"), tr("Avtomatika va pul", "Автоматика и деньги"),
        tr("Ishga tushirish", "Запуск")];
    },
    async load(force) {
      try {
        this.st = await api("/api/business");
        // boshqa bo'limga o'tib qaytganda yoki til almashganda yozilgan, lekin saqlanmagan ma'lumot yo'qolmasin
        if (force || !this.p) this.p = JSON.parse(JSON.stringify(this.st.profile));
        if (this.p.language && this.p.language !== lang && !localStorage.getItem("rba.lang")) { lang = this.p.language; applyLang(); }
        this.render();
      } catch (err) { put($("bizBody"), h("p", { class: "note err", text: err.message })); }
    },
    field(label, key, opts = {}) {
      const val = key.split(".").reduce((o, k) => (o == null ? o : o[k]), this.p);
      const set = (v) => { const ks = key.split("."); let o = this.p; while (ks.length > 1) { const k = ks.shift(); o[k] = o[k] || {}; o = o[k]; } o[ks[0]] = v; };
      let input;
      if (opts.type === "textarea") input = h("textarea", { rows: opts.rows || 3, placeholder: opts.ph || "", oninput: (e) => set(e.target.value) }, val || "");
      else if (opts.type === "toggle") input = h("input", { type: "checkbox", checked: !!val, onchange: (e) => set(e.target.checked) });
      else if (opts.type === "select") {
        input = h("select", { onchange: (e) => { set(e.target.value); if (opts.rerender) this.render(); } },
          opts.options.map(([v, t]) => h("option", { value: v, selected: v === (val || "") }, t)));
      } else input = h("input", { type: opts.type === "number" ? "number" : "text", value: val == null ? "" : val, placeholder: opts.ph || "",
        min: opts.type === "number" ? "0" : null, oninput: (e) => set(opts.type === "number" ? Number(e.target.value || 0) : e.target.value) });
      if (opts.type === "toggle") return h("label", { class: "switch bz-switch" }, input, h("span", {}, label, opts.hint ? h("small", { class: "muted" }, " — " + opts.hint) : null));
      return h("label", { class: "field" + (opts.wide ? " wide" : "") }, h("span", {}, label), input, opts.hint ? h("small", { class: "muted", text: opts.hint }) : null);
    },
    render() {
      const p = this.p, st = this.st, steps = this.steps();
      const head = h("div", { class: "bz-steps" }, steps.map((s, i) => h("button", { type: "button",
        class: "bz-step" + (i === this.step ? " on" : ""), onclick: () => { this.step = i; this.render(); } }, `${i + 1}. ${s}`)));
      const body = h("div", { class: "bz-card" });
      const sectors = st.catalog.sectors;
      const sec = sectors.find((s) => s.id === p.sector);
      if (this.step === 0) {
        body.append(
          h("p", { class: "muted", text: tr("Shu ma'lumotlarga qarab tizim o'zini sozlaydi: AI sotuvchi faqat siz yozgan narsalarni aytadi, hech narsa o'ylab topmaydi.",
            "По этим данным система настроит себя: ИИ-продавец говорит только то, что вы указали, и ничего не выдумывает.") }),
          h("div", { class: "fields" },
            this.field(tr("Muloqot tili", "Язык общения"), "language", { type: "select", options: [["uz", "O'zbekcha"], ["ru", "Русский"]] }),
            this.field(tr("Biznes nomi", "Название бизнеса"), "name", { ph: tr("masalan: Zarina Beauty", "например: Zarina Beauty") }),
            this.field(tr("Soha", "Сфера"), "sector", { type: "select", rerender: true, options: [["", tr("— tanlang —", "— выберите —")]].concat(sectors.map((s) => [s.id, s.emoji + " " + s[lang]])) }),
            p.sector === "other" ? this.field(tr("Sohangizni yozing", "Опишите сферу"), "sector_other") : null,
            this.field(tr("Egasining ismi", "Имя владельца"), "owner_name"),
            this.field(tr("Shahar", "Город"), "city"), this.field(tr("Manzil", "Адрес"), "address"),
            this.field(tr("Ish vaqti", "Часы работы"), "hours", { ph: tr("Du–Sha 9:00–19:00", "Пн–Сб 9:00–19:00") }),
            this.field(tr("Mijozlar uchun telefon", "Телефон для клиентов"), "phone", { ph: "+998 …" }),
            this.field(tr("Biznes haqida qisqacha (nima sotasiz, kimga, nimasi bilan yaxshi)", "Коротко о бизнесе (что продаёте, кому, чем хороши)"), "about", { type: "textarea", wide: true, rows: 4 })));
      } else if (this.step === 1) {
        const rows = h("div", { class: "bz-prods" });
        const draw = () => rows.replaceChildren(
          ...(p.products || []).map((it, i) => h("div", { class: "bz-prod" },
            h("input", { value: it.name || "", placeholder: tr("Nomi", "Название"), oninput: (e) => (it.name = e.target.value) }),
            h("input", { value: it.price || "", placeholder: tr("Narxi (masalan 150 000 so'm)", "Цена (например 150 000 сум)"), oninput: (e) => (it.price = e.target.value) }),
            h("input", { value: it.desc || "", placeholder: tr("Qisqa tavsif", "Краткое описание"), oninput: (e) => (it.desc = e.target.value) }),
            h("button", { class: "ghost sm", type: "button", title: tr("O'chirish", "Удалить"), onclick: () => { p.products.splice(i, 1); draw(); } }, "✕"))),
          h("button", { class: "ghost", type: "button", onclick: () => { (p.products = p.products || []).push({ name: "", price: "", desc: "" }); draw(); } }, tr("＋ Mahsulot / xizmat qo'shish", "＋ Добавить товар / услугу")));
        draw();
        const url = h("input", { placeholder: tr("Sayt yoki Instagram havolasi", "Ссылка на сайт или Instagram") });
        const raw = h("textarea", { rows: 4, placeholder: tr("Yoki narxlar ro'yxati / tavsifni shu yerga nusxalab qo'ying", "Или вставьте сюда прайс-лист / описание") });
        const file = h("input", { type: "file", accept: ".pdf,.docx,.xlsx,.xls,.pptx,.txt,.csv,.md" });
        const res = h("span", { class: "muted" });
        const run = async (fn) => { res.textContent = tr("AI o'qiyapti…", "ИИ читает…"); try { const d = await fn(); this.st = { ...this.st, ...d }; this.p = JSON.parse(JSON.stringify(d.profile)); this.render(); toast(d.message || tr("Ma'lumot qo'shildi", "Данные добавлены")); } catch (err) { res.textContent = "✕ " + err.message; } };
        body.append(
          h("h3", { text: tr("Tez to'ldirish (AI o'zi ajratib oladi)", "Быстрое заполнение (ИИ сам извлечёт)") }),
          !st.llm_ready ? h("p", { class: "note", text: tr("AI hali ulanmagan — avval «Integratsiyalar»da Google Gemini kalitini kiriting (bepul, 2 daqiqa). Usiz qo'lda to'ldirish mumkin.", "ИИ ещё не подключён — сначала введите ключ Google Gemini в «Интеграциях» (бесплатно, 2 минуты). Без него можно заполнить вручную.") }) : null,
          h("div", { class: "bz-import" }, url, raw,
            h("div", { class: "row" },
              h("button", { class: "ghost", type: "button", onclick: () => run(async () => { await this.save(true); return post("/api/business/import", { url: url.value, text: raw.value }); }) }, tr("AI bilan o'qish", "Прочитать с ИИ")),
              h("label", { class: "ghost bz-file" }, tr("📎 Fayl yuklash (PDF, Word, Excel)", "📎 Загрузить файл (PDF, Word, Excel)"), file), res)),
          h("h3", { text: tr("Mahsulot va xizmatlar", "Товары и услуги") }), rows,
          this.field(tr("Qo'shimcha narxlar (erkin matn)", "Дополнительные цены (свободный текст)"), "price_text", { type: "textarea", wide: true, rows: 3 }));
        file.onchange = () => { if (!file.files[0]) return; const fd = new FormData(); fd.append("file", file.files[0]); run(async () => { await this.save(true); return api("/api/business/upload", { method: "POST", body: fd }); }); };
      } else if (this.step === 2) {
        const faq = h("div", { class: "bz-prods" });
        const ask = (sec ? sec.ask[lang] : []).filter((q) => !(p.faq || []).some((f) => f.q === q));
        ask.forEach((q) => (p.faq = p.faq || []).push({ q, a: "" }));
        const draw = () => faq.replaceChildren(
          ...(p.faq || []).map((f, i) => h("div", { class: "bz-faq" },
            h("input", { value: f.q, placeholder: tr("Savol", "Вопрос"), oninput: (e) => (f.q = e.target.value) }),
            h("textarea", { rows: 2, placeholder: tr("Javob", "Ответ"), oninput: (e) => (f.a = e.target.value) }, f.a || ""),
            h("button", { class: "ghost sm", type: "button", onclick: () => { p.faq.splice(i, 1); draw(); } }, "✕"))),
          h("button", { class: "ghost", type: "button", onclick: () => { (p.faq = p.faq || []).push({ q: "", a: "" }); draw(); } }, tr("＋ Savol-javob qo'shish", "＋ Добавить вопрос-ответ")));
        draw();
        body.append(h("div", { class: "fields" },
          this.field(tr("Yetkazib berish (hudud, narx, muddat)", "Доставка (зона, цена, срок)"), "delivery", { type: "textarea" }),
          this.field(tr("To'lov usullari (naqd, karta, Click, Payme, bo'lib to'lash…)", "Способы оплаты (наличные, карта, Click, Payme, рассрочка…)"), "payment", { type: "textarea" }),
          this.field(tr("Kafolat va qaytarish", "Гарантия и возврат"), "guarantee", { type: "textarea" }),
          this.field(tr("Chegirma va aksiyalar (hozir amalda bo'lganlari)", "Скидки и акции (действующие сейчас)"), "discounts", { type: "textarea" })),
          h("h3", { text: tr("Mijozlar ko'p so'raydigan savollar", "Частые вопросы клиентов") }),
          h("p", { class: "muted small", text: tr("Javobi bo'sh savollar bilim bazasiga kirmaydi.", "Вопросы без ответа в базу знаний не попадут.") }), faq);
      } else if (this.step === 3) {
        body.append(h("div", { class: "fields" },
          this.field(tr("Mijozlaringiz kim? (yosh, jins, hudud, ehtiyoj)", "Кто ваши клиенты? (возраст, пол, район, потребность)"), "audience", { type: "textarea" }),
          this.field(tr("Raqobatchilardan nimangiz bilan yaxshisiz?", "Чем вы лучше конкурентов?"), "advantages", { type: "textarea" }),
          this.field(tr("Maqsad (masalan: oyiga 100 ta sotuv, yangi filialga mijoz)", "Цель (например: 100 продаж в месяц)"), "goals", { type: "textarea" }),
          this.field(tr("Mijoz bilan muloqot ohangi", "Тон общения с клиентом"), "tone", { type: "select", options: [["samimiy", tr("Samimiy, do'stona", "Дружелюбный")], ["rasmiy", tr("Rasmiy, ishbilarmon", "Деловой")], ["yoshlarcha", tr("Yoshlarcha, erkin", "Молодёжный")], ["premium", tr("Premium, nozik", "Премиальный")]] }),
          this.field(tr("Kuniga taxminan nechta mijoz yozadi?", "Сколько клиентов пишет в день?"), "daily_inquiries", { ph: "20", hint: tr("30 dan ko'p bo'lsa 2 ta, 100 dan ko'p bo'lsa 3 ta sotuv menejeri ishlaydi", "Больше 30 — 2 менеджера, больше 100 — 3") }),
          this.field(tr("Sotuv valyutasi", "Валюта продаж"), "currency", { type: "select", options: [["UZS", "UZS (so'm)"], ["USD", "USD"], ["RUB", "RUB"], ["KZT", "KZT"], ["EUR", "EUR"]] })));
      } else if (this.step === 4) {
        const CH = [["telegram", "Telegram bot"], ["telegram_user", tr("Telegram (shaxsiy akkaunt)", "Telegram (личный аккаунт)")], ["instagram", "Instagram"],
          ["whatsapp", "WhatsApp"], ["tiktok", "TikTok"], ["youtube", "YouTube"], ["facebook", "Facebook"], ["website", tr("Sayt (chat vidjet)", "Сайт (чат-виджет)")]];
        p.channels = p.channels || [];
        body.append(
          h("p", { class: "muted", text: tr("Qaysi kanallarda ishlaysiz? Belgilaganingizga mos mutaxassis agentlar qo'shiladi. Kanallarni ulash — «Integratsiyalar» bo'limida (har biriga qadam-baqadam yo'riqnoma bor).",
            "В каких каналах работаете? Под выбранные добавятся профильные агенты. Подключение каналов — в разделе «Интеграции» (с пошаговой инструкцией).") }),
          h("div", { class: "bz-checks" }, CH.map(([id, title]) => h("label", { class: "switch bz-switch" },
            h("input", { type: "checkbox", checked: p.channels.includes(id), onchange: (e) => { p.channels = p.channels.filter((x) => x !== id); if (e.target.checked) p.channels.push(id); } }),
            h("span", {}, title, st.platforms.includes(id) ? h("small", { class: "ok-t" }, " ✓ " + tr("ulangan", "подключён")) : null)))),
          h("h3", { text: tr("Havolalar (mijozga ko'rsatiladi)", "Ссылки (показываются клиенту)") }),
          h("div", { class: "fields" }, ["instagram", "telegram", "tiktok", "youtube", "facebook", "website"].map((k) => this.field(k[0].toUpperCase() + k.slice(1), "links." + k, { ph: "https://…" }))));
      } else if (this.step === 5) {
        body.append(
          h("h3", { text: tr("📣 Reklama (target)", "📣 Реклама (таргет)") }),
          h("p", { class: "muted small", text: tr("Reklama haqiqiy pul sarflaydi (sizning Meta/TikTok reklama kabinetingizdan). Kunlik chegara qo'ymasangiz — reklama umuman yaratilmaydi. Tizim chegaradan oshirmaydi, oshib ketsa o'zi to'xtatadi.",
            "Реклама тратит реальные деньги (из вашего рекламного кабинета Meta/TikTok). Без дневного лимита реклама не создаётся. Система не превысит лимит, а при превышении сама остановит.") }),
          h("div", { class: "fields" },
            this.field(tr("Kunlik reklama byudjeti chegarasi", "Дневной лимит рекламы"), "ads.daily_budget", { type: "number", hint: tr("0 = reklama o'chiq", "0 = реклама выключена") }),
            this.field(tr("Reklama kabineti valyutasi", "Валюта рекламного кабинета"), "ads.currency", { type: "select", options: [["USD", "USD"], ["UZS", "UZS"], ["EUR", "EUR"], ["RUB", "RUB"], ["KZT", "KZT"]] }),
            this.field(tr("Reklama shaharlari / hudud (izoh)", "Города / регион рекламы (заметка)"), "ads.cities"),
            this.field(tr("Yosh: dan", "Возраст: от"), "ads.age_min", { type: "number" }), this.field(tr("Yosh: gacha", "Возраст: до"), "ads.age_max", { type: "number" })),
          this.field(tr("Reklamani tizim o'zi yoqsin (chegara ichida, mendan so'ramasdan)", "Система сама включает рекламу (в пределах лимита, без запроса)"), "ads.auto_launch", { type: "toggle", hint: tr("o'chiq bo'lsa — har kampaniyani o'zingiz tasdiqlaysiz", "если выключено — каждую кампанию подтверждаете вы") }),
          h("h3", { text: tr("🎬 Kontent", "🎬 Контент") }),
          h("div", { class: "fields" }, this.field(tr("Haftasiga nechta post/video", "Сколько постов/видео в неделю"), "content.posts_per_week", { type: "number", hint: tr("0 = avtopilot o'chiq", "0 = автопилот выключен") })),
          this.field(tr("Tayyor postni tizim o'zi joylasin", "Система сама публикует готовый пост"), "content.auto_publish", { type: "toggle", hint: tr("o'chiq bo'lsa — joylashdan oldin sizga ko'rsatadi", "если выключено — сначала покажет вам") }),
          h("h3", { text: tr("🤝 Sotuv", "🤝 Продажи") }),
          this.field(tr("Jim qolgan mijozga o'zi qayta yozsin", "Сам пишет повторно молчащему клиенту"), "sales.followups", { type: "toggle", hint: tr("ko'pi bilan 2 marta, tunda emas", "максимум 2 раза, не ночью") }),
          h("div", { class: "fields" }, this.field(tr("Necha soatdan keyin qayta yozsin", "Через сколько часов писать повторно"), "sales.followup_hours", { type: "number" })),
          h("h3", { text: tr("💰 Moliya nazorati", "💰 Финансовый контроль") }),
          this.field(tr("Har bir to'lovni men tasdiqlayman", "Каждую оплату подтверждаю я"), "finance.owner_confirms_payment", { type: "toggle", hint: tr("tavsiya etiladi: pul tushganini faqat siz bilasiz", "рекомендуется: только вы знаете, пришли ли деньги") }),
          h("div", { class: "fields" },
            this.field(tr("Sotuvchi bera oladigan eng katta chegirma, %", "Максимальная скидка продавца, %"), "finance.max_discount_percent", { type: "number" }),
            this.field(tr("Shu summadan katta to'lov — alohida tekshiruv", "Оплата больше этой суммы — отдельная проверка"), "finance.big_amount", { type: "number", hint: tr("0 = o'chiq", "0 = выкл.") })));
      } else {
        const up = h("input", { type: "file", accept: ".jpg,.jpeg,.png,.webp,.mp4,.mov", multiple: true });
        up.onchange = async () => { for (const f of up.files) { const fd = new FormData(); fd.append("file", f); try { const d = await api("/api/business/upload", { method: "POST", body: fd }); this.st.media = d.media; } catch (err) { toast(err.message, true); } } this.render(); };
        const miss = st.missing || [];
        body.append(
          h("h3", { text: tr("Mahsulot rasmlari va videolari (reklama uchun)", "Фото и видео товара (для рекламы)") }),
          h("p", { class: "muted small", text: tr("O'z rasmlaringiz bilan yasalgan video ishonchliroq chiqadi. Yuklamasangiz — bepul stok kadrlar ishlatiladi.", "Видео с вашими фото вызывает больше доверия. Без них используются бесплатные стоковые кадры.") }),
          h("label", { class: "ghost bz-file" }, tr("📷 Rasm/video yuklash", "📷 Загрузить фото/видео"), up),
          h("p", { class: "muted small", text: (st.media || []).length ? tr("Yuklangan: ", "Загружено: ") + st.media.join(", ") : tr("Hali fayl yo'q.", "Файлов пока нет.") }),
          h("h3", { text: tr("Tayyor holat", "Готовность") }),
          miss.length ? h("p", { class: "note", text: tr("Yetishmaydi: ", "Не хватает: ") + miss.join(", ") + tr(". Usiz ham ishga tushadi, lekin sotuvchi bu savollarda menejerga ulaydi.", ". Запустится и без этого, но продавец будет передавать такие вопросы менеджеру.") }) : h("p", { class: "ok-t", text: tr("✓ Asosiy ma'lumotlar to'liq.", "✓ Основные данные заполнены.") }),
          !st.llm_ready ? h("p", { class: "note err", text: tr("AI ulanmagan: «Integratsiyalar» → Google Gemini kalitini kiriting. Usiz sotuvchi va agentlar ishlamaydi.", "ИИ не подключён: «Интеграции» → ключ Google Gemini. Без него продавец и агенты не работают.") }) : null,
          h("p", { class: "muted", text: tr(`Ishga tushganda: ${st.agents.length} ta agent, ${st.sellers} ta sotuv menejeri; bilim bazasi yoziladi, 7 kunlik kontent reja tuziladi, Direktor har kuni ertalab reja va kechqurun hisobot beradi.`,
            `При запуске: ${st.agents.length} агентов, менеджеров по продажам: ${st.sellers}; будет записана база знаний, составлен контент-план на 7 дней, Директор каждое утро даёт план, а вечером отчёт.`) }),
          h("div", { class: "bz-agents" }, st.agents.map((a) => h("span", { class: "bz-agent", title: a.role }, a.name + " · " + a.role.split(" — ")[0]))),
          h("button", { class: "send bz-go", type: "button", onclick: () => this.finish() }, p.onboarded ? tr("💾 Saqlash va qayta sozlash", "💾 Сохранить и перенастроить") : tr("🚀 Ishga tushirish", "🚀 Запустить")));
      }
      const nav = h("div", { class: "row bz-nav" },
        this.step > 0 ? h("button", { class: "ghost", type: "button", onclick: () => { this.step--; this.save(true); this.render(); } }, tr("← Orqaga", "← Назад")) : null,
        this.step < steps.length - 1 ? h("button", { class: "send", type: "button", onclick: async () => { await this.save(); this.step++; this.render(); } }, tr("Saqlash va davom etish →", "Сохранить и далее →")) : null);
      put($("bizBody"), 
        !p.onboarded ? h("div", { class: "banner", text: tr("Tanishuv: biznesingiz haqida aytib bering — tizim shunga qarab o'zini sozlaydi (5–10 daqiqa).", "Знакомство: расскажите о бизнесе — система настроится под него (5–10 минут).") }) : null,
        head, body, nav);
    },
    clean() {
      const p = this.p;
      p.products = (p.products || []).filter((x) => (x.name || "").trim());
      p.faq = (p.faq || []).filter((x) => (x.q || "").trim() && (x.a || "").trim());
      const { onboarded, updated, ai, extra, ...rest } = p; // eslint-disable-line no-unused-vars
      return rest;
    },
    async save(quiet) {
      try {
        const values = this.clean();
        if (values.language && values.language !== lang) { lang = values.language; try { localStorage.setItem("rba.lang", lang); } catch { /* yo'q */ } applyLang(); }
        const d = await post("/api/business/save", { values });
        this.st = { ...this.st, ...d };
        this.p = { ...JSON.parse(JSON.stringify(d.profile)), faq: this.p.faq, products: this.p.products };
        if (!quiet) toast(tr("Saqlandi", "Сохранено"));
      } catch (err) { toast(err.message, true); }
    },
    async finish() {
      try {
        const first = !this.p.onboarded;
        const d = await post("/api/business/save", { values: this.clean(), finish: true });
        this.st = { ...this.st, ...d };
        this.p = JSON.parse(JSON.stringify(d.profile));
        this.render();
        toast(first ? tr("Ishga tushdi! Agentlar tayyor. Kontent reja fonda tuzilmoqda.", "Запущено! Агенты готовы. Контент-план составляется в фоне.") : tr("Saqlandi va qayta sozlandi.", "Сохранено и перенастроено."));
        if (first && window.JVShow) setTimeout(() => window.JVShow("office"), 1200);
      } catch (err) { toast(err.message, true); }
    },
  };

  /* ====================== CRM ====================== */
  const Crm = {
    d: null, open: null,
    async load() {
      try { this.d = await api("/api/crm"); this.render(); } catch (err) { put($("crmBody"), h("p", { class: "note err", text: err.message })); }
    },
    render() {
      const d = this.d, s = d.stats;
      const kp = h("div", { class: "kpis" }, [
        [tr("Bitimlar (30 kun)", "Сделки (30 дн.)"), num(s.total), ""],
        [tr("Sotildi", "Продано"), num(s.won), s.conversion + "%"],
        [tr("Sotuv summasi", "Сумма продаж"), num(s.won_amount), ""],
        [tr("Voronkada", "В воронке"), num(s.pipeline_amount), ""],
      ].map(([t, v, sub]) => h("div", { class: "kpi" }, h("span", { text: t }), h("b", { text: v }), h("small", { text: sub }))));
      const cols = h("div", { class: "kanban" }, d.stages.map((st) => {
        const deals = d.deals.filter((x) => x.stage === st.id);
        return h("div", { class: "kcol k-" + st.id },
          h("div", { class: "khead" }, h("b", { text: st.title }), h("span", { class: "muted", text: deals.length })),
          deals.slice(0, 60).map((x) => h("button", { class: "kcard" + (x.unread ? " unread" : ""), type: "button", onclick: () => this.show(x.id) },
            h("b", { text: x.who || x.title || "#" + x.id }),
            h("small", { text: (x.channel || "—") + (x.amount ? " · " + num(x.amount) + " " + (x.currency || "") : "") }),
            x.products ? h("small", { class: "muted", text: x.products.slice(0, 60) }) : null,
            x.last_text ? h("small", { class: "muted", text: (x.last_role === "customer" ? "👤 " : "🤖 ") + x.last_text.slice(0, 60) }) : null)),
          !deals.length ? h("p", { class: "muted small", text: "—" }) : null);
      }));
      put($("crmBody"), kp,
        !d.deals.length ? h("p", { class: "muted", text: tr("Hali bitim yo'q. Mijoz yozishi bilan bitim o'zi ochiladi. Sinash: «Sotuvchi» bo'limi → «Sinov suhbati».", "Сделок пока нет. Сделка откроется сама, как только клиент напишет. Проверить: раздел «Продавец» → «Тестовый чат».") }) : null,
        cols, h("div", { id: "crmDeal" }));
      if (this.open) this.show(this.open);
    },
    async show(id) {
      this.open = id;
      let x;
      try { x = await api("/api/crm/deal/" + id); } catch (err) { toast(err.message, true); return; }
      const d = x.deal;
      const stage = h("select", {}, this.d.stages.map((s) => h("option", { value: s.id, selected: s.id === d.stage }, s.title)));
      const amount = h("input", { type: "number", value: d.amount == null ? "" : d.amount, placeholder: tr("Summa", "Сумма") });
      const note = h("input", { placeholder: tr("Eslatma qo'shish…", "Добавить заметку…") });
      const save = async () => {
        try {
          await post("/api/crm/update", { id, stage: stage.value, amount: amount.value === "" ? null : Number(amount.value), note: note.value });
          toast(tr("Saqlandi", "Сохранено")); this.load();
        } catch (err) { toast(err.message, true); }
      };
      put($("crmDeal"), h("div", { class: "bz-card deal" },
        h("div", { class: "row" }, h("h3", { text: `#${d.id} ${d.title || ""}` }), h("button", { class: "ghost sm", type: "button", onclick: () => { this.open = null; put($("crmDeal"), ); } }, "✕")),
        h("p", { class: "muted", text: `${tr("Mijoz", "Клиент")}: ${d.who || "—"} · ${tr("tel", "тел")}: ${d.phone || "—"} · ${tr("kanal", "канал")}: ${d.channel || "—"}` + (d.address ? ` · ${d.address}` : "") }),
        d.products ? h("p", { text: "📦 " + d.products }) : null,
        d.next_action ? h("p", { class: "muted", text: `⏭ ${d.next_action} ${d.next_action_at || ""}` }) : null,
        h("div", { class: "row" }, stage, amount, note, h("button", { class: "send", type: "button", onclick: save }, tr("Saqlash", "Сохранить"))),
        h("p", { class: "muted small", text: tr("«Sotildi»ga o'tkazsangiz — moliyada tasdiqlangan tushum yoziladi.", "При переводе в «Продано» в финансах запишется подтверждённый доход.") }),
        h("div", { class: "deal-cols" },
          h("div", {}, h("h4", { text: tr("Tarix", "История") }), x.activities.map((a) => h("p", { class: "small" }, h("span", { class: "muted", text: a.ts.slice(5, 16) + " · " + a.who + " · " }), a.text))),
          h("div", {}, h("h4", { text: tr("Suhbat", "Переписка") }), x.messages.slice(-15).map((m) => h("p", { class: "small " + (m.role === "customer" ? "" : "muted") }, (m.role === "customer" ? "👤 " : m.role === "owner" ? "🧑‍💼 " : "🤖 ") + m.text.slice(0, 300)))))));
      $("crmDeal").scrollIntoView({ behavior: "smooth", block: "nearest" });
    },
  };

  /* ====================== MOLIYA ====================== */
  const Fin = {
    async load() {
      try { this.render(await api("/api/finance?days=30")); } catch (err) { put($("finBody"), h("p", { class: "note err", text: err.message })); }
    },
    render(d) {
      const s = d.summary, t = d.today, cur = s.currency;
      const kp = (x, title) => h("div", { class: "kpis" }, [
        [title + " — " + tr("tasdiqlangan tushum", "подтверждённый доход"), money(x.income, cur), x.income_count + tr(" ta to'lov", " оплат")],
        [tr("Tasdiq kutmoqda", "Ждёт подтверждения"), money(x.awaiting, cur), x.awaiting_count + tr(" ta", " шт.")],
        [tr("Buyurtma bor, to'lov kutilmoqda", "Заказ есть, оплата ожидается"), money(x.expected, cur), x.expected_count + tr(" ta", " шт.")],
        [tr("Xarajat", "Расходы"), money(x.expense, cur), ""],
        [tr("Reklama", "Реклама"), x.ad_spend ? Number(x.ad_spend).toFixed(2) + " " + x.ad_currency : "—", x.cost_per_sale ? tr("1 sotuv: ", "1 продажа: ") + x.cost_per_sale + " " + x.ad_currency : ""],
        [tr("Sof natija", "Чистый результат"), money(x.profit, cur), tr("konversiya ", "конверсия ") + x.conversion + "%"],
      ].map(([a, v, sub]) => h("div", { class: "kpi" }, h("span", { text: a }), h("b", { text: v }), h("small", { text: sub }))));
      const decide = async (id, approve) => {
        const note = approve ? "" : (prompt(tr("Rad etish sababi (ixtiyoriy):", "Причина отказа (необязательно):")) || "");
        try { await post("/api/finance/decide", { id, approve, note }); toast(approve ? tr("Tasdiqlandi", "Подтверждено") : tr("Rad etildi", "Отклонено")); this.load(); } catch (err) { toast(err.message, true); }
      };
      const row = (e, act) => h("tr", {},
        h("td", { text: "#" + e.id }), h("td", { text: e.day }), h("td", { text: d.kinds[e.kind] || e.kind }),
        h("td", { class: "r", text: num(e.amount) + " " + e.currency }),
        h("td", {}, e.deal_title || e.category || "", e.method ? h("small", { class: "muted", text: " · " + e.method }) : null, e.note ? h("small", { class: "muted", text: " · " + e.note }) : null,
          e.flags ? h("div", { class: "flag", text: "⚠️ " + e.flags }) : null),
        h("td", {}, act ? h("div", { class: "row" },
          h("button", { class: "send sm", type: "button", onclick: () => decide(e.id, true) }, tr("✓ Tasdiqlash", "✓ Подтвердить")),
          h("button", { class: "ghost sm", type: "button", onclick: () => decide(e.id, false) }, tr("Rad etish", "Отклонить"))) : (d.statuses[e.status] || e.status)));
      const table = (rows, act) => h("table", { class: "tbl" }, h("tbody", {}, rows.map((e) => row(e, act))));
      const kind = h("select", {}, [["expense", tr("Xarajat", "Расход")], ["income", tr("Tushum (naqd va h.k.)", "Доход (наличные и т.п.)")], ["refund", tr("Qaytarilgan pul", "Возврат")]].map(([v, x]) => h("option", { value: v }, x)));
      const amount = h("input", { type: "number", placeholder: tr("Summa", "Сумма") });
      const cat = h("input", { placeholder: tr("Toifa (ijara, maosh, tovar…)", "Категория (аренда, зарплата, товар…)") });
      const note = h("input", { placeholder: tr("Izoh", "Комментарий") });
      const add = async () => {
        try { await post("/api/finance/add", { kind: kind.value, amount: Number(amount.value), category: cat.value, note: note.value }); toast(tr("Yozildi", "Записано")); this.load(); } catch (err) { toast(err.message, true); }
      };
      put($("finBody"), 
        kp(t, tr("Bugun", "Сегодня")), kp(s, tr("30 kun", "30 дней")),
        h("h3", { text: tr("🧾 Tasdig'ingizni kutmoqda", "🧾 Ждёт вашего подтверждения") }),
        d.review.length ? table(d.review, true) : h("p", { class: "muted", text: tr("Tekshiruvda yozuv yo'q.", "Записей на проверке нет.") }),
        h("div", { class: "row" }, h("button", { class: "ghost", type: "button", onclick: async () => { try { const r = await post("/api/finance/review"); toast(tr(`Nazoratchi: ${r.auto} ta tasdiqlandi, ${r.waiting + r.flagged} ta sizni kutmoqda`, `Контролёр: подтверждено ${r.auto}, ждут вас ${r.waiting + r.flagged}`)); this.load(); } catch (err) { toast(err.message, true); } } }, tr("🔍 Nazoratchini hozir ishga tushirish", "🔍 Запустить контролёра сейчас"))),
        d.pending.length ? h("h3", { text: tr("📦 Buyurtma bor, to'lov kutilmoqda", "📦 Заказ есть, оплата ожидается") }) : null,
        d.pending.length ? table(d.pending, false) : null,
        h("h3", { text: tr("➕ Yozuv qo'shish", "➕ Добавить запись") }), h("div", { class: "row" }, kind, amount, cat, note, h("button", { class: "send", type: "button", onclick: add }, tr("Qo'shish", "Добавить"))),
        h("h3", { text: tr("Oxirgi yozuvlar", "Последние записи") }),
        d.recent.length ? table(d.recent, false) : h("p", { class: "muted", text: tr("Hali yozuv yo'q.", "Записей пока нет.") }));
    },
  };

  /* ====================== MARKETING ====================== */
  const Mkt = {
    async load() {
      try { this.render(await api("/api/marketing")); } catch (err) { put($("mktBody"), h("p", { class: "note err", text: err.message })); }
    },
    async act(action, body, confirmText) {
      if (this.busy) return;   // ikki marta bosilsa — ikkinchisi e'tiborga olinmaydi (post ikki marta joylanmasin)
      if (confirmText && !confirm(confirmText)) return;
      this.busy = true;
      $("mktBody").querySelectorAll("button").forEach((b) => (b.disabled = true));
      try {
        const r = await post("/api/marketing/" + action, body);
        toast(r.message || "OK", !r.ok);
      } catch (err) { toast(err.message, true); }
      this.busy = false;
      this.load();
    },
    render(d) {
      const ST = { publishing: tr("joylanmoqda…", "публикуется…"), plan: tr("rejada", "в плане"), ready: tr("tayyor — tasdiq kutmoqda", "готов — ждёт подтверждения"), published: tr("joylangan", "опубликован"), error: tr("xato", "ошибка"), skipped: tr("bekor", "отменён") };
      const queue = d.queue.length ? h("table", { class: "tbl" }, h("tbody", {}, d.queue.map((p) => h("tr", {},
        h("td", { text: p.day || "" }), h("td", {}, h("b", { text: p.topic || "" }), p.hook ? h("div", { class: "muted small", text: "🎣 " + p.hook }) : null,
          p.result ? h("div", { class: "small " + (p.status === "error" ? "flag" : "muted"), text: p.result }) : null,
          p.media ? h("a", { class: "small", href: "/workspace/" + p.media.replace(/\\/g, "/").split("/workspace/")[1], target: "_blank", text: tr("▶ videoni ko'rish", "▶ посмотреть видео") }) : null),
        h("td", { text: ST[p.status] || p.status }),
        h("td", {}, h("div", { class: "row" },
          p.status === "plan" ? h("button", { class: "ghost sm", type: "button", onclick: () => this.act("produce", { id: p.id }) }, tr("🎬 Yasash", "🎬 Сделать")) : null,
          p.status === "ready" ? h("button", { class: "send sm", type: "button", onclick: () => this.act("publish", { id: p.id }, tr("Bu post ulangan tarmoqlarga OMMAGA joylanadi. Davom etamizmi?", "Пост будет ОПУБЛИКОВАН в подключённых сетях. Продолжить?")) }, tr("📣 Joylash", "📣 Опубликовать")) : null,
          ["plan", "ready"].includes(p.status) ? h("button", { class: "ghost sm", type: "button", onclick: () => this.act("skip", { id: p.id }) }, "✕") : null)))))) :
        h("p", { class: "muted", text: tr("Navbat bo'sh.", "Очередь пуста.") });
      const ads = d.ads || {};
      const camps = (d.campaigns || []).length ? h("table", { class: "tbl" }, h("tbody", {}, d.campaigns.map((c) => h("tr", {},
        h("td", { text: c.created || "" }), h("td", {}, h("b", { text: c.name }), h("div", { class: "muted small", text: `${c.goal} · ${c.daily_budget} ${c.currency}/${tr("kun", "день")}` })),
        h("td", { text: c.status === "ACTIVE" ? tr("🟢 faol", "🟢 активна") : tr("⏸ to'xtatilgan", "⏸ остановлена") }),
        h("td", {}, c.status === "ACTIVE"
          ? h("button", { class: "ghost sm", type: "button", onclick: () => this.act("ad_pause", { campaign_id: c.campaign_id }) }, tr("To'xtatish", "Остановить"))
          : h("button", { class: "send sm", type: "button", onclick: () => this.act("ad_resume", { campaign_id: c.campaign_id }, tr(`Reklama yoqiladi va reklama kabinetingizdan kuniga ${c.daily_budget} ${c.currency} gacha pul sarflaydi. Yoqaymi?`, `Реклама включится и будет тратить до ${c.daily_budget} ${c.currency} в день из вашего кабинета. Включить?`)) }, tr("Yoqish", "Включить"))))))) :
        h("p", { class: "muted", text: tr("Hali kampaniya yo'q. RBA'ga yozing: «Instagram uchun reklama tayyorla».", "Кампаний пока нет. Напишите RBA: «Подготовь рекламу для Instagram».") });
      const ins = (d.insights || []).length ? h("table", { class: "tbl" }, h("thead", {}, h("tr", {}, [tr("Kampaniya (7 kun)", "Кампания (7 дн.)"), tr("Sarf", "Расход"), tr("Ko'rsatish", "Показы"), "CTR", tr("Yozishma", "Диалоги"), tr("1 natija", "Цена результата")].map((x) => h("th", { text: x })))),
        h("tbody", {}, d.insights.map((r) => h("tr", {}, h("td", { text: r.name }), h("td", { class: "r", text: r.spend.toFixed(2) }), h("td", { class: "r", text: num(r.impressions) }), h("td", { class: "r", text: r.ctr + "%" }), h("td", { class: "r", text: num(r.messages || r.leads || r.link_clicks) }), h("td", { class: "r", text: r.cost_per_result == null ? "—" : r.cost_per_result }))))) : null;
      put($("mktBody"), 
        h("h3", { text: tr("🎬 Kontent navbati", "🎬 Очередь контента") }),
        h("p", { class: "muted small", text: tr("Ulangan tarmoqlar: ", "Подключённые сети: ") + (d.platforms.length ? d.platforms.join(", ") : tr("hali yo'q — «Integratsiyalar»da ulang", "пока нет — подключите в «Интеграциях»")) +
          " · " + tr("avtomatik joylash: ", "автопубликация: ") + ((d.content || {}).auto_publish ? tr("yoqilgan", "включена") : tr("o'chiq (har postni o'zingiz tasdiqlaysiz)", "выключена (каждый пост подтверждаете вы)")) }),
        d.busy ? h("p", { class: "note", text: tr("Hozir video yasalmoqda…", "Сейчас создаётся видео…") }) : null,
        h("div", { class: "row" }, h("button", { class: "ghost", type: "button", onclick: () => this.act("plan", { days: 7 }) }, tr("🗓 7 kunlik reja tuzish", "🗓 Составить план на 7 дней")),
          h("button", { class: "ghost", type: "button", onclick: () => this.load() }, tr("↻ Yangilash", "↻ Обновить"))),
        queue,
        h("h3", { text: tr("📣 Reklama (target)", "📣 Реклама (таргет)") }),
        h("p", { class: "muted small", text: tr("Kunlik chegara: ", "Дневной лимит: ") + (ads.daily_budget || 0) + " " + (ads.currency || "USD") + " · " +
          (ads.auto_launch ? tr("tizim o'zi yoqadi", "система включает сама") : tr("har kampaniyani o'zingiz yoqasiz", "каждую кампанию включаете вы")) +
          (d.spend_today ? " · " + tr("bugun sarflandi: ", "потрачено сегодня: ") + d.spend_today.spend.toFixed(2) + " " + d.spend_today.currency : "") }),
        !d.meta_connected ? h("p", { class: "note", text: tr("Meta reklama kabineti ulanmagan («Integratsiyalar» → Meta reklama).", "Рекламный кабинет Meta не подключён («Интеграции» → Meta реклама).") }) : null,
        d.ads_error ? h("p", { class: "note err", text: d.ads_error }) : null,
        camps, ins,
        d.meta_connected ? h("div", { class: "row" }, h("button", { class: "ghost", type: "button", onclick: () => this.act("ad_pause_all", {}) }, tr("🛑 Hamma reklamani to'xtatish", "🛑 Остановить всю рекламу"))) : null);
    },
  };

  /* ---------- ulash ---------- */
  window.RBA = {
    onShow(view) {
      if (view === "biz") Biz.load();
      if (view === "crm") Crm.load();
      if (view === "fin") Fin.load();
      if (view === "mkt") Mkt.load();
    },
    onEvent(ev) {
      if (ev.type === "crm_deal" && !$("view-crm").hidden) Crm.load();
      if (ev.type === "finance_changed" && !$("view-fin").hidden) Fin.load();
    },
  };
  const sel = $("langSel");
  if (sel) sel.onchange = () => { lang = sel.value; try { localStorage.setItem("rba.lang", lang); } catch { /* yo'q */ } applyLang(); const cur = document.querySelector("#tabs button.active"); if (cur) window.RBA.onShow(cur.dataset.view); };
  applyLang();
  // Birinchi ochilish: tanishuv tugamagan bo'lsa — «Biznes» bo'limiga olib boradi
  api("/api/business").then((st) => {
    if (st.profile.language && !localStorage.getItem("rba.lang")) { lang = st.profile.language; applyLang(); }
    if (!st.profile.onboarded && window.JVShow) window.JVShow("biz");
    else { const cur = document.querySelector("#tabs button.active"); if (cur) window.RBA.onShow(cur.dataset.view); }
  }).catch(() => { /* kirish sahifasi */ });
})();
