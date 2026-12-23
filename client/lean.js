// Lean in the margin (R-292): highlighted, the statement first, the page's preamble one folded line, a copy and a wide
// reader on tap; and the planner's cheat sheet, its sections drawn as what they are.
//
// The highlighter is ours, a few rules on text and no grammar engine: the client works offline (the restricted zone) and
// vendors nothing it does not need. It colours what a reader looks for (keywords, tactics, comments, strings, numbers,
// `sorry`) and links a qualified Mathlib name to its documentation, as the prose does. It never changes the text: the
// spans' text, joined, is the file as written, so a copy, a test or a search reads the same.

import { isMathlibName } from './math.js';
import { proseEl } from './prose.js';

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

const KEYWORDS = new Set(`theorem lemma def example abbrev instance structure class inductive where extends deriving
  namespace section end open import variable universe noncomputable private protected local scoped set_option attribute
  macro macro_rules syntax notation infix infixl infixr prefix postfix elab mutual partial unsafe
  fun λ let have show from by at in with match if then else do return calc suffices obtain this
  Type Prop Sort True False`.split(/\s+/).filter(Boolean));
const TACTICS = new Set(`simp simp_all simpa simp_rw dsimp norm_num norm_cast push_cast exact_mod_cast assumption_mod_cast
  omega ring ring_nf linarith nlinarith positivity polyrith field_simp decide native_decide aesop tauto trivial rfl
  exact apply refine refine' intro intros rintro use exists constructor left right cases rcases induction
  induction' cases' obtain rw rwa rewrite erw nth_rewrite unfold specialize generalize subst contradiction exfalso
  by_contra by_contra! by_cases push_neg split split_ifs ext funext congr gcongr convert fin_cases interval_cases
  first all_goals any_goals repeat try skip done focus case next symm calc exacts change clear revert set
  zify qify lift choose filter_upwards measurability continuity bound`.split(/\s+/).filter(Boolean));

// One pass over the text, longest construct first; what matches nothing is plain text.
const TOKEN = new RegExp([
  String.raw`(?<blockc>/-[\s\S]*?-/)`,            // a block or doc comment
  String.raw`(?<linec>--[^\n]*)`,                 // a line comment
  String.raw`(?<str>"(?:[^"\\\n]|\\.)*")`,        // a string
  String.raw`(?<num>\b\d+(?:\.\d+)?\b)`,          // a number
  String.raw`(?<attr>@\[[^\]\n]*\])`,             // an attribute
  String.raw`(?<name>[A-Za-z_\u00C0-\u024F\u0370-\u03FF\u1F00-\u1FFF][A-Za-z0-9_'!?\u00C0-\u024F\u0370-\u03FF\u1F00-\u1FFF₀-₉]*(?:\.[A-Za-z_][A-Za-z0-9_'!?]*)*)`,
].join('|'), 'gu');

/** The text as highlighted nodes: spans for what is coloured, links for qualified Mathlib names, text for the rest. */
export function highlight(text, { statement = false } = {}) {
  const out = [];
  let last = 0;
  const plain = (s) => { if (s) out.push(document.createTextNode(s)); };
  for (const m of String(text).matchAll(TOKEN)) {
    plain(text.slice(last, m.index));
    last = m.index + m[0].length;
    const g = m.groups;
    if (g.blockc || g.linec) out.push(el('span', 'lk-comment', m[0]));
    else if (g.str) out.push(el('span', 'lk-string', m[0]));
    else if (g.num) out.push(el('span', 'lk-number', m[0]));
    else if (g.attr) out.push(el('span', 'lk-attr', m[0]));
    // in a statement `sorry` is the place its proof goes, not a gap in one: muted there, red in a proof
    else if (g.name === 'sorry' || g.name === 'admit') out.push(el('span', statement ? 'lk-placeholder' : 'lk-sorry', m[0]));
    else if (KEYWORDS.has(g.name)) out.push(el('span', 'lk-keyword', m[0]));
    else if (TACTICS.has(g.name)) out.push(el('span', 'lk-tactic', m[0]));
    else if (isMathlibName(g.name)) {
      const a = el('a', 'lk-mathlib', m[0]);
      a.href = `https://leanprover-community.github.io/mathlib4_docs/find/?pattern=${encodeURIComponent(g.name)}#doc`;
      a.target = '_blank'; a.rel = 'noopener noreferrer';
      a.title = `${g.name} in Mathlib's documentation (its latest version, which may differ from the one pinned here)`;
      out.push(a);
    } else plain(m[0]);
  }
  plain(text.slice(last));
  return out;
}

/** Where a file's own Lean starts: after `import`, `namespace`, `open` and the page's definitions and assumptions, which
 *  every file of a page repeats. Returns { at, names } (`at` a character offset), at 0 when there is no preamble. */
export function preamble(text) {
  const lines = String(text).split('\n');
  const names = [];
  let end = -1;                      // the last line of the preamble, by index
  let inPage = false;
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    const page = /^-- page (definition|assumption)s?\s+(.+)$/.exec(l);
    if (page) { names.push(page[2].trim()); inPage = true; end = i; continue; }
    if (inPage) {                    // a page section runs to its `end`
      end = i;
      if (/^end\b/.test(l)) inPage = false;
      continue;
    }
    if (/^(import |namespace |open |set_option |universe )/.test(l) || /^\s*$/.test(l)) { if (names.length || /^(import|namespace|open|set_option|universe)/.test(l)) end = i; continue; }
    if (/^-- the statement\s*$/.test(l)) { end = i; continue; }
    break;
  }
  // blank lines after it belong to it
  while (end + 1 < lines.length && /^\s*$/.test(lines[end + 1])) end++;
  if (end < 0) return { at: 0, names };
  const at = lines.slice(0, end + 1).join('\n').length + 1;
  return { at: Math.min(at, text.length), names };
}

const LONG = 40;                     // lines shown before "show all"

/** A Lean file in the margin: the preamble one folded line, then the file's own Lean, highlighted, in `pre.lean` (whose
 *  text is the whole file); copy, and open wide. `text` may be a promise (a file fetched when its fold opens). */
export function leanBox(text, { title = 'Lean', cls = '', statement = false } = {}) {
  const box = el('div', `lean-box${cls ? ` ${cls}` : ''}`);
  const bar = el('div', 'lean-bar');
  const pre = el('pre', 'lean');
  box.append(bar, pre);
  const fill = (t) => {
    t = String(t ?? '');
    bar.replaceChildren();
    pre.replaceChildren();
    const { at, names } = preamble(t);
    const imports = (t.match(/^import\s+\S+/gm) || []).map(s => s.replace(/^import\s+/, ''));
    if (at > 0) {
      const head = el('span', 'lean-pre-head');
      head.textContent = `▸ ${imports.length ? `import ${imports.join(', ')}` : 'preamble'}`
        + (names.length ? ` · page ${names.length === 1 ? 'definition' : 'definitions'} ${names.join(', ')}` : '');
      head.title = 'the lines every file of this page begins with: tap to show them';
      head.addEventListener('click', (e) => {
        e.stopPropagation();
        const on = box.classList.toggle('show-pre');
        head.textContent = `${on ? '▾' : '▸'}${head.textContent.slice(1)}`;
      });
      bar.append(head);
      const p = el('span', 'lean-preamble');
      p.append(...highlight(t.slice(0, at), { statement }));
      pre.append(p);
    }
    pre.append(...highlight(t.slice(at), { statement }));
    const n = t.slice(at).split('\n').length;
    if (n > LONG) {
      box.classList.add('long');
      const more = el('button', 'lean-more', `show all ${n} lines`);
      more.addEventListener('click', (e) => {
        e.stopPropagation();
        const all = box.classList.toggle('all');
        more.textContent = all ? 'show less' : `show all ${n} lines`;
      });
      box.append(more);
    }
    const tools = el('span', 'lean-tools');
    const copy = el('button', 'lean-copy', 'copy');
    copy.title = 'copy the whole file';
    copy.addEventListener('click', (e) => {
      e.stopPropagation();
      Promise.resolve(navigator.clipboard && navigator.clipboard.writeText(t)).then(() => { copy.textContent = 'copied'; },
        () => { copy.textContent = 'not copied'; });
      setTimeout(() => { copy.textContent = 'copy'; }, 1500);
    });
    const wide = el('button', 'lean-wide', 'open wide');
    wide.title = 'read it over the page, wide';
    wide.addEventListener('click', (e) => { e.stopPropagation(); openReader(title, t); });
    tools.append(copy, wide);
    bar.append(tools);
  };
  if (text && typeof text.then === 'function') {
    pre.textContent = 'fetching…';
    text.then(fill, () => { pre.textContent = '(it could not be fetched from the record)'; });
  } else fill(text);
  return box;
}

/** The wide reader: the file over the page, highlighted, with its preamble shown; Escape, the button or a tap outside
 *  closes it. One at a time. */
export function openReader(title, text) {
  document.querySelector('.lean-reader')?.remove();
  const veil = el('div', 'lean-reader');
  const panel = el('div', 'lean-reader-panel');
  const head = el('div', 'lean-reader-head');
  const close = el('button', 'lean-close', 'close');
  const copy = el('button', 'lean-copy', 'copy');
  copy.addEventListener('click', () => { Promise.resolve(navigator.clipboard && navigator.clipboard.writeText(text)).then(() => { copy.textContent = 'copied'; }); });
  head.append(el('b', null, title), el('span', 'lean-reader-lines', ` · ${String(text).split('\n').length} lines`), copy, close);
  const pre = el('pre', 'lean wide');
  pre.append(...highlight(String(text)));
  panel.append(head, pre);
  veil.append(panel);
  const shut = () => { veil.remove(); document.removeEventListener('keydown', onKey, true); };
  const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); shut(); } };
  close.addEventListener('click', shut);
  veil.addEventListener('click', (e) => { if (e.target === veil) shut(); });
  document.addEventListener('keydown', onKey, true);
  document.body.append(veil);
  return veil;
}

// The planner's cheat sheet (agents/sheet.py `render`): a head the prover reads, then sections by their labels.
const SECTIONS = [
  ['sketch', /^Sketch:\s*$/],
  ['lemmas', /^Helper lemmas to state and prove in your file.*:\s*$/],
  ['declarations', /^Declarations:\s*$/],
  ['tactics', /^Tactics:\s*$/],
  ['pitfalls', /^Pitfalls:\s*$/],
];
const TITLES = { sketch: 'Sketch', lemmas: 'Helper lemmas', declarations: 'Declarations', tactics: 'Tactics', pitfalls: 'Pitfalls' };

/** The sheet in parts: { head, sketch, lemmas, declarations: [{name, statement, use}], tactics: [], pitfalls: [],
 *  dropped }, or null when it has none of the sections (an older or a free-form sheet). */
export function sheetParts(text) {
  const lines = String(text || '').split('\n');
  const parts = { head: [], sketch: [], lemmas: [], declarations: [], tactics: [], pitfalls: [], dropped: null };
  let at = 'head';
  let found = false;
  for (const l of lines) {
    const s = SECTIONS.find(([, re]) => re.test(l));
    if (s) { at = s[0]; found = true; continue; }
    const drop = /^Not in Mathlib, dropped: (.*)$/.exec(l);
    if (drop) { parts.dropped = drop[1]; found = true; continue; }
    parts[at].push(l);
  }
  if (!found) return null;
  const items = (ls) => ls.filter(l => /^- /.test(l)).map(l => l.slice(2));
  const lean = parts.lemmas.join('\n').replace(/^```lean\n?/, '').replace(/\n?```\s*$/, '');
  return {
    head: parts.head.join('\n').trim(),
    sketch: parts.sketch.join('\n').trim(),
    lemmas: lean.trim(),
    declarations: items(parts.declarations).map((d) => {
      const m = /^`([^`]+)`(\s*\(the page or the toolkit\))?\s*:\s*(.*?)(?:\s·\s(.*))?$/.exec(d);
      return m ? { name: m[1], toolkit: !!m[2], statement: m[3], use: m[4] || '' } : { name: '', statement: d, use: '' };
    }),
    tactics: items(parts.tactics),
    pitfalls: items(parts.pitfalls),
    dropped: parts.dropped,
  };
}

/** The cheat sheet, drawn: the sketch as prose, the helper lemmas as Lean, the declarations as a list of names with
 *  their statements, the tactics as Lean lines, the pitfalls as a list. A sheet without the sections is prose whole. */
export function sheetEl(text) {
  const d = el('div', 'sheet');
  const p = sheetParts(text);
  if (!p) { d.append(proseEl('div', 'sheet-prose', text)); return d; }
  const section = (key, body) => {
    const s = el('div', `sheet-sec ${key}`);
    s.append(el('div', 'sheet-h', TITLES[key]), body);
    d.append(s);
  };
  if (p.sketch) section('sketch', proseEl('div', 'sheet-prose', p.sketch));
  if (p.lemmas) section('lemmas', leanBox(p.lemmas, { title: 'Helper lemmas' }));
  if (p.declarations.length) {
    const ul = el('ul', 'sheet-decls');
    for (const x of p.declarations) {
      const li = el('li');
      if (x.name) {
        // a toolkit's long name by its short one (`tk_pow_base`); the whole name in its title, as the prover writes it
        const n = el('code', 'lean-inline');
        const short = x.name.replace(/^claim_.*?_(tk_)/, '$1');
        n.append(...highlight(short));
        if (short !== x.name) n.title = x.name;
        li.append(n, x.toolkit ? el('span', 'small', ' (the page or the toolkit)') : '', ' : ');
      }
      const st = el('code', 'lean-inline');
      st.append(...highlight(x.statement));
      li.append(st);
      if (x.use) li.append(el('div', 'small', x.use));
      ul.append(li);
    }
    section('declarations', ul);
  }
  if (p.tactics.length) {
    const ul = el('ul', 'sheet-tactics');
    for (const t of p.tactics) { const li = el('li'); const c = el('code', 'lean-inline'); c.append(...highlight(t)); li.append(c); ul.append(li); }
    section('tactics', ul);
  }
  if (p.pitfalls.length) section('pitfalls', proseEl('div', 'sheet-prose', p.pitfalls.map(x => `- ${x}`).join('\n')));
  if (p.dropped) d.append(el('div', 'small sheet-dropped', `Not in Mathlib, dropped: ${p.dropped}`));
  if (p.head) {
    const h = el('div', 'small sheet-head', 'written by the planner for the prover of this step');
    h.title = p.head;
    d.prepend(h);
  }
  return d;
}
