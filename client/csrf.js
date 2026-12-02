// Every request that changes something carries this device's CSRF token, when the page came through the door
// (server/door.py): /api/me gives it to the device's own page, and the server refuses such a request over the door
// without it. Imported first by every page, so that it wraps fetch before any call. On this computer's own browser
// /api/me gives none and nothing is added.

const plainFetch = window.fetch.bind(window);
const SAFE = new Set(['GET', 'HEAD', 'OPTIONS']);
let token = null;
const ready = plainFetch('api/me', { credentials: 'same-origin' })
  .then((r) => (r.ok ? r.json() : {}))
  .then((d) => { token = (d && d.csrf) || null; })
  .catch(() => {});

window.fetch = async (input, init = {}) => {
  const method = String(init.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
  if (SAFE.has(method)) return plainFetch(input, init);
  await ready;
  if (!token) return plainFetch(input, init);
  const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined));
  headers.set('X-Stevin-CSRF', token);
  return plainFetch(input, { ...init, headers });
};
