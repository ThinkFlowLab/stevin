// "Outside this computer" in the gear's panel (invariant 6, doc/spec/7-platform/consent.md): one check-mark per
// component for the whole installation. Ticked, the component may use a service outside; unticked, it runs on a machine
// you control, or it is off. A change is written at once (PUT /api/consent) and holds from the next request; a request
// already sent is not recalled. The server decides (server/consent.py); this only shows and asks.
//
// The MCP section (R-263): the boards there are now, each ticked or not, "All boards" and "New boards"; a program that is a
// client reaches a board only while MCP is ticked and the board is (or All boards is). Each change is written at once
// (PUT /api/consent/mcp) and the door (server/external.py) decides from the next request. Above them, stevin-mcp itself
// (GET /api/mcp): whether it runs, the address a client is given, and on the computer itself a Copy of the token
// (GET /api/mcp/token), which a paired device is not given.
//
// A change made elsewhere reaches an open page through the status strip's poll (`follow`): the check-marks and a consent a
// paired device asked to turn on (R-231). On the computer, such a request is a notice with Confirm and Refuse in the
// corner, the gear open or not; on the device, the panel says it waits, and shows the check-mark once it is confirmed.

import { el } from './margin.js';
import { stack, BOX } from './update.js';

const ASK_ID = 'consent-ask';

export class Consent {
  /** `box`: the element the rows go in; `changed`: called with the panel's data after every load or change; `mcpBox`: the
   *  element the MCP section goes in. */
  constructor(box, changed, mcpBox) {
    this.box = box;
    this.changed = changed || (() => {});
    this.mcpBox = mcpBox || null;
    this.server = null;               // stevin-mcp as GET /api/mcp last said, for the MCP section
    this.data = null;
    this.key = null;                   // the check-marks and the request the last poll saw
  }

  /** From every status poll (`c`: its `consent`): the panel loaded again when the check-marks or a request changed since
   *  the last poll, and on the computer the notice of a request. */
  follow(c) {
    if (!c) return;
    const key = JSON.stringify([c.marks || {}, c.pending || []]);
    if (this.key !== null && key !== this.key) this.load().catch(() => {});
    this.key = key;
    this.asked(c.here && (c.pending || []).length ? c.pending : null);
  }

  /** The notice of a consent a device asked for, on the computer; null takes it away. */
  asked(components) {
    const old = document.getElementById(ASK_ID);
    const want = components ? components.join(', ') : '';
    if (old && old.dataset.components === want) return old;
    if (old) old.remove();
    if (!components) return null;
    const box = el('div', 'consent-ask');
    box.style.cssText = BOX;
    box.id = ASK_ID;
    box.dataset.components = want;
    box.setAttribute('role', 'alertdialog');
    const head = el('div', null, 'A paired device asks for consent');
    head.style.cssText = 'font-weight:600;font-size:14px;margin-bottom:4px';
    box.append(head, el('div', null, `It asks to turn on: ${want}. Nothing is sent until you confirm it here.`));
    const row = el('div');
    row.style.cssText = 'display:flex;gap:8px;justify-content:flex-end;margin-top:8px';
    const button = 'font:inherit;padding:4px 14px;border-radius:6px;border:1px solid var(--rule,#ccc);background:var(--paper,#fff);color:inherit;cursor:pointer';
    const no = el('button', null, 'Refuse'), yes = el('button', null, 'Confirm');
    for (const b of [no, yes]) { b.type = 'button'; b.style.cssText = button; }
    no.addEventListener('click', () => { box.remove(); this.confirm(true); });
    yes.addEventListener('click', () => { box.remove(); this.confirm(false); });
    row.append(no, yes);
    box.append(row);
    stack().append(box);
    return box;
  }

  async setMcp(change) {
    const r = await fetch('api/consent/mcp', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change) });
    if (!r.ok) throw new Error(await r.text());
    this.show(await r.json());
  }

  async load() {
    const [r, m] = await Promise.all([fetch('api/consent'), this.mcpBox ? fetch('api/mcp').catch(() => null) : null]);
    if (m && m.ok) this.server = await m.json();
    if (r.ok) this.show(await r.json());
    return this.data;
  }

  /** A button that copies what `text()` gives; it says Copied, or why not. */
  copy(label, text) {
    const b = el('button', null, label);
    b.type = 'button';
    b.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(await text());
        b.textContent = 'Copied';
      } catch (err) {
        b.textContent = 'Not copied';
        b.title = String(err.message || err);
      }
      setTimeout(() => { b.textContent = label; }, 2000);
    });
    return b;
  }

  /** stevin-mcp's line in the MCP section: running or not, its address, and the token's Copy on the computer itself. */
  showServer(s) {
    const p = el('p', 'small mcp-server');
    if (!s) return p;
    if (!s.running) {
      p.append('stevin-mcp is not running: it starts with ./stevinctl start, or ./stevinctl mcp start on its own.');
      return p;
    }
    p.dataset.running = '1';
    p.append('stevin-mcp runs at ', el('code', null, s.url), ' ');
    p.append(this.copy('Copy address', async () => s.url));
    if (s.here) {
      p.append(' ', this.copy('Copy token', async () => {
        const r = await fetch('api/mcp/token', { cache: 'no-store' });
        if (!r.ok) throw new Error(await r.text());
        return r.text();
      }));
      p.append('. A client sends the token as the header Authorization: Bearer <token>.');
    } else {
      p.append('. The token is copied on the computer itself (or ./stevinctl mcp token there).');
    }
    return p;
  }

  async set(component, on) {
    const r = await fetch('api/consent', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ [component]: on }) });
    if (!r.ok) throw new Error(await r.text());
    this.show(await r.json());
  }

  /** A consent a device asked for, confirmed or refused here on the computer (a device's own page is refused). */
  async confirm(refuse = false) {
    const r = await fetch('api/consent/confirm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refuse }) });
    if (r.ok) this.show(await r.json());
    else this.load();
  }

  show(d) {
    this.data = d;
    this.box.replaceChildren();
    if ((d.pending || []).length) {
      // turned on from a paired device: in force only once confirmed on this computer (server/door.py)
      const p = el('div', 'row consent-pending');
      p.append(el('span', 'small warn', `Asked on a paired device: ${d.pending.join(', ')} on. It waits for you to confirm it on the computer itself (./stevinctl consent confirm, or here in the computer's own browser). `));
      const yes = el('button', null, 'Confirm'), no = el('button', null, 'Refuse');
      yes.type = no.type = 'button';
      yes.addEventListener('click', () => this.confirm(false));
      no.addEventListener('click', () => this.confirm(true));
      p.append(yes, no);
      this.box.append(p);
    }
    for (const row of d.rows || []) this.box.append(this.row(row, (d.rowOff || d.off || {})[row.component]));
    this.light();
    if (this.mcpBox) this.showMcp(d.mcp || { boards: [], allBoards: false, newBoards: false }, (d.rows || []).find((r) => r.component === 'mcp'));
    this.changed(d);
  }

  /** One check-box: ticked or not, what a change sends; it stays as it was when the server refuses. */
  box1(text, checked, change, { disabled = false, data = {} } = {}) {
    const label = el('label', 'row consent');
    const box = el('input');
    box.type = 'checkbox';
    box.checked = !!checked;
    box.disabled = disabled;
    Object.assign(box.dataset, data);
    box.addEventListener('change', () => {
      box.disabled = true;
      this.setMcp(change(box.checked)).catch((err) => { box.checked = !box.checked; box.disabled = disabled; console.warn('MCP boards refused', err.message); });
    });
    label.append(box, el('span', 'consent-words', text));
    return label;
  }

  showMcp(m, row) {
    this.mcpBox.replaceChildren();
    const on = !!(row && row.consented);
    this.mcpBox.append(this.showServer(this.server));
    const open = m.allBoards || m.newBoards || (m.boards || []).some((b) => b.ticked);
    this.mcpBox.append(el('p', 'small', !on
      ? 'MCP is off: no program reaches any board. Tick MCP above to let a program that holds the token reach the boards ticked here.'
      : open ? 'A program that holds the MCP token reaches the boards ticked here, and nothing else.'
        : 'MCP is on, but no board is ticked: a program that holds the token reaches nothing until you tick one here.'));
    this.mcpBox.append(this.box1('All boards', m.allBoards, (v) => ({ allBoards: v }), { data: { mcp: 'all' } }));
    this.mcpBox.append(this.box1('New boards: a program may make a board, which is then ticked here', m.newBoards, (v) => ({ newBoards: v }), { data: { mcp: 'new' } }));
    if (!(m.boards || []).length) this.mcpBox.append(el('p', 'small', 'No boards yet.'));
    for (const b of m.boards || []) {
      // with All boards every board is reached: shown ticked, its own tick kept for when All boards is unticked
      this.mcpBox.append(this.box1(b.board, m.allBoards || b.ticked, (v) => ({ board: b.board, on: v }),
        { disabled: !!m.allBoards, data: { mcp: 'board', board: b.board } }));
    }
  }

  /** The check-mark of `component` in view and lit for a moment: where a notice's link leads (R-107). Nothing is ticked.
   *  The gear loads the rows again as it opens, so which one is lit is kept here and drawn with them (`show`). */
  async point(component) {
    this.pointed = component;
    clearTimeout(this.pointedFor);
    this.pointedFor = setTimeout(() => { this.pointed = null; this.light(); }, 4000);
    await this.load();
  }

  light() {
    for (const label of this.box.querySelectorAll('label.consent')) {
      const on = !!this.pointed && label.querySelector('input').dataset.component === this.pointed;
      label.classList.toggle('pointed', on);
      if (on) label.scrollIntoView({ block: 'center' });
    }
  }

  row(r, off) {
    const label = el('label', 'row consent');
    const box = el('input');
    box.type = 'checkbox';
    box.checked = !!r.consented;
    box.dataset.component = r.component;
    box.disabled = !!r.locked;               // a zone's lock (server/consent.zone): no check-mark lifts it
    box.addEventListener('change', () => {
      box.disabled = true;
      this.set(r.component, box.checked).catch((err) => { box.checked = !box.checked; console.warn('consent refused', err.message); })
        .finally(() => { box.disabled = !!r.locked; });
    });
    const words = el('span', 'consent-words');
    words.append(el('b', null, r.label));
    const where = r.outside.length ? `${r.consented ? 'goes to' : 'would go to'} ${r.outside.join(', ')}` : 'nothing outside is configured';
    const without = r.own.length ? `without it: ${r.own.join(', ')}` : 'without it: off';
    words.append(el('span', 'small', ` · sends ${r.sends} · ${where} · ${without}`));
    if (r.warning) words.append(el('span', 'small warn consent-warning', ` · ${r.warning}`));
    if (r.locked) words.append(el('span', 'small warn', ` · locked: ${r.locked}`));
    if (off) words.append(el('span', 'small warn', ` · ${off}`));
    label.append(box, words);
    return label;
  }
}
