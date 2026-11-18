/* Кошелёк — работа без интернета. Страница: сначала сеть, без сети — сохранённая копия. */
const V = "koshelek-v1";
const CORE = ["./", "index.html", "parse.js", "manifest.webmanifest", "icon-180.png", "icon-32.png"];
self.addEventListener("install", e => { e.waitUntil(caches.open(V).then(c => c.addAll(CORE)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("koshelek-") && k !== V).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const u = new URL(req.url);
  if (u.origin !== location.origin && u.hostname !== "telegram.org") return;
  e.respondWith((async () => {
    const c = await caches.open(V);
    try {
      const r = await fetch(req);
      if (r.ok) c.put(req, r.clone());
      return r;
    } catch (err) {
      const hit = await c.match(req, {ignoreSearch: true});
      if (hit) return hit;
      if (req.mode === "navigate") { const idx = await c.match("index.html"); if (idx) return idx; }
      throw err;
    }
  })());
});
