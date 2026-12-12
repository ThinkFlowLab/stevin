// What the page's drivers share (client/probe/drive-*.js, run by ?drive=<name> and tests/test_page_browser.py): input
// events dispatched on the page as the mouse, the pen and the keyboard send them, waits on the page's state, and the
// report, which is the page's title as JSON {check: null | "why it failed", ...}.

// A synthetic pointer is no active pointer to the browser, so capturing it throws; the page's handlers must still run.
for (const name of ['setPointerCapture', 'releasePointerCapture']) {
  const f = Element.prototype[name];
  Element.prototype[name] = function (id) { try { f.call(this, id); } catch (_) { /* a synthetic pointer */ } };
}

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** The subprotocol by which a probe's socket poses as the page's driver (server/origin.py): the test hands the app's
 *  drivers' token in the page's address as `driverToken`; a browser cannot set a header on a socket. */
export const driverProtocols = () => {
  const t = new URLSearchParams(location.search).get('driverToken');
  return t ? [`stevin-driver.${t}`] : [];
};

/** Poll until `cond()` holds. Each poll fetches /probe/ping: headless Chrome's virtual time (--virtual-time-budget) does
 *  not wait for a WebSocket, so without a fetch to hold it the budget runs out before the server's ack arrives; while a
 *  fetch is pending virtual time stands still and real time passes. The server holds each ping POLL_MS before it
 *  answers, as long as the sleep after it advances virtual time: a poll then lasts as long in real time as in virtual
 *  time, so `ms` and the test's budget mean the same on a slow machine as on a fast one. Without the hold a poll took
 *  only the ping's round trip in real time, about a millisecond, and a slow server's ack spent the budget 25 times
 *  faster than it waited. */
const POLL_MS = 25;
export async function waitFor(cond, what, ms = 4000) {
  const t0 = performance.now();
  while (performance.now() - t0 < ms) {
    if (cond()) return;
    try { await fetch(`/probe/ping?hold=${POLL_MS}&${Math.random()}`, { cache: 'no-store' }); } catch (_) { /* the server is gone */ }
    await sleep(POLL_MS);
  }
  throw new Error(`timed out waiting for ${what}`);
}

/** Let `ms` of real time pass (each poll a fetch, as in waitFor): for the page's own timers, such as the double tap's. */
export async function pause(ms) {
  await waitFor(() => false, 'a pause', ms).catch(() => {});
}

const BUTTONS = { 0: 1, 1: 4, 2: 2, 5: 32 };

/** A press, moves through `path` (page-relative screen points of #paper) and a release, as one pointer; `mods` such as
 *  `{shiftKey: true}` are held throughout. */
export async function drag(path, { pointerType = 'mouse', button = 0, pointerId = pointerType === 'mouse' ? 1 : 2, target, mods = {} } = {}) {
  const el = target || document.getElementById('sheet');
  const r = document.getElementById('paper').getBoundingClientRect();
  const at = ([x, y]) => ({ clientX: r.left + x, clientY: r.top + y });
  const base = { bubbles: true, cancelable: true, composed: true, pointerId, pointerType, isPrimary: true, pressure: 0.5, ...mods };
  el.dispatchEvent(new PointerEvent('pointerdown', { ...base, ...at(path[0]), button, buttons: BUTTONS[button] }));
  for (const p of path.slice(1)) { el.dispatchEvent(new PointerEvent('pointermove', { ...base, ...at(p), button: -1, buttons: BUTTONS[button] })); await sleep(4); }
  el.dispatchEvent(new PointerEvent('pointerup', { ...base, ...at(path[path.length - 1]), button, buttons: 0 }));
  await sleep(10);
}

/** A hover (no button) at a page-relative point. */
export function hover([x, y], { pointerType = 'mouse' } = {}) {
  const r = document.getElementById('paper').getBoundingClientRect();
  document.getElementById('sheet').dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerId: 1, pointerType,
    clientX: r.left + x, clientY: r.top + y, button: -1, buttons: 0 }));
}

/** Points along a straight line, and around a rectangle (a lasso). */
export function line(a, b, n = 12) { return Array.from({ length: n + 1 }, (_, i) => [a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n]); }
export function loop(x0, y0, x1, y1) { return [...line([x0, y0], [x1, y0]), ...line([x1, y0], [x1, y1]), ...line([x1, y1], [x0, y1]), ...line([x0, y1], [x0, y0])]; }

/** A key pressed and released on `target` (the focused element by default). */
export function key(k, mods = {}, target = document.activeElement || document.body) {
  const init = { key: k, bubbles: true, cancelable: true, ...mods };
  target.dispatchEvent(new KeyboardEvent('keydown', init));
  target.dispatchEvent(new KeyboardEvent('keyup', init));
}

/** The page's state as the server's fold has it. */
export async function serverState() {
  const q = new URLSearchParams(location.search);
  return (await fetch(`/api/pages/${q.get('board')}/${q.get('page')}`)).json();
}

/** Run the checks in order; a check that throws is reported and the next one runs. */
export async function run(checks) {
  const out = {};
  for (const [name, f] of checks) {
    try { await f(); out[name] = null; } catch (e) { out[name] = String(e && e.message || e); }
  }
  document.title = JSON.stringify(out);
}

/** A bar shown under the toolbar (hold, view, pending) takes its own line's height and the page sits right under it,
 *  down to the window's foot or the status strip (the bar took the page's grid row and pushed it down). */
export function barKeepsThePage(bar) {
  const b = bar.getBoundingClientRect(), m = document.querySelector('main').getBoundingClientRect();
  const strip = document.getElementById('status'), foot = strip && !strip.hidden ? strip.getBoundingClientRect().top : innerHeight;
  if (b.height > 80) throw new Error(`#${bar.id} is ${Math.round(b.height)} px tall`);
  if (Math.abs(m.top - b.bottom) > 1) throw new Error(`the page starts at ${Math.round(m.top)} px, the bar ends at ${Math.round(b.bottom)} px`);
  if (Math.abs(m.bottom - foot) > 1) throw new Error(`the page ends at ${Math.round(m.bottom)} px, not at ${Math.round(foot)} px`);
}

export const eq = (a, b, msg) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${msg}: ${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
