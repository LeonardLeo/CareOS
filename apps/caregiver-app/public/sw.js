/**
 * Cache only the public, build-generated shell. Schedule and queued EVV data
 * remain in the application-managed IndexedDB stores, never in Cache Storage.
 */
const PREFIX = "careos-caregiver-shell-";
const CACHE = PREFIX + "__PRECACHE_VERSION__";
const SHELL = __PRECACHE_MANIFEST__;
const ASSETS = new Set(SHELL);

self.addEventListener("install", (event) => {
  // A partially installed shell is not usable. Keep the previous worker active
  // if any file fails; the new worker waits for existing clients to close.
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys
        .filter((key) => key.startsWith(PREFIX) && key !== CACHE)
        .map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.search || !ASSETS.has(url.pathname)) return;

  // Precache requests have different headers from module and stylesheet
  // requests. Vite preview responds with Vary: Origin, so matching the browser
  // request directly can miss a successfully installed public asset.
  // Ignore Vary ONLY for the exact, same-origin, query-free public shell list.
  // Never cache or intercept API responses, authenticated pages or writes.
  const key = request.mode === "navigate" ? "/index.html" : url.pathname;
  event.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const cached = await cache.match(key, { ignoreVary: true });
      // Keep HTML and assets from one build together. Do not refresh individual
      // files in place; a complete new worker installation replaces the shell.
      if (cached) return cached;
      return fetch(request).catch(() => new Response("Offline", { status: 503 }));
    }),
  );
});
