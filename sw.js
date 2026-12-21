// SG 4D & TOTO Hub — Service Worker v2 (Full Offline Pre-cache)
const CACHE_NAME = "sg4d-hub-v2";

const LOCAL_ASSETS = [
  "./",
  "./index.html",
  "./manifest.json",
  "./icon.png",
  "./results.json",
  "./toto_results.json",
];

const CDN_ASSETS = [
  "https://cdn.tailwindcss.com/3.4.17",
  "https://cdn.jsdelivr.net/npm/xlsx@0.18.5/dist/xlsx.full.min.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async (cache) => {
      // Cache local assets individually so one missing file never blocks SW install
      await Promise.allSettled(
        LOCAL_ASSETS.map(async (url) => {
          try {
            const res = await fetch(url, { cache: "no-store" });
            if (res && res.ok) await cache.put(url, res);
          } catch (e) {}
        })
      );
      // Cache CDN scripts (supports opaque cross-origin responses safely)
      await Promise.allSettled(
        CDN_ASSETS.map(async (url) => {
          try {
            const req = new Request(url, { mode: "no-cors" });
            const res = await fetch(req);
            if (res) await cache.put(url, res);
          } catch (e) {}
        })
      );
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
      )
    ).then(() => self.clients.claim())
  );
});

function isNetworkFirst(url) {
  const path = url.pathname || "";
  return (
    path.endsWith(".json") ||
    path.endsWith(".html") ||
    path === "/" ||
    path.endsWith("/sg-4d-hub/")
  );
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  const isSameOrigin = url.origin === self.location.origin;
  const isKnownCdn = CDN_ASSETS.some((c) => req.url.startsWith(c));

  if (!isSameOrigin && !isKnownCdn) return;

  // Network-First for HTML & live JSON results (always fresh online, works offline)
  if (isSameOrigin && (req.mode === "navigate" || isNetworkFirst(url))) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(url.pathname, clone).catch(() => {}));
          }
          return res;
        })
        .catch(async () => {
          const cached =
            (await caches.match(url.pathname)) ||
            (await caches.match(req)) ||
            (req.mode === "navigate" ? await caches.match("./index.html") : null);
          return cached || new Response("Offline", { status: 503 });
        })
    );
    return;
  }

  // Cache-First for CDN scripts, icons & static assets (instant load + full offline UI)
  event.respondWith(
    caches.match(req).then((cached) => {
      if (cached) return cached;
      return fetch(req).then((res) => {
        if (res && (res.ok || res.type === "opaque")) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(req, clone).catch(() => {}));
        }
        return res;
      });
    })
  );
});