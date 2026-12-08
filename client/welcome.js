// The welcome page (a hosted installation): the boards of this installation, newest change first; a new one; a board
// archived out of the list (kept whole on the server, for analysis) and restored. Names go into the page as text only.

import './csrf.js';                         // first: requests that change something carry the door's token
import { announce, watchVersion } from './update.js';

const $ = (id) => document.getElementById(id);
const NAME = /^[A-Za-z0-9._-]{1,64}$/;

const nav = { go: (url) => { location.href = url; } };   // a driver replaces `go` to see where a choice leads
const open = (board, page) => `./?board=${encodeURIComponent(board)}&page=${encodeURIComponent(page || '1')}`;

function when(ms) {
  const d = new Date(ms);
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
                 : d.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' });
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

async function post(url) {
  const r = await fetch(url, { method: 'POST' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}

function say(text) { $('form-error').textContent = text; }

async function load() {
  let data = { boards: [] }, archived = [];
  try {
    data = await (await fetch('api/boards')).json();
    archived = (await (await fetch('api/boards?archived=1')).json()).archived || [];
  } catch (err) { say('The server does not answer.'); }
  if (data.author) $('who').textContent = `Your boards, ${data.author}`;
  $('notice').hidden = !data.hosted;      // R-117: an installation that serves someone else says the operator reads it all
  if (data.operator) $('operator').textContent = data.operator;         // who runs this installation, from its configuration
  const list = $('boards');
  list.replaceChildren();
  for (const b of data.boards || []) {
    const a = el('a');
    a.href = open(b.board, b.latest);
    a.append(el('span', 'name', b.board), el('span', 'meta', `${b.pages} page${b.pages === 1 ? '' : 's'} · ${when(b.modified)}`));
    const arch = el('button', 'row-act', 'Archive');
    arch.type = 'button';
    arch.title = `take ${b.board} out of this list; it is kept, and can be restored below`;
    arch.addEventListener('click', async () => {
      arch.disabled = true;
      try { await post(`api/boards/${encodeURIComponent(b.board)}/archive`); say(''); } catch (x) { say(`Not archived: ${x.message}`); }
      await load();
    });
    const li = el('li'); li.dataset.board = b.board; li.append(a, arch); list.append(li);
  }
  $('empty').hidden = (data.boards || []).length > 0;

  const alist = $('archived-list');
  alist.replaceChildren();
  for (const b of archived) {
    const back = el('button', 'row-act', 'Restore');
    back.type = 'button';
    back.addEventListener('click', async () => {
      back.disabled = true;
      try { await post(`api/archive/${encodeURIComponent(b.id)}/restore`); say(''); } catch (x) { say(`Not restored: ${x.message}`); }
      await load();
    });
    const li = el('li'); li.dataset.id = b.id;
    li.append(el('span', 'name', b.board), el('span', 'meta', `${b.pages} page${b.pages === 1 ? '' : 's'} · archived ${when(b.archived)}`), back);
    alist.append(li);
  }
  $('archived-count').textContent = String(archived.length);
  $('archived').hidden = archived.length === 0;
  return data.boards || [];
}

$('new-board').addEventListener('submit', async (e) => {
  e.preventDefault();
  const board = $('board-name').value.trim();
  if (!NAME.test(board) || board === '.' || board === '..') { say('Use letters, digits, dots, dashes and underscores only.'); return; }
  const boards = await load();
  const known = boards.find(b => b.board === board);
  if (known) { nav.go(open(board, known.latest)); return; }
  try { nav.go(open(board, (await post(`api/boards/${encodeURIComponent(board)}/pages`)).page)); }
  catch (x) { say(`The board was not made: ${x.message}`); }
});

const loaded = load();
if (!navigator.webdriver) { announce(); watchVersion(); }    // the notice, and a reload after an update (R-143)
// ?drive=welcome: client/probe/drive-welcome.js runs against this page (tests/test_page_browser.py)
const DRIVE = new URLSearchParams(location.search).get('drive');
if (DRIVE && /^[a-z0-9-]+$/.test(DRIVE)) import(`./probe/drive-${DRIVE}.js`).then((m) => m.default({ nav, loaded, load }));
