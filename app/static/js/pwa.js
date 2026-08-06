/**
 * Facility Hub — Progressive Web App Client Controller
 * Handles Service Worker registration, updates, and custom install prompts (Android/iOS).
 */

// 1. Service Worker Registration
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js', { scope: '/' })
      .then((registration) => {
        console.log('[PWA] Service Worker registered successfully with scope:', registration.scope);
        
        // 1. Check if there is already a waiting worker (e.g., from previous tab/session)
        if (registration.waiting) {
          console.log('[PWA] Waiting Service Worker detected on load.');
          showUpdateBanner(registration.waiting);
        }
        
        // 2. Check if a worker is currently installing
        if (registration.installing) {
          trackInstalling(registration.installing);
        }
        
        // 3. Listen for new updates
        registration.addEventListener('updatefound', () => {
          if (registration.installing) {
            trackInstalling(registration.installing);
          }
        });

        function trackInstalling(worker) {
          worker.addEventListener('statechange', () => {
            if (worker.state === 'installed') {
              if (navigator.serviceWorker.controller) {
                console.log('[PWA] New version detected! Prompting user to update...');
                showUpdateBanner(worker);
              } else {
                console.log('[PWA] Content cached for offline use.');
              }
            }
          });
        }

        // 4. Force check for updates on load and page focus
        registration.update().catch(err => console.log('[PWA] Update check failed:', err));
        
        document.addEventListener('visibilitychange', () => {
          if (document.visibilityState === 'visible') {
            registration.update().catch(err => console.log('[PWA] Update check on focus failed:', err));
          }
        });
        
        window.addEventListener('online', () => {
          registration.update().catch(err => console.log('[PWA] Update check on online failed:', err));
        });
      })
      .catch((error) => {
        console.error('[PWA] Service Worker registration failed:', error);
      });
  });
}

// Reload the page when the active Service Worker changes
let isRefreshing = false;
navigator.serviceWorker.addEventListener('controllerchange', () => {
  if (!isRefreshing) {
    isRefreshing = true;
    window.location.reload();
  }
});

// 2. Update Banner UI
function showUpdateBanner(worker) {
  // Check if banner already exists
  if (document.getElementById('pwa-update-banner')) return;

  const banner = document.createElement('div');
  banner.id = 'pwa-update-banner';
  banner.style.position = 'fixed';
  banner.style.bottom = '24px';
  banner.style.right = '24px';
  banner.style.background = '#1e293b';
  banner.style.border = '1px solid rgba(2, 132, 199, 0.4)';
  banner.style.boxShadow = '0 10px 25px -5px rgba(0, 0, 0, 0.5), 0 8px 10px -6px rgba(0, 0, 0, 0.5)';
  banner.style.borderRadius = '16px';
  banner.style.padding = '16px 20px';
  banner.style.color = '#f8fafc';
  banner.style.fontFamily = "'Outfit', sans-serif";
  banner.style.zIndex = '99999';
  banner.style.display = 'flex';
  banner.style.alignItems = 'center';
  banner.style.gap = '16px';
  banner.style.maxWidth = '380px';
  banner.style.width = 'calc(100% - 48px)';
  banner.style.animation = 'slideUpFadeIn 0.5s cubic-bezier(0.16, 1, 0.3, 1) forwards';

  banner.innerHTML = `
    <div style="flex-grow: 1;">
      <div style="font-weight: 600; font-size: 15px; margin-bottom: 4px;">Update Available</div>
      <div style="font-size: 13px; color: #94a3b8;">A new version of Cluster FMS is ready.</div>
    </div>
    <button id="pwa-update-accept-btn" style="
      background: #0284c7;
      color: white;
      border: none;
      border-radius: 8px;
      padding: 8px 14px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: background 0.2s;
    ">Reload</button>
  `;

  document.body.appendChild(banner);

  // Inject keyframe style for banner animation
  const style = document.createElement('style');
  style.innerHTML = `
    @keyframes slideUpFadeIn {
      from { opacity: 0; transform: translateY(20px); }
      to { opacity: 1; transform: translateY(0); }
    }
  `;
  document.head.appendChild(style);

  document.getElementById('pwa-update-accept-btn').addEventListener('click', () => {
    worker.postMessage({ type: 'SKIP_WAITING' });
    banner.remove();
  });
}

// 3. Install App Prompt Handling (Android & Desktop)
let deferredPrompt;

function getInstallBtns() {
  return [
    document.getElementById('pwa-install-btn'),
    document.getElementById('pwa-header-install-btn')
  ].filter(Boolean);
}

window.addEventListener('beforeinstallprompt', (e) => {
  // Prevent the default browser prompt
  e.preventDefault();
  // Stash the event so it can be triggered later
  deferredPrompt = e;
  
  // Show the custom install buttons if present
  const btns = getInstallBtns();
  btns.forEach(btn => {
    btn.classList.remove('d-none');
    if (btn.classList.contains('theme-toggle-btn')) {
      btn.style.setProperty('display', 'flex', 'important');
    } else {
      btn.style.display = 'inline-flex';
    }
  });
  console.log('[PWA] Intercepted beforeinstallprompt. Custom buttons shown.');
});

// Setup click handlers after DOM is loaded
document.addEventListener('DOMContentLoaded', () => {
  const btns = getInstallBtns();
  btns.forEach(btn => {
    btn.addEventListener('click', () => {
      if (deferredPrompt) {
        // Trigger the stashed install prompt
        deferredPrompt.prompt();
        
        // Wait for the user response
        deferredPrompt.userChoice.then((choiceResult) => {
          if (choiceResult.outcome === 'accepted') {
            console.log('[PWA] User accepted the installation');
          } else {
            console.log('[PWA] User dismissed the installation');
          }
          deferredPrompt = null;
          getInstallBtns().forEach(b => b.style.display = 'none');
        });
      }
    });
  });
});

// Hide install buttons when app is already installed
window.addEventListener('appinstalled', (evt) => {
  console.log('[PWA] Cluster FMS was successfully installed as a standalone app.');
  getInstallBtns().forEach(b => b.style.display = 'none');
});

// 4. iOS Install Helper Tooltip
function isIOS() {
  return /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
}

function isInStandaloneMode() {
  return window.matchMedia('(display-mode: standalone)').matches || navigator.standalone;
}

document.addEventListener('DOMContentLoaded', () => {
  // If user is on iOS and hasn't added the app to home screen yet
  if (isIOS() && !isInStandaloneMode()) {
    const iosTooltip = document.getElementById('pwa-ios-tooltip');
    if (iosTooltip) {
      iosTooltip.classList.remove('d-none');
      iosTooltip.style.display = 'block';
    }
    console.log('[PWA] iOS detected. Manual installation helper tooltip shown.');
  }
});
