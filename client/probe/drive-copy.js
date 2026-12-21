// A formula copied from the margin and the Chair's conversation (doc/spec/2-page/typed-text-and-keys.md, R-99): a tap
// on a formula opens its menu, "Copy LaTeX" copies its source, "Put on the sheet" waits for the pen's next tap and puts
// a typeset object there; a formula that did not set, prose and a formula in a button are not offered.
import { drag, key, waitFor, serverState, run, eq, driverProtocols } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const menu = () => document.querySelector('.formula-menu');
  const objects = () => [...stevin.layers.strokes.values()].filter(r => r.ev.typeset).map(r => r.ev);
  const click = (x, y) => drag([[x, y], [x, y]]);
  const inMargin = (tex) => [...document.querySelectorAll('#margin .math[data-tex]')].find(s => s.dataset.tex === tex);
  let agent = null, acked = null;
  const asAgents = async (ev) => {
    acked = null;
    if (!agent) {
      agent = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?board=${B}&page=${P}&author=agents`, driverProtocols());
      agent.onmessage = (m) => { const d = JSON.parse(m.data); if ((d.type === 'ack' || d.type === 'error') && d.id) acked = d; };
      await waitFor(() => agent.readyState === 1, 'the agents socket');
    }
    agent.send(JSON.stringify(ev));
    await waitFor(() => acked && acked.id === ev.id, `the ack of ${ev.id}`);
    return acked;
  };
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['a_row_with_formulas_stands_in_the_margin', async () => {
      eq((await asAgents({ type: 'text', id: 't-r', board: B, page: P, author: 'chair', via: 'chair-ask', chairId: 'ch-0', rowKind: 'definition',
        source: 'Let $f(x) = \\frac{x^2}{2}$ on $\\R$.' })).type, 'ack', 'the write');
      await waitFor(() => inMargin('f(x) = \\frac{x^2}{2}'), 'the formula in the margin');
    }],
    ['a_tap_on_a_formula_opens_its_menu_and_not_the_row', async () => {
      const before = stevin.margin.selected;
      inMargin('f(x) = \\frac{x^2}{2}').click();
      if (menu().hidden) throw new Error('no menu');
      eq([...menu().querySelectorAll('button')].map(b => b.textContent), ['Put on the sheet', 'Copy LaTeX'], 'the menu');
      eq(stevin.margin.selected, before, 'the row is not selected by it');
    }],
    ['copy_latex_copies_its_source', async () => {
      menu().querySelector('[data-act="copy"]').click();
      await waitFor(() => menu().querySelector('.formula-menu-note').textContent, 'the note');
      eq(stevin.formulaCopy.copied, '$f(x) = \\frac{x^2}{2}$', 'what was copied');
      key('Escape', {}, document.body);
      if (!menu().hidden) throw new Error('the menu stays open');
    }],
    ['put_on_the_sheet_waits_for_the_next_tap_and_lands_there', async () => {
      inMargin('f(x) = \\frac{x^2}{2}').click();
      menu().querySelector('[data-act="place"]').click();
      if (!menu().hidden) throw new Error('the menu stays open');
      eq(stevin.placing, '$f(x) = \\frac{x^2}{2}$', 'waiting');
      if (document.getElementById('place-hint').hidden) throw new Error('no hint');
      await click(500, 400);
      await waitFor(() => objects().length === 1, 'the object', 15000);
      const o = objects()[0], at = stevin.layers.toPage(500, 400);
      eq([o.source, Math.round(o.x), Math.round(o.y)], ['$f(x) = \\frac{x^2}{2}$', Math.round(at[0]), Math.round(at[1])], 'the object at the tap');
      if (o.outline.h < 1.6 * o.size) throw new Error('the fraction is not set');
      eq(stevin.placing, null, 'no longer waiting');
      if (!document.getElementById('place-hint').hidden) throw new Error('the hint stays');
      await settled();
      eq((await serverState()).strokes.filter(s => s.typeset).map(s => s.source), ['$f(x) = \\frac{x^2}{2}$'], 'in the record');
    }],
    ['one_undo_takes_it_away', async () => {
      key('z', { ctrlKey: true }, document.body);
      eq(objects().length, 0, 'gone');
      key('y', { ctrlKey: true }, document.body);
      eq(objects().length, 1, 'back');
    }],
    ['a_macro_of_the_margin_sets_on_the_sheet_too', async () => {
      inMargin('\\R').click();
      menu().querySelector('[data-act="place"]').click();
      await click(500, 600);
      await waitFor(() => objects().length === 2, 'the object', 15000);
      const o = objects()[1], em = o.size / 0.683;
      if (o.outline.w > 1.2 * em) throw new Error(`\\R set as typed: ${o.outline.w} px wide at ${em} px to the em`);
    }],
    ['escape_cancels_a_waiting_formula', async () => {
      inMargin('\\R').click();
      menu().querySelector('[data-act="place"]').click();
      key('Escape', {}, document.body);
      eq(stevin.placing, null, 'cancelled');
      await click(500, 800);
      await settled();
      eq(objects().length, 2, 'nothing placed');
    }],
    ['prose_and_a_formula_that_did_not_set_are_not_offered', async () => {
      eq((await asAgents({ type: 'chair', id: 'ch-1', board: B, page: P, author: 'chair', role: 'reply', sayIds: [],
        text: 'Compare $\\sum_{k=1}^n k$ with $\\frac{1$ here.' })).type, 'ack', 'the reply');
      document.getElementById('chair-open').click();
      const panel = document.getElementById('chair');
      await waitFor(() => panel.querySelector('.turn.chair .math[data-tex]'), 'the reply shown');
      const raw = panel.querySelector('.turn.chair .math-raw');
      if (!raw) throw new Error('the broken formula set after all');
      raw.click();
      if (!menu().hidden) throw new Error('a menu for a formula that did not set');
      panel.querySelector('.turn.chair .body').click();
      if (!menu().hidden) throw new Error('a menu for prose');
      panel.querySelector('.turn.chair .math[data-tex]').click();
      if (menu().hidden) throw new Error('no menu in the conversation');
      key('Escape', {}, document.body);
    }],
  ]);
}
