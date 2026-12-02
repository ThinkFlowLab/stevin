// A paper's numbered results in full: the Papers panel's "N numbered results" opens this in a tab of its
// own. Each statement as the paper says it, from the page's index (the outline's own is cut near 300 characters), typeset
// (a LaTeX source's macros were expanded when it was read). ?board=…&page=…&paper=<paper id>

import './csrf.js';                         // first: requests that change something carry the door's token
import { mathEl } from './math.js';

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

const q = new URLSearchParams(location.search);
const [board, page, paper] = ['board', 'page', 'paper'].map(k => q.get(k) || '');
const list = document.getElementById('list');

function anchor(label) { return 'r-' + String(label).toLowerCase().replace(/[^a-z0-9]+/g, '-'); }

async function main() {
  const url = `api/pages/${encodeURIComponent(board)}/${encodeURIComponent(page)}/papers/${encodeURIComponent(paper)}/results`;
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`);
  const d = await r.json();
  const name = d.title || d.name || d.ref || 'the paper';
  document.title = `${d.ref ? d.ref + ' · ' : ''}${name} · numbered results`;
  document.getElementById('title').replaceChildren(mathEl('span', null, name));
  document.getElementById('who').textContent = [d.ref, (d.authors || []).join(', '), `${d.results.length} numbered results`,
                                                `${board}, page ${page}`].filter(Boolean).join(' · ');
  const toc = document.getElementById('toc');
  list.replaceChildren();
  for (const res of d.results) {
    const id = anchor(res.label);
    const a = el('a', null, res.label);
    a.href = `#${id}`;
    toc.append(a);
    const art = el('article');
    art.id = id;
    const h = el('h2', null, res.label);
    h.append(el('span', 'page', `p. ${res.page}`));
    let text = String(res.statement || '');
    const head = text.match(new RegExp(`^\\W{0,4}${res.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b\\.?\\s*`));
    if (head) text = text.slice(head[0].length);                  // the heading says the label
    text = text.replace(/[ \t]*\n(?![ \t]*\n)(?![ \t]*(?:\([0-9a-z]{1,4}\)|•)\s)[ \t]*/g, ' ');   // the source's line breaks are not the paper's; a list item keeps its line
    art.append(h, mathEl('div', 'statement', text));
    if (res.source === 'outline') art.append(el('div', 'sub', 'as the outline cut it: the paper\'s text has no paragraph for this label'));
    list.append(art);
  }
  if ((d.notFound || []).length) list.append(el('p', 'warn', `not found on their page: ${d.notFound.join(', ')}`));
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

main().catch(e => list.replaceChildren(el('p', 'warn', `the results could not be read: ${e.message}`)));
