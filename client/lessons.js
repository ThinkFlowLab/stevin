// The gear's Lessons (server/lessons.py): what the Chair proposed and the mathematician kept, on every board.
// A lesson names whose shortcoming it is and its kind; it is struck here (and brought back), and said when it quotes the
// mathematics. Whether the agents are given their lessons is one switch. A lesson's one line and its body are the Chair's
// prose, shown as the Chair's panel shows them (client/prose.js).
import { el } from './margin.js';
import { proseEl, inlineEl } from './prose.js';

export class LessonsPanel {
  /** `els`: list (a div), feed (checkbox), filter (select of agents and statuses). */
  constructor(els) {
    this.els = els;
    els.feed.addEventListener('change', () => this.post({ action: 'feed', on: els.feed.checked }));
    if (els.filter) els.filter.addEventListener('change', () => this.render());
  }

  async load() {
    const r = await fetch('api/lessons');
    if (r.ok) { this.data = await r.json(); this.render(); }
  }

  async post(body) {
    const r = await fetch('api/lessons', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) { console.warn('lessons refused', await r.text()); return this.load(); }
    this.data = await r.json();
    this.render();
  }

  render() {
    const d = this.data || { lessons: [], feed: true };
    this.els.feed.checked = !!d.feed;
    const want = this.els.filter ? this.els.filter.value : '';
    const shown = d.lessons.filter(l => !want || l.status === want || l.agent === want);
    const list = this.els.list;
    list.replaceChildren();
    if (!shown.length) { list.append(el('p', 'small', d.lessons.length ? 'none of this kind' : 'no lessons kept yet: ⚡ in the Chair\'s panel asks it to propose some')); return; }
    for (const l of shown) {
      const row = el('div', `lesson ${l.status}`);
      const e = l.evidence || {};
      const day = l.ts ? new Date(l.ts).toISOString().slice(0, 10) : '';
      row.append(inlineEl('div', null, l.summary));
      row.append(el('div', 'small', `${l.agent} · ${l.kind} · ${e.board || '?'}/${e.page || '?'} · ${day} · ${l.status}`
        + (l.fixedBy ? ` by ${l.fixedBy}` : '') + (l.mathematics ? ' · contains mathematics' : '')));
      if (l.body) { const more = el('details'); more.append(el('summary', null, 'in full'), proseEl('div', 'small', l.body)); row.append(more); }
      if (l.status !== 'retired') {
        const b = el('button', null, l.status === 'struck' ? 'Bring back' : 'Strike');
        b.title = l.status === 'struck' ? 'the Chair finds it again and the agent is given it again' : 'no longer found by the Chair nor given to any agent; it stays in the list';
        b.addEventListener('click', () => this.post({ action: l.status === 'struck' ? 'unstrike' : 'strike', lesson: l.lesson }));
        row.append(b);
      }
      list.append(row);
    }
  }
}
