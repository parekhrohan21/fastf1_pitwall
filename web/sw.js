/* Offline support: the app itself, plus the races that were opened (#224). */
const SHELL = "shell-v2", RACES = "races-v1", KEEP = 20;
const FILES = ["./", "index.html", "theme.js", "replay.css", "app.css", "onboard.js", "replay.js", "app.js", "manifest.json", "icons/icon-192.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(SHELL).then(c => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(names => Promise.all(names.filter(n => n !== SHELL && n !== RACES).map(n => caches.delete(n))))
    .then(() => self.clients.claim()));
});

/** Finished races never change: use the saved copy, and keep only the last few. */
async function race(request) {
  const cache = await caches.open(RACES), saved = await cache.match(request);
  if (saved) return saved;
  const answer = await fetch(request);
  if (answer.ok) {
    await cache.put(request, answer.clone());
    const keys = await cache.keys();
    await Promise.all(keys.slice(0, Math.max(0, keys.length - KEEP)).map(k => cache.delete(k)));
  }
  return answer;
}
/** Everything else: the network first, so updates show at once; the saved copy when offline. */
async function shell(request) {
  const cache = await caches.open(SHELL);
  try {
    const answer = await fetch(request);
    if (answer.ok) await cache.put(request, answer.clone());
    return answer;
  } catch (e) {
    const saved = await cache.match(request, { ignoreSearch: true });
    if (saved) return saved;
    throw e;
  }
}
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || !url.href.startsWith(self.registration.scope)) return;
  e.respondWith(url.pathname.endsWith(".bin") ? race(e.request) : shell(e.request));
});
