// The text tool on the real page (doc/spec/2-page/typed-text-and-keys.md): t, a click, typing, the three
// ways to commit, undo, another tool, and a lasso over typed ink. Typing goes through execCommand('insertText'), which
// fires the browser's own beforeinput and input events.
import { drag, loop, key, waitFor, serverState, run, eq } from './drive.js';

export default async function (stevin) {
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const typedIds = () => [...stevin.layers.strokes.values()].filter(r => r.ev.typed).map(r => r.ev.id);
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
      await waitFor(() => typedIds().length > 0, 'typed ink');
      if (box()) throw new Error('the box is still open');
      first = typedIds().length;
      await settled();
      const st = await serverState();
      eq(st.strokes.filter(s => s.typed).length, first, 'typed strokes in the record');
      const src = st.strokes.find(s => s.typed);
      if (!src.span || src.g === undefined) throw new Error('strokes carry no glyph tags');
    }],
    ['the_ink_lands_where_the_box_stood', async () => {
      await click(300, 900);
      type('Hx');
      const r = box().getBoundingClientRect(), p = document.getElementById('paper').getBoundingClientRect();
      key('Escape', {}, box());
      await waitFor(() => !document.querySelector('textarea.textbox'), 'the box to go');
      const ids = typedIds().slice(first);
      const b = stevin.layers.bboxOf(ids);
      const [x0, y0] = stevin.layers.toScreen(b.x0, b.y0), [, y1] = stevin.layers.toScreen(b.x1, b.y1);
      const dx = x0 - (r.left - p.left), dyTop = y0 - (r.top - p.top), dyBottom = (r.bottom - p.top) - y1;
      if (Math.abs(dx) > 8 || dyTop < -4 || dyBottom < -4) throw new Error(`ink box off the text box: dx ${dx.toFixed(1)} top ${dyTop.toFixed(1)} bottom ${dyBottom.toFixed(1)}`);
      first = typedIds().length;
    }],
    ['escape_commits', async () => {
      await click(300, 500);
      type('ab');
      key('Escape', {}, box());
      await waitFor(() => typedIds().length > first, 'typed ink');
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
      eq((await serverState()).strokes.filter(s => s.typed).length, typedIds().length, 'the record follows');
      key('y', { ctrlKey: true }, document.body);
      eq(typedIds().length, before, 'redo');
      first = before;
    }],
    ['another_tool_commits', async () => {
      await click(300, 1100);
      type('zz');
      document.querySelector('#tool-group button[data-tool="pen"]').click();
      eq(stevin.tool, 'pen', 'tool');
      await waitFor(() => typedIds().length > first, 'typed ink');
    }],
    ['a_lasso_takes_typed_ink_like_any_other', async () => {
      const r = stevin.layers.bboxOf(typedIds().slice(0, 1));
      const [x0, y0] = stevin.layers.toScreen(r.x0, r.y0);
      await drag(loop(x0 - 30, y0 - 30, x0 + 300, y0 + 50), { button: 2 });
      if (!stevin.selection) throw new Error('no selection');
      if (!stevin.selection.ids.every(id => stevin.layers.strokes.get(id).ev.typed)) throw new Error('not all typed');
      key('Escape', {}, document.body);
    }],
    ['lean_abbreviations_reach_the_record_as_unicode', async () => {
      key('t', {}, document.body);
      await click(300, 1300);
      for (const ch of '\\forall n \\in \\N, n \\ge 0') type(ch);
      key('Escape', {}, box());
      await waitFor(() => !document.querySelector('textarea.textbox'), 'the box to go');
      await settled();
      const texts = (await serverState()).texts;
      eq(texts[texts.length - 1].source, '∀ n ∈ ℕ, n ≥ 0', 'source');
      key('p', {}, document.body);
    }],
    ['the_page_and_the_record_agree', async () => {
      await settled();
      const st = await serverState();
      eq(st.strokes.length, stevin.layers.strokes.size, 'strokes');
    }],
  ]);
}
