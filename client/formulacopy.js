// A formula copied from where the agents write it (doc/spec/2-page/typed-text-and-keys.md, R-99): a tap on a formula
// KaTeX set in a row, a reply or the Chair's conversation opens a small menu, "Put on the sheet" and "Copy LaTeX".
// Only a formula that set is offered (client/math.js keeps its source in `data-tex`); one that did not is shown as its
// source and is not a formula here, and prose is not copied. A formula inside a button or a link belongs to it. "Put on
// the sheet" is offered only once MathJax, which sets the sheet, has set the formula as well (client/typeset.js `sets`).

import { sets } from './typeset.js';

const MENU_GAP = 6;            // CSS px between the formula and the menu
// A displayed environment of its own (as a paper writes align*) set inside a formula: MathJax takes these only at the
// top of a displayed formula, and their inner forms anywhere.
const INNER = { align: 'aligned', 'align*': 'aligned', flalign: 'aligned', 'flalign*': 'aligned', alignat: 'alignedat', 'alignat*': 'alignedat',
  gather: 'gathered', 'gather*': 'gathered', multline: 'gathered', 'multline*': 'gathered', eqnarray: 'aligned', 'eqnarray*': 'aligned',
  equation: null, 'equation*': null };

/** The LaTeX of a formula as text that sets the same wherever it is pasted: between dollars, displayed or not. */
export function latexOf(span) {
  const tex = span.dataset.tex;
  return span.classList.contains('display') ? `$$${tex}$$` : `$${tex}$`;
}

/** The formula's TeX as one line that sets inside a formula: a newline is a space in TeX, and a displayed environment
 *  becomes its inner form (an equation, its body). */
export function sheetTexOf(tex) {
  let t = tex.replace(/\s*\n\s*/g, ' ').trim();
  const m = t.match(/^\\begin\{([a-z]+\*?)\}([\s\S]*)\\end\{\1\}$/);
  if (m && m[1] in INNER) t = INNER[m[1]] ? `\\begin{${INNER[m[1]]}}${m[2]}\\end{${INNER[m[1]]}}` : m[2].trim();
  return t;
}

/** What goes on the sheet for a formula: the text tool's source, one line, a displayed one set as displayed. */
export function sheetSourceOf(span) {
  const tex = sheetTexOf(span.dataset.tex);
  return span.classList.contains('display') ? `$\\displaystyle ${tex}$` : `$${tex}$`;
}

/** The formula a tap is on, or null: a span KaTeX set, with its source, not inside a button, a link or a summary. */
export function formulaAt(target) {
  const span = target && target.closest && target.closest('.math[data-tex]');
  if (!span || span.closest('button, a, summary, .formula-menu')) return null;
  return span;
}

export class FormulaCopy {
  /** roots: the elements whose formulas are offered; place(source): put it on the sheet at the pen's next tap. */
  constructor(roots, { place }) {
    this.place = place;
    this.menu = document.createElement('div');
    this.menu.className = 'formula-menu popover';
    this.menu.hidden = true;
    this.menu.setAttribute('role', 'menu');
    const button = (act, label) => {
      const b = document.createElement('button');
      b.dataset.act = act; b.textContent = label; b.setAttribute('role', 'menuitem');
      this.menu.append(b);
      return b;
    };
    button('place', 'Put on the sheet');
    button('copy', 'Copy LaTeX');
    this.note = document.createElement('span');
    this.note.className = 'formula-menu-note';
    this.menu.append(this.note);
    document.body.append(this.menu);
    this.span = null;
    this.menu.addEventListener('click', (e) => this.act(e));
    // in the capture phase: the tap is the formula's, not the row's beneath it
    for (const root of roots) if (root) root.addEventListener('click', (e) => this.tap(e), true);
    document.addEventListener('pointerdown', (e) => { if (!this.menu.hidden && !this.menu.contains(e.target) && !formulaAt(e.target)) this.close(); }, true);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !this.menu.hidden) this.close(); });
  }

  tap(e) {
    const span = formulaAt(e.target);
    if (!span) return;
    e.preventDefault();
    e.stopPropagation();
    if (this.span === span && !this.menu.hidden) { this.close(); return; }
    this.open(span);
  }

  open(span) {
    this.span = span;
    this.note.textContent = '';
    const place = this.menu.querySelector('[data-act="place"]');
    place.hidden = true;                     // until MathJax has set it: what does not set is not put on the sheet
    this.checking = sets(sheetSourceOf(span).slice(1, -1)).catch(() => false).then((ok) => {
      if (this.span !== span) return;
      place.hidden = !ok;
      if (!ok) this.note.textContent = 'the sheet cannot set this formula';
    });
    this.menu.hidden = false;
    const r = span.getBoundingClientRect(), m = this.menu.getBoundingClientRect();
    const below = r.bottom + MENU_GAP + m.height <= window.innerHeight;
    const left = Math.max(4, Math.min(r.left, window.innerWidth - m.width - 4));
    Object.assign(this.menu.style, { left: `${left}px`, top: `${below ? r.bottom + MENU_GAP : Math.max(4, r.top - MENU_GAP - m.height)}px` });
    this.menu.querySelector('[data-act="copy"]').focus({ preventScroll: true });
  }

  close() { this.menu.hidden = true; this.span = null; }

  async act(e) {
    const b = e.target.closest('button[data-act]');
    if (!b || !this.span) return;
    const span = this.span;
    if (b.dataset.act === 'place') { this.close(); this.place(sheetSourceOf(span)); return; }
    const text = latexOf(span);
    try {
      await navigator.clipboard.writeText(text);
      this.note.textContent = 'copied';
    } catch (_) {                      // no clipboard API here (a page not served over https): the old way
      const ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.append(ta); ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      this.note.textContent = ok ? 'copied' : 'the browser did not allow it';
    }
    this.copied = text;
  }
}
