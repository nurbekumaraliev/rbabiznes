"use strict";
/* Jarvis ofisi: agent-odamchalar. Har birining o'z ish stoli va kompyuteri bor. Ish kelsa — dam olish
   xonasidan chiqib stoliga boradi, ekranida qilayotgan ishi ko'rinadi (kod, video montaj, grafik, chat,
   brauzer…). Ish tugasa — dam olish xonasiga qaytib divanda o'tiradi (kofe ichadi, telefon ko'radi, uxlaydi).
   Grafika o'zimiz chizgan HD (silliq vektor: yorug'lik, soya, gradient). Faqat shu bo'lim ochiq bo'lganda chiziladi (kompyuterni qiynamaydi). */
(() => {
  const T = 16;
  const COLS = 74, ROWS = 37;
  const W = COLS * T, H = ROWS * T;
  const SPEED = 44;            // piksel/soniya — sekin, tabiiy yurish
  const MIN_DESK = 3500;       // stolga yetgach kamida shuncha ishlaydi (ms)
  const CORRIDOR_Y = 17 * T;

  const ROOMS = {
    boss:     { x: 0,  y: 1,  w: 14, h: 14, side: "top" },
    marketing:{ x: 14, y: 1,  w: 20, h: 14, side: "top" },
    video:    { x: 34, y: 1,  w: 20, h: 14, side: "top" },
    sales:    { x: 54, y: 1,  w: 20, h: 14, side: "top" },
    it:       { x: 0,  y: 19, w: 13, h: 18, side: "bottom" },
    eng:      { x: 13, y: 19, w: 15, h: 18, side: "bottom" },
    finance:  { x: 28, y: 19, w: 13, h: 18, side: "bottom" },
    research: { x: 41, y: 19, w: 15, h: 18, side: "bottom" },
    rest:     { x: 56, y: 19, w: 18, h: 18, side: "bottom" },
  };
  const FLOORS = {
    boss: ["#4a3a26", "#523f2a"], marketing: ["#4a3030", "#523535"], video: ["#3a2d4a", "#413251"],
    sales: ["#2a4536", "#2f4c3c"], it: ["#24384c", "#283e53"], eng: ["#2c3352", "#313858"],
    finance: ["#4a4128", "#51472c"], research: ["#244545", "#284c4c"], rest: ["#5a4029", "#62462d"],
  };
  const WALL = { boss: "#7a6a4f", marketing: "#7a5050", video: "#5f4a78", sales: "#4a7560", it: "#4a6585",
                 eng: "#4f5a88", finance: "#7f7146", research: "#457a78", rest: "#8a6446" };
  const SKIN = ["#f1c7a0", "#e0ac7e", "#c98e62", "#a86f48", "#f6d3b3"];
  const HAIR = ["#2b1d14", "#4a2f1d", "#111111", "#6b3f1f", "#3a2a20", "#8a5a2b", "#1c1c2a", "#5a3a2a"];
  const PANTS = ["#2d3a55", "#3a3a3a", "#4a3b2e", "#26323f", "#3b2f4a"];
  const KIND_ICON = { code: "💻", video: "🎬", chart: "📊", chat: "💬", web: "🔎", dash: "🧠", call: "📞", doc: "📝" };
  const KIND_TEXT = { code: "kod yozyapti", video: "video montaj qilyapti", chart: "hisobot/grafik tayyorlayapti",
                      chat: "mijoz bilan yozishyapti", web: "internetda qidiryapti", dash: "ishni boshqaryapti",
                      call: "telefonda gaplashyapti", doc: "hujjat yozyapti" };
  const TEAM_KIND = { boss: "dash", marketing: "chart", video: "video", sales: "chat", it: "code", eng: "code",
                      finance: "chart", research: "web" };
  const REST_ACTS = ["coffee", "phone", "read", "tv", "talk", "coffee", "phone"];

  let canvas, ctx, bg = null, scale = 1, dpr = 1, running = false, raf = 0, lastT = 0, visible = false;
  let zoomMode = "fit";
  let teams = [], agents = new Map(), desks = new Map(), restSeats = [], hover = null, pinned = null;
  let loaded = false, liveTimer = 0;
  const $ = (id) => document.getElementById(id);

  /* ---------- yordamchilar ---------- */
  function hash(s) { let h = 2166136261; for (const c of s) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
  function shade(hex, k) {
    const n = parseInt(hex.slice(1), 16);
    const f = (v) => Math.max(0, Math.min(255, Math.round(v * k)));
    return "#" + ((f(n >> 16) << 16) | (f((n >> 8) & 255) << 8) | f(n & 255)).toString(16).padStart(6, "0");
  }
  function teamOf(id) { return teams.find((t) => t.id === id) || {}; }
  function teamColor(id) { return teamOf(id).color || "#4fd1ff"; }
  function R(c, x, y, w, h, col) { c.fillStyle = col; c.fillRect(Math.round(x), Math.round(y), w, h); }
  function kindOf(a) {
    const t = (a.task || "").toLowerCase();
    if (/^(dasturchi-ai|fayl yozish|faylni tahrirlash|buyruq)/.test(t) || /opencode|kod/.test(t)) return "code";
    if (/qo'ng'iroq|telefon/.test(t)) return "call";
    if (/yozishmoqda|mijoz/.test(t) && a.team === "sales") return "chat";
    if (/internet|qidir|sahifa|url|ob-havo|valyuta/.test(t)) return "web";
    if (/video|montaj|shorts|reels|remotion|kinocut|pauza|dublyaj|tarjima|musiqa|ovoz/.test(t)) return "video";
    if (/kod|dastur|fayl yozish|tahrirlash|buyruq|opencode/.test(t)) return "code";
    if (/bitrix|sheets|jadval|hisobot|statistika|moliya|tahlil/.test(t)) return "chart";
    if (/notion|xotira|eslat|telegram/.test(t)) return "doc";
    return TEAM_KIND[a.team] || "code";
  }

  /* ---------- joylashuv ---------- */
  function layout() {
    desks.clear();
    for (const t of teams) {
      const r = ROOMS[t.id]; if (!r) continue;
      const n = t.agents.length;
      const perRow = Math.max(1, Math.min(n, Math.floor((r.w - 1) / 4)));
      const totalW = perRow * 4 - 1;
      const startCol = r.x + Math.floor((r.w - totalW) / 2);
      const row0 = r.y + 3;
      const rows = Math.ceil(n / perRow);
      const rowStep = rows > 2 ? Math.min(4, (r.h - 3.8) / rows) : 4;  // 3 qator past xonaga ham sig'sin
      t.agents.forEach((id, i) => {
        const col = startCol + (i % perRow) * 4;
        const row = row0 + Math.floor(i / perRow) * rowStep;
        const ox = col * T, oy = row * T;
        desks.set(id, { room: t.id, ox, oy, x: ox + 24, y: oy + 46, gapX: ox - 8 });
      });
    }
    restSeats = [];
    const r = ROOMS.rest;
    const per = Math.floor((r.w - 1) / 4);
    const start = r.x + Math.floor((r.w - (per * 4 - 1)) / 2);
    for (const rowT of [r.y + 4, r.y + 8, r.y + 12]) {
      for (let s = 0; s < per; s++) {
        const ox = (start + s * 4) * T, oy = rowT * T;
        for (let k = 0; k < 3; k++) restSeats.push({ room: "rest", ox, oy, k, x: ox + 8 + k * 16, y: oy + 22, gapX: ox - 8 });
      }
    }
  }
  function aisleY(room) { const r = ROOMS[room]; return r.side === "top" ? (r.y + r.h - 1.5) * T : (r.y + 1.5) * T; }
  function doorX(room) { const r = ROOMS[room]; return (r.x + r.w / 2) * T; }
  function restSeatOf(id) { const ids = [...agents.keys()]; return restSeats[ids.indexOf(id) % restSeats.length]; }
  function route(a, b) {
    const pts = [{ x: a.gapX, y: a.y }, { x: a.gapX, y: aisleY(a.room) }];
    if (a.room !== b.room) {
      pts.push({ x: doorX(a.room), y: aisleY(a.room) }, { x: doorX(a.room), y: CORRIDOR_Y },
               { x: doorX(b.room), y: CORRIDOR_Y }, { x: doorX(b.room), y: aisleY(b.room) });
    }
    pts.push({ x: b.gapX, y: aisleY(b.room) }, { x: b.gapX, y: b.y }, { x: b.x, y: b.y });
    return pts;
  }

  /* ---------- holat ---------- */
  function upsert(info) {
    let a = agents.get(info.id);
    if (!a) {
      const h = hash(info.id);
      a = { id: info.id, x: 0, y: 0, path: [], at: null, arrived: 0, frame: 0, ft: 0, vy: 0,
            skin: SKIN[h % SKIN.length], hair: HAIR[(h >>> 3) % HAIR.length], pants: PANTS[(h >>> 6) % PANTS.length],
            act: REST_ACTS[(h >>> 11) % REST_ACTS.length], glasses: (h >>> 14) % 4 === 0 };
      agents.set(info.id, a);
    }
    Object.assign(a, info);
    a.shirt = shade(teamColor(a.team), 0.78 + ((hash(a.id) >>> 9) % 28) / 100);
    return a;
  }
  function placeNow(a) {
    const p = a.status === "work" ? desks.get(a.id) : restSeatOf(a.id);
    if (!p) return;
    a.x = p.x; a.y = p.y; a.at = p; a.path = []; a.arrived = performance.now() - MIN_DESK;
  }
  function steer(a, now) {
    if (a.path.length || !a.at) return;
    const wantDesk = a.status === "work";
    const atDesk = a.at.room !== "rest";
    if (wantDesk === atDesk) return;
    if (atDesk && now - a.arrived < MIN_DESK) return;
    const target = wantDesk ? desks.get(a.id) : restSeatOf(a.id);
    if (!target) return;
    a.path = route(a.at, target); a.goal = target; a.at = null;
  }
  function move(a, dt, now) {
    if (!a.path.length) return;
    let left = SPEED * dt;
    while (left > 0 && a.path.length) {
      const p = a.path[0];
      const dx = p.x - a.x, dy = p.y - a.y, d = Math.hypot(dx, dy);
      if (d <= left) { a.x = p.x; a.y = p.y; a.path.shift(); left -= d; }
      else { a.x += (dx / d) * left; a.y += (dy / d) * left; left = 0; }
      a.vy = Math.abs(dy) > Math.abs(dx) ? dy : 0;
    }
    a.phase = (a.phase || 0) + dt * 9;
    if (!a.path.length) { a.at = a.goal; a.arrived = now; }
  }
  // dam olayotgan agent nima qilyapti: har ~40 soniyada almashadi; ba'zilari uzoq dam olsa mudraydi
  function restAct(a, now) {
    const h = hash(a.id);
    if (Date.now() / 1000 - a.since > 300 && h % 4 === 0) return "sleep";
    return REST_ACTS[(h + Math.floor(now / 40000 + (h % 1000) / 1000)) % REST_ACTS.length];
  }
  const atDesk = (a) => !a.path.length && a.at && a.at.room !== "rest";
  const onSofa = (a) => !a.path.length && a.at && a.at.room === "rest";

  /* ---------- HD chizish yordamchilari ---------- */
  const TAU = Math.PI * 2;
  function rr(c, x, y, w, h, r, fill) {
    c.beginPath(); c.roundRect(x, y, w, h, r);
    if (fill) { c.fillStyle = fill; c.fill(); }
  }
  function lin(c, x0, y0, x1, y1, stops) {
    const g = c.createLinearGradient(x0, y0, x1, y1);
    stops.forEach((s, i) => g.addColorStop(i / (stops.length - 1), s));
    return g;
  }
  function rad(c, x, y, r0, r1, stops) {
    const g = c.createRadialGradient(x, y, r0, x, y, r1);
    stops.forEach((s, i) => g.addColorStop(i / (stops.length - 1), s));
    return g;
  }
  function ell(c, x, y, rx, ry, fill, rot = 0) { c.beginPath(); c.ellipse(x, y, rx, ry, rot, 0, TAU); c.fillStyle = fill; c.fill(); }
  function circ(c, x, y, r, fill) { c.beginPath(); c.arc(x, y, r, 0, TAU); c.fillStyle = fill; c.fill(); }
  function softShadow(c, blur, oy, col = "rgba(0,0,0,.35)") { c.shadowColor = col; c.shadowBlur = blur * scale * dpr; c.shadowOffsetY = oy * scale * dpr; }
  function noShadow(c) { c.shadowColor = "transparent"; c.shadowBlur = 0; c.shadowOffsetY = 0; }
  function limb(c, x0, y0, x1, y1, w, col) {
    c.strokeStyle = col; c.lineWidth = w; c.lineCap = "round";
    c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke();
  }

  /* ---------- odamcha (HD) ---------- */
  function drawHead(c, a, x, hy, back, now, sleeping) {
    const f = a.look === "f", hr = 7.6;
    // orqa sochlar (ayollarda yelkagacha)
    if (f) { c.fillStyle = a.hair; c.beginPath(); c.roundRect(x - 8.6, hy - 3, 17.2, back ? 17 : 15, 6); c.fill(); }
    // quloqlar
    circ(c, x - hr + 0.3, hy + 1, 2, shade(a.skin, 0.92)); circ(c, x + hr - 0.3, hy + 1, 2, shade(a.skin, 0.92));
    // yuz
    c.fillStyle = rad(c, x - 2, hy - 2, 1, hr + 2, [shade(a.skin, 1.08), a.skin, shade(a.skin, 0.86)]);
    c.beginPath(); c.arc(x, hy, hr, 0, TAU); c.fill();
    c.fillStyle = a.hair;
    if (back) {
      c.beginPath(); c.arc(x, hy - 0.5, hr + 0.6, 0, TAU); c.fill();
      c.fillStyle = "rgba(255,255,255,.12)"; c.beginPath(); c.ellipse(x - 2, hy - 4, 3.5, 2, -0.5, 0, TAU); c.fill();
      return;
    }
    // soch: tepa + chakka
    c.beginPath();
    c.arc(x, hy - 0.5, hr + 0.6, Math.PI * 1.02, Math.PI * 1.98);
    c.quadraticCurveTo(x + hr * 0.5, hy - 2.5, x + 1, hy - 3.6);
    c.quadraticCurveTo(x - hr * 0.4, hy - 2.2, x - hr - 0.4, hy - 0.2);
    c.closePath(); c.fill();
    if (f) { c.fillRect(x - hr - 0.8, hy - 2, 2.2, 10); c.fillRect(x + hr - 1.4, hy - 2, 2.2, 10); }
    c.fillStyle = "rgba(255,255,255,.14)"; c.beginPath(); c.ellipse(x - 2.5, hy - 5.2, 3, 1.3, -0.3, 0, TAU); c.fill();
    // ko'zlar
    const look = Math.sin(now / 2300 + hash(a.id)) * 0.6;
    const blink = sleeping || (now + hash(a.id) % 4300) % 4300 < 140;
    if (blink) {
      c.strokeStyle = "#2a1d14"; c.lineWidth = 0.8; c.lineCap = "round";
      c.beginPath(); c.moveTo(x - 4, hy + 1.2); c.quadraticCurveTo(x - 2.8, hy + 2, x - 1.6, hy + 1.2); c.stroke();
      c.beginPath(); c.moveTo(x + 1.6, hy + 1.2); c.quadraticCurveTo(x + 2.8, hy + 2, x + 4, hy + 1.2); c.stroke();
    } else {
      ell(c, x - 2.8, hy + 1, 1.6, 1.9, "#ffffff"); ell(c, x + 2.8, hy + 1, 1.6, 1.9, "#ffffff");
      circ(c, x - 2.8 + look, hy + 1.3, 1.05, "#2b1d14"); circ(c, x + 2.8 + look, hy + 1.3, 1.05, "#2b1d14");
      circ(c, x - 2.4 + look, hy + 0.8, 0.35, "#ffffff"); circ(c, x + 3.2 + look, hy + 0.8, 0.35, "#ffffff");
    }
    // qosh, og'iz, yonoq
    c.strokeStyle = shade(a.hair, 0.9); c.lineWidth = 0.7;
    c.beginPath(); c.moveTo(x - 4.2, hy - 1.3); c.lineTo(x - 1.6, hy - 1.6); c.moveTo(x + 1.6, hy - 1.6); c.lineTo(x + 4.2, hy - 1.3); c.stroke();
    c.strokeStyle = "#8a4a3a"; c.lineWidth = 0.75;
    c.beginPath(); c.arc(x, hy + 3.4, sleeping ? 0.8 : 1.6, 0.15 * Math.PI, 0.85 * Math.PI); c.stroke();
    if (f) { ell(c, x - 4.6, hy + 3.2, 1.4, 0.8, "rgba(255,120,120,.35)"); ell(c, x + 4.6, hy + 3.2, 1.4, 0.8, "rgba(255,120,120,.35)"); }
    if (a.glasses) {
      c.strokeStyle = "#1d1d1d"; c.lineWidth = 0.6;
      c.beginPath(); c.arc(x - 2.8, hy + 1.1, 2.3, 0, TAU); c.moveTo(x + 5.1, hy + 1.1); c.arc(x + 2.8, hy + 1.1, 2.3, 0, TAU);
      c.moveTo(x - 0.5, hy + 0.9); c.lineTo(x + 0.5, hy + 0.9); c.stroke();
    }
  }
  function drawPerson(c, a, now) {
    const x = a.x, y = a.y;
    const walking = a.path.length > 0;
    const desk = atDesk(a), sofa = onSofa(a);
    const back = desk || (walking && a.vy < 0);
    const working = desk && a.status === "work";
    const act = sofa && a.status !== "work" ? restAct(a, now) : "";
    const sleeping = act === "sleep";
    const sw = walking ? Math.sin(a.phase || 0) : 0;
    const bob = walking ? Math.abs(Math.cos(a.phase || 0)) * 1.2 : sofa ? Math.sin(now / 1600 + hash(a.id)) * 0.4 : 0;
    // soya
    ell(c, x, y + 0.5, 9.5, 3.2, "rgba(0,0,0,.28)");
    const pantsG = lin(c, 0, y - 14, 0, y, [shade(a.pants, 1.15), a.pants]);
    // oyoqlar
    if (walking) {
      limb(c, x - 2.6, y - 12, x - 2.6 + sw * 2.5, y - 2, 4.6, pantsG);
      limb(c, x + 2.6, y - 12, x + 2.6 - sw * 2.5, y - 2, 4.6, pantsG);
      ell(c, x - 2.6 + sw * 2.5, y - 1, 2.8, 1.6, "#1d1d22"); ell(c, x + 2.6 - sw * 2.5, y - 1, 2.8, 1.6, "#1d1d22");
    } else if (sofa) {
      rr(c, x - 6.5, y - 12, 13, 7, 3, pantsG);
      limb(c, x - 3, y - 6, x - 3, y - 1, 4.4, pantsG); limb(c, x + 3, y - 6, x + 3, y - 1, 4.4, pantsG);
      ell(c, x - 3, y, 2.6, 1.4, "#1d1d22"); ell(c, x + 3, y, 2.6, 1.4, "#1d1d22");
    }
    const lift = desk ? 6 : sofa ? 5 : 0;
    const ty = y - 25 - lift - bob;      // tana tepasi
    // qo'llar (orqada qoladigan qismi)
    const shirtG = lin(c, x - 7, ty, x + 7, ty + 14, [shade(a.shirt, 1.18), a.shirt, shade(a.shirt, 0.82)]);
    if (working) {
      const k = Math.sin(now / 90 + hash(a.id)) * 0.9;
      limb(c, x - 6.5, ty + 3, x - 4.5, ty - 2 + k, 3.6, shirtG); limb(c, x + 6.5, ty + 3, x + 4.5, ty - 2 - k, 3.6, shirtG);
      circ(c, x - 4.5, ty - 3 + k, 1.9, a.skin); circ(c, x + 4.5, ty - 3 - k, 1.9, a.skin);
    }
    // tana
    softShadow(c, 3, 1, "rgba(0,0,0,.25)");
    rr(c, x - 7.5, ty, 15, 15, [5, 5, 3, 3], shirtG);
    noShadow(c);
    if (!back) {
      c.fillStyle = a.skin; c.beginPath(); c.moveTo(x - 2.4, ty); c.lineTo(x, ty + 3.6); c.lineTo(x + 2.4, ty); c.fill();
      c.fillStyle = "rgba(255,255,255,.18)"; c.fillRect(x - 0.4, ty + 4, 0.8, 9);
      if (a.team === "boss" || a.team === "finance") {  // galstuk
        c.fillStyle = shade(teamColor(a.team), 0.6);
        c.beginPath(); c.moveTo(x - 1.2, ty + 3.2); c.lineTo(x + 1.2, ty + 3.2); c.lineTo(x + 1.6, ty + 10); c.lineTo(x, ty + 12); c.lineTo(x - 1.6, ty + 10); c.fill();
      }
    } else {
      c.fillStyle = "rgba(0,0,0,.12)"; c.fillRect(x - 0.4, ty + 2, 0.8, 12);
    }
    // qo'llar (oldi)
    if (!working) {
      if (sofa && !sleeping && act !== "tv" && act !== "talk") {
        limb(c, x - 6.8, ty + 3, x - 3.5, ty + 10, 3.6, shirtG); limb(c, x + 6.8, ty + 3, x + 3.5, ty + 10, 3.6, shirtG);
        if (act === "coffee") {
          rr(c, x + 1.5, ty + 7, 5, 6, 1.2, "#f4f1ea"); c.strokeStyle = "#f4f1ea"; c.lineWidth = 0.9;
          c.beginPath(); c.arc(x + 7, ty + 10, 1.6, -1.3, 1.3); c.stroke(); ell(c, x + 4, ty + 7.4, 2, 0.6, "#6b3f1f");
          for (let i = 0; i < 2; i++) {
            const p = ((now / 1400 + i * 0.5) % 1);
            c.strokeStyle = `rgba(255,255,255,${0.45 * (1 - p)})`; c.lineWidth = 0.7;
            c.beginPath(); c.moveTo(x + 3 + i * 2, ty + 6 - p * 6); c.quadraticCurveTo(x + 4.5 + i * 2, ty + 4 - p * 6, x + 3 + i * 2, ty + 2 - p * 6); c.stroke();
          }
          circ(c, x + 3.5, ty + 10, 1.8, a.skin);
        } else if (act === "phone") {
          rr(c, x - 2.6, ty + 7, 5.2, 8, 1.2, "#16181d");
          rr(c, x - 2, ty + 7.8, 4, 6.2, 0.8, Math.floor(now / 900 + hash(a.id)) % 2 ? "#5fb8ff" : "#8fd8ff");
          circ(c, x - 3.4, ty + 11, 1.7, a.skin); circ(c, x + 3.4, ty + 11, 1.7, a.skin);
        } else if (act === "read") {
          rr(c, x - 6, ty + 7, 12, 8, 1, "#b8322a"); rr(c, x - 5.2, ty + 7.6, 10.4, 6.8, 0.6, "#f6efdc");
          c.fillStyle = "#c9bfa6"; for (let i = 0; i < 3; i++) { c.fillRect(x - 4.4, ty + 9 + i * 1.8, 3.4, 0.5); c.fillRect(x + 0.9, ty + 9 + i * 1.8, 3.4, 0.5); }
          c.fillStyle = "#8a2a20"; c.fillRect(x - 0.3, ty + 7, 0.6, 8);
        }
      } else {
        limb(c, x - 7, ty + 3, x - 7.5 - sw * 2, ty + 13, 3.6, shirtG); limb(c, x + 7, ty + 3, x + 7.5 + sw * 2, ty + 13, 3.6, shirtG);
        circ(c, x - 7.5 - sw * 2, ty + 14, 1.9, a.skin); circ(c, x + 7.5 + sw * 2, ty + 14, 1.9, a.skin);
      }
    }
    // bo'yin + bosh
    rr(c, x - 2, ty - 3, 4, 4, 1, shade(a.skin, 0.88));
    drawHead(c, a, x, ty - 9, back, now, sleeping);
    // quloqchin (telefon operatori)
    if (a.id === "telefon" && working) {
      c.strokeStyle = "#1d1d22"; c.lineWidth = 1.4; c.beginPath(); c.arc(x, ty - 9, 8.6, Math.PI * 1.05, Math.PI * 1.95); c.stroke();
      ell(c, x - 8.2, ty - 8, 1.6, 2.6, "#1d1d22"); ell(c, x + 8.2, ty - 8, 1.6, 2.6, "#1d1d22");
    }
    // stul suyanchig'i (orqadan ko'rinadi)
    if (desk) {
      softShadow(c, 3, 1);
      rr(c, x - 10, y - 15, 20, 12, 4, lin(c, 0, y - 15, 0, y - 3, ["#3a404b", "#22262d"]));
      noShadow(c);
      rr(c, x - 8.5, y - 13.5, 17, 2, 1, "rgba(255,255,255,.10)");
    }
  }

  /* ---------- ish stoli (HD) ---------- */
  function drawChair(c, ox, oy) {
    softShadow(c, 3, 1.5);
    rr(c, ox + 14, oy + 33, 20, 13, 5, lin(c, 0, oy + 33, 0, oy + 46, ["#3d434e", "#23272e"]));
    noShadow(c);
    rr(c, ox + 16, oy + 35, 16, 2, 1, "rgba(255,255,255,.10)");
    ell(c, ox + 24, oy + 48, 7, 1.6, "rgba(0,0,0,.25)");
  }
  function drawDesk(c, d, name, color) {
    const { ox, oy } = d;
    const h = hash(name);
    drawChair(c, ox, oy);
    // stol
    softShadow(c, 6, 3);
    rr(c, ox - 1, oy + 6, 50, 24, 4, lin(c, 0, oy + 6, 0, oy + 30, ["#b5814f", "#97683d", "#86592f"]));
    noShadow(c);
    c.strokeStyle = "rgba(60,35,15,.18)"; c.lineWidth = 0.5;
    for (let i = 0; i < 4; i++) { c.beginPath(); c.moveTo(ox + 2, oy + 11 + i * 4.5); c.bezierCurveTo(ox + 16, oy + 10 + i * 4.5, ox + 30, oy + 13 + i * 4.5, ox + 46, oy + 11 + i * 4.5); c.stroke(); }
    rr(c, ox - 1, oy + 28, 50, 5, [0, 0, 4, 4], "#6e4826");
    rr(c, ox, oy + 6, 48, 1.4, 1, "rgba(255,255,255,.25)");
    // chiroq
    ell(c, ox + 5, oy + 15, 4, 2, "#2c3038"); limb(c, ox + 5, oy + 14, ox + 4, oy + 3, 1.2, "#3a3f48");
    c.fillStyle = "#454b56"; c.beginPath(); c.moveTo(ox + 1, oy + 5); c.lineTo(ox + 9, oy + 2); c.lineTo(ox + 9, oy + 6); c.closePath(); c.fill();
    // monitor
    rr(c, ox + 21, oy + 7, 6, 4, 1, "#2a2e36"); ell(c, ox + 24, oy + 11, 7, 1.8, "#2f343d");
    softShadow(c, 4, 2);
    rr(c, ox + 11, oy - 14, 26, 21, 2.5, lin(c, 0, oy - 14, 0, oy + 7, ["#2b3039", "#15181e"]));
    noShadow(c);
    // klaviatura, sichqoncha
    rr(c, ox + 14, oy + 15, 20, 6, 1.5, "#e4e8ee");
    c.fillStyle = "#b9c0cb"; for (let r = 0; r < 2; r++) for (let i = 0; i < 7; i++) c.fillRect(ox + 15.3 + i * 2.6, oy + 16.2 + r * 2.2, 1.9, 1.5);
    ell(c, ox + 38.5, oy + 18, 2.2, 3, "#e4e8ee"); c.fillStyle = "#b9c0cb"; c.fillRect(ox + 38.2, oy + 15.4, 0.6, 1.8);
    // o'ziga xos buyumlar
    const pick = h % 3;
    if (pick === 0) { rr(c, ox + 40, oy + 8, 6, 7, 1.5, "#f4f1ea"); ell(c, ox + 43, oy + 8.4, 2.6, 0.8, "#5a3416"); }
    else if (pick === 1) {
      rr(c, ox + 40, oy + 6, 7, 8, [1, 1, 2.5, 2.5], "#b0643a");
      for (const [lx, ly, r] of [[43.5, 2, 4], [41, 4, 3], [46, 4, 3], [43.5, -1, 2.5]]) ell(c, ox + lx, oy + ly, r, r * 0.8, r > 3 ? "#2f8f45" : "#45b05a");
    } else {
      c.save(); c.translate(ox + 42, oy + 12); c.rotate(-0.15);
      rr(c, -5, -4, 10, 8, 0.6, "#f7f4ec"); c.fillStyle = "#a8b1bf"; for (let i = 0; i < 3; i++) c.fillRect(-3.8, -2.4 + i * 2, 7, 0.6);
      c.restore();
    }
    // ism lavhasi
    c.font = "700 5.6px Segoe UI, sans-serif"; c.textAlign = "center"; c.textBaseline = "middle";
    const w = Math.min(44, c.measureText(name).width + 7);
    softShadow(c, 2, 1, "rgba(0,0,0,.3)");
    rr(c, ox + 24 - w / 2, oy + 26.5, w, 7.5, 1.5, lin(c, 0, oy + 26.5, 0, oy + 34, ["#fff6df", "#e2d4b1"]));
    noShadow(c);
    rr(c, ox + 24 - w / 2, oy + 26.5, w, 1.4, [1.5, 1.5, 0, 0], color);
    c.fillStyle = "#2a2116"; c.fillText(name, ox + 24, oy + 30.6);
  }
  function drawScreen(c, d, a, now) {
    const { ox, oy } = d;
    const sx = ox + 13, sy = oy - 12, sw = 22, sh = 16;
    const on = a && a.status === "work" && atDesk(a);
    c.save(); c.beginPath(); c.roundRect(sx, sy, sw, sh, 1.2); c.clip();
    if (!on) {
      c.fillStyle = lin(c, sx, sy, sx + sw, sy + sh, ["#1c2430", "#0f141b"]); c.fillRect(sx, sy, sw, sh);
      c.fillStyle = "rgba(255,255,255,.06)"; c.beginPath(); c.moveTo(sx, sy); c.lineTo(sx + 9, sy); c.lineTo(sx, sy + 12); c.fill();
      c.restore();
      circ(c, ox + 34.5, oy + 5, 0.7, Math.floor(now / 1400 + hash(d.room + d.ox)) % 2 ? "#3ddc97" : "#1f6b4c");
      return;
    }
    const kind = kindOf(a), t = now / 1000, s = hash(a.id);
    c.fillStyle = lin(c, sx, sy, sx, sy + sh, ["#0f2238", "#0a1626"]); c.fillRect(sx, sy, sw, sh);
    if (kind === "code") {
      const off = (t * 4) % 2.6;
      for (let i = 0; i < 7; i++) {
        const w = 4 + ((s >>> i) + Math.floor(t * 2.5) + i * 5) % 12;
        rr(c, sx + 2 + (i % 3) * 1.8, sy + 2 + i * 2.6 - off, Math.min(w, sw - 5), 1.2, 0.6,
           ["#4fd1ff", "#c792ea", "#3ddc97", "#ffcb6b", "#82aaff", "#f78c6c", "#4fd1ff"][i]);
      }
      if (Math.floor(t * 2.5) % 2) c.fillStyle = "#fff", c.fillRect(sx + 3 + (Math.floor(t * 4) % 13), sy + 13, 0.8, 2);
    } else if (kind === "video") {
      c.fillStyle = lin(c, sx, sy, sx + sw, sy + 9, ["#43306e", "#7a3e8a"]); c.fillRect(sx + 1, sy + 1, sw - 2, 9);
      circ(c, sx + 6 + Math.sin(t) * 3, sy + 5, 2.4, "#ffb547");
      c.fillStyle = "#fff"; c.beginPath(); c.moveTo(sx + 14, sy + 3); c.lineTo(sx + 17.5, sy + 5.5); c.lineTo(sx + 14, sy + 8); c.fill();
      const cols = ["#c86bfa", "#4fd1ff", "#3ddc97", "#ff7a59"];
      for (let i = 0; i < 4; i++) rr(c, sx + 1 + i * 5.2, sy + 11, 4.6, 2, 0.6, cols[i]);
      rr(c, sx + 1 + (t * 5) % (sw - 2), sy + 10, 0.8, 5, 0.3, "#ff4757");
    } else if (kind === "chart") {
      const cols = ["#3ddc97", "#4fd1ff", "#ffb547", "#ff7a59", "#c86bfa"];
      for (let i = 0; i < 5; i++) {
        const hgt = 3 + Math.abs(Math.sin(t * 1.1 + i * 0.9 + (s % 7))) * 10;
        rr(c, sx + 2 + i * 3.8, sy + sh - 1.5 - hgt, 2.8, hgt, [0.8, 0.8, 0, 0], cols[i]);
      }
      c.strokeStyle = "#ffffff99"; c.lineWidth = 0.6; c.beginPath();
      for (let i = 0; i < 6; i++) { const px = sx + 1.5 + i * 3.8, py = sy + 5 + Math.sin(t + i) * 2.5; i ? c.lineTo(px, py) : c.moveTo(px, py); }
      c.stroke();
    } else if (kind === "chat") {
      const k = Math.floor(t * 0.9) % 4;
      for (let i = 0; i < 3; i++) {
        const mine = (i + k) % 2;
        rr(c, mine ? sx + 8 : sx + 2, sy + 2 + i * 4.6, 12, 3.4, 1.6, mine ? "#3ddc97" : "#dbe6f5");
      }
      if (Math.floor(t * 3) % 2) for (let i = 0; i < 3; i++) circ(c, sx + 4 + i * 2, sy + 14.6, 0.5, "#8195b0");
    } else if (kind === "web") {
      rr(c, sx + 1, sy + 1, sw - 2, 3.4, 1.4, "#e6edf7"); circ(c, sx + 3, sy + 2.7, 0.9, "#8195b0");
      rr(c, sx + 5, sy + 2.2, 1 + (Math.floor(t * 5) % 13), 1, 0.5, "#4fd1ff");
      for (let i = 0; i < 3; i++) { rr(c, sx + 2, sy + 6.2 + i * 3.2, 7 + ((s >>> i) % 9), 1.1, 0.5, "#82aaff"); rr(c, sx + 2, sy + 7.6 + i * 3.2, 12, 0.6, 0.3, "#8195b0"); }
    } else if (kind === "call") {
      for (let i = 0; i < 2; i++) {
        const k = (t * 1.2 + i * 0.5) % 1;
        c.strokeStyle = `rgba(61,220,151,${1 - k})`; c.lineWidth = 0.9;
        c.beginPath(); c.arc(sx + sw / 2, sy + sh / 2, 2 + k * 7, 0, TAU); c.stroke();
      }
      circ(c, sx + sw / 2, sy + sh / 2, 2.4, "#3ddc97");
    } else if (kind === "doc") {
      rr(c, sx + 4, sy + 1, 14, 14, 0.8, "#f4f6fa");
      for (let i = 0; i < 5; i++) rr(c, sx + 6, sy + 3 + i * 2.3, i === Math.floor(t * 2) % 5 ? 6 : 10, 0.9, 0.4, "#8195b0");
    } else {
      rr(c, sx + 2, sy + 2, 8, 5.5, 1, "#3ddc97"); rr(c, sx + 12, sy + 2, 8, 5.5, 1, "#4fd1ff");
      rr(c, sx + 2, sy + 9.5, 18, 4.5, 1, "#1d3b5a"); rr(c, sx + 2, sy + 9.5, 3 + (t * 3) % 15, 4.5, 1, "#ffb547");
    }
    c.fillStyle = "rgba(255,255,255,.07)"; c.beginPath(); c.moveTo(sx, sy); c.lineTo(sx + 10, sy); c.lineTo(sx, sy + 13); c.fill();
    c.restore();
    // ekran va chiroq nuri
    c.save(); c.globalCompositeOperation = "lighter";
    c.fillStyle = rad(c, ox + 24, oy + 8, 2, 30, ["rgba(79,190,255,.20)", "rgba(79,190,255,0)"]);
    c.fillRect(ox - 8, oy - 22, 64, 60);
    c.fillStyle = rad(c, ox + 5, oy + 10, 1, 16, ["rgba(255,200,110,.30)", "rgba(255,200,110,0)"]);
    c.fillRect(ox - 12, oy - 6, 34, 34);
    c.restore();
  }

  /* ---------- fon (HD) ---------- */
  function plant(c, px, py, s = 1) {
    softShadow(c, 4, 2);
    rr(c, px - 5 * s, py, 10 * s, 9 * s, [1, 1, 3 * s, 3 * s], lin(c, px - 5 * s, 0, px + 5 * s, 0, ["#c47a45", "#9a5a2f"]));
    noShadow(c);
    for (const [lx, ly, r, col] of [[-4, -3, 4.5, "#2f8f45"], [4, -3, 4.5, "#2f8f45"], [0, -7, 5, "#3fa858"], [-2, -11, 3.5, "#4fbf68"], [3, -10, 3.5, "#45b05a"]]) {
      ell(c, px + lx * s, py + ly * s, r * s, r * 0.75 * s, col, lx * 0.08);
    }
  }
  function drawFloor(c, id, r) {
    const x0 = r.x * T, y0 = r.y * T, w = r.w * T, h = r.h * T;
    const [a, b] = FLOORS[id];
    const wood = id === "boss" || id === "rest" || id === "finance";
    c.fillStyle = lin(c, x0, y0, x0 + w, y0 + h, [shade(a, 1.15), a, shade(b, 0.95)]);
    c.fillRect(x0, y0, w, h);
    const rnd = (n) => ((hash(id + n) % 1000) / 1000);
    if (wood) {  // parket taxtalari
      for (let j = 0, row = 0; j < h; j += 9, row++) {
        c.fillStyle = "rgba(0,0,0,.14)"; c.fillRect(x0, y0 + j, w, 0.6);
        for (let i = (row % 2) * 22; i < w; i += 44) {
          c.fillStyle = "rgba(0,0,0,.12)"; c.fillRect(x0 + i, y0 + j, 0.6, 9);
          c.fillStyle = `rgba(255,255,255,${0.02 + rnd(row * 97 + i) * 0.05})`; c.fillRect(x0 + i + 1, y0 + j + 1, 42, 7);
        }
      }
    } else {  // gilam plitkalar
      for (let i = 0; i < r.w; i++) for (let j = 0; j < r.h; j++) {
        c.fillStyle = (i + j) % 2 ? "rgba(255,255,255,.035)" : "rgba(0,0,0,.05)";
        c.fillRect(x0 + i * T, y0 + j * T, T, T);
      }
      c.fillStyle = "rgba(255,255,255,.035)";
      for (let k = 0; k < (r.w * r.h) / 2; k++) c.fillRect(x0 + rnd(k) * w, y0 + rnd(k + 7777) * h, 0.8, 0.8);
    }
  }
  function drawBackground() {
    bg = document.createElement("canvas");
    bg.width = Math.round(W * scale * dpr); bg.height = Math.round(H * scale * dpr);
    const c = bg.getContext("2d");
    c.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
    c.imageSmoothingEnabled = true;
    c.fillStyle = "#0d121a"; c.fillRect(0, 0, W, H);
    // yo'lak: sayqallangan plitka + gilam yo'lka
    c.fillStyle = lin(c, 0, 15 * T, 0, 19 * T, ["#3a4352", "#2f3746", "#3a4352"]); c.fillRect(0, 15 * T, W, 4 * T);
    for (let x = 0; x < W; x += 32) { c.fillStyle = "rgba(255,255,255,.04)"; c.fillRect(x, 15 * T, 0.7, 4 * T); }
    rr(c, 4, CORRIDOR_Y - 8, W - 8, 16, 3, lin(c, 0, CORRIDOR_Y - 8, 0, CORRIDOR_Y + 8, ["#4a3a63", "#3b2e52"]));
    c.strokeStyle = "rgba(255,210,140,.35)"; c.lineWidth = 0.8; c.setLineDash([6, 5]);
    c.beginPath(); c.moveTo(10, CORRIDOR_Y - 5); c.lineTo(W - 10, CORRIDOR_Y - 5); c.moveTo(10, CORRIDOR_Y + 5); c.lineTo(W - 10, CORRIDOR_Y + 5); c.stroke();
    c.setLineDash([]);
    for (const [id, r] of Object.entries(ROOMS)) {
      drawFloor(c, id, r);
      const top = r.y * T, bot = (r.y + r.h) * T, left = r.x * T, right = (r.x + r.w) * T;
      // yuqori devor
      c.fillStyle = lin(c, 0, top, 0, top + 28, [shade(WALL[id], 1.15), WALL[id], shade(WALL[id], 0.78)]);
      c.fillRect(left, top, r.w * T, 28);
      c.fillStyle = shade(WALL[id], 0.5); c.fillRect(left, top + 27, r.w * T, 3);
      c.fillStyle = "rgba(0,0,0,.18)"; c.fillRect(left, top + 30, r.w * T, 5);
      // derazalar (osmon)
      for (let wx = left + 18; wx < right - 34; wx += 70) {
        rr(c, wx, top + 4, 30, 19, 1.5, "#2a3240");
        c.fillStyle = lin(c, 0, top + 6, 0, top + 21, ["#8cc8f0", "#cfe9fb"]); c.fillRect(wx + 2, top + 6, 26, 15);
        c.fillStyle = "rgba(255,255,255,.45)"; c.beginPath(); c.moveTo(wx + 4, top + 21); c.lineTo(wx + 12, top + 6); c.lineTo(wx + 16, top + 6); c.lineTo(wx + 8, top + 21); c.fill();
        c.fillStyle = "#2a3240"; c.fillRect(wx + 14.4, top + 6, 1.2, 15); c.fillRect(wx + 2, top + 13, 26, 1);
      }
      // devorlar va eshik
      c.fillStyle = "#0a0e14";
      c.fillRect(left, top - 2, r.w * T, 3); c.fillRect(left, bot - 2, r.w * T, 4);
      c.fillRect(left - 2, top, 4, r.h * T); c.fillRect(right - 2, top, 4, r.h * T);
      const dx = doorX(id), dy = r.side === "top" ? bot : top;
      c.fillStyle = "#353e4d"; c.fillRect(dx - T, dy - 3, 2 * T, 6);
      rr(c, dx - T - 4, dy - 6, 4, 12, 1, "#8a6038"); rr(c, dx + T, dy - 6, 4, 12, 1, "#8a6038");
    }
    // ish stollari
    for (const t of teams) for (const id of t.agents) {
      const d = desks.get(id), a = agents.get(id);
      if (d && a) drawDesk(c, d, a.name, t.color);
    }
    // xona bezaklari: gul, doska, majlis stoli
    for (const [id, r] of Object.entries(ROOMS)) {
      if (id === "rest") continue;
      plant(c, r.x * T + 12, (r.y + 2) * T + 6); plant(c, (r.x + r.w) * T - 12, (r.y + 2) * T + 6);
      const tc = teamColor(id), bx = (r.x + r.w / 2) * T;
      softShadow(c, 3, 1.5);
      rr(c, bx - 24, r.y * T + 3, 48, 20, 1.5, "#f2f5f9");
      noShadow(c);
      rr(c, bx - 24, r.y * T + 3, 48, 2.5, [1.5, 1.5, 0, 0], tc);
      for (let i = 0; i < 3; i++) rr(c, bx - 20, r.y * T + 9 + i * 4.2, 12 + ((hash(id) >>> i) % 22), 1.6, 0.8, i % 2 ? "#9aa6b8" : tc);
      c.strokeStyle = tc; c.lineWidth = 0.8; c.beginPath(); c.arc(bx + 14, r.y * T + 13, 5, 0, TAU * 0.7); c.stroke();
    }
    for (let x = 2 * T; x < W; x += 12 * T) plant(c, x, 15 * T + 6, 0.9);
    for (const t of teams) {
      const r = ROOMS[t.id]; if (!r || r.side !== "bottom") continue;
      const ys = t.agents.map((id) => (desks.get(id) || {}).oy || 0);
      const free0 = Math.max(...ys) + 62, free1 = (r.y + r.h) * T - 30;
      if (free1 - free0 < 56) continue;
      const cx = (r.x + r.w / 2) * T, cy = (free0 + free1) / 2, tw = Math.min(r.w * T - 90, 120);
      rr(c, cx - tw / 2 - 16, cy - 28, tw + 32, 56, 8, "rgba(255,255,255,.05)");
      for (let i = 0; i < Math.floor(tw / 24); i++) {
        const chx = cx - tw / 2 + 12 + i * 24;
        rr(c, chx - 6, cy - 22, 12, 9, 3, "#2f343d"); rr(c, chx - 6, cy + 13, 12, 9, 3, "#2f343d");
      }
      softShadow(c, 6, 3);
      rr(c, cx - tw / 2, cy - 13, tw, 26, 10, lin(c, 0, cy - 13, 0, cy + 13, ["#a8784a", "#86592f"]));
      noShadow(c);
      rr(c, cx - 11, cy - 7, 22, 13, 1.5, "#2a2e36"); rr(c, cx - 10, cy - 6, 20, 10, 1, "#173450");
      rr(c, cx - tw / 2 + 10, cy - 5, 11, 8, 0.6, "#f7f4ec"); rr(c, cx + tw / 2 - 18, cy - 4, 6, 7, 1.5, "#f4f1ea");
      rr(c, r.x * T + 8, free1 - 36, 24, 32, 2, "#6a4526");
      for (let i = 0; i < 3; i++) for (let k = 0; k < 4; k++) rr(c, r.x * T + 10 + k * 5, free1 - 33 + i * 10, 4, 8, 0.6, ["#2d6aa0", "#c0392b", "#e8b04a", "#2f8f45"][(i + k) % 4]);
    }
    // dam olish xonasi
    const Rm = ROOMS.rest, rx = Rm.x * T, ry = Rm.y * T, rw = Rm.w * T, rh = Rm.h * T;
    rr(c, rx + 22, ry + 54, rw - 44, rh - 88, 12, lin(c, rx, ry, rx + rw, ry + rh, ["rgba(190,90,70,.30)", "rgba(150,60,80,.30)"]));
    c.strokeStyle = "rgba(255,220,170,.25)"; c.lineWidth = 1.2; c.beginPath(); c.roundRect(rx + 28, ry + 60, rw - 56, rh - 100, 9); c.stroke();
    const seen = new Set();
    for (const s of restSeats) {
      const key = s.ox + ":" + s.oy; if (seen.has(key)) continue; seen.add(key);
      const { ox, oy } = s;
      softShadow(c, 6, 3);
      rr(c, ox - 5, oy, 58, 14, 6, lin(c, 0, oy, 0, oy + 14, ["#7d5cc0", "#5b3f8c"]));        // suyanchiq
      noShadow(c);
      rr(c, ox - 7, oy + 4, 8, 20, 4, lin(c, ox - 7, 0, ox + 1, 0, ["#5a3f8f", "#6d4ea8"]));  // chap tirsak
      rr(c, ox + 47, oy + 4, 8, 20, 4, lin(c, ox + 47, 0, ox + 55, 0, ["#6d4ea8", "#5a3f8f"])); // o'ng tirsak
      for (let k = 0; k < 3; k++) rr(c, ox + 1 + k * 15.4, oy + 12, 14.6, 12, 3, lin(c, 0, oy + 12, 0, oy + 24, ["#8b6bd0", "#6a4ba3"]));
      // kofe stolchasi
      softShadow(c, 4, 2);
      rr(c, ox + 9, oy + 36, 30, 12, 6, lin(c, 0, oy + 36, 0, oy + 48, ["#a8784a", "#80552d"]));
      noShadow(c);
      rr(c, ox + 13, oy + 38, 5, 5, 1.2, "#f4f1ea"); ell(c, ox + 30, oy + 42, 4.5, 2.5, "#e05a47");
      ell(c, ox + 22, oy + 41, 2.4, 1.6, "#f6d36b");
    }
    // devor yonidagi buyumlar: kofe burchagi, suv sovutgich, kitob javoni
    softShadow(c, 4, 2);
    rr(c, rx + 12, ry + 30, 34, 20, 2, lin(c, 0, ry + 30, 0, ry + 50, ["#6b717c", "#474c55"]));
    rr(c, rx + 50, ry + 28, 13, 22, 2, "#dfe6ef");
    rr(c, rx + rw - 46, ry + 28, 34, 24, 2, "#6a4526");
    noShadow(c);
    rr(c, rx + 16, ry + 33, 10, 9, 1.5, "#1d2128"); circ(c, rx + 33, ry + 37, 2.4, "#c0392b"); rr(c, rx + 30, ry + 43, 12, 3, 1, "#2a2e36");
    rr(c, rx + 52, ry + 22, 9, 8, [3, 3, 1, 1], "#8fc9ef"); circ(c, rx + 56.5, ry + 40, 1.4, "#4fa3e0");
    for (let i = 0; i < 2; i++) for (let k = 0; k < 6; k++) rr(c, rx + rw - 44 + k * 5, ry + 30 + i * 11, 4, 9, 0.6, ["#c0392b", "#2f8f45", "#2d6aa0", "#e8b04a", "#8e44ad", "#16a085"][(k + i * 3) % 6]);
    plant(c, rx + 14, ry + rh - 30, 1.2); plant(c, rx + rw - 14, ry + rh - 30, 1.2);
    for (const [bx, col] of [[rx + 74, "#e05a47"], [rx + 112, "#3fa0d0"], [rx + 150, "#e8b04a"], [rx + 188, "#3ddc97"]]) {
      softShadow(c, 4, 2);
      c.fillStyle = rad(c, bx - 3, ry + rh - 25, 1, 13, [shade(col, 1.25), col, shade(col, 0.7)]);
      c.beginPath(); c.ellipse(bx, ry + rh - 22, 12, 8, 0, 0, TAU); c.fill();
      noShadow(c);
    }
    // butun ofisga yumshoq vinyetka
    c.fillStyle = rad(c, W / 2, H / 2, Math.min(W, H) * 0.35, Math.max(W, H) * 0.75, ["rgba(0,0,0,0)", "rgba(0,0,0,.28)"]);
    c.fillRect(0, 0, W, H);
  }

  /* ---------- kadr ---------- */
  function fpx(px) { return Math.max(px, px * 1.2 / scale); }
  function bubble(c, x, y, text, col, icon) {
    const fs = fpx(6.5);
    c.font = `600 ${fs}px Segoe UI, sans-serif`;
    const full = (icon ? icon + " " : "") + text;
    let t = full;
    while (c.measureText(t).width > 168 && t.length > 4) t = t.slice(0, -2);
    if (t !== full) t = t.slice(0, -1) + "…";
    const w = c.measureText(t).width + 10, h = fs + 7;
    const bx = x - w / 2, by = y - h;
    softShadow(c, 6, 2, "rgba(0,0,0,.45)");
    c.fillStyle = "rgba(12,18,30,.94)"; c.beginPath(); c.roundRect(bx, by, w, h, h / 2); c.fill();
    noShadow(c);
    c.strokeStyle = col; c.lineWidth = 1.1 / scale; c.stroke();
    c.fillStyle = "rgba(12,18,30,.94)"; c.beginPath(); c.moveTo(x - 3, by + h - 0.5); c.lineTo(x, by + h + 4); c.lineTo(x + 3, by + h - 0.5); c.fill();
    c.fillStyle = "#eef5ff"; c.textBaseline = "middle"; c.textAlign = "center";
    c.fillText(t, x, by + h / 2 + 0.5);
  }
  function nightAlpha() {
    const hr = new Date().getHours() + new Date().getMinutes() / 60;
    if (hr >= 7 && hr <= 18) return 0;
    if (hr > 18 && hr < 20) return (hr - 18) / 2 * 0.3;
    if (hr > 5 && hr < 7) return (7 - hr) / 2 * 0.3;
    return 0.3;
  }
  function frame(now) {
    if (!running) return;
    raf = requestAnimationFrame(frame);
    if (now - lastT < 33) return;
    const dt = Math.min(0.1, (now - lastT) / 1000 || 0.03);
    lastT = now;
    for (const a of agents.values()) { steer(a, now); move(a, dt, now); }
    const c = ctx;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.imageSmoothingEnabled = true;
    c.drawImage(bg, 0, 0);
    c.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
    const na = nightAlpha();
    if (na) { c.fillStyle = `rgba(8,14,40,${na})`; c.fillRect(0, 0, W, H); }
    // derazadan tushgan quyosh nuri (kunduzi)
    if (na < 0.15) {
      c.save(); c.globalCompositeOperation = "lighter";
      for (const r of Object.values(ROOMS)) {
        const top = r.y * T + 30;
        for (let wx = r.x * T + 18; wx < (r.x + r.w) * T - 34; wx += 70) {
          c.fillStyle = lin(c, 0, top, 0, top + 70, ["rgba(255,236,190,.10)", "rgba(255,236,190,0)"]);
          c.beginPath(); c.moveTo(wx, top); c.lineTo(wx + 30, top); c.lineTo(wx + 52, top + 70); c.lineTo(wx + 18, top + 70); c.fill();
        }
      }
      c.restore();
    }
    for (const [id, d] of desks) drawScreen(c, d, agents.get(id), now);
    // televizor
    const Rm = ROOMS.rest, tvx = Rm.x * T + Rm.w * T / 2 - 34, tvy = Rm.y * T + 3;
    softShadow(c, 5, 2);
    rr(c, tvx, tvy, 68, 26, 2.5, "#0e1014");
    noShadow(c);
    const sc = Math.floor(now / 3000) % 4, tvc = [["#1f5f9a", "#62b2e8"], ["#2a7a3c", "#8fd18a"], ["#6a2f8f", "#d08ae8"], ["#9a3a2a", "#f0a35a"]][sc];
    c.fillStyle = lin(c, tvx + 2, tvy + 2, tvx + 66, tvy + 24, tvc); c.fillRect(tvx + 2, tvy + 2, 64, 22);
    circ(c, tvx + 14 + (now / 50) % 40, tvy + 13, 5, "rgba(255,255,255,.35)");
    rr(c, tvx + 6, tvy + 18, 34, 3, 1, "rgba(255,255,255,.7)");
    c.save(); c.globalCompositeOperation = "lighter";
    c.fillStyle = rad(c, tvx + 34, tvy + 26, 2, 60, [`${tvc[1]}33`, `${tvc[1]}00`]); c.fillRect(tvx - 30, tvy, 128, 80);
    c.restore();
    // devor soati
    const d = new Date(), cx = 37 * T, cy = 15 * T + 12;
    softShadow(c, 4, 2);
    circ(c, cx, cy, 10, "#f6f8fb");
    noShadow(c);
    c.strokeStyle = "#2a2e36"; c.lineWidth = 1.4; c.beginPath(); c.arc(cx, cy, 10, 0, TAU); c.stroke();
    for (let i = 0; i < 12; i++) { const an = i / 12 * TAU; c.fillStyle = "#2a2e36"; c.fillRect(cx + Math.sin(an) * 8 - 0.4, cy - Math.cos(an) * 8 - 0.4, 0.8, 0.8); }
    const hand = (ang, len, wdt, col) => limb(c, cx, cy, cx + Math.sin(ang) * len, cy - Math.cos(ang) * len, wdt, col);
    hand((d.getHours() % 12 + d.getMinutes() / 60) / 12 * TAU, 5, 1.5, "#2a2e36");
    hand(d.getMinutes() / 60 * TAU, 7.4, 1, "#2a2e36");
    hand((d.getSeconds() + d.getMilliseconds() / 1000) / 60 * TAU, 8, 0.5, "#e05a47");
    circ(c, cx, cy, 1, "#e05a47");
    // xona yorliqlari
    c.textBaseline = "middle"; c.textAlign = "left";
    for (const t of teams.concat([{ id: "rest", title: "Dam olish xonasi", emoji: "☕", color: "#e0a070" }])) {
      const r = ROOMS[t.id]; if (!r) continue;
      const ids = t.agents || [...agents.values()].filter((a) => onSofa(a)).map((a) => a.id);
      const busy = t.agents ? ids.filter((id) => (agents.get(id) || {}).status === "work").length : 0;
      const label = t.agents ? `${t.emoji} ${t.title} · ${busy ? busy + " ishlayapti" : "bo'sh"}`
                             : `${t.emoji} ${t.title} · ${ids.length} kishi dam olyapti`;
      const fs = fpx(7.5);
      c.font = `700 ${fs}px Segoe UI, sans-serif`;
      const w = c.measureText(label).width + 14, h = fs + 8;
      const lx = r.x * T + 8, ly = (r.y + r.h) * T - h - 8;
      softShadow(c, 5, 2, "rgba(0,0,0,.4)");
      c.fillStyle = "rgba(9,13,21,.82)"; c.beginPath(); c.roundRect(lx, ly, w, h, h / 2); c.fill();
      noShadow(c);
      if (busy) { c.strokeStyle = t.color; c.lineWidth = 1 / scale; c.stroke(); }
      c.fillStyle = busy ? t.color : "#d6e1f0"; c.fillText(label, lx + 7, ly + h / 2 + 0.5);
    }
    // odamchalar
    const list = [...agents.values()].sort((p, q) => p.y - q.y);
    for (const a of list) drawPerson(c, a, now);
    // tunda ishlayotganlar ustidagi iliq yorug'lik
    for (const a of list) {
      const col = teamColor(a.team);
      if (a.status === "work" && atDesk(a)) {
        const k = kindOf(a);
        bubble(c, a.x, a.y - 62 + Math.sin(now / 420 + hash(a.id)) * 1.2, `${a.name}: ${a.task || KIND_TEXT[k]}`, col, KIND_ICON[k]);
      } else if (a.status === "work" && a.path.length) bubble(c, a.x, a.y - 44, `${a.name} ishga ketyapti…`, col, "🚶");
      else if (a.path.length && a.goal && a.goal.room === "rest") bubble(c, a.x, a.y - 44, `${a.name}: ish tugadi, dam olgani…`, "#e0a070", "☕");
      else if (onSofa(a) && restAct(a, now) === "sleep") {
        c.font = `700 ${fpx(7)}px Segoe UI`; c.fillStyle = "rgba(220,230,255,.85)"; c.textAlign = "center";
        const z = (now / 1500 + (hash(a.id) % 100) / 100) % 1;
        c.globalAlpha = 1 - z; c.fillText("z", a.x + 8 + z * 4, a.y - 44 - z * 10); c.globalAlpha = 1;
        c.font = `700 ${fpx(5)}px Segoe UI`; c.fillText("z", a.x + 6, a.y - 40);
      } else if (onSofa(a) && restAct(a, now) === "talk" && Math.floor(now / 3000 + hash(a.id)) % 3 === 0) {
        bubble(c, a.x, a.y - 44, ["😄", "☕?", "👍", "😂"][Math.floor(now / 3000) % 4], "#e0a070");
      }
    }
    const sel = pinned || hover;
    if (sel) {
      c.strokeStyle = "rgba(255,255,255,.9)"; c.lineWidth = 1.3 / scale;
      c.beginPath(); c.ellipse(sel.x, sel.y + 0.5, 12, 4.5, 0, 0, TAU); c.stroke();
      if (!(sel.status === "work" && atDesk(sel))) bubble(c, sel.x, sel.y - 44, `${sel.name} — ${sel.role}`, teamColor(sel.team));
    }
  }

  /* ---------- o'lcham va kattalashtirish ---------- */
  function resize() {
    if (!canvas) return;
    const avail = $("officeStage").clientWidth || W;
    const fit = Math.max(0.62, Math.min(2.4, avail / W));
    scale = zoomMode === "fit" ? fit : Math.max(0.6, Math.min(3, zoomMode));
    dpr = window.devicePixelRatio || 1;
    canvas.style.width = Math.round(W * scale) + "px";
    canvas.style.height = Math.round(H * scale) + "px";
    canvas.width = Math.round(W * scale * dpr);
    canvas.height = Math.round(H * scale * dpr);
    if (loaded) drawBackground();
    const z = $("officeZoomLbl"); if (z) z.textContent = zoomMode === "fit" ? "Sig'dirilgan" : Math.round(scale * 100) + "%";
  }
  function zoom(k) {
    const st = $("officeStage");
    const cx = (st.scrollLeft + st.clientWidth / 2) / scale, cy = (st.scrollTop + st.clientHeight / 2) / scale;
    zoomMode = k === "fit" ? "fit" : Math.max(0.6, Math.min(3, scale * k));
    resize();
    if (zoomMode !== "fit") { st.scrollLeft = cx * scale - st.clientWidth / 2; st.scrollTop = cy * scale - st.clientHeight / 2; }
  }
  function focusAgent(a) {
    if (office3d && office3d.focus && (mode === "3d" || mode === "4d")) {
      office3d.focus(a.id); pinned = a; showInfo(a);
      $("office3dBox").scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    if (zoomMode === "fit" || scale < 1.6) { zoomMode = 1.8; resize(); }
    const st = $("officeStage");
    st.scrollTo({ left: a.x * scale - st.clientWidth / 2, top: a.y * scale - st.clientHeight / 2, behavior: "smooth" });
    pinned = a; showInfo(a);
  }

  /* ---------- jonli panel va ro'yxat ---------- */
  function dur(sec) {
    const s = Math.max(0, Math.floor(Date.now() / 1000 - sec));
    return s < 3600 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${Math.floor(s / 3600)} soat`;
  }
  function ago(sec) {
    const s = Math.max(0, Date.now() / 1000 - sec);
    if (s < 60) return "hozirgina";
    if (s < 3600) return Math.floor(s / 60) + " daq";
    return Math.floor(s / 3600) + " soat";
  }
  function renderLive() {
    const box = $("officeLive"); if (!box) return;
    const work = [...agents.values()].filter((a) => a.status === "work");
    $("officeCount").textContent = `🟢 Ishlayapti: ${work.length} · ☕ Dam olyapti: ${agents.size - work.length}`;
    box.innerHTML = "";
    if (!work.length) {
      const p = document.createElement("div"); p.className = "olive-empty";
      p.textContent = "☕ Hozir hamma dam olyapti. RBA'ga ish bering — kerakli agentlar stoliga borib ishlaydi.";
      box.append(p); return;
    }
    for (const a of work) {
      const k = kindOf(a), team = teamOf(a.team);
      const b = document.createElement("button"); b.type = "button"; b.className = "olive-card";
      b.style.setProperty("--tc", team.color || "#4fd1ff");
      b.onclick = () => focusAgent(a);
      const i = document.createElement("span"); i.className = "olive-ic"; i.textContent = KIND_ICON[k];
      const txt = document.createElement("span"); txt.className = "olive-txt";
      const n = document.createElement("b"); n.textContent = `${a.name} · ${a.role}`;
      const t = document.createElement("small"); t.textContent = a.task || KIND_TEXT[k];
      const m = document.createElement("em");
      m.textContent = `${team.emoji || ""} ${team.title || ""} · ${atDesk(a) ? KIND_TEXT[k] : "stoliga ketyapti"} · ⏱ ${dur(a.since)}`;
      txt.append(n, t, m); b.append(i, txt); box.append(b);
    }
  }
  function renderList() {
    const box = $("officeTeams"); if (!box) return;
    box.innerHTML = "";
    for (const t of teams) {
      const card = document.createElement("div");
      card.className = "oteam"; card.style.setProperty("--tc", t.color);
      const head = document.createElement("div"); head.className = "oteam-h"; head.textContent = `${t.emoji} ${t.title}`;
      card.append(head);
      for (const id of t.agents) {
        const a = agents.get(id); if (!a) continue;
        const row = document.createElement("button");
        row.className = "oagent " + (a.status === "work" ? "on" : "off"); row.type = "button";
        row.onclick = () => focusAgent(a);
        const st = a.status === "work" ? `${KIND_ICON[kindOf(a)]} ${a.task || KIND_TEXT[kindOf(a)]}`
                                       : `☕ Dam olyapti · ${ago(a.since)} · bugun ${a.done} ta ish`;
        const dot = document.createElement("span"); dot.className = "odot";
        const tx = document.createElement("span"); tx.className = "otxt";
        const b = document.createElement("b"); b.textContent = a.name;
        const s = document.createElement("small"); s.textContent = a.role;
        const e = document.createElement("em"); e.textContent = st;
        tx.append(b, s, e); row.append(dot, tx); card.append(row);
      }
      box.append(card);
    }
    renderLive();
  }
  function showInfo(a) {
    const box = $("officeInfo"); if (!box) return;
    if (!a) { box.hidden = true; return; }
    box.hidden = false; box.innerHTML = "";
    const team = teamOf(a.team), k = kindOf(a);
    const close = document.createElement("button"); close.className = "ghost oclose"; close.textContent = "✕";
    close.onclick = () => { pinned = null; showInfo(null); };
    const h = document.createElement("b"); h.textContent = `${a.name} — ${a.role}`;
    const p1 = document.createElement("div"); p1.textContent = `${team.emoji || ""} ${team.title || ""}`;
    const p2 = document.createElement("div");
    p2.textContent = a.status === "work" ? `🟢 ${KIND_ICON[k]} ${a.task || KIND_TEXT[k]} (⏱ ${dur(a.since)})`
                                         : `☕ Dam olyapti (${ago(a.since)})`;
    const p3 = document.createElement("div"); p3.className = "muted";
    p3.textContent = `Bugun bajargan ishlari: ${a.done}` + (a.last ? ` · Oxirgisi: ${a.last}` : "");
    box.append(close, h, p1, p2, p3);
  }
  let listTimer = 0;
  function listSoon() { clearTimeout(listTimer); listTimer = setTimeout(() => { renderList(); renderOrg(); }, 200); }

  function pick(ev) {
    const r = canvas.getBoundingClientRect();
    const x = (ev.clientX - r.left) / scale, y = (ev.clientY - r.top) / scale;
    let best = null, bd = 20;
    for (const a of agents.values()) {
      const d = Math.hypot(a.x - x, a.y - 20 - y);
      if (d < bd) { bd = d; best = a; }
    }
    return best;
  }

  async function load() {
    try {
      const r = await fetch("/api/office");
      if (!r.ok) throw new Error(r.statusText);
      const data = await r.json();
      teams = data.teams;
      org = data.org || null; cfgO = data.cfg || null; trained = data.trained || {};
      const first = !loaded;
      for (const info of data.agents) upsert(info);
      layout();
      loaded = true;
      resize();
      if (first) for (const a of agents.values()) placeNow(a);
      renderList();
      bindOrg(); renderOrg(); renderCfg(); loadReports();
      $("officeErr").hidden = true;
    } catch (e) {
      $("officeErr").hidden = false;
      $("officeErr").textContent = "Ofis holatini olib bo'lmadi: " + e.message;
    }
  }
  function start() {
    if (running || !loaded) return;
    catchUp();
    running = true; lastT = 0; raf = requestAnimationFrame(frame);
    clearInterval(liveTimer); liveTimer = setInterval(() => { renderLive(); if (pinned) showInfo(pinned); }, 1000);
  }
  let stoppedAt = 0;
  function catchUp() {  // bo'lim yopiq turgan vaqtda ham odamchalar yo'lini bosib o'tgan bo'lsin
    if (!stoppedAt) return;
    const now = performance.now(), gap = Math.min(600, (now - stoppedAt) / 1000);
    stoppedAt = 0;
    for (const a of agents.values()) {
      for (let k = 0; k < 2; k++) { steer(a, now); if (a.path.length) move(a, gap, now - MIN_DESK - 1); }
    }
  }
  function stop() { if (running) stoppedAt = performance.now(); running = false; cancelAnimationFrame(raf); clearInterval(liveTimer); }

  /* ---------- tuzilma (org chart) va hisobotlar ---------- */
  let org = null, cfgO = null, trained = {};
  const nameOf = (id) => id === "ega" ? "👤 Siz (ega)" : ((agents.get(id) || {}).name || id);
  function orgNode(id, cls) {
    const a = agents.get(id);
    const b = document.createElement("button");
    b.type = "button";
    b.className = "org-node " + (cls || "") + (a && a.status === "work" ? " on" : "");
    const st = document.createElement("span"); st.className = "st";
    const t = document.createElement("span");
    t.textContent = a ? `${a.name} — ${a.role.split(" — ")[0]}` : nameOf(id);
    b.append(st, t);
    if (trained[id]) { const g = document.createElement("span"); g.className = "org-badge"; g.textContent = "🎓"; g.title = "Professional bilim: The Agency (GitHub)"; b.append(g); }
    if (a) b.onclick = () => focusAgent(a);
    return b;
  }
  function renderOrg() {
    const box = $("officeOrg"); if (!box || !org) return;
    box.innerHTML = "";
    const top = document.createElement("div"); top.className = "org-top";
    const ega = document.createElement("div"); ega.className = "org-node big"; ega.textContent = "👤 Siz — ega";
    const arr = () => { const s = document.createElement("div"); s.className = "org-arrow"; s.textContent = "▲ hisobot"; return s; };
    top.append(ega, arr(), orgNode("jarvis"), arr(), orgNode("direktor", "big"));
    if (org.staff && org.staff.length) { const st = document.createElement("div"); st.className = "org-arrow"; st.textContent = "yordamchi: " + org.staff.map(nameOf).join(", "); top.append(st); }
    top.append(arr());
    const grid = document.createElement("div"); grid.className = "org-teams";
    for (const t of org.teams) {
      const c = document.createElement("div"); c.className = "org-team"; c.style.setProperty("--tc", t.color);
      const h = document.createElement("div"); h.className = "oteam-h"; h.textContent = `${t.emoji} ${t.title}`;
      c.append(h, orgNode(t.lead, "lead"));
      for (const m of t.members) c.append(orgNode(m, "mem"));
      grid.append(c);
    }
    box.append(top, grid);
  }
  function fmtTime(sec) {
    const d = new Date(sec * 1000);
    return d.toLocaleString("uz-UZ", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  }
  async function loadReports() {
    const box = $("officeReports"); if (!box) return;
    try {
      const r = await fetch("/api/office/reports?limit=40");
      const data = await r.json();
      box.innerHTML = "";
      if (!data.reports.length) { box.innerHTML = '<p class="muted">Hali hisobot yo\'q.</p>'; return; }
      for (const rep of data.reports) {
        const d = document.createElement("details"); d.className = "orep " + (rep.kind || "");
        const a = agents.get(rep.from);
        if (a && rep.kind === "team") d.style.setProperty("--rc", (teams.find((t) => t.id === a.team) || {}).color || "#4fd1ff");
        const s = document.createElement("summary");
        const t = document.createElement("span"); t.className = "rt";
        t.textContent = ({ final: "✅ ", daily: "📊 ", plan: "🗂 " }[rep.kind] || "📄 ") + rep.title;
        const m = document.createElement("span"); m.className = "rm";
        m.textContent = `${nameOf(rep.from)} → ${nameOf(rep.to)} · ${fmtTime(rep.time)}`;
        s.append(t, m);
        const b = document.createElement("div"); b.className = "rb"; b.textContent = rep.text;
        d.append(s, b); box.append(d);
      }
    } catch { /* tarmoq */ }
  }
  let repTimer = 0;
  function reportsSoon() { clearTimeout(repTimer); repTimer = setTimeout(loadReports, 600); }
  function renderCfg() {
    if (!cfgO) return;
    $("oAuto").checked = !!cfgO.autonomy; $("oMorning").value = cfgO.morning; $("oEvening").value = cfgO.evening;
    $("oMax").value = String(cfgO.max_tasks);
  }
  async function saveCfg() {
    const body = { autonomy: $("oAuto").checked, morning: $("oMorning").value, evening: $("oEvening").value, max_tasks: Number($("oMax").value) };
    try {
      const r = await fetch("/api/office/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      cfgO = (await r.json()).cfg || cfgO;
    } catch { /* tarmoq */ }
  }
  async function runNow(what, btn) {
    btn.disabled = true;
    try {
      const r = await fetch("/api/office/run/" + what, { method: "POST" });
      const d = await r.json();
      btn.textContent = d.started ? "⏳ Boshlandi…" : "⏳ Allaqachon ishlayapti";
    } catch { btn.textContent = "Xato"; }
    setTimeout(() => { btn.disabled = false; btn.textContent = what === "morning" ? "▶ Kun rejasi" : "📊 Kunlik hisobot"; }, 8000);
  }
  let orgBound = false;
  function bindOrg() {
    if (orgBound) return; orgBound = true;
    for (const id of ["oAuto", "oMorning", "oEvening", "oMax"]) $(id).addEventListener("change", saveCfg);
    $("oRunMorning").onclick = () => runNow("morning", $("oRunMorning"));
    $("oRunEvening").onclick = () => runNow("evening", $("oRunEvening"));
  }

  /* ---------- 3D ko'rinish (Jarvis jamoasi yasagan office3d.js) ---------- */
  let mode = "2d", office3d = null, loading3d = null;
  try { mode = localStorage.getItem("jarvis.officeMode") || "2d"; } catch { /* yo'q */ }
  let tourOn = false, soundOn = false;
  function fxButtons() {
    $("o3dTour").classList.toggle("on", tourOn);
    $("o3dSound").hidden = mode !== "4d";
    $("o3dSound").classList.toggle("on", soundOn);
    $("o3dSound").textContent = soundOn ? "🔊 Ovoz" : "🔇 Ovoz";
  }
  function applyFx() {
    if (!office3d || !office3d.setFx) return;
    office3d.setFx(mode === "4d");
    if (mode !== "4d") soundOn = false;
    office3d.setTour(tourOn);
    office3d.setSound(mode === "4d" && soundOn);
    fxButtons();
  }
  async function apply3d() {
    const is3 = mode === "3d" || mode === "4d";
    for (const m of ["2d", "3d", "4d"]) $("officeMode" + m[0] + "d").classList.toggle("on", mode === m);
    for (const id of ["officeZoomOut", "officeZoomIn", "officeZoomFit", "officeZoomLbl"]) $(id).hidden = is3;
    $("officeStage").hidden = is3;
    $("office3dBox").hidden = !is3;
    if (!is3) { if (office3d) { office3d.dispose(); office3d = null; } if (visible) start(); return; }
    stop();
    if (office3d) { applyFx(); return; }
    if (loading3d) return;
    $("office3dMsg").hidden = false;
    $("office3dMsg").textContent = "3D ofis yuklanmoqda…";
    loading3d = (async () => {
      try {
        const mod = await import("/static/office3d.js?v=20261121w");
        if ((mode !== "3d" && mode !== "4d") || !visible) return;
        const data = { assetBase: "/static/humans/", teams, agents: [...agents.values()].map((a) => ({ id: a.id, name: a.name, role: a.role, team: a.team,
                                                                          look: a.look, status: a.status, task: a.task })) };
        office3d = mod.createOffice3D($("office3dBox"), data);
        window.JVOffice3D = office3d;
        $("office3dMsg").hidden = true;
        if (mode === "4d" && !tourOn) tourOn = true;
        applyFx();
      } catch (e) {
        $("office3dMsg").textContent = "3D yuklanmadi (internet kerak: three.js): " + e.message;
      } finally { loading3d = null; }
    })();
    await loading3d;
  }
  function setMode(m) {
    mode = m;
    try { localStorage.setItem("jarvis.officeMode", m); } catch { /* yo'q */ }
    apply3d();
  }

  window.JVOffice = {
    async show() {
      visible = true;
      if (!canvas) {
        canvas = $("officeCanvas"); ctx = canvas.getContext("2d");
        canvas.addEventListener("mousemove", (e) => { hover = pick(e); canvas.style.cursor = hover ? "pointer" : "default"; });
        canvas.addEventListener("mouseleave", () => { hover = null; });
        canvas.addEventListener("click", (e) => { const a = pick(e); pinned = a; showInfo(a); });
        window.addEventListener("resize", () => { if (visible) resize(); });
        document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); else if (visible) start(); });
        $("officeZoomIn").onclick = () => zoom(1.25);
        $("officeZoomOut").onclick = () => zoom(0.8);
        $("officeZoomFit").onclick = () => zoom("fit");
      }
      await load();
      if (!this._modeBound) {
        this._modeBound = true;
        $("officeMode2d").onclick = () => setMode("2d");
        $("officeMode3d").onclick = () => setMode("3d");
        $("officeMode4d").onclick = () => { tourOn = true; setMode("4d"); };
        $("o3dTour").onclick = () => { tourOn = !tourOn; applyFx(); };
        $("o3dSound").onclick = () => { soundOn = !soundOn; applyFx(); };
      }
      if (mode === "2d") { apply3d(); start(); } else apply3d();
    },
    hide() {
      visible = false; stop();
      if (office3d) { office3d.dispose(); office3d = null; }  // yopiq bo'limda videokartani band qilmaslik
    },
    onEvent(ev) {
      if (ev.type === "office_report") { reportsSoon(); return; }
      if (ev.type === "office" || !loaded) return;
      if (!agents.has(ev.id)) { load(); return; }
      upsert(ev);
      if (office3d) office3d.update({ id: ev.id, status: ev.status, task: ev.task });
      if (pinned && pinned.id === ev.id) showInfo(pinned);
      listSoon();
    },
  };
  const v = document.getElementById("view-office");
  if (v && !v.hidden) window.JVOffice.show();
})();
