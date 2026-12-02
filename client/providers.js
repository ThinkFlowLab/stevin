// "Providers" in the gear's Models tab (doc/spec/2-page/toolbar-strip-and-gear.md, doc/spec/6-runtime/providers.md):
// for each model, the providers its calls go to, the most trusted first, and those they leave out, per kind of call,
// each with its reason, whether a scan, a trial, a probe or passing failures excluded it, and since when. "Probe again"
// has a provider that is left out checked now by the scan's standard (PUT /api/providers); passed, it is used again.
// The check-mark above allows one probe asking in an hour of use. The server decides (server/providers.py); this only
// shows and asks.

import { el } from './margin.js';

const KIND = { text: 'calls without an image', image: 'calls with an image' };
// A row is short: the failure as a sign with its count, and in brackets who found it and when. Each sign's words are
// its tooltip and the legend under the list.
const SIGN = { runaway: '\u{1F3C3}', cut: '\u2702\uFE0F', silent: '\u{1F910}' };
const SCAN = '\u{1F4CA}', PROBE = '\u23F1\uFE0F';
const MEANS = { runaway: 'the reasoning ran away', cut: 'cut mid-thought', silent: 'no answer' };
const signs = (why) => String(why || '').replace(/\b(runaway|cut|silent)\b/g, (w) => SIGN[w]);
const SOURCE = { scan: (x) => `${SCAN} ${x.since}`, trial: (x) => `trial ${x.since}`,
  probe: (x) => `${PROBE} ${x.since}`, learned: (x) => `here ${x.since}, until ${x.until}` };
const SOURCE_MEANS = { scan: 'measured by a scan', trial: 'convicted in a trial', probe: 'it failed a probe', learned: 'failed here; it comes back by itself' };
export const LEGEND = `${SIGN.runaway} ${MEANS.runaway} · ${SIGN.cut} ${MEANS.cut} · ${SIGN.silent} ${MEANS.silent} · ${SCAN} a scan · ${PROBE} a probe`;
const OLD_DAYS = 30;            // a scan older than this says so: providers change their serving
const PROMPT_TOKENS = 8000;     // a long call, for the most a probe's asking can cost
const POLL_MS = 2000;           // while a probe runs, its count is read again this often

export class Providers {
  /** `box`: the element the models go in; `probes`: the check-mark and `note` the line under it. */
  constructor(box, probes, note) {
    this.box = box;
    this.probes = probes;
    this.note = note;
    this.data = null;
    this.prices = null;           // {model id: {in, out}} in dollars per million tokens, from the catalogue
    this.open = new Set();        // the models whose detail is open, kept across a reload
    this.timer = null;
    if (probes) probes.addEventListener('change', () => {
      probes.disabled = true;
      this.put({ probes: probes.checked }).catch(() => { probes.checked = !probes.checked; }).finally(() => { probes.disabled = false; });
    });
  }

  async load() {
    if (!this.prices) {
      try {
        const c = await (await fetch('api/models/catalogue')).json();
        this.prices = Object.fromEntries((c.models || []).map(m => [m.id, m]));
      } catch (_) { this.prices = null; }
    }
    const r = await fetch('api/providers');
    if (r.ok) this.show(await r.json());
    return this.data;
  }

  async put(body) {
    const r = await fetch('api/providers', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `refused (HTTP ${r.status})`);
    this.show(d);
  }

  /** The most one probe asking can cost for these models, in dollars, or null when their prices are not known. */
  most(d) {
    if (!this.prices) return null;
    const costs = (d.models || []).map(m => this.prices[m.model]).filter(p => p && p.out != null)
      .map(p => (d.cap * p.out + PROMPT_TOKENS * (p.in || 0)) / 1e6);
    return costs.length ? Math.max(...costs) : null;
  }

  show(d) {
    this.data = d;
    if (this.probes) this.probes.checked = d.probes !== false;
    if (this.note) {
      const most = this.most(d);
      this.note.textContent = `One provider is asked one probe in any hour in which you work${most == null ? '' : `: at most $${most.toFixed(2)} an hour for these models`}`
        + `, each reply cut at ${d.cap} tokens. It lets a provider that has recovered come back, so a call has more providers to turn to when one is busy,`
        + ' and it checks the providers Stevin trusts, so one that starts to fail is caught by a probe before it is caught by your work.';
    }
    this.box.replaceChildren();
    if (!(d.models || []).length) {
      this.box.append(el('p', 'small', 'No provider is left out: no scan is on record and no provider has failed here. ./stevinctl providers scan measures them.'));
    }
    for (const m of d.models || []) this.box.append(this.model(m));
    if ((d.models || []).length) this.box.append(el('p', 'small providers-legend', LEGEND));
    // a probe in progress: its count is read again until it ends
    const busy = (d.models || []).some(m => Object.values(m.kinds).some(k => k.excluded.some(x => x.probing)));
    clearTimeout(this.timer);
    if (busy) this.timer = setTimeout(() => this.load().catch(() => {}), POLL_MS);
  }

  model(m) {
    const det = el('details', 'providers-model');
    det.dataset.model = m.model;
    det.open = this.open.has(m.model);
    det.addEventListener('toggle', () => { if (det.open) this.open.add(m.model); else this.open.delete(m.model); });
    const out = Object.keys(KIND).map(k => (m.kinds[k] || { excluded: [] }).excluded.length);
    const sum = el('summary', null, m.model.split('/').pop());
    sum.append(el('span', 'small', ` · ${out[0] + out[1] ? `${out[0]} left out for text, ${out[1]} for an image` : 'no provider left out'}`
      + ` · ${m.scanned ? `scanned ${m.scanned}` : 'not scanned'}`));
    if (m.scanned && (Date.now() - Date.parse(m.scanned)) / 86400000 > OLD_DAYS)
      sum.append(el('span', 'small warn', ' · measured over a month ago: ./stevinctl providers scan measures again'));
    det.append(sum);
    for (const [kind, words] of Object.entries(KIND)) {
      const k = m.kinds[kind];
      if (!k) continue;
      det.append(el('div', 'small providers-kind', `For ${words}:`));
      const one = (u) => u.provider + (u.putBack ? ` (put back ${u.putBack}; the scan had: ${u.was})`
        : ` (trust ${u.trust.toFixed(2)}${u.asked ? `, ${u.answered} of ${u.asked}` : ', not measured'})`);
      det.append(el('div', 'small providers-used', k.used.length
        ? `in use, the most trusted first: ${k.used.map(one).join(', ')}, and any provider not met yet`
        : 'in use: any provider not listed here'));
      for (const x of k.excluded) det.append(this.row(m.model, kind, x));
    }
    return det;
  }

  row(model, kind, x) {
    const row = el('div', 'row providers-out');
    row.dataset.provider = x.provider;
    row.dataset.kind = kind;
    const said = (why, by, title) => { const s = el('span', 'small providers-why', `${signs(why)} (${by})`); s.title = `${why}: ${title}`; return s; };
    row.append(el('b', null, x.provider));
    // a provider a probe excluded has that probe as its reason: said once
    if (!(x.source === 'probe' && x.probed)) row.append(said(x.why, (SOURCE[x.source] || SOURCE.scan)(x), SOURCE_MEANS[x.source] || SOURCE_MEANS.scan));
    const run = x.probe ? `${x.probe.asked} asked, ${x.probe.failed} failed` : '';
    if (x.probing) { row.append(el('span', 'small providers-probing', ` · being probed${run ? `: ${run}` : ' (the first asking can take minutes)'}`)); return row; }
    if (run) row.append(el('span', 'small', ` · probe in progress: ${run}`));
    // the row's reason stays the one that excluded the provider: a probe that failed since is said beside it
    else if (x.probed) { const s = said(x.probed.why, `${PROBE} ${x.probed.at}`, 'a probe it failed; it stays left out'); s.classList.add('providers-probed'); row.append(s); }
    if (x.source === 'learned') return row;        // a passing failure: it comes back by itself on the day said
    const again = el('button', null, 'Probe again');
    again.type = 'button';
    again.title = `ask ${x.provider} the probes for ${model.split('/').pop()}'s ${KIND[kind]} now (it spends money, and ends at the second failure); passed, it is used again`;
    again.addEventListener('click', () => {
      again.disabled = true;
      this.put({ model, provider: x.provider, kind }).catch((err) => { again.disabled = false; again.textContent = 'Probe again (refused)'; again.title = err.message; });
    });
    row.append(again);
    return row;
  }
}
