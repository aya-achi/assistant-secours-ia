// Service worker : l'écran (numéros 141 / 15 / 112, GPS) reste disponible hors ligne.
// Les appels /api ne sont jamais mis en cache : une consigne vient toujours de l'API.
const CACHE = "secours-v2";
const COQUILLE = [
  "/", "/index.html", "/style.css", "/app.js", "/manifest.webmanifest", "/icon.svg",
  "/fonts/fraunces.woff2", "/fonts/plex-400.woff2", "/fonts/plex-600.woff2",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(COQUILLE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((cles) => Promise.all(cles.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  // Réseau d'abord (version à jour), cache si hors ligne.
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        const copie = r.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copie));
        return r;
      })
      .catch(() => caches.match(e.request).then((r) => r || caches.match("/index.html"))),
  );
});
