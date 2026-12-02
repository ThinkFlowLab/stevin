// The rectangular lasso and the shape tools: each picked by its key and from its button's list, a drag
// makes the shape as a stroke the server keeps with `shape` and `drawn`, Shift squares it, a tap draws nothing, undo
// takes it back; a rectangle lassoes the ink inside it; `?` shows every key and Escape closes it.
import { drag, line, key, waitFor, serverState, run, eq, pause } from './drive.js';

export default async function (stevin) {
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const $ = (s) => document.querySelector(s);
  const kinds = async () => (await serverState()).strokes.map((s) => s.shape && s.shape.kind);
  const shapeOf = async (i) => (await serverState()).strokes[i].shape;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['two_buttons_hold_the_new_tools', async () => {
      eq($('#tool-group button[data-variants~="marquee"]').dataset.tool, 'lasso', 'the lasso button shows the lasso');
      eq($('#tool-group button[data-variants~="arrow"]').dataset.tool, 'box', 'the shapes button shows the box');
      eq(document.querySelectorAll('#tool-group button[data-pick]').length, 2, 'two chevrons');
    }],
    ['a_box_drag_is_a_rectangle_in_the_record', async () => {
      key('r', {}, document.body); eq(stevin.tool, 'box', 'r');
      await drag(line([100, 100], [260, 180]));
      await settled();
      const s = await shapeOf(0);
      eq(s.kind, 'polygon', 'kind'); eq(s.rect, true, 'rect');
      const st = (await serverState()).strokes[0];
      if (!(st.drawn && st.drawn.length >= 2)) throw new Error('no drawn points');
    }],
    ['shift_makes_a_square', async () => {
      await drag(line([300, 100], [400, 160]), { mods: { shiftKey: true } });
      await settled();
      const v = (await shapeOf(1)).v;
      eq(Math.round(v[1][0] - v[0][0]), Math.round(v[2][1] - v[1][1]), 'sides');
    }],
    ['an_arrow_a_circle_and_a_line_from_the_buttons_list', async () => {
      $('#tool-group button[data-pick="box"]').click();
      if ($('#tool-pick').hidden) throw new Error('the list did not open');
      eq([...$('#tool-pick').querySelectorAll('button')].map((b) => b.dataset.variant), ['box', 'arrow', 'ellipse', 'line'], 'variants');
      $('#tool-pick button[data-variant="arrow"]').click();
      eq(stevin.tool, 'arrow', 'picked'); eq($('#tool-pick').hidden, true, 'the list closes');
      eq($('#tool-group button[data-variants~="arrow"]').dataset.tool, 'arrow', 'the button shows the arrow');
      await drag(line([100, 300], [260, 360]));
      key('o', {}, document.body);
      await drag(line([300, 300], [420, 380]));
      key('i', {}, document.body);
      await drag(line([450, 300], [600, 305]));
      await settled();
      eq((await kinds()).slice(2), ['arrow', 'ellipse', 'line'], 'kinds');
      const l = await shapeOf(4);
      eq(l.a[1], l.b[1], 'a near-horizontal line is horizontal');
    }],
    ['a_second_click_on_the_active_button_opens_its_list', async () => {
      $('#tool-group button[data-variants~="arrow"]').click();
      if ($('#tool-pick').hidden) throw new Error('the list did not open');
      key('Escape', {}, document.body);
      eq($('#tool-pick').hidden, true, 'Escape closes it');
    }],
    ['a_tap_draws_nothing_and_undo_takes_a_shape_back', async () => {
      const n = stevin.layers.strokes.size;
      await drag([[700, 300], [702, 301]]);
      eq(stevin.layers.strokes.size, n, 'a tap');
      key('z', { ctrlKey: true }, document.body);
      eq(stevin.layers.strokes.size, n - 1, 'undo');
      await settled();
      eq((await serverState()).strokes.length, n - 1, 'undone in the record');
    }],
    ['a_rectangle_lassoes_the_ink_inside_it', async () => {
      key('p', {}, document.body);
      await drag(line([120, 520], [240, 540]));
      await drag(line([120, 600], [240, 610]));
      key('m', {}, document.body); eq(stevin.tool, 'marquee', 'm');
      eq($('#tool-group button[data-variants~="marquee"]').dataset.tool, 'marquee', 'the button shows the rectangle');
      await drag(line([100, 500], [260, 560]));
      if (!stevin.selection) throw new Error('no lasso bar');
      eq(stevin.selection.ids.length, 1, 'only the stroke inside');
      await settled();
      const rg = (await serverState()).regions;
      eq(rg.length, 1, 'the lasso in the record');
    }],
    ['the_choice_is_remembered', async () => {
      eq(JSON.parse(localStorage.getItem('stevin.toolPicks')), ['marquee', 'line'], 'per browser');
    }],
    ['question_mark_shows_every_key', async () => {
      key('?', { shiftKey: true }, document.body);
      if ($('#keymap').hidden) throw new Error('not shown');
      const keys = [...$('#keymap').querySelectorAll('kbd')].map((k) => k.textContent);
      for (const k of ['p', 'm', 'r', 'a', 'o', 'i', '?']) if (!keys.includes(k)) throw new Error(`${k} missing`);
      key('Escape', {}, document.body);
      eq($('#keymap').hidden, true, 'Escape closes it');
      $('#settings-open').click();
      $('#keymap-open').click();
      if ($('#keymap').hidden) throw new Error('the gear\'s Keys did not show it');
      eq($('#settings').hidden, true, 'the gear closes');
      key('?', { shiftKey: true }, document.body);
      eq($('#keymap').hidden, true, '? again closes it');
      await pause(10);
    }],
  ]);
}
