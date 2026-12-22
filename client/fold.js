// A fold: a line that opens in place to what only shows (a prompt, a program and its output, Lean, a certificate, a
// list of steps). It is never a button: a button puts something in action. Whether a fold is open is kept by its key
// in a set that outlives the margin's re-render, which every event of the page makes. A lazy fold builds its body when it
// first opens, so that it costs nothing closed (a tree may have hundreds of nodes, a prompt is fetched only when read).

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/** A fold kit over `state`, a Set of keys whose fold is not in its default state. `fold(key, head, body, opts)` returns
 *  the fold: `head` an array of nodes for its line, `body(box)` fills the opened body, `opts.open` the default
 *  (folded unless said), `opts.cls` a class for the fold ("list" for a list of parts, "record" for the record),
 *  `opts.lazy` to build the body only when it opens. */
export function folds(state = new Set()) {
  const isOpen = (key, def) => (state.has(key) ? !def : def);
  function fold(key, head, body, opts = {}) {
    const def = !!opts.open;
    const box = el('div', `fold${opts.cls ? ` ${opts.cls}` : ''}`);
    box.dataset.fold = key;
    const h = el('div', 'fold-head');
    const tw = el('span', 'tw');
    h.append(tw, ...head);
    const b = el('div', 'fold-body');
    let built = false;
    if (!opts.lazy) { built = true; body(b); }
    const show = (open) => {
      box.classList.toggle('open', open);
      tw.textContent = open ? '▾ ' : '▸ ';
      if (open && !built) { built = true; body(b); }
      b.hidden = !open;
    };
    h.addEventListener('click', (e) => {
      if (e.target.closest('a[href]') || e.target.closest('button')) return;     // a link or a button in the line acts alone
      e.stopPropagation();
      const open = !box.classList.contains('open');
      if (open !== def) state.add(key); else state.delete(key);
      show(open);
    });
    box.append(h, b);
    show(isOpen(key, def));
    return box;
  }
  fold.state = state;
  return fold;
}

/** The text of a recorded event, fetched once when its fold opens and kept for the next render: a prompt, a program.
 *  `cache` maps the id to the text, or to the fetch on its way, so that a render meanwhile does not fetch again. */
export function fetchedPre(cache, id, fetchEvent, pick, cls = 'lean') {
  let v = cache.get(id);
  if (v === undefined) {
    v = Promise.resolve().then(() => fetchEvent(id)).then(pick).catch(() => '(it could not be fetched from the record)');
    cache.set(id, v);
    v.then((t) => cache.set(id, t));
  }
  const pre = el('pre', cls, typeof v === 'string' ? v : 'fetching…');
  if (typeof v !== 'string') v.then((t) => { pre.textContent = t; });
  return pre;
}
