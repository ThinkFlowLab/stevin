// Insert space moves a region with its ink: a lasso's loop is drawn with a margin above its ink, and a line put in
// that margin, just above the ink, must not move the ink and leave the region behind. A region moves
// when all of its ink moves; a region the line cuts through keeps its place, as a stroke the line crosses does; undo
// puts the region back with its ink.
import { drag, line, loop, key, waitFor, serverState, run, eq } from './drive.js';

export default async function (stevin) {
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const top = (poly) => Math.min(...poly.map((p) => p[1]));
  const zoom = () => stevin.layers.view.zoom;
  const ink = async () => (await serverState()).strokes.map((s) => s.id);
  const regionOf = async (sid) => (await serverState()).regions.find((r) => (r.strokeIds || []).includes(sid));
  const near = (a, b, msg) => { if (Math.abs(a - b) > 1) throw new Error(`${msg}: ${a.toFixed(1)} ≠ ${b.toFixed(1)}`); };
  let lowId, before, cutIds, cutBefore;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['a_row_above_and_a_lassoed_row_with_a_margin', async () => {
      await drag(line([200, 150], [320, 160]));
      await drag(line([200, 400], [320, 410]));
      await settled();
      lowId = (await ink())[1];
      await drag(loop(180, 340, 340, 470), { button: 2 });          // the loop's top 60 px above the ink's
      key('Escape', {}, document.body);
      await settled();
      const g = await regionOf(lowId);
      if (!g) throw new Error('no region on the lower row');
      before = top(g.polygon);
    }],
    ['a_line_in_the_loops_margin_moves_the_region_with_its_ink', async () => {
      key('s', {}, document.body); eq(stevin.tool, 'space', 's');
      await drag(line([600, 370], [600, 470]));                   // below the loop's top, above the ink: down 100 px
      await settled();
      const g = await regionOf(lowId);
      near(top(g.polygon), before + 100 / zoom(), 'the region in the record');
      const local = stevin.regions.get(g.lassoId);
      near(top(local.polygon), before + 100 / zoom(), 'the region on the page');
    }],
    ['undo_puts_the_region_back', async () => {
      stevin.undo();
      await settled();
      near(top((await regionOf(lowId)).polygon), before, 'the region after undo');
    }],
    ['a_region_the_line_cuts_through_stays', async () => {
      key('p', {}, document.body);
      await drag(line([600, 600], [700, 610]));
      await drag(line([600, 700], [700, 710]));
      await settled();
      cutIds = (await ink()).slice(-2);
      await drag(loop(580, 580, 720, 730), { button: 2 });
      key('Escape', {}, document.body);
      await settled();
      cutBefore = top((await regionOf(cutIds[0])).polygon);
      key('s', {}, document.body);
      await drag(line([900, 650], [900, 700]));                   // between the region's two strokes: down 50 px
      await settled();
      near(top((await regionOf(cutIds[0])).polygon), cutBefore, 'the cut region');
    }],
  ]);
}
