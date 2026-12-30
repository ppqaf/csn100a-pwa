import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './index.css';

// Register subpath-safe PWA Service Worker with seamless auto-update
if ('serviceWorker' in navigator && import.meta.env.PROD) {
  let reloading = false;
  const hadController = Boolean(navigator.serviceWorker.controller);

  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadController || reloading) return;
    reloading = true;
    window.location.reload();
  });

  window.addEventListener('load', () => {
    let lastUpdateCheck = Date.now();
    navigator.serviceWorker
      .register('./sw.js', { scope: './', updateViaCache: 'none' })
      .then((reg) => {
        // Check immediately on cold start for any newly deployed version
        reg.update().catch(() => {});

        // Re-check when user returns to the iPhone Home Screen PWA
        document.addEventListener('visibilitychange', () => {
          if (document.visibilityState === 'visible' && Date.now() - lastUpdateCheck > 60_000) {
            lastUpdateCheck = Date.now();
            reg.update().catch(() => {});
          }
        });
      })
      .catch(() => {
        // Ignore SW registration error on non-HTTPS local preview
      });
  });
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
