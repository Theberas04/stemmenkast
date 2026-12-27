/* Stemmenkast service worker -- alleen de app-schil, nooit audio of API. */
const CACHE = "stemmenkast-v2";
const SHELL = ["/", "/index.html", "/favicon.png", "/manifest.webmanifest",
               "/icon-192.png", "/icon-512.png", "/assets/werdens-media-logo.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((sleutels) =>
    Promise.all(sleutels.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
  ).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (url.origin !== location.origin) return;
  // Nooit API, audio of previews cachen: die zijn groot en veranderen.
  if (url.pathname.startsWith("/api/")) return;
  if (url.pathname.startsWith("/audio/")) return;
  const isSchil = SHELL.includes(url.pathname) || url.pathname === "/";
  if (!isSchil) return;
  e.respondWith(
    caches.match(e.request).then((antwoord) => antwoord || fetch(e.request).then((r) => {
      const kopie = r.clone();
      caches.open(CACHE).then((c) => c.put(e.request, kopie));
      return r;
    }))
  );
});
