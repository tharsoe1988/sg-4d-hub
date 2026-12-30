// SG 4D & TOTO Hub — Service Worker v3 (Timeout-Safe Offline Pre-cache)
const CACHE_NAME = "sg4d-hub-v8";
const NETWORK_TIMEOUT_MS = 4500;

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

function fetchWithTimeout(req, timeoutMs = NETWORK_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(req, { signal: controller.signal }).finally(() => clearTimeout(timer));
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async (cache) => {
      await Promise.allSettled(
        LOCAL_ASSETS.map(async (url) => {
          try {
            const res = await fetch(url, { cache: "no-store" });
            if (res && res.ok) await cache.put(url, res);
          } catch (e) {}
        })
      );
      await Promise.allSettled(
        CDN_ASSETS.map(async (url) => {
          try {
            const req = new Request(url, { mode: "no-cors" });
            const res = await fetch(req);
            if (res && (res.ok || res.type === "opaque")) await cache.put(url, res);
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

  // Network-First with 4.5s timeout for HTML & live JSON results (instant MRT/offline fallback)
  if (isSameOrigin && (req.mode === "navigate" || isNetworkFirst(url))) {
    event.respondWith(
      fetchWithTimeout(req)
        .then((res) => {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(url.pathname, clone).catch(() => {}));
          }
          return res;
        })
        .catch(async () => {
          const cached =
            (await caches.match(url.pathname, { ignoreSearch: true })) ||
            (await caches.match(req, { ignoreSearch: true })) ||
            (req.mode === "navigate" ? await caches.match("./index.html", { ignoreSearch: true }) : null);
          return cached || new Response("Offline", { status: 503 });
        })
    );
    return;
  }

  // Cache-First for CDN scripts, icons & static assets
  event.respondWith(
    caches.match(req, { ignoreSearch: true }).then((cached) => {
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