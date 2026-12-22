// Copy to… on the real page (server/copy.py, R-163), and the height of the verbs line it stands on: a row unfolded,
// its Copy to… opens the dialog, which lists the board's other pages; one chosen, Copy sends the row there, where it
// stands. Done on an ordinary row and on a row the tutor wrote (the learner's verbs line), each time with every button of
// the verbs line as tall as Copy to… and on one baseline with it. Rows come on a second socket as the agents.
import { drag, line, waitFor, serverState, run, eq, driverProtocols } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const settled = () => waitFor(() => stevin.link.state === 'open' && stevin.link.unacked === 0, 'the server to ack');
  let agent = null, acked = null, target = null;
  const asAgents = async (ev) => {
    acked = null;
    if (!agent) {
      agent = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?board=${B}&page=${P}&author=agents`, driverProtocols());
      agent.onmessage = (m) => { const d = JSON.parse(m.data); if ((d.type === 'ack' || d.type === 'error') && d.id) acked = d; };
      await waitFor(() => agent.readyState === 1, 'the agents socket');
    }
    agent.send(JSON.stringify({ board: B, page: P, t0: Date.now(), ...ev }));
    await waitFor(() => acked && acked.id === ev.id, `the ack of ${ev.id}`);
    if (acked.type !== 'ack') throw new Error(`${ev.id}: ${acked.reason}`);
  };
  const detail = (id) => document.querySelector(`#claims li[data-key="${id}"] .detail`);
  // every button of the verbs line as tall as Copy to…, the buttons of one line on one baseline
  const sameHeight = (id) => {
    const verbs = [...detail(id).querySelectorAll('.verbs')].find(v => v.querySelector('button.copy'));
    const copy = verbs.querySelector('button.copy').getBoundingClientRect();
    const all = [...verbs.querySelectorAll(':scope > button')].map(b => [b.textContent, b.getBoundingClientRect()]);
    const tall = all.filter(([, r]) => Math.abs(r.height - copy.height) > 0.5).map(([t, r]) => `${t} ${r.height}`);
    eq(tall, [], `as tall as Copy to… (${copy.height})`);
    const lines = new Map();
    for (const [t, r] of all) { const k = Math.round(r.top / 4); lines.set(k, [...(lines.get(k) || []), [t, r.bottom]]); }
    for (const l of lines.values()) eq(new Set(l.map(([, b]) => Math.round(b))).size, 1, `one baseline: ${JSON.stringify(l)}`);
    return all.length;
  };
  const copyTo = async (id, ref) => {
    stevin.margin.select(id);
    await waitFor(() => detail(id) && detail(id).querySelector('button.copy'), `${ref} unfolded with its Copy to…`);
    detail(id).querySelector('button.copy').click();
    await waitFor(() => document.querySelector('.copy-dialog'), 'the copy dialog');
    const d = document.querySelector('.copy-dialog');
    const sel = d.querySelector('select');
    await waitFor(() => [...sel.options].some(o => o.value === target), `page ${target} among the pages to copy to: ${[...sel.options].map(o => o.value)}`);
    eq([...sel.options].map(o => o.value).includes(P), true, 'this page listed too');
    sel.value = target;
    sel.dispatchEvent(new Event('change'));
    await waitFor(() => d.querySelectorAll('select')[1].options.length > 0, 'the branches of the page chosen');
    [...d.querySelectorAll('button')].find(b => b.textContent === 'Copy').click();
    await waitFor(() => /copied to page/.test(d.textContent), `the copy of ${ref}: ${d.textContent}`);
    const there = await (await fetch(`/api/pages/${B}/${target}?strokes=0`)).json();
    const prose = stevin.margin.claims.find(c => c.id === id).prose;
    eq((there.claims || []).some(c => c.prose === prose), true, `${ref} stands on page ${target}`);
    [...d.querySelectorAll('button')].find(b => b.textContent === 'Cancel').click();
  };
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['two_rows_and_another_page', async () => {
      await drag(line([200, 150], [260, 170])); await drag(line([200, 400], [260, 420]));
      await settled();
      const [s1, s2] = (await serverState()).strokes.map(s => s.id);
      await asAgents({ type: 'claim', id: 'c-a', author: 'conjecturer', strokeIds: [s1], short: 'a', prose: 'Every even square is divisible by four.', kind: 'claim', buttons: ['formalise', 'prove'] });
      await asAgents({ type: 'claim', id: 'c-t', author: 'chair', proposedBy: 'chair', strokeIds: [s2], short: 't', prose: 'A group has one identity.', kind: 'claim', buttons: ['formalise', 'prove'] });
      const r = await fetch(`/api/boards/${B}/pages`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      target = String((await r.json()).page);
      await waitFor(() => detail('c-a') === null && document.querySelector('#claims li[data-key="c-t"]'), 'both rows');
    }],
    ['an_ordinary_row_copies_to_another_page', () => copyTo('c-a', 'the row')],
    ['its_verbs_line_is_one_height', () => { if (sameHeight('c-a') < 3) throw new Error('too few buttons'); }],
    ['its_verbs_line_is_one_height_when_narrow', async () => {
      const main = document.querySelector('main'), w = main.style.getPropertyValue('--margin-w');
      main.style.setProperty('--margin-w', '250px');
      try {
        await waitFor(() => document.getElementById('margin').getBoundingClientRect().width < 300, 'the margin narrow');
        const verbs = [...detail('c-a').querySelectorAll('.verbs')].find(v => v.querySelector('button.copy'));
        if (new Set([...verbs.querySelectorAll(':scope > button')].map(b => Math.round(b.getBoundingClientRect().top))).size < 2) throw new Error('the line does not wrap');
        sameHeight('c-a');
      } finally { main.style.setProperty('--margin-w', w); }
    }],
    ['a_row_the_tutor_wrote_copies_to_another_page', async () => {
      // the page as a tutor page for the margin only: the learner's verbs line is the one a row the tutor wrote shows
      const up = stevin.margin.update.bind(stevin.margin);
      stevin.margin.update = (s) => up({ ...s, page: { ...(s.page || {}), kind: 'tutor' } });
      stevin.margin.update({ ...stevin.margin.fold });
      await waitFor(() => stevin.margin.tutoring, 'the margin tutoring');
      await copyTo('c-t', 'the tutor’s row');
      await waitFor(() => detail('c-t').querySelector('.verbs button.learner'), 'the learner’s verbs');
      sameHeight('c-t');
    }],
  ]);
}
