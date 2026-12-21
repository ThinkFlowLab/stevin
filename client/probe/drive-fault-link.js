// The warning sign's small print: a step that failed in a job that ended leads, the agent's outcome follows,
// and "the log" is a link, the only part of the row that opens the central log; a tap elsewhere on the row selects it
// and opens nothing. The row and its failed note come on a second socket as the agents, since the browser may not send them.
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
  const li = () => document.querySelector('#claims > li[data-key="c-f"]');
  const logOpen = () => !!document.querySelector('.logview');
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['a_row_whose_job_ended_with_a_failed_step', async () => {
      await drag(line([200, 150], [260, 170]));
      await settled();
      const [s1] = (await serverState()).strokes.map(s => s.id);
      await asAgents({ type: 'claim', id: 'c-f', author: 'conjecturer', strokeIds: [s1], short: 'f', prose: 'N is even', kind: 'claim' });
      await asAgents({ type: 'progress', id: 'pg-f', author: 'driver', claimId: 'c-f', lane: 'formal', agent: 'Formaliser', text: 'awaiting signature', done: true,
        error: 'Lemma retriever (search services on the box): LeanSearch on the internet: Internal Server Error' });
      await waitFor(() => li() && li().classList.contains('failed'), 'the warning sign');
      eq([!!li().querySelector('.marks .mk-warn'), li().querySelector('.state').textContent], [true, 'failed'], 'folded: the sign and where it stands');
    }],
    ['a_tap_on_the_row_unfolds_it_with_the_failure_and_opens_no_log', async () => {
      li().querySelector('.text').click();
      await waitFor(() => li().classList.contains('selected'), 'the row selected');
      eq(logOpen(), false, 'no log over the row');
      const f = li().querySelector('.detail .fault');
      if (!/^⚠ Lemma retriever .*Internal Server Error · Formaliser: awaiting signature · the log$/.test(f.textContent)) throw new Error(f.textContent);
      eq(f.querySelector('a.log-link')?.textContent, 'the log', 'the link');
    }],
    ['a_tap_on_the_link_opens_the_log_and_leaves_the_row_as_it_was', async () => {
      li().querySelector('a.log-link').click();
      await waitFor(logOpen, 'the log');
      eq(li().classList.contains('selected'), true, 'still selected');
      document.querySelector('.logview .lv-close').click();
      await waitFor(() => !logOpen(), 'the log closed');
    }],
  ]);
}
