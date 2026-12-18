// Only the self-contained player is cached. Never intercept API calls or
// substitute a cached page for an HTTP error (including Basic Auth failures).
const cacheName = "song2me-player-v2";
self.addEventListener("install", event => event.waitUntil(
  caches.open(cacheName).then(cache => cache.add("/offline.html"))
));
self.addEventListener("activate", event => event.waitUntil(Promise.all([
  caches.delete("song2me-player-v1"), self.clients.claim(),
])));
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.mode !== "navigate" || url.origin !== location.origin ||
      !["/", "/offline.html"].includes(url.pathname)) return;
  event.respondWith(fetch(event.request).catch(async () => {
    const cache = await caches.open(cacheName);
    return await cache.match("/offline.html") || Response.error();
  }));
});
