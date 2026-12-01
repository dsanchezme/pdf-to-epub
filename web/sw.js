// Offline support: every file of the app (including the Python runtime) is cached on first visit.
// The Piper engine and voices are large, so the app stores them in their own cache ("piper-files")
// only when the reader chooses a Piper voice; that cache survives app updates.
// build.py fills in VERSION and ASSETS.
const VERSION = "__VERSION__";
const ASSETS = __ASSETS__;
const CACHE = "reader-" + VERSION;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("reader-") && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

// GitHub Pages can't send these headers, so the service worker adds them. They make the page
// "cross-origin isolated", which lets the speech engine use several processor cores.
// Every file the app loads comes from this site, so nothing else is affected.
function isolated(response) {
  if (!response || response.status === 0 || response.type === "opaque") return response;
  const headers = new Headers(response.headers);
  headers.set("Cross-Origin-Opener-Policy", "same-origin");
  headers.set("Cross-Origin-Embedder-Policy", "require-corp");
  headers.set("Cross-Origin-Resource-Policy", "same-origin");
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers });
}

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  if (new URL(event.request.url).origin !== self.location.origin) return;
  event.respondWith(
    caches.match(event.request, { ignoreSearch: true })
      .then((hit) => hit || fetch(event.request))
      .then(isolated),
  );
});
