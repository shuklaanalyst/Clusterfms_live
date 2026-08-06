const CACHE_NAME = 'facility-hub-cache-v3';
const OFFLINE_URL = '/offline.html';

// Assets to pre-cache during installation
const PRECACHE_ASSETS = [
  OFFLINE_URL,
  '/static/css/style.css',
  '/static/js/app.js',
  '/static/icons/favicon.ico',
  '/static/icons/icon-192x192.png',
  '/static/icons/icon-512x512.png',
  '/static/icons/apple-touch-icon.png',
  '/static/icons/icon-maskable-512x512.png',
  
  // External CSS CDN Libraries
  'https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700&family=Inter:wght@300;400;500;600;700&display=swap',
  'https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css',
  'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css',
  'https://cdn.datatables.net/1.13.5/css/dataTables.bootstrap5.min.css',
  'https://cdn.jsdelivr.net/npm/select2@4.1.0-rc.0/dist/css/select2.min.css',
  'https://cdn.jsdelivr.net/npm/select2-bootstrap-5-theme@1.3.0/dist/select2-bootstrap-5-theme.min.css',
  
  // External JS CDN Libraries
  'https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js',
  'https://code.jquery.com/jquery-3.6.0.min.js',
  'https://cdn.datatables.net/1.13.5/js/jquery.dataTables.min.js',
  'https://cdn.datatables.net/1.13.5/js/dataTables.bootstrap5.min.js',
  'https://cdn.jsdelivr.net/npm/select2@4.1.0-rc.0/dist/js/select2.min.js',
  
  // TinyMCE Core Editor & Assets CDN
  'https://cdnjs.cloudflare.com/ajax/libs/tinymce/6.8.2/tinymce.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/tinymce/6.8.2/themes/silver/theme.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/tinymce/6.8.2/skins/ui/oxide/skin.min.css',
  'https://cdnjs.cloudflare.com/ajax/libs/tinymce/6.8.2/skins/content/default/content.min.css',
  'https://cdnjs.cloudflare.com/ajax/libs/tinymce/6.8.2/icons/default/icons.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/tinymce/6.8.2/models/dom/model.min.js',
  
  // FontAwesome Webfonts
  'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/webfonts/fa-solid-900.woff2',
  'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/webfonts/fa-regular-400.woff2',
  'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/webfonts/fa-brands-400.woff2'
];

// Third-party CDN domains that we want to cache dynamically
const CACHED_CDN_ORIGINS = [
  'fonts.googleapis.com',
  'fonts.gstatic.com',
  'cdn.jsdelivr.net',
  'cdnjs.cloudflare.com',
  'code.jquery.com',
  'cdn.datatables.net'
];

// Install Event: Pre-cache basic layout shell and offline fallback page
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => {
        console.log('[Service Worker] Pre-caching offline page and static assets');
        return cache.addAll(PRECACHE_ASSETS);
      })
  );
});

// Activate Event: Clean up outdated caches and claim clients
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((cacheNames) => {
      return Promise.all(
        cacheNames.map((cacheName) => {
          if (cacheName !== CACHE_NAME) {
            console.log('[Service Worker] Deleting old cache:', cacheName);
            return caches.delete(cacheName);
          }
        })
      );
    }).then(() => self.clients.claim()) // Claim all active clients immediately
  );
});

// Fetch Event Handler
self.addEventListener('fetch', (event) => {
  const request = event.request;
  const url = new URL(request.url);

  // 1. Skip non-GET requests (e.g. POST form submissions, API operations)
  if (request.method !== 'GET') {
    return;
  }

  // 2. Skip browser extensions (e.g. chrome-extension://)
  if (!url.protocol.startsWith('http')) {
    return;
  }

  // 3. API Requests - Let the browser handle them directly (no SW interception)
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/excel/')) {
    return;
  }

  // 4. HTML Navigation Requests - Network-First, fallback to offline.html
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          // If response is valid, return it. Note: we don't cache authenticated HTML
          // to prevent session leakage and outdated CSRF tokens.
          return response;
        })
        .catch(() => {
          // If network fails, serve the pre-cached offline page
          console.log('[Service Worker] Navigation failed, serving offline page');
          return caches.match(OFFLINE_URL);
        })
    );
    return;
  }

  // 5. Static Assets (Local CSS, JS, Images, Icons)
  const isLocalStatic = url.origin === self.location.origin && 
                        (url.pathname.startsWith('/static/') || url.pathname === '/favicon.ico');

  // 6. External CDN Assets
  const isCdnAsset = CACHED_CDN_ORIGINS.some(origin => url.hostname.includes(origin));

  if (isLocalStatic || isCdnAsset) {
    event.respondWith(
      caches.match(request).then((cachedResponse) => {
        if (cachedResponse) {
          // Return cached response, and update in background if it's a local static file (StaleWhileRevalidate)
          if (isLocalStatic && !url.pathname.includes('/icons/')) {
            fetch(request).then((networkResponse) => {
              if (networkResponse.status === 200) {
                caches.open(CACHE_NAME).then((cache) => cache.put(request, networkResponse));
              }
            }).catch(() => {/* Ignore network errors during background update */});
          }
          return cachedResponse;
        }

        // Cache-First (fetch and cache if not in cache)
        return fetch(request).then((networkResponse) => {
          // Check for valid response status (standard or opaque response for cross-origin assets)
          const isValidResponse = networkResponse.status === 200 || 
                                  (networkResponse.type === 'opaque' && isCdnAsset);
          
          if (isValidResponse) {
            const responseToCache = networkResponse.clone();
            caches.open(CACHE_NAME).then((cache) => {
              cache.put(request, responseToCache);
            });
          }
          return networkResponse;
        }).catch((err) => {
          console.log('[Service Worker] Fetch failed for static asset:', url.href, err);
          return caches.match(request); // Fallback to cache if available
        });
      })
    );
    return;
  }

  // 7. Default strategy: Let the browser handle anything else directly
  // By not calling event.respondWith(), the browser handles the request over the network.
});

// Update service worker channel to handle manual updates from the UI
self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

/*
  =============================================================================
  PROVISION FOR FUTURE CAPABILITIES (Push Notifications / Sync - currently stubbed)
  =============================================================================
*/

self.addEventListener('sync', (event) => {
  if (event.tag === 'sync-bookings') {
    console.log('[Service Worker] Background sync triggered for bookings (stubbed)');
  }
});

self.addEventListener('push', (event) => {
  if (event.data) {
    const data = event.data.json();
    const options = {
      body: data.body,
      icon: '/static/icons/icon-192x192.png',
      badge: '/static/icons/favicon.ico',
      vibrate: [100, 50, 100],
      data: { url: data.url }
    };
    event.waitUntil(
      self.registration.showNotification(data.title || 'Cluster FMS Alert', options)
    );
  }
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  if (event.notification.data && event.notification.data.url) {
    event.waitUntil(
      clients.openWindow(event.notification.data.url)
    );
  }
});
