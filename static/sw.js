/* Showtimes.lb service worker.
   Pages: network first, so times are fresh, falling back to the last copy when offline (malls have bad signal).
   The site's own CSS/JS: network first too, so a redesign reaches people who already have the app.
   Posters and fonts: cache first, they never change. */
const VERSION = "__VERSION__";
const PAGES = "pages-" + VERSION;
const ASSETS = "assets-v2";   // v1 held stale copies of style.css/app.js

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(PAGES).then((c) => c.addAll(["./showtimes/", "./assets/style.css", "./assets/app.js"])).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => (k.startsWith("pages-") && k !== PAGES) || (k.startsWith("assets-") && k !== ASSETS)).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  if (req.mode === "navigate" || (url.origin === location.origin && /\.(json|css|js)$/.test(url.pathname))) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(PAGES).then((c) => c.put(req, copy));
          return res;
        })
        .catch(() => caches.match(req, { ignoreSearch: true }).then((r) => r || caches.match("./showtimes/")))
    );
    return;
  }

  if (/\.(css|js|png|jpe?g|webp|svg|woff2?)$/i.test(url.pathname) || url.hostname.includes("image.tmdb.org") || url.hostname.includes("fonts.g")) {
    event.respondWith(
      caches.match(req).then((hit) => hit || fetch(req).then((res) => {
        if (res.ok || res.type === "opaque") {
          const copy = res.clone();
          caches.open(ASSETS).then((c) => c.put(req, copy));
        }
        return res;
      }))
    );
  }
});
