// Typed ink erased as handwriting is, read without a model while intact, and edited by a double click
// (doc/spec/2-page/typed-text-and-keys.md), on the real page against a real server with no recogniser.
import { drag, line, loop, key, waitFor, pause, serverState, run, eq } from './drive.js';

export default async function (stevin) {
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const typed = (tid) => [...stevin.layers.strokes.values()].filter(r => r.ev.typed && (!tid || r.ev.typed === tid)).map(r => r.ev);
  const box = () => document.querySelector('textarea.textbox:not(.pending)');
  const click = (x, y) => drag([[x, y], [x, y]]);
  const type = (s) => document.execCommand('insertText', false, s);
  const screenOf = (evs) => { const b = stevin.layers.bboxOf(evs.map(s => s.id)); const [x0, y0] = stevin.layers.toScreen(b.x0, b.y0), [x1, y1] = stevin.layers.toScreen(b.x1, b.y1); return { x0, y0, x1, y1 }; };
  const texts = async () => (await serverState()).texts;
  let first = null;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['typed_text_goes_on_the_page', async () => {
      key('t', {}, document.body);
      await click(300, 300); type('x + 1 = 2'); key('Escape', {}, box());
      await waitFor(() => typed().length > 0, 'typed ink');
      first = typed()[0].typed;
    }],
    ['a_whole_single_stroke_glyph_erased_keeps_the_text_exact', async () => {
      const one = typed().filter(s => s.span[0] === 4);          // the 1: one stroke
      if (one.length !== 1) throw new Error(`the 1 is ${one.length} strokes`);
      const b = screenOf(one);
      key('e', {}, document.body);
      await drag(line([(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2], [(b.x0 + b.x1) / 2 + 1, (b.y0 + b.y1) / 2], 2));
      await settled();
      const t = (await texts())[0];
      eq([t.current, t.intact], ['x + = 2', true], 'the record');
    }],
    ['a_lasso_of_it_is_read_without_a_model', async () => {
      const b = screenOf(typed());
      await drag(loop(b.x0 - 20, b.y0 - 20, b.x1 + 20, b.y1 + 20), { button: 2 });
      key('Escape', {}, document.body);
      let rec = null;
      for (let i = 0; i < 40 && !rec; i++) { await pause(100); rec = ((await serverState()).recognitions || []).slice(-1)[0] || null; }
      if (!rec) throw new Error('no reading');
      eq([rec.model, rec.text], ['typed', 'x + = 2'], 'the reading');
    }],
    ['the_eraser_takes_part_of_a_glyph_as_on_handwriting', async () => {
      const plus = typed().filter(s => s.span[0] === 2);           // the +: two strokes; erase one, a − is left
      if (plus.length !== 2) throw new Error(`the + is ${plus.length} strokes`);
      const bar = plus.find(s => Math.abs(s.points[0][0] - s.points[s.points.length - 1][0]) < 1);   // the vertical one
      const top = stevin.layers.toScreen(bar.points[0][0], bar.points[0][1]);
      key('e', {}, document.body);
      await drag(line([top[0], top[1] + 1], [top[0] + 1, top[1] + 1], 2));
      eq(typed().filter(s => s.span[0] === 2).length, 1, 'strokes of the + left');
      await settled();
      eq((await texts())[0].intact, false, 'no longer exact');
    }],
    ['then_a_lasso_is_left_to_the_reader_as_ink', async () => {
      // no longer exact: the server writes no reading, the region waits for the Conjecturer's reading of the image (no
      // driver runs on the test server, so it stays waiting)
      const b = screenOf(typed());
      await drag(loop(b.x0 - 20, b.y0 - 20, b.x1 + 20, b.y1 + 20), { button: 2 });
      key('Escape', {}, document.body);
      await settled();
      await pause(300);
      const st = await serverState();
      const g = st.regions[st.regions.length - 1];
      eq([g.state, g.recognitionId], ['recognising', null], 'the newest region');
    }],
    ['a_double_click_reopens_its_source', async () => {
      key('t', {}, document.body);
      const b = screenOf(typed());
      const at = [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
      await click(...at); await click(...at);
      await waitFor(() => box() && box().value === 'x + = 2', 'the box with the source');
    }],
    ['committing_the_edit_replaces_the_ink', async () => {
      box().select(); type('y = 3');
      key('Escape', {}, box());
      await waitFor(() => typed().length && typed().every(s => s.typed !== first), 'the new ink alone');
      await settled();
      const ts = await texts();
      eq(ts.map(t => t.current), ['y = 3'], 'texts in the record');
    }],
    ['one_undo_brings_the_old_text_back', async () => {
      key('z', { ctrlKey: true }, document.body);
      if (!typed(first).length || typed().some(s => s.typed !== first)) throw new Error('not the old text alone');
      await settled();
      eq((await texts()).map(t => t.current), ['x + = 2'], 'after undo');
      key('y', { ctrlKey: true }, document.body);
      await settled();
      eq((await texts()).map(t => t.current), ['y = 3'], 'after redo');
    }],
    ['emptying_the_box_deletes_the_text_and_undo_restores_it', async () => {
      const b = screenOf(typed());
      const at = [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
      await click(...at); await click(...at);
      await waitFor(() => box() && box().value === 'y = 3', 'the box');
      box().select(); document.execCommand('delete');
      key('Escape', {}, box());
      await waitFor(() => !typed().length, 'the ink gone');
      key('z', { ctrlKey: true }, document.body);
      eq(typed().length > 0, true, 'back after undo');
    }],
    ['a_single_click_on_typed_ink_still_opens_a_new_box', async () => {
      const b = screenOf(typed());
      await pause(600);                                    // past the double tap's window
      await click((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2);
      if (!box() || box().value !== '') throw new Error('no empty box');
      key('Escape', {}, box());
    }],
  ]);
}
