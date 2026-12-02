/* The preamble indicator in a statement's detail and in the plan's panel (R-12: the declarations a preamble adds beyond
 * Mathlib are zero or each listed). Three states: ✓ for none; a neutral ⓘ for listed declarations, to be read before
 * signing, each with its whole Lean; ✗ only for what the rule refuses, an axiom: listed declarations show ✗ when one of
 * them is an axiom, ⓘ otherwise. */

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

export function preambleState(st) {
  const n = st.preambleDecls || 0;
  if (n === 0) return 'ok';
  const lean = st.preambleLean || st.preambleList || [];
  return lean.some(d => /^\s*(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable)\s+)*axiom\b/.test(d)) ? 'no' : 'listed';
}

export function preambleIndicator(st) {
  const n = st.preambleDecls || 0;
  // a statement declares nothing of its own: its definitions are the page's rows (R-12 amended, R-155)
  if (st.defs && !n) return el('div', 'ind ok', `✓ Preamble: nothing beyond Mathlib and the page's definitions${st.defs.length ? '' : ' (it uses none)'}`);
  const state = preambleState(st);
  const decls = `${n} declaration${n === 1 ? '' : 's'} beyond Mathlib`;
  if (state === 'ok') return el('div', 'ind ok', `✓ Preamble: ${decls}`);
  const d = el('div', `ind ${state}`, state === 'no'
    ? `✗ Preamble: ${decls}, an axiom among them: refused`
    : `ⓘ Preamble: ${decls}, listed: read them before signing`);
  const full = st.preambleLean && st.preambleLean.length ? st.preambleLean : (st.preambleList || []);
  if (full.length) {
    const pre = el('pre', 'preamble', full.join('\n\n'));
    d.append(pre);
  }
  return d;
}
