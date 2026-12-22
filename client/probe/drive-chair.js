// The Chair's panel on the real page (doc/spec/5-agents/chair.md): open it, type with Lean's input,
// send, see the wait, get a reply (sent here on a second socket as the agents, since the browser may not send one) whose
// rows are links, ask the Critic, the ? button, touch ignored, the grip.
import { drag, line, key, waitFor, pause, serverState, run, eq, driverProtocols } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const panel = document.getElementById('chair'), input = () => panel.querySelector('.chair-input');
  const thread = async () => (await serverState()).thread || [];
  let agent = null, strokeId = null, acked = null;
  // the agents' socket: its ack is waited for with waitFor, whose fetches hold Chrome's virtual time (see drive.js)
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
    ['hidden_until_opened_from_the_toolbar', async () => {
      if (!panel.hidden) throw new Error('open at start');
      document.getElementById('chair-open').click();
      if (panel.hidden) throw new Error('did not open');
      if (document.activeElement !== input()) throw new Error('the box has no focus');
    }],
    ['typing_uses_lean_input_and_reaches_no_shortcut', async () => {
      await waitFor(() => stevin.chairPanel.ime, 'the input method');
      input().focus();
      for (const ch of 'Is \\forall n \\in \\N, p e l?') document.execCommand('insertText', false, ch);
      for (const k of ['p', 'e', 'l', 's']) key(k, {}, input());
      eq(stevin.tool, 'pen', 'tool');
      eq(input().value, 'Is ∀ n ∈ ℕ, p e l?', 'the box');
    }],
    ['enter_sends_and_the_record_has_it', async () => {
      key('Enter', {}, input());
      eq(input().value, '', 'the box empties');
      await settled();
      const t = await thread();
      eq([t.length, t[0].type, t[0].text, t[0].source], [1, 'say', 'Is ∀ n ∈ ℕ, p e l?', 'keyboard'], 'the thread');
      await waitFor(() => panel.querySelector('.turn.thinking'), 'the thinking bubble');
      await waitFor(() => /\d+ s/.test(panel.querySelector('.turn.thinking .secs').textContent), 'its seconds');
    }],
    ['the_chair_never_says_it_waits', async () => {       // it follows up instead
      stevin.chairPanel.ticker({ in: 10, thinking: 5 });
      eq(panel.querySelector('.turn.thinking .who').textContent, 'The Chair is thinking', 'thinking');
    }],
    ['a_reply_names_rows_as_links', async () => {
      await drag(line([200, 200], [260, 230]));
      await settled();
      strokeId = (await serverState()).strokes[0].id;
      eq((await asAgents({ type: 'claim', id: 'c-x', board: B, page: P, author: 'conjecturer', strokeIds: [strokeId], short: 'x', prose: 'x is even', kind: 'claim' })).type, 'ack', 'a row');
      await waitFor(() => stevin.margin.claims.some(c => c.ref === 'c1'), 'c1 in the margin');
      const sayId = (await thread())[0].id;
      eq((await asAgents({ type: 'chair', id: 'ch-1', board: B, page: P, author: 'chair', role: 'reply', sayIds: [sayId], text: 'Look at c1, not q7: $c_1$ is fine.' })).type, 'ack', 'the reply');
      await waitFor(() => panel.querySelector('.turn.chair'), 'the reply shown');
      const links = [...panel.querySelectorAll('.turn.chair .ref-link')].map(a => a.textContent);
      eq(links, ['c1'], 'links (q7 does not exist; inside $…$ is not a link)');
      if (panel.querySelector('.turn.thinking')) throw new Error('still shown as thinking');
      panel.querySelector('.ref-link').click();
      eq(stevin.margin.selected, 'c-x', 'the row selected');
    }],
    ['a_reply_in_markdown_is_built_and_its_rows_are_links_outside_fenced_code_and_links', async () => {
      const text = ['## About c1', '', '**Step 1** (c1). The row **c1** stands, *and c1 only*, not q7.', '',
        '- first, **c1** again', '- a code span that is the row, `c1`, is a link; `c1 + 1` is none, nor is [the page on c1](https://example.org/c1)', '',
        '| row | state |', '|---|---|', '| c1 | open |', '', '```lean', 'theorem c1 : True := trivial', '```'].join('\n');
      eq((await asAgents({ type: 'chair', id: 'ch-md', board: B, page: P, author: 'chair', role: 'reply', sayIds: [], text })).type, 'ack', 'the reply');
      await waitFor(() => panel.querySelectorAll('.turn.chair .body').length === 2, 'the reply shown');
      const body = [...panel.querySelectorAll('.turn.chair .body')].pop();
      const count = (sel) => body.querySelectorAll(sel).length;
      eq([body.classList.contains('prose'), getComputedStyle(body).whiteSpace, /\*\*|##|```/.test(body.textContent)], [true, 'normal', false], 'prose, its marks read');
      eq([count('.md-h'), count('p'), count('strong'), count('em'), count('ul > li'), count('table.md-table td'), count('pre.md-code'), count('a.md-link'), count('code.lean-name')],
        [1, 1, 3, 1, 2, 2, 1, 1, 2], 'a heading, a paragraph, bold, emphasis, a list, a table, a fenced block, a link, code');
      const links = [...body.querySelectorAll('.ref-link')];
      eq(links.map(a => `${a.parentElement.tagName} ${a.textContent}`), ['DIV c1', 'P c1', 'STRONG c1', 'EM c1', 'STRONG c1', 'CODE c1', 'TD c1'], 'the row links, in order');
      eq(links[4].closest('li') !== null, true, 'the bold row of the list item');
      eq(count('pre .ref-link, a .ref-link'), 0, 'no row link in a fenced block or in a link');
      stevin.margin.select(null);
      links[2].click();
      eq(stevin.margin.selected, 'c-x', 'the row named in bold selected');
      stevin.margin.select(null);
      links[5].click();
      eq(stevin.margin.selected, 'c-x', 'the row named in a code span selected');
      // the pen: the thread captures it to scroll, and a captured pointer's click goes to the thread, so on a link it
      // is left alone. A pointer made in the page cannot be captured: the calls are counted instead.
      const list = panel.querySelector('.chair-thread'), captured = [];
      list.setPointerCapture = (id) => captured.push(id);
      const pen = (e, t) => e.dispatchEvent(new PointerEvent(t, { bubbles: true, cancelable: true, pointerId: 6, pointerType: 'pen', clientX: 10, clientY: 10 }));
      const taps = [body.querySelector('a.md-link'), body.querySelector('p')].map((e) => { captured.length = 0; pen(e, 'pointerdown'); pen(e, 'pointerup'); return captured.length; });
      delete list.setPointerCapture;
      eq(taps, [0, 1], 'the pen on a link is a tap, on the words the start of a scroll');
    }],
    ['the_mathematicians_own_words_are_shown_as_typed', async () => {
      const first = panel.querySelector('.turn.say .body');
      eq([first.classList.contains('prose'), getComputedStyle(first).whiteSpace], [false, 'pre-wrap'], 'no prose, the line breaks kept');
      const words = '1. **a** and *b* and # c';
      input().focus();
      for (const ch of words) document.execCommand('insertText', false, ch);
      key('Enter', {}, input());
      await settled();
      eq((await thread()).slice(-1)[0].text, words, 'the record');
      const said = [...panel.querySelectorAll('.turn.say .body')].pop();
      eq([said.textContent, said.querySelectorAll('strong, em, ol, li, .md-h').length], [words, 0], 'every mark as typed, none read');
    }],
    ['a_row_the_chair_writes_stands_in_the_margin_with_no_ink', async () => {     // R-104, R-9
      eq((await asAgents({ type: 'text', id: 't-w', board: B, page: P, author: 'chair', via: 'chair-ask', chairId: 'ch-1', rowKind: 'definition',
        source: 'Let $N = 2026$.' })).type, 'ack', 'the write');
      await waitFor(() => stevin.margin.claims.some(c => c.ref === 'd1'), 'd1 in the margin');
      eq(stevin.margin.claims.map(c => c.ref), ['c1', 'd1'], 'after the row with ink');
      if ([...stevin.layers.strokes.values()].some(r => r.ev.typed)) throw new Error('typed ink on the sheet');
      [...document.querySelectorAll('#claims li')].find(li => li.dataset.id === 'c-t-w').click();
      eq(stevin.margin.selected, 'c-t-w', 'selected, with no ink to light');
    }],
    ['a_finger_scrolls_the_thread_and_a_palm_taps_nothing', async () => {
      const list = panel.querySelector('.chair-thread');
      eq(getComputedStyle(list).touchAction, 'pan-y', 'the thread pans with a finger');
      const b = panel.querySelector('.chair-critic');
      const before = (await thread()).length;
      // the pen hovering over the paper a moment ago: a touch now is the palm
      document.getElementById('sheet').dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerId: 3, pointerType: 'pen', clientX: 300, clientY: 300 }));
      b.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerId: 7, pointerType: 'touch' }));
      b.click();                                       // the click a touch tap makes
      await pause(300);
      eq((await thread()).length, before, 'nothing sent by the palm');
      if (b.disabled) throw new Error('the button took the palm');
      await pause(1000);                               // the pen gone: a finger's tap counts (the next step taps the Critic choice)
      b.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerId: 7, pointerType: 'touch' }));
    }],
    ['the_critic_choice_asks_for_a_reading', async () => {
      panel.querySelector('.chair-critic').click();
      await settled();
      const ask = (await thread()).find(e => e.critic);
      eq([ask && ask.critic, ask && ask.type], ['ch-1', 'say'], 'the ask');
    }],
    ['the_question_mark_asks_where_am_i', async () => {
      document.getElementById('chair-ask').click();
      await settled();
      const last = (await thread()).slice(-1)[0];
      eq([last.source, last.text.startsWith('Where am I on this page')], ['button', true], 'the fixed question');
    }],
    ['a_proposal_does_nothing_until_tapped', async () => {
      const proposals = [{ id: 'p1', kind: 'forget', row: 'c1' }, { id: 'p2', kind: 'ink', text: '∀ n, n² ≥ 0', beside: 'c1' }];
      eq((await asAgents({ type: 'chair', id: 'ch-2', board: B, page: P, author: 'chair', role: 'reply', sayIds: [], text: 'Two things to do.', proposals })).type, 'ack', 'the reply');
      // the ink proposal, as an older reply may carry it, is not offered: the Chair puts no text on the sheet (R-104)
      await waitFor(() => panel.querySelectorAll('.chair-proposal').length === 1, 'one proposal shown');
      if (!stevin.margin.claims.some(c => c.ref === 'c1')) throw new Error('c1 went before the tap');
    }],
    ['a_tapped_forget_takes_the_row_and_ctrl_z_brings_it_back', async () => {
      panel.querySelectorAll('.chair-proposal')[0].click();
      await waitFor(() => !stevin.margin.claims.some(c => c.ref === 'c1'), 'c1 forgotten');
      key('z', { ctrlKey: true }, document.body);
      await waitFor(() => stevin.margin.claims.some(c => c.ref === 'c1'), 'c1 back');
    }],
    ['an_older_replys_ink_proposal_is_not_offered', async () => {
      await settled();
      if ([...stevin.layers.strokes.values()].some(r => r.ev.typed)) throw new Error('typed ink on the sheet');
      const reply = (await thread()).find(e => e.id === 'ch-2');
      eq(reply.taken, ['p1'], 'only the forget taken');
    }],
    ['the_count_comes_live_and_stop_asks_why', async () => {
      input().focus();
      document.execCommand('insertText', false, 'How do I fix this?');
      key('Enter', {}, input());
      await settled();
      await waitFor(() => panel.querySelector('.turn.thinking .chair-stop'), 'the stop button');
      const sayId = (await thread()).slice(-1)[0].id;
      agent.send(JSON.stringify({ type: 'ticker', sayIds: [sayId], in: 9200, thinking: 113681, answer: 0, usd: 0.139, calls: 1 }));
      await waitFor(() => /↑ 9\.2k · ↓ 113\.7k thinking · \$0\.139/.test(panel.querySelector('.turn.thinking .count').textContent), 'the count');
      // a task's steps, one line each, under the bubble (doc/spec/5-agents/chair.md)
      agent.send(JSON.stringify({ type: 'ticker', sayIds: [sayId], in: 9200, thinking: 113681, answer: 0, usd: 0.139, calls: 1, steps: ['wrote c1', 'formalising c1'] }));
      await waitFor(() => panel.querySelectorAll('.turn.thinking .steps div').length === 2, 'the steps');
      eq([...panel.querySelectorAll('.turn.thinking .steps .ref-link')].map(a => a.textContent), ['c1', 'c1'], 'rows in the steps as links');
      panel.querySelector('.chair-stop').click();
      await settled();
      const t = await thread();
      eq([t.slice(-1)[0].type, t.slice(-1)[0].sayIds], ['stop', [sayId]], 'the stop in the record');
      if (panel.querySelector('.turn.thinking')) throw new Error('still thinking');
      await waitFor(() => panel.querySelector('.turn.why'), 'the question why');
      [...panel.querySelectorAll('.turn.why .chair-proposal')].find(b => b.textContent === 'It took too long').click();
      await settled();
      const why = (await thread()).slice(-1)[0];
      eq([why.text, !!why.stopReason], ['It took too long', true], 'the reason');
      if (panel.querySelector('.turn.why')) throw new Error('the question stays');
      if (panel.querySelector('.turn.thinking')) throw new Error('a reason is no new question');
    }],
    ['an_offer_is_a_task_tap_and_a_statement_a_way_to_it', async () => {
      const proposals = [{ id: 'p1', kind: 'task', text: 'Formalise the whole result as one claim' }, { id: 'p2', kind: 'show', row: 'c1' }];
      eq((await asAgents({ type: 'chair', id: 'ch-3', board: B, page: P, author: 'chair', role: 'reply', sayIds: [], text: 'c1 is written.',
        proposals, steps: ['wrote c1', 'formalising c1', 'c1 done'] })).type, 'ack', 'the reply');
      await waitFor(() => panel.querySelector('.turn.chair details.steps'), 'the steps kept with the reply');
      eq(panel.querySelector('.turn.chair details.steps summary').textContent, '3 steps', 'their summary');
      const [task, show] = [...panel.querySelectorAll('.chair-proposal')].slice(-2);
      eq(task.textContent.startsWith('Do it: Formalise the whole result'), true, 'the offer');
      stevin.margin.select(null);
      show.click();
      eq(stevin.margin.selected, 'c-x', 'the way to the statement selects the row');
      task.click();
      await settled();
      await waitFor(async () => (await thread()).slice(-1)[0].text === 'Formalise the whole result as one claim', 'the message the tap sends');
      const reply = (await thread()).find(e => e.id === 'ch-3');
      eq(reply.taken, ['p1'], 'the offer taken once');
      await waitFor(() => panel.querySelector('.turn.thinking'), 'the Chair at work on it');
    }],
    ['a_research_task_is_a_proposal_with_its_target_and_the_tap_is_the_mathematicians_request', async () => {
      const proposals = [{ id: 'p1', kind: 'research', row: 'c1', question: 'Is $n^2 \\ge 0$ stated for every integer?', usd: 2, minutes: 20 }];
      eq((await asAgents({ type: 'chair', id: 'ch-4', board: B, page: P, author: 'chair', role: 'reply', sayIds: [], text: 'A long search may find it.', proposals })).type, 'ack', 'the reply');
      await waitFor(() => [...panel.querySelectorAll('.chair-proposal')].some(b => b.textContent.startsWith('Research c1')), 'the proposal');
      const prop = [...panel.querySelectorAll('.chair-proposal')].find(b => b.textContent.startsWith('Research c1'));
      if (!prop.querySelector('.katex')) throw new Error('the question\'s formula is not typeset');
      eq(prop.querySelector('.small').textContent, ' · its target: $2.00 and 20 minutes', 'the target, as plain text');
      prop.click();
      await settled();
      await waitFor(async () => (await serverState()).claims.find(c => c.id === 'c-x').record.requests.some(r => r.verb === 'research'), 'the request');
      const req = (await serverState()).claims.find(c => c.id === 'c-x').record.requests.find(r => r.verb === 'research');
      eq([req.question, req.by], ['Is $n^2 \\ge 0$ stated for every integer?', undefined], 'the question, and the tap the mathematician\'s');
      eq((await thread()).find(e => e.id === 'ch-4').taken, ['p1'], 'taken once');
    }],
    ['a_palm_on_the_panel_does_nothing', async () => {
      const before = stevin.layers.strokes.size;
      const r = panel.getBoundingClientRect();
      const ev = (t) => new PointerEvent(t, { bubbles: true, cancelable: true, pointerId: 9, pointerType: 'touch', clientX: r.left + 50, clientY: r.top + 200, buttons: t === 'pointerup' ? 0 : 1 });
      for (const t of ['pointerdown', 'pointermove', 'pointerup']) panel.dispatchEvent(ev(t));
      eq(stevin.layers.strokes.size, before, 'strokes');
      if (panel.hidden) throw new Error('the panel closed');
    }],
    ['the_grip_opens_it_with_a_mouse_drag', async () => {
      const close = panel.querySelector('.chair-close');
      close.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerId: 1, pointerType: 'mouse' }));   // as a real click starts
      close.click();
      if (!panel.hidden) throw new Error('did not close');
      const g = document.getElementById('chair-grip').getBoundingClientRect(), p = document.getElementById('paper').getBoundingClientRect();
      const x = g.left + g.width / 2 - p.left, y = g.top + g.height / 2 - p.top;
      await drag(line([x, y], [x - 80, y], 8), { target: document.getElementById('chair-grip') });
      if (panel.hidden) throw new Error('the drag did not open it');
      await pause(50);
    }],
    ['opened_after_a_pen_or_finger_the_text_box_waits_for_a_tap', async () => {
      // the tablet's on-screen keyboard would cover half the screen; after a mouse the box takes the keys
      const button = document.getElementById('chair-open'), input = panel.querySelector('.chair-input');
      const openWith = (pointerType) => {
        stevin.chairPanel.setOpen(false); input.blur();
        button.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerId: 1, pointerType }));
        button.click();
        if (panel.hidden) throw new Error(`did not open after ${pointerType}`);
        return document.activeElement === input;
      };
      eq([openWith('pen'), openWith('touch'), openWith('mouse')], [false, false, true], 'focused after pen, touch, mouse');
    }],
    ['a_notice_marks_the_button_until_it_is_read_and_leads_to_its_check_mark', async () => {
      const button = document.getElementById('chair-open'), marked = () => button.classList.contains('unread');
      await fetch('/api/consent', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: '{"web_research": false}' });
      stevin.chairPanel.setOpen(false);
      await asAgents({ type: 'chair', id: 'notice-web_research', board: B, page: P, author: 'chair', t0: Date.now(), role: 'notice',
        component: 'web_research', text: 'Web research is off. You can allow it in the settings.' });
      eq(acked.type, 'ack', 'the server keeps it');
      await waitFor(marked, 'the mark on the Chair’s button');
      if (!panel.hidden) throw new Error('a notice opened the panel');
      if (getComputedStyle(button, '::after').width !== '9px') throw new Error('the mark is not drawn');
      stevin.chairPanel.setThread((await thread()));                // as a reload does
      if (!marked()) throw new Error('a reload took the mark away unread');
      button.click();
      if (marked()) throw new Error('read, and still marked');
      stevin.chairPanel.setOpen(false);
      stevin.chairPanel.setThread((await thread()));
      if (marked()) throw new Error('marked again after it was read');
      button.click();
      const link = panel.querySelector('.turn.notice button');
      link.click();
      const box = () => document.querySelector('#consent-rows input[data-component="web_research"]');
      await waitFor(() => box() && box().closest('label').classList.contains('pointed'), 'its check-mark pointed at');
      if (document.getElementById('settings').hidden || document.querySelector('#settings section[data-tab="services"]').hidden) throw new Error('the gear is not open at Services');
      if (box().checked) throw new Error('the link ticked it');
      box().click();
      await waitFor(() => /is on now/.test(panel.querySelector('.turn.notice button').textContent), 'the notice to say it is on');
      document.getElementById('settings').hidden = true;
    }],
  ]);
  if (agent) agent.close();
}
