"use strict";

const $ = (id) => document.getElementById(id);
const ui = {
  orb: $("orb"), state: $("state"), messages: $("messages"), empty: $("empty"), scroll: $("scroll"),
  input: $("input"), send: $("send"), mic: $("mic"), newChat: $("newChat"),
  settingsBtn: $("settingsBtn"), settings: $("settings"), voice: $("voice"), lang: $("lang"),
  speak: $("speakToggle"), wake: $("wakeToggle"), auto: $("autoToggle"), meta: $("meta"), keyBanner: $("keyBanner"),
};

const prefs = {
  get(key, fallback) {
    try { const v = localStorage.getItem("jarvis." + key); return v === null ? fallback : JSON.parse(v); }
    catch { return fallback; }
  },
  set(key, value) { try { localStorage.setItem("jarvis." + key, JSON.stringify(value)); } catch { /* yo'q */ } },
};

/* ================= Markdown (xavfsiz, kichik) ================= */
function esc(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function inline(s) {
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
  s = s.replace(/\[([^\]]+)\]\(((?:https?:\/\/|\/workspace\/)[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[+i]}</code>`);
}
const LIST_RE = /^\s*([-*•]|\d+[.)])\s+(.*)/;
const ROW_RE = /^\s*\|.*\|\s*$/;
function md(src) {
  const lines = src.replace(/\r/g, "").split("\n");
  let html = "";
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      html += `<pre><code>${esc(buf.join("\n"))}</code></pre>`;
      continue;
    }
    if (!line.trim()) { i++; continue; }
    const h = line.match(/^(#{1,6})\s+(.*)/);
    if (h) {
      const tag = h[1].length <= 2 ? "h3" : "h4";
      html += `<${tag}>${inline(esc(h[2]))}</${tag}>`;
      i++;
      continue;
    }
    if (ROW_RE.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(esc(c.trim())));
      let t = "<table><thead><tr>" + cells(line).map((c) => `<th>${c}</th>`).join("") + "</tr></thead><tbody>";
      i += 2;
      while (i < lines.length && ROW_RE.test(lines[i])) {
        t += "<tr>" + cells(lines[i]).map((c) => `<td>${c}</td>`).join("") + "</tr>";
        i++;
      }
      html += t + "</tbody></table>";
      continue;
    }
    const li = line.match(LIST_RE);
    if (li) {
      const tag = /\d/.test(li[1]) ? "ol" : "ul";
      let items = "";
      while (i < lines.length) {
        const m = lines[i].match(LIST_RE);
        if (!m) break;
        items += `<li>${inline(esc(m[2]))}</li>`;
        i++;
      }
      html += `<${tag}>${items}</${tag}>`;
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^\s*```/.test(lines[i]) && !/^#{1,6}\s/.test(lines[i])
           && !LIST_RE.test(lines[i]) && !ROW_RE.test(lines[i])) {
      para.push(lines[i++]);
    }
    if (!para.length) para.push(lines[i++]);
    html += `<p>${para.map((l) => inline(esc(l))).join("<br>")}</p>`;
  }
  return html;
}

// Javobda ishchi papkadagi rasm/video yo'li bo'lsa ("yuklamalar/skrinshot-….png") — o'zini ko'rsatamiz
const MEDIA_RE = /(?<![\w/:.\\-])((?:[A-Za-z]:[\\/](?:[^\s`'"<>|]*?[\\/])?workspace[\\/])?(?:[\w.\-]+[\\/])*[\w.\-]+\.(png|jpe?g|webp|gif|mp4))(?![\w])/gi;
function media(raw) {
  const seen = new Set();
  let out = "";
  const text = raw.replace(/https?:\/\/\S+/g, " ");
  for (const m of text.matchAll(MEDIA_RE)) {
    let p = m[1].replace(/\\/g, "/").replace(/^[A-Za-z]:\/(?:.*?\/)?workspace\//i, "");
    if (/^[A-Za-z]:/.test(p) || p.includes("..") || seen.has(p) || seen.size >= 6) continue;
    seen.add(p);
    const src = "/workspace/" + p.split("/").map(encodeURIComponent).join("/");
    out += m[2].toLowerCase() === "mp4"
      ? `<video class="shot" src="${src}" controls preload="metadata" onerror="this.remove()"></video>`
      : `<a href="${src}" target="_blank"><img class="shot" src="${src}" alt="" onerror="this.parentNode.remove()"></a>`;
  }
  return out;
}

/* ================= Holat ================= */
let ws = null;
let connected = false;
let busy = false;
let speaking = false;
let phase = ""; // vaqtinchalik holat ("Miya ishga tushirilmoqda…", "2-sahna tayyor") — tarixga yozilmaydi
let bot = null; // joriy Jarvis javobi: {bubble, seg, raw, hadText}
const toolEls = new Map();

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function nearBottom() {
  const s = ui.scroll;
  return s.scrollHeight - s.scrollTop - s.clientHeight < 140;
}
function toBottom(force) {
  if (force || nearBottom()) ui.scroll.scrollTop = ui.scroll.scrollHeight;
}
function append(node) {
  const stick = nearBottom();
  ui.empty.hidden = true;
  ui.messages.append(node);
  if (stick) toBottom(true);
}

function addUser(text) {
  const row = el("div", "msg user");
  row.append(el("div", "bubble", text));
  append(row);
  toBottom(true);
}
function ensureBot() {
  if (bot) return bot;
  const row = el("div", "msg bot");
  row.append(el("div", "avatar", "J"));
  const bubble = el("div", "bubble");
  const typing = el("div", "typing");
  typing.innerHTML = "<span></span><span></span><span></span>";
  bubble.append(typing);
  row.append(bubble);
  append(row);
  bot = { bubble, typing, seg: null, raw: "", hadText: false };
  return bot;
}
function dropTyping() {
  if (bot && bot.typing) { bot.typing.remove(); bot.typing = null; }
}
let renderQueued = false;
function addDelta(text) {
  ensureBot();
  dropTyping();
  if (!bot.seg) {
    bot.seg = el("div", "text");
    bot.raw = "";
    bot.bubble.append(bot.seg);
  }
  bot.raw += text;
  bot.hadText = true;
  if (!renderQueued) {
    renderQueued = true;
    requestAnimationFrame(() => {
      renderQueued = false;
      if (bot && bot.seg) { bot.seg.innerHTML = md(bot.raw) + media(bot.raw); toBottom(); }
    });
  }
}
function flushRender() {
  if (bot && bot.seg) bot.seg.innerHTML = md(bot.raw) + media(bot.raw);
}
function addTool(ev) {
  ensureBot();
  dropTyping();
  flushRender();
  const row = el("div", "tool" + (ev.sub ? " sub" : ""));
  row.append(el("span", "ic"), el("b", "", ev.label));
  const d = el("span", "d", ev.detail || "");
  d.title = ev.detail || "";
  row.append(d);
  bot.bubble.append(row);
  bot.seg = null;
  toolEls.set(ev.id, row);
  toBottom();
}
function closeBot() {
  if (!bot) return;
  flushRender();
  dropTyping();
  if (!bot.bubble.childNodes.length) bot.bubble.closest(".msg").remove();
  bot = null;
}
function note(text, kind) {
  closeBot();
  append(el("div", "note" + (kind ? " " + kind : ""), text));
}

function addPermission(ev) {
  closeBot();
  const card = el("div", "perm");
  card.dataset.id = ev.id;
  card.append(el("h4", "", `Ruxsat kerak: ${ev.label}`));
  card.append(el("pre", "", ev.detail || ev.tool));
  const row = el("div", "row");
  const mk = (label, cls, decision, verdict) => {
    const b = el("button", cls, label);
    b.onclick = () => {
      send({ type: "permission", id: ev.id, decision });
      card.querySelector(".verdict").textContent = verdict;
      card.classList.add("closed");
    };
    return b;
  };
  row.append(
    mk("Ruxsat beraman", "yes", "allow", "✓ Ruxsat berildi"),
    mk("Bu suhbatda doim", "", "always", "✓ Bu suhbat davomida doim ruxsat"),
    mk("Rad etaman", "no", "deny", "✕ Rad etildi"),
  );
  card.append(row, el("div", "verdict"));
  append(card);
  toBottom(true);
  if (prefs.get("speak", true) && !speaking) speak("Ruxsatingiz kerak.");
}
function closePermission(id) {
  const card = ui.messages.querySelector(`.perm[data-id="${CSS.escape(String(id))}"]`);
  if (card && !card.classList.contains("closed")) {
    card.classList.add("closed");
    card.querySelector(".verdict").textContent = "Yopildi";
  }
}

function finishTurn(ev) {
  if (ev.result && !(bot && bot.hadText) && !ev.error) addDelta(ev.result);
  if (bot) {
    flushRender();
    dropTyping();
    bot.bubble.querySelectorAll(".tool:not(.done):not(.fail)").forEach((t) => t.classList.add("done"));
    const parts = [];
    if (ev.seconds != null) parts.push(`${ev.seconds} s`);
    if (ev.model) parts.push(ev.model);
    parts.push(ev.cost != null ? `$${Number(ev.cost).toFixed(3)}` : "bepul");
    const cost = el("div", "cost", parts.join(" · "));
    if (ev.result && !ev.error) {  // har javobni qo'lda ham eshitish mumkin (telefon avtomatik ovozni to'xtatsa)
      const say = el("button", "say", "🔊");
      say.type = "button";
      say.title = "Ovozda eshitish";
      cost.append(say);
    }
    bot.bubble.append(cost);
  }
  closeBot();
  saveHistory();
  // Faqat savol bergan qurilma gapiradi (telefon va kompyuter birga ochiq bo'lsa — ikki ovoz bo'lmasin).
  // Telegram/ofisdan kelgan vazifada — faqat ko'rinib turgan oyna.
  const mine = turnMine === null ? !document.hidden : turnMine;
  turnMine = null;
  if (ev.result && !ev.error && ui.speak.checked && mine) speak(ev.result);
}

function saveHistory() {
  let html = ui.messages.innerHTML;
  while (html.length > 400000 && ui.messages.firstChild) {
    ui.messages.firstChild.remove();
    html = ui.messages.innerHTML;
  }
  prefs.set("history", html);
}
function restoreHistory() {
  const html = prefs.get("history", "");
  if (!html) return;
  ui.messages.innerHTML = html;
  ui.messages.querySelectorAll(".perm").forEach((c) => c.classList.add("closed"));
  ui.messages.querySelectorAll(".typing").forEach((t) => t.remove());
  ui.messages.querySelectorAll(".note.wait").forEach((n) => n.remove());
  ui.messages.querySelectorAll(".note.err").forEach((n) => { if (/Server bilan aloqa yo'q/.test(n.textContent)) n.remove(); });
  // Eski versiyada saqlanib qolgan vaqtinchalik xabarlarni olib tashlaymiz
  ui.messages.querySelectorAll(".note:not(.err):not(.rem)").forEach((n) => {
    if (/ishga tushirilmoqda|sahna tayyor|yasalmoqda|topildi, batafsil/.test(n.textContent)) n.remove();
  });
  ui.empty.hidden = true;
  requestAnimationFrame(() => toBottom(true));
}

/* ================= Server bilan aloqa ================= */
// Telefonda ilova fonga o'tganda yoki internet almashganda ulanish uziladi —
// darhol qayta ulanamiz, yozilgan xabar yo'qolmaydi (ulanish bilan yuboriladi).
let retryTimer = null;
let openTimer = null;
let retryDelay = 1000;
let lastPong = Date.now();
const outbox = [];

function connect() {
  clearTimeout(retryTimer); retryTimer = null;
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  const sock = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws = sock;
  clearTimeout(openTimer);
  openTimer = setTimeout(() => { if (sock.readyState === WebSocket.CONNECTING) sock.close(); }, 8000);
  sock.onopen = () => {
    clearTimeout(openTimer);
    connected = true; retryDelay = 1000; lastPong = Date.now();
    while (outbox.length && sock.readyState === WebSocket.OPEN) sock.send(JSON.stringify(outbox.shift()));
    document.querySelectorAll(".note.wait").forEach((n) => n.remove());
    refresh();
  };
  sock.onclose = () => {
    clearTimeout(openTimer);
    if (ws !== sock) return;  // eski ulanish — yangisi allaqachon ochilgan
    connected = false; busy = false; refresh();
    // parol muddati tugagan/kiritilmagan bo'lsa — kirish sahifasiga
    fetch("/api/integrations").then((r) => { if (r.status === 401) location.href = "/login"; }).catch(() => {});
    retryTimer = setTimeout(connect, retryDelay);
    retryDelay = Math.min(retryDelay * 2, 8000);
  };
  sock.onmessage = (e) => { lastPong = Date.now(); handle(JSON.parse(e.data)); };
}
function reconnectNow() {
  retryDelay = 1000;
  if (ws && ws.readyState === WebSocket.OPEN && Date.now() - lastPong < 50000) return;
  if (ws && ws.readyState === WebSocket.OPEN) ws.close();  // "tirik"dek ko'rinadi, lekin javob yo'q
  connect();
}
// ilovaga qaytganda / internet qaytganda — kutmasdan ulanamiz
document.addEventListener("visibilitychange", () => { if (!document.hidden) reconnectNow(); });
window.addEventListener("online", reconnectNow);
window.addEventListener("focus", reconnectNow);
// tunnel bo'sh ulanishni uzib qo'ymasin — har 20 soniyada "tirikman" signali
setInterval(() => {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send('{"type":"ping"}');
  if (!document.hidden && Date.now() - lastPong > 60000) reconnectNow();
}, 20000);

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(JSON.stringify(obj)); return true; }
  return false;
}
// chat xabarlari: ulanish yo'q bo'lsa navbatga qo'yiladi va ulanish bilan yuboriladi
let mySent = null;     // shu qurilmadan yuborilgan oxirgi xabar
let turnMine = null;   // joriy javob kimniki: true — shu qurilma so'radi, false — boshqa qurilma, null — noma'lum
function sendOrQueue(obj) {
  if (obj.type === "user") mySent = obj.text;
  if (send(obj)) return true;
  outbox.length = 0;  // faqat oxirgi xabar — takrorlanmasin
  outbox.push(obj);
  if (!document.querySelector(".note.wait")) note("Ulanmoqda… xabaringiz ulanish tiklanishi bilan yuboriladi.", "wait");
  reconnectNow();
  return false;
}

const officeBusy = new Map();
function handle(ev) {
  switch (ev.type) {
    case "status":
      busy = ev.busy;
      ui.auto.checked = ev.auto;
      setAutoPill(ev.auto);
      ui.keyBanner.hidden = ev.has_key;
      ui.meta.textContent = `Miya: ${ev.engine === "claude" ? "Claude (pullik)" : "bepul modellar"} · ` +
        `oxirgi model: ${ev.model} · Ishchi papka: ${ev.workspace}`;
      refresh();
      break;
    case "user_echo":
      turnMine = mySent !== null && ev.text === mySent;
      mySent = null;
      closeBot();
      addUser(ev.text);
      ensureBot();
      break;
    case "delta":
      if (phase) { phase = ""; refresh(); }
      addDelta(ev.text);
      break;
    case "retract":
      if (bot && bot.seg) { bot.seg.remove(); bot.seg = null; bot.raw = ""; }
      break;
    case "seller_message":
    case "seller_event":
      if (window.JVSeller) window.JVSeller.onEvent(ev);
      break;
    case "crm_deal":
    case "finance_changed":
      if (window.RBA) window.RBA.onEvent(ev);
      break;
    case "office":
    case "office_report":
    case "office_agent":
      if (ev.type === "office_agent") {
        officeBusy.set(ev.id, ev.status === "work");
        const b = document.getElementById("officeBusy");
        if (b) b.hidden = ![...officeBusy.values()].some(Boolean);
      }
      if (window.JVOffice) window.JVOffice.onEvent(ev);
      break;
    case "tool": addTool(ev); break;
    case "tool_done": {
      const t = toolEls.get(ev.id);
      if (t) t.classList.add(ev.error ? "fail" : "done");
      break;
    }
    case "permission": addPermission(ev); break;
    case "permission_closed": closePermission(ev.id); break;
    case "notice": note(ev.text); break;
    case "phase": phase = ev.text; refresh(); break;
    case "error": note(ev.text, "err"); break;
    case "done": phase = ""; finishTurn(ev); refresh(); break;
    case "cleared":
      bot = null;
      toolEls.clear();
      ui.messages.innerHTML = "";
      ui.empty.hidden = false;
      prefs.set("history", "");
      break;
    case "reminder":
      note(`⏰ Eslatma (${ev.time}): ${ev.text}`, "rem");
      saveHistory();
      speak(`Eslatma. ${ev.text}`);
      try { if (Notification.permission === "granted") new Notification("RBA Biznes — eslatma", { body: ev.text }); } catch { /* yo'q */ }
      break;
    default: break;
  }
}

/* ================= Yuborish ================= */
function submit() {
  const text = ui.input.value.trim();
  if (!text) return;
  if (busy) { note("Hozir bandman. To'xtatish uchun qizil tugmani bosing."); return; }
  if (!ui.keyBanner.hidden) { note("Avval Integratsiyalar bo'limida Google Gemini kalitini kiriting (bepul).", "err"); return; }
  sendOrQueue({ type: "user", text });
  ui.input.value = "";
  autosize();
  stopSpeaking();
  try { if (window.Notification && Notification.permission === "default") Notification.requestPermission(); } catch { /* yo'q */ }
}
function autosize() {
  ui.input.style.height = "auto";
  ui.input.style.height = Math.min(ui.input.scrollHeight, 200) + "px";
}

/* ================= Ovoz chiqarish (TTS) ================= */
let audio = null;
let speakSeq = 0;
async function speak(text) {
  stopSpeaking();
  const seq = ++speakSeq;  // ketma-ket ikki marta chaqirilsa — faqat oxirgisi gapiradi
  try {
    let r = null;
    for (let i = 0; i < 2; i++) {  // telefonda internet bir lahza uzilsa — yana bir urinish
      try {
        r = await fetch("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, voice: ui.voice.value }),
        });
        if (r.ok || r.status < 500) break;
      } catch (e) { if (i) throw e; }
      await new Promise((ok) => setTimeout(ok, 800));
    }
    if (!r.ok) throw new Error(await r.text());
    const blob = await r.blob();
    if (seq !== speakSeq) return;  // bu orada yangi ovoz boshlandi yoki to'xtatildi
    stopSpeaking();
    const url = URL.createObjectURL(blob);
    const a = new Audio(url);
    audio = a;
    const cleanup = () => {
      if (audio !== a) return;
      audio = null;
      speaking = false;
      URL.revokeObjectURL(url);
      refresh();
      resumeListening();
    };
    a.onended = cleanup;
    a.onerror = cleanup;
    a._cleanup = cleanup;
    speaking = true;
    pauseListening();
    refresh();
    await a.play();
  } catch (err) {
    speaking = false;
    refresh();
    resumeListening();
    console.warn("TTS:", err);
    ttsFailed(err);
  }
}
let ttsWarnedAt = 0;
function ttsFailed(err) {  // ovoz chiqmasa — jim qolmay, sababini va 🔊 tugmasini aytamiz
  if (err && err.name === "AbortError") return;  // egasi o'zi to'xtatdi
  if (Date.now() - ttsWarnedAt < 60000) return;
  ttsWarnedAt = Date.now();
  const blocked = err && err.name === "NotAllowedError";
  note(blocked ? "🔇 Telefon ovozni o'zi qo'yishga ruxsat bermadi — javob ostidagi 🔊 tugmasini bosing."
    : `🔇 Ovoz chiqmadi (${String((err && err.message) || err).slice(0, 120)}) — javob ostidagi 🔊 ni bosing.`, "err");
}
function stopSpeaking() {
  if (audio) { const a = audio; a.pause(); a._cleanup(); }
  else speakSeq++;  // hali yuklanayotgan ovoz ham chiqmasin
}

/* ================= Ovozni tanish (mikrofon) ================= */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const WAKE = /(^|[\s,.!?])(jarvis|jarviz|djarvis|jarvi|джарвис|жарвис|джарвиз)[\s,.!?]*/i;
let rec = null;
let recMode = null; // "ptt" | "wake"
let awaiting = false;
let awaitTimer = null;

function startRec(mode) {
  if (!SR) { note("Bu oynada ovozni tanish ishlamaydi. Microsoft Edge yoki Google Chrome'dan foydalaning.", "err"); return; }
  stopRec(true);
  const r = new SR();
  let finalText = "";
  let manual = false;
  r.lang = ui.lang.value;
  r.interimResults = true;
  r.continuous = mode === "wake";
  r.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const res = e.results[i];
      if (res.isFinal) {
        if (mode === "ptt") finalText += res[0].transcript + " ";
        else onWakeFinal(res[0].transcript);
      } else interim += res[0].transcript;
    }
    if (mode === "ptt") { ui.input.value = (finalText + interim).trim(); autosize(); }
  };
  r.onerror = (e) => {
    if (e.error === "not-allowed" || e.error === "service-not-allowed") {
      note("Mikrofonga ruxsat berilmagan. Manzil satridagi qulf belgisidan mikrofonni yoqing.", "err");
      ui.wake.checked = false;
      prefs.set("wake", false);
    } else if (!["no-speech", "aborted"].includes(e.error)) {
      console.warn("SR:", e.error);
    }
  };
  r.onend = () => {
    if (rec === r) { rec = null; recMode = null; }
    refresh();
    if (manual) return;
    if (mode === "ptt") {
      const text = finalText.trim();
      if (text) { ui.input.value = text; submit(); }
      resumeListening();
    } else if (mode === "wake") {
      setTimeout(resumeListening, 250);
    }
  };
  r._abort = () => { manual = true; try { r.abort(); } catch { /* yo'q */ } };
  rec = r;
  recMode = mode;
  try { r.start(); } catch (err) { console.warn(err); rec = null; recMode = null; }
  refresh();
}
function stopRec(abort) {
  if (!rec) return;
  const r = rec;
  rec = null;
  recMode = null;
  if (abort) r._abort(); else { try { r.stop(); } catch { /* yo'q */ } }
}
function onWakeFinal(raw) {
  const t = raw.trim();
  if (!t) return;
  if (awaiting) {
    awaiting = false;
    clearTimeout(awaitTimer);
    voiceCommand(t.replace(WAKE, " ").trim() || t);
    return;
  }
  const m = t.match(WAKE);
  if (!m) return;
  const rest = t.slice(m.index + m[0].length).trim();
  if (rest.length > 2) voiceCommand(rest);
  else {
    awaiting = true;
    beep();
    refresh();
    awaitTimer = setTimeout(() => { awaiting = false; refresh(); }, 8000);
  }
}
function voiceCommand(text) {
  refresh();
  if (busy) { note("Hozir bandman, vazifa tugashini kuting."); return; }
  ui.input.value = text;
  submit();
}
function pauseListening() { if (recMode === "wake") stopRec(true); }
function resumeListening() {
  if (ui.wake.checked && !rec && !speaking) startRec("wake");
}
function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.12, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.25);
  } catch { /* yo'q */ }
}

/* ================= Ko'rinish holati ================= */
function refresh() {
  let orb = "idle";
  let text = "Tayyor";
  if (!connected) { orb = "offline"; text = "Server bilan aloqa yo'q — start.bat ishlayaptimi?"; }
  else if (speaking) { orb = "speaking"; text = "Gapiryapman… (to'xtatish uchun doirani bosing)"; }
  else if (recMode === "ptt" || awaiting) { orb = "listening"; text = "Eshityapman…"; }
  else if (busy) { orb = "thinking"; text = phase || "Ishlayapman…"; }
  else if (recMode === "wake") { orb = "idle"; text = "Tinglayapman — \"Jarvis\" deb chaqiring"; }
  ui.orb.className = "orb " + orb;
  ui.state.textContent = text;
  ui.send.textContent = busy ? "To'xtatish" : "Yuborish";
  ui.send.classList.toggle("stop", busy);
  ui.mic.classList.toggle("on", recMode === "ptt" || awaiting);
  ui.mic.disabled = !SR;
}

/* ================= Hodisalar ================= */
ui.send.onclick = () => (busy ? send({ type: "interrupt" }) : submit());
ui.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
});
ui.input.addEventListener("input", autosize);
ui.mic.onclick = () => {
  if (recMode === "ptt") stopRec(false);
  else { stopSpeaking(); startRec("ptt"); }
};
ui.orb.onclick = stopSpeaking;
ui.messages.addEventListener("click", (e) => {  // 🔊 — shu javobni ovozda o'qish
  const b = e.target.closest(".say");
  if (!b) return;
  const bubble = b.closest(".bubble");
  const text = [...bubble.querySelectorAll(".text")].map((t) => t.innerText).join("\n").trim();
  if (text) speak(text);
});
ui.newChat.onclick = () => {
  if (confirm("Yangi suhbat boshlansinmi? RBA joriy suhbatni unutadi (doimiy xotirasi qoladi).")) send({ type: "new_session" });
};
ui.settingsBtn.onclick = () => {
  ui.settings.hidden = !ui.settings.hidden;
  ui.settingsBtn.setAttribute("aria-expanded", String(!ui.settings.hidden));
};
const AUTO_WARNING = "Avto rejimda tizim buyruqlarni, fayl o'zgarishlarini, dasturlarda tugma bosish va yozishni " +
  "ruxsat so'ramasdan bajaradi. Yoqasizmi?";

function setAutoPill(on) {
  const pill = $("autoPill");
  if (!pill) return;
  pill.classList.toggle("on", !!on);
  pill.textContent = on ? "⚡ Avto rejim" : "🛡 Ruxsat so'raydi";
  pill.title = on ? "Tizim ruxsat so'ramasdan bajaradi. Bosing — o'chirish."
    : "Xavfli amallardan oldin tizim ruxsat so'raydi. Bosing — Avto rejimni yoqish.";
}

function setAuto(value) {
  if (value && !confirm(AUTO_WARNING)) { ui.auto.checked = false; return; }
  if (!send({ type: "set_auto", value })) { note("Server bilan aloqa yo'q.", "err"); return; }
  ui.auto.checked = value;
  setAutoPill(value);
}

ui.auto.onchange = () => setAuto(ui.auto.checked);
$("autoPill").onclick = () => setAuto(!ui.auto.checked);
ui.speak.onchange = () => { prefs.set("speak", ui.speak.checked); if (!ui.speak.checked) stopSpeaking(); };
ui.wake.onchange = () => {
  prefs.set("wake", ui.wake.checked);
  if (ui.wake.checked) resumeListening(); else stopRec(true);
  refresh();
};
ui.voice.onchange = () => prefs.set("voice", ui.voice.value);
ui.lang.onchange = () => {
  prefs.set("lang", ui.lang.value);
  if (recMode === "wake") { stopRec(true); resumeListening(); }
};
document.querySelectorAll(".chip").forEach((chip) => {
  chip.onclick = () => {
    ui.input.value = chip.textContent;
    autosize();
    ui.input.focus();
    if (!chip.textContent.endsWith(": ")) submit();
  };
});

async function init() {
  ui.speak.checked = prefs.get("speak", true);
  ui.wake.checked = prefs.get("wake", false);
  ui.lang.value = prefs.get("lang", "uz-UZ");
  try {
    const data = await (await fetch("/api/voices")).json();
    for (const [id, label] of Object.entries(data.voices)) ui.voice.append(new Option(label, id));
    ui.voice.value = prefs.get("voice", data.default);
  } catch { ui.voice.append(new Option("O'zbekcha — Sardor", "uz-UZ-SardorNeural")); }
  restoreHistory();
  refresh();
  connect();
  if (ui.wake.checked) resumeListening();
  ui.input.focus();
}
init();
