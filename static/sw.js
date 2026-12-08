// CampusCare service worker: makes the app installable and keeps the shell usable offline.
// API calls are never cached, so data is always live when online.
const CACHE = "campuscare-v7";
const SHELL = ["/", "/static/style.css?v=7", ...["icons", "i18n", "app", "insights", "issues", "detail", "staff", "admin"].map((f) => `/static/${f}.js?v=7`),
  "/static/icon-192.png", "/static/SVSUniv_Logo.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/") || url.pathname.startsWith("/uploads/")) return;
  if (req.mode === "navigate") {  // network first, fall back to the cached shell
    e.respondWith(fetch(req).then((r) => { caches.open(CACHE).then((c) => c.put("/", r.clone())); return r; }).catch(() => caches.match("/")));
    return;
  }
  e.respondWith(fetch(req).then((r) => { if (r.ok) caches.open(CACHE).then((c) => c.put(req, r.clone())); return r; }).catch(() => caches.match(req)));  // network first, cache only when offline
});
