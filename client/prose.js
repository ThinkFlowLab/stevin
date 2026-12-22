// Agent prose, rendered: what an agent writes for the mathematician is Markdown with LaTeX between dollars (R-43),
// read by markdown-it (vendored, client/vendor/markdown-it) and built into DOM nodes against an allowlist (R-287).
//
// Two readings. BLOCK (`proseNodes`, `proseEl`, `setProse`) is free prose: paragraphs, headings, lists, quotes,
// fenced code, tables, rules. INLINE (`inlineNodes`, `inlineEl`, `setInline`) is one field of a record: emphasis,
// code, links, formulas (a displayed one too) and line breaks; a line that looks like a heading or a list item
// stays text. A single newline is a line break in both.
//
// The formulas are client/math.js's (`mathAt`), claimed by a parser rule before Markdown reads them, so nothing
// inside a formula is Markdown and a paragraph does not end inside one. What mathematics writes and Markdown would
// misread stays as written: an underscore is never emphasis, a star between two factors is a product, a four-space
// indent is not code, a line of = or - under a text is no heading, `[0,1]: compact` defines no reference.
//
// The parser is the preset `zero` with the rules named in RULES and nothing else, so a rule added upstream does not
// turn itself on. Raw HTML is text; no image is ever made; a link is http, https or mailto, opens in a new tab and is
// followed by the host it leads to unless its text is its address.
// The nodes are made with createElement and createTextNode only, from the token types listed in OPEN and `leaf`;
// a token of any other type is shown as its text. The server reads the same prose with the same rules
// (tests/fixtures/prose/tokens.json holds the token streams both must produce).

import MarkdownIt from './vendor/markdown-it/markdown-it.esm.min.mjs';
import { mathAt, formula, bareNodes, leanName, mathNodes } from './math.js';

const memoOf = (state) => state.mathMemo || (state.mathMemo = Object.create(null));
const SPACE = 0x20, TAB = 0x09, NEWLINE = 0x0A, BACKSLASH = 0x5C, DOLLAR = 0x24, BACKTICK = 0x60;

// ---------------------------------------------------------------------------------------------------------------
// Inline rules.

/** `math`: a formula at this position is one token; nothing inside it is Markdown. */
function math(state, silent) {
  const c = state.src.charCodeAt(state.pos);
  if (c !== DOLLAR && c !== BACKSLASH) return false;
  const m = mathAt(state.src, state.pos, state.posMax, memoOf(state));
  if (!m) return false;
  let pos = m.end;
  if (m.display) {
    // A displayed formula is its own block: the newline before it and the one after it are not line breaks.
    let p = pos;
    while (p < state.posMax && (state.src.charCodeAt(p) === SPACE || state.src.charCodeAt(p) === TAB)) p++;
    if (state.src.charCodeAt(p) === NEWLINE && p < state.posMax) {
      p++;
      while (p < state.posMax && (state.src.charCodeAt(p) === SPACE || state.src.charCodeAt(p) === TAB)) p++;
      pos = p;
    }
  }
  if (!silent) {
    if (m.display && !state.pending.trim()) {
      const last = state.tokens[state.tokens.length - 1];
      if (last && (last.type === 'softbreak' || last.type === 'hardbreak')) { state.tokens.pop(); state.pending = ''; }
    }
    const token = state.push(m.display ? 'math_display' : 'math_inline', 'math', 0);
    token.content = m.tex;
    token.markup = m.open;
  }
  state.pos = pos;
  return true;
}

// LaTeX text commands in prose (a paper's statement in full): the argument is prose again, with its formulas.
const TEXT_TAG = { textbf: 'b', emph: 'i', textit: 'i', textsl: 'i', underline: 'u', texttt: 'code', textup: 'span',
                   textrm: 'span', textnormal: 'span', textsf: 'span', textsc: 'span', text: 'span', mbox: 'span',
                   textcolor: 'span' };
const ACRONYM = new Set(['ac', 'acs', 'acl', 'acp', 'Ac', 'Acp']);       // the acronym package: its short form, as near as can be
const COMMAND = /\\([A-Za-z]+)\*?[ \t\n]*/y;
const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

/** For every `{` of the text the index of its `}` (a backslash escapes the next character), found once per text. */
function braces(state) {
  if (state.mathBraces) return state.mathBraces;
  const src = state.src, close = new Map(), stack = [];
  for (let i = 0; i < src.length; i++) {
    const c = src.charCodeAt(i);
    if (c === BACKSLASH) i++;
    else if (c === 0x7B) stack.push(i);
    else if (c === 0x7D && stack.length) close.set(stack.pop(), i);
  }
  return (state.mathBraces = close);
}

/** The brace group at src[i] (after spaces): [start of its content, its closing brace], or null. */
function group(state, i, max) {
  const src = state.src;
  while (i < max && /\s/.test(src[i])) i++;
  if (src.charCodeAt(i) !== 0x7B) return null;
  const j = braces(state).get(i);
  return j !== undefined && j < max ? [i + 1, j] : null;
}

/** `textcmd`: \textbf{…}, \emph{…}, \textcolor{c}{…} open and close an element around their argument, which is
 *  tokenised in place (the way a link's text is); \ac{…} is its short form in capitals. */
function textcmd(state, silent) {
  if (state.src.charCodeAt(state.pos) !== BACKSLASH) return false;
  COMMAND.lastIndex = state.pos;
  const m = COMMAND.exec(state.src);
  if (!m) return false;
  const name = m[1], acronym = ACRONYM.has(name);
  if (!acronym && !own(TEXT_TAG, name)) return false;
  const max = state.posMax;
  let at = state.pos + m[0].length, colour = null;
  if (name === 'textcolor') {
    const g = group(state, at, max);
    if (!g) return false;
    colour = state.src.slice(g[0], g[1]);
    at = g[1] + 1;
  }
  const g = group(state, at, max);
  if (!g) return false;
  if (!silent) {
    if (acronym) {
      const token = state.push('text_special', '', 0);
      token.content = state.src.slice(g[0], g[1]).toUpperCase() + (/p$/.test(name) ? 's' : '');
      token.markup = state.src.slice(state.pos, g[1] + 1);
      token.info = 'acronym';
    } else {
      const open = state.push('textcmd_open', TEXT_TAG[name], 1);
      open.info = name;
      open.markup = '\\' + name;
      if (colour !== null) open.meta = { colour };
      state.pos = g[0];
      state.posMax = g[1];
      state.md.inline.tokenize(state);
      state.posMax = max;
      const close = state.push('textcmd_close', TEXT_TAG[name], -1);
      close.info = name;
    }
  }
  state.pos = g[1] + 1;
  return true;
}

// A bare address in the text is a link, as an autolink between angle brackets is (R-287): http or https, from its scheme
// to the first space, `<`, `>` or `"`, without what ends a sentence (. , ; : ! ? ' " * _) or a closing bracket or brace
// it does not open. Read where the text rule stops, at the `:` after a scheme, as markdown-it's linkify rule reads it; the server
// reads it alike (server/prose.py `bare_link`).
const BARE_SCHEME = /(?:^|[^A-Za-z0-9.+-])(https?)$/i;
const BARE_STOP = /[\s<>"]/;
const BARE_TRAIL = new Set('.,;:!?\'"*_');

/** A bare address without the characters at its end that are the sentence's, not the address's. */
export function bareAddress(url) {
  const count = (s, c) => s.split(c).length - 1;
  for (;;) {
    const last = url[url.length - 1];
    if (BARE_TRAIL.has(last) || (last === ')' && count(url, '(') < count(url, ')')) || (last === ']' && count(url, '[') < count(url, ']'))
        || (last === '}' && count(url, '{') < count(url, '}'))) url = url.slice(0, -1);
    else return url;
  }
}

/** `bare_link`: http://… or https://… in the text, a link whose text is its address. */
function bareLink(state, silent) {
  if (state.linkLevel > 0) return false;
  const src = state.src, pos = state.pos;
  if (src.slice(pos, pos + 3) !== '://') return false;
  const m = BARE_SCHEME.exec(state.pending);
  if (!m) return false;
  const proto = m[1];
  let end = pos + 3;
  while (end < state.posMax && !BARE_STOP.test(src[end])) end++;
  const url = bareAddress(src.slice(pos - proto.length, end));
  if (!/^https?:\/\/[A-Za-z0-9]/i.test(url)) return false;
  const full = state.md.normalizeLink(url);
  if (!state.md.validateLink(full)) return false;
  if (!silent) {
    state.pending = state.pending.slice(0, -proto.length);
    let t = state.push('link_open', 'a', 1);
    t.attrs = [['href', full]]; t.markup = 'linkify'; t.info = 'auto';
    t = state.push('text', '', 0);
    t.content = state.md.normalizeLinkText(url);
    t = state.push('link_close', 'a', -1);
    t.markup = 'linkify'; t.info = 'auto';
  }
  state.pos += url.length - proto.length;
  return true;
}

// A backslash before a punctuation character makes that character plain text, as in CommonMark. The backslash is
// dropped only before a character Markdown reads and LaTeX does not need with its backslash; \{ \} \| \, \; \! \\
// and an unmatched \( \) \[ \] reach the typesetter as written (bare LaTeX in old records). \theta is no escape.
const DROPPED = new Set('*_`#$%&~<>+-.');
const PUNCT = new Set('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~');

/** `escape`: \* \_ \` \# \$ \% \& \~ \< \> \+ \- \. give the character, as text that is not read again; any other
 *  backslash-punctuation pair stays, both characters plain; a backslash at the end of a line is a line break. */
function escape(state, silent) {
  const pos = state.pos;
  if (state.src.charCodeAt(pos) !== BACKSLASH || pos + 1 >= state.posMax) return false;
  const ch = state.src[pos + 1];
  if (ch === '\n') {
    if (!silent) state.push('hardbreak', 'br', 0);
    let p = pos + 2;
    while (p < state.posMax && (state.src.charCodeAt(p) === SPACE || state.src.charCodeAt(p) === TAB)) p++;
    state.pos = p;
    return true;
  }
  if (!PUNCT.has(ch)) return false;
  if (!silent) {
    if (DROPPED.has(ch)) {
      const token = state.push('text_special', '', 0);
      token.content = ch;
      token.markup = '\\' + ch;
      token.info = 'escape';
    } else state.pending += '\\' + ch;
  }
  state.pos = pos + 2;
  return true;
}

// What a factor may end or start with: a letter or a digit (ASCII, Greek, ℝ ℕ ℤ, a superscript or subscript digit),
// a prime, a bracket; for a single star also what FENCE holds, and a backslash that starts \( or a command.
const operand = (c) => (c >= 0x30 && c <= 0x39) || (c >= 0x41 && c <= 0x5A) || (c >= 0x61 && c <= 0x7A) ||
  (c >= 0x370 && c <= 0x3FF) || (c >= 0x2070 && c <= 0x209F) || (c >= 0x2100 && c <= 0x214F) || c === 0xB2 || c === 0xB3 || c === 0xB9;
const OPENING = new Set([0x28, 0x5B, 0x7B]), CLOSING = new Set([0x29, 0x5D, 0x7D]);     // ( [ {  and  ) ] }
const FENCE = new Set([DOLLAR, 0x7C, 0x2016]);               // $ | ‖ : a formula's dollar, a bar, a double bar
const letter = (c) => (c >= 0x41 && c <= 0x5A) || (c >= 0x61 && c <= 0x7A);

/** Whether a run of `n` stars here closes the emphasis of one word: the last delimiter is a run of n stars that can
 *  only open, and one word without white space, or one formula, is all that stands between. */
function closesWord(state, n) {
  const d = state.delimiters[state.delimiters.length - 1];
  if (!d || d.marker !== 0x2A || d.length !== n || !d.open || d.close) return false;
  const since = state.tokens.length - 1 - d.token;
  if (since === 0) return state.pending !== '' && !/\s/.test(state.pending);
  return since === 1 && state.pending === '' && state.tokens[state.tokens.length - 1].type === 'math_inline';
}

/** `plain_marks`: marks that are not emphasis here; emphasis is written with stars around words.
 *  - An underscore never is: Lean's `?_` and `_`, a subscript outside dollars, a name.
 *  - Stars between two factors are a product or a power: 2*3 + 4*5, 2**10, (a+b)*c, 2*(d+e). One star is a product
 *    beside a formula or a bar as well: $f$*$g$, |a|*b, ‖f‖*‖g‖, \(a\)*\(b\), x*\alpha. Stars that close the
 *    emphasis of one word are not a product: *n*th, **A**x, *f*(x), *$a$*$b$.
 *  - A star before a hyphen and a letter, neither after a factor nor closing the emphasis of one word, is a prefix:
 *    a *-homomorphism of C*-algebras.
 *  - Stars alone in brackets are a label or Lean's `simp [*]`: (*), (**), [*]. A star after ^ or _ is an index: C^*. */
function plainMarks(state, silent) {
  const src = state.src, start = state.pos, c = src.charCodeAt(start);
  if (c !== 0x5F && c !== 0x2A) return false;
  let pos = start;
  while (pos < state.posMax && src.charCodeAt(pos) === c) pos++;
  if (c === 0x2A) {
    const prev = start > 0 ? src.charCodeAt(start - 1) : SPACE, next = pos < state.posMax ? src.charCodeAt(pos) : SPACE;
    const then = pos + 1 < state.posMax ? src.charCodeAt(pos + 1) : SPACE, one = pos - start === 1;
    const ends = operand(prev) || prev === 0x27 || CLOSING.has(prev);
    const starts = operand(next) || OPENING.has(next);
    const product = (ends || (one && FENCE.has(prev))) &&
      (starts || (one && (FENCE.has(next) || (next === BACKSLASH && (then === 0x28 || letter(then))))));
    const prefix = one && next === 0x2D && letter(then) && !ends;
    const label = OPENING.has(prev) && CLOSING.has(next);
    if (!((product || prefix) && !closesWord(state, pos - start)) && !label && prev !== 0x5E && prev !== 0x5F) return false;
  }
  if (!silent) state.pending += src.slice(start, pos);
  state.pos = pos;
  return true;
}

// ---------------------------------------------------------------------------------------------------------------
// Block rules.

/** Walks src[pos, upto) the way the inline rules will (formulas, code spans, escapes), calling `each(start, m)` for
 *  every formula, and returns [where it stopped, the end of a formula that starts before `upto` and ends after it,
 *  or -1]. A formula may end anywhere up to `max`; a code span ends before `upto`. */
function walk(src, pos, upto, max, memo, each) {
  while (pos < upto) {
    const c = src.charCodeAt(pos);
    if (c !== DOLLAR && c !== BACKSLASH && c !== BACKTICK) { pos++; continue; }
    if (c === BACKTICK) {
      let n = 1;
      while (src.charCodeAt(pos + n) === BACKTICK) n++;
      let q = pos + n, found = -1;
      while (q < upto) {                                   // the closing run: as many backticks, before the end
        q = src.indexOf('`', q);
        if (q < 0 || q >= upto) break;
        let k = 1;
        while (src.charCodeAt(q + k) === BACKTICK) k++;
        if (k === n) { found = q + k; break; }
        q += k;
      }
      pos = found < 0 ? pos + n : found;
      continue;
    }
    const m = mathAt(src, pos, max, memo);
    if (m) {
      if (m.end > upto) return [pos, m.end];
      if (each) each(pos, m);
      pos = m.end;
    } else if (c === BACKSLASH && PUNCT.has(src[pos + 1])) pos += 2;
    else pos += 1;
  }
  return [pos, -1];
}

/** `paragraph`, as markdown-it's, except that a paragraph does not end inside a formula: a line of a displayed
 *  formula that looks like a list item, a heading, a rule, a quote or a table, or is blank, stays in it. */
function paragraph(state, startLine, endLine) {
  const terminators = state.md.block.ruler.getRules('paragraph');
  const oldParentType = state.parentType;
  const memo = memoOf(state), max = state.eMarks[endLine - 1];
  let scanned = state.bMarks[startLine] + state.tShift[startLine];
  let nextLine = startLine + 1;
  state.parentType = 'paragraph';
  for (; nextLine < endLine; nextLine++) {
    let ends = state.isEmpty(nextLine);
    if (!ends) {
      if (state.sCount[nextLine] - state.blkIndent > 3) continue;
      if (state.sCount[nextLine] < 0) continue;
      for (let i = 0; i < terminators.length && !ends; i++) ends = terminators[i](state, nextLine, endLine, true);
      if (!ends) continue;
    }
    const [at, end] = walk(state.src, scanned, state.eMarks[nextLine - 1], max, memo, null);
    scanned = at;
    if (end < 0) break;
    while (state.eMarks[nextLine] < end) nextLine++;       // the line the formula ends on; the loop goes on after it
  }
  const content = state.getLines(startLine, nextLine, state.blkIndent, false).trim();
  state.line = nextLine;
  const open = state.push('paragraph_open', 'p', 1);
  open.map = [startLine, state.line];
  const inline = state.push('inline', '', 0);
  inline.content = content;
  inline.map = [startLine, state.line];
  inline.children = [];
  state.push('paragraph_close', 'p', -1);
  state.parentType = oldParentType;
  return true;
}

const MASK = '\uE000';       // stands for a bar inside a formula while the table rule splits a row into cells

/** The source with every `|` inside a formula of one line replaced by MASK (same length, so line marks hold). */
function masked(state) {
  if (state.mathMasked !== undefined) return state.mathMasked;
  const src = state.src;
  if (!src.includes('|') || src.includes(MASK)) return (state.mathMasked = null);
  const memo = Object.create(null);
  let out = '', done = 0, pos = 0;
  const each = (start, m) => {
    const body = src.slice(start, m.end);
    if (!body.includes('|')) return;
    out += src.slice(done, start) + body.split('|').join(MASK);
    done = m.end;
  };
  for (let bar = src.indexOf('|'); bar >= 0; bar = src.indexOf('|', pos)) {       // each line with a bar, once
    pos = src.lastIndexOf('\n', bar) + 1;
    let eol = src.indexOf('\n', bar);
    if (eol < 0) eol = src.length;
    walk(src, pos, eol, eol, memo, each);                  // max = eol: a row is one line
    pos = eol + 1;
  }
  return (state.mathMasked = done ? out + src.slice(done) : null);
}

/** `table`, as markdown-it's, except that a bar inside a formula does not end a cell ($|x|$, $\|v\|$). */
function tableWith(stock) {
  return function table(state, startLine, endLine, silent) {
    const mask = masked(state);
    if (mask === null) return stock(state, startLine, endLine, silent);
    const src = state.src, from = state.tokens.length;
    state.src = mask;
    let ok;
    try { ok = stock(state, startLine, endLine, silent); } finally { state.src = src; }
    for (let i = from; i < state.tokens.length; i++) {
      const t = state.tokens[i];
      if (t.type === 'inline' && t.content.includes(MASK)) t.content = t.content.split(MASK).join('|');
    }
    return ok;
  };
}

/** `fence`, backticks only: a line of tildes is a traceback's underline far more often than a fence. */
function fenceWith(stock) {
  return function fence(state, startLine, endLine, silent) {
    if (state.src.charCodeAt(state.bMarks[startLine] + state.tShift[startLine]) !== BACKTICK) return false;
    return stock(state, startLine, endLine, silent);
  };
}

// ---------------------------------------------------------------------------------------------------------------
// The parser: one instance, built when the module loads.

const OPTIONS = { html: false, xhtmlOut: false, breaks: true, linkify: false, typographer: false, maxNesting: 100 };
const RULES = {
  core: ['normalize', 'block', 'inline'],                    // not text_join: text_special stays apart
  block: ['table', 'fence', 'blockquote', 'hr', 'list', 'heading', 'paragraph'],
  inline: ['text', 'newline', 'escape', 'backticks', 'emphasis', 'link', 'autolink', 'entity'],   // and math, textcmd, plain_marks, added below
  inline2: ['balance_pairs', 'emphasis', 'fragments_join'],
};

/** Only these may be a link's address; anything else leaves the link as the text it was written as. */
const validateLink = (url) => /^(?:https?:\/\/|mailto:)/i.test(String(url).trim());

/** A rule's function, by the public API: in the `zero` preset with one rule enabled it is the first of its chain. */
const stockBlock = (name) => new MarkdownIt('zero').enable(name).block.ruler.getRules('')[0];

function parser() {
  const md = new MarkdownIt('zero', OPTIONS);
  md.core.ruler.enableOnly(RULES.core);
  md.block.ruler.enableOnly(RULES.block);
  md.inline.ruler.enableOnly(RULES.inline);
  md.inline.ruler2.enableOnly(RULES.inline2);
  md.validateLink = validateLink;
  md.inline.ruler.at('escape', escape);
  md.inline.ruler.before('escape', 'math', math);            // before escape, backticks and emphasis
  md.inline.ruler.after('math', 'textcmd', textcmd);
  md.inline.ruler.before('emphasis', 'plain_marks', plainMarks);
  md.inline.ruler.after('autolink', 'bare_link', bareLink);
  md.block.ruler.at('paragraph', paragraph);
  md.block.ruler.at('table', tableWith(stockBlock('table')), { alt: ['paragraph', 'reference'] });
  md.block.ruler.at('fence', fenceWith(stockBlock('fence')), { alt: ['paragraph', 'reference', 'blockquote', 'list'] });
  return md;
}
const md = parser();

/** markdown-it's tokens for free prose: paragraphs, headings, lists, quotes, fenced code, tables, rules. */
export function blockTokens(text) {
  return md.parse(String(text ?? ''), {});
}

/** markdown-it's inline tokens for one field of a record: no block is read, a newline is a line break. */
export function inlineTokens(text) {
  const tokens = md.parseInline(String(text ?? ''), {});
  return (tokens[0] && tokens[0].children) || [];
}

const ALIGN = /^text-align:(left|center|right)$/;
const aligned = (t) => { const m = ALIGN.exec(t.attrGet('style') || ''); return m ? m[1] : null; };
const WITH_CONTENT = new Set(['text', 'text_special', 'code_inline', 'math_inline', 'math_display']);

/** A token stream as a list of strings, one per token: the form of tests/fixtures/prose/tokens.json, which the
 *  server's parser produces too. An `inline` token is replaced by its children and an empty text is left out. A token
 *  is its type, followed by what the page shows of it: the content as JSON (text, text_special, code_inline,
 *  math_inline, math_display, fence; a fence with a language is `fence:<info>`), a heading's tag, a list's `start=`,
 *  a link's address, a cell's alignment, `hidden` on a tight list's paragraph, a text command's name. */
export function compact(tokens) {
  const out = [];
  for (const t of tokens || []) {
    if (t.type === 'inline') out.push(...compact(t.children));
    else if (t.type === 'text' && !t.content) continue;
    else if (WITH_CONTENT.has(t.type)) out.push(`${t.type} ${JSON.stringify(t.content)}`);
    else if (t.type === 'fence') out.push(`fence${t.info.trim() ? ':' + t.info.trim() : ''} ${JSON.stringify(t.content)}`);
    else if (t.type === 'heading_open') out.push(`heading_open ${t.tag}`);
    else if (t.type === 'ordered_list_open') out.push(t.attrGet('start') != null ? `ordered_list_open start=${t.attrGet('start')}` : t.type);
    else if (t.type === 'link_open') out.push(`link_open ${t.attrGet('href') || ''}`);
    else if (t.type === 'th_open' || t.type === 'td_open') out.push(aligned(t) ? `${t.type} ${aligned(t)}` : t.type);
    else if (t.type === 'paragraph_open') out.push(t.hidden ? 'paragraph_open hidden' : t.type);
    else if (t.type === 'textcmd_open') out.push(`textcmd_open ${t.info}`);
    else out.push(t.type);
  }
  return out;
}

// ---------------------------------------------------------------------------------------------------------------
// The DOM, built from the tokens against an allowlist (R-287): the elements below and no other, no attribute but the
// ones set here, never a style, never markup read from the text.

function el(tag, cls) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  return e;
}

/** A heading is a div with the heading's role: the interface's own rules for h2, h3 and h4 do not reach it. */
function heading(t) {
  const n = Math.min(6, Math.max(1, Number(String(t.tag).slice(1)) || 1));
  const e = el('div', `md-h md-h${n}`);
  e.setAttribute('role', 'heading');
  e.setAttribute('aria-level', String(n));
  return e;
}

function orderedList(t) {
  const e = el('ol');
  const start = t.attrGet('start');
  if (/^\d{1,9}$/.test(start || '')) e.setAttribute('start', start);
  return e;
}

const cell = (tag) => (t) => el(tag, aligned(t) ? `md-${aligned(t)}` : null);

/** A link, when its address is one a link may have, checked again here and as the browser reads it; else null, and
 *  the link's text is shown without an address. Its title is its address, never a title out of the text. */
function link(t) {
  const href = t.attrGet('href');
  if (!href || !validateLink(href)) return null;
  const a = el('a', 'md-link');
  a.href = href;
  if (!['http:', 'https:', 'mailto:'].includes(a.protocol)) return null;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  a.title = a.href;
  return a;
}

/** Where a finished link leads, to stand after it: the host of its address (of a mailto, the address), in brackets.
 *  Null when the link's text is its address. The text is the model's and may name another place, and a tablet has no
 *  pointer to hover with. */
function leadsTo(a) {
  const text = a.textContent.trim();
  for (const written of [text, 'mailto:' + text]) {
    try { if (new URL(written).href === a.href) return null; } catch (_) { /* not an address */ }
  }
  const e = el('span', 'md-link-host');
  e.textContent = ` (${a.protocol === 'mailto:' ? a.pathname : a.hostname})`;
  return e;
}

const TEXTCMD = new Set(['b', 'i', 'u', 'code', 'span']);

// What opens an element, by token type; null opens none, and the children go where the token stands (a tight list's
// paragraph, a refused link). The token `<name>_close` closes it.
const OPEN = {
  paragraph_open: (t) => (t.hidden ? null : el('p')),
  heading_open: heading,
  bullet_list_open: () => el('ul'),
  ordered_list_open: orderedList,
  list_item_open: () => el('li'),
  blockquote_open: () => el('blockquote', 'md-quote'),       // not .passage, which is a verbatim passage's
  table_open: () => el('table', 'md-table'),
  thead_open: () => el('thead'),
  tbody_open: () => el('tbody'),
  tr_open: () => el('tr'),
  th_open: cell('th'),
  td_open: cell('td'),
  em_open: () => el('em'),
  strong_open: () => el('strong'),
  link_open: link,
  textcmd_open: (t) => el(TEXTCMD.has(t.tag) ? t.tag : 'span'),
};

function fence(t) {
  const pre = el('pre', 'md-code'), code = el('code');
  const lang = t.info.trim().split(/\s+/)[0];
  if (lang) pre.dataset.lang = lang;
  code.textContent = t.content;
  pre.append(code);
  return pre;
}

/** A Mathlib name inside a link is code without a link of its own: a link does not hold a link. */
const unlinked = (nodes) => nodes.map(n => (n.nodeType === 1 && n.tagName === 'A' ? n.firstChild : n));

/** The nodes of a token that opens nothing. One of a type not named here is shown as its text. */
function leaf(t, inLink) {
  switch (t.type) {
    case 'text': {
      if (inLink === 'address') return [document.createTextNode(t.content)];
      const nodes = bareNodes(t.content); return inLink ? unlinked(nodes) : nodes;
    }
    case 'text_special': return [document.createTextNode(t.content)];
    case 'softbreak': case 'hardbreak': return [el('br')];
    case 'code_inline': { const nodes = [leanName(t.content.trim())]; return inLink ? unlinked(nodes) : nodes; }
    case 'math_inline': return [formula(t.content, false)];
    case 'math_display': return [formula(t.content, true)];
    case 'hr': return [el('hr', 'md-rule')];
    case 'fence': return [fence(t)];
    default: {
      const text = t.content || (t.children || []).map(c => c.content || '').join('');
      return text ? [document.createTextNode(text)] : [];
    }
  }
}

/** The DOM nodes of a token stream. */
function build(tokens) {
  const root = [];
  // [the element the children go to, or null for `root`; whether inside a link; the link this token opened, or null]
  const stack = [];
  const top = () => (stack.length ? stack[stack.length - 1] : [null, false]);
  const put = (nodes) => { const at = top()[0]; for (const n of nodes) { if (at) at.append(n); else root.push(n); } };
  const each = (list) => {
    for (const t of list) {
      if (t.type === 'inline') {
        const depth = stack.length;
        each(t.children || []);
        stack.length = depth;                                // an inline token's children open and close among themselves
      } else if (own(OPEN, t.type)) {
        const [at, inLink] = top();
        const e = OPEN[t.type](t);
        if (e) put([e]);
        const a = t.type === 'link_open' ? e : null;
        // an address shown as its own text (an autolink, a bare address) is that text, never typeset
        stack.push([e || at, a && t.info === 'auto' ? 'address' : inLink || !!a, a]);
      } else if (t.type.endsWith('_close') && own(OPEN, t.type.slice(0, -6) + '_open')) {
        const closed = stack.pop();
        const host = closed && closed[2] ? leadsTo(closed[2]) : null;
        if (host) put([host]);
      } else put(leaf(t, top()[1]));
    }
  };
  each(tokens);
  return root;
}

/** A build that fails does not blank the page: the text is shown as client/math.js reads it, and as it was written
 *  when that fails too. */
function nodes(text, tokens) {
  try { return build(tokens(text)); } catch (_) {
    try { return mathNodes(text); } catch (_) { return [document.createTextNode(String(text ?? ''))]; }
  }
}

/** DOM nodes for free prose (BLOCK). */
export function proseNodes(text) {
  return nodes(text, blockTokens);
}

/** DOM nodes for one field of a record (INLINE). */
export function inlineNodes(text) {
  return nodes(text, inlineTokens);
}

function fill(e, list) {
  e.replaceChildren();
  for (const n of list) e.append(n);
  return e;
}

/** Replace an element's content with the prose, read as BLOCK; the element takes the class `prose`, which the
 *  stylesheet's rules for paragraphs, lists and the rest hang on. */
export function setProse(e, text) {
  e.classList.add('prose');
  return fill(e, proseNodes(text));
}

/** Replace an element's content with the text, read as INLINE. */
export function setInline(e, text) {
  return fill(e, inlineNodes(text));
}

/** An element holding free prose; `tag` and `cls` as for margin.el, the class `prose` added. */
export function proseEl(tag, cls, text) {
  return setProse(el(tag, cls), text);
}

/** An element holding one field of a record; `tag` and `cls` as for margin.el. */
export function inlineEl(tag, cls, text) {
  return setInline(el(tag, cls), text);
}
