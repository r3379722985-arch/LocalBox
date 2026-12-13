const CACHE_NAME = 'localbox-v8.1';
const ASSETS = ['./', './index.html', './app.css', './app.js', './worker.js', './manifest.json', './icon.svg', './icon-192.png', './icon-512.png'];
const OPTIONAL_VENDORS = ['./vendor/pdf-lib.min.js', './vendor/jsQR.js', './vendor/pdf.min.js', './vendor/pdf.worker.min.js'];
const BRIEFS_CACHE_KEY = new URL('./data/briefs.json', self.location.href).href;

async function syncOptionalVendors(cache) {
  await Promise.all(
    OPTIONAL_VENDORS.map(async (v) => {
      try {
        const hit = await cache.match(v);
        if (hit) return;
        const res = await fetch(v, { cache: 'no-cache' });
        const ct = (res && res.headers.get('content-type') || '').toLowerCase();
        if (res && res.ok && !ct.includes('text/html')) await cache.put(v, res.clone());
      } catch {}
    })
  );
}

self.addEventListener('install', (e) => {
  e.waitUntil(
    caches.open(CACHE_NAME).then(async (c) => {
      await c.addAll(ASSETS);
      await syncOptionalVendors(c);
    })
  );
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

// 支持页面在检测到新下载 vendor 后通知 SW 增量缓存，解决“先装 PWA 后下 vendor”断网失效问题
self.addEventListener('message', (e) => {
  if (e.data && e.data.type === 'CACHE_VENDORS') {
    e.waitUntil(caches.open(CACHE_NAME).then((c) => syncOptionalVendors(c)));
  }
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin || url.pathname.includes('/api/')) return;

  if (url.pathname.endsWith('/data/briefs.json') || url.pathname.endsWith('briefs.json')) {
    e.respondWith(
      (async () => {
        try {
          const res = await fetch(e.request);
          if (res && res.ok) {
            const cache = await caches.open(CACHE_NAME);
            await cache.put(BRIEFS_CACHE_KEY, res.clone());
          }
          return res;
        } catch {
          const cached = await caches.match(BRIEFS_CACHE_KEY);
          return cached || new Response('{"items":[],"total":0,"db_total":0,"sources":[]}', {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
          });
        }
      })()
    );
    return;
  }

  // 离线 vendor 资源：缓存优先，首次命中后写入缓存供后续完全断网使用
  if (url.pathname.includes('/vendor/')) {
    e.respondWith(
      (async () => {
        const cached = await caches.match(e.request);
        if (cached) return cached;
        try {
          const res = await fetch(e.request);
          const ct = (res && res.headers.get('content-type') || '').toLowerCase();
          if (res && res.ok && !ct.includes('text/html')) {
            const cache = await caches.open(CACHE_NAME);
            await cache.put(e.request, res.clone());
          }
          return res;
        } catch {
          return new Response('', { status: 404 });
        }
      })()
    );
    return;
  }

  // 核心页面与脚本/样式采用网络优先 + 离线回退，确保版本更新即刻生效
  const isCore = e.request.mode === 'navigate'
    || url.pathname.endsWith('/')
    || url.pathname.endsWith('.html')
    || url.pathname.endsWith('/app.js')
    || url.pathname.endsWith('/worker.js')
    || url.pathname.endsWith('/app.css');
  if (isCore) {
    e.respondWith(
      (async () => {
        try {
          const res = await fetch(e.request);
          if (res && res.ok) {
            const cache = await caches.open(CACHE_NAME);
            await cache.put(e.request, res.clone());
          }
          return res;
        } catch {
          return (await caches.match(e.request)) || (await caches.match('./index.html'));
        }
      })()
    );
    return;
  }

  e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request).catch(() => new Response('', { status: 503 }))));
});
