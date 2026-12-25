// SPDX-License-Identifier: GPL-2.0-only
const CACHE="nitis-v0.1.0";
const FILES=["./","index.html","style.css","app.mjs","nitis.mjs","manifest.webmanifest","icon.svg"];
self.addEventListener("install",event=>event.waitUntil(caches.open(CACHE).then(c=>c.addAll(FILES))));
self.addEventListener("activate",event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith("nitis-")&&k!==CACHE).map(k=>caches.delete(k))))));
self.addEventListener("fetch",event=>{if(event.request.method==="GET"&&event.request.url.startsWith(self.registration.scope))event.respondWith(caches.match(event.request).then(r=>r||fetch(event.request)));});
