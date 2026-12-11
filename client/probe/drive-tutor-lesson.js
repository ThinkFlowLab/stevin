// A tutor page's two panels on the real page (doc/spec/5-agents/tutor.md, R-269, R-270): the lesson opens and is laid
// out under the syllabus's sections from the rows the tutor wrote, its outline leads back to a section and to the step
// that wrote a row, only the newest step offers the next one, and a reader elsewhere in the lesson keeps their place;
// the Chair's panel opens beside the lesson, and what is asked there is the page's other conversation. The tutor's and
// the Chair's events are sent here on a second socket as the agents, since the browser may not send them.
import { key, waitFor, serverState, run, eq, driverProtocols } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const tutor = document.getElementById('tutor'), chair = document.getElementById('chair'), sheet = document.getElementById('sheet');
  const list = tutor.querySelector('.chair-thread');
  const thread = async () => (await serverState()).thread || [];
  const type = (panel, text) => {
    const box = panel.querySelector('.chair-input');
    box.focus();
    for (const ch of text) document.execCommand('insertText', false, ch);
    key('Enter', {}, box);
  };
  let agent = null, acked = null;
  const asAgents = async (ev) => {
    acked = null;
    if (!agent) {
      agent = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?board=${B}&page=${P}&author=agents`, driverProtocols());
      agent.onmessage = (m) => { const d = JSON.parse(m.data); if ((d.type === 'ack' || d.type === 'error') && d.id) acked = d; };
      await waitFor(() => agent.readyState === 1, 'the agents socket');
    }
    agent.send(JSON.stringify({ board: B, page: P, ...ev }));
    await waitFor(() => acked && acked.id === ev.id, `the ack of ${ev.id}`);
    if (acked.type !== 'ack') throw new Error(`${ev.id} refused: ${acked.reason}`);
    return acked;
  };
  const reply = (id, sayIds, text, more = {}) => asAgents({ type: 'chair', id, author: 'chair', role: 'reply', sayIds, text, ...more });
  const row = (id, chairId, rowKind, source, more = {}) => asAgents({ type: 'text', id, via: 'chair-ask', chairId, author: 'chair', source, rowKind, ...more });
  const long = (head) => [head, ...Array.from({ length: 30 }, (_, i) => `A paragraph of the lesson, number ${i + 1}, with $x_${i}$ in it.`)].join('\n\n');
  const shown = (panel) => [...panel.querySelectorAll('.chair-thread .turn:not(.thinking)')].map(n => n.dataset.id || n.textContent);
  let opening = null;

  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_lesson_opens_and_the_chair_does_not', async () => {
      await waitFor(() => !tutor.hidden, 'the lesson open');
      eq([chair.hidden, tutor.querySelector('.chair-title').textContent, sheet.classList.contains('tutor-page')], [true, 'The Tutor', true], 'the panels');
      opening = (await thread())[0];
      await waitFor(() => tutor.querySelector('.turn.thinking'), 'the tutor at work on the opening message');
      eq(tutor.querySelector('.turn.thinking .who').textContent, 'The Tutor is writing', 'who is at work');
      eq(tutor.querySelector('.lesson-outline').hidden, true, 'no outline before a syllabus');
    }],
    ['the_intake_stands_before_the_lesson_and_offers_its_choices', async () => {
      await reply('ch-1', [opening.id], 'What do you already know of groups?', { proposals: [{ id: 'p1', kind: 'task', text: 'Just start' }] });
      await waitFor(() => tutor.querySelector('[data-id="ch-1"]'), 'the question shown');
      eq([tutor.querySelectorAll('.lesson-section').length, tutor.querySelectorAll('[data-id="ch-1"] .chair-proposal').length], [0, 1], 'no section yet, one choice');
      if (tutor.querySelector('.turn.thinking')) throw new Error('still shown as at work');
    }],
    ['a_step_is_text_under_its_section_with_its_particulars_folded', async () => {
      await row('t-syl', 'ch-2', 'syllabus', 'Syllabus\n1. Groups\n2. Subgroups', { sections: ['Groups', 'Subgroups'] });
      await row('t-d1', 'ch-2', 'definition', 'A group is a set with an associative operation, an identity and inverses.', { section: 1 });
      await waitFor(() => stevin.margin.claims.some(c => c.kind === 'definition'), 'the rows in the margin');
      await reply('ch-2', [], long('**Definition 1.1** (d1). A *group* is a set $G$ with an operation.'),
        { model: 'test/m', seconds: 12, cost: 0.01, proposals: [{ id: 'p1', kind: 'task', text: 'Go on: subgroups' }] });
      await waitFor(() => tutor.querySelector('[data-id="ch-2"]'), 'the step shown');
      const heads = [...tutor.querySelectorAll('.lesson-section')].map(h => h.textContent);
      eq(heads, ['1. Groups'], 'the sections');
      const before = tutor.querySelector('details.lesson-before');
      eq([before.open, /^Before the lesson/.test(before.querySelector('summary').textContent), !!before.querySelector('[data-id="ch-1"]'), before.nextElementSibling.textContent],
        [false, true, true, '1. Groups'], 'the intake folded to one line over the lesson');
      const step = tutor.querySelector('[data-id="ch-2"]');
      eq([step.classList.contains('step'), step.querySelectorAll('.body strong').length > 0, step.querySelector('.ref-link').textContent], [true, true, 'd1'], 'prose, its row a link');
      const about = step.querySelector('details.about');
      eq([about.open, about.querySelector('summary').textContent, about.querySelector('.who').textContent], [false, '⋯', 'The Tutor · test/m · 12 s · $0.010'], 'who and what it took, folded');
      eq([tutor.querySelectorAll('[data-id="ch-1"] .chair-proposal').length, [...step.querySelectorAll('.chair-proposal')].map(b => b.textContent)],
        [0, ['Go on: subgroups']], 'only the newest step offers the next, in the tutor\'s words');
      eq(step.querySelector('.chair-proposal').classList.contains('next'), true, 'the tutor\'s next step stands out');
    }],
    ['what_the_learner_writes_in_the_lesson_is_the_tutor_s', async () => {
      type(tutor, 'Go on');
      await settled();
      const said = (await thread()).slice(-1)[0];
      eq([said.type, said.text, said.aside === undefined], ['say', 'Go on', true], 'a message of the lesson');
      await waitFor(() => tutor.querySelector('.turn.thinking'), 'the tutor at work');
      const mine = tutor.querySelector(`details.lesson-said[data-says="${said.id}"]`);
      eq([mine.open, mine.querySelector('.turn.say .body').textContent], [true, 'Go on'], 'what was just written shows while the tutor has not gone on');
      await row('t-d2', 'ch-3', 'definition', 'A subgroup is a subset closed under the operation and inverses.', { section: 2 });
      await reply('ch-3', [said.id], long('**Definition 2.1** (d2). A *subgroup* of $G$ is a subset closed under both.'));
      await waitFor(() => tutor.querySelector('[data-id="ch-3"]'), 'the next step');
      const order = [...list.children].map(n => (n.classList.contains('lesson-section') ? n.textContent : n.dataset.says || n.dataset.id));
      eq(order.slice(-3), ['2. Subgroups', said.id, 'ch-3'], 'a message stands with its answer, under that answer\'s section');
      const folded = tutor.querySelector(`details.lesson-said[data-says="${said.id}"]`);
      eq([folded.open, folded.querySelector('summary').textContent], [false, 'your reply'], 'folded to a line once the tutor has gone on');
      eq([...list.children].filter(n => n.matches('.turn.say')).length, 0, 'the lesson\'s text holds no message of the learner\'s in the open');
    }],
    ['a_new_step_is_read_from_its_top_by_a_reader_at_the_end', async () => {
      const step = tutor.querySelector('[data-id="ch-3"]');
      eq(Math.abs(list.scrollTop - (step.offsetTop - 6)) <= 2, true, `the step's top at the panel's (${list.scrollTop} vs ${step.offsetTop})`);
      eq(tutor.querySelector('.lesson-fresh').hidden, true, 'nothing to announce');
    }],
    ['the_outline_leads_to_a_section_and_to_the_step_that_wrote_a_row', async () => {
      const outline = tutor.querySelector('.lesson-outline');
      eq([outline.hidden, outline.querySelector('.lesson-outline-toggle').textContent], [false, '▸ Outline · 2 of 2 sections begun'], 'one line');
      outline.querySelector('.lesson-outline-toggle').click();
      eq([...outline.querySelectorAll('.lesson-goto')].map(b => b.textContent), ['✓ 1. Groups', '✓ 2. Subgroups'], 'the sections');
      eq([...outline.querySelectorAll('.lesson-row')].map(b => b.textContent), ['d1', 'd2'], 'their rows');
      outline.querySelectorAll('.lesson-goto')[0].click();
      const head = tutor.querySelector('.lesson-section[data-section="1"]');
      eq([Math.abs(list.scrollTop - (head.offsetTop - 6)) <= 2, head.classList.contains('lit')], [true, true], 'section 1 at the top, lit');
      outline.querySelectorAll('.lesson-row')[1].click();
      const step = tutor.querySelector('[data-id="ch-3"]');
      eq([Math.abs(list.scrollTop - (step.offsetTop - 6)) <= 2, step.classList.contains('lit')], [true, true], 'the step that wrote d2 at the top, lit');
      outline.querySelector('.lesson-outline-toggle').click();
    }],
    ['a_reader_elsewhere_keeps_their_place_and_is_told_of_a_new_step', async () => {
      list.scrollTop = 0;
      await reply('ch-4', [], long('**Example 2.2.** The even integers are a subgroup of $\\mathbb{Z}$.'));
      await waitFor(() => tutor.querySelector('[data-id="ch-4"]'), 'the step');
      const chip = tutor.querySelector('.lesson-fresh');
      eq([list.scrollTop, chip.hidden], [0, false], 'the place kept, the step announced');
      chip.click();
      const step = tutor.querySelector('[data-id="ch-4"]');
      eq([Math.abs(list.scrollTop - (step.offsetTop - 6)) <= 2, chip.hidden], [true, true], 'the announcement leads to it');
    }],
    ['the_chair_opens_beside_the_lesson', async () => {
      tutor.querySelector('.chair-other').click();
      const t = tutor.getBoundingClientRect(), c = chair.getBoundingClientRect();
      eq([chair.hidden, tutor.hidden, Math.abs(t.right - c.left) <= 1, c.width < t.width], [false, false, true, true], 'both open, the Chair to the right, the narrower');
      eq([chair.querySelector('.chair-title').textContent, shown(chair).length, chair.querySelector('.chair-other').hidden], ['The Chair', 0, false], 'its own conversation, empty');
    }],
    ['a_question_to_the_chair_is_beside_the_lesson', async () => {
      const before = shown(tutor);
      type(chair, 'What is an operation?');
      await settled();
      const said = (await thread()).slice(-1)[0];
      eq([said.text, said.aside], ['What is an operation?', true], 'an aside in the record');
      await waitFor(() => chair.querySelector('.turn.thinking'), 'the Chair at work');
      eq([chair.querySelector('.turn.thinking .who').textContent, !!tutor.querySelector('.turn.thinking'), shown(tutor).length], ['The Chair is thinking', false, before.length],
        'the Chair at work, the lesson as it was');
      await reply('ch-a', [said.id], 'A map $G \\times G \\to G$; d1 uses it.', { aside: true });
      await waitFor(() => chair.querySelector('[data-id="ch-a"]'), 'the Chair\'s reply');
      eq([shown(chair), shown(tutor).length, !!tutor.querySelector('[data-id="ch-a"]'), chair.querySelector('[data-id="ch-a"] .ref-link').textContent],
        [[said.id, 'ch-a'], before.length, false, 'd1'], 'in the Chair\'s panel only');
      eq(chair.querySelector('[data-id="ch-a"]').classList.contains('step'), false, 'a reply of the Chair\'s is no step');
    }],
    ['stop_in_the_chair_s_panel_stops_the_chair', async () => {
      type(chair, 'And an identity?');
      await settled();
      await waitFor(() => chair.querySelector('.chair-stop'), 'Stop');
      chair.querySelector('.chair-stop').click();
      await settled();
      const stop = (await thread()).slice(-1)[0];
      eq([stop.type, stop.aside], ['stop', true], 'the stop names its conversation');
      eq([!!chair.querySelector('.turn.why'), !!tutor.querySelector('.turn.why')], [true, false], 'the Chair asks why, the lesson does not');
    }],
    ['a_live_count_shows_in_its_own_conversation', async () => {
      type(chair, 'It took too long');
      await settled();
      type(chair, 'Once more: an identity?');
      await settled();
      await waitFor(() => chair.querySelector('.turn.thinking'), 'the Chair at work');
      stevin.chairPanel.ticker({ in: 2000, thinking: 5, aside: true });
      eq(/2\.0k/.test(chair.querySelector('.turn.thinking .count').textContent), true, 'the count');
    }],
    ['a_drag_on_a_panel_s_edge_sets_its_width', async () => {
      const edge = tutor.querySelector('.panel-resize'), w = tutor.getBoundingClientRect().width, x = tutor.getBoundingClientRect().left;
      edge.setPointerCapture = () => {};               // a pointer made in the page cannot be captured
      const at = (t, dx, pointerType = 'mouse') => edge.dispatchEvent(new PointerEvent(t, { bubbles: true, cancelable: true, pointerId: 9, pointerType, clientX: x + dx, clientY: 300 }));
      at('pointerdown', 0, 'touch'); at('pointermove', -80, 'touch'); at('pointerup', -80, 'touch');
      eq(tutor.getBoundingClientRect().width, w, 'a finger moves nothing');
      at('pointerdown', 0); at('pointermove', -60); at('pointerup', -60);
      const t = tutor.getBoundingClientRect(), c = chair.getBoundingClientRect();
      eq([Math.round(t.width - w), Math.abs(t.right - c.left) <= 1, localStorage.getItem('stevin.panel.tutor.width')], [60, true, String(Math.round(t.width))],
        'wider by the drag, still beside the Chair, kept');
    }],
    ['panels_dragged_wider_than_the_page_together_lie_one_over_the_other', async () => {
      const kept = tutor.style.width;
      tutor.style.width = '78%';
      window.dispatchEvent(new Event('resize'));
      const t = tutor.getBoundingClientRect(), c = chair.getBoundingClientRect();
      eq([sheet.classList.contains('chair-over'), Math.abs(t.right - c.right) <= 1], [true, true], 'over it, at the edge');
      tutor.style.width = kept;
      window.dispatchEvent(new Event('resize'));
      eq(sheet.classList.contains('chair-over'), false, 'beside it again');
      localStorage.removeItem('stevin.panel.tutor.width');
    }],
    ['each_panel_closes_on_its_own_and_the_lesson_keeps_its_place', async () => {
      const top = list.scrollTop;
      tutor.querySelector('.chair-close').click();
      eq([tutor.hidden, chair.hidden, document.getElementById('tutor-grip').hidden], [true, false, false], 'the lesson closed, the Chair open, the lesson\'s grip there');
      chair.querySelector('.chair-other').click();
      eq([tutor.hidden, list.scrollTop], [false, top], 'the lesson back where it was read');
      chair.querySelector('.chair-close').click();
      eq([chair.hidden, tutor.style.right], [true, ''], 'the lesson at the edge again');
    }],
  ]);
}
