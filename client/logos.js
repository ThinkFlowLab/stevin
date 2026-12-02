// A model's icon: its vendor's logo with its price as dollar signs. The vendor is the model id's first part
// (after its upstream's name and a colon, `local:Qwen/Qwen3-32B`, when the model is not the default upstream's); the logo is a file in vendor/logos/ (never fetched from elsewhere), or a circle with the vendor's initial.
// The price is the output price per million tokens, on a logarithmic scale: the number of $ is the decade (none under
// $1, one from $1, two from $10, three from $100), the colour the 1-2-5 step within it (bronze from 1, silver from 2,
// gold from 5). So Sonnet at $10 is $$ bronze, Opus at $20 $$ silver, Fable at $50 $$ gold.

export const LOGOS = {
  anthropic: 'anthropic.svg', openai: 'openai.svg', google: 'google.svg', microsoft: 'microsoft.svg',
  deepseek: 'deepseek.png', qwen: 'qwen.png', mistralai: 'mistralai.png', 'meta-llama': 'meta-llama.png',
  moonshotai: 'moonshotai.png', cohere: 'cohere.png', 'x-ai': 'x-ai.png', 'z-ai': 'z-ai.png', minimax: 'minimax.png',
  nvidia: 'nvidia.png', amazon: 'amazon.png', inclusionai: 'inclusionai.png',
};

/** The upstream a model id names before a colon (`local` in `local:Qwen/Qwen3-32B`), or '' for the default's: a colon
 *  after the first `/` (`openai/gpt-6-luna:batch`) is the id's own (proxy/upstreams.py). The page does not know the
 *  configured names, so a server's own bare id with a colon (`qwen3:32b`) reads as one here: only its label is wrong. */
export function upstreamOf(id) {
  const s = String(id || '').trim();
  const i = s.indexOf(':'), j = s.indexOf('/');
  return i > 0 && (j < 0 || i < j) ? s.slice(0, i) : '';
}

/** The id without its upstream's name. */
export const withoutUpstream = (id) => { const u = upstreamOf(id); return u ? String(id).trim().slice(u.length + 1) : String(id || '').trim(); };

/** The vendor of a model id: `~anthropic/claude-fable-latest`, `openai/gpt-6-luna:batch` and `local:Qwen/Qwen3-32B` alike. */
export function vendorOf(id) {
  const s = withoutUpstream(id).replace(/^~/, '');
  return s.includes('/') ? s.split('/')[0].toLowerCase() : '';
}

/** The id without its vendor, for a short label, with its upstream's name when it is not the default's. */
export const shortName = (id) => { const u = upstreamOf(id); const n = String(id || '').split('/').pop(); return u ? `${n} · ${u}` : n; };

/** The dollar signs of an output price in dollars per million tokens: `{signs, tier}`, tier null when there are none. */
export function badge(outPerM) {
  const v = Number(outPerM);
  if (outPerM == null || outPerM === '' || !Number.isFinite(v) || v < 1) return { signs: 0, tier: null };
  const decade = Math.floor(Math.log10(v) + 1e-9);
  const lead = v / 10 ** decade;                   // 1 <= lead < 10
  return { signs: Math.min(3, decade + 1), tier: lead >= 5 - 1e-9 ? 'gold' : lead >= 2 - 1e-9 ? 'silver' : 'bronze' };
}

/** Dollars per million tokens as the lists show them. */
export const money = (v) => (v == null ? '?' : `$${v < 10 ? (+v).toFixed(2) : (+v).toFixed(0)}`);

/** In words, for a title: "$4.00 in / $20.00 out per M tokens", or why there is no price. */
export function priceWords(entry, { known = true } = {}) {
  if (!entry) return known ? 'no price: not in OpenRouter’s catalogue (a model on your own machine costs nothing here)' : 'the prices did not come';
  return `${money(entry.in)} in / ${money(entry.out)} out per M tokens`;
}

/** The icon of a model: `<span class="model-icon">` with the logo (or the initial) and the dollar signs over it. */
export function modelIcon(id, entry, { size = 22 } = {}) {
  const box = document.createElement('span');
  box.className = 'model-icon';
  box.style.setProperty('--size', `${size}px`);
  const vendor = vendorOf(id);
  if (LOGOS[vendor]) {
    const img = document.createElement('img');
    img.src = new URL(`./vendor/logos/${LOGOS[vendor]}`, import.meta.url).href;
    img.alt = ''; img.draggable = false;
    box.append(img);
  } else {
    const m = document.createElement('span');
    m.className = 'monogram';
    m.textContent = (vendor || shortName(id) || '?').charAt(0).toUpperCase();
    box.append(m);
  }
  const { signs, tier } = badge(entry && entry.out);
  if (signs) {
    const d = document.createElement('span');
    d.className = `dollars ${tier}`;
    d.textContent = '$'.repeat(signs);
    box.append(d);
  }
  box.dataset.vendor = vendor;
  box.dataset.badge = signs ? `${signs}${tier}` : '';
  return box;
}
