// A source on the real page (R-289, client/chair.js, client/papers.js): the Chair's reply proposes fetching a URL (sent
// here on a second socket as the agents, since the browser may not send one); its button says what a tap fetches and shows
// the URL; a tap acks and is taken once; the Papers panel's Sources part lists the source with its URL and who asked,
// and a fetch that fails (no host answers on this test server) shows why and warns on the strip's button.
import { waitFor, run, eq, driverProtocols } from './drive.js';

const URL_ = 'https://www.papers.example.org/sources/Usamo.lean';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), B = q.get('board'), P = q.get('page');
  const panel = document.getElementById('chair');
  const pop = document.getElementById('papers');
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
  const button = () => [...panel.querySelectorAll('.chair-proposal')].find(b => /^(✓ )?Fetch /.test(b.textContent));
  const sources = () => [...pop.querySelectorAll('li.source')];
  await run([
    ['the_page_connects', () => waitFor(() => stevin.link.state === 'open', 'the link')],
    ['the_sources_part_says_how_one_comes', async () => {
      document.getElementById('papers-open').click();
      await waitFor(() => !pop.hidden && pop.querySelector('.sources'), 'the Sources part');
      if (!/Give the Chair a URL/.test(pop.querySelector('.sources').textContent)) throw new Error(pop.querySelector('.sources').textContent);
      document.getElementById('papers-open').click();
    }],
    ['the_chairs_button_says_what_a_tap_fetches_and_shows_the_url', async () => {
      const props = [{ kind: 'fetch', id: 'p1', url: URL_, what: 'the page or file at www.papers.example.org, as the site sends it', why: 'to assess it' }];
      const a = await asAgents({ type: 'chair', id: 'ch-src-1', board: B, page: P, author: 'chair', role: 'reply', t0: Date.now(), sayIds: [],
        text: 'I can fetch that file for the page.', proposals: props });
      eq(a.type, 'ack', `the reply: ${a.reason}`);
      document.getElementById('chair-open').click();
      await waitFor(() => button(), 'the fetch button');
      const t = button().textContent;
      if (!t.includes(URL_) || !/Fetch the page or file at www\.papers\.example\.org/.test(t) || !/to assess it/.test(t)) throw new Error(t);
      if (button().querySelector('.katex')) throw new Error('a URL is never typeset');
    }],
    ['a_tap_is_taken_once', async () => {
      button().click();
      await waitFor(() => button().classList.contains('done') && button().disabled, 'the button done', 8000);
    }],
    ['the_source_is_listed_with_its_url_and_why_it_failed', async () => {
      document.getElementById('chair-open').click();
      document.getElementById('papers-open').click();
      await waitFor(() => sources().length === 1, 's1 listed', 8000);
      await waitFor(() => /not fetched/.test(sources()[0].textContent), 'the fetch to fail', 20000);
      const t = sources()[0].textContent;
      if (!/s1/.test(t) || !/asked by .* on the Chair's proposal/.test(t) || !/⚠/.test(t)) throw new Error(t);
      eq(sources()[0].querySelector('a.source-url').href, URL_, 'the link');
      if (!document.getElementById('papers-open').classList.contains('warn')) throw new Error('the button does not warn');
      eq(pop.querySelectorAll('li.paper').length, 0, 'a source is not a paper');
    }],
  ]);
}
