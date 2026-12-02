// The page's keys (keyboard and mouse first-class: doc/spec/2-page/typed-text-and-keys.md). One pure function
// from a key event and the page's state to an action, so that the browser suite can check the map without the page.
// A key typed into a text box, a field, a select, or an input method's composition (dead keys, IME) is not the page's.

export const TOOL_KEYS = { p: 'pen', e: 'eraser', l: 'lasso', m: 'marquee', t: 'text', s: 'space',
  r: 'box', a: 'arrow', o: 'ellipse', i: 'line' };   // m as Photoshop's marquee; r a o as tldraw's; l is the lasso
const PAN = 80;                    // screen px per arrow key

/** What `?` shows: every key of the page, by what it is for. Kept beside keyAction so the two agree. */
export const KEYMAP = [
  ['Tools', [['p', 'pen'], ['e', 'eraser'], ['l', 'lasso'], ['m', 'rectangular lasso'], ['t', 'text'], ['s', 'insert space'],
    ['r', 'box (Shift: a square)'], ['a', 'arrow (Shift: in steps of 15°)'], ['o', 'circle or ellipse (Shift: a circle)'],
    ['i', 'line (Shift: in steps of 15°)'], ['right drag', 'lasso, whatever the tool']]],
  ['View', [['+  −', 'zoom in, out'], ['0', 'reset the view'], ['f', 'fit all ink'], ['arrows', 'move the view'],
    ['Space + drag', 'move the view'], ['ctrl + wheel', 'zoom at the cursor']]],
  ['Edit', [['ctrl+z', 'undo'], ['ctrl+y, ctrl+shift+z', 'redo'], ['Delete', 'erase the lassoed ink'],
    ['Escape', 'close the bar or a popover; cancel a drag'], ['?', 'this list']]],
];

/** Where typing goes to the element, not to the page. */
export function editable(t) {
  return !!t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA' || !!t.isContentEditable);
}

/** The action for a keydown, or null. `ctx`: { active (a pointer interaction is under way), selection (the lasso's bar
 *  is open on some ink), overlay (a view with keys of its own, the log, is open) }. */
export function keyAction(e, ctx = {}) {
  if (e.isComposing || e.keyCode === 229) return null;
  if (editable(e.target)) return null;
  const k = e.key;
  if ((e.ctrlKey || e.metaKey) && !e.altKey) {       // ctrl+alt is AltGr on Windows: a character, not a shortcut
    const l = k.toLowerCase();
    if (l === 'z') return { act: e.shiftKey ? 'redo' : 'undo' };
    if (l === 'y') return { act: 'redo' };
    return null;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (k === 'Escape') return ctx.overlay ? null : { act: 'escape' };
  if (k === 'Delete' || k === 'Backspace') return ctx.selection ? { act: 'delete' } : null;
  if (Object.hasOwn(TOOL_KEYS, k)) return { act: 'tool', tool: TOOL_KEYS[k] };
  if (k === '+' || k === '=') return { act: 'zoom', factor: 1.25 };
  if (k === '-') return { act: 'zoom', factor: 0.8 };
  if (k === '0') return { act: 'reset' };
  if (k === 'f') return { act: 'fit' };
  if (k === 'ArrowLeft') return { act: 'pan', dx: -PAN, dy: 0 };
  if (k === 'ArrowRight') return { act: 'pan', dx: PAN, dy: 0 };
  if (k === 'ArrowUp') return { act: 'pan', dx: 0, dy: -PAN };
  if (k === 'ArrowDown') return { act: 'pan', dx: 0, dy: PAN };
  if (k === ' ') return ctx.active ? null : { act: 'grab' };
  if (k === '?') return { act: 'keymap' };
  return null;
}
