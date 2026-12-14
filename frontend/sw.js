// Naikkan versi V setiap kali app.js/style.css/index.html berubah.
const V = "roadmon-v4";
const SHELL = ["/", "/style.css", "/app.js", "/manifest.webmanifest", "/icons/icon-192.png"];
const simpan = (r, res) => { if (res.ok) { const c = res.clone(); caches.open(V).then(x => x.put(r, c)); } return res; };

self.addEventListener("install", e => { e.waitUntil(caches.open(V).then(c => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== V).map(x => caches.delete(x)))));
  self.clients.claim();
});
self.addEventListener("fetch", e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET") return;
  if (u.pathname.startsWith("/api/") || u.pathname === "/") {           // jaringan dulu, cache saat offline
    e.respondWith(fetch(r).then(res => simpan(r, res)).catch(() => caches.match(r)));
  } else if (u.origin === location.origin || u.hostname === "cdnjs.cloudflare.com") {  // shell & library: cache dulu
    e.respondWith(caches.match(r).then(h => h || fetch(r).then(res => simpan(r, res))));
  }                                                                       // tile peta: langsung ke jaringan
});
