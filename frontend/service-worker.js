/* Only the versioned application shell is cached. Financial data stays on the network. */
const CACHE_PREFIX = "quantagent-shell-";
const CACHE_NAME = CACHE_PREFIX + "__BUILD_VERSION__";
const STATIC_ASSETS = ["/", "/manifest.json", "/icons/quantagent.svg", "/icons/icon-192.png", "/icons/icon-512.png", "/icons/apple-touch-icon.png", ...__PRECACHE_ASSETS__];
const SHELL_ROUTES = /^\/(?:market|stock|chat|lab|portfolio|settings)(?:\/|$)/;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)));
  // New versions wait for old tabs to close, avoiding mixed old/new lazy chunks.
});
self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter((name) => name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME).map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});
self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  if (request.mode === "navigate" && (url.pathname === "/" || SHELL_ROUTES.test(url.pathname))) {
    event.respondWith(fetch(request).catch(async () => {
      const shell = await (await caches.open(CACHE_NAME)).match("/");
      return shell || Response.error();
    }));
  } else if (STATIC_ASSETS.includes(url.pathname) && url.pathname !== "/" && !url.search) {
    event.respondWith((async () => {
      const cached = await (await caches.open(CACHE_NAME)).match(request);
      return cached || fetch(request);
    })());
  }
});
