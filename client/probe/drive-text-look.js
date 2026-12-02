// For a screenshot: the same lines committed as ink and, below each, still open in the box, at the three sizes.
import { drag, key, waitFor, sleep } from './drive.js';

export default async function (stevin) {
  try { await look(stevin); } catch (e) { document.title = `error: ${e.message} · boxes ${document.querySelectorAll('textarea.textbox').length} · pending ${document.querySelectorAll('textarea.pending').length} · active ${document.activeElement.tagName} · unacked ${stevin.link.unacked} · ${stevin.link.state} · typed ${[...stevin.layers.strokes.values()].filter(r => r.ev.typed).length} · t ${performance.now() | 0}`; }
}

async function look(stevin) {
  await waitFor(() => stevin.link.state === 'open', 'the link');
  const type = (s) => document.execCommand('insertText', false, s);
  const lines = ['Let x + 1 = 2. Then f(x) is (a, b).', '∀ n ∈ ℕ, x² ≤ 2ⁿ and a₁ → b', 'ΓΔ αβγ ⊆ ∪ ∩ ∞ ± ≠'];
  key('t', {}, document.body);
  let y = 60;
  for (const size of ['small', 'normal', 'large']) {
    document.querySelector(`#text-sizes button[data-size="${size}"]`).click();
    for (const s of lines) {
      await drag([[40, y], [40, y]]); type(s); key('Escape', {}, document.activeElement);
      await waitFor(() => !document.querySelector('textarea.textbox'), 'commit');
      y += size === 'large' ? 52 : size === 'normal' ? 40 : 30;
    }
  }
  await drag([[40, y + 10], [40, y + 10]]); type(lines[0]);
  await drag([[40, y + 10], [40, y + 10]]);           // the box above was committed; this one stays open at the same place
  type(lines[0]);
  await sleep(300);
  document.title = 'done';
}
