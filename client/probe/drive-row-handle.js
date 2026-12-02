// The row's drag handle on the row's left edge, its bin at the right: side by side, a drag begun a few pixels off
// lands on the bin and forgets the row. In both hands, not mirrored: the
// handle runs the row's full height along the left edge and the bin sits at the right; a drag from the handle moves the row and forgets nothing; a tap on the
// bin forgets. Rows come on a second socket as the agents, since the browser may not send them.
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
  const main = document.querySelector('main');
  const apart = (id) => {
    const row = li(id).getBoundingClientRect(), h = li(id).querySelector('.handle').getBoundingClientRect();
    const b = li(id).querySelector('.bin').getBoundingClientRect();
    return { row, h, b };
  };
  const placed = (id) => {
    const { row, h, b } = apart(id);
    if (Math.abs(h.height - row.height) > 1) throw new Error(`the handle is ${h.height} px high, the row ${row.height}`);
    const edge = h.left - row.left, far = row.right - b.right;
    if (edge > 1) throw new Error(`the handle is ${edge} px from the row's left edge`);
    if (far > 12) throw new Error(`the bin is ${far} px from the row's right edge`);
    const gap = b.left - h.right;
    if (gap < row.width / 2) throw new Error(`handle and bin only ${gap} px apart in a row ${row.width} px wide`);
  };
  const dragUp = async (id, above) => {
    const h = li(id).querySelector('.handle'), hb = h.getBoundingClientRect(), top = li(above).getBoundingClientRect();
    const r = document.getElementById('paper').getBoundingClientRect();
    const x = hb.left + hb.width / 2 - r.left, y = hb.top + hb.height / 2 - r.top;
    await drag(line([x, y], [x, top.top + 2 - r.top], 8), { target: h });
    await settled();
  };
  const rows = async (n) => {
    await drag(line([200, 150 + 60 * n], [260, 170 + 60 * n]));
    await settled();
    return (await serverState()).strokes.at(-1).id;
  };
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['three_rows', async () => {
      for (const [i, id] of ['c-a', 'c-b', 'c-c'].entries()) {
        const s = await rows(i);
        await asAgents({ type: 'claim', id, author: 'conjecturer', strokeIds: [s], short: id, prose: `row ${id} of the margin, long enough to fill it`, kind: 'claim' });
      }
      await waitFor(() => keys().join() === 'c-a,c-b,c-c', 'three rows in the margin');
    }],
    ['the_handle_is_on_the_rows_left_edge_and_the_bin_at_its_right', () => placed('c-b')],
    ['a_drag_from_the_handle_moves_the_row_and_forgets_nothing', async () => {
      await dragUp('c-b', 'c-a');
      await waitFor(() => (stevin.margin.fold.order || []).join() === 'c-b,c-a,c-c', 'the order c-b, c-a, c-c');
      eq((await serverState()).claims.map(c => c.id).sort(), ['c-a', 'c-b', 'c-c'], 'every row kept');
    }],
    ['left_handed_the_same_handle_left_bin_right', async () => {
      main.classList.add('left-handed');
      await waitFor(() => getComputedStyle(document.getElementById('margin')).order === '2', 'the margin on the right');
      placed('c-c');
    }],
    ['left_handed_a_drag_from_the_handle_moves_the_row', async () => {
      await dragUp('c-c', 'c-b');
      await waitFor(() => keys().join() === 'c-c,c-b,c-a', 'the order c-c, c-b, c-a');
      eq((await serverState()).claims.map(c => c.id).sort(), ['c-a', 'c-b', 'c-c'], 'every row kept');
    }],
    ['a_tap_on_the_bin_forgets', async () => {
      li('c-a').querySelector('.bin').click();
      await settled();
      await waitFor(() => !keys().includes('c-a'), 'c-a forgotten');
      main.classList.remove('left-handed');
      li('c-b').querySelector('.bin').click();
      await settled();
      await waitFor(() => keys().join() === 'c-c', 'c-b forgotten');
    }],
  ]);
}
