// The page's history and a reviewed change on the real page (doc/spec/3-statements/page-history-and-review.md): Commit
// with a tag from the history panel; then a signed definition changed through a clash, written as the agents write it:
// the pending frame and bar, Prove held on the row that uses it, Revise opening the review with old beside new, Cancel
// back to the pending page with the change kept, the new definition signed in the review and Accept, after which
// nothing is pending.
import { waitFor, run, eq, serverState, barKeepsThePage, driverProtocols } from './drive.js';

const q = new URLSearchParams(location.search);
const board = q.get('board'), page = q.get('page');
const R_OLD = 'def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n';
const R_NEW = 'def r (n : ℕ) : Prop := ∃ a : ℕ, a * a = n ∧ 0 < n';
const lean = (decl, body = '') => `import Mathlib\n\nnamespace Page\n\n-- page definition r\nnoncomputable section\n${decl}\nend\n\n${body ? `-- the statement\n${body}\n\n` : ''}end Page\n`;

function agents() {                          // a socket as the agents' driver has, from this machine
  const ws = new WebSocket(`ws://${location.host}/ws?board=${board}&page=${page}&author=agents`, driverProtocols());
  const acks = new Map();
  ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && acks.has(d.id)) { acks.get(d.id)(d); acks.delete(d.id); } };
  const open = new Promise((r) => { ws.onopen = r; });
  return { open, send: (ev) => new Promise((r) => { acks.set(ev.id, r); ws.send(JSON.stringify({ board, page, author: 'agents', t0: Date.now(), ...ev })); }) };
}
const mine = (stevin, ev) => stevin.link.send({ board, page, author: 'w', t0: Date.now(), ...ev });
const def = (cid, sid, decl, h) => ({ type: 'statement', id: sid, claimId: cid, name: 'DRV1', theorem: '', definition: true, decl, decls: ['r'],
  hashes: { r: `v4:${h}` }, uses: { r: [] }, lean: lean(decl), readback: `the definition ${h}`, version: 1 });

export default async function (stevin) {
  const ag = agents();
  await run([
    ['the_page_connects', async () => { await waitFor(() => stevin.link.state === 'open', 'the link'); await ag.open; }],
    ['commit_with_a_tag_from_the_history', async () => {
      await mine(stevin, { type: 'stroke', id: 's1', pointerId: 1, pointerType: 'pen', tool: 'pen', colour: 'graphite',
        points: [[100, 100, 0.5, 0, 0, 0], [140, 120, 0.5, 0, 0, 16]] });
      document.getElementById('page-history').click();
      const pop = document.getElementById('history');
      await waitFor(() => !pop.hidden && pop.querySelector('.commit-form'), 'the panel');
      pop.querySelector('.commit-form input').value = 'one stroke';
      pop.querySelector('.commit-form button').click();
      await waitFor(() => /one stroke/.test(pop.textContent), 'the tagged commit in the panel');
      const s = await serverState();
      eq(s.history.branches[0].commits[0].tag.phrase, 'one stroke', 'the tag on the server');
    }],
    ['a_clash_makes_the_page_pending_and_holds_prove', async () => {
      for (const ev of [
        { type: 'claim', id: 'cd1', strokeIds: ['s1'], short: 'radius', prose: 'Let r …', kind: 'definition', defines: 'r', symbols: {}, dependsOn: [] },
        def('cd1', 'st-d1', R_OLD, 1),
        { type: 'claim', id: 'c1', strokeIds: ['s1'], short: 'four', prose: '4 is r', kind: 'claim', buttons: ['formalise', 'prove'], symbols: {}, dependsOn: [] },
        { type: 'statement', id: 'st-c1', claimId: 'c1', name: 'CFourV1', theorem: 'claim_four', readback: '4 is r', lean: lean(R_OLD, 'theorem claim_four : r 4 := by\n  sorry'),
          defs: [{ claimId: 'cd1', statementId: 'st-d1' }], reach: ['r'], uses: ['r'] }]) {
        const a = await ag.send(ev);
        if (a.type !== 'ack') throw new Error(`${ev.id}: ${a.reason}`);
      }
      await mine(stevin, { type: 'signature', id: 'sg1', claimId: 'cd1', statementId: 'st-d1', signer: 'w' });
      await mine(stevin, { type: 'signature', id: 'sg2', claimId: 'c1', statementId: 'st-c1', signer: 'w' });
      await ag.send({ type: 'claim', id: 'cd2', strokeIds: ['s1'], short: 'radius-2', prose: 'Let r … and n > 0', kind: 'definition', defines: 'r', symbols: {}, dependsOn: [] });
      await ag.send(def('cd2', 'st-d2', R_NEW, 2));
      const bar = document.getElementById('pending-bar');
      await waitFor(() => !bar.hidden, 'the pending bar');
      if (!/pending: `r` has two definitions/.test(bar.textContent)) throw new Error(bar.textContent);
      if (document.getElementById('pending-frame').hidden) throw new Error('no frame round the page');
      barKeepsThePage(bar);
      const c1 = (await serverState()).claims.find((c) => c.id === 'c1');
      if (!c1 || !c1.record.held) throw new Error('c1 is not held');
      const refused = await mine(stevin, { type: 'request', id: 'rq-p', claimId: 'c1', verb: 'prove' }).then(() => null, (e) => e.message);
      if (!refused || !/held/.test(refused)) throw new Error(`prove was not held: ${refused}`);
    }],
    ['revise_opens_the_review_and_cancel_keeps_the_change', async () => {
      document.querySelector('#pending-bar button').click();
      const r = document.getElementById('review');
      await waitFor(() => !r.hidden && r.querySelector('.cell'), 'the review screen');
      const cells = [...r.querySelectorAll('.cell')].map((c) => c.textContent);
      if (!cells.some((t) => /d2 · definition · replaces d1/.test(t))) throw new Error(cells.join(' | '));
      if (!r.querySelector('pre.lean .chg')) throw new Error('no line marked changed');
      const ink = await mine(stevin, { type: 'stroke', id: 's2', pointerId: 1, pointerType: 'pen', tool: 'pen', colour: 'graphite',
        points: [[300, 100, 0.5, 0, 0, 0], [340, 120, 0.5, 0, 0, 16]] }).then(() => null, (e) => e.message);
      if (!ink || !/read-only/.test(ink)) throw new Error(`ink while reviewing: ${ink}`);
      [...r.querySelectorAll('.review-head button')].find((b) => b.textContent === 'Cancel').click();
      await waitFor(() => r.hidden, 'the review to close');
      const s = await serverState();
      if (!s.pending || s.pending.review) throw new Error('the change was not kept');
    }],
    ['sign_in_the_review_and_accept', async () => {
      document.querySelector('#pending-bar button').click();
      const r = document.getElementById('review');
      await waitFor(() => !r.hidden && r.querySelector('.cell.new button.primary'), 'the review again');
      r.querySelector('.cell.new button.primary').click();             // Sign definition, on the new r
      // Accept waits for the signature (Accept signs nothing), then is offered
      const accept = () => [...r.querySelectorAll('.review-head button')].find((b) => b.textContent === 'Accept');
      await waitFor(() => accept() && !accept().disabled, 'Accept once the new r is signed');
      accept().click();
      await waitFor(() => r.hidden, 'the review to close');
      await waitFor(() => document.getElementById('pending-bar').hidden, 'the pending bar to go');
      const s = await serverState();
      eq(s.pending, null, 'nothing pending');
      if (s.claims.some((c) => c.id === 'cd1')) throw new Error('d1 not retired');
      eq(s.history.branches[0].commits.length, 3, 'the commits: the tagged one, before and after the change');
    }],
  ]);
}
