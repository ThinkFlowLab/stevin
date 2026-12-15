// The toolbar's Report button (doc/spec/5-agents/report.md). A tap opens a menu:
//  - "Write the report": the Chair writes it as a job of the page's driver (an outline, its sections, the Critic's
//    reading; a few minutes, under the daily limit); it may first ask about the story in its panel;
//  - "Quick report": the facts alone, prose by code, at once;
//  - "Download the last": the newest written report, when there is one.
// While the Chair writes, the button pulses, the strip shows the stage and the seconds (invariant 8), and a tap stops it
// (R-76); while the Chair asks, a tap writes it with what the page says. When the report this tab asked for is done, it
// is downloaded, and the strip says what came back.

import { fetchFile, fileName, saveBlob } from './download.js';

/** What the strip says once a quick report's zip is in: from the headers the route sets (server/app.report_said). */
export function reportSaid(h, seconds) {
  const pages = h.get('X-Report-Pages'), why = h.get('X-Report-Why'), errors = Number(h.get('X-Report-Errors') || 0);
  const took = `${seconds.toFixed(1)} s`;
  if (!pages) return { text: `report: saved without a PDF (${why || 'not compiled'}) · ${took}`, warn: true };
  return { text: `report: ${pages} pages${errors ? `, ${errors} TeX errors` : ''} · ${took}`, warn: errors > 0 };
}

export { fileName };                // re-exported for any caller of this module

/** The report the button is about: the newest that is being written or asks, else none. */
export function current(reports) {
  return [...(reports || [])].reverse().find(r => ['requested', 'running', 'asking'].includes(r.status)) || null;
}

const secs = (t0) => Math.max(0, Math.round((Date.now() - (t0 || Date.now())) / 1000));
export const clock = (s) => (s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`);

/** The strip's piece for a report: {text, warn} or null. */
export function reportView(r, tick = null) {
  if (!r) return null;
  if (r.status === 'requested' || r.status === 'running') {
    const stop = r.stopAsked ? 'stopping' : 'tap Report to stop';
    // the model call's live count (a `ticker`, never logged): what is being written now, so a call that runs away shows
    const live = tick && tick.reportId === r.id && !tick.final && Date.now() - tick.at < 10000
      ? ` · ${(tick.thinking + tick.answer).toLocaleString('en')} tokens` : '';
    return { text: `Chair: report · ${r.stage || 'starting'}${live} · ${clock(secs(r.t0))} · ${stop}`, warn: false };
  }
  if (r.status === 'asking') return { text: 'Chair: report · asks you about the story in its panel; answer there, or tap Report to write it with what the page says', warn: false };
  if (r.status === 'done') {
    const left = (r.objections || []).length;
    const pdf = r.pdf ? `${r.pages} pages` : `no PDF (${r.why || 'not compiled'})`;
    return { text: `report: ${pdf}` + (left ? `, ${left} open objection${left > 1 ? 's' : ''} of the Critic` : '')
                   + (r.fallback ? ', prose by code' : '') + ` · ${clock(Math.round(r.seconds || 0))}` + (r.cost ? ` · $${r.cost.toFixed(3)}` : ''),
             warn: !r.pdf || !!r.fallback };
  }
  if (r.status === 'failed') return { text: `report failed: ${r.error || '?'}`, warn: true };
  if (r.status === 'stopped') return { text: `report: ${r.why || 'stopped'}`, warn: false };
  return null;
}

const SAID_MS = 10000;             // how long an outcome stays on the strip

export class ReportButton {
  /** `button` the toolbar's Report button, `menu` its popover; `base` the page's API path (`api/pages/B/P`);
   *  `changed()` is called whenever the strip's text should be read again; `toggle(pop, button)` opens a popover. */
  constructor(button, menu, { base, changed, toggle }) {
    Object.assign(this, { button, menu, base, changed, toggle });
    this.reports = [];
    this.mine = new Set();           // the reports this tab asked for: downloaded when done
    this.fetched = new Set();
    this.quickJob = null;            // {t0, ctl} while a quick report is built
    this.said = null;                // {text, warn, until} after
    this.idle = button.title;
    button.addEventListener('click', (e) => { e.preventDefault(); this.tap(); });
  }

  update(reports) {
    const before = new Map(this.reports.map(r => [r.id, r.status]));
    this.reports = reports || [];
    for (const r of this.reports) {
      if (before.has(r.id) && before.get(r.id) !== r.status && ['done', 'failed', 'stopped'].includes(r.status)
          && (this.mine.has(r.id) || r.by === 'chair')) {
        const v = reportView(r);
        this.say(v.text, v.warn);
        if (r.status === 'done' && this.mine.has(r.id) && !this.fetched.has(r.id)) { this.fetched.add(r.id); this.save(r); }
      }
    }
    const cur = current(this.reports);
    this.button.classList.toggle('working', !!this.quickJob || (!!cur && cur.status !== 'asking'));
    this.button.classList.toggle('asking', !!cur && cur.status === 'asking');
    this.button.title = cur ? (cur.status === 'asking' ? 'the Chair asks about the story; tap to write it with what the page says' : 'the Chair writes the report; tap to stop')
                            : this.quickJob ? 'building the quick report; tap again to stop' : this.idle;
    this.changed();
  }

  /** The strip's piece: {text, warn} or null. */
  view() {
    if (this.quickJob) return { text: `report: building the quick report · ${secs(this.quickJob.t0)} s · tap again to stop`, warn: false };
    const cur = current(this.reports);
    if (cur) return reportView(cur, this.tick);
    if (this.said && Date.now() < this.said.until) return this.said;
    return null;
  }

  ticker(ev) { this.tick = { ...ev, at: Date.now() }; }

  say(text, warn) { this.said = { text, warn, until: Date.now() + SAID_MS }; this.changed(); setTimeout(() => this.changed(), SAID_MS + 50); }

  async post(action, extra = {}) {
    const r = await fetch(`${this.base}/reports`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ action, ...extra }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok && r.status !== 409) throw new Error(d.error || `${r.status}`);
    return d;
  }

  tap() {
    if (this.quickJob) { this.stopQuick(); return; }
    const cur = current(this.reports);
    if (cur) { this.post(cur.status === 'asking' ? 'go' : 'stop').catch(err => this.say(`report: ${err.message}`, true)); return; }
    this.renderMenu();
    this.toggle(this.menu, this.button);
  }

  renderMenu() {
    const last = [...this.reports].reverse().find(r => r.status === 'done');
    this.menu.replaceChildren();
    const item = (label, note, f) => {
      const b = document.createElement('button');
      b.className = 'menu-item';
      b.innerHTML = '<span class="label"></span><span class="note"></span>';
      b.querySelector('.label').textContent = label;
      b.querySelector('.note').textContent = note;
      b.addEventListener('click', () => { this.menu.hidden = true; f(); });
      this.menu.append(b);
      return b;
    };
    item('Write the report', 'the Chair writes it around the facts, the Critic reads it; a few minutes', () => this.write());
    // refused for want of TeX (R-137): the sources alone, asked for knowingly, before anything is spent
    if (this.noTex) item('Write it without a PDF', `${this.noTex}; the LaTeX sources and the programs only`, () => this.write({ sources: true }));
    item('Quick report', 'the facts alone, prose by code; seconds', () => this.quick());
    if (last) {
      const when = new Date(last.updated || last.ts || Date.now()).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' });
      item('Download the last', `${when} · ${last.pdf ? `${last.pages} pages` : 'no PDF'} · at event ${last.seq}`, () => this.save(last));
    }
  }

  async write(extra = {}) {
    try {
      const d = await this.post('write', extra);
      if (d.noTex) { this.noTex = d.error; this.say(`report: ${d.error}`, true); return; }
      if (d.id) this.mine.add(d.id);
      this.said = null;
      this.changed();
    } catch (err) { this.say(`report failed: ${err.message || err}`, true); }
  }

  save(r) {
    const a = document.createElement('a');
    a.href = `${this.base}/reports/${r.id}/bundle.zip`;
    a.download = '';
    document.body.append(a); a.click(); a.remove();
  }

  async quick() {
    const job = this.quickJob = { t0: Date.now(), ctl: new AbortController() };
    this.said = null;
    this.update(this.reports);
    try {
      const { headers, blob } = await fetchFile(`${this.base}/report.zip`, { signal: job.ctl.signal });
      if (this.quickJob !== job) return;
      saveBlob(blob, fileName(headers, 'report.zip'));
      const s = reportSaid(headers, (Date.now() - job.t0) / 1000);
      this.finishQuick(job); this.say(s.text, s.warn);
    } catch (err) {
      if (this.quickJob !== job) return;                             // stopped: stopQuick() has said so
      this.finishQuick(job); this.say(`report failed: ${err.message || err}`, true);
    }
  }

  stopQuick() {
    const job = this.quickJob;
    job.ctl.abort();
    this.finishQuick(job);
    this.say('report: stopped', false);
  }

  finishQuick(job) { if (this.quickJob === job) { this.quickJob = null; this.update(this.reports); } }

  get job() { return this.quickJob || current(this.reports); }
}
