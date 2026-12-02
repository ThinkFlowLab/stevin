// The log view: a tap on a row with the warning sign opens the central log (logs/stevin.jsonl, server/stevinlog.py)
// at the moment the page learnt of the failure, scrolled to the last error line before it; scrolling to either end loads
// more. The page's own driver's lines and the lines of the processes that serve every page; another page's are left out.
// Every text in it was redacted when it was written. One view at a time, over everything; taps on it never reach the sheet.

import { ICONS } from './icons.js';

const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

let view = null;

async function fetchLog(q) {
  const r = await fetch(`api/log?${new URLSearchParams(q)}`);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

function lineEl(l, focus) {
  const d = el('div', `ln ${l.level === 'error' ? 'err' : ''} ${l.o === focus ? 'focus' : ''}`);
  d.dataset.o = String(l.o);
  const time = (l.at || '').slice(11, 19);
  const msg = el('span', 'msg', l.msg || '');
  if (l.trace) {                        // a workspace fault's traceback (agents/faults.py), folded
    const t = el('details', 'trace');
    t.append(el('summary', null, 'traceback'), el('pre', null, l.trace));
    msg.append(t);
  }
  d.append(el('span', 'at', time), el('span', `proc ${l.proc || ''}`, l.proc || '?'), msg);
  d.title = l.at || '';
  return d;
}

/** Open the view: `at` is the server's ms of the failed note, `title` and `error` head it. */
export async function openLog({ board, page, at, title, error }) {
  close();
  const box = el('div', 'logview');
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', 'log');
  const head = el('div', 'lv-head');
  const h = el('div', 'lv-title', title || 'log');
  const x = el('button', 'lv-close');
  x.innerHTML = ICONS.close;
  x.title = 'close the log';
  x.setAttribute('aria-label', 'close the log');
  x.addEventListener('click', close);
  head.append(h, x);
  const err = el('div', 'lv-error', error || '');
  const where = el('div', 'lv-where', 'reading the log…');
  const body = el('div', 'lv-body');
  const up = el('div', 'lv-more', '');
  const down = el('div', 'lv-more', '');
  const lines = el('div', 'lv-lines');
  body.append(up, lines, down);
  box.append(head, err, where, body);
  for (const t of ['pointerdown', 'pointermove', 'pointerup', 'wheel']) box.addEventListener(t, (e) => e.stopPropagation(), { passive: true });
  document.body.append(box);
  const state = { board, page, first: null, last: null, moreUp: false, moreDown: false, busy: false };
  view = { box, onKey: (e) => { if (e.key === 'Escape') close(); } };
  window.addEventListener('keydown', view.onKey);

  const mark = () => {
    up.textContent = state.moreUp ? 'scroll up for earlier lines' : 'the start of the log';
    down.textContent = state.moreDown ? 'scroll down for later lines' : 'the end of the log, as it stood';
  };
  try {
    const d = await fetchLog({ board, page, at: String(at || Date.now()) });
    where.textContent = `${d.file || 'logs/stevin.jsonl'} · this page's driver and the services of every page · at ${new Date(at || Date.now()).toLocaleString()}`;
    for (const l of d.lines) lines.append(lineEl(l, d.focus));
    Object.assign(state, { first: d.lines.length ? d.lines[0].o : null, last: d.lines.length ? d.lines[d.lines.length - 1].o : null,
      moreUp: d.more_up, moreDown: d.more_down });
    mark();
    if (!d.lines.length) lines.append(el('div', 'ln', 'nothing in the central log for this page around that moment (it began on 2026-09-30); the driver\'s own log is logs/agents-<board>-<page>.log'));
    const f = lines.querySelector('.focus') || lines.lastElementChild;
    if (f) f.scrollIntoView({ block: 'center' });
  } catch (e) {
    where.textContent = `the log could not be read: ${e.message}`;
    return;
  }

  body.addEventListener('scroll', async () => {
    if (state.busy) return;
    if (body.scrollTop < 40 && state.moreUp && state.first != null) {
      state.busy = true;
      try {
        const d = await fetchLog({ board, page, before: String(state.first) });
        const h0 = body.scrollHeight;
        const frag = document.createDocumentFragment();
        for (const l of d.lines) frag.append(lineEl(l, null));
        lines.prepend(frag);
        body.scrollTop += body.scrollHeight - h0;          // the line under the finger stays under it
        if (d.lines.length) state.first = d.lines[0].o;
        state.moreUp = d.lines.length > 0 && d.more_up;
      } finally { state.busy = false; mark(); }
    } else if (body.scrollTop + body.clientHeight > body.scrollHeight - 40 && state.moreDown && state.last != null) {
      state.busy = true;
      try {
        const d = await fetchLog({ board, page, after: String(state.last) });
        for (const l of d.lines) lines.append(lineEl(l, null));
        if (d.lines.length) state.last = d.lines[d.lines.length - 1].o;
        state.moreDown = d.lines.length > 0 && d.more_down;
      } finally { state.busy = false; mark(); }
    }
  }, { passive: true });
}

/** The outputs a job kept to show why it ended (a Formaliser's refused attempts, each with its Lean and its
 *  errors), in the same view as the log: fetched by id from the page's log, one after the other. */
export async function openOutputs({ board, page, ids, title }) {
  close();
  const box = el('div', 'logview');
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', title || 'outputs');
  const head = el('div', 'lv-head');
  const x = el('button', 'lv-close');
  x.innerHTML = ICONS.close;
  x.title = 'close';
  x.setAttribute('aria-label', 'close');
  x.addEventListener('click', close);
  head.append(el('div', 'lv-title', title || 'what the job kept'), x);
  const body = el('div', 'lv-body');
  box.append(head, body);
  for (const t of ['pointerdown', 'pointermove', 'pointerup', 'wheel']) box.addEventListener(t, (e) => e.stopPropagation(), { passive: true });
  document.body.append(box);
  view = { box, onKey: (e) => { if (e.key === 'Escape') close(); } };
  window.addEventListener('keydown', view.onKey);
  for (const id of ids || []) {
    const pre = el('pre', 'lv-output', 'reading…');
    body.append(pre);
    try {
      const r = await fetch(`api/pages/${encodeURIComponent(board)}/${encodeURIComponent(page)}/events/${encodeURIComponent(id)}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      pre.textContent = (await r.json()).text || '';
    } catch (e) {
      pre.textContent = `${id} could not be read: ${e.message}`;
    }
  }
}

export function close() {
  if (!view) return;
  window.removeEventListener('keydown', view.onKey);
  view.box.remove();
  view = null;
}
