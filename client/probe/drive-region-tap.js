// A tap on a lassoed region brings its rows into view: the margin scrolls so that the region's first row is at its top,
// and every row of the region flickers. A figure's row shows the program that drew it in
// its detail. Rows come on a second socket as the agents, since the browser may not send them.
import { drag, line, loop, waitFor, serverState, run, eq, pause, driverProtocols } from './drive.js';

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
  const li = (id) => document.querySelector(`#claims > li[data-key="${id}"]`);
  const scroller = (el) => { for (let e = el.parentElement; e; e = e.parentElement) if (e.scrollHeight > e.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(e).overflowY)) return e; return null; };
  const filler = Array.from({ length: 14 }, (_, i) => `c-f${i}`), below = Array.from({ length: 24 }, (_, i) => `c-g${i}`);
  let region = null;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['rows_above_fill_the_margin', async () => {
      for (const [i, id] of filler.entries()) {
        await drag(line([120, 40 + 30 * i], [170, 50 + 30 * i]));
        await settled();
        const s = (await serverState()).strokes.at(-1).id;
        await asAgents({ type: 'claim', id, author: 'conjecturer', strokeIds: [s], short: id, kind: 'claim',
          prose: `row ${id}, one of many above the region, long enough to take two or three lines of the margin each` });
      }
      await waitFor(() => filler.every(li), 'the filler rows');
    }],
    ['a_lassoed_region_with_two_rows', async () => {
      await drag(line([300, 560], [360, 580])); await settled();
      await drag(line([300, 600], [380, 610])); await settled();
      const strokes = (await serverState()).strokes.slice(-2).map(s => s.id);
      stevin.layout.setCollapsed(false);
      document.querySelector('button[data-tool="lasso"]').click();
      await drag(loop(280, 540, 400, 630)); await settled();
      await waitFor(() => (stevin.margin.fold.regions || []).some(g => (g.strokeIds || []).length === 2), 'the region in the fold');
      region = stevin.margin.fold.regions.find(g => (g.strokeIds || []).length === 2);
      await asAgents({ type: 'recognition', id: 'r-tap', author: 'conjecturer', lassoId: region.lassoId, strokeIds: strokes, kind: 'group', text: 'two lines' });
      for (const id of ['c-r1', 'c-r2'])
        await asAgents({ type: 'claim', id, author: 'conjecturer', recognitionId: 'r-tap', strokeIds: strokes, short: id, kind: 'claim', prose: `row ${id} of the region` });
      await waitFor(() => li('c-r1') && li('c-r2'), 'the region\'s rows');
      await waitFor(() => ((stevin.margin.fold.regions || []).find(g => g.lassoId === region.lassoId) || {}).claimIds?.length === 2, 'the region\'s rows in the fold');
    }],
    ['rows_below_so_that_the_margin_can_scroll_that_far', async () => {
      document.querySelector('button[data-tool="pen"]').click();
      for (const [i, id] of below.entries()) {
        await drag(line([120, 660 + 14 * i], [170, 666 + 14 * i]));
        await settled();
        const s = (await serverState()).strokes.at(-1).id;
        await asAgents({ type: 'claim', id, author: 'conjecturer', strokeIds: [s], short: id, kind: 'claim',
          prose: `row ${id}, one of many below the region, long enough to take two or three lines of the margin each` });
      }
      await waitFor(() => below.every(li), 'the rows below');
      document.querySelector('button[data-tool="lasso"]').click();
    }],
    ['a_tap_on_the_region_puts_its_first_row_at_the_top', async () => {
      // headless Chrome's virtual time does not run a smooth scroll to its end: here every scroll is instant, to the same place
      const into = Element.prototype.scrollIntoView;
      Element.prototype.scrollIntoView = function (o) { return into.call(this, typeof o === 'object' ? { ...o, behavior: 'auto' } : o); };
      const sc = scroller(li('c-r1'));
      if (!sc) throw new Error('the margin does not scroll: too few rows above the region');
      sc.scrollTop = 0;
      await pause(100);
      const at = sc.getBoundingClientRect().top;
      if (li('c-r1').getBoundingClientRect().top - at < 50) throw new Error('the region\'s first row is already at the top');
      await drag([[340, 585]]);                              // a tap: press and release in place
      const off = () => Math.round(li('c-r1').getBoundingClientRect().top - sc.getBoundingClientRect().top);
      await waitFor(() => Math.abs(off()) < 4, 'the first row at the top', 3000)
        .catch(() => { throw new Error(`the first row ${off()} px below the margin's top (scrollTop ${sc.scrollTop} of ${sc.scrollHeight - sc.clientHeight}, ${sc.id || sc.className})`); });
    }],
    ['every_row_of_the_region_flickers', () => eq(['c-r1', 'c-r2'].map(id => li(id).classList.contains('flicker')), [true, true], 'flicker')],
    ['a_figures_row_shows_its_program_in_a_fold_of_its_detail', () => {
      const d = stevin.margin.detail({ id: 'f-x', ref: 'f1', kind: 'diagram', figureId: 'fg-x', from: 'c-r1', proposedBy: 'experimenter', marks: [], record: {} });
      const f = d.querySelector('.fold.figure-program');
      eq([f && f.querySelector('.fold-head').textContent, f && f.querySelectorAll('button').length, f && f.querySelector('.fold-body').hidden], ['▸ the program that drew it', 0, true], 'the program, folded');
    }],
  ]);
}
