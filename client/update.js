// Updates while the mathematician is away (R-143; hosted/update.sh --when-idle). The server is restarted
// only after ten minutes without an action and with no job at work; an open page sees another commit in the socket's
// hello and reloads. Every page load asks /api/changes, and while a notice is not dismissed it says "Stevin has been
// updated" (to which release, with a link to its notes, when the commit running is one) with the commits since the last one dismissed: several updates while away are one notice. OK or Esc marks
// the version running now as seen, on the server, so the tablet and the computer show it once. Nothing waits on it
// (invariant 8): no backdrop, the pen still draws.
//
// A release after this installation's (R-268): /api/release, from the daily check for updates, names it with its notes
// and the command that updates, to type in a terminal; the page never updates Stevin itself, since an update stops the
// server it talks to. OK marks that release as seen, on the server, as above. Both notices stack in one corner.

import { linkOut } from './links.js';

let loaded = null;                  // the commit this page's code came with

/** The hello's commit: the first one is the page's own; another means the server was updated under it. */
export function checkVersion(commit, reload = () => location.reload()) {
  if (!commit) return false;
  if (loaded === null) { loaded = commit; return false; }
  if (commit === loaded) return false;
  reload();
  return true;
}

const ID = 'update-note';
const RELEASE_ID = 'release-note';
const STACK_ID = 'notices';
export const BOX = 'max-width:min(420px,calc(100vw - 32px));background:var(--paper,#fff);color:var(--text,#222);'
  + 'border:1px solid var(--rule,#ccc);border-radius:10px;box-shadow:0 4px 18px rgba(0,0,0,.18);padding:12px 14px;'
  + 'font:13px/1.4 system-ui,sans-serif';

/** The corner the notices stack in, made at the first. */
export function stack() {
  let s = document.getElementById(STACK_ID);
  if (!s) {
    s = el('div', undefined, 'position:fixed;right:16px;bottom:40px;z-index:1000;display:flex;flex-direction:column;'
      + 'align-items:flex-end;gap:8px');
    s.id = STACK_ID;
    document.body.append(s);
  }
  return s;
}

function el(tag, text, style) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (style) e.style.cssText = style;
  return e;
}

function close(commit) {
  const box = document.getElementById(ID);
  if (box) box.remove();
  document.removeEventListener('keydown', onKey);
  fetch('api/changes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ commit }) })
    .catch(() => {});                  // not marked: the notice comes again at the next load, nothing worse
}
let onKey = () => {};

/** The notice for `d` (GET /api/changes), or nothing when this version was already seen. Returns the element. */
export function show(d) {
  const old = document.getElementById(ID);
  if (old) old.remove();
  if (!d || !d.commit || d.seen === d.commit) return null;
  const box = el('div', undefined, BOX);
  box.id = ID;
  box.setAttribute('role', 'status');
  const rel = d.release && d.release.tag ? d.release : null;
  box.append(el('div', rel ? `Stevin has been updated to ${rel.tag}` : 'Stevin has been updated',
    'font-weight:600;font-size:14px;margin-bottom:4px'));
  if (rel && rel.url) {
    const line = el('div', undefined, 'margin:4px 0');
    const a = el('a', `What is new in ${rel.tag}`);
    a.href = rel.url; a.target = '_blank'; a.rel = 'noopener';
    line.append(a);
    box.append(line);
  }
  const subjects = d.subjects || [];
  if (subjects.length) {
    const det = el('details', undefined, 'margin:4px 0 8px');
    det.append(el('summary', `What changed (${subjects.length + (d.more || 0)} change${subjects.length + (d.more || 0) === 1 ? '' : 's'})`, 'cursor:pointer'));
    const ul = el('ul', undefined, 'margin:6px 0 0;padding-left:18px;max-height:40vh;overflow:auto');
    for (const s of subjects) ul.append(el('li', s, 'margin:2px 0'));
    if (d.more) ul.append(el('li', `and ${d.more} more`, 'margin:2px 0;opacity:.7'));
    det.append(ul);
    box.append(det);
  } else if (!rel) {
    box.append(el('div', `Now at version ${d.commit.slice(0, 7)}.`, 'margin:4px 0 8px'));
  }
  const ok = el('button', 'OK', 'font:inherit;padding:4px 14px;border-radius:6px;border:1px solid var(--rule,#ccc);background:var(--paper,#fff);color:inherit;cursor:pointer;float:right');
  ok.addEventListener('click', () => close(d.commit));
  box.append(ok);
  document.removeEventListener('keydown', onKey);
  onKey = (e) => { if (e.key === 'Escape' && document.getElementById(ID)) { close(d.commit); } };
  document.addEventListener('keydown', onKey);
  stack().append(box);
  return box;
}

function closeRelease(tag) {
  const box = document.getElementById(RELEASE_ID);
  if (box) box.remove();
  fetch('api/release', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tag }) })
    .catch(() => {});                  // not marked: the notice comes again at the next load
}

/** The notice of a later release for `d` (GET /api/release), or nothing when there is none or it was dismissed. */
export function showRelease(d) {
  const old = document.getElementById(RELEASE_ID);
  if (old) old.remove();
  if (!d || !d.tag || d.seen) return null;
  const box = el('div', undefined, BOX);
  box.id = RELEASE_ID;
  box.setAttribute('role', 'status');
  box.append(el('div', `Stevin ${d.tag} is out`, 'font-weight:600;font-size:14px;margin-bottom:4px'));
  const intro = el('div', `This installation is at ${d.own}. `, 'margin:4px 0');
  const notes = el('a', 'What is new');
  if (linkOut(notes, d.url)) intro.append(notes, '.');
  box.append(intro);
  box.append(el('div', d.wsl
    ? 'To update, open Stevin from the Start menu and type:'
    : 'To update, type in a terminal:', 'margin:6px 0 2px'));
  const cmd = `cd ${d.dir || '~/stevin'} && ./stevinctl update`;
  const code = el('code', cmd, 'display:block;user-select:all;padding:6px 8px;border-radius:6px;background:var(--rule-soft,rgba(0,0,0,.06));'
    + 'font:12px/1.4 ui-monospace,monospace;white-space:pre-wrap;word-break:break-all');
  box.append(code);
  box.append(el('div', 'It says what will change and asks first; Stevin restarts, and your pages stay.', 'margin:6px 0 8px;opacity:.8'));
  const row = el('div', undefined, 'display:flex;gap:8px;justify-content:flex-end');
  const button = 'font:inherit;padding:4px 14px;border-radius:6px;border:1px solid var(--rule,#ccc);background:var(--paper,#fff);color:inherit;cursor:pointer';
  if (navigator.clipboard) {
    const copy = el('button', 'Copy', button);
    copy.addEventListener('click', () => {
      navigator.clipboard.writeText(cmd).then(() => { copy.textContent = 'Copied'; }, () => {});
    });
    row.append(copy);
  }
  const ok = el('button', 'OK', button);
  ok.addEventListener('click', () => closeRelease(d.tag));
  row.append(ok);
  box.append(row);
  stack().append(box);
  return box;
}

/** At every page load, and every six hours while it stays open: a later release's notice. */
export async function announceRelease() {
  const ask = async () => {
    try {
      const r = await fetch('api/release');
      if (r.ok) showRelease(await r.json());
    } catch (err) { /* an older server, or none: no notice */ }
  };
  await ask();
  setInterval(ask, 6 * 3600 * 1000);
}

/** At every page load: ask what changed since the notice was last dismissed, and show it if anything did. */
export async function announce() {
  try {
    const r = await fetch('api/changes');
    if (r.ok) return show(await r.json());
  } catch (err) { /* an older server, or none: no notice */ }
  return null;
}

/** For a page without a socket (the welcome page): ask /api/idle every `ms` while visible and reload on another commit. */
export function watchVersion(ms = 60000) {
  const ask = async () => {
    if (document.hidden) return;
    try {
      const d = await (await fetch('api/idle')).json();
      checkVersion(d.commit);
    } catch (err) { /* restarting: ask again next time */ }
  };
  ask();
  setInterval(ask, ms);
  document.addEventListener('visibilitychange', ask);
}
