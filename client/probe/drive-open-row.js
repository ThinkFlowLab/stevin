// A row opened as the mathematician opens it, for a screenshot (the specification's Figure 15): the row `&row=` names
// (c4) selected, its detail drawn, its tree's first node opened and the tree in view; `&press=` taps a button of its
// detail by its words (program). It writes nothing.
import { waitFor, run, pause } from './drive.js';

export default async function (stevin) {
  const q = new URLSearchParams(location.search), want = q.get('row'), press = q.get('press');
  await run([
    ['opened', async () => {
      await waitFor(() => stevin.link.state === 'open' && stevin.margin.claims.some(c => c.ref === want), `the row ${want}`);
      const c = stevin.margin.claims.find(k => k.ref === want);
      stevin.margin.select(c.id);
      await pause(300);
      const li = document.querySelector(`#claims > li[data-key="${c.id}"]`);
      const node = li && li.querySelector('.detail .tree .fold-head');
      if (node) { node.click(); await pause(300); }
      const now = document.querySelector(`#claims > li[data-key="${c.id}"]`);     // the click drew the margin again
      const tree = now && now.querySelector('.detail .tree');
      (tree || now).scrollIntoView({ block: 'start' });
      if (tree) document.getElementById('margin-body').scrollTop -= 160;     // the row's own lines above its tree
      const b = press && [...now.querySelectorAll('.detail button')].find(x => x.textContent === press);   // &press=program
      if (b) { b.click(); await pause(800); now.scrollIntoView({ block: 'start' }); }
    }],
  ]);
}
