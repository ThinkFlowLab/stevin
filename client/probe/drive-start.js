// The empty margin says how to start: on a fresh page the margin shows the steps, the pen, the lasso and the
// Chair, with the toolbar's own icons; ink alone leaves them up; a row takes their place; forgetting the last row brings
// them back. The study-mode line at the margin's foot is gone. The row comes on a second socket as the Conjecturer's.
import { drag, line, waitFor, serverState, run, eq, driverProtocols } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const start = document.getElementById('start');
  const shown = () => !start.hidden && start.getBoundingClientRect().height > 0;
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
  };
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['a_fresh_page_says_how_to_start', async () => {
      await waitFor(shown, 'the steps in the margin');
      const t = start.textContent;
      for (const w of ['How to start', 'Write', 'lasso', 'Chair', 'proved']) if (!t.includes(w)) throw new Error(`no "${w}" in ${t}`);
      eq(start.querySelectorAll('[data-icon] svg').length, 5, 'the toolbar icons inline');
    }],
    ['the_study_mode_line_is_gone', () => {
      if (/Study mode/.test(document.body.textContent)) throw new Error('"Study mode" is still on the page');
      eq(document.querySelector('#margin .mode'), null, 'the .mode line');
    }],
    ['ink_alone_leaves_the_steps_up', async () => {
      await drag(line([200, 150], [260, 170]));
      await settled();
      if (!shown()) throw new Error('hidden by a stroke');
    }],
    ['a_row_takes_their_place', async () => {
      const [s1] = (await serverState()).strokes.map(s => s.id);
      await asAgents({ type: 'claim', id: 'c-a', author: 'conjecturer', strokeIds: [s1], short: 'a', prose: 'N is even', kind: 'claim' });
      await waitFor(() => stevin.margin.claims.some(c => c.id === 'c-a') && start.hidden, 'the row, and the steps hidden');
    }],
    ['forgetting_the_last_row_brings_them_back', async () => {
      await stevin.margin.forgetIds(['c-a']);
      await settled();
      await waitFor(() => !stevin.margin.claims.length && shown(), 'the steps back');
    }],
  ]);
}
