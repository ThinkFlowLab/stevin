// A tap on a region of the page as it stands, for a screenshot (the specification's Figure 2): the region of the row
// `&row=` names (c4), or the first one with rows; the margin scrolls to its rows and they flicker. It writes nothing.
import { drag, waitFor, run } from './drive.js';

export default async function (stevin) {
  const want = new URLSearchParams(location.search).get('row');
  await run([
    ['tapped', async () => {
      await waitFor(() => stevin.link.state === 'open' && (stevin.margin.fold.regions || []).some(g => (g.claimIds || []).length), 'a region with rows');
      document.querySelector('button[data-tool="lasso"]').click();
      const id = want && (stevin.margin.claims.find(c => c.ref === want) || {}).id;
      const g = stevin.margin.fold.regions.find(r => (want ? (r.claimIds || []).includes(id) : (r.claimIds || []).length));
      if (!g) throw new Error(`no region ${want || 'with rows'}`);
      const xs = g.polygon.map(p => p[0]), ys = g.polygon.map(p => p[1]);
      const [x, y] = stevin.layers.toScreen((Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2);
      // headless Chrome's virtual time does not run a smooth scroll to its end: here the scroll is instant, to the same place
      const into = Element.prototype.scrollIntoView;
      Element.prototype.scrollIntoView = function (o) { return into.call(this, typeof o === 'object' ? { ...o, behavior: 'auto' } : o); };
      await drag([[x, y]]);
    }],
  ]);
}
