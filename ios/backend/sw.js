/* 115CK PWA Service Worker
   只缓存界面外壳（HTML/图标/manifest），离线也能打开界面；
   /api115/ 是动态代理接口，绝不缓存，永远走网络。 */
var CACHE = "115ck-shell-v109";
var SHELL = [
  "./index.html",
  "./manifest.webmanifest",
  "./icon-192.png",
  "./icon-512.png",
  "./apple-touch-icon.png"
];

self.addEventListener("install", function (e) {
  e.waitUntil(
    caches.open(CACHE).then(function (c) { return c.addAll(SHELL); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (k) {
        if (k !== CACHE) return caches.delete(k);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener("fetch", function (e) {
  var url = new URL(e.request.url);
  // 代理接口与非 GET 请求：直接走网络，不缓存
  if (url.pathname.indexOf("/api115/") === 0 || e.request.method !== "GET") {
    return; // 不调用 respondWith，浏览器默认走网络
  }

  // 页面导航始终优先联网。服务器有新版时立即返回新版并更新离线缓存；
  // 断网时才使用旧缓存，避免 iOS/PWA 长期停留在旧版。
  if (e.request.mode === "navigate" || /\/(js|css)\/[^/]+$/.test(url.pathname)) {
    e.respondWith(
      fetch(e.request, { cache: "no-store" }).then(function (res) {
        if (res.ok && url.origin === location.origin) {
          var copy = res.clone();
          e.waitUntil(caches.open(CACHE).then(function (c) {
            return c.put(e.request.mode === "navigate" ? "./index.html" : e.request, copy);
          }));
        }
        return res;
      }).catch(function () {
        return caches.match(e.request.mode === "navigate" ? "./index.html" : e.request);
      })
    );
    return;
  }
  e.respondWith(
    caches.match(e.request).then(function (hit) {
      // 缓存优先；未命中走网络并顺手入缓存
      if (hit) return hit;
      return fetch(e.request).then(function (res) {
        if (res.ok && url.origin === location.origin) {
          var copy = res.clone();
          caches.open(CACHE).then(function (c) { c.put(e.request, copy); });
        }
        return res;
      }).catch(function () {
        // 离线且未缓存时，导航请求回退到缓存的首页
        if (e.request.mode === "navigate") return caches.match("./index.html");
        throw new Error("offline");
      });
    })
  );
});
