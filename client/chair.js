// The Chair's panel (doc/spec/5-agents/chair.md): the page's conversation with the one agent that has
// read its whole history. Hidden by default; opened from the toolbar, by the ? button, or by a pen or mouse drag from the
// grip at the edge opposite the margin. The panel takes no touch at all, so a resting palm does nothing there (R-85): it is
// fed by the keyboard (Lean's input method, client/leaninput.js) and, where the page may use the microphone, by voice (client/voice.js). The pen and the mouse tap the
// Critic choice, the rows named in a reply, its links and its folds, and the pen's drag or the wheel scrolls the thread.
// What is said and answered is the page's record (`say` and `chair` events, server/store.py), folded into `state.thread`.

import { newId } from './ink.js';
import { asidesOf } from './tutor-lesson.js';
import { mathEl } from './math.js';
import { proseEl, inlineEl } from './prose.js';

export const LEARN = '(learn from this)';
const ASK = 'Ask the Chair (Enter sends, Shift+Enter a new line; \\forall gives ∀)';
const MIN_WIDTH = 260;                 // CSS px: the narrowest the panel is dragged to; the style sheet bounds it above
const LEARN_TITLE = 'learn from this: the Chair looks back at what it had to do and proposes lessons; tap Keep on those you want';
const STUCK = 'Where am I on this page, what keeps failing, and what would get me unstuck?';   // agents/prompts.CHAIR_STUCK
const REF = /(?<![A-Za-z0-9_/])((?:p[A-Za-z0-9._-]+\/)?[acdqenfoywm][1-9][0-9]*)(?![A-Za-z0-9_])/g;
const OPEN_DRAG = 40;                  // CSS px a drag from the grip must travel inward to open the panel

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

const NOT_LINKED = '.katex, pre, a';           // where an identifier is no row link: a typeset formula, a fenced block, a link's own text
const ROW = /^(?:p[A-Za-z0-9._-]+\/)?[acdqenfoywm][1-9][0-9]*$/;       // REF, alone

/** Whether a text node may hold row links. In a code span it may only when the span's whole text is one row of the
 *  page: `c3` names the row, while the c1 of `Foo.c1` or of `c1 + d1` is part of a name or an expression. */
function linkable(n, known) {
  const p = n.parentElement;
  if (!p || p.closest(NOT_LINKED)) return false;
  const code = p.closest('code');
  return !code || (ROW.test(code.textContent) && known(code.textContent.toLowerCase()));
}

/** Rows named in a reply become links (R-102): text nodes matched against the page's identifiers, wherever the
 *  rendered prose has them (a paragraph, a list item, bold, a table's cell, a heading, a code span that is one
 *  identifier), except in a typeset formula, in a fenced block and in a link, where a row link would stand inside
 *  what is not prose. */
export function linkify(root, known, onRef) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (linkable(n, known) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const n of nodes) {
    const text = n.nodeValue;
    REF.lastIndex = 0;
    if (!REF.test(text)) continue;
    REF.lastIndex = 0;
    const frag = document.createDocumentFragment();
    let at = 0, m;
    while ((m = REF.exec(text))) {
      const ref = m[1].toLowerCase();
      if (!known(ref)) continue;
      frag.append(text.slice(at, m.index));
      const a = el('span', 'ref-link', m[1]);
      a.title = `show ${m[1]} in the margin`;
      a.addEventListener('click', (e) => { e.stopPropagation(); onRef(ref); });
      frag.append(a);
      at = m.index + m[0].length;
    }
    if (at === 0) continue;
    frag.append(text.slice(at));
    n.replaceWith(frag);
  }
}

// The kind of the last pointer anywhere on the page; the keyboard counts as a mouse.
let lastInput = 'mouse';
addEventListener('pointerdown', (e) => { lastInput = e.pointerType || 'mouse'; }, true);
addEventListener('keydown', () => { lastInput = 'mouse'; }, true);

/** The Critic's reading of a tutor reply before it was shown: agreed, or its objections with their severity. */
export function checkedBlock(c, known, onRef) {
  const objs = c.objections || [];
  const d = el('div', `small checked ${objs.length ? 'objects' : 'agrees'}`);
  const head = objs.length ? `The Critic, before you saw this${c.revised ? ' (and after one revision)' : ''}, still objects:`
    : `The Critic read this before you saw it${c.revised ? ', after one revision,' : ''} and agrees.`;
  d.append(el('div', 'who', head));
  for (const o of objs) d.append(inlineEl('div', `objection ${o.severity || ''}`, `${o.severity ? `(${o.severity}) ` : ''}${o.text}`));
  if (known) linkify(d, known, onRef);
  return d;
}

export class ChairPanel {
  /** `send(ev)` resolves on the server's ack; `known(ref)` and `onRef(ref)` link the rows; `attachInput(textarea)` puts
   *  Lean's input method on the box; `hand()` is the writing hand (the panel stands on the other side from the margin).
   *  `onThread()` is told when the page's conversation changes, which on a tutor page the margin's lesson shows. */
  constructor({ panel, grip, button, stuck, sheet }, { send, board, page, author, known, onRef, attachInput, act, penNear, onThread, openConsent }) {
    Object.assign(this, { panel, grip, button, send, board, page, author, known, onRef, act, sheet, openConsent });
    this.onThread = onThread || (() => {});
    this.aside = false;                  // on a tutor page the panel holds the conversation beside the lesson (R-284)
    this.marks = {};                     // the consent's check-marks, component -> on (client/consent.js)
    const palm = () => !!(penNear && penNear());
    this.thread = [];
    this.sent = new Map();               // say id -> performance.now() it went, for the seconds shown while the Chair reads
    panel.replaceChildren();
    const head = el('div', 'chair-head');
    const title = el('span', 'chair-title', 'The Chair');
    title.title = 'a conversation with the agent that has read this page’s whole history';
    this.stuckBtn = el('button', 'chair-stuck', '?');
    this.stuckBtn.title = STUCK;
    // learn from this (server/lessons.py): the Chair reflects and proposes lessons; a tap keeps each
    this.learnBtn = el('button', 'chair-learn', '⚡');
    this.learnBtn.title = LEARN_TITLE;
    const close = el('button', 'chair-close', '×');
    close.title = 'close the conversation';
    head.append(title, this.learnBtn, this.stuckBtn, close);
    this.list = el('div', 'chair-thread');
    this.status = el('div', 'chair-status');
    const foot = el('div', 'chair-foot');
    this.input = el('textarea', 'chair-input');
    this.input.rows = 2;
    this.input.placeholder = ASK;
    this.input.spellcheck = false;
    this.talk = el('button', 'chair-talk', '🎙');
    this.talk.title = 'tap to talk to the Chair, tap again to send (or hold the pen’s barrel button anywhere)';
    this.talk.disabled = true;           // enabled by client/voice.js where the page may use the microphone
    foot.append(this.input, this.talk);
    this.resizer = el('div', 'panel-resize');
    this.resizer.title = 'drag with the pen or the mouse to make the panel wider or narrower';
    panel.append(head, this.list, this.status, foot, this.resizer);
    this.ime = attachInput ? attachInput(this.input) : null;

    // A finger scrolls the thread and taps as the pen does; a touch while the pen is near (on or above the glass within the
    // last 0.8 s, the paper's own palm rule) is a palm and taps nothing (R-85). Nothing reaches the sheet. Touch is not
    // refused outright: a finger must be able to scroll the thread and take a proposal.
    let lastPointer = 'mouse';
    for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) {
      panel.addEventListener(t, (e) => {
        e.stopPropagation();
        if (t === 'pointerdown') lastPointer = e.pointerType;
      });
    }
    // A cancelled touchstart cancels the click too: the head's ? and × and the text box are left to the browser
    // (cancelled, neither button could be tapped on the tablet).
    panel.addEventListener('touchstart', (e) => { if (!e.target.closest('.chair-thread, button, textarea')) e.preventDefault(); }, { passive: false });
    panel.addEventListener('click', (e) => {          // a palm's tap is no tap
      if (lastPointer === 'touch' && palm()) { e.preventDefault(); e.stopPropagation(); }
    }, true);
    panel.addEventListener('wheel', (e) => e.stopPropagation(), { passive: true });
    this.penScroll();

    close.addEventListener('click', () => this.setOpen(false));
    this.stuckBtn.addEventListener('click', () => this.say(STUCK, 'button'));
    this.learnBtn.addEventListener('click', () => this.say(LEARN, 'button'));
    if (stuck) stuck.addEventListener('click', () => this.say(STUCK, 'button'));
    if (button) button.addEventListener('click', () => this.setOpen(panel.hidden));
    this.input.addEventListener('keydown', (e) => {
      if (e.isComposing) return;
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        if (this.ime) this.ime.flush();
        const text = this.input.value.trim();
        if (!text) return;
        this.input.value = '';
        if (this.askWhy) { this.giveReason(text); return; }          // the box answers "why did you stop me?" first
        // "check that with the Critic": the Critic reads the last reply, as the reply's own Critic choice asks
        const last = [...this.thread].reverse().find(e => e.type === 'chair' && (e.role || 'reply') === 'reply' && !e.error);
        this.say(text, 'keyboard', /\bcritic\b/i.test(text) && last ? last.id : null);
      } else if (e.key === 'Escape') { e.preventDefault(); this.input.blur(); }
    });
    this.grabGrip(grip, sheet);
    this.grabResize();
    setInterval(() => this.renderStatus(), 1000);
    this.setOpen(false);
  }

  get open() { return !this.panel.hidden; }

  setOpen(on) {
    this.panel.hidden = !on;
    this.grip.hidden = on;
    if (!on) return;
    this.read();
    this.render(); this.list.scrollTop = this.list.scrollHeight;
    // The text box takes the keys at once only after a mouse: after a pen or a finger the tablet's on-screen keyboard would
    // cover half the screen; a tap on the box brings it when it is wanted.
    if (lastInput === 'mouse') this.input.focus();
  }

  /** The pen's drag scrolls the thread (touch-action is off, so the browser does not), and sideways what is wider
   *  than the panel under it: a table, a displayed formula. The wheel scrolls natively. The pen on a button, a row's
   *  link, a link or a fold's summary is a tap: a captured pointer's click would go to the thread, not to them. */
  penScroll() {
    let drag = null;
    this.list.addEventListener('pointerdown', (e) => {
      if (e.pointerType !== 'pen' || e.target.closest('button, .ref-link, a, summary')) return;
      const inner = e.target.closest('.md-table, .math.display');
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY, top: this.list.scrollTop, inner, left: inner ? inner.scrollLeft : 0 };
      this.list.setPointerCapture(e.pointerId);
    });
    this.list.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      this.list.scrollTop = drag.top - (e.clientY - drag.y);
      if (drag.inner) drag.inner.scrollLeft = drag.left - (e.clientX - drag.x);
    });
    for (const t of ['pointerup', 'pointercancel']) this.list.addEventListener(t, () => { drag = null; });
  }

  /** The grip at the edge opposite the margin: a pen or mouse drag inward, or a click, opens the panel; touch does not. */
  grabGrip(grip, sheet) {
    let drag = null;
    grip.addEventListener('pointerdown', (e) => {
      e.stopPropagation();
      if (e.pointerType === 'touch') { e.preventDefault(); return; }
      drag = { id: e.pointerId, x: e.clientX, moved: 0 };
      grip.setPointerCapture(e.pointerId);
    });
    grip.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const inward = sheet && sheet.classList.contains('chair-left') ? e.clientX - drag.x : drag.x - e.clientX;
      drag.moved = Math.max(drag.moved, inward);
      if (inward >= OPEN_DRAG) { drag = null; this.setOpen(true); }
    });
    grip.addEventListener('pointerup', (e) => { if (drag && drag.moved < 4) this.setOpen(true); drag = null; e.stopPropagation(); });
  }

  /** The panel's inner edge: a pen or mouse drag sets its width, kept per browser; touch does not (R-85, R-102). */
  grabResize() {
    const key = 'stevin.panel.chair.width';
    let saved = 0;
    try { saved = Number(localStorage.getItem(key)) || 0; } catch { saved = 0; }
    if (saved >= MIN_WIDTH) this.panel.style.width = `${saved}px`;
    let drag = null;
    this.resizer.addEventListener('pointerdown', (e) => {
      e.stopPropagation();
      if (e.pointerType === 'touch') { e.preventDefault(); return; }
      drag = { id: e.pointerId, x: e.clientX, w: this.panel.getBoundingClientRect().width };
      this.resizer.setPointerCapture(e.pointerId);
    });
    this.resizer.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const inward = this.sheet && this.sheet.classList.contains('chair-left') ? e.clientX - drag.x : drag.x - e.clientX;
      this.panel.style.width = `${Math.max(MIN_WIDTH, Math.round(drag.w + inward))}px`;
    });
    for (const t of ['pointerup', 'pointercancel']) {
      this.resizer.addEventListener(t, () => {
        if (!drag) return;
        drag = null;
        try { localStorage.setItem(key, String(Math.round(this.panel.getBoundingClientRect().width))); } catch { /* a browser without storage keeps the width for the visit */ }
      });
    }
  }

  /** The notices of the workspace (R-107) this browser has shown, by id, per page: the mark on the Chair's button stays until
   *  the conversation is opened, a reload included. */
  notices() { return this.thread.filter((e) => e.role === 'notice').map((e) => e.id); }

  readKey() { return `stevin.noticesRead.${this.board}/${this.page}`; }

  readIds() { try { return JSON.parse(localStorage.getItem(this.readKey()) || '[]'); } catch (_) { return []; } }

  showUnread() {
    if (this.open) { this.read(); return; }
    const had = this.readIds();
    this.mark(this.notices().some((id) => !had.includes(id)));
  }

  mark(on) {
    if (this.button) this.button.classList.toggle('unread', on);
    if (on) this.grip.classList.add('unread');
  }

  read() {
    this.mark(false);
    this.grip.classList.remove('unread');
    const ids = this.notices();
    if (ids.length) try { localStorage.setItem(this.readKey(), JSON.stringify(ids)); } catch (_) { /* private mode: marked again at the next load */ }
  }

  /** The check-marks changed: a notice's link says when its component is on now. */
  setMarks(marks) {
    if (JSON.stringify(marks) === JSON.stringify(this.marks)) return;
    this.marks = marks || {};
    if (this.notices().length && this.open) this.render();
  }

  /** A notice: the workspace's words, and the way to the check-mark, unless a network zone's lock forbids it. */
  noticeTurn(e) {
    const item = el('div', 'turn notice');
    // a review's notice is written like a reply: its read-back has formulas, its differences a code block (R-290)
    item.append(el('div', 'who', 'A notice from the workspace'), e.reviewId ? mathEl('div', 'body', e.text || '') : el('div', 'body', e.text || ''));
    if (e.handoff) {                       // the brief for the mathematician's own coding agent; Stevin sends it nowhere
      const pre = el('pre', 'chair-handoff', e.handoff);
      const copy = el('button', 'chair-proposal', 'Copy the brief');
      copy.title = 'copies the brief, to give to your coding agent; nothing is sent anywhere';
      copy.addEventListener('click', async (ev) => {
        ev.stopPropagation();
        try { await navigator.clipboard.writeText(e.handoff); copy.textContent = '✓ Copied'; } catch { copy.textContent = 'Select the brief and copy it'; }
      });
      item.append(pre, copy);
    }
    if (e.locked || !e.component) return item;
    const on = this.marks[e.component] === true;
    const b = el('button', 'chair-proposal', on ? '✓ It is on now' : 'Show it in the settings');
    b.title = 'the settings, at its check-mark; nothing is turned on until you tick it';
    b.dataset.component = e.component;
    b.addEventListener('click', (ev) => { ev.stopPropagation(); if (this.openConsent) this.openConsent(e.component); });
    item.append(b);
    return item;
  }

  /** The items of the page's thread that are this panel's: on a tutor page those beside the lesson, whose own items
   *  stand in the margin's sections; on any other page all of them. */
  own() { return this.aside ? asidesOf(this.thread) : this.thread; }

  /** On a tutor page the panel is the conversation beside the lesson: its messages say so, and it shows only those. */
  setBeside(on) {
    if (this.aside === !!on) return;
    this.aside = !!on;
    this.learnBtn.hidden = this.aside;        // what the tutor had to do is looked back at in the lesson
    this.input.placeholder = this.aside ? 'Ask the Chair about the lesson or the page; the tutor is not interrupted (Enter sends)' : ASK;
    this.render();
  }

  /** The thread as the fold has it (on load). */
  setThread(thread) { this.thread = (thread || []).slice(); this.showUnread(); this.render(); this.onThread(); }

  /** One event from the server: another tab's `say`, or a reply. The lesson's are kept and shown in the margin. */
  add(ev) {
    if (this.thread.some(e => e.id === ev.id)) return;
    this.thread.push(ev);
    this.onThread();
    if (!this.own().some(e => e.id === ev.id)) return;
    if (ev.type === 'chair' && ev.role !== 'notice') this.lastTicker = null;
    this.render();
    if (ev.role === 'notice') { this.showUnread(); return; }
    // the Chair's own turn on a choice the mathematician must make (two offers replacing one definition)
    // opens the conversation; any other reply only marks it unread
    if (ev.type === 'chair' && ev.opens && !this.open) this.setOpen(true);
    else if (ev.type === 'chair' && !this.open) this.grip.classList.add('unread');
  }

  /** Send a message to the Chair; `critic` names a reply the Critic is to read; `extra` a spoken message's transcript and
   *  recording. */
  async say(text, source, critic = null, extra = {}) {
    if (!this.open) this.setOpen(true);
    const ev = { type: 'say', id: newId('sy'), board: this.board, page: this.page, author: this.author, t0: Date.now(), text, source,
      ...(critic ? { critic } : {}), ...(this.aside ? { aside: true } : {}), ...extra };
    await this.post(ev);
  }

  /** A message of a tutor page's lesson, from the margin's line or a syllabus tap (R-283): kept in the thread, shown
   *  there and not here. */
  async sayLesson(text, source, extra = {}) {
    await this.post({ type: 'say', id: newId('sy'), board: this.board, page: this.page, author: this.author, t0: Date.now(), text, source, ...extra });
  }

  async post(ev) {
    this.sent.set(ev.id, performance.now());
    this.thread.push({ ...ev, pending: true, ts: Date.now() });
    this.render();
    this.onThread();
    try {
      const ack = await this.send(ev);
      const mine = this.thread.find(e => e.id === ev.id);
      if (mine) { delete mine.pending; mine.seq = ack.seq; }
    } catch (err) {
      const mine = this.thread.find(e => e.id === ev.id);
      if (mine) mine.error = err.message;
    }
    this.render();
    this.onThread();
  }

  /** What is waiting: a message with no reply after it is being read; the seconds since it was sent. */
  waiting() {
    const own = this.own();
    let last = -1;
    own.forEach((e, i) => { if ((e.type === 'chair' && (e.role || 'reply') === 'reply') || e.type === 'stop') last = i; });
    const open = own.slice(last + 1).filter(e => e.type === 'say' && !e.critic && !e.stopReason);
    const critics = own.filter(e => e.type === 'say' && e.critic && !own.some(c => c.role === 'critic' && (c.sayIds || []).includes(e.id)));
    return { open, critics };
  }

  /** The live count of the turn at work (a `ticker` from the driver, never logged): tokens in, thinking and answer, money. */
  ticker(t) {
    this.lastTicker = t;
    this.showTicker(t);
  }

  showTicker(t) {
    const c = this.thinkingEl && this.thinkingEl.querySelector('.count');
    if (!c) return;
    // no "waiting for": the Chair never waits on the jobs it starts, it follows up
    this.thinkingEl.querySelector('.who').textContent = 'The Chair is thinking';
    // a task's steps, one line each, so that a long task is followed, not waited on (doc/spec/5-agents/chair.md)
    const st = this.thinkingEl.querySelector('.steps');
    st.replaceChildren(...(t.steps || []).map(line => el('div', null, line)));
    linkify(st, this.known, this.onRef);
    const k = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`);
    c.textContent = `↑ ${k(t.in || 0)} · ↓ ${k(t.thinking || 0)} thinking${t.answer ? ` · ${k(t.answer)} answer` : ''}${t.usd ? ` · $${t.usd.toFixed(3)}` : ''}`;
    c.title = 'tokens read, tokens written while thinking and in the answer, and the money so far (exact at the end of each call)';
  }

  /** The Stop button: the turn ends at once, then a question why; the reason goes to the next turn. */
  async stop(lesson = null) {
    const open = lesson || this.waiting().open;
    if (!open.length) return;
    const ev = { type: 'stop', id: newId('stop'), board: this.board, page: this.page, author: this.author, t0: Date.now(), sayIds: open.map(e => e.id),
      ...(this.aside && !lesson ? { aside: true } : {}) };
    this.thread.push(ev);
    this.onThread();
    if (lesson) { try { await this.send(ev); } catch (err) { console.warn('stop refused', err.message); } return; }
    this.lastTicker = null;
    this.askWhy = ev.id;
    this.render();
    try { await this.send(ev); } catch (err) { console.warn('stop refused', err.message); }
  }

  /** Why the mathematician stopped the last answer: quick choices, or their own words in the box. */
  whyBlock() {
    const b = el('div', 'turn why');
    b.append(el('div', 'who', 'Why did you stop me? It helps the next answer.'));
    const reasons = ['It took too long', 'You misunderstood me', 'I said it wrongly', 'Not what I need now'];
    for (const r of reasons) {
      const c = el('button', 'chair-proposal', r);
      c.addEventListener('click', (ev) => { ev.stopPropagation(); this.giveReason(r); });
      b.append(c);
    }
    const other = el('div', 'small', 'or type your own reason in the box below');
    b.append(other);
    return b;
  }

  giveReason(text) {
    const stopId = this.askWhy;
    this.askWhy = null;
    this.say(text, 'keyboard', null, { stopReason: stopId });
  }

  /** What voice is doing (client/voice.js): listening, transcribing, or why it could not. */
  voiceState(state, detail) {
    this.voice = state === 'idle' ? null : { state, detail, t0: performance.now() };
    this.talk.classList.toggle('live', state === 'listening');
    if (state !== 'idle' && !this.open) this.setOpen(true);       // a recording opens the panel
    this.renderStatus();
  }

  /** One proposal as a tap: nothing happens until it is tapped; a taken one stays, marked done. A row or ink to write
   *  is shown as it will be typed on the page, its formulas typeset and nothing read as Markdown; the Chair's own
   *  sentence is one field of Markdown (R-43). The button holds no link: a tap on it does what it says and opens
   *  nothing, so a link in its text is shown as the link's words. */
  proposal(reply, p, done) {
    if (p.kind === 'show') {               // the way to a statement to sign: not an event, never "taken"
      const b = el('button', 'chair-proposal show', `Read ${p.row}'s statement and sign it if it is what you mean`);
      b.title = 'show the row; the signature is yours';
      b.addEventListener('click', (ev) => { ev.stopPropagation(); this.onRef(p.row); });
      return b;
    }
    if (p.kind === 'lesson') return this.lessonProposal(reply, p, done);
    const label = p.kind === 'offer' ? `Review ${p.row}'s change of ${p.ref} \`${p.name}\``
      : p.kind === 'task' ? `Do it: ${p.text}`
      : p.kind === 'tutor' ? `Open a tutor page: ${p.subject}`
      : p.kind === 'research' ? `Research ${p.row} in the literature${p.question ? `: ${p.question}` : ''}`
      : p.kind === 'fetch' ? `Fetch ${p.what}`
      : p.kind === 'review' ? `Review ${p.theorem} of ${p.source}`
      : p.kind === 'forget' ? `Forget ${p.row}`
      : p.kind === 'answer' ? `Check this as my answer to ${p.row}`
      : p.kind === 'order' ? `Order the rows: ${p.rows.join(', ')}`
      : p.replaces ? `Replace ${p.replaces} by a ${p.rowKind}: ${p.text}` : `Write a ${p.rowKind} with ${p.beside}: ${p.text}`;
    const b = el('button', 'chair-proposal');
    const words = p.kind === 'fetch' || p.kind === 'review' ? el('span', null, label) : (p.kind === 'row' || p.kind === 'ink' ? mathEl : inlineEl)('span', null, label);
    for (const host of words.querySelectorAll('.md-link-host')) host.remove();
    for (const a of words.querySelectorAll('a')) a.replaceWith(...a.childNodes);
    b.append(words);
    if (p.kind === 'review') b.append(el('span', 'small', ` · ${p.path} · checked on our kernel if it is simple enough, else a brief for your coding agent`));
    // the research task's target, as plain text: a dollar sign is no formula's (agents/research.py, config/budgets.toml)
    if (p.kind === 'research') b.append(el('span', 'small', ` · its target: $${Number(p.usd ?? 2).toFixed(2)} and ${p.minutes ?? 20} minutes`));
    // the URL itself, as text: what a tap fetches is the proposal's, and the mathematician sees where it comes from (R-289)
    if (p.kind === 'fetch') {
      const u = el('span', 'small chair-fetch-url', ` · ${p.url}`);
      b.append(u);
      if (p.why) b.append(el('span', 'small', ` · ${p.why}`));
    }
    b.title = done ? 'done' : 'tap to do this; the Chair only proposes';
    if (done) { b.disabled = true; b.classList.add('done'); b.prepend('✓ '); }
    b.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      b.disabled = true;
      try { await this.act(reply, p); b.classList.add('done'); b.prepend('✓ '); }
      catch (err) { b.disabled = false; b.title = `refused: ${err.message}`; }
    });
    return b;
  }

  /** A lesson the Chair proposes: its one line, whose shortcoming and what kind, a flag when it quotes the
   *  mathematics, the body behind a tap, and Keep. Kept lessons are listed in the gear's Lessons, where they are struck. */
  lessonProposal(reply, p, done) {
    const d = el('div', 'chair-lesson');
    const head = el('div', 'chair-lesson-head');
    head.append(el('b', null, '⚡ '), inlineEl('span', null, p.summary), el('span', 'small', ` · ${p.agent} · ${p.lessonKind}`));
    if (p.mathematics) head.append(el('span', 'small lesson-maths', ' · contains mathematics from this page'));
    d.append(head);
    if (p.body) {
      const more = el('details', 'chair-lesson-body');
      more.append(el('summary', null, 'the lesson in full'), proseEl('div', null, p.body));
      d.append(more);
    }
    const b = el('button', 'chair-proposal');
    b.textContent = done ? '✓ kept' : 'Keep this lesson';
    b.title = done ? 'kept: in the gear\'s Lessons' : 'keep it: the Chair finds it again, the agent it is about is given it, and it is a report for the builders';
    if (done) { b.disabled = true; b.classList.add('done'); }
    b.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      b.disabled = true;
      try { await this.act(reply, p); b.classList.add('done'); b.textContent = '✓ kept'; }
      catch (err) { b.disabled = false; b.title = `refused: ${err.message}`; }
    });
    d.append(b);
    return d;
  }

  /** All agent work on hold (doc/spec/6-runtime/money-and-storage.md): said in the panel too; the answer is the bar
   *  under the toolbar. */
  held(report) {
    this.holdText = report && report.held ? 'on hold with all agent work · continue or cancel in the bar above the page' : null;
    this.renderStatus();
  }

  renderStatus() {
    const { open, critics } = this.waiting();
    const since = (e) => Math.max(0, Math.round((performance.now() - (this.sent.get(e.id) || performance.now())) / 1000));
    const parts = [];
    if (this.thinkingEl) {          // the bubble in the thread says it; the seconds count there
      const first = open[0];
      const s = first && this.sent.has(first.id) ? Math.round((performance.now() - this.sent.get(first.id)) / 1000)
        : first && first.ts ? Math.max(0, Math.round((Date.now() - first.ts) / 1000)) : null;
      this.thinkingEl.querySelector('.secs').textContent = s != null ? `${s} s` : '';
    }
    if (this.voice) {
      const s = Math.round((performance.now() - this.voice.t0) / 1000);
      parts.push(this.voice.state === 'listening' ? `listening · ${s} s` : this.voice.state === 'transcribing' ? 'transcribing…' : `voice: ${this.voice.detail}`);
    }
    if (open.length && !this.thinkingEl) parts.push(`the Chair is reading the page${this.sent.has(open[0].id) ? ` · ${since(open[0])} s` : ''}`);
    if (critics.length) parts.push(`the Critic is reading a reply${this.sent.has(critics[0].id) ? ` · ${since(critics[0])} s` : ''}`);
    if (this.holdText) parts.push(this.holdText);
    this.status.textContent = parts.join(' · ');
    this.status.hidden = !parts.length;
  }

  render() {
    this.list.replaceChildren();
    // a reading cancelled at a hold checked nothing: the reply offers the Critic again
    const own = this.own();
    const checked = new Set(own.filter(e => e.role === 'critic' && !e.cancelled).map(e => e.replyTo));
    const cancelledAsks = new Set(own.filter(e => e.role === 'critic' && e.cancelled).flatMap(e => e.sayIds || []));
    const asked = new Set(own.filter(e => e.type === 'say' && e.critic && !cancelledAsks.has(e.id)).map(e => e.critic));
    for (const e of own) {
      if (e.type === 'say' && e.critic) continue;          // the Critic's ask shows as the Critic's reading below the reply
      if (e.type === 'stop') { this.list.append(el('div', 'turn stopped', 'Stopped.')); continue; }
      if (e.role === 'notice') { this.list.append(this.noticeTurn(e)); continue; }
      const item = el('div', e.type === 'say' ? 'turn say' : e.role === 'critic' ? 'turn critic' : 'turn chair');
      if (e.type === 'say') {
        // a spoken message is the transcript, as the Chair reads it (no condensed sentence any more; an older
        // message keeps its condensed text in the record, and the transcript is what shows)
        const body = mathEl('div', 'body', e.source === 'voice' && e.transcript ? e.transcript : e.text);
        item.append(body);
        if (e.source === 'button' && !e.opens) item.classList.add('stuck');      // a tutor page's opening tap is not the ? button
        if (e.stopReason) { item.classList.add('reason'); body.prepend(el('span', 'small', 'Why I stopped you: ')); }
        if (e.source === 'voice') {
          const heard = el('div', 'small heard', '🎙 spoken');
          heard.title = 'what the speech model heard, word for word; the Chair reads it knowing it was spoken';
          item.append(heard);
        }
        if (e.error) item.append(el('div', 'small err', `not sent: ${e.error}`));
      } else {
        const who = e.cancelled ? (e.role === 'critic' ? 'The Critic · cancelled' : 'The Chair · cancelled')
          : e.role === 'critic' ? `The Critic · ${e.verdict}` : e.followUp ? 'The Chair · checking the outcome' : 'The Chair';
        if (e.cancelled) item.classList.add('cancelled');
        const meta = [who, e.model, e.seconds != null ? `${e.seconds} s` : null, e.cost ? `$${Number(e.cost).toFixed(3)}` : null].filter(Boolean).join(' · ');
        item.append(el('div', 'who', meta));
        // the Chair's and the Critic's words are Markdown (R-43); the mathematician's own, above, are shown as written
        const body = proseEl('div', 'body', e.text || '');
        linkify(body, this.known, this.onRef);
        item.append(body);
        // a tutor reply that states a result was read by the Critic before it was shown (R-145)
        if (e.checked) item.append(checkedBlock(e.checked, this.known, this.onRef));
        // what the Chair started at once (jobs that only read or answer), and what it proposes for a tap
        if ((e.steps || []).length) {        // a task's steps, kept with its reply
          const d = el('details', 'small steps');
          d.append(el('summary', null, `${e.steps.length} step${e.steps.length === 1 ? '' : 's'}`));
          for (const line of e.steps) d.append(el('div', null, line));
          linkify(d, this.known, this.onRef);
          item.append(d);
        }
        const later = (e.started || []).filter(j => !j.wrote && !j.waited);
        if (later.length) {
          const s = el('div', 'small started', 'Started: ' + later.map(j => (j.verb === 'ask' ? `asked ${j.row} on the page` : `${j.verb} on ${j.row}`)).join(', ')
            + ' · I will check the outcome when it is done');
          linkify(s, this.known, this.onRef);
          item.append(s);
        }
        const taken = new Set(e.taken || []);
        // a proposal to put typed ink under a row, in an older reply, is not offered: the Chair puts no text on the sheet
        for (const p of e.proposals || []) if (p.kind !== 'ink') item.append(this.proposal(e, p, taken.has(p.id)));
        if ((e.role || 'reply') === 'reply' && !e.error && !e.cancelled && !checked.has(e.id) && !asked.has(e.id)) {
          const b = el('button', 'chair-critic', 'Critic');
          b.title = 'ask the Critic to read this reply, on its own model';
          b.addEventListener('click', (ev) => { ev.stopPropagation(); b.disabled = true; this.say('Check that with the Critic.', 'keyboard', e.id); });
          item.append(b);
        }
      }
      this.list.append(item);
    }
    if (this.askWhy) this.list.append(this.whyBlock());
    // while the Chair works on a message: a bubble that moves, and the seconds, so that the mathematician sees the
    // model is thinking
    this.thinkingEl = null;
    if (this.waiting().open.length) {
      const t = el('div', 'turn chair thinking');
      t.setAttribute('aria-live', 'polite');
      t.append(el('span', 'who', 'The Chair is thinking'), el('span', 'dots'), el('span', 'count'), el('span', 'secs'), el('div', 'steps small'));
      t.querySelector('.dots').append(el('i'), el('i'), el('i'));
      const stop = el('button', 'chair-stop', 'Stop');
      stop.title = 'stop this answer; I will ask why, so that the next one does better';
      stop.addEventListener('click', (ev) => { ev.stopPropagation(); this.stop(); });
      t.append(stop);
      if (this.lastTicker) this.showTicker(this.lastTicker);
      this.list.append(t);
      this.thinkingEl = t;
    }
    this.renderStatus();
    this.list.scrollTop = this.list.scrollHeight;
  }
}
