// The text tool on the real page (doc/spec/2-page/typed-text-and-keys.md): t, a click, typing, the three
// ways to commit, undo, another tool, and a lasso over a typeset object. Typing goes through execCommand('insertText'), which
// fires the browser's own beforeinput and input events.
import { drag, loop, key, waitFor, serverState, run, eq } from './drive.js';

export default async function (stevin) {
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const typedIds = () => [...stevin.layers.strokes.values()].filter(r => r.ev.typeset).map(r => r.ev.id);
  const LONG = 15000;          // the first commit loads the typesetting engine
  const box = () => document.querySelector('textarea.textbox:not(.pending)');
  const click = (x, y) => drag([[x, y], [x, y]]);
  const type = (s) => document.execCommand('insertText', false, s);
  let first = 0;
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['t_picks_the_text_tool', () => {
      key('t', {}, document.body);
      eq(stevin.tool, 'text', 'tool');
      eq(document.getElementById('sheet').style.cursor, 'text', 'cursor');
    }],
    ['a_click_opens_a_focused_box', async () => {
      await click(300, 300);
      if (!box()) throw new Error('no box');
      if (document.activeElement !== box()) throw new Error('the box has no focus');
    }],
    ['shortcut_letters_typed_into_the_box_stay_text', () => {
      for (const k of ['p', 'e', 'l', 's', 'f']) key(k, {}, box());
      eq(stevin.tool, 'text', 'tool');
    }],
    ['enter_on_an_empty_line_commits', async () => {
      type('x + 1 = 2'); type('\n');
      key('Enter', {}, box());
      await waitFor(() => typedIds().length > 0, 'a typeset object', LONG);
      if (box()) throw new Error('the box is still open');
      first = typedIds().length;
      eq(first, 1, 'one object for the text');
      await settled();
      const st = await serverState();
      eq(st.strokes.filter(s => s.typeset).length, first, 'typeset objects in the record');
      const src = st.strokes.find(s => s.typeset);
      eq(src.source, 'x + 1 = 2', 'its source');
      if (!src.outline.paths.length || !src.engine) throw new Error('no outline or engine');
      eq(st.strokes.filter(s => s.typed).length, 0, 'no glyph strokes');
    }],
    ['the_ink_lands_where_the_box_stood', async () => {
      await click(300, 900);
      type('Hx');
      const r = box().getBoundingClientRect(), p = document.getElementById('paper').getBoundingClientRect();
      key('Escape', {}, box());
      await waitFor(() => !document.querySelector('textarea.textbox'), 'the box to go');
      await waitFor(() => typedIds().length > first, 'the object');
      const ids = typedIds().slice(first);
      const b = stevin.layers.bboxOf(ids);
      const [x0, y0] = stevin.layers.toScreen(b.x0, b.y0), [, y1] = stevin.layers.toScreen(b.x1, b.y1);
      const dx = x0 - (r.left - p.left), dyTop = y0 - (r.top - p.top), dyBottom = (r.bottom - p.top) - y1;
      if (Math.abs(dx) > 8 || dyTop < -6 || dyBottom < -6) throw new Error(`ink box off the text box: dx ${dx.toFixed(1)} top ${dyTop.toFixed(1)} bottom ${dyBottom.toFixed(1)}`);
      first = typedIds().length;
    }],
    ['escape_commits', async () => {
      await click(300, 500);
      type('ab');
      key('Escape', {}, box());
      await waitFor(() => typedIds().length > first, 'typed ink');
      first = typedIds().length;
    }],
    ['a_formula_is_typeset_as_mathematics', async () => {
      await click(300, 1500);
      type('Let $\\int_0^1 x^2\\,dx = \\frac{1}{3}$.');
      key('Escape', {}, box());
      await waitFor(() => typedIds().length > first, 'the object');
      const ev = stevin.layers.strokes.get(typedIds()[typedIds().length - 1]).ev;
      eq(ev.source, 'Let $\\int_0^1 x^2\\,dx = \\frac{1}{3}$.', 'source');
      if (ev.outline.h < 1.6 * ev.size) throw new Error(`a fraction this flat: ${ev.outline.h} at size ${ev.size}`);
      first = typedIds().length;
    }],
    ['a_click_elsewhere_commits_and_opens_a_new_box', async () => {
      await click(300, 700);
      type('cd');
      await click(700, 700);
      await waitFor(() => typedIds().length > first, 'the first box as ink');
      if (!box()) throw new Error('no new box');
      first = typedIds().length;
    }],
    ['an_empty_box_leaves_nothing', async () => {
      key('Escape', {}, box());
      await settled();
      eq(typedIds().length, first, 'typed strokes');
      if (document.querySelector('textarea.textbox')) throw new Error('a box is left');
    }],
    ['undo_takes_the_last_text_away', async () => {
      const before = typedIds().length;
      key('z', { ctrlKey: true }, document.body);
      if (typedIds().length >= before) throw new Error('nothing undone');
      await settled();
      eq((await serverState()).strokes.filter(s => s.typeset).length, typedIds().length, 'the record follows');
      key('y', { ctrlKey: true }, document.body);
      eq(typedIds().length, before, 'redo');
      first = before;
    }],
    ['another_tool_commits', async () => {
      await click(300, 1100);
      type('zz');
      eq(document.getElementById('sheet').scrollTop, 0, 'a box opened low on the view scrolls nothing');
      document.querySelector('#tool-group button[data-tool="pen"]').click();
      eq(stevin.tool, 'pen', 'tool');
      await waitFor(() => typedIds().length > first, 'typed ink');
    }],
    ['a_lasso_takes_a_typeset_object_whole', async () => {
      const r = stevin.layers.bboxOf(typedIds().slice(0, 1));
      const [x0, y0] = stevin.layers.toScreen(r.x0, r.y0);
      await drag(loop(x0 - 30, y0 - 30, x0 + 300, y0 + 50), { button: 2 });
      if (!stevin.selection) throw new Error('no selection');
      if (!stevin.selection.ids.every(id => stevin.layers.strokes.get(id).ev.typeset)) throw new Error('not all typeset');
      key('Escape', {}, document.body);
    }],
    ['lean_abbreviations_reach_the_record_as_unicode', async () => {
      key('t', {}, document.body);
      await click(300, 1300);
      for (const ch of '\\forall n \\in \\N, n \\ge 0') type(ch);
      key('Escape', {}, box());
      await waitFor(() => !document.querySelector('textarea.textbox'), 'the box to go');
      await waitFor(() => typedIds().length > first + 1, 'the object');
      await settled();
      const objs = (await serverState()).strokes.filter(s => s.typeset);
      eq(objs[objs.length - 1].source, '∀ n ∈ ℕ, n ≥ 0', 'source');
      key('p', {}, document.body);
    }],
    ['the_page_and_the_record_agree', async () => {
      await settled();
      const st = await serverState();
      eq(st.strokes.length, stevin.layers.strokes.size, 'strokes');
    }],
  ]);
}
