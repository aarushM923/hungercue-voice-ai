// HungerCue service worker. It runs in the background of the browser and sits
// between the app's pages and the network.
//
// Rule: pages are ALWAYS fetched fresh from the server and never stored, because
// they hold someone's private pickups and a phone may be shared. Only the
// public shell (styles, icons, the offline page) is stored, so that with no
// signal the person sees "You're offline, call us" instead of a browser error.
const CACHE = "hungercue-v2";
const SHELL = ["/app/offline", "/app/static/app.css", "/app/static/app.js", "/app/static/icon-192.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  // Delete caches from older versions of this file.
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return; // form posts always go straight to the server
  if (request.mode === "navigate") {
    // A page: try the network; only if that fails, show the stored offline page.
    event.respondWith(fetch(request).catch(() => caches.match("/app/offline")));
    return;
  }
  if (new URL(request.url).pathname.startsWith("/app/static/")) {
    // Styles and icons: use the network, fall back to the stored copy.
    event.respondWith(fetch(request).catch(() => caches.match(request)));
  }
});
