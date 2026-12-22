// The margin's edits under undo and redo, and outputs written with definitions changed since: drag a row by
// its handle, undo and redo the order; adopt a step, undo and redo it; forget a research report by its bin, undo and
// redo it; forget the definition an answer was written with,
// see the answer folded as outdated and the row's "Bring up to date" ask Ideas again. Rows and the answer come on a second
// socket as the agents, since the browser may not send them.
import { drag, line, waitFor, serverState, run, eq, driverProtocols } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  let agent = null, acked = null;
  const asAgents = async (ev) => {
    acked = null;
    if (!agent) {
      agent = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?board=${B}&page=${P}&author=agents`, driverProtocols());
      agent.onmessage = (m) => { const d = JSON.parse(m.data); if ((d.type === 'ack' || d.type === 'error') && d.id) acked = d; };
      await waitFor(() => agent.readyState === 1, 'the agents socket');
    }
    agent.send(JSON.stringify({ board: B, page: P, t0: Date.now(), ...ev }));
    await waitFor(() => acked && acked.id === ev.id, `the ack of ${ev.id}`);
    if (acked.type !== 'ack') throw new Error(`${ev.id}: ${acked.reason}`);
    return acked;
  };
  const keys = () => [...document.querySelectorAll('#claims > li')].map(li => li.dataset.key).filter(Boolean);
  const li = (id) => document.querySelector(`#claims > li[data-key="${id}"]`);
  const undo = () => document.getElementById('undo').click(), redo = () => document.getElementById('redo').click();
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['two_rows_and_an_answer', async () => {
      await drag(line([200, 150], [260, 170])); await drag(line([200, 400], [260, 420]));
      await settled();
      const [s1, s2] = (await serverState()).strokes.map(s => s.id);
      await asAgents({ type: 'claim', id: 'c-a', author: 'conjecturer', strokeIds: [s1], short: 'a', prose: 'Let $N = 2026$.', kind: 'definition' });
      await asAgents({ type: 'claim', id: 'c-b', author: 'conjecturer', strokeIds: [s2], short: 'b', prose: 'N is even', kind: 'claim' });
      await stevin.link.send({ type: 'request', id: 'rq-i', board: B, page: P, author: 'author1', t0: Date.now(), claimId: 'c-b', verb: 'ideas' });
      await asAgents({ type: 'reply', id: 'rp-1', author: 'genius', claimId: 'c-b', mode: 'ideas', requestId: 'rq-i', outcome: 'answered', restated: 'N is even',
        short: 'Divide by 2.', rounds: 1, steps: [{ kind: 'claim', label: 'derived', text: '2026 = 2 · 1013' }], further: [], objections: [] });
      await asAgents({ type: 'told', id: 'td-1', author: 'driver', claimId: 'c-b', lane: 'genius', agent: 'Genius', verb: 'ideas', requestId: 'rq-i', status: 'answered',
        told: { index: [], definitions: ['d1'], notes: [], chars: 10 }, pulled: [], calls: 1, cost: 0, seconds: 1, prompt: 'x' });
      await waitFor(() => keys().join() === 'c-a,c-b', 'd1 above c1 in the margin');
    }],
    ['a_dragged_order_is_undone_and_redone', async () => {
      const h = li('c-b').querySelector('.handle'), top = li('c-a').getBoundingClientRect();
      const r = document.getElementById('paper').getBoundingClientRect(), hb = h.getBoundingClientRect();
      const at = (x, y) => [x - r.left, y - r.top];
      await drag(line(at(hb.left + 3, hb.top + 3), at(hb.left + 3, top.top + 2), 8), { target: h });
      await settled();
      await waitFor(() => (stevin.margin.fold.order || []).join() === 'c-b,c-a', 'the order c1, d1');
      undo(); await settled();
      await waitFor(() => (stevin.margin.fold.order || []).length === 0 && keys().join() === 'c-a,c-b', 'the order undone');
      redo(); await settled();
      await waitFor(() => (stevin.margin.fold.order || []).join() === 'c-b,c-a', 'the order redone');
      undo(); await settled();
      await waitFor(() => keys().join() === 'c-a,c-b', 'the order undone again');
    }],
    ['an_adopted_step_is_undone_and_redone', async () => {
      await stevin.margin.adopt('c-b', 'rp-1', 's1');
      await waitFor(() => stevin.margin.claims.some(c => c.id === 'c-rp-1-s1'), 'the adopted row');
      undo(); await settled();
      await waitFor(() => !stevin.margin.claims.some(c => c.id === 'c-rp-1-s1'), 'the adopted row taken back');
      redo(); await settled();
      await waitFor(() => stevin.margin.claims.some(c => c.id === 'c-rp-1-s1'), 'the adopted row back');
    }],
    ['a_research_report_is_forgotten_by_its_bin_and_undone_and_redone', async () => {
      await stevin.link.send({ type: 'request', id: 'rq-m', board: B, page: P, author: 'author1', t0: Date.now(), claimId: 'c-b', verb: 'research' });
      await asAgents({ type: 'literature', id: 'lt-m', author: 'librarian', claimId: 'c-b', requestId: 'rq-m', kind: 'research', searched: [], found: [],
        note: 'not started: web research is off', report: '', queries: [], counts: { queries: 0, refused: 0, fetches: 0, calls: 0 }, seconds: 0 });
      const there = () => stevin.margin.claims.some(c => c.id === 'rq-m');
      const named = () => ((stevin.margin.claims.find(c => c.id === 'c-b').record || {}).literature || []).some(l => l.requestId === 'rq-m');
      await waitFor(() => there() && li('rq-m'), 'the report row m1');
      li('rq-m').querySelector('button.bin').click(); await settled();
      await waitFor(() => !there() && !named(), 'the report forgotten, and no longer named on the row it was asked on');
      undo(); await settled();
      await waitFor(() => there() && named(), 'the report back');
      redo(); await settled();
      await waitFor(() => !there(), 'the report forgotten again');
    }],
    ['an_answer_written_with_a_forgotten_definition_is_folded_as_outdated', async () => {
      await stevin.link.send({ type: 'forget', id: 'f-d1', board: B, page: P, author: 'author1', t0: Date.now(), claimId: 'c-a' });
      await waitFor(() => (((stevin.margin.claims.find(c => c.id === 'c-b') || {}).record || {}).replies || {}).ideas?.outdated, 'the answer outdated');
      stevin.margin.select('c-b');
      const fold = li('c-b').querySelector('details.outdated');
      if (!fold) throw new Error('no folded answer');
      eq(fold.open, false, 'folded');
      if (!/written with d1, forgotten since/.test(fold.querySelector('summary').textContent)) throw new Error(fold.querySelector('summary').textContent);
    }],
    ['bring_up_to_date_asks_ideas_again', async () => {
      const b = li('c-b').querySelector('button.up-to-date');
      if (!b) throw new Error('no Bring up to date');
      b.click(); await settled();
      const st = await serverState();
      const reqs = st.claims.find(c => c.id === 'c-b').record.requests.filter(r => r.verb === 'ideas');
      eq(reqs.length, 2, 'Ideas asked again');
    }],
  ]);
}
