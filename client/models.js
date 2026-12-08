// The page's models and effort, on the toolbar. Three toolbar buttons, Agents, Prover and
// Critic, each the model's icon (its vendor's logo with its output price as dollar signs, client/logos.js); a tap lists
// the model in full and the shortlist, and a tap on one there sets it. One effort, in the gear, for the agents that
// reason at length (server/config.role_config says which). Each choice is a `setting` event: part of the page's record,
// shared by every tab, used from the next job on. The shortlist, up to ten models, is the workspace's own: the gear's
// Models tab shows it, and its dialog picks from every upstream's catalogue, fetched by the server through the metering
// proxy, and saves them (config/models.local.toml). Nothing here decides what a call runs on; the server's rule does.

import { modelIcon, priceWords, shortName, vendorOf, upstreamOf, money } from './logos.js';

export const EFFORTS = ['off', 'low', 'medium', 'high'];
export const SHORTLIST_MAX = 10;

const ROLES = {
  model: { name: 'Agents', what: 'every agent but the Critic, the prover and the Experimenter' },
  prover_model: { name: 'Prover', what: 'the prover’s compile turns and the Experimenter’s programs' },
  critic_model: { name: 'Critic', what: 'the Critic' },
};

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

export class ModelChoice {
  /** `els`: buttons {model, prover_model, critic_model}, pick, pickRole, pickNow, pickList, familyWarn, shortlist, effort,
   *  effortValue, effortRow, effortNote, dialog, slots, search, status, list, save, cancel, infoOpen, info.
   *  `send(key, value)` appends a `setting` event; `open(pop, button)` toggles a popover under its button, `open(null)`
   *  closes every popover; `openGear(pop)` shows the dialog under the gear. */
  constructor(els, { send, open, openGear }) {
    this.els = els; this.send = send; this.open = open; this.openGear = openGear || ((p) => open(p, null));
    this.settings = {};
    this.choice = { quick: [] };
    this.catalogue = null;           // id -> {id, name, context, in, out, reasoning}, once fetched
    this.catalogueError = '';
    this.role = null;                // the button whose list is open
    this.slots = [];
    this.active = 0;
    for (const [role, b] of Object.entries(els.buttons)) b.addEventListener('click', () => this.togglePick(role));
    els.effort.addEventListener('input', () => { els.effortValue.textContent = EFFORTS[+els.effort.value]; });
    els.effort.addEventListener('change', () => this.send('effort', EFFORTS[+els.effort.value]));
    els.search.addEventListener('input', () => this.renderList());
    if (els.infoOpen && els.info) {
      els.infoOpen.addEventListener('click', () => {
        els.info.hidden = !els.info.hidden;
        els.infoOpen.setAttribute('aria-expanded', String(!els.info.hidden));
        if (!els.info.hidden) this.renderInfo();
      });
    }
    if (els.cheapEdits) els.cheapEdits.addEventListener('change', () => this.saveCheapEdits(els.cheapEdits.checked));
    els.save.addEventListener('click', () => this.save());
    els.cancel.addEventListener('click', () => this.open(null));
  }

  /** The page's settings, from its state and every margin push. */
  setSettings(settings) { this.settings = settings || this.settings; this.render(); }

  /** What the gear offers, from /api/status: the shortlist, the configured defaults, the roles the effort moves. */
  setChoice(choice) {
    if (!choice) return;
    this.choice = choice;
    // the dialog opened before the first poll came (?open=models): its slots are the list's until one is tapped
    if (!this.els.dialog.hidden && this.slots.every((x) => !x)) { this.fillSlots(); this.renderSlots(); this.renderList(); }
    this.render();
  }

  /** Every upstream's catalogue, for the prices on the icons; the server keeps it for an hour. */
  async loadCatalogue() {
    if (this.catalogue) return this.catalogue;
    try {
      const d = await (await fetch('api/models/catalogue')).json();
      if (d.error) { this.catalogueError = `The catalogue did not come: ${d.error}`; this.render(); return null; }
      this.catalogue = new Map(d.models.map((m) => [m.id, m]));
      this.upstreams = new Map((d.upstreams || []).map((u) => [u.name, u]));
      this.catalogueError = '';
    } catch (err) { this.catalogueError = 'The catalogue did not come: the workspace server did not answer.'; }
    this.render();
    return this.catalogue;
  }

  entry(id) { return (this.catalogue && this.catalogue.get(id)) || null; }

  /** The model a role runs on now, as server/config.role_config decides it: the prover's is the Agents' when unset. */
  current(key) {
    const s = this.settings, c = this.choice;
    if (key === 'prover_model') return s.prover_model || s.model || c.prover_model || c.model || '';
    return s[key] || c[key] || '';
  }

  shortlist() { return (this.choice.quick || []).slice(0, SHORTLIST_MAX); }

  /** "$4.00 in / $20.00 out per M tokens", or why there is no price. */
  priceOf(id) { return priceWords(this.entry(id), { known: !!this.catalogue }); }

  label(id) { const m = this.entry(id); return (m && m.name) || shortName(id) || '?'; }

  render() {
    const e = this.els;
    for (const [role, b] of Object.entries(e.buttons)) {
      const id = this.current(role);
      const same = role === 'prover_model' && !this.settings.prover_model;
      b.replaceChildren(modelIcon(id, this.entry(id)), el('span', 'role-letter', ROLES[role].name[0]));
      b.title = `${ROLES[role].name}: ${this.label(id)}${same ? ' (same as Agents)' : ''} · ${id} · ${this.priceOf(id)}`;
      b.setAttribute('aria-label', b.title);
      b.dataset.model = id;
    }
    this.renderShortlist();
    if (e.cheapEdits) e.cheapEdits.checked = this.choice.cheapEdits === true;
    const effort = this.settings.effort || this.choice.effort || 'medium';
    e.effort.value = String(Math.max(0, EFFORTS.indexOf(effort)));
    e.effortValue.textContent = effort;
    // a model the catalogue says takes no reasoning effort: the slider stays, dimmed, since the setting is kept for the next model
    const rest = this.entry(this.current('model'));
    const noEffort = rest && rest.reasoning === false;     // null: the catalogue does not say, so the slider stays as it is
    e.effortRow.classList.toggle('dim', !!noEffort);
    const roles = (this.choice.effort_roles || []).join(', ');
    e.effortNote.textContent = noEffort ? `${shortName(rest.id)} takes no reasoning effort on ${rest.upstream || 'its model service'}; the setting waits for a model that does.`
      : `For the agents that reason at length (${roles || 'the Genius and the Critic’s verification'}). The prover's compile turns stay short.`;
    if (!e.pick.hidden && this.role) this.renderPick();
  }

  /** One row of a list: the icon, the short name, the prices; the whole id in its title. */
  row(id, { chosen = false, text = null } = {}) {
    const li = el('li', chosen ? 'chosen' : '');
    const m = this.entry(id);
    li.append(modelIcon(id, m), el('span', 'id', text || shortName(id)),
      el('span', 'meta', m ? `${money(m.in)} / ${money(m.out)}` : (this.catalogue ? 'no price' : '…')));
    li.title = `${id} · ${this.priceOf(id)}`;
    li.dataset.id = id;
    return li;
  }

  renderShortlist() {
    const list = this.shortlist();
    this.els.shortlist.replaceChildren(...list.map((id) => {
      const li = this.row(id);
      const x = el('button', 'remove', '×');
      x.type = 'button'; x.title = `take ${shortName(id)} off the shortlist`;
      x.disabled = list.length <= 1;
      x.addEventListener('click', () => this.saveQuick(list.filter((m) => m !== id)));
      li.append(x);
      return li;
    }));
    if (this.catalogueError) this.els.shortlist.append(el('li', 'small', this.catalogueError));
  }

  // ---- a toolbar button's list ----

  togglePick(role) {
    const e = this.els;
    if (!e.pick.hidden && this.role === role) { this.open(e.pick, e.buttons[role]); return; }      // a second tap closes it
    e.pick.hidden = true;
    this.role = role;
    this.renderPick();
    this.open(e.pick, e.buttons[role]);
    if (!this.catalogue) this.loadCatalogue();
  }

  renderPick() {
    const e = this.els, role = this.role, R = ROLES[role];
    const now = this.current(role);
    const setting = this.settings[role] || '';
    const same = role === 'prover_model' && !setting;
    e.pickRole.textContent = `${R.name}: ${R.what}`;
    const m = this.entry(now);
    const words = el('div', 'words');
    e.pickNow.replaceChildren(modelIcon(now, m, { size: 32 }), words);
    words.append(el('b', '', `${this.label(now)}${same ? ' (same as Agents)' : ''}`), el('span', 'id', now || 'none configured'),
      el('span', 'small', this.priceOf(now)));
    const ids = this.shortlist();
    const rows = [];
    if (role === 'prover_model') {
      const li = this.row(this.current('model'), { chosen: same, text: `same as Agents (${shortName(this.current('model'))})` });
      li.dataset.id = '';
      rows.push(li);
    }
    for (const id of ids) rows.push(this.row(id, { chosen: !same && id === now }));
    if (!same && now && !ids.includes(now)) rows.push(this.row(now, { chosen: true, text: `${shortName(now)} (not on the shortlist)` }));
    for (const li of rows) {
      li.setAttribute('role', 'menuitemradio');
      li.setAttribute('aria-checked', li.classList.contains('chosen') ? 'true' : 'false');
      li.addEventListener('click', () => this.pick(role, li.dataset.id));
    }
    e.pickList.replaceChildren(...rows);
    // a bare id (a server's own, `qwen3:32b`) has no vendor: its upstream stands for its family
    const fam = (id) => vendorOf(id) || upstreamOf(id) || id;
    e.familyWarn.hidden = !(role === 'critic_model' && now && fam(this.current('model')) === fam(now));
  }

  pick(role, id) {
    const before = this.settings[role] || '';
    this.open(null);
    if (id === before) return;
    this.settings = { ...this.settings, [role]: id };      // shown at once; the margin's push confirms it
    this.render();
    this.send(role, id);
  }

  // ---- the dialog: the shortlist from every upstream's catalogue ----

  fillSlots() {
    const q = this.shortlist();
    this.slots = Array.from({ length: SHORTLIST_MAX }, (_, i) => q[i] || '');
    this.active = Math.max(0, this.slots.indexOf(''));
  }

  async openDialog() {
    this.fillSlots();
    this.els.search.value = '';
    this.openGear(this.els.dialog);
    this.renderSlots();
    if (!this.catalogue) {
      this.els.status.textContent = 'loading the models…';
      if (!(await this.loadCatalogue())) { this.els.status.textContent = this.catalogueError; return; }
    }
    this.renderList();
  }

  renderSlots() {
    this.els.slots.replaceChildren(...this.slots.map((id, i) => {
      const b = el('button', i === this.active ? 'active' : '');
      b.type = 'button';
      b.append(el('span', 'n', `${i + 1}`));
      if (id) {
        b.append(modelIcon(id, this.entry(id), { size: 18 }), el('span', 'id', shortName(id)));
        const x = el('span', 'clear', '×');
        x.title = 'empty this slot';
        x.addEventListener('click', (ev) => { ev.stopPropagation(); this.slots[i] = ''; this.active = i; this.renderSlots(); this.renderList(); });
        b.append(x);
        b.title = id;
      } else { b.append(el('span', 'empty', i === this.active ? 'tap a model below' : 'empty')); b.title = 'an empty slot'; }
      b.addEventListener('click', () => { this.active = i; this.renderSlots(); });
      return b;
    }));
  }

  /** The hint above the list. */
  static HINT = 'Tap a slot above, then a model below';

  /** What a kind of model service is, in a few words (proxy/upstreams.py KINDS). */
  static KINDS = { openrouter: 'OpenRouter', openai: 'OpenAI\u2019s own API', anthropic: 'Anthropic\u2019s OpenAI-compatible API',
    vllm: 'a vLLM server', sglang: 'an SGLang server', generic: 'an OpenAI-compatible service' };

  /** The info button's text: what the signs after a name mean, and per model service what it lacks and how it is charged. */
  renderInfo() {
    const box = this.els.info;
    if (!box) return;
    const words = { web: 'web search', provider: 'provider routing', responses: 'the Responses API', cache_key: 'prompt caching',
      reasoning: 'a reasoning effort' };
    const p = (t) => el('p', null, t);
    box.replaceChildren(
      p('Tap a slot above, then a model below; the model goes into that slot. × empties a slot. A model is on the list once.'),
      p('⚙ after a name: the model takes a reasoning effort (the slider in the Models tab). No ⚙: it takes none, or its catalogue does not say.'),
      p('Prices: dollars per million tokens, in / out, as the catalogue lists them or as stated for a model service.'));
    const ups = [...(this.upstreams || new Map()).values()];
    if (ups.length > 1 || ups.some((u) => u.kind !== 'openrouter')) {
      box.append(p('A model reached through a model service other than the default has that service\u2019s name before a colon (local:…) and the kind of service after its name:'));
      const ul = el('ul');
      for (const u of ups) {
        const caps = u.capabilities || {};
        const missing = Object.keys(words).filter((k) => !caps[k]).map((k) => words[k]);
        const lacks = missing.length ? `no ${missing.length > 1 ? `${missing.slice(0, -1).join(', ')} or ${missing[missing.length - 1]}` : missing[0]}` : 'everything Stevin asks for';
        const cost = caps.cost ? 'charged what it reports'
          : 'charged at the prices stated for it in its [upstream.<name>.prices], else at its catalogue\u2019s; a model with neither is refused ("no price")';
        ul.append(el('li', null, `${u.name}${u.default ? ' (the default)' : ''}: ${ModelChoice.KINDS[u.kind] || u.kind} (kind ${u.kind}); ${lacks}; ${cost}.`));
      }
      box.append(ul);
    }
  }

  renderList() {
    if (!this.catalogue) return;
    const words = this.els.search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const all = [...this.catalogue.values()];
    const hits = all.filter((m) => {
      const hay = `${m.id} ${m.name} ${m.upstream || ''} ${m.reasoning ? 'reasoning' : ''}`.toLowerCase();
      return words.every((w) => hay.includes(w));
    });
    const shown = hits.slice(0, 150);
    this.els.status.textContent = ModelChoice.HINT;
    const rows = shown.map((m) => {
      const li = el('li', this.slots.includes(m.id) ? 'chosen' : '');
      const id = el('span', 'id');
      id.append(modelIcon(m.id, m, { size: 18 }), document.createTextNode(` ${m.id}`));
      // after the name: ⚙ when the model takes a reasoning effort, and the kind of model service it is reached through
      // when that is not the default (the info button says what each means)
      if (m.reasoning) { const g = el('span', 'effort', '⚙'); g.title = 'takes a reasoning effort'; id.append(g); }
      const up = (this.upstreams || new Map()).get(m.upstream);
      if (upstreamOf(m.id) && up) {
        const k = el('span', 'kind', up.kind);
        k.title = `through the model service ${up.name}: ${ModelChoice.KINDS[up.kind] || up.kind}`;
        id.append(k);
      }
      // a model a service that reports no cost has no price for: refused when asked (proxy/upstreams.py)
      const priced = m.in != null || m.out != null;
      const price = priced ? `${money(m.in)} / ${money(m.out)}` : (up && up.capabilities && !up.capabilities.cost ? 'no price: refused' : 'no price');
      const meta = el('span', 'meta', `${m.context ? `${Math.round(m.context / 1000)}k` : '?'} · ${price}`);
      li.append(id, meta, el('span', 'name', m.name));
      li.addEventListener('click', () => {
        const was = this.slots.indexOf(m.id);
        if (was >= 0 && was !== this.active) this.slots[was] = this.slots[this.active];     // a model once: the two swap
        this.slots[this.active] = m.id;
        const next = this.slots.indexOf('');
        if (next >= 0) this.active = next;
        this.renderSlots(); this.renderList();
      });
      return li;
    });
    if (hits.length > shown.length) rows.push(el('li', 'more', `${hits.length - shown.length} more: type in the search to narrow the list`));
    this.els.list.replaceChildren(...rows);
  }

  async save() {
    const quick = this.slots.filter(Boolean);
    if (!quick.length) { this.els.status.textContent = 'One model at least, please: every slot is empty.'; return; }
    if (await this.saveQuick(quick, this.els.status)) this.open(null);
  }

  /** `PUT /api/models/edits`, the installation's "Allow cheap models to edit"; shown back as the server saved it. */
  async saveCheapEdits(on) {
    try {
      const r = await fetch('api/models/edits', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ cheap: on }) });
      const d = await r.json();
      if (r.ok) this.choice = { ...this.choice, cheapEdits: d.cheapEdits === true };
      else console.warn('not saved', d.error);
    } catch (err) { console.warn('Not saved: the workspace server did not answer.'); }
    this.render();
  }

  /** `PUT /api/models/quick`; true when saved. */
  async saveQuick(quick, status = null) {
    const say = (t) => { if (status) status.textContent = t; else console.warn(t); };
    try {
      const r = await fetch('api/models/quick', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ quick }) });
      const d = await r.json();
      if (!r.ok) { say(d.error || `refused (HTTP ${r.status})`); return false; }
      this.choice = { ...this.choice, quick: d.quick };
      this.render();
      return true;
    } catch (err) { say('Not saved: the workspace server did not answer.'); return false; }
  }
}
