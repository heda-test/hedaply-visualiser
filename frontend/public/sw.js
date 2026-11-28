// Hedaply AI - self-unregistering service worker (disabled while iterating)
self.addEventListener('install', () => { self.skipWaiting(); });
self.addEventListener('activate', async () => {
  try {
    const keys = await caches.keys();
    await Promise.all(keys.map(k => caches.delete(k)));
    await self.registration.unregister();
    const clients = await self.clients.matchAll({ type: 'window' });
    clients.forEach(c => c.navigate(c.url));
  } catch (e) {}
});
