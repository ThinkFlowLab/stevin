// A typeset object read without a model while untouched, erased by the eraser where it passes, read as ink after,
// and edited by a double click (doc/spec/2-page/typed-text-and-keys.md); typed ink of an older page edited into a typeset
// object. On the real page against a real server with no recogniser.
import { drag, line, loop, key, waitFor, pause, serverState, run, eq } from './drive.js';
import { textStrokes } from '../ink.js';

export default async function (stevin) {
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const objects = () => [...stevin.layers.strokes.values()].filter(r => r.ev.typeset).map(r => r.ev);
  const box = () => document.querySelector('textarea.textbox:not(.pending)');
  const click = (x, y) => drag([[x, y], [x, y]]);
  const type = (s) => document.execCommand('insertText', false, s);
  const screenOf = (evs) => { const b = stevin.layers.bboxOf(evs.map(s => s.id)); const [x0, y0] = stevin.layers.toScreen(b.x0, b.y0), [x1, y1] = stevin.layers.toScreen(b.x1, b.y1); return { x0, y0, x1, y1 }; };
  const serverObjects = async () => (await serverState()).strokes.filter(s => s.typeset);
  const lastReading = async () => {
    let rec = null;
    for (let i = 0; i < 40 && !rec; i++) { await pause(100); rec = ((await serverState()).recognitions || []).slice(-1)[0] || null; }
    return rec;
  };
  // the ink drawn in the object's box on the page's own canvas, in device pixels
  const inked = (ev) => {
    const c = stevin.layers.inkCanvas, k = c.width / c.getBoundingClientRect().width;
    const b = screenOf([ev]);
    const d = c.getContext('2d').getImageData(Math.floor(b.x0 * k), Math.floor(b.y0 * k), Math.ceil((b.x1 - b.x0) * k), Math.ceil((b.y1 - b.y0) * k)).data;
    let n = 0;
    for (let i = 3; i < d.length; i += 4) if (d[i] > 128) n++;
    return n;
  };
  let first = null, whole = 0;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['typed_text_goes_on_the_page_as_one_object', async () => {
      key('t', {}, document.body);
      await click(300, 300); type('x + 1 = 2'); key('Escape', {}, box());
      await waitFor(() => objects().length > 0, 'a typeset object', 15000);
      first = objects()[0].id;
      await settled();
      whole = inked(objects()[0]);
      if (!whole) throw new Error('nothing drawn');
    }],
    ['a_lasso_of_it_is_read_without_a_model', async () => {
      const b = screenOf(objects());
      await drag(loop(b.x0 - 20, b.y0 - 20, b.x1 + 20, b.y1 + 20), { button: 2 });
      key('Escape', {}, document.body);
      const rec = await lastReading();
      if (!rec) throw new Error('no reading');
      eq([rec.model, rec.text, rec.typed], ['typed', 'x + 1 = 2', [first]], 'the reading');
    }],
    ['an_eraser_pass_beside_it_takes_nothing_and_leaves_no_mask', async () => {
      const b = screenOf(objects());
      key('e', {}, document.body);
      await drag(line([b.x1 + 5.5, b.y0], [b.x1 + 5.5, b.y1], 6));     // the eraser's radius is 6 px: half a pixel into the box
      eq(objects()[0].masks.length, 0, 'no mask');
      await settled();
      eq((await serverObjects())[0].masks.length, 0, 'none in the record');
      const o = objects()[0];
      eq(stevin.layers.maskTakes({ target: o.id, width: 4, points: [[o.x + o.outline.w + 3, o.y], [o.x + o.outline.w + 3, o.y + o.outline.h]] }), false, 'beside');
      eq(stevin.layers.maskTakes({ target: o.id, width: 4, points: [[o.x, o.y + o.outline.h / 2], [o.x + o.outline.w, o.y + o.outline.h / 2]] }), true, 'across');
    }],
    ['a_mask_the_server_refuses_is_taken_off_and_said', async () => {
      const b = screenOf(objects()), y = (b.y0 + b.y1) / 2;
      const real = stevin.link.send;
      stevin.link.send = (ev) => (ev.type === 'mask' ? Promise.reject(new Error('refused for the check')) : real.call(stevin.link, ev));
      try {
        key('e', {}, document.body);
        await drag(line([b.x0 + 2, y], [b.x0 + (b.x1 - b.x0) * 0.3, y], 6));
        await waitFor(() => objects()[0].masks.length === 0, 'the mask taken off');
        await waitFor(() => document.body.textContent.includes('was not kept: refused for the check'), 'the reason on the strip');
        eq(inked(objects()[0]), whole, 'drawn whole again');
      } finally { stevin.link.send = real; }
      key('z', { ctrlKey: true }, document.body);           // its undo finds nothing to take off
      await settled();
    }],
    ['the_eraser_takes_what_it_touches_and_leaves_the_rest', async () => {
      const b = screenOf(objects());
      const y = (b.y0 + b.y1) / 2;
      key('e', {}, document.body);
      await drag(line([b.x0 + 2, y], [b.x0 + (b.x1 - b.x0) * 0.3, y], 6));
      eq(objects().length, 1, 'the object stays');
      eq(objects()[0].masks.length, 1, 'one mask on it');
      const left = inked(objects()[0]);
      if (!(left > 0 && left < whole)) throw new Error(`ink ${whole} before, ${left} after`);
      await settled();
      const [o] = await serverObjects();
      eq(o.masks.length, 1, 'the mask in the record');
    }],
    ['undo_takes_the_mask_off_and_redo_puts_it_back', async () => {
      key('z', { ctrlKey: true }, document.body);
      eq(objects()[0].masks.length, 0, 'no mask after undo');
      eq(inked(objects()[0]), whole, 'drawn whole again');
      await settled();
      eq((await serverObjects())[0].masks.length, 0, 'none in the record');
      key('y', { ctrlKey: true }, document.body);
      eq(objects()[0].masks.length, 1, 'the mask after redo');
      await settled();
      eq((await serverObjects())[0].masks.length, 1, 'back in the record');
    }],
    ['then_a_lasso_is_left_to_the_reader_as_ink', async () => {
      // erased in part: the server writes no reading, the region waits for the Conjecturer's reading of the image (no
      // driver runs on the test server, so it stays waiting)
      const b = screenOf(objects());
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
      const b = screenOf(objects());
      const at = [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
      await click(...at); await click(...at);
      await waitFor(() => box() && box().value === 'x + 1 = 2', 'the box with the source');
    }],
    ['committing_the_edit_replaces_the_object', async () => {
      box().select(); type('y = 3');
      key('Escape', {}, box());
      await waitFor(() => objects().length === 1 && objects()[0].id !== first, 'the new object alone');
      await settled();
      eq((await serverObjects()).map(o => [o.source, o.masks.length]), [['y = 3', 0]], 'objects in the record');
    }],
    ['one_undo_brings_the_old_object_back', async () => {
      key('z', { ctrlKey: true }, document.body);
      eq(objects().map(o => o.id), [first], 'the old object alone');
      await settled();
      eq((await serverObjects()).map(o => [o.source, o.masks.length]), [['x + 1 = 2', 1]], 'after undo, its mask with it');
      key('y', { ctrlKey: true }, document.body);
      await settled();
      eq((await serverObjects()).map(o => o.source), ['y = 3'], 'after redo');
    }],
    ['emptying_the_box_deletes_the_object_and_undo_restores_it', async () => {
      const b = screenOf(objects());
      const at = [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
      await pause(600);
      await click(...at); await click(...at);
      await waitFor(() => box() && box().value === 'y = 3', 'the box');
      box().select(); document.execCommand('delete');
      key('Escape', {}, box());
      await waitFor(() => !objects().length, 'the object gone');
      key('z', { ctrlKey: true }, document.body);
      eq(objects().length, 1, 'back after undo');
    }],
    ['a_single_click_on_it_still_opens_a_new_box', async () => {
      const b = screenOf(objects());
      await pause(600);                                    // past the double tap's window
      await click((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2);
      if (!box() || box().value !== '') throw new Error('no empty box');
      key('Escape', {}, box());
    }],
    ['typed_ink_of_an_older_page_is_edited_into_a_typeset_object', async () => {
      // an older page's typed text, as the server lays it out in glyph strokes
      const q = new URLSearchParams(location.search), id = `t-probe-${Date.now()}`;
      const ack = await stevin.link.send({ type: 'text', id, board: q.get('board'), page: q.get('page'), author: 'probe', t0: Date.now(),
        x: 300, y: 520, size: 22, colour: 'graphite', source: 'a = b' });
      for (const st of textStrokes(ack.event)) stevin.layers.add(st);
      const glyphs = () => [...stevin.layers.strokes.values()].filter(r => r.ev.typed === id).map(r => r.ev);
      if (!glyphs().length) throw new Error('no glyph strokes');
      const b = screenOf(glyphs()), at = [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
      key('t', {}, document.body);
      await pause(600);
      await click(...at); await click(...at);
      await waitFor(() => box() && box().value === 'a = b', 'the box with its source');
      box().select(); type('a = c');
      key('Escape', {}, box());
      await waitFor(() => objects().some(o => o.source === 'a = c'), 'the typeset object', 15000);
      eq(glyphs().length, 0, 'the glyphs gone');
      await settled();
      eq((await serverState()).strokes.filter(s => s.typed === id).length, 0, 'the glyphs erased in the record');
      key('p', {}, document.body);
    }],
  ]);
}
