/* The page's history in git's words (doc/spec/3-statements/page-history-and-review.md, R-156 to R-159): behind the
 * page's title, the branches and on each its commits with tag, date and time; Commit at any time, a tag on any commit,
 * changed or removed later; a tap opens a commit read-only, and the first edit there starts a branch from it. The
 * server keeps everything in the page's own log (server/history.py); this module only shows it and sends the taps. */

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

const two = (n) => String(n).padStart(2, '0');
export function when(ts) {
  if (!ts) return '';
  const d = new Date(ts);
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
}

/** A commit as the history names it: its tag, else its date and time. */
export function commitName(c) {
  return c.tag ? c.tag.phrase : when(c.ts) || c.id;
}

export class HistoryPanel {
  /** `pop`: the popover; `ctx`: {board, page, branch, commit, send(ev) -> ack, go(query), newId, author}. */
  constructor(button, pop, ctx) {
    this.button = button;
    this.pop = pop;
    this.ctx = ctx;
    this.history = { branch: 'main', branches: [] };
    this.pending = null;
  }

  update(history, pending) {
    if (history) this.history = history;
    this.pending = pending || null;
    this.button.title = `history of this page: ${this.current().commits.length} commit${this.current().commits.length === 1 ? '' : 's'} on ${this.ctx.branch}`
      + (this.history.branches.length > 1 ? ` · ${this.history.branches.length} branches` : '');
    this.button.classList.toggle('branch', this.ctx.branch !== 'main');
    if (!this.pop.hidden) this.render();
  }

  current() {
    return this.history.branches.find(b => b.name === this.ctx.branch) || { name: this.ctx.branch, commits: [] };
  }

  find(commitId) {
    for (const b of this.history.branches) for (const c of b.commits) if (c.id === commitId) return { branch: b, commit: c };
    return null;
  }

  send(ev) {
    return this.ctx.send({ id: this.ctx.newId(ev.type === 'commit' ? 'k' : ev.type === 'tag' ? 'g' : ev.type === 'reset' ? 'rs' : 'br'),
      board: this.ctx.board, page: this.ctx.page, author: this.ctx.author, t0: Date.now(), ...ev });
  }

  render() {
    const p = this.pop;
    p.replaceChildren();
    p.append(el('h4', null, `History · ${this.ctx.branch}`));
    if (!this.ctx.commit) p.append(this.commitForm());
    for (const b of this.history.branches) {
      const sec = el('div', `branch${b.name === this.ctx.branch ? ' here' : ''}`);
      const head = el('div', 'branch-head');
      if (b.name === this.ctx.branch && !this.ctx.commit) head.append(el('strong', null, b.name), el('span', 'small', ' · this working copy'));
      else {
        const a = el('a', 'ref', b.name); a.href = '#';
        a.addEventListener('click', (e) => { e.preventDefault(); this.ctx.go(b.name === 'main' ? {} : { branch: b.name }); });
        head.append(a);
      }
      if (b.fromCommit) {
        const from = this.find(b.fromCommit);
        head.append(el('span', 'small', ` · from ${from ? commitName(from.commit) : b.fromCommit}`));
      }
      sec.append(head);
      if (!b.commits.length) sec.append(el('div', 'small', 'no commit yet'));
      for (const c of b.commits) sec.append(this.commitRow(b, c));
      p.append(sec);
    }
    return p;
  }

  commitForm() {
    const f = el('div', 'commit-form');
    const phrase = el('input'); phrase.placeholder = 'tag (optional): a short phrase'; phrase.maxLength = 80;
    const text = el('textarea'); text.placeholder = 'a paragraph (optional)'; text.maxLength = 600; text.rows = 2;
    const go = el('button', 'primary', 'Commit');
    go.title = 'fix the page as it is now, with its date and time; nothing is copied and nothing changes';
    go.addEventListener('click', async () => {
      go.disabled = true;
      try {
        const k = await this.send({ type: 'commit', ...(this.ctx.branch !== 'main' ? { branch: this.ctx.branch } : {}), upTo: 0 });
        if (phrase.value.trim()) await this.send({ type: 'tag', commitId: k.id, phrase: phrase.value.trim(), ...(text.value.trim() ? { text: text.value.trim() } : {}) });
        phrase.value = ''; text.value = '';
      } catch (err) { f.append(el('div', 'ind no', `✗ ${err.message}`)); }
      go.disabled = false;
    });
    f.append(phrase, text, go);
    return f;
  }

  commitRow(b, c) {
    const row = el('div', `commit${c.discarded ? ' discarded' : ''}${this.ctx.commit === c.id ? ' open' : ''}`);
    const name = el('a', 'ref', commitName(c)); name.href = '#';
    name.title = `${when(c.ts)}${c.tag && c.tag.text ? '\n' + c.tag.text : ''}${c.auto ? '\n' + (c.reason || 'made by the workspace') : ''}`;
    name.addEventListener('click', (e) => { e.preventDefault(); this.ctx.go({ commit: c.id }); });
    row.append(name);
    if (c.tag) row.append(el('span', 'small', ` · ${when(c.ts)}`));
    if (c.auto) row.append(el('span', 'small', ' · before a change of meaning'));
    if (c.discarded) row.append(el('span', 'small', ' · dropped by a reset, kept in the log'));
    const tag = el('button', 'small', c.tag ? 'retag' : 'tag');
    tag.addEventListener('click', () => this.tagForm(row, c));
    row.append(tag);
    if (c.tag) {
      const rm = el('button', 'small', 'remove tag');
      rm.addEventListener('click', () => this.send({ type: 'tag', commitId: c.id, removed: true }).catch(() => {}));
      row.append(rm);
    }
    if (b.name === this.ctx.branch && !this.ctx.commit && !c.discarded && c !== b.commits[0]) row.append(this.resetButton(b, c));
    else if (b.name === this.ctx.branch && !this.ctx.commit && this.pending && !c.discarded) row.append(this.resetButton(b, c));
    return row;
  }

  /** Going back to a commit: the history first says what it drops, everything since that commit, unrelated work
   *  included; the dropped events stay in the log, marked discarded. A second tap goes ahead. */
  resetButton(b, c) {
    const btn = el('button', 'small', 'go back to this');
    btn.title = 'reset this working copy to this commit';
    let armed = false;
    btn.addEventListener('click', async () => {
      if (!armed) {
        armed = true;
        try {
          const d = await (await fetch(`api/pages/${encodeURIComponent(this.ctx.board)}/${encodeURIComponent(this.ctx.page)}/reset?branch=${encodeURIComponent(b.name)}&to=${encodeURIComponent(c.id)}`)).json();
          btn.textContent = `${d.line}: tap again to go back`;
        } catch (_) { btn.textContent = 'tap again to go back'; }
        btn.classList.add('confirm');
        return;
      }
      btn.disabled = true;
      try { await this.send({ type: 'reset', toCommit: c.id, ...(b.name !== 'main' ? { branch: b.name } : {}) }); } catch (err) { btn.textContent = `✗ ${err.message}`; }
    });
    return btn;
  }

  tagForm(row, c) {
    const f = el('div', 'tag-form');
    const phrase = el('input'); phrase.value = c.tag ? c.tag.phrase : ''; phrase.maxLength = 80; phrase.placeholder = 'a short phrase';
    const text = el('textarea'); text.value = c.tag ? c.tag.text || '' : ''; text.maxLength = 600; text.rows = 2;
    const ok = el('button', 'primary', 'Tag');
    ok.addEventListener('click', async () => {
      if (!phrase.value.trim()) return;
      ok.disabled = true;
      try { await this.send({ type: 'tag', commitId: c.id, phrase: phrase.value.trim(), ...(text.value.trim() ? { text: text.value.trim() } : {}) }); }
      catch (err) { f.append(el('div', 'ind no', `✗ ${err.message}`)); ok.disabled = false; }
    });
    f.append(phrase, text, ok);
    row.after(f);
  }
}

/** The band of a commit opened read-only: which commit, the way back, and that the first edit starts a branch. */
export function commitBand(bar, c, branch, back) {
  bar.replaceChildren();
  bar.hidden = false;
  bar.append(el('span', 'say', `Commit ${c ? commitName(c) : ''}${c && c.tag ? ` (${when(c.ts)})` : ''} · read-only. Writing on it starts a branch from it; the commit itself never changes.`));
  const b = el('button', null, `back to ${branch}`);
  b.addEventListener('click', back);
  bar.append(b);
}

/** The dialog the first edit on a commit opens: a branch's name, filled in from the tag or the date. */
export function branchDialog(c, taken) {
  return new Promise((resolve) => {
    const d = el('div', 'popover branch-dialog');
    d.setAttribute('role', 'dialog');
    d.append(el('h4', null, `This starts a branch from ${commitName(c)}`));
    const name = el('input');
    let base = (c.tag ? c.tag.phrase : when(c.ts)).slice(0, 50) || 'branch';
    let n = 2, v = base;
    while (taken.includes(v)) v = `${base} ${n++}`;
    name.value = v; name.maxLength = 60;
    const ok = el('button', 'primary', 'Start the branch');
    const cancel = el('button', null, 'Cancel');
    const done = (val) => { d.remove(); resolve(val); };
    ok.addEventListener('click', () => { if (name.value.trim()) done(name.value.trim()); });
    cancel.addEventListener('click', () => done(null));
    d.append(name, el('div', 'actions'));
    d.lastChild.append(ok, cancel);
    d.style.top = '80px'; d.style.left = '50%'; d.style.transform = 'translateX(-50%)';
    document.body.append(d);
    name.focus(); name.select();
  });
}

/** Copy a row, with the definitions it reaches, to another page of the board or a branch (server/copy.py).
 *  A clash (the target defines a name otherwise) shows both definitions and offers to rename the copy or cancel. */
export async function copyDialog(row, ctx) {
  const d = el('div', 'popover copy-dialog');
  d.setAttribute('role', 'dialog');
  d.append(el('h4', null, `Copy ${row.ref || row.short} with the definitions it uses`));
  const pageSel = el('select'); const branchSel = el('select');
  const msg = el('div', 'small');
  const go = el('button', 'primary', 'Copy'); const cancel = el('button', null, 'Cancel');
  const done = () => d.remove();
  cancel.addEventListener('click', done);
  let pages = [];
  // the board's pages, as the page list has them (GET /api/boards/{board}); a POST to …/pages would make a new one
  try { pages = ((await (await fetch(`api/boards/${encodeURIComponent(ctx.board)}`)).json()).pages || []).map(p => p.page); } catch (_) { /* offline */ }
  for (const p of pages) { const o = el('option', null, p === ctx.page ? `${p} (this page)` : p); o.value = p; pageSel.append(o); }
  pageSel.value = pages.find(p => p !== ctx.page) || ctx.page;
  const fillBranches = async () => {
    branchSel.replaceChildren();
    let hist = { branches: [{ name: 'main' }] };
    try { hist = (await (await fetch(`api/pages/${encodeURIComponent(ctx.board)}/${encodeURIComponent(pageSel.value)}?strokes=0`)).json()).history || hist; } catch (_) { /* offline */ }
    for (const b of hist.branches) {
      if (pageSel.value === ctx.page && b.name === ctx.branch && !ctx.commit) continue;     // not onto itself
      const o = el('option', null, b.name); o.value = b.name; branchSel.append(o);
    }
  };
  pageSel.addEventListener('change', fillBranches);
  await fillBranches();
  const renames = {};
  const send = async () => {
    go.disabled = true;
    const body = { from: { page: ctx.page, ...(ctx.commit ? { commit: ctx.commit } : { branch: ctx.branch }) }, rows: [row.id],
      branch: branchSel.value || 'main', renames, author: ctx.author };
    const r = await fetch(`api/pages/${encodeURIComponent(ctx.board)}/${encodeURIComponent(pageSel.value)}/copy`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const got = await r.json().catch(() => ({}));
    go.disabled = false;
    if (r.ok) {
      msg.textContent = `copied to page ${pageSel.value}${branchSel.value !== 'main' ? `, branch ${branchSel.value}` : ''}`;
      go.replaceWith(Object.assign(el('button', 'primary', 'Open it'), { onclick: () => ctx.open(pageSel.value, branchSel.value) }));
      return;
    }
    msg.replaceChildren(el('div', 'ind no', got.refused || got.error || 'refused'));
    for (const c of got.clashes || []) {
      const box = el('div', 'clash');
      box.append(el('div', null, `\`${c.name}\` here (${c.source.ref}):`), el('pre', 'lean', c.source.decl || ''),
        el('div', null, `\`${c.name}\` on the target (${c.target.ref}):`), el('pre', 'lean', c.target.decl || ''));
      const input = el('input'); input.value = renames[c.name] || c.suggest; input.maxLength = 40;
      input.addEventListener('input', () => { renames[c.name] = input.value.trim(); });
      renames[c.name] = input.value;
      box.append(el('span', null, 'rename the copy to '), input);
      msg.append(box);
    }
    if ((got.clashes || []).length) go.textContent = 'Copy renamed';
  };
  go.addEventListener('click', () => send().catch((err) => { go.disabled = false; msg.textContent = `✗ ${err.message}`; }));
  d.append(el('label', null, 'to page '), pageSel, el('label', null, ' branch '), branchSel, msg, el('div', 'actions'));
  d.lastChild.append(go, cancel);
  d.style.top = '80px'; d.style.left = '50%'; d.style.transform = 'translateX(-50%)';
  document.body.append(d);
}
