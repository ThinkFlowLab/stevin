// The Papers panel (doc/spec/5-agents/papers.md): the papers the mathematician attaches to this page, for
// every agent to read. A file is dropped here, picked (on the tablet the camera too: a photographed page), or fetched by
// its arXiv id or URL. The server stores it and the page's driver reads it; this only shows what the fold says and asks.
// A paper is never a mark: it is context for the agents, and an identified one may back a `known` row (server/marks.py).

import { el } from './margin.js';
import { mathEl } from './math.js';
import { newId } from './ids.js';

const ACCEPT = '.pdf,.ps,.html,.htm,.docx,.tex,.gz,.tgz,.tar,image/jpeg,image/png,image/*';
const REVIEW_WORDS = { queued: 'waiting', running: 'being reviewed', checked: 'checked on our kernel', handoff: 'handed to your coding agent', failed: 'failed' };
const SOURCE_WORDS = { fetching: 'being fetched', unpacking: 'being unpacked in the sandbox', ready: 'fetched', failed: 'not fetched' };
const STATE_WORDS = { fetching: 'being fetched', queued: 'waiting to be read', reading: 'being read', ready: 'read', failed: 'not read' };

function size(n) {
  if (n == null) return '';
  return n >= 2 ** 20 ? `${(n / 2 ** 20).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} kB`;
}

function standing(p) {
  const i = p.identified;
  if (!i) return p.state === 'ready' ? 'not looked up' : '';
  if (i.status === 'published') return `published${i.journalRef ? ` in ${i.journalRef}` : ''}${i.selfReported ? ' (as its authors say on arXiv)' : ''} · may back known`;
  if (i.status === 'preprint') return `preprint, arXiv:${i.arxiv}${i.version || ''} · may back a dashed known (preprint)`;
  return `not identified as a publication${i.why ? `: ${i.why}` : ''} · context for the agents only`;
}

export class PapersPanel {
  /** `pop`: the popover; `button`: the strip's button; `send`: sends an event on the page's socket; `consent`: the gear's
   *  Consent (what the models consent is, and turning it on); `maxMb`: the size a file may have. */
  constructor(pop, button, { board, page, send, consent, maxMb = 50, author = 'browser' }) {
    Object.assign(this, { pop, button, board, page, send, consent, maxMb, author });
    this.papers = [];
    this.sources = [];
    this.reviews = [];
    this.message = '';
    this.base = `api/pages/${encodeURIComponent(board)}/${encodeURIComponent(page)}/papers`;
  }

  update(papers, sources, reviews) {
    this.papers = papers || [];
    this.sources = sources || [];
    this.reviews = reviews || [];
    const live = this.papers.filter(p => !p.forgotten);
    this.button.dataset.count = live.length ? String(live.length) : '';
    this.button.classList.toggle('warn', live.some(p => p.state === 'failed') || this.sources.some(s => s.state === 'failed'));
    this.button.title = live.length ? `papers on this page: ${live.length}` : 'papers on this page: attach a paper for the agents to read';
    if (!this.pop.hidden) this.render();
  }

  say(text) { this.message = text; this.render(); }

  render() {
    const pop = this.pop;
    pop.replaceChildren();
    pop.append(el('h3', null, 'Papers on this page'));
    pop.append(el('p', 'small', 'Every agent reads them (the prover on its first turn); they are sources, not facts. An identified paper may back a known row; a preprint\'s is drawn dashed.'));
    const models = ((this.consent && this.consent.data && this.consent.data.rows) || []).find(r => r.component === 'models');
    const notice = el('p', 'small', 'PDFs, PostScript files and photos are read page by page by a model: their page images go to '
      + (models && models.consented && models.outside.length ? models.outside.join(', ') : 'the reader your consent allows')
      + '. LaTeX source, HTML and Word files are read on this computer.');
    pop.append(notice);
    if (models && !models.consented && !(models.own || []).length) {
      const row = el('div', 'row warn');
      row.append(el('span', 'small warn', 'AI models are off and no reader runs on a machine you control: a PDF is read from its text layer only, its formulas garbled.'));
      const b = el('button', null, 'Turn on AI models');
      b.type = 'button';
      b.addEventListener('click', () => this.consent.set('models', true).then(() => this.say('AI models are on; Retry a paper to read its pages.')).catch(e => this.say(`not changed: ${e.message}`)));
      row.append(b);
      pop.append(row);
    }
    // adding: drop, pick (the tablet's camera too), or an arXiv id or URL
    const drop = el('div', 'paper-drop', `Drop a file here, or choose one (PDF, PostScript, HTML, Word, LaTeX or a photo; at most ${this.maxMb} MB)`);
    const input = el('input');
    input.type = 'file';
    input.accept = ACCEPT;
    input.multiple = true;
    input.addEventListener('change', () => { for (const f of input.files) this.upload(f); input.value = ''; });
    drop.addEventListener('click', () => input.click());
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); for (const f of e.dataTransfer.files) this.upload(f); });
    pop.append(drop, input);
    input.hidden = true;
    const row = el('form', 'row');
    const text = el('input');
    text.placeholder = 'arXiv id (2502.08624) or https://… URL';
    text.setAttribute('aria-label', 'an arXiv identifier or a URL to fetch the paper from');
    const go = el('button', null, 'Fetch');
    go.type = 'submit';
    row.addEventListener('submit', (e) => { e.preventDefault(); const v = text.value.trim(); if (v) this.fetchPaper(v).then(() => { text.value = ''; }); });
    row.append(text, go);
    pop.append(row);
    if (this.message) pop.append(el('p', 'small paper-msg', this.message));
    const live = this.papers.filter(p => !p.forgotten);
    const gone = this.papers.filter(p => p.forgotten);
    const list = el('ul', 'papers');
    for (const p of live) list.append(this.item(p));
    if (!live.length) list.append(el('li', 'small', 'No paper yet.'));
    pop.append(list);
    pop.append(this.sourcesPart());
    if (gone.length) {
      const d = el('details', 'small');
      d.append(el('summary', null, `forgotten (${gone.length}): their files stay, ${size(gone.reduce((a, p) => a + (p.bytes || 0), 0))} in all`));
      for (const p of gone) {
        const r = el('div', 'row');
        r.append(el('span', null, `${p.ref} ${p.title || p.name || ''}`));
        const b = el('button', null, 'bring back');
        b.type = 'button';
        b.addEventListener('click', () => this.event('unforget', p));
        r.append(b);
        d.append(r);
      }
      pop.append(d);
    }
  }

  item(p) {
    const li = el('li', `paper ${p.state || ''}`);
    const head = el('div', 'row');
    head.append(el('b', null, p.ref || '?'), mathEl('span', 'paper-title', p.title || p.name || 'untitled'));
    li.append(head);
    if (p.authors && p.authors.length) li.append(el('div', 'small', p.authors.join(', ')));
    let st = STATE_WORDS[p.state] || p.state || '';
    if (p.state === 'reading' && p.pagesTotal) st += ` · ${p.pagesRead || 0} of ${p.pagesTotal} pages`;
    if (p.state === 'ready' && p.reader === 'none') st += ' · its text layer only (no vision reader)';
    if (p.state === 'ready' && p.reader === 'vision') st += ` · ${p.pagesRead || 0} pages read by a model`;
    li.append(el('div', 'small', [st, standing(p), size(p.bytes), p.format].filter(Boolean).join(' · ')));
    if (p.state === 'failed') li.append(el('div', 'small warn', `⚠ ${p.error || 'failed'}`));
    const o = p.outline || {};
    if ((o.results || []).length || (o.notFound || []).length) {     // the results in full in a tab of their own
      const d = el('div', 'small');
      const a = el('a', null, `${(o.results || []).length} numbered results`);
      a.href = `results.html?${new URLSearchParams({ board: this.board, page: this.page, paper: p.id })}`;
      a.target = '_blank';
      a.rel = 'noopener';
      a.title = 'every numbered result of this paper in full, typeset, in a new tab';
      d.append(a);
      if ((o.notFound || []).length) d.append(el('span', 'warn', ` · ${o.notFound.length} not found where a model said`));
      li.append(d);
    }
    const acts = el('div', 'row');
    if (p.state === 'failed') {
      const b = el('button', null, 'Retry');
      b.type = 'button';
      b.addEventListener('click', () => this.retry(p));
      acts.append(b);
    }
    if (p.sha256) {
      const a = el('a', 'button', 'file');
      a.href = `${this.base}/${p.id}/file`;
      a.title = 'the original, as you attached it';
      acts.append(a);
    }
    const f = el('button', null, 'forget');
    f.type = 'button';
    f.title = 'take the paper off the page (its file stays; bring it back from the forgotten list)';
    f.addEventListener('click', () => this.event('forget', p));
    acts.append(f);
    li.append(acts);
    return li;
  }

  /** The page's sources (R-289): what a tap on the Chair's proposal fetched from a URL, kept beside the papers. Asked
   *  for through the Chair only, so this part lists them and adds none. */
  sourcesPart() {
    const part = el('div', 'sources');
    part.append(el('h3', null, 'Sources'));
    if (!this.sources.length) {
      part.append(el('p', 'small', 'None yet. Give the Chair a URL (a file or a repository on GitHub, GitLab or Codeberg, a file on Gitee, or any page) and tap its proposal to fetch it; every agent then reads it.'));
      return part;
    }
    const list = el('ul', 'papers');
    for (const s of this.sources) list.append(this.sourceItem(s));
    part.append(list);
    return part;
  }

  sourceItem(s) {
    const li = el('li', `source ${s.state || ''}`);
    const head = el('div', 'row');
    head.append(el('b', null, s.ref || '?'), el('span', 'paper-title', s.what || s.url));
    li.append(head);
    const a = el('a', 'small source-url', s.url);
    a.href = s.url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    li.append(a);
    const when = s.t0 ? new Date(s.t0).toLocaleString() : '';
    const st = SOURCE_WORDS[s.state] || s.state || '';
    li.append(el('div', 'small', [st, s.commit ? `commit ${s.commit.slice(0, 10)}` : '', s.state === 'ready' ? `${s.files || 0} files` : '',
      size(s.bytes), when, s.askedBy ? `asked by ${s.askedBy} on the Chair's proposal` : ''].filter(Boolean).join(' · ')));
    if ((s.licences || []).length) li.append(el('div', 'small', `licence: ${s.licences.map(l => `${l.path}${l.line ? ` (${l.line})` : ''}`).join('; ')}`));
    else if (s.state === 'ready' && (s.files || 0) > 1) li.append(el('div', 'small warn', 'no licence file found'));
    if (s.leftOut) li.append(el('div', 'small', `${s.leftOut} links or special files left out`));
    if (s.state === 'failed') li.append(el('div', 'small warn', `⚠ ${s.error || 'failed'}`));
    // its reviews (R-290): what was asked and how it went; the notice in the Chair's thread says the rest
    for (const r of (this.reviews || []).filter(x => x.sourceId === s.id)) {
      const words = [`review of ${r.theorem}`, REVIEW_WORDS[r.state] || r.state, r.path,
        r.state === 'checked' ? (r.sorry ? 'rests on sorry' : 'no sorry') : '', r.state === 'handoff' || r.state === 'failed' ? r.error : ''];
      li.append(el('div', `small review ${r.state || ''}`, words.filter(Boolean).join(' · ')));
    }
    return li;
  }

  event(type, p) {
    this.send({ type, id: newId(type[0]), board: this.board, page: this.page,
      author: this.author, t0: Date.now(), paperId: p.id });
  }

  async upload(file) {
    if (file.size > this.maxMb * 2 ** 20) { this.say(`${file.name} is ${size(file.size)}; a paper is at most ${this.maxMb} MB`); return; }
    this.say(`sending ${file.name} (${size(file.size)})…`);
    const r = await fetch(`${this.base}?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file,
      headers: { 'Content-Type': 'application/octet-stream' } }).catch(e => ({ ok: false, status: 0, json: async () => ({ error: e.message }) }));
    const d = await r.json().catch(() => ({}));
    if (r.status === 413) this.say(`${file.name}: too large; a paper is at most ${this.maxMb} MB`);
    else if (!r.ok) this.say(`${file.name}: ${d.error || `refused (${r.status})`}`);
    else this.say(d.duplicate ? `${file.name} is ${d.ref} already` : `${file.name} is ${d.ref}; the agents read it now`);
  }

  async fetchPaper(text) {
    const arxiv = /^(arxiv:)?\d{4}\.\d{4,5}(v\d+)?$|^[a-z-]+(\.[A-Z]{2})?\/\d{7}(v\d+)?$/i.test(text);
    const body = arxiv ? { arxiv: text } : { url: text };
    const post = () => fetch(this.base, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    let r = await post();
    let d = await r.json().catch(() => ({}));
    if (r.status === 409 && d.ask) {
      // a host not allowed yet: the author's consent, by name, once; kept in the gear under Literature search
      if (!window.confirm(`Fetch papers from ${d.ask}?\n\nThe workspace will fetch this paper, and later ones you name, from ${d.ask}. You can remove it in the gear, under Literature search.`)) {
        this.say(`not fetched: ${d.ask} is not allowed`);
        return;
      }
      const a = await fetch('api/consent/domains', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ add: d.ask }) });
      if (!a.ok) { this.say(`not allowed: ${(await a.json().catch(() => ({}))).error || a.status}`); return; }
      if (this.consent) this.consent.load().catch(() => {});
      r = await post();
      d = await r.json().catch(() => ({}));
    }
    if (!r.ok) this.say(d.error || `refused (${r.status})`);
    else this.say(`${d.ref} is being fetched`);
  }

  async retry(p) {
    const r = await fetch(`${this.base}/${p.id}/retry`, { method: 'POST' });
    if (!r.ok) this.say(`${p.ref}: ${(await r.json().catch(() => ({}))).error || r.status}`);
  }
}

/** The gear's list of hosts papers may be fetched from, under "Outside this computer". */
export function domainsList(box, consent) {
  const show = (d) => {
    box.replaceChildren();
    const hosts = (d && d.paperDomains) || [];
    box.append(el('div', 'small', hosts.length ? 'Papers may be fetched by their URL from:' : 'No host is allowed to fetch papers from by URL yet; the Papers panel asks the first time.'));
    for (const h of hosts) {
      const r = el('div', 'row');
      r.append(el('span', null, h));
      const b = el('button', null, 'remove');
      b.type = 'button';
      b.addEventListener('click', async () => {
        const res = await fetch('api/consent/domains', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ remove: h }) });
        if (res.ok) consent.show(await res.json());
      });
      r.append(b);
      box.append(r);
    }
  };
  return show;
}
