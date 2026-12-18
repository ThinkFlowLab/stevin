// What the agents may spend (doc/spec/6-runtime/money-and-storage.md): one daily limit over all agents, and a hold on
// what they spend between two of your actions. The gear's "Spending" sets them (PUT /api/spending); the hold bar asks
// continue or cancel all when the agents are held (POST /api/hold). The proxy counts and holds; this only shows and
// asks.

import { el } from './margin.js';
import { bytes } from './status.js';

const money = (x) => `$${Number(x || 0).toFixed(2)}`;
// a boundary of the weekly key budget (UTC epoch seconds) in the reader's own time
const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' });

/** The weekly key budget as it stands (doc/spec/6-runtime/money-and-storage.md): one line each for the week, today and
 *  this part; '' when the key has no weekly limit. */
export function weekLines(h) {
  const w = h && h.weekly;
  if (!w) return '';
  return `the key: ${money(w.limit)} a week, ${money(w.week_spent)} spent, ${money(w.key_left)} left, renewed Monday 00:00 UTC`
    + (w.wallet != null ? ` · wallet ${money(w.wallet)}` : '')
    + `\ntoday (${when(w.day_start)} to ${when(w.day_end)}): ${money(w.day_usd)}, ${money(w.spent_day)} spent`
    + `\nnow, ${w.part} (to ${when(w.part_end)}): ${money(w.part_usd + w.taken_usd)}, ${money(w.spent_part)} spent, ${money(w.left)} left`
    + (w.own_usd != null ? `\nthis account's share of it, ${Math.round(w.share * 100)}%: ${money(w.own_usd)}, ${money(w.own_spent)} spent` : '');
}
const gb = bytes;
const gbBudget = (s) => bytes(Number(s.budget_gb || 0) * 2 ** 30);

/** The gear's "Storage" (doc/spec/6-runtime/money-and-storage.md): the budget, the hold's share, what is used and by
 *  what. */
export class StoragePanel {
  /** `els`: budget (number input), holdOn (checkbox), holdPct (number input), now (the line of what is used). */
  constructor(els) {
    this.els = els;
    els.budget.addEventListener('change', () => this.set({ budget_gb: Number(els.budget.value) }));
    els.holdOn.addEventListener('change', () => this.set({ hold: els.holdOn.checked }));
    els.holdPct.addEventListener('change', () => this.set({ hold_percent: Number(els.holdPct.value) }));
  }

  async load() {
    const r = await fetch('api/storage');
    if (r.ok) this.show(await r.json());
  }

  async set(change) {
    const r = await fetch('api/storage', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change) });
    if (!r.ok) { console.warn('storage refused', await r.text()); return this.load(); }
    this.show(await r.json());
  }

  show(d) {
    if (document.activeElement !== this.els.budget) this.els.budget.value = d.budget_gb;
    if (document.activeElement !== this.els.holdPct) this.els.holdPct.value = d.hold_percent;
    this.els.holdOn.checked = !!d.hold;
    this.els.holdPct.disabled = !d.hold;
    const by = Object.entries(d.by || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${bytes(v)}`).join(' · ');
    this.els.now.textContent = `used ${gb(d.used)} of ${gbBudget(d)} (${d.percent ?? '?'}%) · since your last action ${gb(d.since_checkpoint)}`
      + (by ? ` · ${by}` : '') + ' · nothing is deleted to make room';
  }
}

export class SpendingPanel {
  /** `els`: daily (number input), holdOn (checkbox), holdPct (number input), now (the line of what was spent); for the
   *  weekly key budget: dailyRow, markersRow, dayMarker and splitMarker (number inputs), week (its lines), holdOf;
   *  planEarly (checkbox): a row's plan beside its search (R-115). */
  constructor(els) {
    this.els = els;
    els.daily.addEventListener('change', () => this.set({ daily_usd: Number(els.daily.value) }));
    if (els.dayMarker) els.dayMarker.addEventListener('change', () => this.set({ day_marker_utc: Number(els.dayMarker.value) }));
    if (els.splitMarker) els.splitMarker.addEventListener('change', () => this.set({ split_marker_utc: Number(els.splitMarker.value) }));
    els.holdOn.addEventListener('change', () => this.set({ hold: els.holdOn.checked }));
    els.holdPct.addEventListener('change', () => this.set({ hold_percent: Number(els.holdPct.value) }));
    if (els.planEarly) els.planEarly.addEventListener('change', () => this.set({ plan_early: els.planEarly.checked }));
  }

  async load() {
    const r = await fetch('api/spending');
    if (r.ok) this.show(await r.json());
  }

  async set(change) {
    const r = await fetch('api/spending', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change) });
    if (!r.ok) { console.warn('spending refused', await r.text()); return this.load(); }
    this.show(await r.json());
  }

  show(d) {
    const s = d.settings || {}, h = d.hold || {};
    if (document.activeElement !== this.els.daily) this.els.daily.value = s.daily_usd;
    if (document.activeElement !== this.els.holdPct) this.els.holdPct.value = s.hold_percent;
    this.els.holdOn.checked = !!s.hold;
    this.els.holdPct.disabled = !s.hold;
    if (this.els.planEarly) this.els.planEarly.checked = s.plan_early !== false;
    const weekly = h.mode === 'weekly';
    if (this.els.markersRow) {
      this.els.dailyRow.hidden = weekly;
      this.els.markersRow.hidden = !weekly;
      this.els.week.hidden = !weekly;
      this.els.week.textContent = weekLines(h);
      this.els.holdOf.textContent = weekly ? "today's allowance" : 'the limit';
      if (document.activeElement !== this.els.dayMarker) this.els.dayMarker.value = s.day_marker_utc;
      if (document.activeElement !== this.els.splitMarker) this.els.splitMarker.value = s.split_marker_utc;
    }
    this.els.now.textContent = !d.hold ? 'the metering proxy is not answering'
      : weekly ? `since your last action ${money(h.since_checkpoint)}`
      : `spent today ${money(h.spent_today)} of ${money(h.daily_usd)} · since your last action ${money(h.since_checkpoint)}`
        + (h.key_error ? ` · the key's limits could not be read (${h.key_error})` : '');
  }
}

export class HoldBar {
  /** `bar`: the band under the toolbar; shown while all agent work is held, with what was spent and the two answers. */
  constructor(bar, after) {
    this.bar = bar;
    this.after = after || (() => {});
    this.report = null;
  }

  /** One hold, two reasons: the money (`report`, the proxy's) and the storage (`storage`, the server's). The
   *  proxy's hold of reason "storage" is the storage hold seen from the proxy: said once, as storage. */
  show(report, storage = this.storage) {
    this.report = report;
    this.storage = storage;
    const money_ = report && report.held && report.held.reason !== 'storage' ? report.held : null;
    const disk = storage && storage.held;
    this.bar.hidden = !(money_ || disk);
    if (!(money_ || disk)) return;
    this.bar.replaceChildren();
    const says = [];
    const body = { choice: 'continue' };
    if (money_) {
      if (money_.reason === 'daily') {
        body.raise_to = Math.ceil(Number(report.daily_usd || 0) * 1.5);
        says.push(`today's limit of ${money(report.daily_usd)} is spent`);
      } else if (money_.reason === 'part') {
        // the weekly key budget: this part's money is spent; continue takes more from the rest of the week
        const w = report.weekly || {};
        body.take_usd = Math.max(1, Math.ceil(Number(w.part_usd || 0) / 2));
        says.push(`the ${money(Number(w.part_usd || 0) + Number(w.taken_usd || 0))} of ${w.part || 'this part'} is spent; the next part starts ${w.part_end ? when(w.part_end) : 'later'}`);
      } else if (money_.reason === 'cap') {
        // several accounts on one key: this account's share of the part is spent; no continue until the part ends
        const w = report.weekly || {};
        body.none = true;
        says.push(`this account's share of ${w.part || 'this part'}, ${money(w.own_usd)} of ${money(w.part_usd)}, is spent; the next part starts ${w.part_end ? when(w.part_end) : 'later'}`);
      } else if (money_.reason === 'past_part') {
        says.push(`an earlier part's money was spent and nobody has continued since`);
      } else if (money_.reason === 'week') {
        const w = report.weekly || {};
        body.none = true;
        says.push(w.wallet != null && w.wallet <= 0 ? `the OpenRouter wallet is empty` : `the key's ${money(w.limit)} for this week is spent; it is renewed Monday 00:00 UTC`);
      } else if (money_.reason === 'past_daily') {
        // a new day does not lift a hold: the limit was spent on an earlier day and nobody has continued
        says.push(`the daily limit was spent on an earlier day and nobody has continued since`);
      } else says.push(`the agents spent ${money(report.since_checkpoint)} since you last acted, ${Number(report.hold_percent).toFixed(0)}% of today's ${report.mode === 'weekly' ? 'allowance, ' : ''}${money(report.daily_usd)}`);
    }
    if (disk) {
      if (disk.reason === 'budget') {
        body.raise_gb = Math.ceil(Number(storage.budget_gb || 0) * 1.5);
        says.push(`the workspace's data has reached its budget of ${gbBudget(storage)}`);
      } else says.push(`the agents wrote ${gb(disk.since_checkpoint)} since you last acted, ${Number(storage.hold_percent).toFixed(0)}% of the ${gbBudget(storage)} storage budget`);
    }
    this.bar.append(el('span', 'say', `All agent work is on hold, running programs included: ${says.join('; and ')}.`));
    const raised = [body.raise_to ? `today's limit to ${money(body.raise_to)}` : null, body.raise_gb ? `the storage budget to ${body.raise_gb} GB` : null].filter(Boolean);
    const none = body.none;
    delete body.none;
    if (body.take_usd) this.bar.append(this.button(`take ${money(body.take_usd)} from the rest of the week and continue`, body, 'continue'));
    else if (!none || disk) this.bar.append(this.button(raised.length ? `raise ${raised.join(' and ')} and continue` : 'continue', body, 'continue'));
    this.bar.append(this.button('cancel all', { choice: 'cancel' }, 'cancel'));
  }

  button(text, body, cls) {
    const b = el('button', cls, text);
    b.addEventListener('click', async () => {
      for (const x of this.bar.querySelectorAll('button')) x.disabled = true;
      try {
        const r = await fetch('api/hold', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (r.ok) { const d = await r.json(); this.show(d.hold, d.storage); this.after(d); }
        else { console.warn('hold answer refused', await r.text()); for (const x of this.bar.querySelectorAll('button')) x.disabled = false; }
      } catch (err) { console.warn('hold answer failed', err); for (const x of this.bar.querySelectorAll('button')) x.disabled = false; }
    });
    return b;
  }
}
