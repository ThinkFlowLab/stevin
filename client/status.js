// The status strip (R-4, R-19), from /api/status every ten seconds. It is at the bottom of the screen and shows only:
// a fixed order of segments (kernel, models, sandbox, spend), each a dot (green, amber, red) and a few words, and
// nothing in it can be tapped, since the hand rests there. Everything else is written out in the gear's tabs
// (`detail`, by DETAIL_TAB). A kernel that does not answer is said so in red: the strip
// names the kernel at all times, including its absence.

/** Bytes in the unit that fits their size: 512 kB, 61 MB, 0.25 GB is 256 MB, 1.4 GB, 10 GB; one decimal
 *  below ten of a unit, none above. */
export function bytes(n) {
  const v = Math.max(0, Number(n) || 0);
  const units = [['TB', 2 ** 40], ['GB', 2 ** 30], ['MB', 2 ** 20], ['kB', 2 ** 10]];
  const [unit, size] = units.find(([, s]) => v >= s) || ['kB', 2 ** 10];
  const x = v / size;
  return `${x < 10 && x !== Math.round(x) ? x.toFixed(1) : Math.round(x)} ${unit}`;
}

function shortModel(m) { return String(m || '?').split('/').pop(); }

function seg(textEl, dotEl, text, state) {
  if (textEl) { textEl.textContent = text; textEl.className = state === 'down' ? 'down' : state === 'warn' ? 'warn' : ''; }
  if (dotEl) dotEl.className = `dot ${state === 'down' ? 'down' : state === 'warn' ? 'warn' : 'ok'}`;
}

export function kernelOf(k) {
  if (k && k.off) return { text: 'kernel checks off', state: 'warn', detail: k.reason };     // invariant 6: no kernel consent allows
  if (k && k.starting) {    // its own process is up and testing its walls (R-63): amber, not red
    return { text: 'kernel starting: its self-test first', state: 'warn',
      detail: 'The kernel sends the known escapes through its own walls before it runs anything; proving waits until that has passed (a few minutes on a fresh install).' };
  }
  if (!k || !k.available) {
    return { text: `kernel unreachable${k && k.reason ? `: ${k.reason}` : ''}`, state: 'down',
      detail: k && k.url ? `no answer from ${k.url}/info` : 'no answer' };
  }
  const version = (k.toolchain || '').split(':').pop() || '?';
  const rev = k.mathlib_rev ? k.mathlib_rev.slice(0, 7) : '?';
  const where = k.where === 'laptop' ? 'laptop' : (k.where || '?');
  let text = `Lean ${version.replace(/^v/, '')} · Mathlib ${rev} · ${where}`;
  let state = 'ok';
  let detail = `${k.kernel || 'Lean 4'} ${version} · Mathlib ${k.mathlib_rev || '?'} · on ${where} (${k.machine || '?'})\n`
    + `certificate check: comparator ${k.comparator_tag || '?'} · ${k.checker || 'leanchecker'}${k.nanoda ? ' · nanoda' : ''}${k.landrun ? ' · landrun' : ' · landrun off'} (R-5)`;
  // Lean runs a model's code while it elaborates. The kernel service confines every run and tests its own walls at
  // start; walls that are off or failed the test are said in red, like an absent kernel.
  const w = k.walls;
  if (w && (!w.on || w.ok !== true)) {
    text += w.on ? ' · walls UNSAFE' : ' · walls off';
    state = 'down';
    detail += `\nLean sandbox: ${w.on ? (w.error || JSON.stringify(w.checks)) : 'switched off in config/endpoints.toml [kernel] sandbox'}`;
  } else if (w) {
    detail += `\nLean runs confined: no network, no sockets, home unreadable · ${Object.keys(w.checks || {}).length} escapes refused at start`;
  }
  return { text, state, detail };
}

function modelsOf(models, recogniser) {
  const byMachine = new Map();
  for (const m of models || []) {
    const key = /openrouter/.test(m.machine || '') ? 'cloud' : (m.machine || '?');
    if (!byMachine.has(key)) byMachine.set(key, new Set());
    byMachine.get(key).add(shortModel(m.model));
  }
  let text = [...byMachine].map(([where, names]) => `${names.size} on ${where}`).join(' · ') || 'no models';
  let state = (models || []).length ? 'ok' : 'down';
  const roles = new Map();                  // one line per model and machine: which agents use it
  for (const m of models || []) { const k = `${m.model} on ${m.machine}`; roles.set(k, [...(roles.get(k) || []), m.role]); }
  let detail = [...roles].map(([k, rs]) => `${k}: ${rs.join(', ')}`).join('\n') || 'no models configured';
  // A recogniser that does not answer (a model server still loading, no tunnel) is said so in red, like the kernel:
  // a lasso waits for it, and the strip is where that wait shows.
  if (recogniser && recogniser.model) {
    if (!recogniser.available) {
      text += ` · recogniser not answering`;
      state = 'down';
      detail += `\nrecogniser ${recogniser.model} at ${recogniser.url}: ${recogniser.reason || 'no answer'}`;
    } else detail += `\nrecogniser ${recogniser.model} at ${recogniser.url}: answering`;
  }
  return { text: `models: ${text}`, state, detail };
}

function sandboxOf(s) {
  if (!s || !s.available) return { text: 'sandbox not answering', state: 'down', detail: s && s.url ? `no answer from ${s.url}/info` : '' };
  if (!s.safe) return { text: 'sandbox UNSAFE, runs nothing', state: 'down', detail: `self-test failed: ${JSON.stringify(s.failed)}` };
  const l = s.limits || {};
  return { text: `sandbox: python ${s.python}`, state: 'ok',
    detail: `programs the agents wrote run here (R-7: what they find is evidence, never a mark)\npython ${s.python} · ${s.cores} cores\n`
      + `${l.concurrent} runs × ${l.memoryMbPerRun} MB, swap ${l.swap}, network ${l.network}, CPU ${l.cpuQuotaPercent}%\n`
      + `languages: ${(s.languages || []).join(', ')}\n${s.runs || 0} runs since the service started` };
}

function spendOf(b, l, h) {
  if (!b || !b.available) return { text: `spend: ${b && b.reason ? b.reason : '?'}`, state: 'warn', detail: '' };
  // the strip says only the money: calls and lookups are in "Status in full"
  // on hold (doc/spec/6-runtime/money-and-storage.md), said here in words; the answer is the hold bar's (this strip
  // takes no tap)
  const held = h && h.held ? ` · on hold` : '';
  // What left this machine besides model calls: the Librarian's keyword queries (R-18 as amended), counted like cloud calls.
  const lookups = l && !l.error && l.total != null ? l.total : null;
  const why = (l && l.pausedWhy) || {};
  const paused = Object.entries((l && l.paused) || {}).map(([s, secs]) => `${s} paused ${Math.max(1, Math.round(secs / 60))} min${why[s] ? `: ${why[s]}` : ''}`);
  // the weekly key budget: this part's money, until its end; the week in the detail
  const w = h && h.weekly;
  const until = w ? new Date(w.part_end * 1000).toLocaleTimeString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' }) : '';
  const text = w ? `$${(w.part_usd + w.taken_usd - w.left).toFixed(2)} of $${(w.part_usd + w.taken_usd).toFixed(2)} until ${until}` + held
    : `$${b.spent_usd.toFixed(2)} of $${b.budget_usd.toFixed(0)}` + held;
  const state = held ? 'down' : w ? (w.left <= 0.2 * (w.part_usd + w.taken_usd) ? 'warn' : 'ok')
    : (b.budget_usd && b.spent_usd >= 0.8 * b.budget_usd) ? 'warn' : 'ok';
  const detail = (w ? `the key's week, ${w.part} now: $${w.week_spent.toFixed(2)} of $${w.limit.toFixed(2)} spent this week, $${w.left.toFixed(2)} left in this part, `
    + `today's allowance $${w.day_usd.toFixed(2)}${w.wallet != null ? `, wallet $${w.wallet.toFixed(2)}` : ''}\n` : '')
    + `agents' spend on this installation today through the metering proxy: $${b.spent_usd.toFixed(4)}; every call is a cloud call (R-19)\n`
    + `${b.calls} calls · ${b.blocked || 0} refused while held or not consented`
    + (h ? `\nsince your last action: $${Number(h.since_checkpoint || 0).toFixed(4)}; the hold ${h.hold ? `at ${h.hold_percent}% of ${w ? "today's allowance" : 'the limit'}` : 'is off'}` : '')
    + (lookups != null ? `\nLibrarian lookups today through the egress gateway: ${lookups}${l.cached ? ` (+${l.cached} from the cache)` : ''}`
      + (l.requests ? `\n${Object.entries(l.requests).map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join('\n')}` : '')
      + (Object.keys(l.hosts || {}).length ? `\npages read for web research, by site:\n${Object.entries(l.hosts).map(([k, v]) => `${k}: ${v}`).join('\n')}` : '') : '')
    + (paused.length ? `\n${paused.join('\n')}` : '');
  return { text, state, detail };
}

const SEARCH_NAMES = { leansearch: 'LeanSearch', loogle: 'Loogle', zbmath: 'zbMATH' };
// the consent check-mark that turns each off (server/consent.py COMPONENTS), and with it the agents use the local index
const SEARCH_CONSENT = { leansearch: 'Mathlib search', loogle: 'Mathlib search', zbmath: 'Literature search' };

/** A search service the gateway has paused after failures in a row (doc/spec/6-runtime/jobs-waits-and-failures.md):
 *  said once here, as a notice, instead of as the warning sign of every job that worked around it. */
export function degradedOf(l) {
  const paused = Object.entries((l && l.paused) || {}).filter(([s]) => s in SEARCH_NAMES);
  if (!paused.length) return null;
  const why = (l && l.pausedWhy) || {};
  const names = paused.map(([s, secs]) => `${SEARCH_NAMES[s]} paused ${Math.max(1, Math.round(secs / 60))} min`);
  const said = paused.filter(([s]) => why[s]).map(([s]) => `${SEARCH_NAMES[s]}: ${why[s]}`);
  return { state: 'warn', text: `${names.join(', ')}: searches use the workspace's own index`,
    detail: (said.length ? `${said.join('\n')}\n` : '')
      + 'the agents work around it; a statement or gap written meanwhile was checked against the local index only\n'
      + `to use the local index alone: untick ${[...new Set(paused.map(([s]) => SEARCH_CONSENT[s]))].join(' and ')} in the gear's consent panel` };
}

/** A model service that answered that the account has no credit (the metering proxy keeps it until the service next
 *  answers a call): every agent's call fails meanwhile, so it is said once here, with where credit is added. */
export function creditOf(b) {
  const none = Object.entries((b && b.noCredit) || {});
  if (!none.length) return null;
  return { state: 'down', text: none.map(([s]) => `${s}: no credit`).join(' · '),
    detail: none.map(([s, v]) => `the model service ${s} says the account has no credit: add credit at ${v.site || s}, `
      + `then tap again\nit said: ${v.said || '?'}`).join('\n') };
}

/** An index the agents read and no service reports (server/indexes.py): missing, or of another Mathlib.
 *  The agents go on without it, quieter, so it is said here with the command that builds it. */
export function indexesOf(list) {
  if (!list || !list.length) return null;
  return { state: 'warn', text: list.map((p) => p.text.split(':')[0]).join(' · '),
    detail: list.map((p) => `${p.text}\nto build it on the workspace's machine: ${p.fix}`).join('\n') };
}

// One dot for the services (doc/spec/2-page/toolbar-strip-and-gear.md): the agents' link, the kernel, the models and
// the sandbox are green together and say nothing; one that is not up colours the dot at the worst and is named, and
// only it. What the agents are doing stays beside the dot: that is the wait invariant 8 asks to be visible, not a
// liveness check.
const RANK = { ok: 0, warn: 1, down: 2 };
const parts = { link: { state: 'warn', text: 'connecting to the workspace' } };
let agentsWork = { text: '', title: '' };
let servicesEls = null;

/** The page's link to the workspace server: open, connecting or closed (client/ws.js). */
export function setLink(state) {
  parts.link = state === 'open' ? { state: 'ok', text: '' }
    : state === 'closed' ? { state: 'down', text: 'not connected to the workspace' }
    : state === 'suspended' ? { state: 'warn', text: 'out of view: reconnects when shown' } : { state: 'warn', text: 'connecting to the workspace' };
  renderServices();
}

/** The agents on this page: `fault` when none runs and none will start; `text` what they are doing now. */
export function setAgents({ fault = null, text = '', title = '' } = {}) {
  parts.agents = fault ? { state: 'down', text: fault, detail: title } : { state: 'ok', text: '' };
  agentsWork = { text, title };
  renderServices();
}

/** A wait of the page's own, not an agent's (the Report button, client/report.js): `{text, warn}` or null. A warning is
 *  a part, colouring the dot; anything else is said beside the agents' work. */
let ownWork = '';
export function setOwnWork(v) {
  parts.own = v && v.warn ? { state: 'warn', text: v.text } : null;
  ownWork = v && !v.warn ? v.text : '';
  renderServices();
}

export function servicesView(ps = parts, work = agentsWork, own = ownWork) {
  const all = Object.values(ps).filter(Boolean);
  const worst = all.reduce((w, p) => (RANK[p.state] || 0) > (RANK[w] || 0) ? p.state : w, 'ok');
  const faults = all.filter(p => p.state !== 'ok' && p.text).map(p => p.text);
  // all up: said in words, short (a dot alone is too terse)
  const said = faults.length ? faults : ['all services OK'];
  return { state: worst, text: [...said, own, work.text].filter(Boolean).join(' · '), title: work.title || faults.join('\n') };
}

function renderServices() {
  if (!servicesEls) return;
  const v = servicesView();
  const { text, dot } = servicesEls;
  if (dot) dot.className = `dot ${v.state}`;
  if (text) { text.textContent = v.text; text.className = v.state === 'down' ? 'down' : v.state === 'warn' ? 'warn' : agentsWork.text || ownWork ? 'busy' : ''; text.title = v.title; }
}

/** The storage budget in the strip (doc/spec/6-runtime/money-and-storage.md): only the share used; the rest in "Status
 *  in full". */
export function storageOf(s) {
  if (!s || s.percent == null) return { text: 'storage ?', state: 'warn', detail: 'the workspace server has not measured yet' };
  const held = s.held ? ' · on hold' : '';
  const state = s.held ? 'down' : s.percent >= 80 ? 'warn' : 'ok';
  const by = Object.entries(s.by || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${bytes(v)}`).join(' · ');
  // in absolute units, as the money is: "256 MB of 10 GB"
  return { text: `${bytes(s.used)} of ${bytes(s.budget)}${held}`, state,
    detail: `${bytes(s.used)} of ${bytes(s.budget)} (${s.percent}%) · ${by}\nsince your last action: ${bytes(s.since_checkpoint)}; `
      + (s.hold ? `the hold at ${s.hold_percent}% of the budget` : 'the hold is off') + ' · nothing is deleted to make room' };
}

// Which tab of the gear each row of the status in full goes to ("Status in full" split over the tabs).
export const DETAIL_TAB = { credit: 'money', kernel: 'services', sandbox: 'services', indexes: 'services', search: 'services', models: 'models', spend: 'money', storage: 'storage' };

/** The status rows into the gear's tabs: `dls` maps a tab to its list (or is one list, for every row). */
export function renderDetail(dls, rows) {
  if (!dls) return;
  const lists = dls instanceof Element ? null : dls;
  for (const dl of lists ? Object.values(lists) : [dls]) if (dl) dl.replaceChildren();
  for (const [name, r] of rows) {
    const dl = lists ? lists[DETAIL_TAB[name] || 'services'] : dls;
    if (!dl) continue;
    const dt = document.createElement('dt'); dt.textContent = name;
    const dd = document.createElement('dd'); dd.textContent = r.detail || r.text; if (r.state === 'down') dd.className = 'down';
    dl.append(dt, dd);
  }
}

/** Start polling; returns the poll function so a caller can refresh at once. `els` holds the strip's services text and
 *  dot (services, servicesDot), the money's (cloud, cloudDot) and `detail`, the gear's lists by tab (DETAIL_TAB).
 *  `query` names the page (`?board=…&page=…`), so the models are the ones that page's jobs run on. */
export function startStatus(els, intervalMs = 10000, onStatus = null, query = '') {
  servicesEls = { text: els.services, dot: els.servicesDot };
  async function poll() {
    let d = null;
    try { d = await (await fetch(`api/status${query}`)).json(); } catch (err) { d = null; }
    const k = kernelOf(d ? d.kernel : { available: false, reason: 'workspace server not answering' });
    parts.kernel = k;
    const rows = [['kernel', k]];
    if (d) {
      const m = modelsOf(d.models, d.recogniser), s = sandboxOf(d.sandbox), b = spendOf(d.budget, d.lookups, d.hold), st = storageOf(d.storage);
      parts.models = m; parts.sandbox = s; parts.search = degradedOf(d.lookups); parts.indexes = indexesOf(d.indexes);
      parts.credit = creditOf(d.budget);
      seg(els.cloud, els.cloudDot, b.text, b.state);
      seg(els.storage, els.storageDot, st.text, st.state);
      rows.push(['models', m], ['sandbox', s], ['spend', b], ['storage', st]);
      if (parts.indexes) rows.push(['indexes', parts.indexes]);
      if (parts.search) rows.push(['search', parts.search]);
      if (parts.credit) rows.push(['credit', parts.credit]);
      if (onStatus) onStatus(d);
    }
    renderServices();
    renderDetail(els.detail, rows);
    return d;
  }
  poll();
  setInterval(poll, intervalMs);
  return poll;
}
