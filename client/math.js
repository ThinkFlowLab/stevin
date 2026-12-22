// Mathematics in prose, rendered: the recogniser's text, the Conjecturer's reading and
// claims, and the Formaliser's read-back are written with LaTeX formulas, and the page shows them typeset,
// never as LaTeX source. KaTeX is vendored (client/vendor/katex), so nothing is fetched from outside this machine.
//
// This module is the one home of the formula grammar (`mathAt`) and of the leaf renderers (`formula`, `bareNodes`,
// `leanName`); client/prose.js reads agent prose as Markdown with the same grammar and the same leaves (R-43).
//
// A formula is $…$, $$…$$, \(…\) or \[…\], or a displayed environment written without them (a paper's
// \begin{align*}…\end{align*}). $…$ may run over one line break, not over a blank line, and neither may \(…\).
// A price is not a formula ("costs $5 and $6"): no digit follows the closing dollar, and a dollar with white space
// inside it stands free outside as well.
// \$ is a dollar, and a backslash pair such as \\ opens nothing (\\[2mm]).
// Older records (and a recogniser that forgets the delimiters) carry bare LaTeX such as
// `Pick \theta \in (0,1) at random`: on such a line the runs of words stay text and the runs between them that
// carry LaTeX markup are typeset. A formula KaTeX cannot parse is shown as written. A Lean name, in backticks or
// bare, is code and never a formula; here a formula wins over a pair of backticks around it.

import katex from './vendor/katex/katex.mjs';

const ENV = 'equation|align|alignat|gather|multline|flalign';
const BEGIN = new RegExp(String.raw`\\begin\{((?:${ENV})\*?)\}`, 'y');
// $…$: no unescaped dollar inside, a newline but not a blank line. The three alternatives exclude each other, so the
// match from an opening dollar is unique and found without backtracking.
const DOLLAR = /\$((?:\\[^\n]|[^$\\\n]|\\?\n(?![ \t]*\n))+?)\$/y;
const BLANK = /\n[ \t]*\n/g;

/** indexOf with a memo: a search from `from` that found `at` answers every search started in [from, at]. Without it
 *  a text of many openers and no closer is read in quadratic time. `max` bounds the answer, not the memo. */
function find(src, needle, from, max, memo) {
  const m = memo[needle];
  let at;
  if (m && m[0] <= from && from <= m[1]) at = m[1];
  else {
    at = src.indexOf(needle, from);
    if (at < 0) at = Infinity;
    memo[needle] = [from, at];
  }
  return at + needle.length <= max ? at : -1;
}

/** Whether a blank line lies in src[from, to), with a memo as `find`'s: the first blank line found from `from` answers
 *  every question asked from [from, where it starts]. Without it a text of many \( before a blank line and one far
 *  \) is read in quadratic time. */
function blankBefore(src, from, to, memo) {
  let m = memo.blank;
  if (!(m && m[0] <= from && from <= m[1])) {
    BLANK.lastIndex = from;
    const r = BLANK.exec(src);
    m = memo.blank = r ? [from, r.index, r.index + r[0].length] : [from, Infinity, Infinity];
  }
  return m[2] <= to;
}

/** The formula that starts at src[pos] and ends at or before `max`: { end, tex, display, open }, or null. `memo` is
 *  an object kept for one text (Object.create(null)), shared by every call on it. */
export function mathAt(src, pos, max, memo) {
  const c = src.charCodeAt(pos);
  if (c === 0x24 /* $ */) {
    if (src.charCodeAt(pos + 1) === 0x24) {
      const e = find(src, '$$', pos + 3, max, memo);
      if (e < 0) return null;
      const tex = src.slice(pos + 2, e).trim();
      return tex ? { end: e + 2, tex, display: true, open: '$$' } : null;
    }
    DOLLAR.lastIndex = pos;
    const m = DOLLAR.exec(src);
    if (!m) return null;
    const end = pos + m[0].length, body = m[1];
    if (end > max) return null;
    // A price is not a formula ("$5 and $6", "between $0.75 and $2.89", "$5-$10"): no digit follows the closing
    // dollar. A dollar with white space inside it stands free outside as well: after the closing one comes white
    // space, the end or closing punctuation, before the opening one white space, the start or an opening bracket;
    // otherwise it belongs to what it touches ("$HOME and $PATH", "$0.13 for $\Gamma$", "5$ and 6$"). And a text
    // that ends in white space but does not begin with it is no formula when it begins with a digit ("$5 and $ x $").
    // $x$, $ x $ and "$n \geq 2 $ be" are formulas. A lone dollar then stays text and the formulas after it are read.
    if (end < src.length && /[0-9]/.test(src[end])) return null;
    const lead = /^\s/.test(body), trail = /\s$/.test(body);
    if (trail && ((end < src.length && !/[\s.,;:!?)\]}]/.test(src[end])) || (!lead && /^[0-9]/.test(body)))) return null;
    if (lead && pos > 0 && !/[\s([{]/.test(src[pos - 1])) return null;
    return { end, tex: body.trim(), display: false, open: '$' };
  }
  if (c !== 0x5C /* \ */) return null;
  const d = src.charCodeAt(pos + 1);
  if (d === 0x5B /* [ */ || d === 0x28 /* ( */) {
    const display = d === 0x5B;
    const e = find(src, display ? '\\]' : '\\)', pos + 3, max, memo);
    if (e < 0) return null;
    if (!display && blankBefore(src, pos + 2, e, memo)) return null;       // inline: not across a blank line
    const tex = src.slice(pos + 2, e).trim();
    return tex ? { end: e + 2, tex, display, open: display ? '\\[' : '\\(' } : null;
  }
  if (d !== 0x62 /* b */) return null;
  BEGIN.lastIndex = pos;
  const m = BEGIN.exec(src);
  if (!m) return null;
  const close = `\\end{${m[1]}}`;
  const e = find(src, close, pos + m[0].length + 1, max, memo);
  if (e < 0) return null;
  return { end: e + close.length, tex: src.slice(pos, e + close.length), display: true, open: '\\begin' };   // a displayed environment is typeset whole (a paper's align*)
}

/** The delimited formulas of a text, in order, as [start, the formula `mathAt` read there]. A backslash takes the
 *  character after it with it, so \$ is a dollar and \\ is a line break of LaTeX, never half of an opener. */
function formulas(src) {
  const out = [], memo = Object.create(null);
  for (let pos = 0; pos < src.length;) {
    const c = src.charCodeAt(pos);
    if (c !== 0x24 && c !== 0x5C) { pos++; continue; }
    const m = mathAt(src, pos, src.length, memo);
    if (m) { out.push([pos, m]); pos = m.end; } else pos += c === 0x5C ? 2 : 1;
  }
  return out;
}

const MARKUP = /\\[A-Za-z]+|\\[{}|,;!]|[\^_]/;               // what makes a run of tokens LaTeX
const WORD = /^[A-Za-z]{2,}[.,:;!?)]*$|^\(?[A-Za-z]{2,}$/;    // a prose word, with punctuation around it

// ProofWiki's own macros: an entry of the named-theorem index is stored as ProofWiki wrote it, because the
// stored text is what a passage is verified against, so the typesetter learns its notation instead. The common ones; one
// that is missing shows its formula as written, like any formula KaTeX cannot parse. Double letters are calligraphic there.
const PAREN = '\\left( #1 \\right)';
export const PROOFWIKI = {
  '\\map': '#1 \\left( #2 \\right)', '\\struct': PAREN, '\\paren': PAREN, '\\tuple': PAREN, '\\sqbrk': '\\left[ #1 \\right]',
  '\\set': '\\left\\{ #1 \\right\\}', '\\sequence': '\\left\\langle #1 \\right\\rangle', '\\family': '\\left\\langle #1 \\right\\rangle',
  '\\gen': '\\left\\langle #1 \\right\\rangle', '\\ideal': '\\left\\langle #1 \\right\\rangle', '\\innerprod': '\\left\\langle #1, #2 \\right\\rangle',
  '\\norm': '\\left\\| #1 \\right\\|', '\\size': '\\left| #1 \\right|', '\\cmod': '\\left| #1 \\right|', '\\card': '\\left| #1 \\right|', '\\order': '\\left| #1 \\right|',
  '\\closedint': '\\left[ #1 \\,.\\,.\\, #2 \\right]', '\\openint': '\\left( #1 \\,.\\,.\\, #2 \\right)',
  '\\hointr': '\\left[ #1 \\,.\\,.\\, #2 \\right)', '\\hointl': '\\left( #1 \\,.\\,.\\, #2 \\right]',
  '\\floor': '\\left\\lfloor #1 \\right\\rfloor', '\\ceiling': '\\left\\lceil #1 \\right\\rceil', '\\powerset': '\\mathcal{P} \\left( #1 \\right)',
  '\\eqclass': '\\left[\\!\\left[ #1 \\right]\\!\\right]_{#2}', '\\index': '\\left[ #1 : #2 \\right]', '\\relcomp': '\\complement_{#1} \\left( #2 \\right)',
  '\\Img': '\\operatorname{Img} \\left( #1 \\right)', '\\Dom': '\\operatorname{Dom} \\left( #1 \\right)', '\\cl': '\\operatorname{cl} \\left( #1 \\right)',
  '\\expect': '\\mathsf{E} \\left( #1 \\right)', '\\laptrans': '\\mathcal{L} \\left\\{ #1 \\right\\}',
  '\\R': '\\mathbb{R}', '\\Z': '\\mathbb{Z}', '\\N': '\\mathbb{N}', '\\C': '\\mathbb{C}', '\\Q': '\\mathbb{Q}', '\\O': '\\varnothing',
  '\\T': '\\mathtt{T}', '\\F': '\\mathtt{F}', '\\rd': '\\mathrm{d}', '\\d': '\\mathrm{d}', '\\ds': '\\displaystyle', '\\divides': '\\mathrel{\\backslash}',
  '\\degrees': '^{\\circ}', '\\pr': '\\operatorname{pr}', '\\sgn': '\\operatorname{sgn}', '\\csch': '\\operatorname{csch}', '\\sech': '\\operatorname{sech}',
};
for (const L of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') PROOFWIKI[`\\${L}${L}`] = `\\mathcal{${L}}`;
// Packages KaTeX lacks, read as near as it can (a paper's indicator \mathbbm{1}).
export const PACKAGES = { '\\mathbbm': '\\mathbb{#1}' };

/** A formula typeset by KaTeX, displayed or in the line; one KaTeX cannot parse is shown as written: between its
 *  dollars, or as `written` when that is given (a run that had no delimiters). KaTeX's `trust` is off: a formula makes
 *  no image and no link (\includegraphics, \href, \url). */
export function formula(tex, display, written) {
  const span = document.createElement('span');
  try {
    katex.render(tex, span, { displayMode: display, throwOnError: true, strict: 'ignore', trust: false, output: 'html', macros: { ...PROOFWIKI, ...PACKAGES } });
    span.className = display ? 'math display' : 'math';
    // its source, for the copy a tap on it offers (client/formulacopy.js): a formula written between delimiters only. A
    // run of bare notation the page typesets on its own guess (`written`, bareNodes) is not offered as a formula.
    if (written === undefined) span.dataset.tex = tex;
  } catch (_) {
    if (written !== undefined) return document.createTextNode(written);
    span.textContent = display ? `$$${tex}$$` : `$${tex}$`;
    span.className = 'math-raw';
    span.title = 'this formula could not be typeset';
  }
  return span;
}

// A Lean name in prose (`Nat.Prime.sq_add_sq`, `s3_aux`) is code, never a formula: its underscores are not
// subscripts. A name in backticks always is; a bare word is one when its segments, joined by dots or
// underscores, are all letters, digits and primes, each with a letter, and either it is dotted with a capitalised
// first segment (`Set.Infinite.mono`) or one of its segments has two letters or more and an underscore joins them
// (`tk_s1`). Bare LaTeX such as `x_i`, `a_n` or `x_10` stays mathematics.
const NAME = /^[A-Za-z][A-Za-z0-9']*(?:[._][A-Za-z0-9']+)+$/;
const AROUND = /^([(\[{“"]*)(.*?)([.,:;!?)\]}”"]*)$/;      // punctuation around a word, not part of the name
const DOCS = 'https://leanprover-community.github.io/mathlib4_docs/find/?pattern=';

export function isLeanName(w) {
  if (!NAME.test(w)) return false;
  const segs = w.split(/[._]/);
  if (!segs.every(s => /[A-Za-z]/.test(s))) return false;      // `Fig.2`, `x_10`
  if (/\.(md|py|js|json|toml|lean|txt|pdf|html|tex|svg|png)$/.test(w)) return false;   // a file, `README.md`
  if (w.includes('.') && /^[A-Z][A-Za-z0-9']+$/.test(w.split('.')[0])) return true;
  return w.includes('_') && segs.some(s => (s.match(/[A-Za-z]/g) || []).length >= 2);
}

/** Whether a name is Mathlib's, as far as the page can tell without asking: qualified, with a capitalised
 *  namespace that is not the page's own (`Page.…`). A theorem in the root namespace (`hasSum_zeta_two`) gets no link. */
export function isMathlibName(w) {
  const first = w.split('.')[0];
  return w.includes('.') && /^[A-Z][A-Za-z0-9']+$/.test(first) && first !== 'Page';
}

/** A Lean name as code; a Mathlib name links to Mathlib's documentation of it, in a new tab. A name that cannot be
 *  written in an address (half of a surrogate pair) is code without a link. */
export function leanName(name) {
  const code = document.createElement('code');
  code.className = 'lean-name';
  code.textContent = name;
  if (!isMathlibName(name)) return code;
  let href;
  try { href = DOCS + encodeURIComponent(name) + '#doc'; } catch (_) { return code; }
  const a = document.createElement('a');
  a.className = 'mathlib';
  a.href = href;
  a.target = '_blank';
  a.rel = 'noopener';
  a.title = `${name} in Mathlib's documentation (its latest version, which may differ from the one pinned here)`;
  a.append(code);
  return a;
}

/** A text without delimited formulas: a name in backticks is code; the rest is prose, as `bareNodes` reads it. */
function plainNodes(text) {
  const out = [];
  text.split(/(`[^`\n]+`)/).forEach((p, i) => {
    if (!p) return;
    if (i % 2) out.push(leanName(p.slice(1, -1).trim()));
    else out.push(...bareNodes(p));
  });
  return out;
}

/** DOM nodes for a text that holds no delimited formula and no code span, line by line, each line break kept as a
 *  text node: a bare Lean name is code, the runs with LaTeX markup are typeset, the words stay. A run KaTeX cannot
 *  parse stays the text it was written as (`_so_`, a path, a traceback's underline). */
export function bareNodes(text) {
  const out = [];
  const lines = String(text ?? '').split('\n');
  lines.forEach((line, i) => {
    if (line) proseLine(line, out);
    if (i < lines.length - 1) out.push(document.createTextNode('\n'));
  });
  return out;
}

/** Prose: a bare Lean name is code; the runs of non-word tokens that carry LaTeX markup are typeset; the words stay. */
function proseLine(line, out) {
  const parts = line.split(/(\s+)/);                         // tokens and the spaces between them
  const bare = (t) => { const m = t.match(AROUND); return m && isLeanName(m[2]) ? m : null; };
  if (!parts.some(bare) && !MARKUP.test(line)) { out.push(document.createTextNode(line)); return; }
  let run = [], text = '';
  const flushText = () => { if (text) { out.push(document.createTextNode(text)); text = ''; } };
  const flushRun = () => {
    if (!run.length) return;
    const src = run.join('');
    const lead = src.match(/^\s*/)[0], trail = src.match(/\s*$/)[0];
    const core = src.trim();
    if (core && MARKUP.test(core)) { text += lead; flushText(); out.push(formula(core, false, core)); text += trail; }
    else text += src;
    run = [];
  };
  for (const p of parts) {
    if (p === '') continue;
    if (/^\s+$/.test(p)) { if (run.length) run.push(p); else text += p; continue; }   // a space belongs to the run it is in
    const name = bare(p);
    if (name) { flushRun(); text += name[1]; flushText(); out.push(leanName(name[2])); text += name[3]; }
    else if (WORD.test(p)) { flushRun(); text += p; } else run.push(p);
  }
  flushRun();
  flushText();
}

// Text commands in prose (a paper's statement in full): shown as text, never typeset as a formula.
const TEXT_STYLE = { textbf: 'b', emph: 'i', textit: 'i', textsl: 'i', underline: 'u', texttt: 'code', textup: null,
                     textrm: null, textnormal: null, textsf: null, textsc: null, text: null, mbox: null };
const ACRONYM = new Set(['ac', 'acs', 'acl', 'acp', 'Ac', 'Acp']);       // the acronym package: its short form, as near as can be

/** The brace group at s[i] (after spaces): [its content, the index after it], or null. */
function group(s, i) {
  while (i < s.length && /\s/.test(s[i])) i++;
  if (s[i] !== '{') return null;
  for (let j = i, depth = 0; j < s.length; j++) {
    if (s[j] === '\\') { j++; continue; }
    if (s[j] === '{') depth++;
    else if (s[j] === '}' && --depth === 0) return [s.slice(i + 1, j), j + 1];
  }
  return null;
}

/** DOM nodes for the delimited formulas of a text and the prose between them. */
function delimited(src) {
  const out = [];
  let at = 0;
  for (const [start, m] of formulas(src)) {
    let before = src.slice(at, start);
    if (m.display) before = before.replace(/\n$/, '');     // a displayed formula is its own block: no blank line around it
    if (before) out.push(...plainNodes(before));
    out.push(formula(m.tex, m.display));
    at = m.end;
    if (m.display && src[at] === '\n') at += 1;
  }
  if (at < src.length) out.push(...plainNodes(src.slice(at)));
  return out;
}

/** DOM nodes for a text with formulas. Text commands outside the formulas (\textbf{…}, \emph{…}, \textcolor, an
 *  acronym's \ac) are prose, their arguments typeset in turn: a bold heading may hold a formula. */
export function mathNodes(text, depth = 0) {
  const src = String(text ?? '');
  const spans = formulas(src);                              // a command inside a formula is the formula's
  const out = [];
  let at = 0, k = 0;
  const re = /\\([A-Za-z]+)\*?\s*/g;
  let m;
  while ((m = re.exec(src))) {
    while (k < spans.length && spans[k][1].end <= m.index) k++;
    if (k < spans.length && spans[k][0] <= m.index) continue;
    const name = m[1];
    if (depth >= 8 || (!Object.prototype.hasOwnProperty.call(TEXT_STYLE, name) && name !== 'textcolor' && !ACRONYM.has(name))) continue;
    let end = m.index + m[0].length;
    const args = [];
    const want = name === 'textcolor' ? 2 : 1;
    for (let k = 0; k < want; k++) { const g = group(src, end); if (!g) break; args.push(g[0]); end = g[1]; }
    if (args.length < want) continue;
    out.push(...delimited(src.slice(at, m.index)));
    if (ACRONYM.has(name)) out.push(document.createTextNode(args[0].toUpperCase() + (/p$/.test(name) ? 's' : '')));
    else {
      const tag = name === 'textcolor' ? null : TEXT_STYLE[name];
      const e = document.createElement(tag || 'span');
      e.append(...mathNodes(args[args.length - 1], depth + 1));
      out.push(e);
    }
    at = end;
    re.lastIndex = end;
  }
  out.push(...delimited(src.slice(at)));
  return out;
}

/** Replace an element's content with the text, formulas typeset. */
export function setMath(el, text) {
  el.replaceChildren(...mathNodes(text));
  return el;
}

/** An element holding text with formulas; `tag` and `cls` as for margin.el. */
export function mathEl(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  return setMath(e, text);
}

/** A verbatim passage. Text out of a PDF stays as it stands: it is not LaTeX (pypdf leaves "G´ al" and broken fractions), and
 *  typesetting heuristics would alter the very words a `known` mark rests on. An entry of the named-theorem index or a zbMATH
 *  review IS written in LaTeX, so it is typeset (a ProofWiki passage under a step of the Genius showed `\map f x`); so is a
 *  passage from a page's paper read from its LaTeX source, or from a Word file, whose Office Math the parser writes as LaTeX
 *  (`sourceFormat`, server/store.source_format). */
const LATEX_FORMATS = new Set(['latex', 'docx']);
export function passageEl(citation, cls = 'passage') {
  const text = String((citation && citation.passage) || '');
  if (citation && (citation.sourceKind === 'reference' || citation.sourceKind === 'review' || LATEX_FORMATS.has(citation.sourceFormat))) {
    return mathEl('blockquote', cls, text);
  }
  const q = document.createElement('blockquote');
  q.className = cls;
  q.textContent = text.replace(/\s+/g, ' ');       // a PDF's hard line breaks are not the author's
  return q;
}
