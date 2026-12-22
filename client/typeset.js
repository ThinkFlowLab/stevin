// Typeset objects on the sheet (doc/spec/2-page/typed-text-and-keys.md, R-99): what the text tool writes, and a formula
// copied from a row. MathJax (vendor/mathjax/, loaded on first use) lays the source out as SVG paths, and the paths are
// the record: the `typeset` event carries them, in page px from the object's top left corner, so that no later change
// of MathJax or its font moves an object, and every renderer draws the outline with no engine (server/typeset.py).
//
// The source is what was typed: prose, with formulas between dollars (`$…$`); a line of it is one line on the sheet.
// Prose is set upright in the text face, a formula as TeX sets it. A formula that does not parse is set as prose, its
// dollars kept, so that what was typed is what is seen; a character the font cannot draw is drawn as a box.

import { PROOFWIKI, PACKAGES } from './math.js';

export const ENGINE = 'mathjax-4.1.3-newcm';     // the layout's maker, kept in the event
export const CAP = 0.683;                        // NewCM's capital height, in em: `size` is a capital's height in page px
const LINE = 1.5;                                // the least distance between base lines, in em
const GAP = 0.25;                                // between one line's lowest point and the next one's highest, in em
const TIMEOUT_MS = 8000;                         // a line MathJax does not finish (a font file that is not there) is set as boxes
const BASE = new URL('./vendor/mathjax/', import.meta.url).href;

/** The macros the margin's KaTeX knows (client/math.js), in MathJax's form, so that a formula copied from a row sets
 *  on the sheet as it does there: `{name: body}`, or `{name: [body, arguments]}` for one that takes arguments. */
export function macrosOf(katexMacros) {
  const out = {};
  for (const [k, v] of Object.entries(katexMacros)) {
    const n = Math.max(0, ...[...v.matchAll(/#(\d)/g)].map(m => +m[1]));
    out[k.replace(/^\\/, '')] = n ? [v, n] : v;
  }
  return out;
}

let ready = null;

/** MathJax, loaded once: the SVG output with every glyph a path, nothing fetched from outside (fontPath is ours), and
 *  none of its accessibility or menu parts, which would load a speech worker and hold every layout until it answers. */
export function loadEngine() {
  if (ready) return ready;
  window.MathJax = {
    loader: { load: [] },
    startup: { typeset: false },
    tex: { packages: { '[-]': ['require', 'html', 'noundefined', 'noerrors'], '[+]': ['textmacros'] }, macros: macrosOf({ ...PROOFWIKI, ...PACKAGES }),
      formatError: (_jax, err) => { throw err; } },
    output: { font: 'mathjax-newcm', fontPath: `${BASE}newcm`, fontCache: 'none', linebreaks: { inline: false } },
    options: { enableMenu: false, enableEnrichment: false, enableSpeech: false, enableBraille: false, enableExplorer: false,
      enableComplexity: false, enableAssistiveMml: false,
      menuOptions: { settings: { enrich: false, speech: false, braille: false, collapsible: false, assistiveMml: false } } },
  };
  ready = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = `${BASE}tex-svg.js`;
    s.onload = () => window.MathJax.startup.promise.then(resolve, reject);
    s.onerror = () => reject(new Error('the typesetter (vendor/mathjax) could not be loaded'));
    document.head.append(s);
  });
  ready.catch(() => { ready = null; });         // tried again at the next use
  return ready;
}

const TEXT_ESC = { '\\': '$\\backslash$', '{': '\\{', '}': '\\}', '$': '\\$', '#': '\\#', '%': '\\%', '&': '\\&', '_': '\\_',
  '^': '\\^{}', '~': '\\~{}' };
const textOf = (s) => (s ? `\\text{${s.replace(/[\\{}$#%&_^~]/g, (c) => TEXT_ESC[c])}}` : '');

/** The pieces of one line: prose, and formulas between single dollars (`\$` is a dollar of the prose). */
export function pieces(line) {
  const out = [];
  let i = 0, prose = '';
  while (i < line.length) {
    const c = line[i];
    if (c === '\\' && line[i + 1] === '$') { prose += '$'; i += 2; continue; }
    if (c === '$') {
      const j = line.indexOf('$', i + 1);
      if (j > i + 1) { if (prose) out.push({ prose }); prose = ''; out.push({ math: line.slice(i + 1, j) }); i = j + 1; continue; }
    }
    prose += c; i += 1;
  }
  if (prose) out.push({ prose });
  return out;
}

/** One line as TeX: prose in \text{}, formulas as they are; `literal` sets the formulas as prose too, dollars and all. */
export function texOf(line, literal = false) {
  return pieces(line).map(p => (p.prose != null ? textOf(p.prose) : literal ? textOf(`$${p.math}$`) : `{${p.math}}`)).join('');
}

/** Whether a formula sets: the copy is offered only for one that does (client/margin.js). */
export async function sets(latex) {
  await loadEngine();
  try { await withTimeout(window.MathJax.tex2svgPromise(`{${latex}}`, { display: false })); return true; } catch (_) { return false; }
}

function withTimeout(p) {
  return Promise.race([p, new Promise((_, reject) => setTimeout(() => reject(new Error('the layout did not finish')), TIMEOUT_MS))]);
}

const SETS = new Map();             // a character: whether the font draws it (a dynamic font file not vendored does not)

/** The line with every character the font cannot draw replaced by a box (□), as R-99 draws a missing glyph. */
async function boxed(line) {
  let out = '';
  for (const ch of line) {
    if (ch.charCodeAt(0) < 0x80) { out += ch; continue; }
    if (!SETS.has(ch)) {
      try { await withTimeout(window.MathJax.tex2svgPromise(textOf(ch), { display: false })); SETS.set(ch, true); } catch (_) { SETS.set(ch, false); }
    }
    out += SETS.get(ch) ? ch : '□';
  }
  return out;
}

const round = (v) => Math.round(v * 1000) / 1000;

/** The outline of `source` at `size` (a capital's height, page px): {w, h, base, paths: [[d, a, b, c, d, e, f], …]}, `base`
 *  the first line's base line below the top, each path in
 *  MathJax's glyph units with the matrix that puts it in page px from the object's top left corner. A rule is a path
 *  like a glyph; a character the font lacks is drawn as a box, its source kept. */
export async function layout(source, size) {
  await loadEngine();
  const em = size / CAP, k = em / 1000;
  const host = document.createElement('div');
  host.style.cssText = 'position:absolute;left:-100000px;top:0;visibility:hidden;font-size:16px';
  document.body.append(host);
  const paths = [];
  let w = 0, base = null, first = null, lastDepth = 0;
  try {
    for (const line of source.split('\n')) {
      if (!line.trim()) { if (base != null) base += LINE * em; continue; }
      let node = null;
      for (const tex of [() => texOf(line), () => texOf(line, true), async () => texOf(await boxed(line), true)]) {
        try { node = await withTimeout(window.MathJax.tex2svgPromise(await tex(), { display: false })); break; } catch (_) { /* the next way */ }
      }
      const svg = node && node.querySelector('svg');
      if (!svg) continue;
      host.replaceChildren(node);
      const vb = svg.viewBox.baseVal;                    // x, y (the line's top, negative above the base line), width, height
      const above = -vb.y * k, below = (vb.height + vb.y) * k;
      base = base == null ? above : Math.max(base + LINE * em, base + lastDepth + GAP * em + above);
      if (first == null) first = base;
      lastDepth = below;
      const root = svg.getScreenCTM().inverse();
      for (const el of svg.querySelectorAll('path, rect, text')) {
        const m = root.multiply(el.getScreenCTM());      // the element's units to the line's viewBox units
        let d;
        if (el.tagName === 'path') d = el.getAttribute('d');
        else {
          const b = el.tagName === 'rect' ? { x: +el.getAttribute('x') || 0, y: +el.getAttribute('y') || 0, width: +el.getAttribute('width'), height: +el.getAttribute('height') }
            : el.getBBox();                                // a missing glyph: its box, outlined
          d = el.tagName === 'rect' ? `M${b.x} ${b.y}H${b.x + b.width}V${b.y + b.height}H${b.x}Z`
            : `M${b.x} ${b.y}H${b.x + b.width}V${b.y + b.height}H${b.x}ZM${b.x + 40} ${b.y + 40}V${b.y + b.height - 40}H${b.x + b.width - 40}V${b.y + 40}Z`;
        }
        if (!d) continue;
        paths.push([d, round(k * m.a), round(k * m.b), round(k * m.c), round(k * m.d), round(k * (m.e - vb.x)), round(k * m.f + base)]);
      }
      w = Math.max(w, vb.width * k);
    }
  } finally { host.remove(); }
  return { w: round(w), h: round(base == null ? 0 : base + lastDepth), base: round(first == null ? 0 : first), paths };
}

/** The outline of a typeset object as a Path2D in page space, at its place. */
export function outlinePath2D(ev) {
  const p = new Path2D();
  for (const [d, a, b, c, dd, e, f] of (ev.outline && ev.outline.paths) || []) p.addPath(new Path2D(d), new DOMMatrix([a, b, c, dd, e + ev.x, f + ev.y]));
  return p;
}

/** A `typeset` event as the fold makes it a stroke of the sheet (server/typeset.stroke_of): one stroke whose points are its
 *  box's corners, so that a lasso takes it whole, with its source, outline and the eraser's masks. */
export function typesetStroke(ev) {
  const { x, y } = ev, w = ev.outline.w, h = ev.outline.h;
  return { type: 'stroke', id: ev.id, author: ev.author, tool: 'pen', typeset: true, colour: ev.colour || 'graphite', width: 'fine',
    x, y, size: ev.size, source: ev.source, engine: ev.engine, outline: ev.outline, masks: ev.masks || [], seq: ev.seq,
    points: [[x, y, 0.5, 0, 0, 0], [x + w, y, 0.5, 0, 0, 0], [x + w, y + h, 0.5, 0, 0, 0], [x, y + h, 0.5, 0, 0, 0]] };
}
