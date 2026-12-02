// The margin's width and whether it is collapsed: a per-browser view setting, like the pen's width, not a
// tool (R-3). So is its side: away from the writing hand, the left for a right hand (the default), the
// right for a left hand, since the hand rests beside and below the pen and must not touch what can be tapped.
// A handle on the margin's edge towards the page is dragged with pen, mouse or finger; a double-tap on it, or the button
// in the margin's header, collapses the margin to a narrow strip that says how many rows are at work. The sheet's
// ResizeObserver refits the canvases when the column changes. The handle sits outside #sheet, so the sheet's palm
// rejection does not see it: a touch on it while the pen is near is the palm and does nothing.

const WIDTH_KEY = 'stevin.marginW';
const COLLAPSED_KEY = 'stevin.marginCollapsed';
const HAND_KEY = 'stevin.hand';
const STRIP_PX = 28;
const MIN_PX = 200;
const MAX_SHARE = 0.6;
const DOUBLE_TAP_MS = 350;

export function initMargin({ main, handle, collapse, expand, count, penNear }) {
  let width = null;                       // px, or null for the stylesheet's default (30%)
  let collapsed = false;
  let hand = 'right';                     // the writing hand: the margin goes on the other side
  let drag = null;
  let lastTap = 0;
  let raf = 0;

  const apply = () => {
    main.classList.toggle('collapsed', collapsed);
    main.classList.toggle('left-handed', hand === 'left');
    const inward = hand === 'left' ? ['›', '‹'] : ['‹', '›'];        // collapse towards the screen's edge, open away from it
    if (collapse) collapse.textContent = inward[0];
    if (expand) expand.textContent = inward[1];
    main.style.setProperty('--margin-w', collapsed ? `${STRIP_PX}px` : (width ? `${width}px` : '30%'));
  };
  const clamp = (px) => Math.max(MIN_PX, Math.min(px, Math.round(main.clientWidth * MAX_SHARE)));
  const remember = () => {
    try {
      if (width) localStorage.setItem(WIDTH_KEY, String(width)); else localStorage.removeItem(WIDTH_KEY);
      localStorage.setItem(COLLAPSED_KEY, collapsed ? '1' : '0');
      localStorage.setItem(HAND_KEY, hand);
    } catch (_) { /* private mode */ }
  };

  function setWidth(px) { width = px ? clamp(px) : null; apply(); remember(); }
  function setCollapsed(on) { collapsed = !!on; apply(); remember(); }
  function setHand(h) { hand = h === 'left' ? 'left' : 'right'; apply(); remember(); }

  // The drag, as the margin's row reorder does it (margin.js startDrag): listeners on the window with capture and a
  // pointerId guard, since the element under the pointer changes as the column moves.
  const move = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const px = clamp(drag.fromLeft ? e.clientX - drag.edge : drag.edge - e.clientX);
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; width = px; apply(); });
  };
  const up = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    window.removeEventListener('pointermove', move, true);
    window.removeEventListener('pointerup', up, true);
    window.removeEventListener('pointercancel', up, true);
    handle.classList.remove('dragging');
    const moved = Math.abs(e.clientX - drag.x0) > 4;
    drag = null;
    if (moved) { remember(); return; }
    const now = Date.now();                // a tap, not a drag: two of them collapse or expand
    if (now - lastTap < DOUBLE_TAP_MS) { lastTap = 0; setCollapsed(!collapsed); } else lastTap = now;
  };
  handle.addEventListener('pointerdown', (e) => {
    if (e.pointerType === 'touch' && penNear && penNear()) return;     // the palm, while the pen writes near the edge
    if (e.button !== 0 && e.pointerType === 'mouse') return;
    e.preventDefault();
    if (collapsed) { setCollapsed(false); return; }
    const r = handle.parentElement.getBoundingClientRect();     // the margin: its outer edge stays, the inner one follows
    drag = { id: e.pointerId, x0: e.clientX, fromLeft: hand === 'right', edge: hand === 'right' ? r.left : r.right };
    handle.classList.add('dragging');
    window.addEventListener('pointermove', move, true);
    window.addEventListener('pointerup', up, true);
    window.addEventListener('pointercancel', up, true);
  });
  if (collapse) collapse.addEventListener('click', () => setCollapsed(true));
  if (expand) expand.addEventListener('click', () => setCollapsed(false));

  try {
    const w = Number(localStorage.getItem(WIDTH_KEY));
    if (w) width = clamp(w);
    collapsed = localStorage.getItem(COLLAPSED_KEY) === '1';
    hand = localStorage.getItem(HAND_KEY) === 'left' ? 'left' : 'right';
  } catch (_) { /* defaults */ }
  apply();

  return {
    setWidth, setCollapsed, setHand,
    get collapsed() { return collapsed; },
    get hand() { return hand; },
    get width() { return width; },
    /** The strip's count: rows with an agent at work, so a collapsed margin still says that something is happening. */
    setCount(n) { if (count) { count.textContent = n ? String(n) : ''; count.title = n ? `${n} row${n === 1 ? '' : 's'} at work` : 'nothing at work'; } },
  };
}
