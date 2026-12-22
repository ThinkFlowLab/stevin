// The margin: the agents' side of the page. Claim rows carry the marks the server's
// fold computed; nothing here computes one (R-28). Tapping a row shows what stands behind the mark
// (kernel time and the Critic's breakdown, the verbatim passage, the search's state) and lights the
// strokes the claim was read from (R-9). The Formaliser's read-back is signed here with one tap
// (R-10, R-12); a question with fixed answers is a row of tap choices (R-31); a verb tapped on a claim
// is recorded as a `request` event. Nothing speaks: study mode. Each row has a bin (a `forget` event: the claim is
// gone for good, and lassoing the ink again writes it anew) and a handle to drag it up or down (an `order`
// event, shared by every tab). A lassoed region that ended without a claim stands as an "Unrecognized" row.

import { newId } from './ink.js';
import { ICONS } from './icons.js';
import { linkOut } from './links.js';
import { openLog, openOutputs } from './logview.js';
import { mathEl, passageEl } from './math.js';
import { proseEl, inlineEl } from './prose.js';
import { preambleIndicator } from './preamble.js';

/** A helper claim (R-115): a lemma of a stuck search's plan, with no words of its own. It shows what it is a
 *  helper of and its read-back, generated from its Lean; before the read-back, the Lean's header. The mathematician gives
 *  it meaning, if they wish, by a note on it. */
export function helperText(c, claims) {
  const parent = (claims || []).find(x => x.id === c.helper);
  const st = (c.record || {}).statement;
  const d = el('div', 'text helper');
  d.append(el('span', 'kind', `helper of ${parent ? parent.ref : 'a row'}`), ' ');
  if (st && st.readback) d.append(inlineEl('span', null, st.readback));
  else d.append(el('code', null, ((c.lean || '').split('\n').find(l => /^\s*theorem\s/.test(l)) || '').trim()));
  return d;
}
import { draftBlock, evidenceBlock, lookupsBlock, outdatedFold, outdatedWords, replyBlock, senseNote, shelfNote } from './reply.js';

/** A row's money in its small print: "$0.84 · 14 calls · 2 stopped · 1 failed" from the fold's `spent`, every
 *  job of the row included; '' when nothing was spent. The Chair says why, when asked (`page.costs`). */
export function spentWords(s) {
  if (!s || !(Number(s.cost) > 0)) return '';
  const n = Number(s.calls) || 0;
  return [`$${Number(s.cost).toFixed(2)}`, n ? `${n} call${n === 1 ? '' : 's'}` : null,
          s.stoppedJobs ? `${s.stoppedJobs} stopped` : null, s.failedJobs ? `${s.failedJobs} failed` : null].filter(Boolean).join(' · ');
}

const MARK_CLASS = { proved: 'p', known: 'k', open: 'o', refuted: 'r', answered: 'a' };     // answered: an exercise's
// the verbs the agents act on (server/marks.REQUEST_VERBS_WORKED): the Formaliser's, the Genius's "ideas", the Experimenter's,
// the Librarian's "literature" and "research", the Critic's "attack"
export const WORKED_VERBS = ['formalise', 'prove', 'reformalise', 'ideas', 'try harder', 'test examples', 'check my example', 'more examples', 'literature', 'research',
  'redraw', 'attack', 'answer', 'check', 'hint'];       // check, hint: an exercise's
// a verb's words on its button, where they are not the verb itself
const VERB_LABEL = { check: 'Check answer', hint: 'Hints' };
// on every row, whatever the claim's record offers: "ideas" (R-61), "literature" (the Librarian
// searches on a tap, never unasked) and "research" (the long search under a budget target, agents/research.py);
// claims written before carry their buttons in the record without them
const EVERY_ROW = ['ideas', 'literature', 'research'];
const DEFAULT_BUTTONS = ['formalise', 'prove'];
// Claims, worked examples and definitions are formalised (server/marks.FORMALISABLE_KINDS); only claims
// and examples are proved. A definition row's Lean is signed once and shared by every statement of the page (R-155).
const FORMALISABLE_KINDS = ['claim', 'example', 'definition', 'assumption'];   // an assumption's binders
const PROVABLE_KINDS = ['claim', 'example'];
const FORMAL_VERBS = ['formalise', 'prove', 'reformalise'];
export const formalisable = (claim) => FORMALISABLE_KINDS.includes(claim.kind || 'claim');
export const provable = (claim) => PROVABLE_KINDS.includes(claim.kind || 'claim');
/** A result the tutor proved in its reply (R-153): the workspace formalises and proves it, the Critic's reading of its
 *  Lean in place of a signature; the mathematician neither signs nor proves it. */
export const tutorDerived = (claim) => claim.proposedBy === 'chair' && (claim.kind || 'claim') === 'claim' && claim.label === 'derived';

// On a tutor page, the rows the tutor wrote offer the learner's verbs first (R-145): each a message to the tutor
const LEARNER_KINDS = ['definition', 'example', 'claim'];
const LEARNER_VERBS = [
  ['Explain again', (ref) => `Explain ${ref} again, differently.`],
  ['Another example', (ref) => `Another example for ${ref}, please.`],
  ['An exercise on this', (ref) => `Give me an exercise on ${ref}.`],
];

// The learning plan's choices in the syllabus row's words (server/tutor.py PLAN_PACES, PLAN_PROOFS, PLAN_EXERCISES)
const PLAN_WORDS = {
  pace: { step: 'one step at a time', section: 'a section at a time' },
  proofs: { full: 'full proofs', sketch: 'proof sketches', statement: 'statements only' },
  exercises: { each: 'an exercise after each definition', section: 'exercises after each section', asked: 'exercises when asked' },
};

/** The verbs a claim offers, from its record, without the retired ones and, for a kind that is not formalised, the formal ones. */
export function offeredVerbs(claim) {
  if (claim.kind === 'note' || claim.kind === 'syllabus') return [];   // a note steers, a syllabus is tapped by section
  if (claim.kind === 'exercise') return ['check', 'hint'];          // an exercise takes Check answer and Hints, nothing else (R-147, R-148)
  const own = claim.buttons && claim.buttons.length ? claim.buttons : (formalisable(claim) ? DEFAULT_BUTTONS : []);
  let verbs = own.filter(v => formalisable(claim) && !tutorDerived(claim) || !FORMAL_VERBS.includes(v));
  if (claim.kind === 'definition' || claim.kind === 'assumption') {   // formalised, never proved; a row from an older record offers it too
    verbs = verbs.filter(v => v !== 'prove');
    if (!verbs.includes('formalise') && !(claim.record || {}).statement) verbs = ['formalise', ...verbs];
  }
  // a row the server wrote from the literature is not looked up in the literature again
  // every drawing may be drawn again, even when its row's own buttons do not offer it
  const own2 = claim.kind === 'diagram' && !verbs.includes('redraw') ? ['redraw', ...verbs] : verbs;
  // a question nobody answered (its unasked answer cancelled at a hold, or written before the driver came): "answer"
  const unanswered = claim.kind === 'question' && !(((claim.record || {}).replies || {}).answer) ? ['answer'] : [];
  // an assumption is formalised and signed, nothing else: the agents act on no other verb there
  // (server/marks.worked)
  const every = claim.kind === 'assumption' ? [] : EVERY_ROW;
  return [...unanswered, ...own2, ...every.filter(v => !own2.includes(v) && !(['literature', 'research'].includes(v) && claim.proposedBy === 'librarian'))];
}
// A bin drawn in SVG: an emoji bin depends on the tablet's font and renders faint or not at all.
const BIN_ICON = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5h6.6L12 4M6.8 6.5v5M9.2 6.5v5" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>';

/** What a recognition read: the writing, then any drawing on its own line. One prompt returns both
 * (recog/prompts.UNIFIED), so nothing shows one half of it. */
export function reading(r) {
  return [r.text, r.description].filter(Boolean).join('\n');
}

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/** Whether a click was on a link of the rendered text (a Markdown link, a Mathlib name, a source): the link opens,
 *  and the row or fold it stands in does not also take the tap. */
const onLink = (e) => !!e.target.closest('a[href]');

/** A statement's read-back: the Formaliser's prose, which may hold paragraphs, a list and displayed formulas (R-43).
 *  Without one, `none` in its place. */
export function readbackEl(text, none = '') {
  return text ? proseEl('div', 'readback-text', text) : el('p', null, none);
}

/** One swatch per mark, drawn as in the specification's mockups; a proved mark without its breakdown is dashed (R-8),
 *  and a `known` from a preprint is dashed with "(preprint)" beside it. */
export function swatches(marks, complete = true, preprint = false) {
  const frag = document.createDocumentFragment();
  for (const m of marks || []) {
    const i = el('i', `mk ${MARK_CLASS[m] || 'o'}`);
    if (complete === false && (m === 'proved' || m === 'refuted')) { i.classList.add('incomplete'); i.title = `${m} · breakdown pending (R-8)`; }
    else if (preprint && m === 'known') { i.classList.add('preprint'); i.title = 'known · from a preprint'; }
    else if (m === 'answered') i.title = 'answered · the kernel proved the exercise from your answer, and the Critic found no gap in it';
    else i.title = m;
    frag.append(i);
    if (preprint && m === 'known') frag.append(el('span', 'preprint-tag', '(preprint)'));
  }
  return frag;
}

// The marker of a row that is not a claim: an icon for its kind in place of the open box, which stays the
// claim's, to be filled in when the kernel proves it or the literature knows it. A mark such a row has earned (a
// question or a definition known from the literature, an example proved) still shows, as its swatch after the icon.
// An assumption is `hyp`, a hypothesis in Lean's word, never the first three letters of its own name.
const KIND_ICON = { note: '📝', definition: 'def', assumption: 'hyp', question: '?', example: 'e.g', diagram: '📐', syllabus: '§', exercise: 'ex' };

/** The warning sign: the row's last job failed somewhere in its chain. It stands where the open box or the
 *  kind's icon stood; the marks the row has earned stay beside it, since it is not a mark (R-28). */
/** The warning sign on a tutor's row the Critic refused or whose proof did not close (R-153). */
export function suspectEl() {
  const s = el('span', 'suspect', '⚠');
  s.title = 'The Critic refused this statement, or its proof did not close';
  return s;
}

export function warnIcon(title) {
  const i = el('i', 'mk-warn');
  i.innerHTML = ICONS.warn;
  i.title = title || 'failed: tap “the log” in the small print';
  return i;
}

/** What failed, in one line of small print, and how the job ended where the note says: a step of the chain
 *  that failed (a search service, say) is not the job failing, so the step leads and the agent's own outcome follows.
 *  "the log" is a link, and the only part of the row that opens the log; a tap elsewhere selects the row as ever. */
export function faultPrint(f, openLog) {
  const error = String(f.error || '').slice(0, 140);
  const s = el('span', 'fault', f.text ? `⚠ ${error} · ${f.agent || 'agent'}: ${String(f.text).slice(0, 80)} · ` : `⚠ ${f.agent || 'agent'} failed · ${error} · `);
  // how to recover, or why it cannot be: a warning says one or the other
  if (f.how || f.whyNot) s.append(el('span', f.whyNot ? 'recover no' : 'recover', `${f.whyNot || f.how} · `));
  const a = el('a', 'log-link', 'the log');
  a.href = '#'; a.title = 'open the central log where this was written';
  a.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); openLog(); });
  s.append(a);
  return s;
}

/** The marker at the head of a row: the swatches for a claim, the kind's icon for the rest. */
/** A row proved or refuted under definitions the page has replaced since: its old mark hatched, with ⟳. It
 *  is `open` for the page as it now means; the old result is its evidence, and Bring up to date proves it again. */
export function outdatedSwatch(was) {
  const i = el('i', `mk was ${MARK_CLASS[was.mark] || 'o'}`);
  i.title = `${was.mark} under ${was.under.map(u => `${u.ref} (${u.why})`).join(', ')}: out of date · Bring up to date`;
  return i;
}

export function marker(claim) {
  if (claim.outdated && !(claim.record && claim.record.fault)) {
    const frag = document.createDocumentFragment();
    frag.append(outdatedSwatch(claim.outdated));
    return frag;
  }
  const fault = claim.record && claim.record.fault;
  if (fault) {
    const frag = document.createDocumentFragment();
    frag.append(warnIcon(`${fault.agent || 'agent'} failed: ${fault.error || ''}`), swatches((claim.marks || []).filter(m => m !== 'open'), claim.complete, claim.knownPreprint));
    return frag;
  }
  const icon = KIND_ICON[claim.kind];
  if (!icon) return swatches(claim.marks, claim.complete, claim.knownPreprint);
  const frag = document.createDocumentFragment();
  const i = el('i', `kd ${/\p{Extended_Pictographic}/u.test(icon) ? 'emoji' : 'text'}`, icon);
  i.title = claim.kind === 'assumption'            // assumed, not open: nothing about it is to be proved
    ? `assumption · ${((claim.record || {}).assumption || {}).signed ? 'signed' : 'not signed yet'}`
    : claim.kind + ((claim.marks || []).length ? ` · ${claim.marks.join(' + ')}` : '');
  frag.append(i, swatches((claim.marks || []).filter(m => m !== 'open'), claim.complete, claim.knownPreprint));
  return frag;
}

/** A question as tap choices (R-31). `answer(questionId, choice)` returns the send promise. The question is one field
 *  of an agent's prose; an option holds a reading of the ink, shown as written with its formulas typeset (R-43), and
 *  no link: a tap on an option answers and opens nothing. */
export function questionBlock(q, answer) {
  const d = el('div', 'question');
  d.append(el('div', 'who', `${q.author || 'agent'} asks${q.reason ? ` · ${q.reason}` : ''}`));
  d.append(inlineEl('p', null, q.text));
  const row = el('div', 'choices');
  (q.options || []).forEach((o, i) => {
    const b = mathEl('button', null, o);
    for (const a of b.querySelectorAll('a')) a.replaceWith(...a.childNodes);
    b.addEventListener('click', () => {
      for (const x of row.children) x.disabled = true;
      answer(q.id, i).catch((err) => { for (const x of row.children) x.disabled = false; console.warn('answer refused', err.message); });
    });
    row.append(b);
  });
  d.append(row);
  return d;
}

// Which kind of work a verb is, as agents/driver.lane_of has it. A claim runs one job per lane at a time, so a note in
// force on that lane is what "an agent is at work on this verb" means — not that its request has no result yet: a
// formalise that ends awaiting a signature never writes a search, and its request stays unanswered for as long as the
// signature does, and a stop offered then would stop work long finished.
const LANE_OF = { ideas: 'genius', 'try harder': 'genius', 'test examples': 'experimenter',
  'check my example': 'experimenter', 'more examples': 'experimenter', literature: 'librarian', research: 'research', redraw: 'genius', attack: 'critic',
  answer: 'genius', hint: 'genius', check: 'exercise' };                    // as server/marks.lane_of has it
const laneOf = (verb) => LANE_OF[verb] || 'formal';
const atWork = (record, verb) => ((record && record.notes) || []).some(n => n.lane === laneOf(verb));
/** The verb at work on `verb`'s lane: the newest tap on that lane with no result yet, or null for a job no tap started
 *  (a question's own answer, a signature's job). Only that verb's button is its stop; the lane's other verbs are greyed,
 *  saying when they become available (otherwise, while Formalise runs, Prove reads "stop prove" and a tap on it
 *  stops the Formalise). */
export function runningVerb(record, verb) {
  if (!atWork(record, verb)) return undefined;
  const lane = laneOf(verb);
  const mine = (record.requests || []).filter(q => laneOf(q.verb) === lane && !q.stop && !requestDone(q, record));
  return mine.length ? mine[mine.length - 1].verb : null;
}

/** Taps sent from this page, by row and verb, until the fold shows them: a tapped verb is its cancel at once. */
const sentTaps = new Map();
const CANCEL = '\u{1F6D1}';      // 🛑, the cancel of a tapped verb (written as an escape: the module is loaded with no charset)
const tapKey = (claimId, verb) => `${claimId}\u0000${verb}`;
const FRESH_MS = 30000;     // a tap not yet taken up stays its cancel this long; then the button asks again, as before

/** The id of the tap that `verb`'s cancel cancels on this row, or null when the verb is no cancel: the verb at work on its lane
 *  (R-76), or its newest tap not taken up yet, sent from here or seen in the record. */
export function cancelTarget(claim, verb) {
  if (!claim || !WORKED_VERBS.includes(verb)) return null;
  const record = claim.record || {};
  const asked = record.requests || [];
  const mine = asked.filter(q => q.verb === verb && !q.stop && !requestDone(q, record));
  const newest = mine[mine.length - 1];
  if (newest && runningVerb(record, verb) === verb) return newest.id;
  const key = tapKey(claim.id, verb);
  const sent = sentTaps.get(key);
  if (sent && (Date.now() - sent.at >= FRESH_MS || asked.some(q => q.id === sent.id && requestDone(q, record)))) sentTaps.delete(key);
  if (newest && Date.now() - (newest.t0 || 0) < FRESH_MS) return newest.id;
  const still = sentTaps.get(key);
  return still && !asked.some(q => q.id === still.id && q !== newest) ? still.id : null;
}

/** Some job is at work on the row, or a tap of it waits to be taken up: the row's Stop is shown. */
export function rowAtWork(claim) {
  return busy(claim) || offeredVerbs(claim).some(v => cancelTarget(claim, v) !== null);
}

/** Why `verb` is greyed on a row whose lane is at work with another verb, or '' when it is not. */
export function busyReason(claim, verb) {
  const record = (claim && claim.record) || {};
  const running = runningVerb(record, verb);
  if (running === undefined || running === verb) return '';
  if ((verb === 'ideas' || verb === 'try harder') && (running === null || running === 'answer') && claim.kind === 'question') return 'Ideas become available after the first answer';
  if (verb === 'answer' && running === null) return 'the first answer is being written';
  if (verb === 'prove' && ['formalise', 'reformalise', 'formalise plan'].includes(running)) return 'Prove becomes available after you sign the statement';
  if (['formalise', 'reformalise'].includes(verb) && running === 'prove') return 'available after the proof search ends, or Stop it';
  return `available when ${running || 'the work running on this row'} ends, or Stop it`;
}

/** What Prove waits for: the row's own newest statement and the adopted steps of its selected
 *  answer, each signed; '' when nothing. A row without a statement formalises first, as before. */
export function proveWaits(claim) {
  const r = claim.record || {};
  const stands = claim.signedStatementId === claim.statementId || claim.residueStatementId === claim.statementId;   // a residue's: derived, not signed
  const waits = (r.plan && r.plan.waits) || (claim.statementId && !stands ? [claim.ref || 'this row'] : []);
  return waits.length ? `waits for the signature of ${waits.join(', ')}` : '';
}

/** Some lane of the claim has a note in force: an agent is at work on it, and its mark blinks. */
export const seenOf = (claims, id) => {
  const c = (claims || []).find(k => k.id === id);
  return c ? { statementId: c.statementId || null, lanes: [...new Set(((c.record || {}).notes || []).map(n => n.lane))] } : undefined;
};
export const busy = (claim) => (((claim && claim.record) || {}).notes || []).length > 0;
const secsSince = (t) => Math.max(0, Math.round((Date.now() - t) / 1000));

/** The verb that wrote a reply: its tap's, else "answer" (a question answered unasked). */
const replyVerb = (rp, record) => ((record.requests || []).find(q => q.id === rp.requestId) || {}).verb
  || (rp.mode === 'attack' ? 'attack' : rp.mode === 'ideas' ? 'ideas' : 'answer');
const VERB_NAME = { ideas: 'Ideas', answer: 'Answer', 'try harder': 'Try harder', attack: 'Attack' };

/** Every verb whose output on the row was written with definitions changed since (server/store._outdated_since), each
 *  once, and none already running: what "Bring up to date" asks again. */
export function outdatedVerbs(claim) {
  const r = claim.record || {};
  const verbs = [];
  // a proved or refuted row keeps its statement: the mark is about its Lean, and Re-formalize does not replace it
  if ((r.stale || []).length && !(claim.marks || []).some(m => m === 'proved' || m === 'refuted')) verbs.push('reformalise');
  for (const rp of Object.values(r.replies || {})) if ((rp.outdated || []).length) verbs.push(replyVerb(rp, r));
  for (const e of r.evidence || []) {
    if (!(e.outdated || []).length) continue;
    const q = (r.requests || []).find(x => x.id === e.requestId);
    if (q) verbs.push(q.verb);
  }
  return [...new Set(verbs)].filter(v => !(r.requests || []).some(q => q.verb === v && !requestDone(q, r)));
}

/** A research task's report (agents/research.py), Markdown as its loop writes it: its headings, paragraphs and list items
 *  kept apart, each typeset (R-277); emphasis marks are dropped, links stay as text. */
export function reportEl(text) {
  const box = el('div', 'report');
  for (const block of String(text).split(/\n\s*\n/)) {
    for (const line of block.split('\n').filter(l => l.trim())) {
      const plain = line.replace(/\*\*(.+?)\*\*/g, '$1').replace(/(^|[\s(])\*([^*\s][^*]*?)\*(?=[\s.,;:)]|$)/g, '$1$2');
      const h = plain.match(/^\s*#{1,6}\s+(.*)$/);
      box.append(h ? mathEl('h6', null, h[1]) : /^\s*([-*]|\d+\.|\[\d+\])\s/.test(plain) ? mathEl('div', 'item', plain.trim().replace(/^[-*]\s+/, '• '))
        : mathEl('p', null, plain.trim()));
    }
  }
  return box;
}
/** A request the agents already acted on: a search or certificate for the claim is newer, a re-formalisation's new statement,
 *  or a `gap` (the Formaliser's word that Mathlib has nothing to state the claim with) newer than any formal tap
 *  (mirrors agents/driver.request_done). */
function requestDone(r, record) {
  if (r.ended) return true;           // its job left its `told`, whatever came of it
  if (['ideas', 'try harder', 'attack', 'answer'].includes(r.verb)) return Object.values((record && record.replies) || {}).some(rp => rp.requestId === r.id);
  if (['test examples', 'check my example', 'more examples'].includes(r.verb)) return ((record && record.evidence) || []).some(e => e.requestId === r.id);
  if (r.verb === 'literature' || r.verb === 'research') return ((record && record.literature) || []).some(l => l.requestId === r.id);
  if (r.verb === 'formalise plan' || r.verb === 'check') return ((record && record.told) || []).some(t => t.requestId === r.id);
  if (r.verb === 'hint') return ((record && record.hints) || []).some(h => h.requestId === r.id) || ((record && record.told) || []).some(t => t.requestId === r.id);
  if (r.verb === 'redraw') return ((record && record.figures) || []).some(f => f.requestId === r.id)
    || ((record && record.told) || []).some(t => t.requestId === r.id);
  const kinds = r.verb === 'reformalise' ? ['statement', 'gap'] : r.verb === 'formalise' ? ['statement', 'gap', 'search', 'certificate'] : ['search', 'certificate', 'gap'];
  for (const k of kinds) { const e = record && record[k]; if (e && (e.t0 || 0) >= (r.t0 || 0)) return true; }
  return false;
}

/** The verbs of a row. Each tap is recorded; only formalise and prove have an agent behind
 *  them. What was tapped comes from the record, so it survives every re-render.
 *
 *  A worked verb whose request is still pending is the way to stop it (R-76): the button stays live and says so, and
 *  the tap it sends is the ordinary `request` the driver turns into an undo. Disabled, it would
 *  leave the mathematician with nothing to tap while an agent works — the one moment the stop is wanted. */
// All agent work on hold (doc/spec/6-runtime/money-and-storage.md): a row at work says so beside its note.
let onHold = false;
export function setOnHold(v) { onHold = !!v; }

// The verbs whose component is off now (invariant 6, server/consent.verbs_off): verb -> the reason, said at the button.
let verbsOff = {};
export function setVerbsOff(map) { verbsOff = map || {}; }

/** A note the Chair wrote about rows: shown in their detail, never a row of the margin; old pages keep its ink. */
export const inDetail = (c) => c.kind === 'note' && c.proposedBy === 'chair' && (c.about || []).length > 0;

export function verbButtons(claim, request) {
  const row = el('div', 'verbs');
  const record = claim.record || {};
  const asked = record.requests || [];
  const whys = [];
  for (const v of offeredVerbs(claim)) {
    const mine = asked.filter(r => r.verb === v);
    const pending = WORKED_VERBS.includes(v) && mine.some(r => !requestDone(r, record));
    // Its lane has a note in force: an agent really is on it, and the button is the stop. Otherwise the button stays
    // live and asks again. It is never disabled: `pending` only means no search or certificate is newer than the tap,
    // which stays true for as long as a read-back waits for a signature, and a button that greys out for an hour is a
    // dead end wherever the mathematician looks.
    // the verb at work, or tapped and not taken up yet, is its own cancel; a job no tap started is
    // stopped by the row's Stop
    const target = cancelTarget(claim, v);
    const working = target !== null;
    // a change of a signed definition pending (doc/spec/3-statements/page-history-and-review.md): this row uses it, so
    // its formal verbs hold until the change is revised, saying why
    const held = record.held && ['prove', 'formalise', 'reformalise'].includes(v) ? `${record.held} · Revise reviews it` : '';
    const waitFor = held || (WORKED_VERBS.includes(v) ? busyReason(claim, v) : '') || (v === 'prove' ? proveWaits(claim) : '');
    const label = VERB_LABEL[v] || v;
    const b = el('button', working ? 'cancel' : null,
      working ? `${CANCEL} ${label}` : (mine.length ? `${label} ✓${mine.length > 1 ? ` ×${mine.length}` : ''}` : label));
    if (working) b.dataset.cancels = target;
    b.title = working ? `cancel ${label}: stop it and put the row back where it was`
      : mine.length ? (WORKED_VERBS.includes(v)
        ? (pending ? 'asked for · nothing is running; the small print says what it waits on · tap to ask again' : 'done · tap to run it again')
        : 'recorded · not in this cut') : '';
    if ((verbsOff[v] || waitFor) && !working) {    // nothing to stop, and nothing it may use: greyed, saying why (a stop is never greyed)
      b.disabled = true;
      b.classList.add('off');
      b.title = waitFor || verbsOff[v];
    }
    b.addEventListener('click', () => {
      const cancels = b.dataset.cancels;
      if (cancels) {              // the cancel: the tap it names is stopped, withdrawn if it waits, never started if not taken up
        b.disabled = true;
        sentTaps.delete(tapKey(claim.id, v));
        request(claim.id, v, { stop: true, cancels }).catch((err) => { b.disabled = false; console.warn('cancel refused', err.message); });
        return;
      }
      // the tap: the button stays and is its cancel at once, before the push
      const id = newId('rq');
      sentTaps.set(tapKey(claim.id, v), { id, at: Date.now() });
      b.dataset.cancels = id;
      b.textContent = `${CANCEL} ${label}`;
      b.classList.add('cancel');
      b.title = `cancel ${label}: stop it and put the row back where it was`;
      request(claim.id, v, { id }).catch((err) => {
        sentTaps.delete(tapKey(claim.id, v));
        delete b.dataset.cancels; b.textContent = label; b.classList.remove('cancel');
        console.warn('request refused', err.message);
      });
    });
    row.append(b);
    // a Prove, or a formal verb held by a pending change, that cannot be tapped says why under it: a pen shows no title
    // (doc/spec/4-proof/hidden-step-trees.md)
    if (b.disabled && !working && (v === 'prove' || held) && b.title) whys.push(`${VERB_LABEL[v] || v}: ${b.title}`);
  }
  if (whys.length) for (const w of [...new Set(whys)]) row.append(el('div', 'note waits', w));
  const notInCut = asked.filter(r => !WORKED_VERBS.includes(r.verb)).map(r => r.verb);
  if (notInCut.length) row.append(el('span', 'note', `${[...new Set(notInCut)].join(', ')}: recorded · not in this cut`));
  return row;
}

export class Margin {
  /**
   * list: the <ul> of claims; questions: the block above it for questions on lassoed ink.
   * send(ev) sends an event and resolves on the ack; strokes() is the live stroke map (id -> {bbox});
   * onReveal(strokeIds) lights the ink and brings it into view.
   */
  constructor(list, questions, { send, author, board, page, strokes, onReveal, onExpand, pendingRegions, onForget, onWithdraw, onOrder, onAdopt, onSay, onCopy }) {
    this.onCopy = onCopy || null;
    this.list = list; this.questions = questions;
    this.start = document.getElementById('start');     // how to start, while there is no row
    this.send = send; this.author = author; this.board = board; this.page = page;
    this.strokes = strokes; this.onReveal = onReveal || (() => {}); this.onExpand = onExpand || null;
    this.pendingRegions = pendingRegions || (() => []);    // lassos drawn here that the fold does not carry yet
    this.rows = []; this.claims = []; this.recognitions = [];
    this.onForget = onForget;               // a row forgotten by its bin: the page records it for undo
    this.onWithdraw = onWithdraw || (() => {});   // a row's unsigned versions withdrawn: recorded for undo
    this.onOrder = onOrder || (() => {});   // rows dragged: the order before and after, for undo
    this.onAdopt = onAdopt || (() => {});   // a step adopted: the rows the server wrote for it, for undo
    this.onSay = onSay || (() => {});       // a syllabus section tapped: a message to the Chair
    this.fold = { claims: [], recognitions: [], regions: [], order: [] };   // the last fold as sent, refiltered when ink changes
    this.selected = null;
    this.openTold = new Set();      // rows whose Told block is open; kept here because every select re-renders the list
    this.openNodes = new Set();     // tree nodes (and groups) open in a row's detail: every event re-renders it
    this.nodeFiles = new Map();     // a node's last prover file by event id, fetched once
    this.ticks = new Map();         // claimId -> the live count of its job's model call, kept across re-renders
    this.refused = new Map();       // claimId -> why the server refused its Stop, said on the button
    this.dragging = null;
    // the seconds on a row still being read tick in place; nothing re-renders for them
    setInterval(() => { for (const s of this.list.querySelectorAll('span[data-t0]')) s.textContent = `${secsSince(Number(s.dataset.t0))} s`; }, 1000);
  }

  base() { return { board: this.board, page: this.page, author: this.author, t0: Date.now() }; }
  answer(questionId, choice) { return this.send({ type: 'answer', id: newId('a'), ...this.base(), questionId, choice }); }
  request(claimId, verb, extra = {}) { return this.send({ type: 'request', id: newId('rq'), ...this.base(), claimId, verb, seen: this.seenOn(claimId), ...extra }); }

  /** What a tap saw (invariant 9): the row's statement and the lanes at work on it. The server refuses Prove on a statement
   *  since replaced, and a tap that saw no job running is never taken for a second tap on it. */
  seenOn(claimId) { return seenOf(this.claims, claimId); }

  /** A job's model call, live on its row (doc/spec/6-runtime/jobs-waits-and-failures.md): what the Chair's panel shows,
   *  for every agent. Updated in place, since a tick comes twice a second; kept a few seconds after the call's last
   *  count. */
  ticker(ev) {
    // every call at work on the row, by its key: a row's tree has dozens at once, and showing only the newest made the
    // line jump between one and two lines several times a second
    const calls = this.ticks.get(ev.claimId) || new Map();
    const key = ev.call || ev.tag || 'call';
    if (ev.gone) calls.delete(key); else calls.set(key, { ...ev, at: Date.now() });
    if (calls.size) this.ticks.set(ev.claimId, calls); else this.ticks.delete(ev.claimId);
    const li = this.list.querySelector(`li[data-id="${CSS.escape(ev.claimId)}"]`);
    let slot = li && li.querySelector('.live-slot');
    const small = li && li.querySelector(':scope > .small');
    if (!slot && small && calls.size) { slot = this.liveSlot(ev.claimId); small.after(slot); }   // a job the fold does not show yet
    const counts = slot && slot.querySelector('.live-counts');
    if (counts) counts.replaceChildren(...[this.liveEl(ev.claimId)].filter(Boolean));
    if (ev.final && !ev.gone) setTimeout(() => {
      const t = (this.ticks.get(ev.claimId) || new Map()).get(key);
      if (t && t.final && Date.now() - t.at >= 3900) this.ticker({ ...t, gone: true });
    }, 4000);
  }

  /** The row's Stop: one, first in the live slot, there for as long as any job of the row is at work, a model
   *  call running or not. It stops every job of the row (a `halt` naming it), each undone as by a second tap; what the
   *  kernel accepted stays. Other rows work on. */
  rowStop(claimId) {
    const refused = this.refused.get(claimId);
    const stop = el('button', 'stop row-stop', refused ? 'Stop refused' : 'Stop');
    stop.title = refused ? `the server refused the stop: ${refused}`
      : 'stop every job on this row and put it back where it was; what the kernel accepted stays';
    stop.addEventListener('click', (e) => {
      e.stopPropagation(); stop.disabled = true; this.refused.delete(claimId);
      for (const v of WORKED_VERBS) sentTaps.delete(tapKey(claimId, v));
      this.send({ type: 'halt', id: newId('ha'), ...this.base(), claimId, reason: "the row's Stop" })
        .catch((err) => { this.refused.set(claimId, err.message || String(err)); stop.disabled = false; stop.textContent = 'Stop refused'; stop.title = `the server refused the stop: ${err.message || err}`; });
    });
    return stop;
  }

  /** The live slot: the row's Stop in a fixed place, then the calls' counts, which come and go with the calls. */
  liveSlot(claimId) {
    const slot = el('div', 'live-slot');
    const counts = el('span', 'live-counts');
    const live = this.liveEl(claimId);
    if (live) counts.append(live);
    slot.append(this.rowStop(claimId), ' ', counts);
    return slot;
  }

  /** The counts of a row's model calls at work, or null. */
  liveEl(claimId) {
    const now = Date.now();
    const calls = [...(this.ticks.get(claimId) || new Map()).values()].filter(t => now - t.at <= 15000);
    if (!calls.length) return null;
    const k = (n) => (n = Math.round(n)) >= 999500 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);
    const sum = (f) => calls.reduce((a, t) => a + Number(t[f] || 0), 0);
    const s = Math.round(Math.max(...calls.map(t => t.seconds || 0)));
    // seconds while they tell that it moves; minutes from ten, hours from sixty (the line has two lines at most)
    const time = s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor(s / 60) % 60} min` : s >= 600 ? `${Math.floor(s / 60)} min`
      : s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
    const t = calls.reduce((a, b) => (b.at > a.at ? b : a));
    const who = calls.length === 1 ? t.agent : `${calls.filter(x => !x.final).length || calls.length} calls`;
    // what matters first, so that a line cut at two lines loses the counts only (the tooltip has every call's)
    // a call asked a second time says why, first: it is what the wait is for
    const notes = [...new Set(calls.filter(x => x.note && !x.final).map(x => x.note))];
    const span = el('span', 'live', `${notes.length ? `${notes.join('; ')} · ` : ''}${who} · ${time} · $${sum('usd').toFixed(2)} · ${k(sum('thinking'))} thought, ${k(sum('answer'))} written · ${k(sum('rate'))}/s`);
    const line = el('span', 'live-line');
    span.title = calls.map(x => `${x.agent} · ${x.tag || ''}: ${x.in || 0} in, ${x.thinking || 0} thinking, ${x.answer || 0} answer${x.final ? ' (done)' : ''}`).join('\n');
    line.append(span);
    return line;
  }
  /** Withdraw: the row's statements since its signed one taken back, as a second tap during the job would
   *  have; the server lists them. `undoes` names a withdraw to take back instead (ctrl+z). */
  withdraw(claimId, undoes = null) {
    const id = newId('wd');
    return this.send({ type: 'withdraw', id, ...this.base(), claimId, ...(undoes ? { undoes } : {}) })
      .then((ack) => { if (!undoes) this.onWithdraw(claimId, id); return ack; });
  }

  /** The Withdraw button, on a row whose newest statement is not the signed one. */
  withdrawButton(c, d, what, everSigned) {
    const b = el('button', null, 'Withdraw');
    b.title = everSigned ? `take back this ${what} and every unsigned one since the signed version, which stands again (ctrl+z brings them back)`
      : `take back this ${what}; the one before stands again, or none (ctrl+z brings it back)`;
    b.addEventListener('click', () => {
      b.disabled = true;
      this.withdraw(c.id).catch((err) => { b.disabled = false; d.append(el('div', 'ind no', `✗ ${err.message}`)); });
    });
    return b;
  }

  /** Set an assumption aside on one claim, or take that back (server/assumptions.py): its next statement is put
   *  under the others only. */
  scope(claimId, assumptionId, out) { return this.send({ type: 'scope', id: newId('sc'), ...this.base(), claimId, assumptionId, out }); }
  sign(claimId, statementId, prove = false) { return this.send({ type: 'signature', id: newId('sg'), ...this.base(), claimId, statementId, signer: this.author, ...(prove ? { prove: true } : {}) }); }
  /** The tree of hidden steps under a row: every plan as a file tree, each node a title of about
   *  five words, never Lean, its state, seconds and cost; a tap shows its Lean and the prover's last file. Nodes are not
   *  promoted to rows: a title is not enough to decide that. */
  treeBlock(c, r) {
    const t = r.tree;
    const d = el('div', 'tree small');
    const answers = r.answers || [];
    const on = answers.findIndex(a => a.id === t.replyId);
    const sel = answers.findIndex(a => a.id === r.selected);
    // the steps of an answer the tree no longer follows are shown, marked, and counted nowhere
    const mine = t.nodes.filter(n => n.followed !== false);
    const faults = mine.filter(n => n.fault && n.state === 'open').length;
    // a leaf in a residue names the row it went to, and the tree's head says where what is left went
    const resRef = (n) => { const x = this.claims.find(y => y.id === (n.residue || {}).claimId); return x ? x.ref : null; };
    const inRes = t.nodes.filter(n => n.state === 'residue');
    const resRefs = [...new Set(inRes.map(resRef).filter(Boolean))];
    const behind = t.nodes.length - mine.length;
    d.append(el('h4', null, `${faults ? `⚠ ${faults} failed · ` : ''}Hidden steps · ${mine.length} node${mine.length === 1 ? '' : 's'}${t.running ? ' · running' : ''}`
      + (behind ? ` · ${behind} of an earlier answer, not followed` : '')
      + (!t.running && resRefs.length ? ` · open: ${inRes.length} step${inRes.length === 1 ? '' : 's'}, now row ${resRefs.join(', ')}` : '')
      + (on >= 0 && sel >= 0 && on !== sel ? ` · tree on answer ${on + 1}; answer ${sel + 1} selected` : '')));
    // the planner's toolkit for a cheaper prover: its theorems and tactic macros, compiled above every file
    if (t.toolkit && (t.toolkit.entries || []).length) {
      const tk = t.toolkit;
      d.append(el('div', 'small toolkit', `Toolkit · ${tk.entries.length} entr${tk.entries.length === 1 ? 'y' : 'ies'}: `
        + tk.entries.map(e => `${e.name}${e.use ? ` (${e.use})` : ''}`).join(' · ')
        + ((tk.dropped || []).length ? ` · ${tk.dropped.length} dropped` : '')));
    }
    const kids = (id) => t.nodes.filter(n => (n.parentNode || null) === id);
    const words = (n) => (n.followed === false ? 'not followed · of an earlier answer · ' : '') + (({
      stated: 'stated', attacking: 'attacked by the Critic', restating: 'refuted once · stated again', planning: 'planning',
      searching: `searching, turn ${n.turn || 0} of ${n.maxTurns || 10}`, closed: 'compiles', planned: `planned${n.uses && n.why ? ` · ${n.why}` : ''}`,
      open: `open${n.why ? ` · ${n.why}` : ''}`, false: `refuted, dead${n.counterexample ? ` · ${n.counterexample}` : ''}`,
      dead: `dead${n.why ? ` · ${n.why}` : ''}`, superseded: `superseded${n.why ? ` · ${n.why}` : ''}`,
      unused: 'not needed · the row\'s proof does not use it',
      stopped: `stopped${n.why ? ` · ${n.why}` : ''}`,
      residue: `in the residue${resRef(n) ? `, row ${resRef(n)}` : ''}`,
    })[n.state] || n.state);
    // folded by default, a node's lemmas drawn only while it is open (a tree may have 1 728 leaves); what is open is kept
    // across the re-render every event makes
    const fold = (key, head, body) => this.foldEl(key, head, body);
    const statement = (n, b) => {
      // the read-back first, generated from the Lean as the node was stated, then the Lean
      b.append(n.readback ? proseEl('div', 'readback', n.readback)
        : el('div', 'small', n.lean ? 'no read-back: stated before 2026-10-23, or still being read back' : ''));
      b.append(el('pre', 'lean', n.lean || '(not stated)'));
      // the capable model's cheat sheet for a cheaper prover
      if (n.sheet) b.append(el('pre', 'small sheet', n.sheet));
      if (n.drift) b.append(el('div', 'small', `against the page's assumptions it ${n.drift}`));
      if (n.fault && n.state === 'open') {
        b.append(el('div', 'ind no', `⚠ failed at ${n.fault.at || '?'}: ${n.fault.text || ''}`));
        if (n.fault.how || n.fault.whyNot) b.append(el('div', n.fault.whyNot ? 'small recover no' : 'small recover', n.fault.whyNot || n.fault.how));
      }
      if (n.told) b.append(el('div', 'small', `its own job: ${n.told.calls ?? '?'} calls · $${Number(n.told.cost || 0).toFixed(3)} · ${Math.round(n.told.seconds || 0)} s`));
      if (n.file) {
        b.append(fold(`${c.id}#${n.node}#file`, [el('span', 'small', 'the prover\'s last file')], (fb) => {
          if (this.nodeFiles.has(n.file)) { fb.append(el('pre', 'lean', this.nodeFiles.get(n.file))); return; }
          fb.append(el('div', 'small', 'fetching…'));
          this.fetchEvent(n.file).then((f) => { this.nodeFiles.set(n.file, f.text || ''); this.render(); })
            .catch(() => { this.nodeFiles.set(n.file, '(the last file could not be fetched)'); this.render(); });
        }));
      }
    };
    const line = (n) => {
      const below = kids(n.node);
      const head = [];
      if (n.fault && n.state === 'open') {        // a failure left it undone: the row's warning sign, on the node
        const w = el('span', 'warn', '⚠ ');
        w.title = `failed at ${n.fault.at || '?'}: ${n.fault.text || ''} · ${n.fault.whyNot || n.fault.how || 'the central log has it'}`;
        head.push(w);
      }
      // an adopted step that says the same, compared both ways by the kernel
      const same = n.sameRef ? el('span', 'same', ` · ${n.sameAs && n.gives ? '=' : n.sameAs ? 'follows from' : 'gives'} ${n.sameRef}`) : null;
      if (same) same.title = n.sameAs && n.gives ? `says what ${n.sameRef} says: ready when ${n.sameRef} is proved, and its proof goes to ${n.sameRef} when it compiles first`
        : n.sameAs ? `follows from ${n.sameRef}: ready when ${n.sameRef} is proved` : `its proof goes to ${n.sameRef} when it compiles`;
      head.push(inlineEl('span', 'title', n.title || n.theorem), ...(same ? [same] : []), ' ', el('span', `state ${n.state}`, `· ${words(n)}`),
        el('span', 'cost', `${below.length ? ` · ${below.length} lemma${below.length === 1 ? '' : 's'}, ${below.filter(k => k.state === 'closed').length} compile` : ''}`
          + `${n.seconds != null ? ` · ${Math.round(n.seconds)} s` : ''}${n.cost != null ? ` · $${Number(n.cost).toFixed(3)}` : ''}`));
      return fold(`${c.id}#${n.node}`, head, (b) => {
        statement(n, b);
        for (const k of below) b.append(line(k));
      });
    };
    const top = kids(null);
    const num = (n) => parseInt(String(n.item || '').slice(1), 10) || 0;
    for (const n of top.filter(x => x.origin !== 'planner').sort((a, b) => num(a) - num(b))) d.append(line(n));
    // the row's own planner's lemmas (its search stopped): children of the row, not of a step
    const own = top.filter(x => x.origin === 'planner');
    if (own.length) {
      d.append(fold(`${c.id}#own-plan`, [el('span', 'title', `${c.ref || 'the row'}'s own plan`),
        el('span', 'state', ` · its search stopped; its planner's ${own.length} lemma${own.length === 1 ? '' : 's'}, ${own.filter(k => k.state === 'closed').length} compile`)],
        (b) => { for (const n of own) b.append(line(n)); }));
    }
    return d;
  }

  /** The answer the row's plan is: a `select` event; the newest is selected until another is. */
  selectAnswer(claimId, replyId) { return this.send({ type: 'select', id: newId('se'), ...this.base(), claimId, replyId }); }

  /** The drop-down of a row's answers: mode, time and short answer, the selected one first in mind. */
  answerChoice(c, answers, chosen) {
    const box = el('div', 'answer-choice small');
    box.append('Answer ');
    const sel = el('select');
    answers.forEach((a, i) => {
      const when = a.t0 ? new Date(a.t0).toTimeString().slice(0, 5) : '';
      const o = el('option', null, `${i + 1} · ${a.mode === 'ideas' ? 'Ideas' : a.stage === 'quick' ? 'Quick answer' : 'Answer'}${when ? ` · ${when}` : ''} · ${(a.short || '').replace(/\s+/g, ' ').slice(0, 70)}`);
      o.value = a.id;
      if (a.id === chosen.id) o.selected = true;
      sel.append(o);
    });
    sel.addEventListener('change', () => { sel.disabled = true; this.selectAnswer(c.id, sel.value).catch(() => { sel.disabled = false; }); });
    box.append(sel, ` of ${answers.length} · the selected one is the plan Prove uses`);
    // a note on a step of another answer stays with that answer, and says so
    answers.forEach((a, i) => {
      if (a.id === chosen.id) return;
      for (const [k, st] of (a.steps || []).entries()) for (const n of st.notes || []) {
        box.append(el('div', 'small', `${n.ref} on ${c.ref}.${k + 1} of answer ${i + 1}, not followed under answer ${answers.indexOf(chosen) + 1}`));
      }
    });
    return box;
  }
  /** Why the workspace asked for this answer, not a tap: a tree too big for a residue, and its open steps. */
  askedBlock(c, asked) {
    const m = /^the residue would be too big \((\d+) open leaves/.exec(asked.why || '');
    const head = m ? `asked because ${c.ref || 'the row'}'s tree ended with ${m[1]} steps open, too many for one residue`
      : `asked by the workspace: ${asked.why}`;
    const box = el('div', 'asked small');
    if (!(asked.failed || []).length) { box.append(head); return box; }
    const key = `${c.id}#asked`;
    box.append(this.foldEl(key, [el('span', null, head)], (b) => {
      b.append(el('div', null, 'the steps left open, which the Genius was told:'));
      const ul = el('ul');
      for (const f of asked.failed) ul.append(inlineEl('li', null, f));
      b.append(ul);
    }));
    return box;
  }
  /** A folded block whose open state is kept across re-renders, as the tree's nodes are. */
  foldEl(key, head, body) {
    const box = el('div', 'fold');
    const open = this.openNodes.has(key);
    const h = el('div', 'fold-head');
    h.style.cursor = 'pointer';
    h.append(el('span', 'tw', open ? '▾ ' : '▸ '), ...head);
    h.addEventListener('click', (e) => { if (onLink(e)) return; if (open) this.openNodes.delete(key); else this.openNodes.add(key); this.render(); });
    box.append(h);
    if (open) { const b = el('div', 'fold-body'); b.style.marginLeft = '14px'; body(b); box.append(b); }
    return box;
  }
  /** The rows of the plan an answer on `c` makes (agents/driver.plan_of): its claim steps in order, then `c` itself if a claim. */
  planRows(c, reply) {
    const num = (x) => { const m = /^s(\d+)$/.exec(x.item || ''); return m ? Number(m[1]) : 1e6; };
    const steps = this.claims.filter(x => x.replyId === reply.id && (x.kind || 'claim') === 'claim').sort((a, b) => num(a) - num(b));
    return provable(c) ? [...steps, c] : steps;
  }
  forget(row) {
    const ev = { type: 'forget', id: newId('f'), ...this.base(), ...(row.region ? { lassoId: row.region.lassoId } : { claimId: row.claim.id }) };
    return this.send(ev).then((ack) => { if (!row.region && this.onForget) this.onForget(row.claim.id); return ack; });
  }
  /** Undo of a forgotten row: it comes back with every record behind it. */
  unforget(claimId) { return this.send({ type: 'unforget', id: newId('uf'), ...this.base(), claimId }); }
  sendOrder(keys) { return this.send({ type: 'order', id: newId('o'), ...this.base(), rows: keys }); }
  adopt(claimId, replyId, item) {
    return this.send({ type: 'adopt', id: newId('ad'), ...this.base(), claimId, replyId, item })
      .then((ack) => { if (ack && (ack.claimIds || []).length) this.onAdopt(ack.claimIds); return ack; });
  }
  /** Undo of an adopt: the rows it wrote are forgotten; redo brings them back with `unforget`. */
  forgetIds(ids) { return Promise.all(ids.map(claimId => this.send({ type: 'forget', id: newId('f'), ...this.base(), claimId }))); }
  async fetchEvent(id) { return (await fetch(`api/pages/${encodeURIComponent(this.board)}/${encodeURIComponent(this.page)}/events/${encodeURIComponent(id)}`)).json(); }

  /** Page-space top of a claim's surviving ink; Infinity when none of it is on the page any more. */
  top(claim) {
    let y = Infinity;
    const strokes = this.strokes();
    for (const id of claim.strokeIds || []) { const rec = strokes.get(id); if (rec && rec.bbox.y0 < y) y = rec.bbox.y0; }
    return y;
  }

  /** New fold from the server. Rows the mathematician ordered come first, in that order; the rest follow the ink
   *  from top to bottom, and rows without ink after them in the order they were written. A placeholder row stands for a region that ended without a claim;
   *  a pending row, from the moment the lasso is drawn, for a region whose claims are still on their way. */
  update({ claims, recognitions, regions, order, page }) {
    if (page !== undefined) this.tutoring = (page || {}).kind === 'tutor';
    this.fold = { claims: claims || [], recognitions: recognitions || [], regions: regions || [], order: order || [] };
    const rows = [];
    // a Chair's note on rows lives in their detail, not in the margin (doc/spec/4-proof/hidden-step-trees.md)
    this.detailNotes = this.fold.claims.filter(inDetail);
    for (const c of this.fold.claims) {
      if (inDetail(c)) continue;
      // a row whose ink is all erased goes; a row that never had ink (the Chair's, a program's) follows the inked rows
      const y = this.top(c);
      if (isFinite(y) || !(c.strokeIds || []).length) rows.push({ key: c.id, claim: c, y });
    }
    const folded = new Set(this.fold.regions.map(g => g.lassoId));
    for (const g of [...this.fold.regions, ...this.pendingRegions().filter(g => !folded.has(g.lassoId))]) {
      const y = Math.min(...g.polygon.map(p => p[1]));
      if (g.placeholder) rows.push({ key: `region:${g.lassoId}`, placeholder: true, region: g, y });
      else if (!(g.claimIds || []).length) rows.push({ key: `region:${g.lassoId}`, pending: true, region: g, y });
    }
    const rank = new Map(this.fold.order.map((k, i) => [k, i]));
    // on a tie in the ink, a definition the statement stage proposed with a claim comes before that claim: a reader
    // meets the definition first (it carries the claim's ink, and below the claim it goes unseen)
    const first = (a, b) => (a.claim && a.claim.proposedWith === b.key ? -1 : b.claim && b.claim.proposedWith === a.key ? 1 : 0);
    rows.sort((a, b) => {
      const ra = rank.has(a.key) ? rank.get(a.key) : Infinity, rb = rank.has(b.key) ? rank.get(b.key) : Infinity;
      return ra !== rb ? ra - rb : a.y !== b.y ? a.y - b.y : first(a, b);
    });
    this.rows = rows;
    this.claims = rows.filter(r => r.claim).map(r => r.claim);
    this.recognitions = this.fold.recognitions;
    if (this.selected && !rows.some(r => r.key === this.selected)) this.selected = null;
    if (!this.dragging) this.render();
  }

  /** Ink changed locally (erase, restore): rows follow their strokes without waiting for the next fold. */
  refresh() { this.update(this.fold); }

  select(key) {
    if (this.selected === key) return;
    if (this.onExpand) this.onExpand();          // a collapsed margin opens, so the row is there to be seen
    this.selected = key;
    this.render();
    const row = this.rows.find(r => r.key === key);
    if (row) this.onReveal(row);
  }

  /** A region tapped on the page: its first row at the top of the margin, and every row of the region flickering. */
  reveal(claimIds) {
    const items = [...this.list.children].filter(li => (claimIds || []).includes(li.dataset.id));
    if (!items.length) return;
    if (this.onExpand) this.onExpand();
    items[0].scrollIntoView({ block: 'start', behavior: 'smooth' });   // the region's first row at the top
    for (const li of items) {
      li.classList.remove('flicker');
      void li.offsetWidth;                       // restart the animation
      li.classList.add('flicker');
    }
  }

  render() {
    this.questions.replaceChildren();
    for (const r of this.recognitions) {
      if (!r.openQuestion) continue;
      const block = questionBlock(r.openQuestion, (qid, i) => this.answer(qid, i));
      const small = el('div', 'small', `on the lassoed ink (${(r.strokeIds || []).length} strokes) · read as: `);
      small.append(mathEl('span', null, reading(r)));
      block.prepend(small);
      block.addEventListener('click', (e) => { if (!e.target.closest('button') && !onLink(e)) this.onReveal({ recognition: r }); });
      this.questions.append(block);
    }
    this.list.replaceChildren();
    for (const row of this.rows) this.list.append(row.placeholder ? this.placeholderRow(row) : row.pending ? this.pendingRow(row) : this.row(row));
    if (this.start) this.start.hidden = this.rows.length > 0 || this.questions.children.length > 0;
  }

  /** The bin and the drag handle every row carries: the handle along the row's start edge, the bin at its end, a row's
   *  width apart. Side by side, a drag begun a few pixels off lands on the bin and forgets the row. */
  tools(row) {
    const box = el('span', 'row-tools bin-box');
    const bin = el('button', 'bin');
    bin.innerHTML = BIN_ICON;
    bin.title = row.region ? 'remove this region' : 'forget this claim (lasso the ink again to have it read anew)';
    bin.addEventListener('click', (e) => {
      e.stopPropagation();
      bin.disabled = true;
      this.forget(row).catch((err) => { bin.disabled = false; console.warn('forget refused', err.message); });
    });
    const handle = el('span', 'row-tools handle', '⠿');
    handle.title = 'drag to move this row up or down';
    handle.addEventListener('click', (e) => e.stopPropagation());
    handle.addEventListener('pointerdown', (e) => this.startDrag(e, row));
    box.append(bin);
    return [handle, box];
  }

  row(row) {
    const c = row.claim;
    const li = el('li', busy(c) ? 'claim working' : 'claim');
    li.dataset.id = c.id;
    li.dataset.key = row.key;
    const marks = el('span', 'marks'); marks.append(marker(c));
    const text = c.helper && !c.prose ? helperText(c, this.claims) : inlineEl('div', 'text', c.prose);
    // cut to two lines, a row is running text: its line breaks are spaces until it is selected
    if (row.key !== this.selected) for (const br of text.querySelectorAll('br')) br.replaceWith(' ');
    if (c.ref) text.prepend(el('span', 'ref', c.ref), ' ');          // c3, d1, q2: the fold's identifier, how rows are referred to
    if (c.kind && c.kind !== 'claim') text.append(' ', el('span', 'kind', c.kind));
    const fault = c.record && c.record.fault;
    const small = el('div', 'small', `${(c.marks || []).join(' + ')} · ${c.smallPrint || ''}`);
    if (c.suspect) small.append(' ', suspectEl());
    if (onHold && busy(c)) small.append(el('span', 'held', ' · on hold'));
    const cost = spentWords(c.record && c.record.spent);      // what the row has cost, stopped jobs included
    if (cost) small.append(el('span', 'spent', ` · ${cost}`));
    // while its Prove runs, the selected plan's forecast beside what it has cost (doc/spec/4-proof/forecast.md)
    const rec = c.record || {};
    const sel = (rec.answers || []).find((a) => a.id === rec.selected);
    const fc = sel && sel.forecast;
    if (fc && fc.line && busy(c) && fc.stage !== 'plan' && fc.stage !== 'end') {
      const f = el('span', `forecast${fc.sign ? ` ${fc.sign}` : ''}`, ` · Prove: ${fc.line.split(' · ')[0].split(':')[0]}`);
      f.title = fc.line;
      small.append(f);
    }
    if (fault) {
      li.classList.add('failed');
      // the log opens where the failure was written, not where the job ended
      small.prepend(faultPrint(fault, () => this.showLog(fault.errorTs || fault.ts, `${c.ref || 'row'} · ${fault.agent || 'agent'}`, fault.error)), el('br'));
    }
    // the live count on a line of its own, one line high, there for as long as the row is at work: what it says changes
    // several times a second, and nothing below it may move
    const live = this.liveEl(c.id);
    const atWorkHere = rowAtWork(c) || !!live;
    const slot = atWorkHere ? this.liveSlot(c.id) : null;
    const kept = (c.evidence && c.evidence.outputs) || [];
    if (kept.length) {                  // why the job ended, shown: each refused attempt with its Lean and errors
      const a = el('a', 'log-link', kept.length === 1 ? 'the attempt' : `the ${kept.length} attempts`);
      a.href = '#'; a.title = 'open what the job tried, and why each was refused';
      a.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); this.showOutputs(kept, `${c.ref || 'row'} · what the job tried`); });
      small.append(' · ', a);
    }
    // a statement written with a definition since forgotten or replaced: not a mark; Re-formalize reads anew
    // and what else an agent wrote with definitions changed since: one tap asks every such verb again
    const stale = (c.record && c.record.stale) || [];
    if (stale.length) {
      const tried = c.record.staleTried ? ` · the last Re-formalize ended: ${c.record.staleTried}` : '';
      small.prepend(el('span', 'stale-def', `⟳ statement ${outdatedWords(stale)} · Re-formalize reads the page as it is${tried}`), el('br'));
    }
    const redo = outdatedVerbs(c);
    if (redo.length) {
      const up = el('button', 'up-to-date', 'Bring up to date');
      up.title = `ask again: ${redo.join(', ')}`;
      up.addEventListener('click', async (e) => {
        e.stopPropagation(); up.disabled = true;
        for (const v of redo) await this.request(c.id, v).catch((err) => console.warn('request refused', err.message));
      });
      small.append(' ', up);
    }
    // an ill-posed answer finds this row at fault: not a mark; the repair is a step to adopt under that answer
    for (const b of (c.record && c.record.blamed) || []) {
      const flag = el('span', 'blamed', `⚑ ${b.ref}'s answer finds this row at fault${b.repairs.length ? ` · repair: step ${b.repairs.join(', ')} there` : ''} · tap to go`);
      flag.title = b.short;
      flag.addEventListener('click', (e) => { e.stopPropagation(); this.select(b.claimId); });
      small.prepend(flag, el('br'));
    }
    li.append(marks, text, ...this.tools(row));
    // A row from the literature: its prose is the Librarian's typeset restatement, so the source's own words stand directly
    // beneath it, not behind a tap.
    const source = c.proposedBy === 'librarian' && ((c.record && c.record.citations) || []).find(x => x.fromCitationId);
    if (source && source.typeset) {
      li.append(passageEl(source, 'passage source'));
      li.append(el('div', 'small', `verbatim from ${source.label} · the statement above is typeset by the Librarian from it`));
    } else if (source) {      // a reference entry: the row's words are the entry's own, copied by the server; say whose they are (CC BY-SA)
      const credit = el('div', 'small', `as stated in ${source.label} · ${source.licence || ''} `);
      { const a = el('a', null, 'source'); if (linkOut(a, source.url)) credit.append(a); }
      li.append(credit);
    }
    li.append(small);
    if (slot) li.append(slot);
    if (row.key === this.selected) { li.classList.add('selected'); li.append(this.detail(c)); }
    li.addEventListener('click', (e) => {
      if (e.target.closest('.detail') || e.target.closest('.row-tools') || onLink(e)) return;
      if (this.selected === row.key) { this.selected = null; this.render(); } else this.select(row.key);
    });
    return li;
  }

  /** A tutor page's syllabus (R-146): its sections, each with Teach me this and An exercise on this, a message
   *  to the Chair that names the section; a section a reply has taught is ticked. No other agent is told it. */
  syllabusDetail(d, c) {
    d.append(el('h4', null, 'Syllabus'));
    const plan = c.plan || {};
    const box = el('div', 'plan');
    box.append(plan.goal ? inlineEl('div', 'small', `Goal: ${plan.goal}`) : el('div', 'small', 'No goal set'),
      el('div', 'small', `pace ${PLAN_WORDS.pace[plan.pace || 'step']} · ${PLAN_WORDS.proofs[plan.proofs || 'sketch']} · ${PLAN_WORDS.exercises[plan.exercises || 'section']}`));
    const change = el('button', null, 'Change the plan');
    change.title = 'tell the tutor how you would like to be taught: pace, proofs, exercises, or the goal';
    change.addEventListener('click', (e) => {
      e.stopPropagation(); change.disabled = true;
      Promise.resolve(this.onSay('I would like to change my learning plan.')).catch(() => { change.disabled = false; });
    });
    box.append(change);
    d.append(box);
    const done = new Set(c.taught || []);
    (c.sections || []).forEach((s, i) => {
      const refresher = /^Refresher:/i.test(s);
      const row = el('div', `section${done.has(i) ? ' taught' : ''}${refresher ? ' refresher' : ''}`);
      row.append(inlineEl('span', null, `${done.has(i) ? '✓ ' : ''}${i + 1}. ${s}`));
      for (const [ask, label] of [['teach', 'Teach me this'], ['exercise', 'An exercise on this']]) {
        const b = el('button', null, label);
        b.addEventListener('click', (e) => {
          e.stopPropagation(); b.disabled = true;
          const text = ask === 'teach' ? `Teach me section ${i + 1}: ${s}` : `Give me an exercise on section ${i + 1}: ${s}`;
          Promise.resolve(this.onSay(text, { syllabus: { claimId: c.id, section: i, ask } })).catch(() => { b.disabled = false; });
        });
        row.append(' ', b);
      }
      d.append(row);
    });
    d.append(el('div', 'small', 'the tutor\'s outline of the subject · no other agent is told it'));
    return d;
  }

  /** An exercise (R-147, R-148): what Check answer found, stage by stage, and the hints given. Its statement
   *  is not signed: the Critic's reading of it takes the signature's place. */
  exerciseDetail(d, c) {
    const r = c.record || {};
    const meta = [c.section ? `section ${c.section}` : null, c.level].filter(Boolean).join(' · ');
    d.append(el('h4', null, `Exercise${meta ? ` · ${meta}` : ''}`));
    d.append(el('p', 'small', 'Answer this exercise by writing a note for this row (a note names it, or lasso the note with it); Hints gives a nudge, Check answer checks your answer.'));
    d.append(verbButtons(c, (id, v, extra) => this.request(id, v, extra)));      // Check answer and Hints
    const notes = r.brief || [];
    const comps = (r.checks || []).filter(k => k.stage === 'comparison');
    const last = comps.length ? comps[comps.length - 1] : null;
    const gapAt = {};                   // a note's name -> the numbers of the newest comparison's gaps in it
    let g = 0;
    for (const it of (last && last.items) || []) {
      if (it.label !== 'gap') continue;
      g += 1;
      if (it.note) (gapAt[it.note] = gapAt[it.note] || []).push(g);
    }
    if (notes.length) {
      d.append(el('h4', null, 'Your answer'));
      for (const n of notes) {
        const p = mathEl('p', null, `${n.ref}: ${n.prose}`);
        if (gapAt[n.ref]) p.append(' ', el('span', 'gap-tag', gapAt[n.ref].map(k => `gap ${k} here`).join(' · ')));
        d.append(p);
      }
    }
    const st = r.statement;
    if (st) {
      d.append(el('h4', null, 'The exercise in Lean (not signed: the Critic reads it against the exercise)'));
      if (st.readback) d.append(readbackEl(st.readback));
      if (st.lean) d.append(el('pre', 'lean', st.lean));
    }
    for (const ck of r.checks || []) {
      if (ck.stage === 'statement') {
        d.append(inlineEl('div', `small check ${ck.agree ? 'agrees' : 'objects'}`, `${ck.agree ? 'The Critic agrees the Lean says what the exercise says' : 'The Critic refused the Lean'}: ${ck.why || ''}`));
      } else {
        const items = ck.items || [];
        const bad = items.filter(it => it.label !== 'holds').length;
        d.append(el('h4', null, bad ? 'The Critic, step by step through your answer' : ck.unproved ? 'The Critic finds no gap in your answer'
          : 'The Critic finds every step of the proof in your answer'));
        if (ck.unproved) d.append(el('p', 'small', 'Not backed by a Lean proof: the prover could not write one, which says nothing against your answer. Check answer again may find one.'));
        let n = 0;
        items.forEach((it, k) => { if (it.label === 'gap') n += 1; d.append(this.comparisonItem(c, ck, it, k, n)); });
      }
    }
    if ((c.marks || []).includes('answered') && r.certificate && r.certificate.solution) {
      d.append(el('h4', null, 'Lean, as the kernel accepted it from your answer'));
      d.append(el('pre', 'lean', r.certificate.solution));
    }
    if ((r.hints || []).length) {
      d.append(el('h4', null, 'Hints'));
      for (const h of r.hints) d.append(inlineEl('p', 'hint', `${h.n}. ${h.text}`));
    }
    return d;
  }

  /** One item of a Check answer's comparison (R-227): the place in the answer, the kind of fault, the Critic's
   *  instance; a gap's missing step held back by the server until Show the missing step, and shown after it. An item
   *  written before R-227 (no place, no held-back step) as it was: its text and remedy. */
  comparisonItem(c, ck, it, k, n) {
    const box = el('div', `remark ${it.label}`);
    const legacy = !('where' in it) && !('step' in it) && !it.hidden && !it.revealed;
    if (legacy) {
      box.append(inlineEl('p', null, `${it.label === 'gap' ? 'Gap' : 'Nitpick'}: ${it.text}${it.improve ? ` — ${it.improve}` : ''}`));
      return box;
    }
    const name = it.label === 'gap' ? `Gap ${n}` : it.label === 'nitpick' ? 'Nitpick' : 'Holds';
    const at = it.where ? ` · ${it.note ? `in your note ${it.note}` : 'in your answer'}: “${it.where}”`
      : it.label === 'gap' ? (it.unplaced ? ' · the Critic named no place your answer holds' : ' · no words of yours for this part') : '';
    box.append(mathEl('p', 'where', `${name}${at}`));          // the learner's own words, quoted: shown as written
    if (it.text) box.append(inlineEl('p', null, it.text));
    if (it.counterexample) box.append(inlineEl('p', 'instance', `Instance (the Critic's, not checked by a program): ${it.counterexample}`));
    if (it.label === 'nitpick' && it.improve) box.append(inlineEl('p', 'small', `To mend: ${it.improve}`));
    if (it.label !== 'gap') return box;
    if (it.hidden) {
      box.append(el('p', 'small', 'Take your time: the missing step is hidden until you ask. Hints aims at this place; mend your answer and Check answer again.'));
      const b = el('button', null, 'Show the missing step');
      b.addEventListener('click', (e) => {
        e.stopPropagation(); b.disabled = true;
        Promise.resolve(this.send({ type: 'reveal', id: newId('rl'), ...this.base(), claimId: c.id, checkId: ck.id, item: k }))
          .catch(() => { b.disabled = false; });
      });
      box.append(b);
    } else if (it.revealed) {
      box.append(inlineEl('p', 'step', `The missing step: ${it.step || '(the Critic wrote none)'}`));
      if (it.improve) box.append(inlineEl('p', 'small', `To mend your answer: ${it.improve}`));
    }
    return box;
  }

  /** The central log around a moment, for a failed row (client/logview.js). */
  showLog(ts, title, error) { openLog({ board: this.board, page: this.page, at: ts, title, error }); }

  showOutputs(ids, title) { openOutputs({ board: this.board, page: this.page, ids, title }); }

  /** A region that ended without a claim: a yellow square and "Unrecognized"; its bin removes the region. When a step of
   *  its chain failed — the recogniser, or the Conjecturer's call — the warning sign instead, and a tap opens the log. */
  placeholderRow(row) {
    const g = row.region;
    const li = el('li', g.error ? 'claim placeholder failed' : 'claim placeholder');
    li.dataset.key = row.key;
    const marks = el('span', 'marks');
    marks.append(g.error ? warnIcon(`${g.errorBy || 'the chain'} failed: ${g.error}`) : el('i', 'mk unrec'));
    const rec = g.recognitionId ? this.recognitions.find(r => r.id === g.recognitionId) : null;
    const text = rec && g.errorBy === 'conjecturer' ? mathEl('div', 'text', reading(rec)) : el('div', 'text', 'Unrecognized');
    if (rec && g.errorBy === 'conjecturer') text.prepend(el('span', 'kind', 'read as'), ' ');
    const who = g.errorBy === 'conjecturer' ? 'Conjecturer' : 'recogniser';
    const small = el('div', 'small', g.error ? '' : 'the Conjecturer wrote no claim for this ink');
    if (g.error) small.append(faultPrint({ agent: who, error: g.error }, () => this.showLog(g.errorTs || g.recognitionTs || g.ts, `the ${who} failed on a lasso`, g.error)),
                              el('br'), 'lasso the ink again to have it read anew');
    li.append(marks, text, ...this.tools(row), small);
    if (row.key === this.selected) li.classList.add('selected');
    li.addEventListener('click', (e) => {
      if (e.target.closest('.row-tools') || onLink(e)) return;
      if (this.selected === row.key) { this.selected = null; this.render(); } else this.select(row.key);
    });
    return li;
  }

  /** A region whose claims are on their way: in the margin from the moment the lasso is drawn, `open` and blinking,
   *  saying who is at it and for how long; the claim rows take its place when they arrive. */
  pendingRow(row) {
    const g = row.region;
    const rec = g.recognitionId ? this.recognitions.find(r => r.id === g.recognitionId) : null;
    const li = el('li', 'claim pending working');
    li.dataset.key = row.key;
    const marks = el('span', 'marks'); marks.append(swatches(['open']));
    const text = rec ? mathEl('div', 'text', reading(rec)) : el('div', 'text', 'Reading the ink…');
    if (rec) text.prepend(el('span', 'kind', 'read as'), ' ');
    const [who, since] = rec && rec.progress ? [`${rec.progress.agent} · ${rec.progress.text}`, rec.progress.t0 || g.recognitionTs]
      : g.recognitionId ? ['Conjecturer · waiting to read', g.recognitionTs] : ['recogniser · reading', g.ts || g.t0];
    const small = el('div', 'small', `${who} · `);
    const secs = el('span', null, `${secsSince(since || Date.now())} s`);
    secs.dataset.t0 = String(since || Date.now());
    small.append(secs);
    if (g.state === 'stale') small.append(' · stale: ink was written inside the region after the lasso');
    li.append(marks, text, ...this.tools(row), small);
    if (row.key === this.selected) li.classList.add('selected');
    li.addEventListener('click', (e) => {
      if (e.target.closest('.row-tools') || onLink(e)) return;
      if (this.selected === row.key) { this.selected = null; this.render(); } else this.select(row.key);
    });
    return li;
  }

  /** Drag a row by its handle; the drop records the new order of every row. The move and the release are
   *  followed on the window, not the handle: moving the row in the list detaches the handle for an instant,
   *  which releases its pointer capture, and a release that never arrives would leave `dragging` set and the margin
   *  never rendering again. */
  startDrag(e, row) {
    e.preventDefault(); e.stopPropagation();
    const li = e.target.closest('li');
    if (!li) return;
    li.classList.add('dragging');
    this.dragging = { li, pointerId: e.pointerId };
    const move = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      ev.preventDefault();
      const others = [...this.list.children].filter(x => x !== li);
      const after = others.find(x => { const r = x.getBoundingClientRect(); return ev.clientY < r.top + r.height / 2; });
      if (after) { if (li.nextSibling !== after) this.list.insertBefore(li, after); }
      else if (this.list.lastChild !== li) this.list.append(li);
    };
    const up = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      window.removeEventListener('pointermove', move, true);
      window.removeEventListener('pointerup', up, true);
      window.removeEventListener('pointercancel', up, true);
      li.classList.remove('dragging');
      this.dragging = null;
      const keys = [...this.list.children].map(x => x.dataset.key).filter(Boolean);
      const before = this.rows.map(r => r.key);
      if (ev.type === 'pointerup' && keys.join('\n') !== before.join('\n')) {
        const byKey = new Map(this.rows.map(r => [r.key, r]));
        this.rows = keys.map(k => byKey.get(k)).filter(Boolean);     // stays put until the fold confirms it
        const was = [...this.fold.order];
        this.sendOrder(keys).then(() => this.onOrder(was, keys)).catch((err) => { console.warn('order refused', err.message); this.update(this.fold); });
        this.render();
      } else {
        this.update(this.fold);                      // a cancelled drag puts the rows back and catches up on folds that came in meanwhile
      }
    };
    window.addEventListener('pointermove', move, true);
    window.addEventListener('pointerup', up, true);
    window.addEventListener('pointercancel', up, true);
  }

  /** What is behind the mark, in the order proved, known, open; then the read-back, a question, the verbs. */
  /** The Chair's notes on a row: "2 notes", opening to their text, each with a forget; every job on the row is given
   *  them. */
  notesInDetail(notes) {
    const box = el('details', 'detail-notes');
    box.append(el('summary', null, `${notes.length} note${notes.length === 1 ? '' : 's'} to the agents`));
    for (const n of notes) {
      const line = el('div', 'detail-note');
      line.append(inlineEl('span', null, n.prose || ''), ' ');
      const others = Array.isArray(n.appliesTo) ? n.appliesTo : n.about || [];
      if (others.length > 1) line.append(el('span', 'small', ` (on ${others.join(', ')}) `));
      const bin = el('button', 'link', 'forget');
      bin.title = 'forget this note: no later job is given it';
      bin.addEventListener('click', (e) => { e.stopPropagation(); bin.disabled = true; this.forget({ claim: n }).catch(() => { bin.disabled = false; }); });
      line.append(bin);
      box.append(line);
    }
    return box;
  }

  /** A research task's record (agents/research.py): its verdict and counts, and behind a tap its report, its plan and every
   *  query, the refused ones apart from those that found nothing (R-65, R-276). */
  researchDetail(lit) {
    const box = el('div', 'research');
    const said = { stated: 'the report says a work states it', related: 'related works, none states it', 'not found': 'nothing found' };
    const n = lit.counts || {};
    box.append(el('div', 'small', [said[lit.verdict] || (lit.note ? lit.note : 'no report'),
      `${n.queries || 0} quer${n.queries === 1 ? 'y' : 'ies'}`, n.refused ? `${n.refused} refused` : null,
      n.fetches ? `${n.fetches} page${n.fetches === 1 ? '' : 's'} read` : null].filter(Boolean).join(' · ')));
    const show = el('button', 'show', 'report and queries');
    show.addEventListener('click', async () => {
      show.disabled = true;
      try {
        const ev = await this.fetchEvent(lit.id);
        const out = el('div', 'research-report');
        if (ev.plan) { out.append(el('h5', null, 'Plan'), reportEl(ev.plan)); }
        out.append(el('h5', null, 'Report'), ev.report ? reportEl(ev.report) : el('p', 'small', ev.note || 'no report'));
        const groups = [['Found something', q => q.outcome === 'answered' && q.found], ['Found nothing', q => q.outcome === 'answered' && !q.found],
          ['Did not answer', q => q.outcome === 'failed'], ['Refused, not sent', q => q.outcome === 'refused']];
        for (const [title, keep] of groups) {
          const qs = (ev.queries || []).filter(keep);
          if (!qs.length) continue;
          out.append(el('h5', null, `${title} (${qs.length})`));
          const ul = el('ul', 'queries');
          for (const q of qs) ul.append(el('li', 'small', `${q.service}: “${q.query}”${q.found ? ` · ${q.found}` : ''}${q.reason ? ` · ${q.reason}` : ''}`));
          out.append(ul);
        }
        const pages = ev.fetches || [];
        if (pages.length) {
          out.append(el('h5', null, `Pages (${pages.length})`));
          const ul = el('ul', 'queries');
          for (const f of pages) ul.append(el('li', 'small', `${f.url} · ${f.outcome || '?'}${f.reason ? ` · ${f.reason}` : ''}${f.possibleSearch ? ' · a possible search' : ''}`));
          out.append(ul);
        }
        show.replaceWith(out);
      } catch (err) { show.disabled = false; console.warn('research event', err); }
    });
    box.append(show);
    return box;
  }

  detail(c) {
    const d = el('div', 'detail');
    const r = c.record || {};
    const marks = c.marks || [];
    const notes = (this.detailNotes || []).filter(n => (Array.isArray(n.appliesTo) ? n.appliesTo : n.about || []).includes(c.ref));
    if (notes.length) d.append(this.notesInDetail(notes));
    if (c.kind === 'syllabus') return this.syllabusDetail(d, c);
    if (c.kind === 'exercise') return this.exerciseDetail(d, c);
    if (c.kind === 'note') {                     // a note to the agents: where it applies, each row a tap away; no mark, no verb
      d.append(el('h4', null, 'Note to the agents'));
      const to = c.appliesTo === 'page' || !c.appliesTo ? [] : c.appliesTo;
      const p = el('p', null, to.length ? 'applies to ' : 'applies to the whole page');
      to.forEach((ref, i) => {
        const a = el('a', 'ref', ref); a.href = '#';
        a.addEventListener('click', (e) => { e.preventDefault(); const k = this.claims.find(x => x.ref === ref); if (k) this.select(k.id); });
        p.append(a, i < to.length - 1 ? ', ' : '');
      });
      d.append(p);
      return d;
    }
    if ((marks.includes('proved') || marks.includes('refuted')) && r.certificate) {
      const ce = r.certificate;
      const secs = Object.entries(ce.seconds || {}).map(([k, v]) => `${k} ${Number(v).toFixed(1)} s`).join(' · ');
      d.append(el('h4', null, marks.includes('refuted') ? 'Refuted by the kernel' : 'Proved by the kernel'));
      d.append(el('div', 'small', [secs || 'kernel', ce.turns ? `${ce.turns} search turn${ce.turns === 1 ? '' : 's'}` : (ce.oracle ? 'oracle proof' : null),
        // no list: an offered proof's certificate (R-262), whose `axioms` step checked them without listing them
        `axioms: ${Array.isArray(ce.axioms) ? (ce.axioms.join(', ') || 'none')
          : (ce.steps || []).some(s => s.name === 'axioms' && s.ok === true) ? 'within the permitted ones, not listed' : 'not listed'}`,
        `steps: ${(ce.steps || []).map(s => s.name).join(', ')}`].filter(Boolean).join(' · ')));
      // a proof taken from a closed hidden step that says the same (R-188): said, so that a Prove ending in
      // seconds is not taken for a fault
      if (ce.fromTree) d.append(inlineEl('div', 'small', `from ${ce.fromTree.ref ? `${ce.fromTree.ref}'s tree` : 'a tree on this page'}: ${ce.fromTree.title || 'a hidden step'}, which says the same, closed by the kernel · no search`));
      d.append(el('h4', null, 'Breakdown, by the Critic'));
      d.append(r.breakdown ? proseEl('div', 'breakdown', r.breakdown.text) : el('p', 'pending', 'breakdown pending: the proof is shown as incomplete until the Critic has written it (R-8)'));
      if (ce.solution) { d.append(el('h4', null, 'Lean, as the kernel accepted it')); d.append(el('pre', 'lean', ce.solution)); }
    }
    if (marks.includes('known')) {
      // a step's passage is shown on its step; on the claim that step became when it was adopted, it is the claim's own
      for (const ci of (r.citations || []).filter(x => (!x.replyId || x.ofStep) && !x.requestId && !(x.sense && x.sense.agreed === false))) {
        d.append(el('h4', null, `Known · ${ci.label}${ci.polarity === 'negates' ? (c.kind === 'question' ? ' · the answer is no' : ' · states that the claim is false') : ''}`));
        d.append(passageEl(ci));
        const loc = ci.locator || {};
        const where = ci.sourceKind === 'reference' ? ci.licence : ci.paperRef ? `${ci.paperRef}, a paper on this page` : `arXiv:${ci.paperId}`;
        d.append(el('div', 'small', [ci.title, where, loc.page != null ? `p. ${loc.page}` : null, loc.paragraph != null ? `¶ ${loc.paragraph}` : null,
          ci.matched === 'reading' ? 'verbatim from the page as read by a model, not from the document\'s own text' : 'verbatim from the local copy (R-6)'].filter(Boolean).join(' · ')));
        const id = ci.identified || null;
        if (id && id.status === 'published') d.append(el('div', 'small', `published${id.journalRef ? ` in ${id.journalRef}` : ''}${id.selfReported ? ' (as its authors say on arXiv)' : ''}${id.doi ? ` · doi:${id.doi}` : ''} · your copy`));
        else if (id && id.status === 'preprint') d.append(el('div', 'small', `a preprint: arXiv:${id.arxiv}${id.version || ''} · no publication found · your copy`));
        for (const note of [senseNote(ci), shelfNote(ci)]) if (note) d.append(note);
      }
    }
    // a passage that is in the paper but that the second reader takes differently: shown as found, never as known
    for (const ci of (r.citations || []).filter(x => !x.replyId && !x.requestId && x.sense && x.sense.agreed === false)) {
      if (!marks.includes('known')) {
        d.append(el('h4', null, `Found, not known · ${ci.label}`));
        d.append(passageEl(ci));
        d.append(senseNote(ci));
      }
    }
    // what the Literature taps on this row searched and found; what was found is a row of its own, with its own mark
    for (const lit of (r.literature || []).slice(-1)) {
      d.append(el('h4', null, lit.kind === 'research' ? 'Research' : 'Literature'));
      if (lit.kind === 'research') d.append(this.researchDetail(lit));
      for (const row of lit.rows || []) {
        const a = el('div', 'lit-row');
        a.append(swatches(row.marks, true), el('span', 'small', ` ${row.ref || row.short} · ${row.smallPrint}`));
        a.style.cursor = 'pointer';
        a.addEventListener('click', () => this.select(row.claimId));
        d.append(a);
      }
      const places = { names: 'named theorems', shelf: 'your papers', zbmath: 'zbMATH', crossref: 'Crossref', arxiv: 'arXiv',
        theorems: 'TheoremSearch', s2: 'Semantic Scholar', web: 'the web', fetch: 'pages read' };
      d.append(el('div', 'small', `searched ${(lit.searched || []).map(s => `${places[s.where] || s.where} (${s.hits})`).join(', ') || 'nothing'}${lit.note ? ` · ${lit.note}` : ''}`));
    }
    // figures an agent drew for this row (server/figures.py): each a row of its own, kind diagram; and a figure's own row
    // says which row it was drawn for. Forgetting either leaves the other, and the ink stays until it is erased.
    if ((r.figures || []).length) {
      d.append(el('h4', null, 'Figures'));
      for (const f of r.figures) {
        const a = el('div', 'lit-row');
        a.append(inlineEl('span', 'small', `📐 ${f.ref} · ${f.caption}`));
        a.style.cursor = 'pointer';
        a.addEventListener('click', (e) => { if (!onLink(e)) this.select(f.claimId); });
        d.append(a);
      }
    }
    if (c.figureId) {
      const src = this.claims.find(x => x.id === c.from);
      const p = el('p', 'small', `drawn by the ${c.proposedBy === 'genius' ? 'Genius' : 'Experimenter'} as ink: erase or add to it with the pen; `);
      if (src) {
        const a = el('a', 'ref', `drawn for ${src.ref || src.short}`); a.href = '#';
        a.addEventListener('click', (e) => { e.preventDefault(); this.select(src.id); });
        p.append(a);
      } else p.append('the row it was drawn for is forgotten');
      d.append(p);
      // the program that drew it, on a tap, as the Experimenter's runs show theirs (reply.js evidenceBlock): the figure
      // event is the region's own (figureId is its lassoId)
      const run = el('div', 'run figure-program');
      const show = el('button', 'show', 'program');
      show.addEventListener('click', async () => {
        show.disabled = true;
        try {
          const ev = await this.fetchEvent(c.figureId);
          const sb = ev.sandbox || {};
          run.insertBefore(el('div', 'small', `${ev.turns || '?'} turn${ev.turns === 1 ? '' : 's'} · ${ev.model || '?'} · sandbox ${sb.wallS != null ? `${sb.wallS} s` : '?'} · ${ev.strokes ? ev.strokes.length : '?'} strokes`), show);
          show.replaceWith(el('pre', 'lean', ev.code || '(no program recorded)'));
        } catch (err) { show.disabled = false; console.warn('figure event', err); }
      });
      run.append(show);
      d.append(run);
    }
    if (marks.includes('open') && !r.replies && !c.outdated) {      // under a reply the same words stand as its provenance line; an outdated row says it above
      d.append(el('h4', null, 'Open'));
      const p = el('p', null, c.smallPrint || 'no evidence yet');
      if (c.suspect) p.append(' ', suspectEl());
      d.append(p);
      // the search of the statement the row stands on now; an outdated row's old search is behind its old proof
      if (r.search && (r.search.lastMessage || r.search.note) && !(c.outdated && r.search.statementId === c.outdated.statementId)) d.append(el('div', 'small', `search ${r.search.status}${r.search.turn ? ` · turn ${r.search.turn} of ${r.search.maxTurns}` : ''}${r.search.lastMessage ? ` · ${r.search.lastMessage}` : ''}${r.search.note ? ` · ${r.search.note}` : ''}`));
    }
    // what the Genius wrote under it, what the Experimenter found, what the Librarian asked outside: all open (R-55, R-7)
    // every answer of the row is kept and one is selected, its plan: the selected one is shown, the
    // others a tap away in the drop-down, each with its Critic's reading
    const answers = r.answers || [];
    const chosen = answers.find(a => a.id === r.selected) || null;
    // the Genius's draft, written and still being checked: on the row at once, above the answers, marked unchecked (R-233)
    for (const mode of ['answer', 'ideas']) {
      const dr = (r.drafts || {})[mode];
      if (dr) d.append(draftBlock(dr, ((r.notes) || []).filter(n => n.lane === 'genius').pop() || null));
    }
    for (const mode of ['plan', 'attack', 'answer', 'ideas']) {      // plan: a stuck search's skeleton
      const rp = ['answer', 'ideas'].includes(mode) && answers.length ? (chosen && chosen.mode === mode ? chosen : null) : (r.replies || {})[mode];
      const pending = (r.requests || []).some(q => q.verb === 'try harder' && !requestDone(q, r));
      if (!rp) continue;
      if (rp === chosen && answers.length > 1) d.append(this.answerChoice(c, answers, chosen));
      if (rp.asked) d.append(this.askedBlock(c, rp.asked));
      const blk = replyBlock(rp, (replyId, item) => this.adopt(c.id, replyId, item),
        mode === 'answer' && rp === (r.replies || {}).answer ? { ask: () => this.request(c.id, 'try harder'), pending } : null,
        mode === 'attack' ? null : { rows: this.planRows(c, rp), view: r.plan, ref: c.ref,
          // a question's answer, formalised as a claim row on a tap; the question stays a question
          answer: c.kind === 'question' && mode === 'answer' && rp.outcome === 'answered'
            ? { done: this.claims.find(x => x.answerOf === c.id && x.replyId === rp.id) || null,
                tap: () => this.adopt(c.id, rp.id, 'answer').then((ack) => {
                  const id = ((ack || {}).claimIds || [])[0];
                  return id ? this.request(id, 'formalise') : ack;
                }) } : null });
      // written with definitions changed since: folded away, so the old reading is not taken for the page's
      d.append(rp.outdated ? outdatedFold(blk, rp.outdated, VERB_NAME[replyVerb(rp, r)] || 'tapping it again') : blk);
    }
    if (r.tree && (r.tree.nodes || []).length) d.append(this.treeBlock(c, r));
    if ((r.evidence || []).length) d.append(evidenceBlock(r.evidence, (id) => this.fetchEvent(id), r.evidenceEarlier || 0));
    if ((r.lookups || []).length) d.append(lookupsBlock(r.lookups));
    if ((r.told || []).length) d.append(this.toldBlock(c, r.told));
    if (r.gap && (!r.statement || (r.gap.t0 || 0) > (r.statement.t0 || 0))) d.append(this.gap(c, r));   // the newest word of the Formaliser
    // a definition row's own Lean (R-155): read back, signed once, used by every statement of the page
    if (c.kind === 'definition' && r.statement && r.statement.definition) d.append(this.definitionDetail(c, r));
    // an assumption row's binders: read back, signed once, put before every claim that uses its variables
    else if (c.kind === 'assumption' && r.statement && r.statement.assumption) d.append(this.assumptionDetail(c, r));
    // a residue: derived by code from the open leaves of a tree, never signed
    else if (r.statement && c.residueOf && c.residueStatementId === c.statementId) d.append(this.residueDetail(c, r.statement));
    // a statement newer than the signed one (a re-formalization, R-44) is read back and signed afresh
    else if (r.statement && c.signedStatementId !== c.statementId) d.append(this.readback(c, r.statement));
    else if (r.statement) {
      const redoing = (r.requests || []).some(q => q.verb === 'reformalise' && !requestDone(q, r));
      // a Re-formalize takes the signature back from the row's point of view: the old statement is shown as replaced
      d.append(el('h4', null, redoing ? 'Being formalised again · the signed statement below will be replaced'
        : `Signed statement${r.signature ? ` · ${r.signature.signer}` : ''}`));
      d.append(readbackEl(r.statement.readback));
      d.append(this.assumptionsUsed(c, r.statement)[0]);     // what it is under, and its drift, kept after the signature
      d.append(el('pre', 'lean', r.statement.lean || ''));
      d.append(this.lemmas(c));
      const marks = c.marks || [];
      const after = this.claims.find(x => x.reformulates === c.id && !(x.marks || []).includes('refuted'));
      if (marks.includes('refuted') && after) {
        d.append(el('div', 'small', `formalised again as ${after.ref || after.short}`));     // one successor at a time
      } else if (marks.includes('refuted')) {
        // a refuted row stays the record of what was refuted; formalising it again writes a new row
        const redo = el('button', null, 'Re-formalize');
        redo.title = 'a new row with the same prose and ink, formalised with this row\'s notes and its counterexample; this row stays refuted';
        redo.addEventListener('click', () => {
          redo.disabled = true; redo.textContent = 'Re-formalizing…';
          this.request(c.id, 'reformalise').catch((err) => { redo.disabled = false; redo.textContent = 'Re-formalize'; console.warn('request refused', err.message); });
        });
        const actions = el('div', 'actions');
        actions.append(redo);
        d.append(actions);
      } else if (!marks.includes('proved')) {
        // a signed statement can be wrong (a missing case, a false hypothesis): formalise it again, with the notes on the
        // row; the new version is signed afresh and the old signature stays with the old one (R-44, version 7)
        const again = (r.requests || []).some(q => q.verb === 'reformalise' && !requestDone(q, r));
        const redo = el('button', null, again ? 'Re-formalizing…' : 'Re-formalize');
        redo.title = 'formalise the claim again, with the notes on this row; the new statement replaces this one once you sign it';
        if (again) redo.disabled = true;
        redo.addEventListener('click', () => {
          redo.disabled = true; redo.textContent = 'Re-formalizing…';
          this.request(c.id, 'reformalise').catch((err) => { redo.disabled = false; redo.textContent = 'Re-formalize'; console.warn('request refused', err.message); });
        });
        const actions = el('div', 'actions');
        actions.append(redo);
        d.append(actions);
      }
    }
    if (c.outdated) d.prepend(this.outdatedBlock(c));
    if (c.openQuestion) d.append(questionBlock(c.openQuestion, (qid, i) => this.answer(qid, i)));
    if (this.onCopy && c.kind !== 'note' && c.kind !== 'syllabus') {      // to another page or branch (server/copy.py)
      const cp = el('button', 'small copy', 'Copy to…');
      cp.title = 'copy this row, with the definitions it uses, to another page of the board or a branch';
      cp.addEventListener('click', () => this.onCopy(c));
      d.append(cp);
    }
    if (this.tutoring && c.proposedBy === 'chair' && LEARNER_KINDS.includes(c.kind || 'claim')) {
      // a row the tutor wrote (R-145): the learner's verbs, messages to the tutor naming the row; the research verbs
      // one tap further, folded
      d.append(el('h4', null, 'Ask the tutor'));
      const row = el('div', 'verbs');
      for (const [label, text] of LEARNER_VERBS) {
        const b = el('button', null, label);
        b.addEventListener('click', (e) => {
          e.stopPropagation(); b.disabled = true;
          Promise.resolve(this.onSay(text(c.ref))).catch(() => { b.disabled = false; });
        });
        row.append(b);
      }
      d.append(row);
      if (offeredVerbs(c).length) {
        const more = el('details', 'research-verbs');
        more.append(el('summary', 'small', 'Research tools'));
        more.append(verbButtons(c, (id, v, extra) => this.request(id, v, extra)));
        d.append(more);
      }
    } else if (offeredVerbs(c).length) {          // a definition, say, offers no verb: no empty "Ask"
      d.append(el('h4', null, 'Ask'));
      d.append(verbButtons(c, (id, v, extra) => this.request(id, v, extra)));
    }
    return d;
  }

  /** What the last jobs on this row were told and pulled: the record of the one input that was not on the
   *  record before. Collapsed until tapped; the whole prompt is fetched by a tap on "prompt", never pushed. */
  toldBlock(c, told) {
    const d = el('div', 'told');
    const open = this.openTold.has(c.id);
    const h = el('h4', 'toggle', `${open ? '▾' : '▸'} Told · ${told.length} job${told.length === 1 ? '' : 's'}`);
    h.style.cursor = 'pointer';
    h.addEventListener('click', () => { if (open) this.openTold.delete(c.id); else this.openTold.add(c.id); this.render(); });
    d.append(h);
    if (!open) return d;
    for (const t of told) {
      const row = el('div', 'job');
      const words = [`${t.agent} · ${t.verb}`, `told ${(t.definitions || []).join(', ') || 'no definitions'}`, `index of ${t.index}`,
        (t.notes || []).length ? `notes ${t.notes.join(', ')}` : null, (t.pulled || []).length ? `pulled ${t.pulled.join('; ')}` : null,
        `${t.calls} call${t.calls === 1 ? '' : 's'}`, t.seconds != null ? `${t.seconds} s` : null, t.cost != null ? `$${Number(t.cost).toFixed(4)}` : null,
        t.status, t.models ? `on ${t.models}` : null, (t.where || []).length ? `went to ${t.where.join(', ')}` : null].filter(Boolean);
      row.append(el('div', 'small', words.join(' · ')));
      const show = el('button', 'show', 'prompt');
      show.addEventListener('click', async () => {
        show.disabled = true;
        try { const whole = await this.fetchEvent(t.id); show.replaceWith(el('pre', 'lean', whole.prompt || '(no prompt kept)')); } catch (err) { show.disabled = false; }
      });
      row.append(show);
      d.append(row);
    }
    return d;
  }

  /** What the Lemma retriever attached (a lemma name is attached and sets no mark): declarations that exist in the
   *  pinned Mathlib, with their statements, and what became of the attempt to close the signed statement with one of them. */
  lemmas(c) {
    const d = el('div', 'lemmas');
    const lm = (c.record || {}).lemmas;
    if (!lm || !(lm.candidates || []).length) return d;
    d.append(el('h4', null, 'In Mathlib, by the Lemma retriever · attached, sets no mark'));
    for (const x of lm.candidates.slice(0, 5)) {
      const row = el('div', 'small');
      const name = el('code', null, x.decl);
      name.title = `${x.module || ''}${x.doc ? '\n' + x.doc : ''}`;
      row.append(name, ` ${String(x.statement || '').replace(/^(theorem|lemma)\s+\S+\s*/, '').slice(0, 160)}`);
      if (x.source === 'goal') row.append(el('span', 'tag', ' · concludes what you signed'));      // found by Loogle from the signed statement's goal
      d.append(row);
    }
    for (const k of lm.closings || []) d.append(el('div', 'small', `already in Mathlib? ${k.note}${k.seconds != null ? ` · ${k.seconds} s` : ''}`));
    return d;
  }

  /** The Formaliser found nothing in Mathlib to state the claim with (R-47): what it lacks, in full, and the
   *  tap that tries again at another temperature. When an older statement is still in the detail, its own Re-formalize serves. */
  gap(c, r) {
    const d = el('div', 'readback');
    const n = r.gap.version || 1;
    d.append(el('h4', null, `Not formalised · attempt ${n}${r.gap.temperature != null ? ` at temperature ${r.gap.temperature}` : ''} found nothing`));
    const w = el('div', 'ind gap', '⚠ Mathlib lacks: ');
    w.append(inlineEl('span', null, r.gap.text || ''));
    d.append(w);
    const st = r.statement;
    d.append(el('div', 'small', (st
      ? `Attempt ${n} wrote no statement, so formalisation ${st.version || 1}${st.temperature != null ? ` (temperature ${st.temperature})` : ''} below is left as it was; it is the only statement there is to sign. `
      : 'The Formaliser wrote no statement. ')
      + 'One model\'s reading, not a proof of absence. Re-formalize tries again at another temperature; or say the claim in other terms in the ink and lasso it again.'));
    if (st) return d;
    const again = (r.requests || []).some(q => q.verb === 'reformalise' && !requestDone(q, r));
    const actions = el('div', 'actions');
    const redo = el('button', null, again ? 'Re-formalizing…' : 'Re-formalize');
    if (again) redo.disabled = true;
    redo.addEventListener('click', () => {
      redo.disabled = true; redo.textContent = 'Re-formalizing…';
      this.request(c.id, 'reformalise').catch((err) => { redo.disabled = false; redo.textContent = 'Re-formalize'; console.warn('request refused', err.message); });
    });
    actions.append(redo);
    d.append(actions);
    return d;
  }

  /** A definition row's Lean (R-155): its read-back, its declarations, what code found (a Mathlib name it
   *  hides, a notation token it shadows, the same term under another name), and Sign or Re-formalize. Signed, it is the
   *  page's: every statement that uses the name has it above its theorem. */
  definitionDetail(c, r) {
    const d = el('div', 'readback');
    const st = r.statement;
    const view = r.definition || {};
    const signed = view.signed && view.signed.statementId === st.id;
    const redoing = (r.requests || []).some(q => q.verb === 'reformalise' && !requestDone(q, r));
    const names = (st.decls || []).map(n => `\`${n}\``).join(', ');
    d.append(el('h4', null, signed ? `Signed definition of ${names}${r.signature ? ` · ${r.signature.signer}` : ''}${redoing ? ' · being formalised again' : ''}`
      : `What the Lean definition says${st.version > 1 ? ` · version ${st.version}` : ''}${view.signed ? ' · replaces the signed one once you sign it' : ''}`));
    d.append(readbackEl(st.readback, '(no read-back)'));
    this.appendAudit(d, c, st);
    for (const n of st.shadows || []) d.append(el('div', 'ind gap', `ⓘ \`${n}\` here is the page's; Mathlib's \`${n}\` stays reachable as \`_root_.${n}\` (or in its namespace)`));
    for (const n of st.tokens || []) d.append(el('div', 'ind gap', `⚠ \`${n}\` is also notation where a file opens a namespace (\`π\` under \`open Real\` is \`Real.pi\`): a bare \`${n}\` there means the notation. Another name, such as \`${n}ₚ\`, avoids it.`));
    for (const dup of st.duplicates || []) {
      const w = el('div', 'ind gap', `⚠ Looks like ${dup.ref} \`${dup.name}\` (${dup.how}): `);
      const a = el('a', 'ref', `use ${dup.ref}`); a.href = '#';
      a.addEventListener('click', (e) => { e.preventDefault(); this.select(dup.claimId); });
      w.append(a);
      d.append(w);
    }
    if (c.proposedWith) {
      const by = this.claims.find(x => x.id === c.proposedWith);
      if (by) d.append(el('div', 'small', `proposed with ${by.ref || by.short} by the statement stage; it is signed on its own, before ${by.ref || by.short}`));
    }
    d.append(el('h4', null, 'Lean, read-only'));
    d.append(el('pre', 'lean', st.decl || st.lean || ''));
    const actions = el('div', 'actions');
    if (!signed) {
      const sign = el('button', 'primary', 'Sign definition');
      sign.title = 'sign this Lean as the page\'s definition; statements that use it can be signed after';
      if (redoing) sign.disabled = true;
      sign.addEventListener('click', () => {
        sign.disabled = true;
        this.sign(c.id, st.id).catch((err) => { sign.disabled = false; d.append(el('div', 'ind no', `✗ ${err.message}`)); });
      });
      actions.append(sign);
    }
    const redo = el('button', null, redoing ? 'Re-formalizing…' : 'Re-formalize');
    redo.title = 'write this definition\'s Lean again, with the notes on this row';
    if (redoing) redo.disabled = true;
    redo.addEventListener('click', () => {
      redo.disabled = true; redo.textContent = 'Re-formalizing…';
      this.request(c.id, 'reformalise').catch((err) => { redo.disabled = false; redo.textContent = 'Re-formalize'; console.warn('request refused', err.message); });
    });
    actions.append(redo);
    if (!signed && !redoing) actions.append(this.withdrawButton(c, d, 'version', !!view.signed));       // any unsigned version
    d.append(actions);
    return d;
  }

  /** The replacements of signed definitions this statement offers
   *  (doc/spec/3-statements/definitions-and-assumptions.md): the reason, the two read-backs and the two Lean side by
   *  side, and Review this change, which makes the change of the page (a clash and its review) only on that tap.
   *  Returns [block, offers not accepted yet]. */
  offersBlock(c, st) {
    const d = el('div', 'offers');
    const waiting = [];
    (st.offers || []).forEach((o, i) => {
      const row = this.claims.find(x => x.id === (o.replaces || {}).claimId);
      const ref = (o.replaces || {}).ref || (row && row.ref) || 'a definition';
      if (o.state !== 'accepted') waiting.push(`${ref} \`${o.name}\``);
      const box = el('div', 'readback offer');
      const words = { offered: '', 'in review': ' · in review', accepted: ' · accepted', outdated: ` · outdated: ${ref} was signed otherwise since; Re-formalize` }[o.state] || '';
      box.append(el('h4', null, `Proposed change of ${ref} \`${o.name}\`${words}`));
      box.append(el('div', 'small why', `Why: ${o.why}`));
      const signedView = ((row && row.record) || {}).definition || {};
      const now = signedView.signed || {};
      const two = el('div', 'offer-sides');
      const left = el('div', 'side'); left.append(el('div', 'small', `${ref} as signed`), readbackEl(now.readback), el('pre', 'lean', now.decl || ''));
      const right = el('div', 'side'); right.append(el('div', 'small', 'as proposed'), readbackEl(o.readback), el('pre', 'lean', o.decl || ''));
      two.append(left, right);
      box.append(two);
      if (o.state === 'offered') {
        const go = el('button', 'primary', 'Review this change');
        go.title = 'make this the proposed change of the page: the rows that use the name wait while you review it';
        go.addEventListener('click', () => {
          go.disabled = true;
          this.send({ type: 'review', id: newId('rv'), ...this.base(), action: 'offer', claimId: c.id, statementId: st.id, offer: i })
            .catch((err) => { go.disabled = false; box.append(el('div', 'ind no', `✗ ${err.message}`)); });
        });
        const actions = el('div', 'actions'); actions.append(go); box.append(actions);
      }
      d.append(box);
    });
    return [d, waiting];
  }

  /** The definitions the statement stage proposed with this claim and nobody signed yet
   *  (doc/spec/3-statements/page-history-and-review.md): in the claim's own detail, each with its read-back, what code
   *  found, its Lean and its own Sign, so the claim's Sign is never waiting on a row the mathematician has not seen. */
  proposedDefinitions(c) {
    const d = el('div', 'proposed-defs');
    const rows = this.claims.filter(x => x.proposedWith === c.id && (x.kind || 'claim') === 'definition');
    for (const row of rows) {
      const r = row.record || {};
      const st = r.statement;
      const view = r.definition || {};
      if (!st || !st.definition || (view.signed && view.signed.statementId === st.id)) continue;
      const names = (st.decls || []).map(n => `\`${n}\``).join(', ');
      const box = el('div', 'readback proposed');
      const h = el('h4', null, `Proposed with this statement: `);
      const a = el('a', 'ref', `${row.ref || row.short} ${names}`); a.href = '#';
      a.addEventListener('click', (e) => { e.preventDefault(); this.select(row.id); });
      h.append(a);
      box.append(h, readbackEl(st.readback, '(no read-back)'));
      for (const dup of st.duplicates || []) {
        const w = el('div', 'ind gap', `⚠ Looks like ${dup.ref} \`${dup.name}\` (${dup.how}): `);
        const u = el('a', 'ref', `use ${dup.ref}`); u.href = '#';
        u.addEventListener('click', (e) => { e.preventDefault(); this.select(dup.claimId); });
        w.append(u);
        box.append(w);
      }
      const lean = el('details', 'lean-fold');
      lean.append(el('summary', null, 'its Lean'), el('pre', 'lean', st.decl || st.lean || ''));
      box.append(lean);
      const sign = el('button', 'primary', `Sign ${row.ref || 'definition'}`);
      sign.title = 'sign this Lean as the page\'s definition; the statement above can be signed after';
      sign.addEventListener('click', () => {
        sign.disabled = true;
        this.sign(row.id, st.id).catch((err) => { sign.disabled = false; box.append(el('div', 'ind no', `✗ ${err.message}`)); });
      });
      const actions = el('div', 'actions');
      actions.append(sign);
      box.append(actions);
      d.append(box);
    }
    return d;
  }

  /** A row proved or refuted under definitions the page has replaced since: what it was, under which, and
   *  Bring up to date: Re-formalize against the page as it is, or, when the statement is written again already, its
   *  Sign and prove below; the prover's first file is the old proof under the new definitions. */
  outdatedBlock(c) {
    const was = c.outdated;
    const d = el('div', 'outdated');
    const h = el('h4', null, '');
    h.append(outdatedSwatch(was), ` ${was.mark} under ${was.under.map(u => `${u.ref}, ${u.why}`).join('; ')}`);
    d.append(h);
    if (tutorDerived(c)) {                      // the workspace's, not the learner's: Fix states it again (R-265)
      d.append(el('div', 'small', 'A definition it rests on changed since. Fix states it again and proves it.'));
      return d;
    }
    const fresh = c.statementId && c.statementId !== was.statementId;
    d.append(el('div', 'small', fresh
      ? 'The statement below is written against the definitions as they are now: sign it and prove it. The prover starts from the old proof, which often needs a turn or two for a small change.'
      : 'Bring it up to date: formalise it again against the definitions as they are now, then sign and prove; the prover starts from the old proof.'));
    if (!fresh) {
      const b = el('button', 'primary', 'Bring up to date');
      b.addEventListener('click', () => { b.disabled = true; this.request(c.id, 'reformalise').catch(() => { b.disabled = false; }); });
      d.append(b);
    }
    return d;
  }

  /** The page's definitions a statement uses (R-155), each a tap away, and which of them wait for a signature: a claim is
   *  signed only on signed definitions (gate 3), so its Sign waits on theirs. Returns [block, refs still unsigned]. */
  /** The definitions audit (R-10): the model's notions with their meanings, then how the page's notation is written in
   *  Lean, for the row's own names and every page definition its Lean uses, so that a read-back in the
   *  page's notation can be checked against the Lean below it. Nothing when there is neither. */
  appendAudit(d, c, st) {
    const audit = st.audit || [];
    const notation = this.notationOf(c, st);
    if (!audit.length && !notation.length) return;
    d.append(el('h4', null, 'Definitions audit'));
    const t = el('table', 'audit');
    for (const a of audit) { const tr = el('tr'); tr.append(el('td', null, a.notion), inlineEl('td', null, a.meaning)); t.append(tr); }
    for (const [lean, written, ref] of notation) {
      const tr = el('tr', 'notation');
      const td = mathEl('td', null, written);
      const code = el('td');
      code.append(el('code', null, lean), ref ? ` (${ref})` : '');
      tr.append(td, code);
      t.append(tr);
    }
    d.append(t);
  }

  /** [[Lean name, the page's notation, ref]] for a statement: its own row's names (a definition) and the page names its
   *  Lean uses, from the fold's `notations` of each definition row. */
  notationOf(c, st) {
    const used = new Set();
    for (const v of Object.values(st.uses && !Array.isArray(st.uses) ? st.uses : {})) for (const n of v || []) used.add(n);
    for (const n of Array.isArray(st.uses) ? st.uses : []) used.add(n);
    for (const w of st.defs || []) {
      const row = this.claims.find(x => x.id === w.claimId);
      for (const n of Object.keys((row && row.notations) || {})) used.add(n);
    }
    const out = [], seen = new Set();
    const add = (row, own) => {
      for (const [n, x] of Object.entries(row.notations || {})) {
        if ((own || used.has(n)) && !seen.has(n)) { seen.add(n); out.push([n, x, own ? '' : (row.ref || row.short)]); }
      }
    };
    if (c.kind === 'definition') add(c, true);
    for (const row of this.claims) if (row.kind === 'definition' && row.id !== c.id) add(row, false);
    return out;
  }

  definitionsUsed(st) {
    const wants = st.defs || [];
    const d = el('div', 'small defs-used');
    const unsigned = [];
    if (!wants.length) return [d, unsigned];
    d.append('Uses the page\'s definitions: ');
    wants.forEach((w, i) => {
      const row = this.claims.find(x => x.id === w.claimId);
      const view = row && (row.record || {}).definition;
      const ok = view && view.signed && view.signed.statementId === w.statementId;
      if (!ok) unsigned.push(row ? (row.ref || row.short) : (w.ref || '?'));
      if (!row) { d.append(el('span', null, w.ref || 'a definition no longer on the page'), i < wants.length - 1 ? ', ' : ''); return; }
      const a = el('a', 'ref', `${row.ref || row.short}${view && view.name ? ` \`${view.name}\`` : ''}`); a.href = '#';
      a.addEventListener('click', (e) => { e.preventDefault(); this.select(row.id); });
      d.append(a, ok ? ' (signed)' : ' (sign it first)', i < wants.length - 1 ? ', ' : '');
    });
    return [d, unsigned];
  }

  /** The assumptions a statement is under: each by its ref, signed or not, with a tap to set it aside on this row (its
   *  next statement is put under the others only) or take that back; then its drift against the page's
   *  assumptions, as the kernel compared them: what it assumes beyond them (amber), what a step does without (grey). */
  assumptionsUsed(c, st) {
    const d = el('div', 'small assumptions-used');
    const unsigned = [], stale = [];
    const under = st.assumptions || [];
    const aside = c.setAside || [];
    const page = this.claims.filter(x => x.kind === 'assumption');
    if (under.length) {
      d.append('Under the page\'s assumptions: ');
      under.forEach((w, i) => {
        const row = this.claims.find(x => x.id === w.claimId);
        const view = row && (row.record || {}).assumption;
        const ok = view && view.signed && view.signed.statementId === w.statementId;
        // under the row's newest statement, not signed yet: the claim's Sign waits for it
        const waits = !ok && view && view.latest && view.latest.statementId === w.statementId;
        if (!ok) (waits ? unsigned : stale).push(row ? (row.ref || row.short) : (w.ref || '?'));
        const a = el('a', 'ref', row ? (row.ref || row.short) : (w.ref || '?')); a.href = '#';
        if (row) a.addEventListener('click', (e) => { e.preventDefault(); this.select(row.id); });
        d.append(a, ok ? '' : waits ? ' (sign it first)' : ' (no longer as signed: Re-formalize)');
        if (row && provable(c)) {
          const x = el('button', 'link', 'set aside');
          x.title = `state this claim without ${row.ref}: its next formalisation binds and assumes what it needs itself`;
          x.addEventListener('click', () => { x.disabled = true; this.scope(c.id, row.id, true).catch(() => { x.disabled = false; }); });
          d.append(' ', x);
        }
        d.append(i < under.length - 1 ? ', ' : '');
      });
    }
    const out = page.filter(x => aside.includes(x.id));
    if (out.length) {
      d.append(el('br'), 'Set aside on this row: ');
      out.forEach((row, i) => {
        d.append(row.ref || row.short, ' ');
        const x = el('button', 'link', 'take back');
        x.title = `put this claim under ${row.ref} again at its next formalisation`;
        x.addEventListener('click', () => { x.disabled = true; this.scope(c.id, row.id, false).catch(() => { x.disabled = false; }); });
        d.append(x, i < out.length - 1 ? ', ' : '');
      });
      if (out.some(x => under.some(w => w.claimId === x.id))) d.append(el('div', 'ind gap', '⚠ set aside after this statement was written: Re-formalize to state it without'));
    }
    const drift = st.drift;
    for (const it of (drift && drift.items) || []) {
      if (it.what === 'adds') {
        const w = el('div', 'ind gap', `⚠ Assumes \`${it.hyp}\` beyond ${drift.rows.join(', ')}`
          + (it.stronger && it.stronger.length ? `, stronger than ${it.stronger.map(s => s.replace(/: (.*)$/, ': `$1`')).join('; ')}` : '')
          + (it.notCompared ? ' (not compared: Lean could not state the comparison)' : ''));
        d.append(w);
      } else if (it.what === 'leaves out') {
        d.append(el('div', 'small', `ⓘ Does without ${it.ref}'s \`${it.hyp}\`${it.notCompared ? ' (not compared)' : ''}: it assumes less than the page`));
      }
    }
    return [d, unsigned, stale];
  }

  /** A residue's statement: what a row's proof still rests on, derived by code, read back, not
   *  signed; its `proved` says only what its Lean says, and the row it is the residue of is proved from it. */
  residueDetail(c, st) {
    const d = el('div', 'readback');
    const of = this.claims.find(x => x.id === c.residueOf);
    d.append(el('h4', null, `The residue of ${of ? of.ref : 'a row'} · derived by code, not signed`));
    if ((st.underAssumptions || []).length) d.append(el('div', 'small', `Under ${st.underAssumptions.join(', ')}: every leaf assumes exactly what ${st.underAssumptions.join(', ')} assumes`));
    d.append(readbackEl(st.readback, '(no read-back)'));
    d.append(el('div', 'small', `the open leaves of ${of ? of.ref : 'its'} tree, each as it was stated, in one statement; once it is proved, ${of ? of.ref : 'that row'}'s proof is put together from it and certified against ${of ? of.ref : 'its'} own signed statement`));
    d.append(el('h4', null, 'Lean statement, read-only'));
    d.append(el('pre', 'lean', st.lean || ''));
    return d;
  }

  /** An assumption row's binders: read back, signed once, Re-formalize to change what it assumes. */
  assumptionDetail(c, r) {
    const d = el('div', 'readback');
    const st = r.statement;
    const view = r.assumption || {};
    const signed = view.signed && view.signed.statementId === st.id;
    const redoing = (r.requests || []).some(q => q.verb === 'reformalise' && !requestDone(q, r));
    const fixes = (st.vars || []).map(v => `\`${v.name}\``).join(', ');
    d.append(el('h4', null, signed ? `Signed assumption${fixes ? ` fixing ${fixes}` : ''}${r.signature ? ` · ${r.signature.signer}` : ''}${redoing ? ' · being formalised again' : ''}`
      : `What the Lean assumption says${st.version > 1 ? ` · version ${st.version}` : ''}${view.signed ? ' · replaces the signed one once you sign it' : ''}`));
    d.append(readbackEl(st.readback, '(no read-back)'));
    if (st.audit && st.audit.length) {
      const t = el('table', 'audit');
      for (const a of st.audit) { const tr = el('tr'); tr.append(el('td', null, a.notion), inlineEl('td', null, a.meaning)); t.append(tr); }
      d.append(t);
    }
    const users = this.claims.filter(x => (((x.record || {}).statement || {}).assumptions || []).some(w => w.claimId === c.id));
    d.append(el('div', 'small', signed ? (users.length ? `put before the statements of ${users.map(x => x.ref || x.short).join(', ')}` : 'no statement is under it yet')
      : 'once signed, code puts these binders before the theorem of every claim that uses its variables'));
    d.append(el('h4', null, 'Lean binders, read-only'));
    d.append(el('pre', 'lean', st.binders || ''));
    const actions = el('div', 'actions');
    if (!signed) {
      const sign = el('button', 'primary', 'Sign assumption');
      sign.title = 'sign these binders as the page\'s assumption; claims that use its variables are put under it';
      if (redoing) sign.disabled = true;
      sign.addEventListener('click', () => {
        sign.disabled = true;
        this.sign(c.id, st.id).catch((err) => { sign.disabled = false; d.append(el('div', 'ind no', `✗ ${err.message}`)); });
      });
      actions.append(sign);
    }
    const redo = el('button', null, redoing ? 'Re-formalizing…' : 'Re-formalize');
    redo.title = 'write this assumption\'s Lean again, with the notes on this row; statements under the signed one become outdated once the new one is signed';
    if (redoing) redo.disabled = true;
    redo.addEventListener('click', () => {
      redo.disabled = true; redo.textContent = 'Re-formalizing…';
      this.request(c.id, 'reformalise').catch((err) => { redo.disabled = false; redo.textContent = 'Re-formalize'; console.warn('request refused', err.message); });
    });
    actions.append(redo);
    if (!signed && !redoing) actions.append(this.withdrawButton(c, d, 'version', !!view.signed));
    d.append(actions);
    return d;
  }

  /** The read-back of the Lean in textbook notation, the preamble check, and the two taps: sign the statement,
   *  or have it formalised again at another temperature (R-11, R-10). */
  readback(c, st) {
    const d = el('div', 'readback');
    d.append(el('h4', null, 'What the Lean statement says'));
    d.append(readbackEl(st.readback, '(no read-back)'));
    this.appendAudit(d, c, st);
    d.append(preambleIndicator(st));
    const [used, unsigned0] = this.definitionsUsed(st);
    d.append(used);
    const [under, unsignedA, staleA] = this.assumptionsUsed(c, st);
    d.append(under);
    const unsigned = [...unsigned0, ...unsignedA];
    const [offers, waitingOffers] = this.offersBlock(c, st);
    d.append(offers);
    if (st.trivialBy) {                            // a warning before signing, not a gate and not a mark
      d.append(el('div', 'ind gap', `⚠ This follows from its own hypotheses (\`${st.trivialBy}\` closes it): it may say less than the claim.`));
    }
    if (st.pipeline === 'sage') {         // the statement stage, the default (the gear chooses)
      const r = st.rater || {};
      const scores = ['semantic_match', 'exactness', 'naturality', 'descriptive_precision'].filter(k => r[k] != null).map(k => `${k.replace('_', ' ')} ${r[k]}`).join(', ');
      d.append(el('div', 'small', st.fromNote ? 'Written by Sage: the Lean of your note, as it stands'
        : `Written by Sage (Hirtz, Jafarrahmani et al.) in ${st.rounds || '?'} round${st.rounds === 1 ? '' : 's'}${scores ? ` · its Rater: ${scores}` : ''}`));
    }
    for (const g of st.gaps || []) {                // a notion Mathlib has only approximately: seen before signing
      const w = el('div', 'ind gap', '⚠ Not in Mathlib as such: ');
      w.append(inlineEl('span', null, g));
      d.append(w);
    }
    d.append(this.lemmas(c));
    const record = c.record || {};
    const superseded = record.gap && (record.gap.t0 || 0) > (st.t0 || 0);      // a later attempt found nothing; this one is kept
    d.append(el('h4', null, `Lean statement, read-only${st.version > 1 || superseded ? ` · formalisation ${st.version || 1}` : ''}${st.temperature != null ? ` · temperature ${st.temperature}` : ''}${superseded ? ` · kept: attempt ${record.gap.version || '?'} found nothing` : ''}`));
    d.append(el('pre', 'lean', st.lean || ''));
    if (!formalisable(c)) return d;               // an old statement on a definition, a question or a diagram: shown, not signed
    if (tutorDerived(c)) {                        // the Critic reads it in place of a signature (R-153): nothing to sign here
      d.append(el('p', 'small', 'Not signed: the Critic reads this Lean against the tutor\'s words, and the prover proves it from the tutor\'s proof.'));
      const ck = (record.checks || []).filter(k => k.stage === 'statement' && k.statementId === st.id).slice(-1)[0];
      if (ck) d.append(inlineEl('div', `small check ${ck.agree ? 'agrees' : 'objects'}`,
        `${ck.agree ? 'Critic agrees with self-signed tutor claim' : 'Critic rejects self-signed tutor claim'}${ck.why ? `: ${ck.why}` : ''}`));
      return d;
    }
    const again = (record.requests || []).some(r => r.verb === 'reformalise' && !requestDone(r, record));
    const actions = el('div', 'actions');
    const sign = el('button', 'primary', 'Sign and freeze statement');
    const signProve = el('button', 'primary', 'Sign and prove');      // the signature ends Formalise; Prove follows at once
    signProve.title = 'sign and freeze the statement, then start the proof search';
    const redo = el('button', null, again ? 'Re-formalizing…' : 'Re-formalize');
    redo.title = 'formalise the claim again, at another temperature; the statement shown is replaced';
    if (again) { sign.disabled = true; signProve.disabled = true; redo.disabled = true; }
    if (unsigned.length) {                       // gate 3: signed only on signed definitions; the server refuses it otherwise
      for (const b of [sign, signProve]) { b.disabled = true; b.title = `waits for the signature of ${unsigned.join(', ')}`; }
    }
    if (staleA.length) {
      for (const b of [sign, signProve]) { b.disabled = true; b.title = `under ${staleA.join(', ')} as it no longer stands: Re-formalize`; }
    }
    if (waitingOffers.length) {                  // an offer: signed only once its change is accepted
      for (const b of [sign, signProve]) { b.disabled = true; b.title = `after the change of ${waitingOffers.join(', ')} is accepted`; }
    }
    if (record.held && !this.reviewing) {         // a statement that uses a changing name joins the change
      for (const b of [sign, signProve]) { b.disabled = true; b.title = 'it uses a definition whose change is pending: it is signed in the review (Revise)'; }
      d.append(el('div', 'small', 'This statement uses a definition whose change is pending: it joins the change, and is signed in its review.'));
    }
    for (const [b, prove] of [[sign, false], [signProve, true]]) b.addEventListener('click', () => {
      sign.disabled = true; signProve.disabled = true; redo.disabled = true;
      this.sign(c.id, st.id, prove).catch((err) => { sign.disabled = false; signProve.disabled = false; redo.disabled = false; console.warn('signature refused', err.message); });
    });
    redo.addEventListener('click', () => {
      sign.disabled = true; redo.disabled = true; redo.textContent = 'Re-formalizing…';
      this.request(c.id, 'reformalise').catch((err) => { sign.disabled = false; redo.disabled = false; redo.textContent = 'Re-formalize'; console.warn('request refused', err.message); });
    });
    actions.append(sign, signProve, redo);
    if (c.signedStatementId !== st.id && !again) actions.append(this.withdrawButton(c, d, 'statement', !!c.signedStatementId));
    d.append(actions);
    if (waitingOffers.length) {
      d.append(el('div', 'ind gap waits', `This statement uses the proposed change of ${waitingOffers.join(' and ')}: review it above, or Re-formalize it on the page's definitions as they stand.`));
    }
    if (unsigned.length) {                       // said beside the buttons, not only in their title: a pen shows no title
      const proposed = new Set(this.claims.filter(x => x.proposedWith === c.id).map(x => x.ref || x.short));
      const w = el('div', 'ind gap waits', `Waits for the signature of ${unsigned.join(', ')}${unsigned.every(u => proposed.has(u)) ? ': proposed with this statement, below' : ''}.`);
      d.append(w);
    }
    if (staleA.length) d.append(el('div', 'ind gap waits', `Under ${staleA.join(', ')} as it no longer stands: Re-formalize this statement.`));
    d.append(this.proposedDefinitions(c));
    d.append(el('div', 'small', 'Signing freezes the statement; no proof search starts before that, and every proof the kernel accepts is compared with the frozen statement before a mark appears (R-10, R-14). If the statement is not what the ink means, change the ink and lasso it again, or re-formalize.'));
    return d;
  }
}
