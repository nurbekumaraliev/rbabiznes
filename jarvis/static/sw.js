// Jarvis ilovasi (PWA): telefonda ilova sifatida o'rnatiladi. Ma'lumot keshlanmaydi — har doim jonli Jarvis.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => new Response(
    "<meta name=viewport content='width=device-width'><body style='background:#0b1220;color:#e2e8f0;font-family:sans-serif;padding:24px'>" +
    "<h2>RBA Biznes bilan aloqa yo'q</h2><p>Kompyuter yoniq va internetga ulanganini, ulanish manzili to'g'riligini tekshiring.</p></body>",
    { headers: { "Content-Type": "text/html; charset=utf-8" } })));
});
