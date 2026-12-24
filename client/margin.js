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
import { fetchedPre, folds } from './fold.js';
import { leanBox, sheetEl } from './lean.js';
import { lessonOf, lessonPlan, lessonText } from './tutor-lesson.js';
import { checkedBlock } from './chair.js';
import { draftBlock, evidenceBlock, lookupsBlock, outdatedFold, outdatedWords, partHead, replyBlock, senseNote, shelfNote } from './reply.js';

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

// A row's kind as the head of its unfolded section names it: "Claim c2.", "Definition d1."
const KIND_NAME = { claim: 'Claim', definition: 'Definition', assumption: 'Assumption', question: 'Question', example: 'Example',
  note: 'Note', diagram: 'Figure', exercise: 'Exercise', syllabus: 'Syllabus', other: 'Ink', computation: 'Computation', report: 'Report' };

/** One short phrase on where a row stands, at the right of its folded line: its mark, else how far its work has come
 *  ("awaits signature", "signed", "ideas", "quick answer"). A mark is the fold's (R-28); the phrase only says it. */
/** A row the Librarian's find became (R-66): its folded phrase says its words are from the literature, and from what
 *  kind of source, so that the passage, first in its sources once unfolded, is not taken for the row's own. */
export function literatureWords(c) {
  if (c.proposedBy !== 'librarian') return null;
  const src = ((c.record || {}).citations || []).find(x => x.fromCitationId);
  if (!src) return null;
  const from = src.sourceKind === 'reference' ? 'a reference entry' : src.sourceKind === 'public-domain' ? 'an old work'
    : src.paperRef ? 'a paper on this page' : 'arXiv';
  return `known · ${src.typeset ? 'typeset from' : 'from'} ${from}`;
}

export function stateWords(c, tutoring = false) {
  const r = c.record || {};
  const marks = c.marks || [];
  const kind = c.kind || 'claim';
  if (r.fault) return 'failed';
  if (kind === 'report') return r.report ? (r.report.chars ? VERDICT_WORDS[r.report.verdict] || 'no verdict' : 'no report') : 'at work';
  if (c.outdated) return `${c.outdated.mark}, out of date`;
  if (marks.includes('proved') && marks.includes('known')) return 'known · proved';
  // a trivial statement (R-293) says so beside its mark and its signature
  const trivial = (r.statement || {}).trivial && (r.statement || {}).id === c.statementId ? 'trivial · ' : '';
  if (trivial && marks.includes('proved')) return 'proved · trivial';
  for (const m of ['proved', 'refuted', 'answered']) if (marks.includes(m)) return m;
  if (marks.includes('known')) return c.knownPreprint ? 'known · preprint' : literatureWords(c) || 'known';
  if (kind === 'note' && c.editing) return editingWords(c.editing);
  if (kind === 'note') return 'note';
  if (kind === 'diagram') return c.figureId ? 'figure' : 'drawing';
  if (kind === 'syllabus') return `${(c.sections || []).length} sections`;
  if (kind === 'exercise') {
    const n = (r.brief || []).length;
    return n ? `your answer · ${n} note${n === 1 ? '' : 's'}` : 'not answered';
  }
  if ((r.stale || []).length) return 'statement out of date';
  if (r.statement && c.signedStatementId !== c.statementId && !(c.residueOf && c.residueStatementId === c.statementId)) {
    return tutorDerived(c) ? 'read by the Critic' : `${trivial}awaits signature`;
  }
  if (c.signedStatementId) {
    const s = r.search || {};
    return trivial ? `${trivial}signed` : s.status && provable(c) ? `signed · search ${s.status}` : 'signed';
  }
  if (r.gap && !r.statement) return 'not formalised';
  const answers = r.answers || [];
  const a = answers.find(x => x.id === r.selected) || answers[answers.length - 1] || (r.replies || {}).answer || (r.replies || {}).ideas;
  if (a) {
    if (a.mode === 'ideas') return 'ideas';
    // never `answered`, which is a mark's word (invariant 2)
    return { answered: a.stage === 'quick' ? 'quick answer' : 'answer', unanswered: 'not answered', 'ill-posed': 'ill-posed' }[a.outcome] || 'answer';
  }
  if (tutoring && c.proposedBy === 'chair') return 'the tutor’s';
  return provable(c) ? 'open' : '';
}

/** A declaration's name as a link to its page in the Mathlib documentation, which finds Mathlib's, Lean's, Std's and
 *  Batteries' declarations by name. The mathematician's own tap in their own browser, in a tab of its own. */
export function docLink(name) {
  const a = el('a', 'doc-link');
  a.href = `https://leanprover-community.github.io/mathlib4_docs/find/?pattern=${encodeURIComponent(name)}#doc`;
  a.target = '_blank'; a.rel = 'noopener noreferrer';
  a.append(el('code', null, name));
  return a;
}

/** Where a row came from, in one line: "a step of the Genius's answer to q1, remembered", "found for c6", "read from
 *  your ink". `rows` are the page's rows, to name the row it came from. */
export function originWords(c, rows, tutoring = false) {
  const ref = (id) => { const x = (rows || []).find(y => y.id === id); return x ? x.ref : null; };
  const answerOf = (replyId) => {
    const x = (rows || []).find(y => y.id !== c.id && (((y.record || {}).answers || []).some(a => a.id === replyId)
      || Object.values((y.record || {}).replies || {}).some(a => a && a.id === replyId)));
    return x ? x.ref : null;
  };
  const by = c.adoptedBy ? `, adopted by ${c.adoptedBy}` : '';
  if (c.helper) return `a helper of ${ref(c.helper) || 'a row'}, from its stuck search's plan`;
  if (c.residueOf) return `the residue of ${ref(c.residueOf) || 'a row'}: what its tree left open, derived by code`;
  if (c.answerOf) return `the answer to ${ref(c.answerOf) || 'a question'}, formalised`;
  if (c.reformulates) return `formalised again from ${ref(c.reformulates) || 'a refuted row'}`;
  if (c.figureId) return `drawn by the ${c.proposedBy === 'genius' ? 'Genius' : 'Experimenter'}${c.from && ref(c.from) ? ` for ${ref(c.from)}` : ''}, as ink on the sheet`;
  if (c.replyId && (c.proposedBy === 'genius' || c.proposedBy === 'critic')) {
    const of = answerOf(c.replyId);
    const whose = c.proposedBy === 'critic' ? 'the Critic’s attack' : 'the Genius’s answer';
    const further = /^f[a-z]$/.test(String(c.item || ''));      // a further idea is item 'fa', 'fb'; a step 's1'
    return `${further ? 'an idea not asked, of' : 'a step of'} ${whose}${of ? ` to ${of}` : ''}${c.label ? `, ${c.label}` : ''}${by}`;
  }
  if (c.proposedBy === 'librarian') {
    const of = (rows || []).find(y => ((y.record || {}).literature || []).some(l => (l.rows || []).some(x => x.claimId === c.id)));
    return `from the literature, as its source states it${of ? `, found for ${of.ref}` : ''}`;
  }
  if (c.proposedBy === 'chair') return tutoring ? 'written by the tutor' : 'written by the Chair, as asked';
  if (c.proposedWith) return `proposed with ${ref(c.proposedWith) || 'a statement'} by the statement stage`;
  return 'read from your ink';
}

/** The verbs a claim offers, from its record, without the retired ones and, for a kind that is not formalised, the formal ones. */
export function offeredVerbs(claim) {
  if (claim.kind === 'note' || claim.kind === 'syllabus' || claim.kind === 'report') return [];   // a note steers, a syllabus is tapped by section; a report's own verbs are its detail's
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

/** One swatch per mark, drawn as in the specification's mockups; a mark not final yet is dashed: proved without its
 *  breakdown (R-8), or before its certificate (R-272, an answered exercise too); a `known` from a preprint is dashed
 *  with "(preprint)" beside it. */
export function swatches(marks, complete = true, preprint = false) {
  const frag = document.createDocumentFragment();
  for (const m of marks || []) {
    const i = el('i', `mk ${MARK_CLASS[m] || 'o'}`);
    if (complete === false && (m === 'proved' || m === 'refuted' || m === 'answered')) {
      i.classList.add('incomplete'); i.title = `${m} · not final yet: the small print says what is pending`;
    }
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
const KIND_ICON = { note: '📝', definition: 'def', assumption: 'hyp', question: '?', example: 'e.g', diagram: '📐', syllabus: '§', exercise: 'ex',
  report: '\u{1F50E}' };      // 🔎, a research task's report (R-288), written as an escape: the module is loaded with no charset

/** A research report's text along its own headings (R-288): the text before the first heading, its verdict line left
 *  out (the row says the verdict in words), and its sections at the top level of its headings, `##` where it has any,
 *  else `###`; the list of sources last, as the report's own last part. */
export function reportSections(text) {
  const src = String(text || '');
  const level = /^##[ \t]+\S/m.test(src) ? 2 : /^###[ \t]+\S/m.test(src) ? 3 : 0;
  if (!level) return { lead: src.replace(/^\W*verdict:.*$/im, '').trim(), sections: [] };
  const head = new RegExp(`^#{${level}}[ \\t]+(.*)$`, 'gm');
  const marks = [...src.matchAll(head)];
  const sections = marks.map((m, i) => ({ head: m[1].trim(), body: src.slice(m.index + m[0].length, i + 1 < marks.length ? marks[i + 1].index : src.length).trim() }));
  const listing = (h) => ['sources', 'references'].includes(h.toLowerCase().replace(/[:.]$/, ''));
  return { lead: src.slice(0, marks[0].index).replace(/^\W*verdict:.*$/im, '').trim(),
    sections: [...sections.filter(x => !listing(x.head)), ...sections.filter(x => listing(x.head))] };
}

/** A report whose sections each fold: one longer than this many characters, with more than one section (R-288). */
export const LONG_REPORT = 1500;

/** A research report's verdict in words (server/report_rows.VERDICT_WORDS): what was found, never a mark. */
const VERDICT_WORDS = { stated: 'stated in a work', related: 'related works', 'not found': 'nothing found' };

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

/** A row proved, dashed, whose certificate check ended without a verdict (R-272): what the warning sign says, whole. */
export function gaveUpWords(gave, exercise = false) {
  const again = `${exercise ? 'Check answer' : 'Prove'} checks it again here.`;
  if (gave.kind !== 'runtime') return `The certificate check could not run: ${gave.why || 'the kernel did not answer'}. The proof compiled, but it is not certified. ${again}`;
  return 'The certificate check needs more time or memory than this machine has. The proof compiled, but it is not certified. '
    + `Check it on a machine with more RAM: save the page's archive and run ./stevinctl recheck <archive.zip> --all there. ${again}`;
}

/** Where a pending certificate check stands (R-292): how many jobs are before it, or that it runs; '' when not known. */
export function checkWords(check) {
  if (!check) return '';
  const n = Number(check.jobs || 0) + Number(check.checks || 0);
  const now = check.state === 'running' ? 'running' : n ? `waiting, ${n} job${n === 1 ? '' : 's'} before it` : 'waiting for Lean to be free';
  return `${now}${check.second ? ' · second try, one kernel at a time' : ''}`;
}

/** What its proof is waiting for, or stopped on, of a row's record; null for a row without such a proof. */
const gaveUp = (claim) => { const ce = (claim.record || {}).certificate; return ce && ce.pending && ce.gaveUp ? ce.gaveUp : null; };

/** The marker at the head of a row: the swatches for a claim, the kind's icon for the rest. */
/** A row proved or refuted under definitions the page has replaced since: its old mark hatched, with ⟳. It
 *  is `open` for the page as it now means; the old result is its evidence, and Bring up to date proves it again. */
export function outdatedSwatch(was) {
  const i = el('i', `mk was ${MARK_CLASS[was.mark] || 'o'}`);
  i.title = `${was.mark} under ${was.under.map(u => `${u.ref} (${u.why})`).join(', ')}: out of date · Bring up to date`;
  return i;
}

/** Where an editing note stands (R-282), in a phrase: applied in its section, being written, or not applied. */
export function editingWords(e) {
  if (e.section) return `wrote ${e.section}`;
  if (e.refused) return 'not applied';
  if (e.shadowed) return `rows in ${e.shadowed}`;
  return 'being written';
}

export function marker(claim) {
  if (claim.kind === 'note' && claim.editing && (claim.editing.refused || claim.editing.shadowed) && !(claim.record && claim.record.fault)) {
    const frag = document.createDocumentFragment();          // an editing note not applied: the warning sign, then the note's icon
    frag.append(warnIcon(claim.editing.refused || `its rows are in ${claim.editing.shadowed} now`), KIND_ICON.note);
    return frag;
  }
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
  const gave = gaveUp(claim);
  if (gave) {
    const frag = document.createDocumentFragment();          // its mark stays, dashed, the warning sign before it
    frag.append(warnIcon(gaveUpWords(gave, claim.kind === 'exercise')), swatches((claim.marks || []).filter(m => m !== 'open'), claim.complete, claim.knownPreprint));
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
  if (!waits.length) return '';
  return waits.length === 1 && waits[0] === (claim.ref || 'this row') ? 'Prove is available once the statement below is signed'
    : `Prove is available once ${waits.join(' and ')} ${waits.length === 1 ? 'is' : 'are'} signed`;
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

/** A research task's report (agents/research.py), Markdown as its loop writes it: read by the prose renderer every agent's
 *  prose goes through (R-287), the Chair's included, so that it reads the same wherever it is shown. */
export function reportEl(text) {
  return proseEl('div', 'report', String(text ?? ''));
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
    if (b.disabled && !working && (v === 'prove' || held) && b.title) whys.push(/^[A-Z]/.test(b.title) ? b.title : `${VERB_LABEL[v] || v}: ${b.title}`);
  }
  if (whys.length) for (const w of [...new Set(whys)]) row.append(el('div', 'note waits', w));
  const notInCut = asked.filter(r => !WORKED_VERBS.includes(r.verb)).map(r => r.verb);
  if (notInCut.length) row.append(el('span', 'note', `${[...new Set(notInCut)].join(', ')}: recorded · not in this cut`));
  return row;
}

/** The margin's order after a drag (R-280): the rows no section holds in their new order (`moved`), each in a place one
 *  of them held before, and the rows a section holds where they stood, so that a section removed later gives its rows
 *  back to the places they had. */
export function orderAfterDrag(before, placed, moved) {
  let i = 0;
  return before.map(k => placed.has(k) ? k : moved[i++]);
}

/** The rows in the margin's order, each note of the mathematician's moved to right after the row it is about (the
 *  first row it names); such a note carries `after`, the key of that row. A note about the whole page, or about a row
 *  not in the margin, stays where its ink puts it. */
export function notesAfter(rows) {
  const byRef = new Map(rows.filter(r => r.claim && r.claim.ref && r.claim.kind !== 'note').map(r => [r.claim.ref, r]));
  const target = (r) => {
    // an editing note names the rows it arranges: it stands in its section's foot, or among the unplaced rows (R-282)
    const to = r.claim && r.claim.kind === 'note' && !r.claim.editing && Array.isArray(r.claim.appliesTo) ? r.claim.appliesTo[0] : null;
    return to && byRef.has(to) ? byRef.get(to).key : null;
  };
  const notes = new Map();
  const main = [];
  for (const r of rows) {
    const t = target(r);
    if (t) { if (!notes.has(t)) notes.set(t, []); notes.get(t).push({ ...r, after: t }); } else main.push(r);
  }
  return main.flatMap(r => [r, ...(notes.get(r.key) || [])]);
}

/** A research task's report (R-288) placed right after the row it was asked on and that row's notes, the reports on
 *  one row in the order they were written; a report whose row is no longer in the margin stands last. A report has no
 *  ink, so the ink's order cannot place it. */
export function reportsAfter(rows, reports) {
  const on = new Map();
  for (const c of [...reports].sort((a, b) => (a.seq || 0) - (b.seq || 0))) {
    const k = rows.some(r => r.key === c.reportOf) ? c.reportOf : '';
    if (!on.has(k)) on.set(k, []);
    on.get(k).push({ key: c.id, claim: c, y: Infinity });
  }
  const out = [];
  rows.forEach((r, i) => {
    out.push(r);
    const base = r.after || r.key, next = rows[i + 1];
    if (!(next && next.after === base)) out.push(...(on.get(base) || []));
  });
  return [...out, ...(on.get('') || [])];
}

/** A node's state as a stage's dot (R-292). */
const NODE_DOT = { closed: 'done', unused: 'none', planned: 'waiting', stated: 'waiting', attacking: 'running', restating: 'running', planning: 'running',
  searching: 'running', open: 'failed', false: 'failed', dead: 'failed', superseded: 'none', stopped: 'stopped', residue: 'stopped' };

/** Seconds in words, as the rows say them: "0.9 s", "54 s", "8 min 19 s", "1 h 2 min". */
export function duration(s) {
  if (s == null || Number.isNaN(Number(s))) return '';
  s = Number(s);
  if (s < 10) return `${s.toFixed(1)}\u00a0s`;
  s = Math.round(s);
  if (s < 60) return `${s}\u00a0s`;
  if (s < 3600) return `${Math.floor(s / 60)}\u00a0min ${s % 60}\u00a0s`;
  return `${Math.floor(s / 3600)}\u00a0h ${Math.floor(s / 60) % 60}\u00a0min`;
}

/** A stage's numbers, right-aligned on its line: time, cost, calls; what is not known is left out. */
export function stageMeta(seconds, cost, calls) {
  return [duration(seconds), cost != null ? `$${Number(cost).toFixed(cost >= 1 ? 2 : 3)}` : '', calls ? `${calls} call${calls === 1 ? '' : 's'}` : '']
    .filter(Boolean).join(' · ');
}

/** The Formaliser's tasks (agents/work.py, R-291), as the overview names them. */
const WORK_TASK = { formalise: 'Formalisation', closing: 'Already in Mathlib?', deciding: 'Decided by computation?',
  page: 'Proved on this page?', computed: 'Computed proof', proof: 'Proof search', negation: 'Search on the negation',
  plan: 'Proof plan' };
/** The stages of the Genius's answer job (R-294), each named with whose it is when it is not the Genius's own. */
const GENIUS_STAGE = { quick: 'Quick answer', 'quick-check': 'Critic\'s quick reading', draft: 'Draft', lookup: 'Librarian: remembered steps',
  refute: 'Critic\'s refutation plan', test: 'Experimenter\'s test', reading: 'Critic\'s reading', revision: 'Revision' };

/** A stage of the Genius's job in words: its round, then what came of it, or why it stopped. */
export function geniusWords(t) {
  const parts = [];
  if ((t.task === 'reading' || t.task === 'revision') && t.round) parts.push(`round ${t.round} of ${t.rounds || '?'}`);
  else if (t.task === 'lookup' && t.round > 1) parts.push(`after revision ${t.round - 1}`);
  if (t.state === 'stopped') parts.push(t.reason || 'stopped');
  if (t.state === 'running' && t.stage) parts.push(t.stage);
  if (t.outcome) parts.push(t.outcome);
  return parts.join(' · ');
}

const WORK_STATE = { waiting: 'waits', running: 'running', done: 'done', failed: 'failed', stopped: 'stopped' };

/** Sage's stages (agents/sage.py) and what each does, in a few words. */
const SAGE_DOES = { Distiller: 'reads the claim and the rows it uses', Preprocessor: 'restates it, every notion spelled out',
  Formalizer: 'writes the Lean statement', Formatter: 'tidies the Lean' };

/** The formalisation's stages as lines (R-292): { name, what, state, seconds }, a Sage round on one line with its
 *  verdict, each line's seconds up to the next one (the last up to `end`, a t0, or none while it runs). */
export function formaliseSteps(steps, end = null) {
  const lines = [];
  const rounds = new Map();
  for (const x of steps || []) {
    const s = String(x.stage || '');
    let m;
    if ((m = /^Sage: the (\w+)/.exec(s))) lines.push({ name: m[1], what: SAGE_DOES[m[1]] || '', t0: x.t0 });
    else if ((m = /^Sage: round (\d+) of \d+(?:, the (\w+)|: (.*))$/.exec(s))) {
      let r = rounds.get(m[1]);
      if (!r) { r = { name: `Round ${m[1]}`, what: 'the Verifier compiles it, the Rater reads it', t0: x.t0, round: true }; rounds.set(m[1], r); lines.push(r); }
      if (m[2] === 'Corrector') r.corrected = true;
      if (m[3]) r.verdict = m[3];
    } else if (/^compiling |^asking the model/.test(s)) continue;     // inside a round, or the start of Sage
    else if (/^is this trivial\?/.test(s)) lines.push({ name: 'Trivial?', what: 'asked once before Sage; Lean must agree', t0: x.t0 });
    else if (/^looking for this in Mathlib/.test(s)) lines.push({ name: 'Mathlib', what: 'the names near the claim, looked up', t0: x.t0 });
    else if (/^reading the Lean back/.test(s)) lines.push({ name: 'Read back', what: 'the Lean said again in words; frozen as a kernel challenge', t0: x.t0 });
    else lines.push({ name: s.replace(/^Sage: /, ''), what: '', t0: x.t0 });
  }
  lines.forEach((l, i) => {
    const next = i + 1 < lines.length ? lines[i + 1].t0 : end;
    l.seconds = next != null && l.t0 != null ? Math.max(0, (next - l.t0) / 1000) : null;
    l.state = next == null ? 'running' : l.round && l.verdict && !/^compiled; the Rater: passes/.test(l.verdict) ? 'failed' : 'done';
    if (l.round && l.verdict) l.what = l.verdict + (l.corrected ? ' → the Corrector rewrote it' : '');
  });
  return lines;
}

/** Why a formalisation took the rounds it took, in a few words: "Sage, 5 rounds · 4 refused as trivially true". */
export function roundsWords(lines) {
  const rounds = lines.filter(l => l.round);
  if (rounds.length < 2) return '';
  const why = new Map();
  for (const r of rounds.filter(r => r.state === 'failed')) {
    const k = r.verdict.replace(/ \(.*?\)/, '').replace(/; the Rater: passes$/, '').replace(/^does not compile: .*/, 'did not compile')
      .replace(/^compiled; the Rater objects: .*/, 'objected to by the Rater');
    why.set(k, (why.get(k) || 0) + 1);
  }
  return [`Sage, ${rounds.length} rounds`, ...[...why].map(([k, n]) => `${n} ${k}`)].join(' · ');
}

/** What one task of the Formaliser's work says, in words: its stage, its numbers, how it ended. */
export function workWords(t, { seconds = true } = {}) {
  const secs = t.seconds != null ? `${t.seconds < 10 ? Number(t.seconds).toFixed(1) : Math.round(t.seconds)}\u00a0s` : null;
  const parts = [];
  if (t.state === 'waiting') parts.push(t.until ? `starts ${t.until}` : 'not started yet');
  if (t.state === 'stopped') parts.push(t.reason || 'stopped');
  if (t.task === 'proof' && t.context) parts.push(`context ${t.context} of ${t.contexts}`);
  if ((t.task === 'proof' || t.task === 'negation') && t.state !== 'waiting' && t.turn != null && t.of) parts.push(t.turn ? `turn ${t.turn} of ${t.of}` : `starting, ${t.of} turns`);
  if (t.task === 'negation' && t.reason && t.state !== 'stopped') parts.push(`started ${/^(from|after|the)/.test(t.reason) ? '' : 'because '}${t.reason}`);
  if (t.task === 'computed') {
    if (t.asks) parts.push(`outline asked ${t.asks} time${t.asks === 1 ? '' : 's'}`);
    if (t.holes) parts.push(t.open != null ? `${t.holes - t.open} of ${t.holes} steps closed by code` : `${t.holes} steps`);
    if (t.stubbed) parts.push(`${t.stubbed} step${t.stubbed === 1 ? '' : 's'} Lean refused made open for code`);
    if (t.rungs) parts.push(`${t.rungs} step${t.rungs === 1 ? '' : 's'} closed from the hypotheses`);
  }
  if (t.state === 'running' && t.stage && t.stage !== 'begun') parts.push(t.stage);
  if (t.state === 'running' && t.stage === 'begun') parts.push('starting');
  if (t.state === 'running' && t.note && (t.task === 'proof' || t.task === 'negation')) parts.push(`the kernel: ${t.note}`);
  if (t.outcome) parts.push(t.outcome);
  if (t.state !== 'running' && t.note && t.task === 'formalise') parts.push(t.note);
  if (seconds && t.state !== 'running' && secs) parts.push(secs);
  return parts.filter(Boolean).join(' · ');
}

/** Which task found the answer, in words for the overview's folded line, or null. */
/** A formalisation's outcome as it reads now: once its statement is signed, "awaits signature" gives way to "signed",
 *  on the task's line and in the folded heading alike. */
export function statedWords(what, signed) {
  if (signed) return what.replace(/;? ?the (statement|definition|assumption) awaits signature$/, '').replace(/^$/, 'stated') + ' and signed';
  return /^the statement awaits signature$/.test(what) ? 'stated; awaits signature' : what;
}

export function workWon(tasks) {
  const done = (k) => tasks.find(t => t.task === k && t.state === 'done' && t.outcome);
  const secs = (t) => (t && t.seconds != null ? ` in ${Math.round(t.seconds)} s` : '');
  const neg = done('negation');
  if (neg && /negation is proved/.test(neg.outcome)) return 'refuted: the search on the negation proved it false';
  const c = done('computed');
  if (c && /^proved/.test(c.outcome)) return `proved by the computed proof${secs(c)}`;
  const d = done('deciding');
  if (d && /^trivial: proved/.test(d.outcome)) return d.outcome;       // the trivial step's statement (R-293)
  if (d && /^decided/.test(d.outcome)) return `${d.outcome}, as stated`;
  const m = done('closing');
  if (m && /^closed by/.test(m.outcome)) return `Mathlib has it: ${m.outcome}`;
  const pg = done('page');
  if (pg && /^(proved|follows)/.test(pg.outcome)) return pg.outcome;
  const pl = done('plan');
  if (pl && /^proved/.test(pl.outcome)) return pl.outcome;
  const pr = tasks.find(t => t.task === 'proof');
  if (pr && pr.state === 'done' && /found/.test(pr.outcome || '')) return 'proved by the proof search';
  return null;
}

export class Margin {
  /**
   * list: the <ul> of claims; questions: the block above it for questions on lassoed ink.
   * send(ev) sends an event and resolves on the ack; strokes() is the live stroke map (id -> {bbox});
   * onReveal(strokeIds) lights the ink and brings it into view.
   */
  constructor(list, questions, { send, author, board, page, strokes, onReveal, onExpand, pendingRegions, onForget, onWithdraw, onOrder, onAdopt, onSay, onCopy, onSection,
    thread, onProposal, onStop }) {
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
    this.onSay = onSay || (() => {});       // a syllabus section tapped, or the learner's line: a message of the lesson
    this.thread = thread || (() => []);     // the page's conversation, on a tutor page the lesson's sections' text (R-283)
    this.onProposal = onProposal || (() => {});   // the tutor's next step, tapped
    this.onStop = onStop || (() => {});     // the tutor's turn stopped from the section being taught
    this.lessonInput = el('textarea', 'lesson-input');
    this.lessonInput.rows = 2;
    this.lessonInput.placeholder = 'Answer the tutor, or tell it: go on, slower, an example (Enter sends, Shift+Enter a new line)';
    this.lessonInput.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
      e.preventDefault();
      const text = this.lessonInput.value.trim();
      if (!text) return;
      this.lessonInput.value = '';
      Promise.resolve(this.onSay(text)).catch(() => { this.lessonInput.value = text; });
    });
    for (const t of ['pointerdown', 'pointerup', 'click']) this.lessonInput.addEventListener(t, (e) => e.stopPropagation());
    setInterval(() => this.lessonSeconds(), 1000);
    this.onSection = onSection || (() => {});   // a section removed by its button (its id, or the editing notes forgotten): recorded for undo
    this.sections = [];
    this.fold = { claims: [], recognitions: [], regions: [], order: [] };   // the last fold as sent, refiltered when ink changes
    this.selected = null;
    this.openNodes = new Set();     // tree nodes (and groups) open in a row's detail: every event re-renders it
    this.nodeFiles = new Map();     // a node's last prover file by event id, fetched once
    this.folds = folds(this.openNodes);   // every fold of a row's section, kept open or shut across re-renders
    this.fetched = new Map();       // prompts and programs fetched from the record when their fold opened
    this.viewed = new Map();        // claimId -> the answer shown in its tabs, when not the selected one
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
    // a report at work shows its task's count too
    for (const r of this.list.querySelectorAll(`li[data-of="${CSS.escape(ev.claimId)}"] > .live-slot .live-counts`)) {
      r.replaceChildren(...[this.liveEl(ev.claimId)].filter(Boolean));
    }
    const li = this.list.querySelector(`li[data-id="${CSS.escape(ev.claimId)}"]`);
    let slot = li && li.querySelector(':scope > .live-slot');
    if (!slot && li && calls.size) {             // a job the fold does not show yet: its line under the row's
      slot = this.liveSlot(ev.claimId);
      const d = li.querySelector(':scope > .detail');
      if (d) d.before(slot); else li.append(slot);
    }
    const counts = slot && slot.querySelector('.live-counts');
    if (counts) counts.replaceChildren(...[this.liveEl(ev.claimId)].filter(Boolean));
    // the call on its task's line of the Formaliser's work (R-291)
    if (li) for (const w of li.querySelectorAll('.work-live[data-task]')) w.textContent = this.taskLive(ev.claimId, w.dataset.task);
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
  liveSlot(claimId, stop = null) {
    const slot = el('div', 'live-slot');
    const counts = el('span', 'live-counts');
    const live = this.liveEl(claimId);
    if (live) counts.append(live);
    slot.append(stop || this.rowStop(claimId), ' ', counts);
    return slot;
  }

  /** A report at work: its Stop cancels its own task, the Research tap it is, and nothing else on the row it was asked on. */
  reportStop(c) {
    const stop = el('button', 'stop row-stop', 'Stop');
    stop.title = 'stop this research task; it then leaves no report';
    stop.addEventListener('click', (e) => {
      e.stopPropagation(); stop.disabled = true;
      this.request(c.reportOf, 'research', { stop: true, cancels: c.id })
        .catch((err) => { stop.disabled = false; stop.textContent = 'Stop refused'; stop.title = `the server refused the stop: ${err.message || err}`; });
    });
    return stop;
  }

  /** The model calls at work on one of the Formaliser's tasks of a row, as words ("writing · 67k tokens · 4 min 46 s"),
   *  or ''. From the live counts (`ticker`, never logged), which say their task (R-291). */
  taskLive(claimId, task) {
    const now = Date.now();
    const calls = [...(this.ticks.get(claimId) || new Map()).values()].filter(t => t.task === task && !t.final && now - t.at <= 15000);
    if (!calls.length) return '';
    const k = (n) => (n = Math.round(n)) >= 999500 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);
    const s = Math.round(Math.max(...calls.map(t => t.seconds || 0)));
    const time = s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
    const out = calls.reduce((a, t) => a + Number(t.thinking || 0) + Number(t.answer || 0), 0);
    return ` · the model is writing: ${k(out)} tokens in ${time}${calls.length > 1 ? ` (${calls.length} calls)` : ''}`;
  }

  /** A definition's or an assumption's formalisation, task by task (R-291): what a claim's proof part shows, for a row
   *  that is stated and never proved. */
  formalisingPart(c) {
    const p = this.partEl('formalising');
    if ((c.record || {}).work && (c.kind === 'definition' || c.kind === 'assumption')) p.append(this.workBlock(c));
    return p;
  }

  /** The Formaliser's work on a row (R-291): one line a task, in the order they began, saying whether it waits (for what),
   *  runs, ended (how), failed or was stopped (by what); a running task's model call live on its line. Open while the row
   *  is neither proved nor refuted, a Stop included; folded once it is, drawn dashed included. A definition or an
   *  assumption: open until its Lean is stated. */
  workBlock(c) {
    const r = c.record || {};
    const marks = c.marks || [];
    const tasks = r.work || [];
    const rows = this.stages(c);
    // a claim's answer is its proof or refutation; a definition's or an assumption's is its Lean, stated
    const stated = tasks.find(t => t.task === 'formalise' && t.state === 'done');
    const decided = provable(c) ? marks.includes('proved') || marks.includes('refuted') : !!stated;
    const head = [el('b', 'lh', "The Formaliser's work")];
    const ce = r.certificate;
    const won = provable(c) ? workWon(tasks) || (decided && ce ? (marks.includes('refuted') ? 'refuted by Lean\'s kernel' : 'proved by Lean\'s kernel') : null)
      : stated && stated.outcome && statedWords(stated.outcome, c.signedStatementId && r.statement && c.signedStatementId === r.statement.id);
    if (decided && won) head.push(' · ', inlineEl('span', '', won));
    else if (tasks.some(t => t.state === 'running')) head.push(' · at work');
    else {
      // what stopped the work: a running task's reason ("stopped by the row's Stop", "stopped: the driver ended")
      const why = tasks.find(t => t.state === 'stopped' && t.reason && !/^never started/.test(t.reason));
      const failed = tasks.find(t => t.state === 'failed');
      if (why) head.push(' · ', why.reason); else if (failed && !decided) head.push(' · failed');
    }
    if (decided && ce && provable(c)) head.push(ce.gaveUp ? ' · not certified' : ce.pending ? (ce.check ? ` · certificate check ${checkWords(ce.check)}` : ' · certificate pending') : ' · certificate accepted');
    const n = rows.filter(x => x.task !== 'certificate' && x.task !== 'rejected').length;
    if (tasks.length) head.push(` · ${n} task${n === 1 ? '' : 's'}`);
    // the key says decided or not: a fold the mathematician opened stays as they left it until the answer changes
    return this.folds(`${c.id}#work#${decided ? 'decided' : 'open'}`, head, (b) => {
      for (const x of rows) b.append(this.stageRow(c, x));
    }, { open: !decided, cls: 'list work' });
  }

  /** The Genius's newest answer job, stage by stage (R-294): open while it runs, folded once its checked answer is in,
   *  its folded line saying what came of it; kept through a Stop, which its line says. Null when there is none. */
  geniusWorkBlock(c) {
    const r = c.record || {};
    const g = r.geniusWork;
    if (!g || !(g.tasks || []).length) return null;
    const reply = [...(r.answers || []), ...Object.values(r.replies || {})].find(a => a && a.id === g.reply);
    const rows = g.tasks.map(t => ({ task: t.task, state: t.state, name: GENIUS_STAGE[t.task] || t.task, what: geniusWords(t),
      seconds: t.state === 'running' ? null : t.seconds }));
    const head = [el('b', 'lh', "The Genius's work")];
    if (reply) {
      const open = (reply.objections || []).filter(o => o.status === 'open').length;
      head.push(' · ', reply.stage === 'quick' ? 'a quick answer, the Critic agrees'
        : `checked in ${reply.rounds} round${reply.rounds === 1 ? '' : 's'}${open ? `, ${open} objection${open === 1 ? '' : 's'} open` : ''}`);
    } else if (g.tasks.some(t => t.state === 'running')) head.push(' · at work');
    else {
      const why = g.tasks.find(t => t.state === 'stopped' && t.reason);
      head.push(' · ', why ? why.reason : g.tasks.some(t => t.state === 'failed') ? 'failed' : 'ended without a reply');
    }
    const spent = g.tasks.reduce((a, t) => a + (t.state === 'running' ? 0 : Number(t.seconds || 0)), 0);
    head.push(` · ${rows.length} stage${rows.length === 1 ? '' : 's'}`);
    if (reply && spent) head.push(` · ${Math.round(spent)}\u00a0s`);
    // the key says done or not: a fold the mathematician opened stays as they left it until the answer comes
    return this.folds(`${c.id}#gwork#${g.reply}#${reply ? 'done' : 'open'}`, head, (b) => {
      for (const x of rows) b.append(this.stageRow(c, x));
    }, { open: !reply, cls: 'list work genius-work' });
  }

  /** The stages of a row's formal work, in the order of the work (R-291, R-292): the Formaliser's tasks as its `work`
   *  events say them, or, on a page recorded before them, what its record has (the names looked up, the closing, the
   *  tree); the plan's tree under the plan; the certificate last. Each { task, state, name, what, seconds, cost, calls,
   *  body, key, cls, lazy }. */
  stages(c) {
    const r = c.record || {};
    const marks = c.marks || [];
    const lm = r.lemmas || {};
    const names = [...new Set((lm.candidates || []).map(x => x.decl).filter(Boolean))];
    const closedBy = (lm.closings || []).find(k => k.closed && k.decl && !k.deciding);
    const decidedBy = (lm.closings || []).find(k => k.closed && k.deciding && k.decided);
    const tree = r.tree && (r.tree.nodes || []).length ? r.tree : null;
    const ownPlan = tree && tree.nodes.some(nd => nd.origin === 'planner');
    const rows = [];
    const lookups = names.length ? (b) => {
      const d = el('div', 'lemmas');
      d.append(this.folds(`${c.id}#lemmas`, [el('span', 'small', `Related in Mathlib · ${names.length}`)], (fb) => {
        const ul = el('ul', 'mathlib-links');
        for (const nm of names) { const li = el('li'); li.append(docLink(nm)); ul.append(li); }
        fb.append(ul);
      }, { cls: 'list' }));
      b.append(d);
    } : null;
    const already = closedBy || decidedBy ? (b) => {
      const d = el('div', 'lemmas');
      if (closedBy) { const line = el('div', 'small already'); line.append('Already in Mathlib: ', docLink(closedBy.decl)); d.append(line); }
      if (decidedBy) d.append(inlineEl('div', 'small already', `Decided as stated by \`${decidedBy.decided}\`: no search was needed`));
      b.append(d);
    } : null;
    const planBody = tree ? (b) => b.append(this.treeBlock(c, r)) : null;
    const tasks = r.work || [];
    if (tasks.length) {
      for (const t of tasks) {
        const x = { task: t.task, state: t.state, name: WORK_TASK[t.task] || t.task, what: workWords(t, { seconds: false }), seconds: t.state === 'running' ? null : t.seconds };
        if (t.task === 'formalise') {
          const lines = formaliseSteps(t.steps, t.state === 'running' ? null : t.t0);
          const signed = c.signedStatementId && r.statement && c.signedStatementId === r.statement.id;
          if (t.state === 'done') x.what = statedWords(x.what, signed);
          x.what = [x.what, t.state === 'running' ? '' : roundsWords(lines)].filter(Boolean).join(' · ');
          if (lines.length >= 2 && t.state !== 'running') x.seconds = (lines.at(-1).t0 + (lines.at(-1).seconds || 0) * 1000 - lines[0].t0) / 1000;
          x.body = lines.length || lookups ? (b) => {
            if (lines.length) {
              const d = el('div', 'formalise-steps');
              for (const l of lines) {
                const row = el('div', 'stage leaf step');
                const h = el('div', 'fold-head');
                h.append(el('span', 'tw', '\u2003'), el('span', `stage-dot ${l.state}`), el('b', 'stage-name', l.name), inlineEl('span', 'stage-what', l.what),
                  el('span', 'stage-meta', l.state === 'running' ? '' : stageMeta(l.seconds)));
                row.append(h);
                d.append(row);
              }
              b.append(d);
            }
            if (lookups) lookups(b);
          } : null;
        }
        if (t.task === 'closing' || t.task === 'deciding') x.body = t.task === 'closing' && closedBy ? already : t.task === 'deciding' && decidedBy ? already : null;
        if (t.task === 'proof' && r.search && t.state !== 'done') x.body = null;
        if (t.task === 'plan' && tree) { x.body = planBody; x.key = `${c.id}#tree`; x.what = [x.what, this.treeSummary(c, r)].filter(Boolean).join(' · '); }
        rows.push(x);
      }
      if (tree && !tasks.some(t => t.task === 'plan')) {
        rows.push({ task: 'plan', state: tree.running ? 'running' : 'done', name: ownPlan ? 'Proof plan' : 'Hidden steps', what: this.treeSummary(c, r),
          body: planBody, key: `${c.id}#tree` });
      }
    } else {
      // a page recorded before the work events: what its record has
      if (lookups) rows.push({ task: 'formalise', state: 'done', name: WORK_TASK.formalise, what: 'stated', body: lookups });
      if (lm.closings && lm.closings.length) {
        rows.push({ task: 'closing', state: 'done', name: WORK_TASK.closing, what: closedBy ? `closed by ${closedBy.decl}` : 'not closed by a Mathlib declaration',
          body: closedBy ? already : null });
      }
      // a statement a deciding tactic closed as stated (R-70): its stage says so, and that no search ran
      if (decidedBy) rows.push({ task: 'deciding', state: 'done', name: WORK_TASK.deciding, what: `decided by \`${decidedBy.decided}\`, as stated`, body: already });
      if (tree) rows.push({ task: 'plan', state: tree.running ? 'running' : 'done', name: ownPlan ? 'Proof plan' : 'Hidden steps', what: this.treeSummary(c, r),
        body: planBody, key: `${c.id}#tree` });
    }
    // a compiled proof the certificate check rejected: its Lean and why stay on the row (R-272)
    for (const x of r.rejectedProofs || []) {
      rows.push({ task: 'rejected', state: 'failed', name: 'Certificate rejected', cls: 'certificate', key: `${c.id}#rejected#${x.id}`, lazy: true,
        what: x.why, seconds: Math.max(0, ...Object.values(x.seconds || {}).map(Number).filter(v => !Number.isNaN(v))) || null,
        body: (b) => {
          b.append(el('div', 'small', (x.steps || []).map(s => `${s.name}: ${s.ok === true ? 'passed' : s.ok === false ? 'failed' : 'not run'}`).join(' · ')));
          b.append(leanBox(this.fetchedText(this.nodeFiles, x.id, (id) => this.fetchEvent(id), (ev) => ev.solution || ''),
            { title: `${c.ref || 'the row'}: the compiled proof the certificate check rejected` }));
        } });
    }
    const ce = r.certificate;
    if (ce && (marks.includes('proved') || marks.includes('refuted'))) {
      const refuted = marks.includes('refuted');
      const secs = Math.max(0, ...Object.values(ce.seconds || {}).map(Number).filter(v => !Number.isNaN(v)));
      rows.push({ task: 'certificate', state: ce.gaveUp ? 'failed' : ce.pending ? (ce.check || {}).state || 'running' : 'done', name: 'Certificate', cls: 'certificate', key: `${c.id}#certificate`, lazy: true,
        what: ce.gaveUp ? `no verdict: ${ce.gaveUp.why || 'the check did not finish'}` : ce.pending ? (checkWords(ce.check) || 'pending: the proof is drawn dashed until the check accepts it')
          : `${refuted ? 'refuted' : 'proved'} by Lean's kernel${ce.turns ? ` · ${ce.turns} search turn${ce.turns === 1 ? '' : 's'}` : ce.oracle ? ' · oracle proof' : ''}`,
        seconds: secs || null,
        body: (b) => {
          if (ce.check && ce.check.state === 'waiting') {
            const { jobs = 0, checks = 0 } = ce.check;
            b.append(el('div', 'small check-waits', [jobs ? `${jobs} job${jobs === 1 ? ' uses' : 's use'} Lean or wait${jobs === 1 ? 's' : ''} for it` : '',
              checks ? `${checks} certificate check${checks === 1 ? '' : 's'} came first` : ''].filter(Boolean).join(' · ')
              + `${jobs || checks ? '. ' : ''}${jobs ? 'The check needs this machine\'s memory to itself: jobs that start meanwhile go first, so the number can rise.' : 'It starts when a place is free.'}`));
          }
          const s2 = Object.entries(ce.seconds || {}).map(([k, v]) => `${k} ${Number(v).toFixed(1)} s`).join(' · ');
          // no list: an offered proof's certificate (R-262), whose `axioms` step checked them without listing them
          b.append(el('div', 'small', [s2 || 'kernel', `axioms: ${Array.isArray(ce.axioms) ? (ce.axioms.join(', ') || 'none')
            : (ce.steps || []).some(st => st.name === 'axioms' && st.ok === true) ? 'within the permitted ones, not listed' : 'not listed'}`].join(' · ')));
          if (ce.solution) b.append(leanBox(ce.solution, { title: `${c.ref || 'the row'}: the proof in Lean${ce.pending ? ', as compiled' : ''}` }));
        } });
    }
    return rows;
  }

  /** One stage of the work as a line (R-292): its state's dot, its name, what came of it, its time, cost and calls at the
   *  right; folding open on its detail when it has one. A running task's model call is live on its line (R-291). */
  stageRow(c, x) {
    const head = [el('span', `stage-dot ${x.state}`), el('b', 'stage-name', x.name)];
    const what = typeof x.what === 'string' ? inlineEl('span', 'stage-what', x.what) : el('span', 'stage-what');
    if (x.what && typeof x.what !== 'string') what.append(...(Array.isArray(x.what) ? x.what : [x.what]));
    head.push(what, el('span', 'stage-meta', stageMeta(x.seconds, x.cost, x.calls)));
    if (x.state === 'running' && x.task !== 'certificate') {
      const live = el('span', 'work-live small', this.taskLive(c.id, x.task));
      live.dataset.task = x.task;
      head.push(live);
    }
    let row;
    if (x.body) row = this.folds(x.key || `${c.id}#stage#${x.task}`, head, x.body, { lazy: !!x.lazy, cls: `stage ${x.cls || ''}`.trim() });
    else {
      row = el('div', 'stage leaf');
      const h = el('div', 'fold-head');
      h.append(el('span', 'tw', '\u2003'), ...head);
      row.append(h);
    }
    row.classList.add('work-task', x.state);
    row.dataset.task = x.task;
    return row;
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
  /** The tree's state in one line: how many steps, how many failed, whether it runs, where its open steps went. */
  treeSummary(c, r) {
    const t = r.tree;
    const answers = r.answers || [];
    const on = answers.findIndex(a => a.id === t.replyId);
    const sel = answers.findIndex(a => a.id === r.selected);
    const mine = t.nodes.filter(n => n.followed !== false);
    const faults = mine.filter(n => n.fault && n.state === 'open').length;
    const resRef = (n) => { const x = this.claims.find(y => y.id === (n.residue || {}).claimId); return x ? x.ref : null; };
    const inRes = t.nodes.filter(n => n.state === 'residue');
    const resRefs = [...new Set(inRes.map(resRef).filter(Boolean))];
    const behind = t.nodes.length - mine.length;
    const unused = mine.filter(n => n.state === 'unused').length;
    const closed = mine.filter(n => n.state === 'closed').length;
    return `${faults ? `⚠ ${faults} failed · ` : ''}${mine.length} step${mine.length === 1 ? '' : 's'}`
      + (unused ? `, ${mine.length - unused} used` : '') + (closed ? `, ${closed} compile` : '')
      + (t.running ? ' · running' : '')
      + (behind ? ` · ${behind} of an earlier answer, not followed` : '')
      + (!t.running && resRefs.length ? ` · open: ${inRes.length} step${inRes.length === 1 ? '' : 's'}, now row ${resRefs.join(', ')}` : '')
      + (on >= 0 && sel >= 0 && on !== sel ? ` · tree on answer ${on + 1}; answer ${sel + 1} selected` : '');
  }

  /** The tree of hidden steps under a row (R-292): its line of state, the planner's toolkit as a list, then every plan's
   *  steps, the ones the proof used first and the ones it did not in one folded group; each step a stage row (its
   *  state, title, words, time, cost and calls), opening on its read-back, its Lean, the planner's cheat sheet and the
   *  prover's last file. Nodes are not promoted to rows: a title is not enough to decide that. */
  treeBlock(c, r) {
    const t = r.tree;
    const d = el('div', 'tree small');
    const sum = el('div', 'tree-sum', this.treeSummary(c, r));
    d.append(sum);
    // the planner's toolkit for a cheaper prover: its theorems and tactic macros, compiled above every file
    if (t.toolkit && (t.toolkit.entries || []).length) {
      const tk = t.toolkit;
      const short = (name) => name.replace(/^claim_.*?_(tk_)/, '$1');
      d.append(this.foldEl(`${c.id}#toolkit`, [el('span', 'stage-name', 'Toolkit'),
        el('span', 'stage-what', `${tk.entries.length} entr${tk.entries.length === 1 ? 'y' : 'ies'} the planner compiled above every step's file`
          + ((tk.dropped || []).length ? ` · ${tk.dropped.length} dropped` : ''))], (b) => {
        tk.entries.forEach((e, i) => {
          const head = [el('code', 'lean-inline', short(e.name)), el('span', 'small', ` · ${e.kind || 'theorem'}`)];
          const row = this.foldEl(`${c.id}#toolkit#${e.name}`, head, (eb) => {
            eb.append(leanBox(this.fetchedText(this.nodeFiles, tk.id, (id) => this.fetchEvent(id),
              (ev) => ((ev.entries || [])[i] || {}).lean || '(not kept)'), { title: e.name }));
          });
          row.classList.add('toolkit-entry');
          if (e.use) row.querySelector('.fold-head').append(el('div', 'small toolkit-use', e.use));
          b.append(row);
        });
      }));
    }
    const kids = (id) => t.nodes.filter(n => (n.parentNode || null) === id);
    const resRef = (n) => { const x = this.claims.find(y => y.id === (n.residue || {}).claimId); return x ? x.ref : null; };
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
      if (n.readback) b.append(proseEl('div', 'readback', n.readback));
      if (n.lean) b.append(leanBox(n.lean, { title: n.title || n.theorem || 'step', statement: true }));
      else b.append(el('div', 'small', 'not stated yet'));
      // the capable model's cheat sheet for a cheaper prover
      if (n.sheet) b.append(fold(`${c.id}#${n.node}#sheet`, [el('span', 'small', 'the planner\'s cheat sheet for its prover')], (sb) => sb.append(sheetEl(n.sheet))));
      if (n.drift) b.append(el('div', 'small', `against the page's assumptions it ${n.drift}`));
      if (n.fault && n.state === 'open') {
        b.append(el('div', 'ind no', `⚠ failed at ${n.fault.at || '?'}: ${n.fault.text || ''}`));
        if (n.fault.how || n.fault.whyNot) b.append(el('div', n.fault.whyNot ? 'small recover no' : 'small recover', n.fault.whyNot || n.fault.how));
      }
      if (n.file) {
        b.append(fold(`${c.id}#${n.node}#file`, [el('span', 'small', 'the prover\'s last file')],
          (fb) => fb.append(leanBox(this.fetchedText(this.nodeFiles, n.file, (id) => this.fetchEvent(id), (f) => f.text || ''),
            { title: `${n.title || n.theorem}: the prover's last file` }))));
      }
    };
    const line = (n) => {
      const below = kids(n.node);
      const head = [el('span', `stage-dot ${NODE_DOT[n.state] || 'waiting'}`)];
      if (n.fault && n.state === 'open') {        // a failure left it undone: the row's warning sign, on the node
        const w = el('span', 'warn', '⚠ ');
        w.title = `failed at ${n.fault.at || '?'}: ${n.fault.text || ''} · ${n.fault.whyNot || n.fault.how || 'the central log has it'}`;
        head.push(w);
      }
      // an adopted step that says the same, compared both ways by the kernel
      const same = n.sameRef ? el('span', 'same', ` · ${n.sameAs && n.gives ? '=' : n.sameAs ? 'follows from' : 'gives'} ${n.sameRef}`) : null;
      if (same) same.title = n.sameAs && n.gives ? `says what ${n.sameRef} says: ready when ${n.sameRef} is proved, and its proof goes to ${n.sameRef} when it compiles first`
        : n.sameAs ? `follows from ${n.sameRef}: ready when ${n.sameRef} is proved` : `its proof goes to ${n.sameRef} when it compiles`;
      const secs = n.seconds ?? (n.told && n.told.seconds);
      const cost = n.cost ?? (n.told && n.told.cost);
      head.push(inlineEl('span', 'title stage-name', n.title || n.theorem), ...(same ? [same] : []),
        el('span', `stage-what ${n.state}`, `${words(n)}${below.length ? ` · ${below.length} lemma${below.length === 1 ? '' : 's'}, ${below.filter(k => k.state === 'closed').length} compile` : ''}`),
        el('span', 'stage-meta cost', stageMeta(secs, cost, n.told && n.told.calls)));
      return fold(`${c.id}#${n.node}`, head, (b) => {
        statement(n, b);
        siblings(below, b, `${c.id}#${n.node}`);
      });
    };
    // a list of steps: the ones the proof uses, then the ones it does not, folded together
    const siblings = (list, into, key) => {
      for (const n of list.filter(x => x.state !== 'unused')) into.append(line(n));
      const unused = list.filter(x => x.state === 'unused');
      if (unused.length) {
        into.append(fold(`${key}#unused`, [el('span', 'stage-dot none'), el('span', 'stage-name', `${unused.length} step${unused.length === 1 ? '' : 's'} not needed`),
          el('span', 'stage-what', 'the proof does not use them')], (b) => { for (const n of unused) b.append(line(n)); }));
      }
    };
    const top = kids(null);
    const num = (n) => parseInt(String(n.item || '').slice(1), 10) || 0;
    siblings(top.filter(x => x.origin !== 'planner').sort((a, b) => num(a) - num(b)), d, `${c.id}#answer`);
    // the row's own planner's lemmas (its search stopped): children of the row, not of a step
    const own = top.filter(x => x.origin === 'planner');
    if (own.length) {
      d.append(fold(`${c.id}#own-plan`, [el('span', `stage-dot ${own.every(k => k.state === 'closed' || k.state === 'unused') ? 'done' : t.running ? 'running' : 'waiting'}`),
        el('span', 'title stage-name', `${c.ref || 'the row'}'s own plan`),
        el('span', 'stage-what', `its search stopped; its planner's ${own.length} lemma${own.length === 1 ? '' : 's'}, ${own.filter(k => k.state === 'closed').length} compile`)],
        (b) => siblings(own, b, `${c.id}#own-plan`)));
    }
    return d;
  }

  /** The text of a recorded event, fetched once and kept (`fetchedPre`'s cache): the text, or a promise of it. */
  fetchedText(cache, id, fetchEvent, pick) {
    let v = cache.get(id);
    if (v === undefined) {
      v = Promise.resolve().then(() => fetchEvent(id)).then(pick).catch(() => '(it could not be fetched from the record)');
      cache.set(id, v);
      v.then((t) => cache.set(id, t));
    }
    return v;
  }

  /** The answer the row's plan is: a `select` event; the newest is selected until another is. */
  selectAnswer(claimId, replyId) { return this.send({ type: 'select', id: newId('se'), ...this.base(), claimId, replyId }); }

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
  /** A folded block whose open state is kept across re-renders (client/fold.js), built when it first opens. */
  foldEl(key, head, body) { return this.folds(key, head, body, { lazy: true }); }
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
  /** A section removed, its rows kept (R-281): they stand unplaced; ctrl+z brings the section back. */
  removeSection(sectionId) {
    return this.send({ type: 'forget', id: newId('f'), ...this.base(), sectionId }).then((ack) => { this.onSection(sectionId); return ack; });
  }
  restoreSection(sectionId) { return this.send({ type: 'unforget', id: newId('uf'), ...this.base(), sectionId }); }
  /** A section written from editing notes is removed by forgetting them (R-282); ctrl+z brings them, and it, back. */
  forgetNotes(ids) {
    return this.forgetIds(ids).then((ack) => { this.onSection(null, ids); return ack; });
  }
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
  update({ claims, recognitions, regions, order, page, sections }) {
    if (page !== undefined) this.tutoring = (page || {}).kind === 'tutor';
    this.sections = sections || [];      // a whole state: the record leaves the key out when there is none (R-244)
    this.fold = { claims: claims || [], recognitions: recognitions || [], regions: regions || [], order: order || [] };
    const rows = [];
    // a Chair's note on rows lives in their detail, not in the margin (doc/spec/4-proof/hidden-step-trees.md)
    this.detailNotes = this.fold.claims.filter(inDetail);
    const reports = [];
    for (const c of this.fold.claims) {
      if (inDetail(c)) continue;
      if (c.kind === 'report') { reports.push(c); continue; }      // it stands after the row it was asked on (reportsAfter)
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
    this.rows = reportsAfter(notesAfter(rows), reports);
    this.claims = reportsAfter(rows, reports).filter(r => r.claim).map(r => r.claim);
    this.recognitions = this.fold.recognitions;
    if (this.selected && !this.rows.some(r => r.key === this.selected)) this.selected = null;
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
    const items = [...this.list.querySelectorAll('li[data-id]')].filter(li => (claimIds || []).includes(li.dataset.id));
    if (!items.length) return;
    if (this.onExpand) this.onExpand();
    items[0].scrollIntoView({ block: 'start', behavior: 'smooth' });   // the region's first row at the top
    for (const li of items) {
      li.classList.remove('flicker');
      void li.offsetWidth;                       // restart the animation
      li.classList.add('flicker');
    }
  }

  /** A refusal the mathematician must see (an undo the server refused, R-281): one line over the margin with its
   *  reason, until it is closed or another takes its place. `refused` is the Stops the server refused, by row. */
  refuse(text) { this.notice = text; this.render(); }

  render() {
    this.questions.replaceChildren();
    if (this.notice) {
      const n = el('div', 'margin-notice', this.notice);
      const x = el('button', 'close', '×');
      x.title = 'close';
      x.addEventListener('click', (e) => { e.stopPropagation(); this.notice = null; this.render(); });
      n.append(x);
      this.questions.append(n);
    }
    for (const r of this.recognitions) {
      if (!r.openQuestion) continue;
      const block = questionBlock(r.openQuestion, (qid, i) => this.answer(qid, i));
      const small = el('div', 'small', `on the lassoed ink (${(r.strokeIds || []).length} strokes) · read as: `);
      small.append(mathEl('span', null, reading(r)));
      block.prepend(small);
      block.addEventListener('click', (e) => { if (!e.target.closest('button') && !onLink(e)) this.onReveal({ recognition: r }); });
      this.questions.append(block);
    }
    const typing = document.activeElement === this.lessonInput;
    this.list.replaceChildren();
    let placed = this.placed();
    if (this.tutoring) {                       // a tutor page: the lesson's sections (R-283)
      const lesson = this.lessonEls();
      this.list.append(...lesson.els);
      placed = lesson.placed;
    } else {
      // the sections first, each where its first row stands in the page's order; then the rows no section holds
      const at = new Map(this.rows.map((r, i) => [r.key, i]));
      const first = (s) => Math.min(...s.rows.map(k => at.has(k) ? at.get(k) : Infinity));
      for (const s of [...this.sections].filter(s => s.rows.some(k => at.has(k))).sort((a, b) => first(a) - first(b))) this.list.append(this.sectionEl(s));
    }
    const free = this.rows.filter(r => !r.after && !placed.has(r.key));
    if (placed.size && free.length) {
      const head = el('li', 'unplaced-head');
      head.append(el('b', null, 'Not placed in a section'), el('span', 'state', `${free.length} row${free.length === 1 ? '' : 's'}`));
      head.title = this.tutoring ? 'your own rows stand here until a section takes them'
        : 'a new row stands here until a section takes it; a drag orders the rows here, and only here';
      this.list.append(head);
    }
    for (const row of free) this.list.append(...this.withNotes(row));
    // how to start a page of one's own: not on a tutor page, whose margin is its lesson from the first message
    if (this.start) this.start.hidden = this.tutoring || this.rows.length > 0 || this.questions.children.length > 0;
    if (typing && this.lessonInput.isConnected) this.lessonInput.focus();      // an event while the learner types keeps their place
  }

  /** A tutor page's lesson (R-283): the intake, folded once the syllabus is written; then the syllabus's sections, a
   *  taught one the tutor's text with its rows set in by code where the text names them and the rest of its rows at
   *  its end, the conversation on it folded at its foot; the section being taught ends in the tutor's next step and
   *  the learner's line. Laid out from the record alone (client/tutor-lesson.js). Returns {els, placed}. */
  lessonEls() {
    const thread = lessonOf(this.thread());
    const plan = lessonPlan(thread, this.claims);
    const byRef = new Map(this.rows.filter(r => r.claim && r.claim.ref).map(r => [r.claim.ref, r]));
    const byId = new Map(this.rows.map(r => [r.key, r]));
    const syllabus = this.claims.find(c => c.kind === 'syllabus' && !c.forgotten);
    const items = new Map();
    for (const g of plan.groups) { if (!items.has(g.section)) items.set(g.section, []); items.get(g.section).push(...g.items); }
    const reply = (e) => e.type === 'chair' && (e.role || 'reply') === 'reply';
    // the section being taught: the newest reply's, else the newest message's, else the intake
    const lastOf = [...plan.groups].reverse().find(g => g.items.some(e => reply(e) || e.type === 'say'));
    const current = plan.titles.length ? (lastOf ? lastOf.section : 0) : 0;
    const placed = new Set(), els = [];
    const put = (ul, r) => { if (!r || placed.has(r.key)) return; placed.add(r.key); ul.append(...this.withNotes(r, true)); };
    const intake = items.get(0) || [];
    if (intake.length || !plan.titles.length) {
      const li = el('li', 'section lesson-intake');
      li.append(this.folds('lesson#intake', [el('b', 'sec-title', 'Intake: what you want to reach, and from where'),
        el('span', 'state', `${intake.length} message${intake.length === 1 ? '' : 's'}`)], (b) => {
        b.append(...intake.map(e => this.lessonTurn(e)).filter(Boolean));
        if (current === 0) b.append(this.lessonFoot(thread, plan));
      }, { open: !plan.titles.length, cls: 'sec' }));
      els.push(li);
    }
    plan.titles.forEach((title, k) => {
      const i = k + 1, mine = items.get(i) || [], rows = plan.rows.get(i) || [];
      const li = el('li', 'section lesson-section');
      li.dataset.lesson = String(i);
      const replies = mine.filter(e => reply(e) && !e.cancelled && !e.error);
      const taught = replies.length || rows.length;
      li.append(this.folds(`lesson#${i}`, [el('span', 'ref', `§${i}`), ' ', inlineEl('b', 'sec-title', title),
        el('span', 'state', taught ? `${rows.length} row${rows.length === 1 ? '' : 's'}` : 'not taught yet')], (b) => {
        const ul = el('ul', 'sec-items');
        const talk = [];
        for (const e of mine) {
          if (!reply(e)) { if (e.type === 'say' && !e.critic) talk.push(e); continue; }
          if (e.cancelled || e.error) { talk.push(e); continue; }       // a reply stopped or failed is said, not taught
          const refs = new Set(rows.filter(c => plan.at.get(c.id) === e.id && !placed.has(c.id)).map(c => c.ref));
          const t = lessonText(e.text, refs);
          for (const part of t.parts) {
            if (part.text) ul.append(proseEl('li', 'sec-text', part.text));
            else for (const ref of part.rows) put(ul, byRef.get(ref));
          }
          if (e.checked && (e.checked.objections || []).length) {
            const li2 = el('li', 'sec-text');
            li2.append(checkedBlock(e.checked));
            ul.append(li2);
          }
          // what a reply offers besides its next step: a result row it no longer states, to forget (R-151); the
          // learner's message put down as their answer to an exercise, and Check answer started (R-285)
          const taken = new Set(e.taken || []);
          const offers = (e.proposals || []).filter(p => p.kind === 'forget' || p.kind === 'answer');
          if (offers.length) {
            const li3 = el('li', 'sec-text offers');
            for (const p of offers) {
              const b3 = el('button', 'chair-proposal', p.kind === 'answer' ? `Check this as my answer to ${p.row}` : `Forget ${p.row}`);
              b3.title = p.kind === 'answer' ? 'your message, word for word, as a note on the exercise; Check answer checks it'
                : 'a result this step no longer states';
              if (taken.has(p.id)) { b3.disabled = true; b3.classList.add('done'); }
              b3.addEventListener('click', (ev) => { ev.stopPropagation(); b3.disabled = true; Promise.resolve(this.onProposal(e, p)).catch(() => { b3.disabled = false; }); });
              li3.append(b3);
            }
            ul.append(li3);
          }
          talk.push(...t.talk.map(text => ({ type: 'chair', id: `${e.id}#talk`, text })));
        }
        for (const c of rows) put(ul, byId.get(c.id));           // the rows its text did not name, at its end
        b.append(ul);
        const foot = el('div', 'sec-foot');
        if (!taught) {
          foot.append(el('div', 'small', 'not taught yet'));
          if (syllabus) foot.append(this.syllabusButtons(syllabus, k, title));
        }
        if (talk.length) {
          foot.append(this.folds(`lesson#${i}#talk`, [el('span', 'small', `the conversation with the tutor on this section · ${talk.length}`)],
            (b2) => b2.append(...talk.map(e => this.lessonTurn(e)).filter(Boolean)), { cls: 'list' }));
        }
        if (i === current) foot.append(this.lessonFoot(thread, plan));
        if (replies.length) {
          foot.append(this.folds(`lesson#${i}#record`, [el('span', 'small', 'the tutor’s reply and the Critic’s reading')], (b2) => {
            for (const e of replies) {
              b2.append(el('div', 'small', ['the tutor’s reply', e.model, e.seconds != null ? `${e.seconds} s` : null, e.cost ? `$${Number(e.cost).toFixed(3)}` : null].filter(Boolean).join(' · ')));
              if (e.checked) b2.append(checkedBlock(e.checked));
              // a reading the learner asked for afterwards, on an older page
              for (const k2 of mine.filter(x => x.role === 'critic' && x.replyTo === e.id && !x.cancelled)) b2.append(proseEl('div', 'small critic-reading', `The Critic · ${k2.verdict || ''}: ${k2.text || ''}`));
            }
          }, { cls: 'list' }));
        }
        b.append(foot);
      }, { open: !!taught || i === current, cls: 'sec' }));
      els.push(li);
    });
    return { els, placed };
  }

  /** One message or reply of the lesson as a turn: the learner's words as written, the tutor's as Markdown (R-43). */
  lessonTurn(e) {
    if (e.type === 'stop') return el('div', 'turn stopped small', 'Stopped.');
    if (e.type === 'say') return mathEl('div', 'turn say', e.source === 'voice' && e.transcript ? e.transcript : e.text || '');
    if (e.type !== 'chair' || e.role === 'critic') return null;
    if (e.cancelled || e.error) return el('div', 'turn tutor cancelled small', e.cancelled ? 'The tutor was stopped.' : `The tutor could not answer: ${e.error}`);
    return proseEl('div', 'turn tutor', e.text || '');
  }

  /** The end of the section being taught: the tutor's next step and its alternatives to tap, the tutor's wait with its
   *  Stop while it writes, and the learner's line. */
  lessonFoot(thread, plan) {
    const d = el('div', 'lesson-foot');
    let last = -1;
    thread.forEach((e, i) => { if ((e.type === 'chair' && (e.role || 'reply') === 'reply') || e.type === 'stop') last = i; });
    const open = thread.slice(last + 1).filter(e => e.type === 'say' && !e.critic && !e.stopReason);
    const newest = thread.find(e => e.id === plan.newest);
    if (!open.length) this.lessonTicker = null;        // the wait is over: its count goes with it
    if (!open.length && newest) {
      const taken = new Set(newest.taken || []);
      const choices = (newest.proposals || []).filter(p => p.kind === 'task');
      if (choices.length) {
        const row = el('div', 'choices');
        choices.forEach((p, j) => {
          const b = inlineEl('button', `chair-proposal${j === 0 ? ' next' : ''}`, p.text);
          if (taken.has(p.id)) { b.disabled = true; b.classList.add('done'); }
          b.addEventListener('click', (ev) => { ev.stopPropagation(); b.disabled = true; Promise.resolve(this.onProposal(newest, p)).catch(() => { b.disabled = false; }); });
          row.append(b);
        });
        d.append(row);
      }
    }
    if (open.length) {
      const w = el('div', 'lesson-wait small');
      w.dataset.since = String(open[0].ts || Date.now());
      w.append(el('span', null, 'The tutor is writing'), ' · ', el('span', 'secs', ''), el('span', 'count', ''));
      const stop = el('button', 'chair-stop', 'Stop');
      stop.title = 'stop this step of the lesson';
      stop.addEventListener('click', (ev) => { ev.stopPropagation(); stop.disabled = true; this.onStop(open); });
      w.append(' ', stop);
      d.append(w);
    }
    d.append(this.lessonInput);
    return d;
  }

  /** The tutor's wait: its seconds, and the live count of its turn (a `ticker`, never logged). */
  lessonSeconds() {
    const w = this.list.querySelector('.lesson-wait');
    if (!w) return;
    w.querySelector('.secs').textContent = `${Math.max(0, Math.round((Date.now() - Number(w.dataset.since)) / 1000))} s`;
    const t = this.lessonTicker;
    if (t) w.querySelector('.count').textContent = ` · ↑ ${t.in || 0} · ↓ ${t.thinking || 0} thinking${t.usd ? ` · $${t.usd.toFixed(3)}` : ''}`;
  }

  lessonTick(t) { this.lessonTicker = t; this.lessonSeconds(); }

  /** The rows the standing sections hold, by key. */
  placed() { return new Set(this.sections.flatMap(s => [...s.rows, ...(s.notes || [])])); }   // its editing notes stand at its foot

  /** A row with the notes that stand right after it: three or more fold into one line. */
  withNotes(row, inSection = false) {
    if (row.placeholder) return [this.placeholderRow(row)];
    if (row.pending) return [this.pendingRow(row)];
    const notes = this.rows.filter(r => r.after === row.key).map(n => ({ ...n, inSection }));
    return [this.row({ ...row, inSection }), ...(notes.length >= 3 ? [this.noteGroup(row, notes)] : notes.map(n => this.row(n)))];
  }

  /** A section (R-279): folded, its heading; unfolded, it reads as a page of a paper, the Chair's text between its rows,
   *  each row set in by code with its own statement and mark and still unfolding to its parts. No drag in it: its rows
   *  stand as written until it is removed, by its button, with its rows kept (R-281). */
  sectionEl(s) {
    const li = el('li', 'section');
    li.dataset.section = s.id;
    const byKey = new Map(this.rows.map(r => [r.key, r]));
    const from = (s.notes || []).map(id => this.rows.find(r => r.key === id)).filter(Boolean);
    // the section's bin, on its heading line, the rows' own bin: a tap removes it and keeps its rows, and never folds it;
    // a section written from editing notes is removed by forgetting them (R-282)
    const rm = el('button', 'bin unsection');
    rm.innerHTML = BIN_ICON;
    rm.title = from.length ? `Remove the section, keep its rows (forgets ${from.map(r => r.claim.ref).join(', ')}, the editing note it was written from)`
      : 'Remove the section, keep its rows';
    rm.setAttribute('aria-label', 'Remove the section, keep its rows');
    rm.addEventListener('click', (e) => {
      e.stopPropagation(); rm.disabled = true;
      (from.length ? this.forgetNotes(from.map(r => r.key)) : this.removeSection(s.id)).catch((err) => { rm.disabled = false; console.warn('remove refused', err.message); });
    });
    li.append(this.folds(`section#${s.id}`, [el('span', 'ref', s.ref), ' ', inlineEl('b', 'sec-title', s.title),
      el('span', 'state', `${s.rows.length} row${s.rows.length === 1 ? '' : 's'}`), rm], (b) => {
      const ul = el('ul', 'sec-items');
      for (const part of s.body) {
        if (part.text) ul.append(proseEl('li', 'sec-text', part.text));
        else if (byKey.has(part.row)) ul.append(...this.withNotes(byKey.get(part.row), true));
      }
      b.append(ul);
      const foot = el('div', 'sec-foot');
      if ((s.takenOut || []).length) foot.append(el('div', 'small', `taken out: ${s.takenOut.join(', ')}, forgotten since the section was written`));
      if (from.length) {                         // the editing notes it was written from, folded at its foot
        foot.append(this.folds(`section#${s.id}#notes`, [el('span', 'small', `the editing note${from.length > 1 ? 's' : ''}`)], (b2) => {
          const ul2 = el('ul', 'notes');
          for (const n of from) ul2.append(this.row({ ...n, after: s.id }));
          b2.append(ul2);
        }));
      }
      if (foot.childNodes.length) b.append(foot);
    }, { open: true, cls: 'sec' }));
    return li;
  }

  /** The bin and the drag handle every row carries: the handle along the row's start edge, the bin at its end, a row's
   *  width apart. Side by side, a drag begun a few pixels off lands on the bin and forgets the row. */
  tools(row, handled = true) {
    const box = el('span', 'row-tools bin-box');
    const bin = el('button', 'bin');
    bin.innerHTML = BIN_ICON;
    bin.title = row.region ? 'remove this region'
      : row.claim.kind === 'report' ? 'forget this report: the row it was asked on no longer names it (ctrl+z brings it back)'
        : 'forget this claim (lasso the ink again to have it read anew)';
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
    return handled ? [handle, box] : [box];       // a note right after its row moves with it, by the row's handle
  }

  /** A row. Folded, it is one line: its mark or kind, its identifier, its first words and, at the right, one short phrase
   *  on where it stands (`stateWords`); only a row at work shows more, on a second line: its Stop, what runs, for how
   *  long and what it has cost so far. Unfolded (selected), it is a section one reads, its parts in a fixed order
   *  (`detail`). */
  row(row) {
    const c = row.claim;
    const li = el('li', busy(c) ? 'claim working' : 'claim');
    li.dataset.id = c.id;
    li.dataset.key = row.key;
    if (row.after) li.classList.add('after');          // a note right after the row it is about
    const open = row.key === this.selected;
    const whole = open || row.inSection;           // in a section a row reads as text: its whole statement
    if (row.inSection) li.classList.add('in-section');
    const marks = el('span', 'marks'); marks.append(marker(c));
    // a report unfolded is headed by its first words: its bottom line follows in full, the first of its sections
    const text = c.helper && !c.prose ? helperText(c, this.claims) : inlineEl('div', 'text', c.kind === 'report' && open ? c.short || c.prose : c.prose);
    // folded, a row is one line of running text: its line breaks are spaces
    if (!whole) for (const br of text.querySelectorAll('br')) br.replaceWith(' ');
    if (c.ref) {
      if (whole) text.prepend(el('b', 'ref-name', `${KIND_NAME[c.kind || 'claim'] || 'Row'} ${c.ref}`), c.label ? el('span', `lab ${c.label}`, c.label) : '', el('b', null, '.'), ' ');
      else text.prepend(el('span', 'ref', c.ref), ' ');     // c3, d1, q2: the fold's identifier, how rows are referred to
    }
    const fault = c.record && c.record.fault;
    if (fault) li.classList.add('failed');
    const state = el('span', 'state', stateWords(c, this.tutoring));
    state.title = c.smallPrint || '';
    const report = c.kind === 'report';
    if (report) li.dataset.of = c.reportOf;          // its live count is its task's, on the row it was asked on
    // a report is forgotten once its task has ended (R-288): at work it has its Stop, which leaves no row
    const handled = !row.after && !row.inSection;     // no drag in a section
    const tools = this.tools(row, handled);
    li.append(marks, text, state, ...(report && !(c.record && c.record.report) ? tools.slice(0, handled ? 1 : 0) : tools));
    // the live count on a line of its own, one line high, there for as long as the row is at work: what it says changes
    // several times a second, and nothing below it may move
    const live = this.liveEl(report ? c.reportOf : c.id);
    if (rowAtWork(c) || (!!live && !(report && c.record && c.record.report))) {
      const slot = report ? this.liveSlot(c.reportOf, this.reportStop(c)) : this.liveSlot(c.id);
      const cost = spentWords(c.record && c.record.spent);     // what the row has cost so far, stopped jobs included
      if (cost || onHold) slot.querySelector('.live-counts').before(el('span', 'spent', `${onHold ? 'on hold · ' : ''}${cost ? `${cost} so far · ` : ''}`));
      li.append(slot);
    }
    if (open) { li.classList.add('selected'); li.append(this.detail(c)); }
    li.addEventListener('click', (e) => {
      if (e.target.closest('.detail') || e.target.closest('.row-tools') || onLink(e)) return;
      if (this.selected === row.key) { this.selected = null; this.render(); } else this.select(row.key);
    });
    return li;
  }

  /** Three or more notes of the mathematician's on one row: one line, unfolding to the notes, each a row. */
  noteGroup(row, notes) {
    const li = el('li', 'note-group after');
    li.dataset.after = row.key;
    // under an exercise, the learner's notes are their answer, read from their ink
    const words = row.claim.kind === 'exercise' ? [el('b', 'lh', 'your answer'), ` · ${notes.length} notes, read from your ink`]
      : [el('b', 'lh', `notes on ${row.claim.ref || 'this row'}`), ` · ${notes.length} notes`];
    li.append(this.folds(`notes#${row.key}`, words, (b) => {
      const ul = el('ul', 'notes');
      for (const n of notes) ul.append(this.row(n));
      b.append(ul);
    }, { cls: 'list' }));
    return li;
  }

  /** A syllabus section's two taps, a message of the lesson that names the section (R-146). */
  syllabusButtons(c, i, s) {
    const span = el('span', 'syllabus-asks');
    for (const [ask, label] of [['teach', 'Teach me this'], ['exercise', 'An exercise on this']]) {
      const b = el('button', null, label);
      b.addEventListener('click', (e) => {
        e.stopPropagation(); b.disabled = true;
        const text = ask === 'teach' ? `Teach me section ${i + 1}: ${s}` : `Give me an exercise on section ${i + 1}: ${s}`;
        Promise.resolve(this.onSay(text, { syllabus: { claimId: c.id, section: i, ask } })).catch(() => { b.disabled = false; });
      });
      span.append(' ', b);
    }
    return span;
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
      row.append(inlineEl('span', null, `${done.has(i) ? '✓ ' : ''}${i + 1}. ${s}`), ' ', this.syllabusButtons(c, i, s));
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
    d.append(el('p', 'small', 'Write a note and tap Check answer to answer this exercise'));
    d.append(verbButtons(c, (id, v, extra) => this.request(id, v, extra)));      // Check answer and Hints
    const notes = r.brief || [];
    const comps = (r.checks || []).filter(k => k.stage === 'comparison');
    const last = comps.length ? comps[comps.length - 1] : null;
    // a remark (what a fuller answer would add) withholds nothing only on an exercise that asks for an object (R-286);
    // on any other it is a gap, as the mark's rule reads it
    const object = c.asks === 'object';
    const label = (it) => (it.label === 'remark' && !object ? 'gap' : it.label);
    const gapAt = {};                   // a note's name -> the numbers of the newest comparison's gaps in it
    let g = 0;
    for (const it of (last && last.items) || []) {
      if (label(it) !== 'gap') continue;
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
      if (st.lean) d.append(leanBox(st.lean, { statement: true }));
    }
    for (const ck of r.checks || []) {
      if (ck.stage === 'statement') {
        d.append(inlineEl('div', `small check ${ck.agree ? 'agrees' : 'objects'}`, `${ck.agree ? 'The Critic agrees the Lean says what the exercise says' : 'The Critic refused the Lean'}: ${ck.why || ''}`));
      } else {
        const all = (ck.items || []).map(it => ({ ...it, label: label(it) }));
        const items = all.filter(it => it.label !== 'remark'), fuller = all.filter(it => it.label === 'remark');
        const bad = items.filter(it => it.label !== 'holds').length;
        d.append(el('h4', null, bad ? 'The Critic, step by step through your answer' : ck.unproved ? 'The Critic finds no gap in your answer'
          : 'The Critic finds every step of the proof in your answer'));
        if (ck.unproved) d.append(el('p', 'small', 'Not backed by a Lean proof: the prover could not write one, which says nothing against your answer. Check answer again may find one.'));
        let n = 0;
        all.forEach((it, k) => { if (it.label === 'remark') return; if (it.label === 'gap') n += 1; d.append(this.comparisonItem(c, ck, it, k, n)); });
        if (fuller.length && ck === last) {     // after the verdict, shut: what the exercise did not ask for
          d.append(this.folds(`${c.id}#fuller`, [el('b', 'lh', 'For a fuller answer'), fuller.length > 1 ? ` · ${fuller.length}` : ''], (b) => {
            for (const it of fuller) {
              const box = el('div', 'remark fuller');
              if (it.where) box.append(mathEl('p', 'where', `${it.note ? `In your note ${it.note}` : 'In your answer'}: “${it.where}”`));
              box.append(inlineEl('p', null, it.text));
              if (it.improve) box.append(inlineEl('p', 'small', `To add: ${it.improve}`));
              b.append(box);
            }
          }, { cls: 'list fuller' }));
        }
      }
    }
    const gave = gaveUp(c);
    if (gave) d.append(el('div', 'small gave-up', `⚠ ${gaveUpWords(gave, true)}`));
    if ((c.marks || []).includes('answered') && r.certificate && r.certificate.solution) {
      d.append(el('h4', null, r.certificate.pending ? 'Lean, as the kernel compiled it from your answer, its certificate pending'
        : 'Lean, as the kernel accepted it from your answer'));
      d.append(leanBox(r.certificate.solution));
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
    // the notes right after the row move with it, and nothing is dropped between a row and its notes
    const followers = [];
    for (let x = li.nextElementSibling; x && x.classList.contains('after'); x = x.nextElementSibling) followers.push(x);
    li.classList.add('dragging');
    this.dragging = { li, pointerId: e.pointerId };
    const move = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      ev.preventDefault();
      const others = [...this.list.children].filter(x => x !== li && !followers.includes(x) && x.dataset.key && !x.classList.contains('after'));
      const after = others.find(x => { const r = x.getBoundingClientRect(); return ev.clientY < r.top + r.height / 2; });
      if (after) { if (li.nextSibling !== after) this.list.insertBefore(li, after); }
      else if (this.list.lastChild !== li) this.list.append(li);
      let at = li;
      for (const f of followers) { at.after(f); at = f; }
    };
    const up = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      window.removeEventListener('pointermove', move, true);
      window.removeEventListener('pointerup', up, true);
      window.removeEventListener('pointercancel', up, true);
      li.classList.remove('dragging');
      this.dragging = null;
      // a drag orders only the rows no section holds; the order sent keeps the placed rows where they stood (R-280)
      const placed = this.placed();
      const moved = [...this.list.children].filter(x => !x.classList.contains('after')).map(x => x.dataset.key).filter(k => k && !placed.has(k));
      const before = this.rows.filter(r => !r.after).map(r => r.key);
      const keys = orderAfterDrag(before, placed, moved);
      if (ev.type === 'pointerup' && keys.join('\n') !== before.join('\n')) {
        const byKey = new Map(this.rows.map(r => [r.key, r]));
        // stays put until the fold confirms it
        this.rows = keys.flatMap(k => [byKey.get(k), ...this.rows.filter(r => r.after === k)]).filter(Boolean);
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

  /** A part of a row's unfolded section, with the class of its place in the order; empty parts are left out. */
  partEl(name) { return el('div', `part ${name}`); }

  /** A row unfolded: a section one reads, its parts in a fixed order, each saying whose it is (doc/spec/2-page/rows-and-margin.md):
   *  1. the verbs, the ones done ticked, and what stands in the way of them (a failure, an outdated statement);
   *  2. the statement, with where the row came from in one line and, folded once signed, the read-back and the Lean;
   *  3. the Genius's answer, its answers as tabs;
   *  4. the proof, only on a claim or an example;
   *  5. the evidence: the Experimenter's runs and the Critic's attack;
   *  6. the sources;
   *  7. the record, folded last. */
  detail(c) {
    const d = el('div', 'detail');
    if (c.kind === 'syllabus' || c.kind === 'exercise') {      // their own detail; the Chair's notes on them first (R-185)
      const notes = this.notesOn(c);
      if (notes.length) d.append(this.notesInDetail(notes));
      return c.kind === 'syllabus' ? this.syllabusDetail(d, c) : this.exerciseDetail(d, c);
    }
    if (c.kind === 'report') return this.reportDetail(d, c);
    for (const p of [this.verbsPart(c), this.statementPart(c), provable(c) ? this.proofPart(c) : this.formalisingPart(c), this.geniusPart(c),
      this.evidencePart(c), this.sourcesPart(c), this.recordPart(c)]) {
      if (p && p.childNodes.length) d.append(p);
    }
    return d;
  }

  /** 1. The verbs, the ones done ticked; before them what stands in their way: a job that failed, a statement written
   *  with a definition changed since, an answer that blames this row; and a question put to the mathematician. */
  verbsPart(c) {
    const p = this.partEl('verbs-part');
    const r = c.record || {};
    const fault = r.fault;
    if (fault) {
      // the log opens where the failure was written, not where the job ended
      const f = el('div', 'small');
      f.append(faultPrint(fault, () => this.showLog(fault.errorTs || fault.ts, `${c.ref || 'row'} · ${fault.agent || 'agent'}`, fault.error)));
      p.append(f);
    }
    const gave = gaveUp(c);
    if (gave) p.append(el('div', 'small gave-up', `⚠ ${gaveUpWords(gave)}`));
    // a statement written with a definition since forgotten or replaced: not a mark; Re-formalize reads anew
    const stale = r.stale || [];
    if (stale.length) {
      const tried = r.staleTried ? ` · the last Re-formalize ended: ${r.staleTried}` : '';
      p.append(el('div', 'small stale-def', `⟳ statement ${outdatedWords(stale)} · Re-formalize reads the page as it is${tried}`));
    }
    // an ill-posed answer finds this row at fault: not a mark; the repair is a step to adopt under that answer
    for (const b of r.blamed || []) {
      const flag = el('div', 'small blamed', `⚑ ${b.ref}'s answer finds this row at fault${b.repairs.length ? ` · repair: step ${b.repairs.join(', ')} there` : ''} · tap to go`);
      flag.title = b.short;
      flag.addEventListener('click', (e) => { e.stopPropagation(); this.select(b.claimId); });
      p.append(flag);
    }
    if (c.suspect) {
      const w = el('div', 'small');
      w.append(suspectEl(), ' the Critic refused this statement, or its proof did not close');
      p.append(w);
    }
    if (c.openQuestion) p.append(questionBlock(c.openQuestion, (qid, i) => this.answer(qid, i)));
    const verbs = el('div', 'verbs');
    const redo = outdatedVerbs(c);
    if (redo.length) {
      // what an agent wrote with definitions changed since: one tap asks every such verb again
      const up = el('button', 'up-to-date', 'Bring up to date');
      up.title = `ask again: ${redo.join(', ')}`;
      up.addEventListener('click', async (e) => {
        e.stopPropagation(); up.disabled = true;
        for (const v of redo) await this.request(c.id, v).catch((err) => console.warn('request refused', err.message));
      });
      verbs.append(up);
    }
    if (this.tutoring && c.proposedBy === 'chair' && LEARNER_KINDS.includes(c.kind || 'claim')) {
      // a row the tutor wrote (R-145): the learner's verbs, messages to the tutor naming the row; the research verbs
      // one tap further, folded
      for (const [label, text] of LEARNER_VERBS) {
        const b = el('button', 'learner', label);
        b.addEventListener('click', (e) => {
          e.stopPropagation(); b.disabled = true;
          Promise.resolve(this.onSay(text(c.ref))).catch(() => { b.disabled = false; });
        });
        verbs.append(b);
      }
      this.copyButton(c, verbs);
      p.append(verbs);
      if (offeredVerbs(c).length) {
        p.append(this.folds(`${c.id}#research-verbs`, [el('span', 'small', 'Research tools')],
          (b) => b.append(verbButtons(c, (id, v, extra) => this.request(id, v, extra))), { cls: 'research-verbs' }));
      }
    } else {
      if (offeredVerbs(c).length) {
        const own = verbButtons(c, (id, v, extra) => this.request(id, v, extra));
        verbs.append(...own.childNodes);
      }
      this.copyButton(c, verbs);
      if (verbs.childNodes.length) p.append(verbs);
    }
    return p;
  }

  /** Copy to…: to another page or branch (server/copy.py), on every row but a note and the syllabus. */
  copyButton(c, verbs) {
    if (!this.onCopy || c.kind === 'note' || c.kind === 'syllabus' || c.kind === 'report') return;   // a report has no ink and no event of its own to copy
    const cp = el('button', 'copy', 'Copy to…');
    cp.title = 'copy this row, with the definitions it uses, to another page of the board or a branch';
    cp.addEventListener('click', () => this.onCopy(c));
    verbs.append(cp);
  }

  /** The Chair's notes on a row (R-185). */
  notesOn(c) { return (this.detailNotes || []).filter(n => (Array.isArray(n.appliesTo) ? n.appliesTo : n.about || []).includes(c.ref)); }

  /** 2. The statement: the Chair's notes on the row; then what the Formaliser wrote, open while it waits for a
   *  signature (Sign is an action), folded once it is signed. Where the row came from is in the record. */
  statementPart(c) {
    const p = this.partEl('statement');
    const r = c.record || {};
    const notes = this.notesOn(c);
    if (notes.length) p.append(this.notesInDetail(notes));
    if (c.outdated) p.append(this.outdatedBlock(c));
    if (c.kind === 'note' && c.editing) {        // an editing note (R-282): what became of it
      const e = c.editing;
      p.append(e.section ? el('p', 'small', `an editing note · the Chair wrote ${e.section} from it; forgetting it removes ${e.section}, and its rows stand unplaced`)
        : e.refused ? inlineEl('div', 'objection', `Not applied. ${e.refused}`)
          : e.shadowed ? el('div', 'objection', `Not applied now: its rows are in ${e.shadowed}, written after it.`)
            : el('p', 'small', 'an editing note · the Chair is writing the section it asks for'));
      return p;
    }
    if (c.kind === 'note') {                     // a note to the agents: where it applies, each row a tap away; no mark, no verb
      const to = c.appliesTo === 'page' || !c.appliesTo ? [] : c.appliesTo;
      const line = el('p', 'small', to.length ? 'a note to the agents · applies to ' : 'a note to the agents · applies to the whole page');
      to.forEach((ref, i) => {
        const a = el('a', 'ref', ref); a.href = '#';
        a.addEventListener('click', (e) => { e.preventDefault(); const k = this.claims.find(x => x.ref === ref); if (k) this.select(k.id); });
        line.append(a, i < to.length - 1 ? ', ' : '');
      });
      p.append(line);
      return p;
    }
    if (c.figureId) {
      // the program that drew it, folded, as the Experimenter's runs show theirs: the figure event is the region's own
      p.append(this.folds(`${c.id}#figure-program`, [el('span', 'small', 'the program that drew it')], (b) => {
        b.append(fetchedPre(this.fetched, `figure:${c.figureId}`, () => this.fetchEvent(c.figureId), (ev) => {
          const sb = ev.sandbox || {};
          return `# ${ev.turns || '?'} turn${ev.turns === 1 ? '' : 's'} · ${ev.model || '?'} · sandbox ${sb.wallS != null ? `${sb.wallS} s` : '?'} · ${ev.strokes ? ev.strokes.length : '?'} strokes\n${ev.code || '(no program recorded)'}`;
        }));
      }, { lazy: true, cls: 'figure-program' }));
    }
    if (r.gap && (!r.statement || (r.gap.t0 || 0) > (r.statement.t0 || 0))) p.append(this.gap(c, r));   // the newest word of the Formaliser
    const st = r.statement;
    if (!st) return p;
    const signer = r.signature ? ` by ${r.signature.signer}` : '';
    const residue = c.residueOf && c.residueStatementId === c.statementId;
    p.append(partHead(c.kind === 'definition' && st.definition ? 'Definition' : c.kind === 'assumption' && st.assumption ? 'Assumption' : 'Statement',
      residue ? 'derived by code' : 'Formaliser'));
    if (c.kind === 'definition' && st.definition) {
      // a definition row's own Lean (R-155): read back, signed once, used by every statement of the page
      const view = r.definition || {};
      const signed = view.signed && view.signed.statementId === st.id;
      p.append(signed ? this.folds(`${c.id}#statement`, [el('span', 'small', `The Lean definition, signed${signer}`)], (b) => b.append(this.definitionDetail(c, r)))
        : this.definitionDetail(c, r));
    } else if (c.kind === 'assumption' && st.assumption) {
      // an assumption row's binders: read back, signed once, put before every claim that uses its variables
      const view = r.assumption || {};
      const signed = view.signed && view.signed.statementId === st.id;
      p.append(signed ? this.folds(`${c.id}#statement`, [el('span', 'small', `The Lean assumption, signed${signer}`)], (b) => b.append(this.assumptionDetail(c, r)))
        : this.assumptionDetail(c, r));
    } else if (residue) {
      // a residue: derived by code from the open leaves of a tree, never signed
      p.append(this.folds(`${c.id}#statement`, [el('span', 'small', 'The Lean statement, derived by code')], (b) => b.append(this.residueDetail(c, st))));
    } else if (c.signedStatementId !== c.statementId) {
      // a statement newer than the signed one (a re-formalization, R-44) is read back and signed afresh: open
      p.append(this.readback(c, st));
    } else {
      const redoing = (r.requests || []).some(q => q.verb === 'reformalise' && !requestDone(q, r));
      // a Re-formalize takes the signature back from the row's point of view: the old statement is shown as replaced
      p.append(this.folds(`${c.id}#statement`, [el('span', 'small', redoing ? 'being formalised again · the signed statement, to be replaced'
        : `The Lean statement, signed${signer}`)], (b) => {
        b.append(readbackEl(st.readback));
        this.appendAudit(b, c, st);                  // the Lean definitions explained, kept after the signature
        b.append(this.assumptionsUsed(c, st)[0]);     // what it is under, and its drift, kept after the signature
        b.append(leanBox(st.lean || '', { statement: true }));
      }));
      const marks = c.marks || [];
      const after = this.claims.find(x => x.reformulates === c.id && !(x.marks || []).includes('refuted'));
      if (marks.includes('refuted') && after) {
        p.append(el('div', 'small', `formalised again as ${after.ref || after.short}`));     // one successor at a time
      } else if (!marks.includes('proved')) {
        // a signed statement can be wrong (a missing case, a false hypothesis): formalise it again, with the notes on the
        // row; the new version is signed afresh and the old signature stays with the old one (R-44, version 7). A
        // refuted row stays the record of what was refuted; formalising it again writes a new row.
        const refuted = marks.includes('refuted');
        const redo = el('button', null, redoing ? 'Re-formalizing…' : 'Re-formalize');
        redo.title = refuted ? 'a new row with the same prose and ink, formalised with this row\'s notes and its counterexample; this row stays refuted'
          : 'formalise the claim again, with the notes on this row; the new statement replaces this one once you sign it';
        if (redoing) redo.disabled = true;
        redo.addEventListener('click', () => {
          redo.disabled = true; redo.textContent = 'Re-formalizing…';
          this.request(c.id, 'reformalise').catch((err) => { redo.disabled = false; redo.textContent = 'Re-formalize'; console.warn('request refused', err.message); });
        });
        const actions = el('div', 'actions');
        actions.append(redo);
        p.append(actions);
      }
    }
    return p;
  }

  /** 3. The Genius's answer: a row's answers are tabs, one shown at a time, and the tabs only show; the selected
   *  answer is ticked and is the row's plan, and another carries the button "Use as proof plan" (R-175). Its unchecked
   *  draft stands above while its checks run (R-233). */
  geniusPart(c) {
    const p = this.partEl('genius');
    const r = c.record || {};
    for (const mode of ['answer', 'ideas']) {
      const dr = (r.drafts || {})[mode];
      if (dr) p.append(draftBlock(dr, ((r.notes) || []).filter(n => n.lane === 'genius').pop() || null, this.ctx(c), !!r.geniusWork));
    }
    let answers = r.answers || [];
    if (!answers.length) answers = ['answer', 'ideas'].map(m => (r.replies || {})[m]).filter(Boolean);
    if (!answers.length) return this.withGeniusWork(c, p);
    const selected = answers.find(a => a.id === r.selected) || answers[answers.length - 1];
    const shownId = this.viewed.get(c.id);
    const shown = answers.find(a => a.id === shownId) || selected;
    if (answers.length > 1) {
      const tabs = el('div', 'answer-tabs');
      tabs.setAttribute('role', 'tablist');
      answers.forEach((a, i) => {
        const when = a.t0 ? new Date(a.t0).toTimeString().slice(0, 5) : '';
        const t = el('span', `answer-tab${a === shown ? ' on' : ''}${a === selected ? ' selected' : ''}`,
          `${i + 1} · ${a.mode === 'ideas' ? 'Ideas' : a.stage === 'quick' ? 'Quick answer' : 'Answer'}${when ? ` · ${when}` : ''}${a === selected ? ' ✓' : ''}`);
        t.setAttribute('role', 'tab');
        t.title = a === selected ? 'the selected answer: the plan Prove uses' : 'show this answer';
        t.addEventListener('click', (e) => { e.stopPropagation(); this.viewed.set(c.id, a.id); this.render(); });
        tabs.append(t);
      });
      p.append(tabs);
      if (shown === selected) p.append(el('div', 'small plan-of', 'the selected answer: the plan Prove uses'));
      else {
        const use = el('button', 'use-plan', 'Use as proof plan');
        use.title = 'select this answer: Prove follows its steps';
        use.addEventListener('click', (e) => {
          e.stopPropagation(); use.disabled = true;
          this.selectAnswer(c.id, shown.id).then(() => this.viewed.delete(c.id)).catch(() => { use.disabled = false; });
        });
        const row = el('div', 'verbs');
        row.append(use);
        p.append(row);
      }
      // a note on a step of another answer stays with that answer, and says so
      answers.forEach((a, i) => {
        if (a === shown) return;
        for (const [k, st] of (a.steps || []).entries()) for (const n of st.notes || []) {
          p.append(el('div', 'small', `${n.ref} on ${c.ref}.${k + 1} of answer ${i + 1}, not followed under answer ${answers.indexOf(shown) + 1}`));
        }
      });
    }
    const rp = shown;
    const pending = (r.requests || []).some(q => q.verb === 'try harder' && !requestDone(q, r));
    if (rp.asked) p.append(this.askedBlock(c, rp.asked));
    const blk = replyBlock(rp, (replyId, item) => this.adopt(c.id, replyId, item),
      rp.mode === 'answer' && rp === (r.replies || {}).answer ? { ask: () => this.request(c.id, 'try harder'), pending } : null,
      { rows: this.planRows(c, rp), view: r.plan, ref: c.ref,
        // a question's answer, formalised as a claim row on a tap; the question stays a question
        answer: c.kind === 'question' && rp.mode === 'answer' && rp.outcome === 'answered'
          ? { done: this.claims.find(x => x.answerOf === c.id && x.replyId === rp.id) || null,
              tap: () => this.adopt(c.id, rp.id, 'answer').then((ack) => {
                const id = ((ack || {}).claimIds || [])[0];
                return id ? this.request(id, 'formalise') : ack;
              }) } : null },
      this.ctx(c));
    // written with definitions changed since: folded away, so the old reading is not taken for the page's
    p.append(rp.outdated ? outdatedFold(blk, rp.outdated, VERB_NAME[replyVerb(rp, r)] || 'tapping it again') : blk);
    const head = p.querySelector('.part-head');       // the part's heading first, above the answers' tabs
    if (head && p.firstChild !== head) p.prepend(head);
    return this.withGeniusWork(c, p);
  }

  /** The Genius part with its newest job's stages (R-294): at work, under the draft it is writing (under the part's
   *  heading while there is none yet); once its checked answer is in, folded at the part's end. */
  withGeniusWork(c, p) {
    const gw = this.geniusWorkBlock(c);
    if (!gw) return p;
    const done = /#done$/.test(gw.dataset.fold || '');            // opened by a tap or not, it stays at the end
    if (done) { p.append(gw); return p; }
    let head = p.querySelector('.part-head');
    if (!head) { head = partHead('The Genius', gw.classList.contains('open') && /· at work/.test(gw.textContent) ? 'at work' : ''); p.prepend(head); }
    const drafts = p.querySelectorAll(':scope > .reply.draft');
    (drafts.length ? drafts[drafts.length - 1] : head).after(gw);      // the answer as drafted first, then how it is being made
    return p;
  }

  /** 4. The proof, on a claim or an example: the Critic's breakdown as text; folded, the certificate with the Lean as
   *  the kernel accepted it, the hidden steps as a tree of folds, the Mathlib lemmas offered; a stuck search's plan. */
  proofPart(c) {
    const p = this.partEl('proof');
    const r = c.record || {};
    const marks = c.marks || [];
    if ((marks.includes('proved') || marks.includes('refuted')) && r.certificate) {
      const ce = r.certificate;
      const refuted = marks.includes('refuted');
      p.append(partHead(refuted ? 'Refutation' : 'Proof', `${ce.pending ? `compiled by Lean, ${ce.gaveUp ? 'not certified' : 'certificate pending'}` : 'checked by Lean'}${r.breakdown ? ' · explained by the Critic' : ''}`));
      if (!r.breakdown) p.append(el('p', 'pending', 'The Critic is writing the explanation; until then the proof is shown as incomplete.'));
      if (r.breakdown) {
        const bd = proseEl('div', 'breakdown', r.breakdown.text);
        const last = [...bd.querySelectorAll('p')].pop() || bd;
        last.append(el('span', 'qed', '\u220e'));       // ∎: where the proof ends and the next part begins
        p.append(bd);
      }
      // compiled against the signed statement; the certificate check runs in the background and makes it final (R-272)
      if (ce.pending && !ce.gaveUp) p.append(el('p', 'pending', 'certificate pending: the proof is shown dashed until the certificate check accepts it; a refusal takes it back'));
      // a proof taken from a closed hidden step that says the same (R-188): said, for the same reason
      if (ce.fromTree) p.append(inlineEl('div', 'small', `from ${ce.fromTree.ref ? `${ce.fromTree.ref}'s tree` : 'a tree on this page'}: ${ce.fromTree.title || 'a hidden step'}, which says the same, closed by the kernel · no search`));
      p.append(this.workBlock(c));     // how it was found, folded, the certificate its last stage (R-291, R-292)
    } else if (r.work) {
      // what the Formaliser is doing, task by task, open until the answer is found (R-291)
      p.append(partHead('Not proved yet', 'Formaliser'), this.workBlock(c));
    } else if (marks.includes('open') && r.search && c.signedStatementId && !(c.outdated && r.search.statementId === c.outdated.statementId)) {
      // the search of the statement the row stands on now; an outdated row's old search is behind its old proof
      const s = r.search;
      p.append(partHead('Not proved yet', 'Formaliser'));
      p.append(el('p', 'small search', `The search is ${s.status}${s.turn ? `, turn ${s.turn} of ${s.maxTurns}` : ''}${s.lastMessage ? `: ${s.lastMessage}` : ''}${s.note ? ` · ${s.note}` : ''}`));
    }
    const plan = (r.replies || {}).plan;      // a stuck search's skeleton (R-115)
    if (plan) p.append(replyBlock(plan, (replyId, item) => this.adopt(c.id, replyId, item), null, { rows: this.planRows(c, plan), view: r.plan, ref: c.ref }, this.ctx(c)));
    // a page recorded before the work events, not proved: its tree and its lookups as stages all the same (R-292)
    if (!r.work && !p.querySelector('.fold.work') && ((r.rejectedProofs || []).length || (r.tree && (r.tree.nodes || []).length) || ((r.lemmas || {}).candidates || []).length
      || ((r.lemmas || {}).closings || []).some(k => k.closed))) {
      if (!p.querySelector('.part-head')) p.append(partHead('Not proved yet', 'Formaliser'));
      p.append(this.workBlock(c));
    }
    return p;
  }

  /** 5. The evidence: the Experimenter's latest run as text, the runs folded, each with its program and output; the
   *  Critic's attack; the figures drawn for the row. */
  evidencePart(c) {
    const p = this.partEl('evidence-part');
    const r = c.record || {};
    if ((r.evidence || []).length) p.append(evidenceBlock(r.evidence, (id) => this.fetchEvent(id), r.evidenceEarlier || 0, this.ctx(c), this.fetched));
    const attack = (r.replies || {}).attack;
    if (attack) {
      const blk = replyBlock(attack, (replyId, item) => this.adopt(c.id, replyId, item), null, null, this.ctx(c));
      p.append(attack.outdated ? outdatedFold(blk, attack.outdated, VERB_NAME[replyVerb(attack, r)] || 'tapping it again') : blk);
    }
    // figures an agent drew for this row (server/figures.py): each a row of its own, kind diagram; forgetting either
    // leaves the other, and the ink stays until it is erased
    for (const f of r.figures || []) {
      const a = el('div', 'lit-row');
      a.append(inlineEl('span', 'small', `📐 ${f.ref} · ${f.caption}`));      // a caption is one field of an agent's prose
      a.style.cursor = 'pointer';
      a.addEventListener('click', (e) => { if (!onLink(e)) this.select(f.claimId); });
      p.append(a);
    }
    return p;
  }

  /** 6. The sources: the passage a `known` row rests on, verbatim; a row from the literature's own source; what
   *  Literature found and searched; what was looked up outside. */
  sourcesPart(c) {
    const p = this.partEl('sources');
    const r = c.record || {};
    const marks = c.marks || [];
    // A row from the literature: its prose is the Librarian's typeset restatement, so the source's own words stand here.
    const source = c.proposedBy === 'librarian' && (r.citations || []).find(x => x.fromCitationId);
    if (source && source.typeset) {
      p.append(passageEl(source, 'passage source'));
      p.append(el('div', 'small', `verbatim from ${source.label} · the statement above is typeset by the Librarian from it`));
    } else if (source && !(marks.includes('known') && (r.citations || []).includes(source))) {      // a reference entry: the row's words are the entry's own, copied by the server; say whose they are (CC BY-SA)
      const credit = el('div', 'small', `as stated in ${source.label} · ${source.licence || ''} `);
      { const a = el('a', null, 'source'); if (linkOut(a, source.url)) credit.append(a); }
      p.append(credit);
    }
    if (marks.includes('known')) {
      // a step's passage is shown on its step; on the claim that step became when it was adopted, it is the claim's own
      for (const ci of (r.citations || []).filter(x => (!x.replyId || x.ofStep) && !x.requestId && !(x.sense && x.sense.agreed === false))) {
        const head = el('p', 'short cite', `${ci.label}${ci.polarity === 'negates' ? (c.kind === 'question' ? ' · the answer is no' : ' · states that the claim is false') : ''}`);
        if (ci === source) { const a = el('a', null, 'source'); if (linkOut(a, source.url)) head.append(' · ', a); }     // the entry the row's words are copied from
        p.append(partHead('Source', 'Librarian · verbatim'), head, passageEl(ci));
        const loc = ci.locator || {};
        const where = ci.sourceKind === 'reference' ? ci.licence : ci.paperRef ? `${ci.paperRef}, a paper on this page` : `arXiv:${ci.paperId}`;
        p.append(el('div', 'small', [ci.title, where, ci.sourceKind !== 'reference' && loc.page != null ? `p. ${loc.page}` : null, ci.sourceKind !== 'reference' && loc.paragraph != null ? `¶ ${loc.paragraph}` : null,
          ci.matched === 'reading' ? 'verbatim from the page as read by a model, not from the document\'s own text' : 'verbatim from the local copy'].filter(Boolean).join(' · ')));
        const id = ci.identified || null;
        if (id && id.status === 'published') p.append(el('div', 'small', `published${id.journalRef ? ` in ${id.journalRef}` : ''}${id.selfReported ? ' (as its authors say on arXiv)' : ''}${id.doi ? ` · doi:${id.doi}` : ''} · your copy`));
        else if (id && id.status === 'preprint') p.append(el('div', 'small', `a preprint: arXiv:${id.arxiv}${id.version || ''} · no publication found · your copy`));
        for (const note of [senseNote(ci), shelfNote(ci)]) if (note) p.append(note);
      }
    } else {
      // a passage that is in the paper but that the second reader takes differently: shown as found, never as known
      for (const ci of (r.citations || []).filter(x => !x.replyId && !x.requestId && x.sense && x.sense.agreed === false)) {
        p.append(el('p', 'small', `Found, not known · ${ci.label}`), passageEl(ci), senseNote(ci));
      }
    }
    // what the Literature taps on this row searched and found; what was found is a row of its own, with its own mark
    // each research task's report is a row of its own (R-288): named here, a tap away
    const reports = (r.literature || []).filter(l => l.kind === 'research' && l.reportRow);
    if (reports.length) {
      const line = el('p', 'short reports');
      p.append(partHead('Research', 'Librarian'));
      line.append('reported in ');
      reports.forEach((l, i) => {
        const a = el('a', 'ref-link report-row', l.reportRow.ref); a.href = '#';
        a.title = 'the report, a row of its own';
        a.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); this.select(l.reportRow.claimId); });
        line.append(a, l.verdict ? ` (${VERDICT_WORDS[l.verdict] || l.verdict})` : '', i < reports.length - 1 ? ', ' : '');
      });
      p.append(line);
    }
    const lit = (r.literature || []).filter(l => !l.reportRow).slice(-1)[0];
    if (lit) {
      const line = el('p', 'short');
      const research = lit.kind === 'research';
      p.append(partHead(research ? 'Research' : 'Literature', 'Librarian'));
      if ((lit.rows || []).length) {
        line.append('found ');
        lit.rows.forEach((row, i) => {
          const a = el('a', 'ref-link lit-row', row.ref || row.short); a.href = '#';
          a.title = row.smallPrint || '';
          a.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); this.select(row.claimId); });
          line.append(swatches(row.marks, true), a, i < lit.rows.length - 1 ? ', ' : '');
        });
      } else line.append('nothing found that states it');
      p.append(line);
      if (research) p.append(this.researchDetail(c, lit));      // its verdict, counts, and the report behind a fold
      const places = { names: 'named theorems', shelf: 'your papers', zbmath: 'zbMATH', crossref: 'Crossref', arxiv: 'arXiv',
        theorems: 'TheoremSearch', s2: 'Semantic Scholar', web: 'the web', fetch: 'pages read' };
      p.append(this.folds(`${c.id}#searched`, [el('span', 'small', 'what was searched')],
        (b) => b.append(el('div', 'small', `searched ${(lit.searched || []).map(s => `${places[s.where] || s.where} (${s.hits})`).join(', ') || 'nothing'}${lit.note ? ` · ${lit.note}` : ''}`))));
    }
    if ((r.lookups || []).length) {
      p.append(this.folds(`${c.id}#lookups`, [el('span', 'small', `looked up outside, by the Librarian · ${r.lookups.length} quer${r.lookups.length === 1 ? 'y' : 'ies'}`)],
        (b) => b.append(lookupsBlock(r.lookups))));
    }
    return p;
  }

  /** A research task's report, a row of its own (R-288): the verb that asks again; its text along its own headings,
   *  each a fold when the report is long, the bottom line open; its sources, the report's own last section; and the
   *  record last, with where it was asked, the question, the plan, every query and page, the target and what it cost.
   *  Its text is fetched from the record when the row unfolds, once. No mark, no statement, no proof. */
  reportDetail(d, c) {
    const r = c.record || {};
    const rep = r.report;
    const notes = this.notesOn(c);
    if (notes.length) d.append(this.notesInDetail(notes));
    if (rep) {
      const verbs = el('div', 'verbs');
      const again = el('button', null, 'Research again');
      again.title = `a new research task on ${c.askedRef || 'the row it was asked on'}, with the same question`;
      again.addEventListener('click', (e) => {
        e.stopPropagation(); again.disabled = true;
        const q = (r.requests || [])[0] || {};
        this.request(c.reportOf, 'research', q.question ? { question: q.question } : {})
          .catch((err) => { again.disabled = false; console.warn('request refused', err.message); });
      });
      verbs.append(again);
      const vp = this.partEl('verbs-part'); vp.append(verbs); d.append(vp);
    }
    const body = this.partEl('report-text');
    if (!rep) {
      if (r.progress && r.progress.text) body.append(inlineEl('p', 'small progress', r.progress.text));
    } else if (rep.chars) {
      body.append(el('div', 'small', 'fetching the report…'));
      this.reportEvent(rep.id).then((ev) => {
        body.replaceChildren();
        const { lead, sections } = reportSections(ev.report || '');
        if (lead) body.append(proseEl('div', 'report-lead', lead));
        const long = sections.length > 1 && (ev.report || '').length > LONG_REPORT;
        sections.forEach((x, i) => {
          if (long) {
            body.append(this.folds(`${c.id}#sec#${i}`, [inlineEl('span', 'r-head', x.head)], (b) => b.append(proseEl('div', 'report-sec', x.body)),
              { open: i === 0, cls: 'r-sec' }));
          } else body.append(inlineEl('h5', 'r-head', x.head), proseEl('div', 'report-sec', x.body));
        });
        if (rep.cut) body.append(el('p', 'small', `the report stops here: it was ${rep.cut.toLocaleString()} characters, and the record keeps ${rep.chars.toLocaleString()}`));
      }).catch((err) => { body.replaceChildren(el('div', 'small', `could not fetch the report: ${err.message || err}`)); });
    } else body.append(el('p', 'small', rep.note || 'the task wrote no report'));
    if (body.childNodes.length) d.append(body);
    d.append(this.reportRecord(c));
    return d;
  }

  /** A report's literature event, fetched from the record once and kept for the next render. */
  reportEvent(id) {
    const key = `research:${id}`;
    if (!this.fetched.has(key)) this.fetched.set(key, this.fetchEvent(id));
    return Promise.resolve(this.fetched.get(key));
  }

  /** A report's record, folded last: where it was asked, its question, its target and what it cost; in folds its plan,
   *  its queries, the refused ones apart from those that found nothing (R-276), and the pages it read. */
  reportRecord(c) {
    const p = this.partEl('record');
    const r = c.record || {};
    const rep = r.report || {};
    const n = rep.counts || {};
    const mins = rep.seconds != null ? `${(rep.seconds / 60).toFixed(1)} min` : null;
    const head = ['The record', n.queries != null ? `${n.queries} quer${n.queries === 1 ? 'y' : 'ies'}${n.refused ? `, ${n.refused} refused` : ''}` : null,
      n.fetches ? `${n.fetches} page${n.fetches === 1 ? '' : 's'} read` : null, mins, spentWords(r.spent)].filter(Boolean).join(' · ');
    p.append(this.folds(`${c.id}#record`, [el('span', 'small', head)], (b) => {
      const tap = (r.requests || [])[0] || {};
      const origin = el('div', 'small origin', 'a research task on ');
      const on = this.claims.find(x => x.id === c.reportOf);
      if (on) {
        const a = el('a', 'ref-link asked-row', on.ref); a.href = '#';
        a.title = 'the row it was asked on';
        a.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); this.select(on.id); });
        origin.append(a);
      } else origin.append(c.askedRef || 'a row since forgotten');
      if (tap.t0) origin.append(`, tapped ${new Date(tap.t0).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}`);
      b.append(origin);
      const question = rep.question || tap.question;
      if (question) b.append(inlineEl('div', 'small question', `asked: ${question}`));
      if (rep.budget) b.append(el('div', 'small', `its target: $${Number(rep.budget.usd ?? 0).toFixed(2)} and ${rep.budget.minutes ?? '?'} minutes`));
      if (!rep.id) return;
      b.append(this.folds(`${c.id}#plan`, [el('span', 'small', 'the plan')], (b2) => {
        b2.append(el('div', 'small', 'fetching…'));
        this.reportEvent(rep.id).then((ev) => b2.replaceChildren(ev.plan ? proseEl('div', 'report-plan', ev.plan) : el('div', 'small', 'no plan was written')))
          .catch((err) => b2.replaceChildren(el('div', 'small', `could not fetch it: ${err.message || err}`)));
      }, { lazy: true, cls: 'list' }));
      b.append(this.folds(`${c.id}#queries`, [el('span', 'small', `the queries${n.queries != null ? ` · ${n.queries}` : ''}`)], (b2) => {
        b2.append(el('div', 'small', 'fetching…'));
        this.reportEvent(rep.id).then((ev) => {
          b2.replaceChildren();
          const groups = [['Found something', q => q.outcome === 'answered' && q.found], ['Found nothing', q => q.outcome === 'answered' && !q.found],
            ['Did not answer', q => q.outcome === 'failed'], ['Refused, not sent', q => q.outcome === 'refused']];
          for (const [title, keep] of groups) {
            const qs = (ev.queries || []).filter(keep);
            if (!qs.length) continue;
            b2.append(el('h5', null, `${title} (${qs.length})`));
            const ul = el('ul', 'queries');
            for (const q of qs) ul.append(el('li', 'small', `${q.service}: “${q.query}”${q.found ? ` · ${q.found}` : ''}${q.reason ? ` · ${q.reason}` : ''}`));
            b2.append(ul);
          }
          if (!b2.childNodes.length) b2.append(el('div', 'small', 'no query was sent'));
        }).catch((err) => b2.replaceChildren(el('div', 'small', `could not fetch them: ${err.message || err}`)));
      }, { lazy: true, cls: 'list' }));
      if (n.fetches) {
        b.append(this.folds(`${c.id}#pages`, [el('span', 'small', `the pages read · ${n.fetches}`)], (b2) => {
          b2.append(el('div', 'small', 'fetching…'));
          this.reportEvent(rep.id).then((ev) => {
            const ul = el('ul', 'queries');
            for (const f of ev.fetches || []) ul.append(el('li', 'small', `${f.url} · ${f.outcome || '?'}${f.reason ? ` · ${f.reason}` : ''}${f.possibleSearch ? ' · a possible search' : ''}`));
            b2.replaceChildren(ul);
          }).catch((err) => b2.replaceChildren(el('div', 'small', `could not fetch them: ${err.message || err}`)));
        }, { lazy: true, cls: 'list' }));
      }
    }, { cls: 'record' }));
    return p;
  }

  /** A research task's record (agents/research.py): its verdict and counts in one line, and in a fold, fetched from the
   *  record when it opens, its plan, its report and every query, the refused ones apart from those that found nothing
   *  (R-65, R-276). It only shows, so it is a fold, not a button (R-278). */
  researchDetail(c, lit) {
    const box = el('div', 'research');
    const said = { stated: 'the report says a work states it', related: 'related works, none states it', 'not found': 'nothing found' };
    const n = lit.counts || {};
    box.append(el('div', 'small', [said[lit.verdict] || (lit.note ? lit.note : 'no report'),
      `${n.queries || 0} quer${n.queries === 1 ? 'y' : 'ies'}`, n.refused ? `${n.refused} refused` : null,
      n.fetches ? `${n.fetches} page${n.fetches === 1 ? '' : 's'} read` : null].filter(Boolean).join(' · ')));
    box.append(this.folds(`${c.id}#research-${lit.id}`, [el('span', 'small', 'the report and its queries')], (b) => {
      b.append(el('div', 'small', 'fetching…'));
      // fetched once and kept for the next render, which every event of the page makes
      const key = `research:${lit.id}`;
      if (!this.fetched.has(key)) this.fetched.set(key, this.fetchEvent(lit.id));
      Promise.resolve(this.fetched.get(key)).then((ev) => {
        b.replaceChildren();
        if (ev.plan) b.append(el('h5', null, 'Plan'), reportEl(ev.plan));
        b.append(el('h5', null, 'Report'), ev.report ? reportEl(ev.report) : el('p', 'small', ev.note || 'no report'));
        const groups = [['Found something', q => q.outcome === 'answered' && q.found], ['Found nothing', q => q.outcome === 'answered' && !q.found],
          ['Did not answer', q => q.outcome === 'failed'], ['Refused, not sent', q => q.outcome === 'refused']];
        for (const [title, keep] of groups) {
          const qs = (ev.queries || []).filter(keep);
          if (!qs.length) continue;
          b.append(el('h5', null, `${title} (${qs.length})`));
          const ul = el('ul', 'queries');
          for (const q of qs) ul.append(el('li', 'small', `${q.service}: “${q.query}”${q.found ? ` · ${q.found}` : ''}${q.reason ? ` · ${q.reason}` : ''}`));
          b.append(ul);
        }
        const pages = ev.fetches || [];
        if (pages.length) {
          b.append(el('h5', null, `Pages (${pages.length})`));
          const ul = el('ul', 'queries');
          for (const f of pages) ul.append(el('li', 'small', `${f.url} · ${f.outcome || '?'}${f.reason ? ` · ${f.reason}` : ''}${f.possibleSearch ? ' · a possible search' : ''}`));
          b.append(ul);
        }
      }).catch((err) => { b.replaceChildren(el('div', 'small', `could not fetch the report: ${err.message || err}`)); });
    }, { lazy: true, cls: 'list research-report' }));
    return box;
  }

  /** 7. The record, folded last: what the row stands on in small print, what it has cost, the taps, what each job was
   *  told with its calls, seconds and money, each prompt in a fold fetched from the record when it opens, and what a
   *  job tried before it ended. */
  recordPart(c) {
    const p = this.partEl('record');
    const r = c.record || {};
    const told = r.told || [];
    const cost = spentWords(r.spent);
    const kept = (c.evidence && c.evidence.outputs) || [];
    const head = [`The record`, told.length ? ` · told ${told.length}` : '', cost ? ` · ${cost}` : ''].join('');
    p.append(this.folds(`${c.id}#record`, [el('span', 'small', head)], (b) => {
      b.append(el('div', 'small origin', originWords(c, this.claims, this.tutoring)));     // where the row came from
      b.append(el('div', 'small small-print', `${(c.marks || []).join(' + ')} · ${c.smallPrint || ''}`));
      const steps = (r.certificate && r.certificate.steps) || [];
      if (steps.length) {                 // why the mark holds, for whoever checks it: each step of the certificate check
        const passed = steps.filter(x => x.ok === true).length, skipped = steps.filter(x => x.ok == null).length;
        b.append(this.folds(`${c.id}#certificate-check`, [el('span', 'small', `Certificate check: ${passed} of ${steps.length} steps passed${skipped ? `, ${skipped} not run` : ''}`)],
          (b2) => b2.append(...steps.map(x => el('div', 'small step', `${x.name}: ${x.ok === true ? 'passed' : x.ok === false ? `failed${x.detail ? ` · ${x.detail}` : ''}` : 'not run'}`))),
          { cls: 'list' }));
      }
      if (kept.length) {                  // why the job ended, shown: each refused attempt with its Lean and errors
        const a = el('a', 'log-link small', kept.length === 1 ? 'the attempt' : `the ${kept.length} attempts`);
        a.href = '#'; a.title = 'open what the job tried, and why each was refused';
        a.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); this.showOutputs(kept, `${c.ref || 'row'} · what the job tried`); });
        b.append(a);
      }
      const taps = (r.requests || []).filter(q => !q.stop);
      if (taps.length) b.append(el('div', 'small', `taps: ${taps.map(q => `${q.verb}${q.t0 ? ` (${new Date(q.t0).toTimeString().slice(0, 5)})` : ''}`).join(', ')}`));
      for (const t of told) b.append(this.toldLine(c, t));
    }, { cls: 'record' }));
    return p;
  }

  /** One job's told record (the one input that was not on the record before): what it was told and pulled, its calls,
   *  seconds and money; its whole prompt in a fold, fetched from the record when it opens, never pushed. */
  toldLine(c, t) {
    const row = el('div', 'job');
    const words = [`${t.agent} · ${t.verb}`, `told ${(t.definitions || []).join(', ') || 'no definitions'}`, `index of ${t.index}`,
      (t.notes || []).length ? `notes ${t.notes.join(', ')}` : null, (t.pulled || []).length ? `pulled ${t.pulled.join('; ')}` : null,
      `${t.calls} call${t.calls === 1 ? '' : 's'}`, t.seconds != null ? `${t.seconds} s` : null, t.cost != null ? `$${Number(t.cost).toFixed(4)}` : null,
      t.status, t.models ? `on ${t.models}` : null, (t.where || []).length ? `went to ${t.where.join(', ')}` : null].filter(Boolean);
    row.append(el('div', 'small', words.join(' · ')));
    row.append(this.folds(`${c.id}#prompt#${t.id}`, [el('span', 'small', 'the prompt')],
      (b) => b.append(fetchedPre(this.fetched, `prompt:${t.id}`, () => this.fetchEvent(t.id), (whole) => whole.prompt || '(no prompt kept)')),
      { lazy: true, cls: 'prompt' }));
    return row;
  }

  /** The fold kit and the keys a row's parts are kept open by, for reply.js. */
  ctx(c) {
    // a row proved or refuted, or one with no proof of its own (a question): estimates and routes to a proof say nothing there
    const decided = (c.marks || []).some(m => m === 'proved' || m === 'refuted') || !provable(c);
    return { fold: this.folds, key: c.id, select: (id) => this.select(id), decided };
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
    d.append(leanBox(st.decl || st.lean || '', { statement: true }));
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
      const left = el('div', 'side'); left.append(el('div', 'small', `${ref} as signed`), readbackEl(now.readback), leanBox(now.decl || ''));
      const right = el('div', 'side'); right.append(el('div', 'small', 'as proposed'), readbackEl(o.readback), leanBox(o.decl || ''));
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
      lean.append(el('summary', null, 'its Lean'), leanBox(st.decl || st.lean || '', { statement: true }));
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
    d.append(el('h4', null, 'Lean definitions explained'));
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
    d.append(leanBox(st.lean || '', { statement: true }));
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
    d.append(leanBox(st.binders || '', { statement: true }));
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
    this.appendAudit(d, c, st);       // the names explained, under what it says: a step of the sign-off (invariant 3)
    // how it was stated, one tap away: a preamble that needs no reading, who wrote it and how
    const how = el('div', 'how-stated');
    const pre = preambleIndicator(st);
    (pre.classList.contains('ok') ? how : d).append(pre);
    const [used, unsigned0] = this.definitionsUsed(st);
    d.append(used);
    const [under, unsignedA, staleA] = this.assumptionsUsed(c, st);
    d.append(under);
    const unsigned = [...unsigned0, ...unsignedA];
    const [offers, waitingOffers] = this.offersBlock(c, st);
    d.append(offers);
    if (st.trivial) {                              // the trivial step's statement (R-293): Sign proves it, no search
      d.append(inlineEl('div', 'ind trivial', `**Trivial**: ${st.trivial.why || 'settled by computation'}. Sign proves it by computation, `
        + 'with no search; Re-formalize states it again without this shortcut.'));
    }
    if (st.trivialBy) {                            // a warning before signing, not a gate and not a mark
      d.append(el('div', 'ind gap', `⚠ This follows from its own hypotheses (\`${st.trivialBy}\` closes it): it may say less than the claim.`));
    }
    const temp = st.temperature != null ? `, at temperature ${st.temperature}` : '';
    if (st.pipeline === 'sage') {         // the statement stage, the default (the gear chooses)
      const r = st.rater || {};
      const scores = ['semantic_match', 'exactness', 'naturality', 'descriptive_precision'].filter(k => r[k] != null).map(k => `${k.replace('_', ' ')} ${r[k]}`).join(', ');
      how.append(el('div', 'small', st.fromNote ? 'Written by Sage: the Lean of your note, as it stands'
        : `Written by Sage (Hirtz, Jafarrahmani et al.) in ${st.rounds || '?'} round${st.rounds === 1 ? '' : 's'}${temp}${scores ? ` · its Rater: ${scores}` : ''}`));
    } else if (st.trivial) how.append(el('div', 'small', `Written in one call, asked whether the claim is trivial${temp}; Lean closed it as the check of triviality does`));
    else if (temp) how.append(el('div', 'small', `Written by the Formaliser${temp}`));
    for (const g of st.gaps || []) {                // a notion Mathlib has only approximately: seen before signing
      const w = el('div', 'ind gap', '⚠ Not in Mathlib as such: ');
      w.append(inlineEl('span', null, g));
      d.append(w);
    }
    const record = c.record || {};
    const superseded = record.gap && (record.gap.t0 || 0) > (st.t0 || 0);      // a later attempt found nothing; this one is kept
    d.append(el('h4', null, `The Lean statement${st.version > 1 || superseded ? ` · formalisation ${st.version || 1}` : ''}${superseded ? ` · kept: attempt ${record.gap.version || '?'} found nothing` : ''}`));
    d.append(leanBox(st.lean || '', { statement: true }));
    if (how.childNodes.length) d.append(this.folds(`${c.id}#how-stated`, [el('span', 'small', 'How it was stated')], (b) => b.append(how)));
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
    sign.title = 'freeze this statement: every proof is checked against it, and no search starts before it is signed';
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
    return d;
  }
}
