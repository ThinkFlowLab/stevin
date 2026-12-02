// Lean's input method (doc/spec/2-page/typed-text-and-keys.md): a backslash starts an abbreviation that
// becomes its character as in Lean's editors, `\forall` ∀, `\N` ℕ, `\in` ∈, `\_1` ₁, `\^-1` ⁻¹. The table is vscode-lean4's
// abbreviations.json (client/vendor/lean-abbreviations.json, Apache-2.0, scripts/vendor-lean-abbrevs.py), used as it
// stands: `\int` is ℤ and ∫ is `\integral`, `\sub` is ⊆, `\sup` is ⊔. An abbreviation is replaced
// - at once, when it is a key and no longer key begins with it (`\forall`, `\N`);
// - when a character follows that continues no key: the abbreviation so far is replaced, the character kept;
// - on a space (kept), a Tab (consumed), Enter or the box's commit.
// An abbreviation that is no key but begins one becomes the shortest such key (`\alp` α); one that begins none stays as
// typed. Inside `$…$` nothing is expanded, so LaTeX can be typed in full; pasted text is kept as it is.
// The core is pure (state in, state out) so the browser suite checks it; `attach` drives it from a textarea. The text
// tool's box uses it, and the Chair's panel will.

/** The table, with the lookups the method needs. */
export function createTable(json) {
  const keys = Object.keys(json).sort();
  const firstAtOrAfter = (p) => {                 // binary search in the sorted keys
    let lo = 0, hi = keys.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (keys[mid] < p) lo = mid + 1; else hi = mid; }
    return lo;
  };
  const withPrefix = (p) => {
    const out = [];
    for (let i = firstAtOrAfter(p); i < keys.length && keys[i].startsWith(p); i++) out.push(keys[i]);
    return out;
  };
  return {
    size: keys.length,
    get: (k) => (Object.hasOwn(json, k) ? json[k] : undefined),
    begins: (p) => { const i = firstAtOrAfter(p); return i < keys.length && keys[i].startsWith(p); },
    /** A key that nothing longer begins with: replaced as soon as it is typed. */
    complete: (p) => Object.hasOwn(json, p) && withPrefix(p).length === 1,
    /** What an abbreviation becomes when it ends: its own value, else the shortest key it begins, else nothing. */
    resolve: (p) => {
      if (!p) return undefined;
      if (Object.hasOwn(json, p)) return json[p];
      const ks = withPrefix(p);
      if (!ks.length) return undefined;
      ks.sort((a, b) => a.length - b.length || (a < b ? -1 : 1));
      return json[ks[0]];
    },
  };
}

/** Whether a position of `value` lies inside `$…$` on its line: an odd number of unescaped dollars before it. */
export function inMath(value, pos) {
  const from = value.lastIndexOf('\n', pos - 1) + 1;
  let n = 0;
  for (let i = from; i < pos; i++) if (value[i] === '$' && value[i - 1] !== '\\') n++;
  return n % 2 === 1;
}

// A state is { value, caret, start }: the text, the caret, and where the open abbreviation's backslash stands (-1: none).

/** The abbreviation from `start` to `end` replaced by what it resolves to; a value with $CURSOR puts the caret there. */
function replace(t, s, end, keep = '') {
  const abbr = s.value.slice(s.start + 1, end);
  const v = t.resolve(abbr);
  if (v === undefined) return { value: s.value, caret: s.caret, start: -1 };
  const at = v.indexOf('$CURSOR');
  const text = v.replace('$CURSOR', '');
  const value = s.value.slice(0, s.start) + text + keep + s.value.slice(end + keep.length);
  const caret = at >= 0 ? s.start + at : s.start + text.length + keep.length;
  return { value, caret, start: -1 };
}

/** After `data` was inserted just before the caret (the browser has already put it in `value`). */
export function afterInsert(t, s, data, inputType = 'insertText') {
  if (inputType !== 'insertText' || !data) return { ...s, start: -1 };          // a paste, a drop, a composition: kept
  if (data.length !== 1) return { ...s, start: -1 };
  const pos = s.caret - 1;                                                      // where `data` stands
  if (s.start < 0) {
    if (data === '\\' && !inMath(s.value, pos)) return { ...s, start: pos };
    return s;
  }
  if (pos <= s.start) return { ...s, start: -1 };
  const abbr = s.value.slice(s.start + 1, pos);
  if (/\s/.test(data)) return replace(t, s, pos, data);                         // a space ends it and stays
  const longer = abbr + data;
  if (t.begins(longer)) return t.complete(longer) ? replace(t, s, s.caret) : s;
  // the character continues no key: what was typed so far is replaced and the character kept; a backslash opens the next
  const r = abbr ? replace(t, s, pos, data) : { ...s, start: -1 };
  if (data === '\\' && !inMath(r.value, r.caret - 1)) return { ...r, start: r.caret - 1 };
  return r;
}

/** The open abbreviation ended where the caret stands (Tab, Enter, the box's commit). */
export function flush(t, s) {
  if (s.start < 0 || s.caret <= s.start) return { ...s, start: -1 };
  return replace(t, s, s.caret);
}

/** Drive a textarea (or an input). Returns { flush() } for whoever commits the box. Edits go through
 *  execCommand('insertText') so that the browser's own undo takes them back. */
export function attach(el, t) {
  let start = -1, busy = false;
  const apply = (n) => {
    if (n.value === el.value) { start = n.start; if (el.selectionStart !== n.caret) el.setSelectionRange(n.caret, n.caret); return; }
    // the smallest edit that turns el.value into n.value
    const a = el.value, b = n.value;
    let p = 0; while (p < a.length && p < b.length && a[p] === b[p]) p++;
    let q = 0; while (q < a.length - p && q < b.length - p && a[a.length - 1 - q] === b[b.length - 1 - q]) q++;
    busy = true;
    el.setSelectionRange(p, a.length - q);
    if (!document.execCommand('insertText', false, b.slice(p, b.length - q))) el.setRangeText(b.slice(p, b.length - q), p, a.length - q, 'end');
    busy = false;
    el.setSelectionRange(n.caret, n.caret);
    start = n.start;
  };
  const state = () => ({ value: el.value, caret: el.selectionStart, start });
  el.addEventListener('input', (e) => {
    if (busy || e.isComposing) return;
    apply(afterInsert(t, state(), e.data, e.inputType));
  });
  el.addEventListener('keydown', (e) => {
    if (e.isComposing || start < 0) return;
    if (e.key === 'Tab') { e.preventDefault(); apply(flush(t, state())); }
    else if (e.key === 'Enter') apply(flush(t, state()));                    // the newline (or the box's commit) follows
    else if (e.key === 'Escape') apply(flush(t, state()));
  }, true);
  // the caret moved away from the abbreviation: it is left as typed
  el.addEventListener('pointerdown', () => { start = -1; });
  return { flush: () => apply(flush(t, state())), get pending() { return start >= 0; } };
}

let tablePromise = null;
/** The vendored table, fetched once per page. */
export function loadTable(url = new URL('./vendor/lean-abbreviations.json', import.meta.url)) {
  if (!tablePromise) tablePromise = fetch(url).then((r) => r.json()).then(createTable);
  return tablePromise;
}
