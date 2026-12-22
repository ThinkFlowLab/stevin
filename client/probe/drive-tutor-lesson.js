// A tutor page's lesson in the margin and the Chair beside it, on the real page (doc/spec/5-agents/tutor.md, R-283,
// R-284): the intake, then the syllabus's sections, a taught one the tutor's text with its rows set in where it names
// them and its conversation folded at its foot; the learner's line at the end of the section being taught, whose
// message is the lesson's; the Chair's panel holding only the conversation beside the lesson, and its width a drag.
// The tutor's and the Chair's events are sent here on a second socket as the agents, since the browser may not send them.
import { key, waitFor, serverState, run, eq, driverProtocols } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  const chair = document.getElementById('chair'), claims = document.getElementById('claims');
  const thread = async () => (await serverState()).thread || [];
  const type = (box, text) => {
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
  const sections = () => [...claims.querySelectorAll(':scope > li.section')];
  const section = (i) => claims.querySelector(`:scope > li.lesson-section[data-lesson="${i}"]`);
  const items = (li) => [...li.querySelectorAll(':scope .sec-items > li')].map(n => (n.dataset.key ? stevin.margin.claims.find(c => c.id === n.dataset.key)?.ref : n.textContent.trim()));
  let opening = null;

  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['before_the_syllabus_the_intake_stands_open_with_the_learner_s_line', async () => {
      opening = (await thread())[0];
      await reply('ch-1', [opening.id], 'What do you already know of groups?', { proposals: [{ id: 'p1', kind: 'task', text: 'Just start' }] });
      await waitFor(() => claims.querySelector('.lesson-intake .turn.tutor'), 'the question in the intake');
      const intake = claims.querySelector('.lesson-intake');
      eq([sections().length, intake.querySelector('.fold-body').hidden, !!intake.querySelector('.lesson-input'),
        [...intake.querySelectorAll('.chair-proposal')].map(b => b.textContent)], [1, false, true, ['Just start']], 'the intake, open, its choice and the line');
      eq(chair.hidden, true, 'the Chair\'s panel is not opened for the lesson');
    }],
    ['a_taught_section_is_the_tutor_s_text_with_its_rows_set_in_where_it_names_them', async () => {
      await row('t-syl', 'ch-2', 'syllabus', 'Syllabus\n1. Groups\n2. Subgroups', { sections: ['Groups', 'Subgroups'] });
      await row('t-d1', 'ch-2', 'definition', 'A group is a set with an associative operation, an identity and inverses.', { section: 1 });
      await row('t-e1', 'ch-2', 'example', 'The integers under addition form a group.', { section: 1 });
      await waitFor(() => stevin.margin.claims.filter(c => c.kind === 'definition' || c.kind === 'example').length === 2, 'the rows in the margin');
      await reply('ch-2', [], '**Definition 1.1** (d1). A *group* is a set $G$ with an operation.\n\nThe point is that $G$ has inverses.\n\n---\n\nIs $\\mathbb{N}$ a group?',
        { model: 'test/m', seconds: 12, cost: 0.01, proposals: [{ id: 'p2', kind: 'task', text: 'Go on: subgroups' }] });
      await waitFor(() => section(1) && section(1).querySelector('.sec-text'), 'section 1 taught');
      eq(sections().map(li => li.querySelector('.sec-title').textContent), ['Intake: what you want to reach, and from where', 'Groups', 'Subgroups'], 'the intake, then the syllabus\'s sections');
      eq(claims.querySelector('.lesson-intake .fold-body').hidden, true, 'the intake folded once the syllabus is written');
      eq(items(section(1)), ['d1', 'The point is that G has inverses.', 'e1'], 'd1 in place of its heading, the text, then the row it did not name');
      const talk = section(1).querySelector('.sec-foot .fold');
      eq([talk.querySelector('.fold-head').textContent.endsWith('the conversation with the tutor on this section · 1'), talk.querySelector('.fold-body').hidden], [true, true], 'the check question folded at the foot');
      eq([...section(1).querySelectorAll('.lesson-foot .chair-proposal')].map(b => b.textContent), ['Go on: subgroups'], 'the next step, in the section being taught');
      eq([section(2).querySelector('.state').textContent, section(2).querySelector('.fold-body').hidden, !!claims.querySelector('.lesson-intake .lesson-input')],
        ['not taught yet', true, false], 'section 2 folded, the line moved to section 1');
    }],
    ['what_the_learner_types_in_the_section_is_the_lesson_s_and_shows_the_tutor_s_wait', async () => {
      type(section(1).querySelector('.lesson-input'), 'Go on');
      await settled();
      const said = (await thread()).slice(-1)[0];
      eq([said.type, said.text, said.aside === undefined], ['say', 'Go on', true], 'a message of the lesson');
      await waitFor(() => section(1).querySelector('.lesson-wait'), 'the tutor\'s wait');
      eq([chair.hidden, !!section(1).querySelector('.lesson-wait .chair-stop')], [true, true], 'its wait and its Stop in the section, the Chair\'s panel closed');
      stevin.margin.lessonTick({ in: 2000, thinking: 5 });
      eq(/2000/.test(section(1).querySelector('.lesson-wait .count').textContent), true, 'its live count');
      await row('t-d2', 'ch-3', 'definition', 'A subgroup is a subset closed under the operation and inverses.', { section: 2 });
      await reply('ch-3', [said.id], '**Definition 2.1** (d2).\n\nA subgroup is a group in its own right.');
      await waitFor(() => section(2) && items(section(2)).includes('d2'), 'section 2 taught');
      eq([items(section(2)), !!section(2).querySelector('.lesson-input'), !!section(1).querySelector('.lesson-input')],
        [['d2', 'A subgroup is a group in its own right.'], true, false], 'the line follows the section being taught');
    }],
    ['a_formula_in_the_lesson_s_text_is_offered_for_the_sheet', async () => {      // client/formulacopy.js, R-99
      const f = section(1).querySelector('li.sec-text .math[data-tex]');
      eq(f && f.dataset.tex, 'G', 'the formula of the tutor\'s text, with its source');
      f.click();
      const menu = document.querySelector('.formula-menu');
      eq([menu.hidden, [...menu.querySelectorAll('button')].map(b => b.textContent).slice(0, 2)], [false, ['Put on the sheet', 'Copy LaTeX']], 'its menu');
      key('Escape');
      await waitFor(() => menu.hidden, 'the menu closed');
    }],
    ['the_chair_s_panel_holds_only_the_conversation_beside_the_lesson', async () => {
      document.getElementById('chair-open').click();
      eq([chair.hidden, chair.querySelectorAll('.chair-thread .turn').length], [false, 0], 'open, and none of the lesson in it');
      type(chair.querySelector('.chair-input'), 'What is an operation?');
      await settled();
      const said = (await thread()).slice(-1)[0];
      eq([said.text, said.aside], ['What is an operation?', true], 'an aside in the record');
      await reply('ch-a', [said.id], 'A map $G \\times G \\to G$.', { aside: true });
      await waitFor(() => chair.querySelectorAll('.chair-thread .turn').length === 2, 'the Chair\'s reply');
      eq(claims.textContent.includes('A map'), false, 'the aside is not in the lesson');
    }],
    ['a_drag_on_the_panel_s_edge_sets_its_width', async () => {
      const edge = chair.querySelector('.panel-resize'), w = chair.getBoundingClientRect().width, x = chair.getBoundingClientRect().left;
      edge.setPointerCapture = () => {};               // a pointer made in the page cannot be captured
      const at = (t, dx, pointerType = 'mouse') => edge.dispatchEvent(new PointerEvent(t, { bubbles: true, cancelable: true, pointerId: 9, pointerType, clientX: x + dx, clientY: 300 }));
      at('pointerdown', 0, 'touch'); at('pointermove', -80, 'touch'); at('pointerup', -80, 'touch');
      eq(chair.getBoundingClientRect().width, w, 'a finger moves nothing');
      at('pointerdown', 0); at('pointermove', -60); at('pointerup', -60);
      const now = chair.getBoundingClientRect().width;
      eq([Math.round(now - w), localStorage.getItem('stevin.panel.chair.width')], [60, String(Math.round(now))], 'wider by the drag, kept');
      localStorage.removeItem('stevin.panel.chair.width');
      chair.style.width = '';
    }],
    ['an_answer_typed_in_the_lesson_goes_on_the_sheet_as_a_typeset_object_with_check_answer', async () => {     // R-285
      await row('t-w1', 'ch-4', 'exercise', 'Give a subgroup of the integers under addition.', { section: 2 });
      await waitFor(() => stevin.margin.claims.some(c => c.kind === 'exercise'), 'the exercise in the margin');
      const w1 = stevin.margin.claims.find(c => c.kind === 'exercise');
      type(section(2).querySelector('.lesson-input'), 'the even integers $2\\mathbb{Z}$');
      await settled();
      const said = (await thread()).slice(-1)[0];
      await reply('ch-5', [said.id], 'Check answer checks it.', { proposals: [{ id: 'p5', kind: 'answer', row: w1.ref, sayId: said.id }] });
      const tap = () => [...claims.querySelectorAll('.chair-proposal')].find(b => b.textContent === `Check this as my answer to ${w1.ref}`);
      await waitFor(tap, 'the tap');
      tap().click();
      const answer = () => [...stevin.layers.strokes.values()].map(r => r.ev).find(e => e.typeset && e.source === said.text);
      await waitFor(answer, 'the typeset answer on the sheet', 15000);
      const obj = answer();
      await settled();
      const st = await serverState();
      const note = st.claims.find(c => c.kind === 'note' && (c.strokeIds || []).includes(obj.id));
      eq([obj.author, note && note.prose, note && note.about], [said.author, said.text, [w1.ref]], 'in the learner\'s name, the note on the exercise word for word');
      eq(st.claims.find(c => c.id === w1.id).record.requests.map(r => r.verb), ['check'], 'Check answer started');
    }],
  ]);
}
