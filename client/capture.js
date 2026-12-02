// What a browser alone knows, for a page's film (server/capture.py): loaded only with `?capture=1`. The pen and the
// pointer (about 30 a second), taps with what they hit, keys, scrolling, the window, and every element with an id that
// opens or closes. Sent in small batches on the page's socket, never logged, never acknowledged, nothing else waits on it.

const STEP_MS = 33;
const FLUSH_MS = 300;

function selector(el) {
  const parts = [];
  for (let e = el; e && e.nodeType === 1 && parts.length < 5; e = e.parentElement) {
    if (e.id) { parts.unshift('#' + e.id); break; }
    const verb = e.dataset && (e.dataset.verb || e.dataset.tool || e.dataset.ref || e.dataset.claim);
    parts.unshift(e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/).join('.') : '')
      + (verb ? `[${verb}]` : ''));
  }
  return parts.join(' > ');
}

export function startCapture(link) {
  let batch = [];
  let lastMove = 0;
  const push = (what, data) => batch.push({ t: Date.now(), what, ...data });
  const at = (e) => ({ x: Math.round(e.clientX * 10) / 10, y: Math.round(e.clientY * 10) / 10, kind: e.pointerType, p: e.pressure });
  const opts = { capture: true, passive: true };
  window.addEventListener('pointermove', (e) => {
    if (e.timeStamp - lastMove < STEP_MS) return;
    lastMove = e.timeStamp;
    push('move', { ...at(e), down: e.buttons !== 0 });
  }, opts);
  window.addEventListener('pointerdown', (e) => push('down', { ...at(e), on: selector(e.target) }), opts);
  window.addEventListener('pointerup', (e) => push('up', { ...at(e), on: selector(e.target) }), opts);
  window.addEventListener('click', (e) => push('click', { x: e.clientX, y: e.clientY, on: selector(e.target), text: (e.target.textContent || '').trim().slice(0, 60) }), opts);
  window.addEventListener('keydown', (e) => push('key', { key: e.key, ctrl: e.ctrlKey, shift: e.shiftKey }), opts);
  window.addEventListener('scroll', (e) => {
    const t = e.target === document ? document.scrollingElement : e.target;
    push('scroll', { on: selector(t), top: t.scrollTop, left: t.scrollLeft });
  }, opts);
  window.addEventListener('wheel', (e) => push('wheel', { dx: e.deltaX, dy: e.deltaY, ctrl: e.ctrlKey }), opts);
  const size = () => push('window', { w: innerWidth, h: innerHeight, dpr: devicePixelRatio, ua: navigator.userAgent });
  window.addEventListener('resize', size, opts);
  size();
  new MutationObserver((list) => {
    for (const m of list) {
      const el = m.target;
      if (el.id) push('open', { on: '#' + el.id, hidden: el.hidden, cls: el.className && String(el.className) });
    }
  }).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['hidden', 'open', 'class'] });
  let strip = '';
  setInterval(() => {
    const now = (document.getElementById('status') || {}).innerText || '';
    if (now !== strip) { strip = now; push('strip', { text: now }); }
  }, 2000);
  setInterval(() => {
    if (!batch.length || link.state !== 'open') return;
    try { link.ws.send(JSON.stringify({ type: 'capture', items: batch })); batch = []; } catch { /* the next tick */ }
  }, FLUSH_MS);
}
