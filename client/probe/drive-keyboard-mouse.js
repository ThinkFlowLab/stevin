// The page with a mouse and a keyboard only (doc/spec/2-page/typed-text-and-keys.md): draw, right-drag a
// lasso from the pen, Delete, undo, Escape, the tool keys, and typing into a box that does not reach them.
import { drag, line, loop, key, hover, waitFor, serverState, run, eq } from './drive.js';

export default async function (stevin) {
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const strokeCount = () => stevin.layers.strokes.size;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_mouse_draws', async () => {
      await drag(line([200, 200], [320, 230]));
      await drag(line([200, 400], [320, 420]));
      eq(strokeCount(), 2, 'strokes on the page');
      await settled();
      eq((await serverState()).strokes.length, 2, 'strokes in the record');
    }],
    ['a_right_drag_lassoes_from_the_pen', async () => {
      eq(stevin.tool, 'pen', 'tool before');
      await drag(loop(180, 180, 340, 250), { button: 2 });
      eq(stevin.tool, 'pen', 'tool after');
      if (!stevin.selection) throw new Error('no lasso bar');
      eq(stevin.selection.ids.length, 1, 'lassoed strokes');
      if (document.getElementById('lasso-bar').hidden) throw new Error('the bar is hidden');
      await settled();
      eq((await serverState()).regions.length, 1, 'the lasso in the record');
    }],
    ['delete_erases_the_lassoed_ink', async () => {
      key('Delete', {}, document.body);
      eq(strokeCount(), 1, 'strokes after Delete');
      eq(stevin.selection, null, 'the bar closes');
      await settled();
      eq((await serverState()).strokes.length, 1, 'erased in the record');
    }],
    ['ctrl_z_brings_it_back', async () => {
      key('z', { ctrlKey: true }, document.body);
      eq(strokeCount(), 2, 'strokes after undo');
      await settled();
      eq((await serverState()).strokes.length, 2, 'restored in the record');
    }],
    ['escape_closes_the_bar', async () => {
      await drag(loop(180, 380, 340, 440), { button: 2 });
      if (!stevin.selection) throw new Error('no lasso bar');
      key('Escape', {}, document.body);
      eq(stevin.selection, null, 'selection');
      if (!document.getElementById('lasso-bar').hidden) throw new Error('the bar is still shown');
      key('Delete', {}, document.body);
      eq(strokeCount(), 2, 'Delete with nothing lassoed erases nothing');
    }],
    ['escape_cancels_a_lasso_under_way', async () => {
      const r = document.getElementById('paper').getBoundingClientRect();
      const sheet = document.getElementById('sheet');
      const ev = (t, x, y, b) => new PointerEvent(t, { bubbles: true, pointerId: 1, pointerType: 'mouse', button: t === 'pointermove' ? -1 : 2, buttons: b, clientX: r.left + x, clientY: r.top + y });
      sheet.dispatchEvent(ev('pointerdown', 500, 500, 2));
      sheet.dispatchEvent(ev('pointermove', 600, 500, 2));
      sheet.dispatchEvent(ev('pointermove', 600, 600, 2));
      key('Escape', {}, document.body);
      sheet.dispatchEvent(ev('pointerup', 500, 600, 0));
      await settled();
      eq((await serverState()).regions.length, 2, 'no third lasso');
    }],
    ['tool_keys', async () => {
      key('l', {}, document.body); eq(stevin.tool, 'lasso', 'l');
      key('e', {}, document.body); eq(stevin.tool, 'eraser', 'e');
      key('s', {}, document.body); eq(stevin.tool, 'space', 's');
      key('p', {}, document.body); eq(stevin.tool, 'pen', 'p');
    }],
    ['typing_into_a_box_reaches_no_shortcut', async () => {
      const ta = document.createElement('textarea');
      document.body.append(ta); ta.focus();
      for (const k of ['l', 'e', 's', 'f', '0', ' ', 'Delete', 'Escape']) key(k, {}, ta);
      eq(stevin.tool, 'pen', 'tool');
      ta.remove();
    }],
    ['the_cursor_shows_a_region_in_lasso_mode', async () => {
      key('l', {}, document.body);
      hover([260, 215]);
      eq(document.getElementById('sheet').style.cursor, 'pointer', 'over the region');
      hover([900, 120]);
      eq(document.getElementById('sheet').style.cursor, 'crosshair', 'off it');
      key('p', {}, document.body);
    }],
  ]);
}
