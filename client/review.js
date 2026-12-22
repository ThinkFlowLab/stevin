/* The review of a change of signed meaning (doc/spec/3-statements/page-history-and-review.md, R-161): a screen of its
 * own, opened by Revise. On the left the rows as committed at the first clash, on the right the rows as the change makes
 * them, aligned row by row: a new definition with the signed row whose name it takes, a reached row with itself; rows that
 * keep their meaning folded to one line. The divider between the columns can be dragged; the wider column sets each row's
 * height, and a row in the narrower one that has more to show is partly hidden. The Chair's panel stays where it is (at
 * the bottom on a narrow screen). It ends in Accept or Cancel; there is no "Later". Signing goes definitions first.
 * The server keeps the change (server/review.py); this module shows it and sends the taps. */

import { proseEl, inlineEl } from './prose.js';

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

/** Lines of `a` not in `b`, for the marks of a diff. */
function changedLines(a, b) {
  const other = new Set((b || '').split('\n').map(l => l.trim()));
  return (a || '').split('\n').map(l => ({ text: l, changed: l.trim() !== '' && !other.has(l.trim()) }));
}

function leanBlock(text, against) {
  const pre = el('pre', 'lean');
  for (const { text: line, changed } of changedLines(text, against)) {
    const span = el('span', changed ? 'chg' : null, line + '\n');
    pre.append(span);
  }
  return pre;
}

const leanOf = (c) => {
  const st = (c && c.record && c.record.statement) || {};
  return st.definition ? (st.decl || '') : (st.lean || '');
};
const readbackOf = (c) => ((c && c.record && c.record.statement) || {}).readback || '';

/** A definition row as signed: what a change replaces is its signed Lean, not its newest (else the
 * left column shows the offer it is being replaced by). */
function asSigned(c) {
  const v = c && c.record && c.record.definition && c.record.definition.signed;
  if (!v) return c;
  return { ...c, record: { ...c.record, statement: { ...(c.record.statement || {}), definition: true, decl: v.decl || '', readback: v.readback || '' } } };
}

/** The pairs of the review: [{old, new, kind: 'definition' | 'reached' | 'added' | 'retired' | 'same'}], in the page's order. */
export function pairs(before, now, pending) {
  const was = new Map((before.claims || []).map(c => [c.id, c]));
  const is = new Map((now.claims || []).map(c => [c.id, c]));
  const clashes = pending.clashes || [];
  const takes = new Map(clashes.map(c => [c.claimId, c.signedClaimId]));
  const reached = new Set(pending.reach || []);
  const out = [];
  const used = new Set();
  const taken = new Set(clashes.map(c => c.signedClaimId));      // an old definition shows beside the new one that takes its name
  const order = [...(now.claims || [])].sort((a, b) => (a.place || 0) - (b.place || 0));
  for (const c of order) {
    if (takes.has(c.id)) {
      const old = asSigned(was.get(takes.get(c.id)) || is.get(takes.get(c.id)));
      out.push({ old, new: c, kind: 'definition' });
      used.add(takes.get(c.id)); used.add(c.id);
    } else if (reached.has(c.id)) {
      out.push({ old: was.get(c.id) || null, new: c, kind: 'reached' });
      used.add(c.id);
    } else if (!was.has(c.id)) {
      out.push({ old: null, new: c, kind: 'added' });
      used.add(c.id);
    } else if (!used.has(c.id) && !taken.has(c.id)) {
      out.push({ old: was.get(c.id), new: c, kind: 'same' });
      used.add(c.id);
    }
  }
  for (const c of before.claims || []) if (!used.has(c.id) && !is.has(c.id)) out.push({ old: c, new: null, kind: 'retired' });
  return out;
}

export class Review {
  constructor(root, ctx) {
    this.root = root;
    this.ctx = ctx;               // {board, page, branch, author, newId, send(ev) -> ack, fetchCommit(id) -> state, select(id)}
    this.before = null;
    this.now = null;
    this.split = 0.5;
    this.isOpen = false;
  }

  async open(state) {
    const p = state && state.pending;
    if (!p) return;
    if (!p.review) await this.ctx.send({ type: 'review', id: this.ctx.newId('rv'), board: this.ctx.board, page: this.ctx.page,
      author: this.ctx.author, t0: Date.now(), action: 'open' });
    this.before = p.commitId ? await this.ctx.fetchCommit(p.commitId) : { claims: [] };
    this.isOpen = true;
    document.body.classList.add('reviewing');
    if (this.ctx.openChair) this.ctx.openChair();          // the Chair at hand, with the change's conversation
    this.update(state);
  }

  close() {
    this.isOpen = false;
    this.root.hidden = true;
    document.body.classList.remove('reviewing');
  }

  update(state) {
    this.now = state;
    if (!this.isOpen) return;
    if (!state.pending) { this.close(); return; }         // accepted, reset, or every clashing row forgotten
    if (!state.pending.review) { this.close(); return; }  // cancelled (here or in another tab)
    this.render();
  }

  async act(action) {
    for (const b of this.root.querySelectorAll('.review-head button')) b.disabled = true;
    try {
      await this.ctx.send({ type: 'review', id: this.ctx.newId('rv'), board: this.ctx.board, page: this.ctx.page, author: this.ctx.author,
        t0: Date.now(), action });
      this.close();
    } catch (err) {
      for (const b of this.root.querySelectorAll('.review-head button')) b.disabled = false;
      this.root.querySelector('.review-head .say').textContent = `✗ ${err.message}`;
    }
  }

  signed(c) {
    if (!c) return false;
    if (c.kind === 'definition') {
      const v = (c.record || {}).definition || {};
      return !!(v.signed && v.signed.statementId === c.statementId);
    }
    return !!(c.signedStatementId && c.signedStatementId === c.statementId);
  }

  /** Definitions first: a row's Sign waits until every changed definition it reaches is signed. */
  waitsOn(c) {
    const st = (c.record || {}).statement || {};
    const rows = new Map((this.now.claims || []).map(x => [x.id, x]));
    return (st.defs || []).map(d => rows.get(d.claimId)).filter(x => x && !this.signed(x)).map(x => x.ref || x.short);
  }

  render() {
    const r = this.root;
    const p = this.now.pending;
    r.hidden = false;
    r.replaceChildren();
    const head = el('div', 'review-head');
    const names = (p.names || []).map(n => `\`${n}\``).join(', ');
    head.append(el('h3', null, `Review · the change of ${names}`));
    const eqs = (p.equivalences || []).map(e => {
      const c = (p.clashes || []).find(x => x.statementId === e.new);
      return `${c ? c.name : '?'}: ${e.tier}${e.tier === 'rfl' ? ', equal by rfl' : e.tier === 'proved' ? ', proved equivalent' : ''}`;
    });
    head.append(el('span', 'say', eqs.length ? eqs.join(' · ') : 'comparing the old and the new definitions'));
    const accept = el('button', 'primary', 'Accept');
    accept.title = 'commit the change: the old definition retired, signatures carried where the kernel showed the definitions equal';
    accept.addEventListener('click', () => this.act('accept'));
    const rivals = {};                       // a name two rows of the change define anew: Accept waits
    for (const c of p.clashes || []) (rivals[c.name] = rivals[c.name] || new Set()).add(c.ref);
    const two = Object.entries(rivals).filter(([, r]) => r.size > 1);
    const rows = new Map((this.now.claims || []).map(x => [x.id, x]));
    const unsigned = [...new Set((p.clashes || []).filter(c => {          // Accept signs nothing
      const v = ((rows.get(c.claimId) || {}).record || {}).definition || {};
      return !(v.signed && v.signed.statementId === c.statementId);
    }).map(c => c.ref))];
    if (two.length) {
      accept.disabled = true;
      accept.title = two.map(([n, r]) => `\`${n}\` has ${r.size} new definitions (${[...r].join(', ')}): forget the one you do not want first`).join('; ');
      head.querySelector('.say').textContent += ` · ${accept.title}`;
    } else if (unsigned.length) {
      accept.disabled = true;
      accept.title = `sign ${unsigned.join(', ')} first: Accept signs nothing`;
      head.querySelector('.say').textContent += ` · ${accept.title}`;
    }
    const cancel = el('button', null, 'Cancel');
    cancel.title = 'back to the pending page; the change is kept';
    cancel.addEventListener('click', () => this.act('cancel'));
    head.append(accept, cancel);
    r.append(head);
    const grid = el('div', 'review-grid');
    grid.style.gridTemplateColumns = `${this.split}fr 8px ${1 - this.split}fr`;
    grid.append(el('div', 'col-head', 'as committed'), el('div', 'divider-head'), el('div', 'col-head', 'as the change makes it'));
    const folded = [];
    for (const pr of pairs(this.before || { claims: [] }, this.now, p)) {
      if (pr.kind === 'same') { folded.push(pr); continue; }
      const left = this.cell(pr.old, pr.new, false, pr.kind);
      const div = el('div', 'divider');
      div.addEventListener('pointerdown', (e) => this.drag(e, grid));
      const right = this.cell(pr.new, pr.old, true, pr.kind);
      grid.append(left, div, right);
    }
    r.append(grid);
    if (folded.length) {
      const f = el('div', 'review-same small');
      f.textContent = folded.map(pr => `${pr.new.ref || pr.new.short} · unchanged${(pr.new.marks || []).filter(m => m !== 'open').length ? ` · ${pr.new.marks.join(', ')} carries over` : ''}`).join('   ·   ');
      r.append(f);
    }
    requestAnimationFrame(() => this.heights(grid));
  }

  cell(c, other, right, kind) {
    const d = el('div', `cell ${right ? 'new' : 'old'} ${kind}`);
    if (!c) { d.append(el('div', 'small', right ? 'retired' : 'new in the change')); return d; }
    d.append(el('div', 'ref', `${c.ref || c.short} · ${c.kind || 'claim'}${kind === 'definition' && right ? ' · replaces ' + (other ? other.ref || other.short : '') : ''}`));
    if (readbackOf(c)) d.append(proseEl('div', 'readback-text', readbackOf(c)));
    else d.append(inlineEl('p', null, c.prose || ''));
    if (leanOf(c)) d.append(leanBlock(leanOf(c), leanOf(other)));
    if (!right) return d;
    if (kind === 'definition') this.why(d, c);
    const notes = ((c.record || {}).notes || []).filter(n => n.lane === 'review' || n.lane === 'formal');
    if (notes.length) {
      const n = notes[notes.length - 1];
      d.append(el('div', 'small busy', `${n.text} · ${Math.max(0, Math.round((Date.now() - (n.t0 || Date.now())) / 1000))} s`));
    }
    const cert = (c.record || {}).certificate;
    if (cert && cert.statementId === c.statementId && (c.record || {}).statement && !(c.marks || []).includes('proved'))
      d.append(el('div', 'small', 'the old proof goes through against this statement: proved once it is signed'));
    if (c.statementId && !this.signed(c)) {
      const wait = c.kind === 'definition' ? [] : this.waitsOn(c);
      const sign = el('button', 'primary', c.kind === 'definition' ? 'Sign definition' : 'Sign');
      if (wait.length) { sign.disabled = true; sign.title = `after you sign ${wait.join(', ')}`; }
      sign.addEventListener('click', async () => {
        sign.disabled = true;
        try {
          await this.ctx.send({ type: 'signature', id: this.ctx.newId('sg'), board: this.ctx.board, page: this.ctx.page, author: this.ctx.author,
            t0: Date.now(), claimId: c.id, statementId: c.statementId, signer: this.ctx.author });
        } catch (err) { sign.disabled = false; d.append(el('div', 'ind no', `✗ ${err.message}`)); }
      });
      d.append(sign);
    } else if (c.statementId) d.append(el('div', 'small ok', 'signed'));
    return d;
  }

  /** Why a definition is proposed, and what the review found of it against the signed one. */
  why(d, c) {
    const st = (c.record || {}).statement || {};
    const rows = new Map((this.now.claims || []).map(x => [x.id, x]));
    const refOf = (id) => { const x = rows.get(id); return x ? (x.ref || x.short) : 'a row no longer on the page'; };
    const clash = ((this.now.pending || {}).clashes || []).find(x => x.claimId === c.id) || {};
    const name = clash.name ? `\`${clash.name}\`` : 'its name';
    let text;
    if (st.offerOf) text = `offered by the statement of ${refOf(st.offerOf.claimId)}, which you tapped: ${st.why || 'no reason given'}`;
    else if (st.proposedWith && clash.signedClaimId !== c.id)
      text = `proposed by the statement of ${refOf(st.proposedWith)}; it declares ${name}, which ${clash.signedRef || 'a signed row'} declares otherwise` +
        (st.why ? `: ${st.why}` : ' (no reason given: the two were formalised at the same time)');
    else if (clash.signedClaimId === c.id) text = `this row formalised again (Re-formalize)${st.why ? `: ${st.why}` : ''}`;
    else text = `it declares ${name}, which ${clash.signedRef || 'a signed row'} declares otherwise${st.why ? `: ${st.why}` : ''}`;
    d.append(el('div', 'small why', `Why: ${text}`));
    const eq = [...((this.now.pending || {}).equivalences || [])].reverse().find(e => e.claimId === c.id && e.new === c.statementId);
    if (!eq) { d.append(el('div', 'small busy', 'comparing it with the signed one')); return; }
    const said = { same: 'the same term as the signed one', rfl: 'equal to the signed one by rfl', proved: 'proved equal to the signed one',
      'not equivalent': 'not equivalent to the signed one', unknown: 'not shown equal or different', failed: 'the comparison failed',
      running: 'comparing it with the signed one' }[eq.tier] || eq.tier;
    const how = eq.tier === 'failed' ? (eq.how || '').split(':')[0] : (eq.how || '');     // not the compiler's raw log
    d.append(el('div', `small ${['same', 'rfl', 'proved'].includes(eq.tier) ? 'ok' : 'no'}`, `${said}${how ? ` · ${how.slice(0, 400)}` : ''}`));
  }

  /** The wider column sets each row's height: both cells of a pair take its height, the narrower one clipped and
   * faded at its foot. At an even split neither is narrower and the taller sets it (else the
   * right column's lines under the Lean are cut off at the left's height). */
  heights(grid) {
    const cells = [...grid.querySelectorAll('.cell')];
    const even = Math.abs(this.split - 0.5) < 0.02;
    for (let i = 0; i + 1 < cells.length; i += 2) {
      const [a, b] = [cells[i], cells[i + 1]];
      a.style.height = b.style.height = 'auto';
      const h = even ? Math.max(a.scrollHeight, b.scrollHeight) : (this.split > 0.5 ? a : b).scrollHeight;
      a.style.height = b.style.height = `${h}px`;
      for (const c of [a, b]) c.classList.toggle('clipped', c.scrollHeight > h + 1);
    }
  }

  drag(e, grid) {
    e.preventDefault();
    const box = grid.getBoundingClientRect();
    const move = (ev) => {
      this.split = Math.min(0.85, Math.max(0.15, (ev.clientX - box.left) / box.width));
      grid.style.gridTemplateColumns = `${this.split}fr 8px ${1 - this.split}fr`;
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      this.heights(grid);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  }
}
