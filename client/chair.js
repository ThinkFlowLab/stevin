// The Chair's panel (doc/spec/5-agents/chair.md): the page's conversation with the one agent that has
// read its whole history. Hidden by default; opened from the toolbar, by the ? button, or by a pen or mouse drag from the
// grip at the edge opposite the margin. The panel takes no touch at all, so a resting palm does nothing there (R-85): it is
// fed by the keyboard (Lean's input method, client/leaninput.js) and, where the page may use the microphone, by voice (client/voice.js). The pen and the mouse tap the
// Critic choice, the rows named in a reply, its links and its folds, and the pen's drag or the wheel scrolls the thread.
// What is said and answered is the page's record (`say` and `chair` events, server/store.py), folded into `state.thread`.
//
// A tutor page has two such panels (doc/spec/5-agents/tutor.md, R-269, R-270). The Tutor's is the lesson: the tutor's own
// conversation laid out as a text, under the syllabus's sections with an outline that leads back to each and to the
// step that wrote a row, a step's particulars folded under it and only the newest step's choices to tap; what the learner
// answered or chose between two steps is folded to a line once the tutor has gone on, and the intake to one. The Chair's
// stands beside it, towards the edge, and holds the page's other conversation, with the Chair as on any page.

import { newId } from './ink.js';
import { mathEl } from './math.js';
import { proseEl, inlineEl } from './prose.js';
import { lessonOf, asidesOf, lessonPlan } from './tutor-lesson.js';

export const LEARN = '(learn from this)';
const LEARN_TITLE = 'learn from this: the Chair looks back at what it had to do and proposes lessons; tap Keep on those you want';
const STUCK = 'Where am I on this page, what keeps failing, and what would get me unstuck?';   // agents/prompts.CHAIR_STUCK
const REF = /(?<![A-Za-z0-9_/])((?:p[A-Za-z0-9._-]+\/)?[acdqenfoyw][1-9][0-9]*)(?![A-Za-z0-9_])/g;
const OPEN_DRAG = 40;                  // CSS px a drag from the grip must travel inward to open the panel
const MIN_WIDTH = 260;                 // CSS px: the narrowest a panel is dragged to; the style sheet bounds it above
const AT_END = 48;                     // CSS px from a lesson's end within which its reader is following it
const ASK = 'Ask the Chair (Enter sends, Shift+Enter a new line; \\forall gives ∀)';
const ASK_BESIDE = 'Ask the Chair about the lesson or the page; the tutor is not interrupted (Enter sends)';
const ASK_TUTOR = 'Answer the tutor, or tell it: go on, slower, an example (Enter sends, Shift+Enter a new line)';
const KIND_WORDS = { definition: 'definition', claim: 'result', example: 'example', note: 'note', exercise: 'exercise' };

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

const NOT_LINKED = '.katex, pre, a';           // where an identifier is no row link: a typeset formula, a fenced block, a link's own text
const ROW = /^(?:p[A-Za-z0-9._-]+\/)?[acdqenfoyw][1-9][0-9]*$/;       // REF, alone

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

/** Words shown on a button: a link in them is its words, since a tap on the button does what the button says. */
function plain(node) {
  for (const host of node.querySelectorAll('.md-link-host')) host.remove();
  for (const a of node.querySelectorAll('a')) a.replaceWith(...a.childNodes);
  return node;
}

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
   *  `lesson`: the panel is a tutor page's lesson, laid out from `rows()`, the page's rows; it stays away until
   *  `setEnabled(true)`. `other()` shows or hides the page's other panel from this one's head, and `placed()` is told
   *  when the panel opens, closes or changes its width. */
  constructor({ panel, grip, button, stuck, sheet }, { send, board, page, author, known, onRef, attachInput, act, penNear, lesson, rows, other, placed }) {
    Object.assign(this, { panel, grip, send, board, page, author, known, onRef, act, sheet });
    const palm = () => !!(penNear && penNear());
    this.lesson = !!lesson;
    this.rows = rows || (() => []);
    this.placed = placed || (() => {});
    this.name = this.lesson ? 'The Tutor' : 'The Chair';
    this.busy = this.lesson ? 'The Tutor is writing' : 'The Chair is thinking';
    this.enabled = !this.lesson;
    this.aside = false;                  // on a tutor page the Chair's panel holds the conversation beside the lesson
    this.cache = new Map();              // a lesson's items as elements, by id: a long lesson is not typeset again at every event
    this.thread = [];
    this.sent = new Map();               // say id -> performance.now() it went, for the seconds shown while the Chair reads
    panel.replaceChildren();
    const head = el('div', 'chair-head');
    const title = el('span', 'chair-title', this.name);
    title.title = this.lesson ? 'the lesson: the tutor leads it, a section at a time' : 'a conversation with the agent that has read this page’s whole history';
    this.stuckBtn = el('button', 'chair-stuck', '?');
    this.stuckBtn.title = STUCK;
    // learn from this (server/lessons.py): the Chair reflects and proposes lessons; a tap keeps each
    this.learnBtn = el('button', 'chair-learn', '⚡');
    this.learnBtn.title = LEARN_TITLE;
    const close = el('button', 'chair-close', '×');
    close.title = this.lesson ? 'close the lesson' : 'close the conversation';
    // the page's other panel, from this one's head: the Chair beside the lesson, and the lesson from the Chair
    this.otherBtn = el('button', 'chair-other', this.lesson ? 'The Chair' : 'The Tutor');
    this.otherBtn.title = this.lesson ? 'the Chair, beside the lesson: ask about the lesson or the page without interrupting the tutor'
      : 'the lesson: show or hide the tutor’s panel';
    this.otherBtn.hidden = !this.lesson;
    this.otherBtn.addEventListener('click', () => other && other());
    head.append(title, this.learnBtn, this.stuckBtn, this.otherBtn, close);
    this.stuckBtn.hidden = this.lesson;  // where one is and what keeps failing is asked of the Chair
    this.outline = el('div', 'lesson-outline');
    this.outline.hidden = true;
    this.list = el('div', this.lesson ? 'chair-thread lesson' : 'chair-thread');
    this.fresh = el('button', 'lesson-fresh', 'New in the lesson ↓');
    this.fresh.hidden = true;
    this.fresh.addEventListener('click', () => this.toNewest());
    this.list.addEventListener('scroll', () => { if (this.atEnd()) this.fresh.hidden = true; }, { passive: true });
    this.status = el('div', 'chair-status');
    const foot = el('div', 'chair-foot');
    this.input = el('textarea', 'chair-input');
    this.input.rows = 2;
    this.input.placeholder = this.lesson ? ASK_TUTOR : ASK;
    this.input.spellcheck = false;
    this.talk = el('button', 'chair-talk', '🎙');
    this.talk.title = `tap to talk to ${this.lesson ? 'the tutor' : 'the Chair'}, tap again to send (or hold the pen’s barrel button anywhere)`;
    this.talk.disabled = true;           // enabled by client/voice.js where the page may use the microphone
    foot.append(this.input, this.talk);
    this.resizer = el('div', 'panel-resize');
    this.resizer.title = 'drag with the pen or the mouse to make the panel wider or narrower';
    panel.append(head, this.outline, this.list, this.fresh, this.status, foot, this.resizer);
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
    panel.addEventListener('touchstart', (e) => { if (!e.target.closest('.chair-thread, .lesson-outline, button, textarea')) e.preventDefault(); }, { passive: false });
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
        const last = [...this.own()].reverse().find(e => e.type === 'chair' && (e.role || 'reply') === 'reply' && !e.error);
        this.say(text, 'keyboard', /\bcritic\b/i.test(text) && last ? last.id : null);
      } else if (e.key === 'Escape') { e.preventDefault(); this.input.blur(); }
    });
    this.grabGrip(grip, sheet);
    this.grabResize();
    setInterval(() => this.renderStatus(), 1000);
    this.setOpen(false);
  }

  get open() { return !this.panel.hidden; }

  /** The items of the page's thread that are this panel's: on a tutor page the lesson's in the Tutor's and those
   *  beside it in the Chair's; on any other page all of them. */
  own() {
    return this.lesson ? lessonOf(this.thread) : this.aside ? asidesOf(this.thread) : this.thread;
  }

  /** A tutor page's lesson panel is there; on any other page it is not, nor its grip. */
  setEnabled(on) {
    if (this.enabled === !!on) return;
    this.enabled = !!on;
    if (!on) this.panel.hidden = true;
    this.grip.hidden = !on || this.open;
    this.render();
    this.placed();
  }

  /** On a tutor page the Chair's panel is the conversation beside the lesson: its messages say so, it shows only
   *  those, and its head leads to the lesson. */
  setBeside(on) {
    if (this.aside === !!on) return;
    this.aside = !!on;
    this.learnBtn.hidden = this.aside;        // what the tutor had to do is looked back at in the lesson
    this.otherBtn.hidden = !this.aside;
    this.input.placeholder = this.aside ? ASK_BESIDE : ASK;
    this.render();
  }

  setOpen(on) {
    on = !!on && this.enabled;
    const was = this.open;
    if (was && !on) this.keptTop = this.list.scrollTop;      // a hidden list forgets where it was read
    this.panel.hidden = !on;
    this.grip.hidden = on || !this.enabled;
    if (was !== on) this.placed();
    if (!on) return;
    this.render();
    if (!this.lesson) this.list.scrollTop = this.list.scrollHeight;
    else if (this.keptTop == null) this.toNewest();
    else { this.list.scrollTop = this.keptTop; this.fresh.hidden = !this.unseen; }
    this.unseen = false;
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

  /** The panel's inner edge: a pen or mouse drag sets its width, kept per browser; touch does not (R-85). */
  grabResize() {
    const key = `stevin.panel.${this.lesson ? 'tutor' : 'chair'}.width`;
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
      this.placed();
    });
    for (const t of ['pointerup', 'pointercancel']) {
      this.resizer.addEventListener(t, () => {
        if (!drag) return;
        drag = null;
        try { localStorage.setItem(key, String(Math.round(this.panel.getBoundingClientRect().width))); } catch { /* a browser without storage keeps the width for the visit */ }
      });
    }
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

  /** The thread as the fold has it (on load). */
  setThread(thread) { this.thread = (thread || []).slice(); this.render(); }

  /** One event from the server: another tab's `say`, or a reply. The page's other conversation is kept and not shown. */
  add(ev) {
    if (this.thread.some(e => e.id === ev.id)) return;
    this.thread.push(ev);
    if (!this.enabled || !this.own().some(e => e.id === ev.id)) return;
    if (ev.type === 'chair') this.lastTicker = null;
    this.render();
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
    this.sent.set(ev.id, performance.now());
    this.thread.push({ ...ev, pending: true });
    this.render();
    if (this.lesson) this.list.scrollTop = this.list.scrollHeight;      // who writes is at the lesson's end, and follows its next step
    try {
      const ack = await this.send(ev);
      const mine = this.thread.find(e => e.id === ev.id);
      if (mine) { delete mine.pending; mine.seq = ack.seq; }
    } catch (err) {
      const mine = this.thread.find(e => e.id === ev.id);
      if (mine) mine.error = err.message;
    }
    this.render();
  }

  /** What is waiting: a message with no reply after it is being read; the seconds since it was sent. */
  waiting() {
    const thread = this.own();
    let last = -1;
    thread.forEach((e, i) => { if ((e.type === 'chair' && (e.role || 'reply') === 'reply') || e.type === 'stop') last = i; });
    const open = thread.slice(last + 1).filter(e => e.type === 'say' && !e.critic && !e.stopReason);
    const critics = thread.filter(e => e.type === 'say' && e.critic && !thread.some(c => c.role === 'critic' && (c.sayIds || []).includes(e.id)));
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
    this.thinkingEl.querySelector('.who').textContent = this.busy;
    // a task's steps, one line each, so that a long task is followed, not waited on (doc/spec/5-agents/chair.md)
    const st = this.thinkingEl.querySelector('.steps');
    st.replaceChildren(...(t.steps || []).map(line => el('div', null, line)));
    linkify(st, this.known, this.onRef);
    const k = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`);
    c.textContent = `↑ ${k(t.in || 0)} · ↓ ${k(t.thinking || 0)} thinking${t.answer ? ` · ${k(t.answer)} answer` : ''}${t.usd ? ` · $${t.usd.toFixed(3)}` : ''}`;
    c.title = 'tokens read, tokens written while thinking and in the answer, and the money so far (exact at the end of each call)';
  }

  /** The Stop button: the turn ends at once, then a question why; the reason goes to the next turn. */
  async stop() {
    const open = this.waiting().open;
    if (!open.length) return;
    const ev = { type: 'stop', id: newId('stop'), board: this.board, page: this.page, author: this.author, t0: Date.now(), sayIds: open.map(e => e.id),
      ...(this.aside ? { aside: true } : {}) };
    this.thread.push(ev);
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
      : p.kind === 'task' ? (this.lesson ? p.text : `Do it: ${p.text}`)      // a lesson's choices are the tutor's own words for its next step
      : p.kind === 'tutor' ? `Open a tutor page: ${p.subject}`
      : p.kind === 'forget' ? `Forget ${p.row}`
      : p.kind === 'order' ? `Order the rows: ${p.rows.join(', ')}`
      : p.kind === 'ink' ? `Put on the page under ${p.beside}: ${p.text}`
      : p.replaces ? `Replace ${p.replaces} by a ${p.rowKind}: ${p.text}` : `Write a ${p.rowKind} with ${p.beside}: ${p.text}`;
    const b = el('button', 'chair-proposal');
    b.append(plain((p.kind === 'row' || p.kind === 'ink' ? mathEl : inlineEl)('span', null, label)));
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
    if (open.length && !this.thinkingEl) parts.push(`${this.lesson ? 'the tutor' : 'the Chair'} is reading the page${this.sent.has(open[0].id) ? ` · ${since(open[0])} s` : ''}`);
    if (critics.length) parts.push(`the Critic is reading a reply${this.sent.has(critics[0].id) ? ` · ${since(critics[0])} s` : ''}`);
    if (this.holdText) parts.push(this.holdText);
    this.status.textContent = parts.join(' · ');
    this.status.hidden = !parts.length;
  }

  /** What the Critic read of a thread: the replies it read, and those it was asked to read and was not cancelled on. */
  critics(thread) {
    // a reading cancelled at a hold checked nothing: the reply offers the Critic again
    const checked = new Set(thread.filter(e => e.role === 'critic' && !e.cancelled).map(e => e.replyTo));
    const cancelledAsks = new Set(thread.filter(e => e.role === 'critic' && e.cancelled).flatMap(e => e.sayIds || []));
    const asked = new Set(thread.filter(e => e.type === 'say' && e.critic && !cancelledAsks.has(e.id)).map(e => e.critic));
    return { checked, asked };
  }

  /** One item of the thread as an element, or null for one that shows elsewhere (the Critic's ask, as its reading under
   *  the reply). `c`: {checked, asked} from `critics`, and in a lesson `newest`, the tutor's last reply. There a reply
   *  of the tutor's is a step of the text: its words first, who wrote it and what it took folded under it, and its
   *  next-step choices only while it is the newest, where they still are the next step. */
  turnEl(e, c) {
    if (e.type === 'say' && e.critic) return null;
    if (e.type === 'stop') return el('div', 'turn stopped', 'Stopped.');
    const item = el('div', e.type === 'say' ? 'turn say' : e.role === 'critic' ? 'turn critic' : 'turn chair');
    item.dataset.id = e.id;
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
      return item;
    }
    const who = e.cancelled ? (e.role === 'critic' ? 'The Critic · cancelled' : `${this.name} · cancelled`)
      : e.role === 'critic' ? `The Critic · ${e.verdict}` : e.followUp ? `${this.name} · checking the outcome` : this.name;
    if (e.cancelled) item.classList.add('cancelled');
    const meta = [who, e.model, e.seconds != null ? `${e.seconds} s` : null, e.cost ? `$${Number(e.cost).toFixed(3)}` : null].filter(Boolean).join(' · ');
    const step = this.lesson && (e.role || 'reply') === 'reply' && !e.cancelled && !e.error;
    const about = step ? el('details', 'small about') : item;        // a step's particulars fold under it
    if (step) {
      item.classList.add('step');
      const mark = el('summary', null, '⋯');
      mark.title = 'who wrote this step and what it took';
      mark.setAttribute('aria-label', mark.title);
      about.append(mark);
    }
    about.append(el('div', 'who', meta));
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
      about.append(d);
    }
    const later = (e.started || []).filter(j => !j.wrote && !j.waited);
    if (later.length) {
      const s = el('div', 'small started', 'Started: ' + later.map(j => (j.verb === 'ask' ? `asked ${j.row} on the page` : `${j.verb} on ${j.row}`)).join(', ')
        + ' · I will check the outcome when it is done');
      linkify(s, this.known, this.onRef);
      about.append(s);
    }
    const taken = new Set(e.taken || []);
    for (const p of e.proposals || []) {
      if (step && p.kind === 'task' && e.id !== c.newest) continue;
      const b = this.proposal(e, p, taken.has(p.id));
      // the tutor leads: its next step is the first choice (R-145), and stands out from the alternatives
      if (step && p.kind === 'task' && p === (e.proposals || []).find(x => x.kind === 'task')) b.classList.add('next');
      item.append(b);
    }
    if ((e.role || 'reply') === 'reply' && !e.error && !e.cancelled && !c.checked.has(e.id) && !c.asked.has(e.id)) {
      const b = el('button', 'chair-critic', 'Critic');
      b.title = 'ask the Critic to read this reply, on its own model';
      b.addEventListener('click', (ev) => { ev.stopPropagation(); b.disabled = true; this.say('Check that with the Critic.', 'keyboard', e.id); });
      about.append(b);
    }
    if (step) item.append(about);
    return item;
  }

  /** What the learner wrote between two steps of a lesson, as one element: shown while the tutor has not gone on, and
   *  folded to a line once it has, so that the lesson reads as its text and an answer or a choice is a tap away. */
  saidEl(run, answered, live) {
    const key = `said:${run[0].id}`;
    const sig = run.map(e => [e.id, e.text, e.pending ? 1 : 0, e.error || ''].join('\u0001')).join('\u0002') + (answered ? '+' : '-');
    let hit = this.cache.get(key);
    if (!hit || hit.sig !== sig) {
      const node = el('details', 'lesson-said');
      node.dataset.says = run.map(e => e.id).join(' ');
      node.open = !answered || run.some(e => e.error);
      const mark = el('summary', null, run.length === 1 ? 'your reply' : `your ${run.length} replies`);
      mark.title = 'what you answered or chose here';
      node.append(mark, ...run.map(e => this.turnEl(e, {})));
      hit = { sig, node };
      this.cache.set(key, hit);
    }
    live.add(key);
    return hit.node;
  }

  /** After the thread's items: the question why a turn was stopped, and, while a message is worked on, a bubble that
   *  moves, with the seconds and Stop, so that the mathematician sees the model is at work. */
  tail() {
    if (this.askWhy) this.list.append(this.whyBlock());
    this.thinkingEl = null;
    if (this.waiting().open.length) {
      const t = el('div', 'turn chair thinking');
      t.setAttribute('aria-live', 'polite');
      t.append(el('span', 'who', this.busy), el('span', 'dots'), el('span', 'count'), el('span', 'secs'), el('div', 'steps small'));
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
  }

  render() {
    if (!this.enabled) return;
    if (this.lesson) { this.renderLesson(); return; }
    const thread = this.own(), c = this.critics(thread);
    this.list.replaceChildren();
    for (const e of thread) {
      const item = this.turnEl(e, c);
      if (item) this.list.append(item);
    }
    this.tail();
    this.list.scrollTop = this.list.scrollHeight;
  }

  atEnd() { return this.list.scrollHeight - this.list.scrollTop - this.list.clientHeight < AT_END; }

  /** What of a lesson's plan decides its layout: the sections, their rows and the items under each. */
  shape(plan) {
    return JSON.stringify([plan.titles, [...plan.begun], [...plan.rows].map(([n, rs]) => [n, rs.map(r => r.ref)]),
      plan.groups.map(g => [g.section, g.items.length]), plan.newest]);
  }

  /** The page's rows changed: the lesson is laid out again only when that moves something in it. */
  refresh() {
    if (!this.lesson || !this.enabled) return;
    if (this.shape(lessonPlan(this.own(), this.rows())) !== this.shown) this.render();
  }

  /** The lesson (R-269): the tutor's conversation as a text under the syllabus's sections. An item is typeset once and
   *  kept; a new step is read from its top by a reader who was at the end, and announced to one who was reading
   *  elsewhere, whose place stays. */
  renderLesson() {
    const thread = this.own();
    const plan = this.plan = lessonPlan(thread, this.rows());
    this.shown = this.shape(plan);
    const c = { ...this.critics(thread), newest: plan.newest };
    const list = this.list, following = this.atEnd(), top = list.scrollTop;
    const nodes = [], live = new Set(), met = new Set();
    // the tutor has gone on from a message once a reply of its that stands comes after it
    const went = thread.reduce((at, e, i) => (e.type === 'chair' && (e.role || 'reply') === 'reply' && !e.cancelled ? i : at), -1);
    const place = new Map(thread.map((e, i) => [e.id, i]));
    for (const g of plan.groups) {
      const part = [];
      let run = [];
      const fold = () => {
        if (run.length) part.push(this.saidEl(run, place.get(run[run.length - 1].id) < went, live));
        run = [];
      };
      for (const e of g.items) {
        if (e.type === 'say' && !e.critic) { run.push(e); continue; }
        fold();
        const sig = [e.text, e.error || '', (e.taken || []).join(','), e.id === c.newest ? 1 : 0, c.checked.has(e.id) ? 1 : 0,
          c.asked.has(e.id) ? 1 : 0, e.checked ? 1 : 0, e.cancelled ? 1 : 0].join('\u0001');
        let hit = this.cache.get(e.id);
        if (!hit || hit.sig !== sig) { hit = { sig, node: this.turnEl(e, c) }; this.cache.set(e.id, hit); }
        if (hit.node) part.push(hit.node);
        live.add(e.id);
      }
      fold();
      if (g.section) {
        const h = inlineEl('div', 'lesson-section', `${g.section}. ${plan.titles[g.section - 1]}`);
        if (met.has(g.section)) h.append(el('span', 'small', ' · again'));
        else h.dataset.section = g.section;
        met.add(g.section);
        nodes.push(h, ...part);
      } else if (plan.titles.length) {
        // the intake, once the syllabus is written, is one line over the lesson: what was asked and answered is a tap away
        let box = this.cache.get('intake');
        if (!box) {
          box = { sig: '', node: el('details', 'lesson-before') };
          box.node.append(el('summary', null, 'Before the lesson: what the tutor asked and you answered'));
          this.cache.set('intake', box);
        }
        box.node.replaceChildren(box.node.firstChild, ...part);
        live.add('intake');
        nodes.push(box.node);
      } else nodes.push(...part);
    }
    for (const id of [...this.cache.keys()]) if (!live.has(id)) this.cache.delete(id);
    list.replaceChildren(...nodes);
    this.tail();
    this.renderOutline(plan);
    const stepped = this.lastStep !== undefined && plan.newest && plan.newest !== this.lastStep;
    this.lastStep = plan.newest;
    if (!this.open) { this.unseen = this.unseen || !!stepped; return; }
    if (stepped && following) this.toNewest();
    else if (stepped) { list.scrollTop = top; this.fresh.hidden = false; }
    else list.scrollTop = following ? list.scrollHeight : top;
  }

  /** The outline over the lesson: the syllabus's sections, a tick on those begun, each leading to its place in the
   *  lesson, and the rows the tutor wrote in it, each leading to the step that wrote it. One line until it is opened. */
  renderOutline(plan) {
    const o = this.outline;
    o.hidden = !plan.titles.length;
    if (o.hidden) return;
    const sig = this.shown + (this.outlineOpen ? '+' : '-');
    if (sig === this.outlineSig) return;
    this.outlineSig = sig;
    o.replaceChildren();
    const toggle = el('button', 'lesson-outline-toggle', `${this.outlineOpen ? '▾' : '▸'} Outline · ${plan.begun.size} of ${plan.titles.length} sections begun`);
    toggle.title = 'the syllabus’s sections and the rows the tutor wrote in each: a tap leads to its place in the lesson';
    toggle.addEventListener('click', () => { this.outlineOpen = !this.outlineOpen; this.renderOutline(this.plan); });
    o.append(toggle);
    if (!this.outlineOpen) return;
    const here = new Set(plan.groups.map(g => g.section));
    plan.titles.forEach((title, i) => {
      const n = i + 1;
      const line = el('div', 'lesson-outline-section');
      const go = el('button', 'lesson-goto');
      go.append(plain(inlineEl('span', null, `${plan.begun.has(i) ? '✓ ' : ''}${n}. ${title}`)));
      go.disabled = !here.has(n);
      go.title = here.has(n) ? 'go to this section of the lesson' : 'not begun; “Teach me this” is on the syllabus row';
      go.addEventListener('click', () => this.goTo(`[data-section="${n}"]`));
      line.append(go);
      for (const r of plan.rows.get(n) || []) {
        const b = el('button', 'lesson-row', r.ref);
        b.title = `the ${KIND_WORDS[r.kind] || r.kind} ${r.ref}: go to where the tutor wrote it`;
        b.addEventListener('click', () => {
          const at = plan.at.get(r.id);
          if (!(at && this.goTo(`[data-id="${CSS.escape(at)}"]`))) this.onRef(r.ref);       // a step that was stopped has no reply: its row is in the margin
        });
        line.append(b);
      }
      o.append(line);
    });
  }

  /** Bring a place of the lesson to the top of the panel and light it for a moment; false when it is not there. */
  goTo(selector) {
    const n = this.list.querySelector(selector);
    if (!n) return false;
    this.list.scrollTop = Math.max(0, n.offsetTop - 6);
    n.classList.add('lit');
    setTimeout(() => n.classList.remove('lit'), 1600);
    return true;
  }

  /** The tutor's newest step from its top, or the end of the lesson when there is none yet. */
  toNewest() {
    const hit = this.plan && this.plan.newest && this.cache.get(this.plan.newest);
    this.list.scrollTop = hit && hit.node ? Math.max(0, hit.node.offsetTop - 6) : this.list.scrollHeight;
    this.fresh.hidden = true;
  }
}
