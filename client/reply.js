// What the Genius wrote under a claim (Figure 8 of doc/spec/5-agents/genius.md), and what the Experimenter and the
// Librarian's lookups left.
// Everything here is open: the panel shows provenance, never a confidence, and no mark of its own. A step becomes a claim
// by one tap on "adopt", a row of the step's own kind (claim, definition, example; an idea may be a question); from then on
// the step shows the mark of the row it became.

import { passageEl } from './math.js';
import { inlineEl, inlineNodes } from './prose.js';
import { ICONS } from './icons.js';

const MARK_CLASS = { proved: 'p', known: 'k', open: 'o', refuted: 'r', answered: 'a' };
const LABEL_TITLE = {
  derived: 'argued here, from the page and the earlier steps',
  remembered: 'a result from memory: a recollection until the Librarian finds the passage (R-59)',
  assumed: 'used without argument: what a paper would call standard or well known',
  defined: 'a definition introduced here: it asserts nothing',
  lemma: 'a lemma of the plan: still to be proved, each on a row of its own',
  idea: 'not asked: a generalisation, a sharper question, a connection',
};

/** A step the Prove's forecast shows to be costly: it failed its first round or split, or, predicted, the
 * coverage lookup found Mathlib lacking something it needs. Beside `hard`, with its own meaning. */
function costlyEl(c) {
  if (!c) return null;
  const k = el('span', `costly${c.predicted ? ' predicted' : ''}`, c.predicted ? 'costly?' : 'costly');
  k.title = `costly${c.predicted ? ' (expected)' : ''}: ${c.why || ''}` + (c.cost ? ` · $${Number(c.cost).toFixed(2)} so far` : '');
  return k;
}

/** The forecast's line at the top of a plan (doc/spec/4-proof/forecast.md): where its Prove will most likely end in
 * money and time, as a frequency; a red cross for "not today", the warning sign in the hold's colour for "past the
 * hold". */
export function forecastEl(f) {
  if (!f || !f.line) return null;
  const d = el('div', `forecast${f.sign ? ` ${f.sign}` : ''}`);
  if (f.sign) {
    const i = el('i', f.sign === 'cross' ? 'fc-cross' : 'fc-warn');
    i.innerHTML = f.sign === 'cross' ? ICONS.cross : ICONS.warn;
    i.title = f.sign === 'cross' ? 'not today' : 'triggers the automatic spending hold';
    d.append(i);
  }
  const stage = { plan: 'at the plan', prove: 'at the Prove', first: 'after the first rounds', running: 'as it runs', end: 'at its end' }[f.stage] || '';
  d.append(el('span', 'small', `Prove: ${f.line}`));
  d.title = `the forecast ${stage}, for this claim alone, as if nothing else ran; information only, it changes nothing`
    + (f.calibrated === false && f.p50 != null ? '\nuncertain: on the recorded proofs, forecasts like this one were often wrong' : '')
    + (f.proofChance ? `\n${f.proofChance}` : '')
    + (f.ended ? `\nthe run ended at $${Number(f.ended.cost).toFixed(2)} (${f.ended.status})` : '');
  return d;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

// What a step or an idea becomes when it is adopted: the margin's icon for its kind, none for a claim.
const KIND_ICON = { definition: 'def', example: 'e.g', question: '?' };
const ADOPT_TITLE = {
  claim: 'make this a claim of your own in the margin: open, proposed by the Genius, ready to formalise',
  definition: 'make this a definition of your own in the margin: every job on the page is given it; it is never proved',
  example: 'make this an example of your own in the margin: open, proposed by the Genius, to check or formalise',
  question: 'make this a question of your own in the margin: the Genius answers it',
};

/** Several texts of an agent's in one line, after `head` and with `sep` between them: each is read on its own, so a
 *  mark left open in one does not reach the next. */
function joined(tag, cls, head, texts, sep) {
  const e = el(tag, cls, head);
  texts.forEach((t, i) => e.append(...(i ? [sep] : []), ...inlineNodes(t)));
  return e;
}

function part(p, label, number, reply, adopt) {
  label = label || 'lemma';         // a plan's lemmas carry no label: one still to be proved, not "assumed"
  const row = el('div', 'step');
  row.append(el('b', null, number));
  const tag = el('span', `tag ${label}`, label);
  tag.title = LABEL_TITLE[label] || '';
  const kind = p.kind || 'claim';
  if (KIND_ICON[kind]) {
    const k = el('i', 'kd text', KIND_ICON[kind]);
    k.title = `a ${kind}: adopted, it is a row of this kind`;
    tag.prepend(k);
  }
  row.append(tag);
  const body = el('div', 'body');
  if (p.title) body.append(inlineEl('div', 'step-title', p.title));
  body.append(inlineEl('div', null, p.text));
  if (p.hypotheses && p.hypotheses.length) body.append(joined('div', 'small', 'hypotheses: ', p.hypotheses, '; '));
  for (const n of p.notes || []) body.append(inlineEl('div', 'small step-note', `${n.ref}: ${n.prose}`));     // a note on this step
  if (p.citation) {
    const loc = p.citation.locator || {};
    // a passage the Critic reads differently was still found: it is shown, and its own note says it gives no mark.
    // "not found in the local index" under an entry the index holds sent the mathematician looking for one.
    const disputed = p.citation.sense && p.citation.sense.agreed === false;
    body.append(passageEl(p.citation));
    const scan = p.citation.sourceKind === 'public-domain';       // an old work's scan, downloaded out of copyright
    const from = p.citation.sourceKind ? p.citation.licence : `arXiv:${p.citation.paperId}`;      // a reference entry or a review is not an arXiv paper
    body.append(el('div', 'small', [disputed ? `found under that name · ${p.citation.label}` : `found · ${p.citation.label}`, from,
      (!p.citation.sourceKind || scan) && loc.page != null ? (loc.printed ? `printed p. ${loc.printed} (leaf ${loc.page})` : scan ? `leaf ${loc.page} of the scan` : `p. ${loc.page}`) : null,
      scan ? 'verbatim from the scan’s OCR text (R-6)' : 'verbatim from the local copy (R-6)'].filter(Boolean).join(' · ')));
    if (scan && p.citation.url) {
      const a = el('a', 'small', 'the scan'); a.href = p.citation.url; a.target = '_blank'; a.rel = 'noopener';
      body.append(a);
    }
    if (p.citation.sameResult) body.append(sameResultNote(p.citation.sameResult));
    for (const note of [senseNote(p.citation), shelfNote(p.citation)]) if (note) body.append(note);
    if (p.reference && p.reference.exists && p.reference.differs.length) body.append(referenceNote(p.reference, p.source, false));
  } else if (label === 'remembered' && p.reference && p.reference.exists) {
    body.append(referenceNote(p.reference, p.source, true));
  } else if (label === 'remembered' && p.notFound) {
    // where it was looked for, from the server (server/marks.not_found_in)
    body.append(el('div', 'small recollection', `remembered${p.source ? ` as “${p.source}”` : ''} · ${p.notFound}`));
  } else if (label === 'remembered') {
    const looked = p.reference ? ` · looked for in ${p.reference.queries} quer${p.reference.queries === 1 ? 'y' : 'ies'} (zbMATH, Crossref, arXiv)` : '';
    const why = p.reference && p.reference.note ? ` · ${p.reference.note}` : '';
    body.append(el('div', 'small recollection', `remembered${p.source ? ` as “${p.source}”` : ''} · not found${p.reference ? '' : ' in the local index'}${looked}${why}`));
  }
  row.append(body);
  if (p.adopted) {
    const a = el('div', 'adopted');               // under the step, at full width: the mark is the adopted claim's, not the reply's
    // the open box is a claim's (margin.js marker): a row of another kind shows only a mark it has earned
    for (const m of p.adopted.marks || []) if (kind === 'claim' || m !== 'open') a.append(el('span', `mk ${MARK_CLASS[m] || 'o'}`));
    a.append(el('span', 'small', ` adopted · ${p.adopted.smallPrint}`));
    a.title = `this step is now a ${kind} of its own in the margin; a mark shown is that row's`;
    const ck = costlyEl(p.costly);
    if (ck) a.append(' ', ck);
    body.append(a);
    row.append(el('span'));
  } else {
    const b = el('button', 'adopt', 'adopt');
    b.title = (ADOPT_TITLE[kind] || ADOPT_TITLE.claim).replace('proposed by the Genius', `proposed by the ${reply.mode === 'attack' ? 'Critic' : 'Genius'}`);
    const end = el('span', 'step-end');
    if (p.hard) {                                 // where the difficulty lies: a hint for what to adopt, nothing more
      const h = el('span', 'hard', 'hard');
      h.title = p.hardBy ? `hard: ${p.hardBy}` : 'hard: the Genius says the difficulty lies here';
      end.append(h, ' ');
    }
    const ck = costlyEl(p.costly);
    if (ck) end.append(ck, ' ');
    if (!adopt) {                                 // an unchecked draft's step: nothing to adopt until the checks end (R-233)
      row.append(end);
      return row;
    }
    b.addEventListener('click', () => {
      b.disabled = true;
      adopt(reply.id, p.item).catch((err) => {            // a refusal is said where the tap was, not only in the console
        b.disabled = false;
        b.textContent = `adopt · refused: ${err.message}`;
        console.warn('adopt refused', err.message);
      });
    });
    end.append(b);
    row.append(end);
  }
  return row;
}

/** Whose judgement put the local copy there. A paper the Librarian fetched after a keyword search says so (there
 *  is no shelf of the mathematician's to keep it on: a paper the mathematician wants read is attached to the page). */
export function shelfNote(citation) {
  const s = citation.shelf || {};
  if (s.by !== 'librarian') return null;
  const row = el('div', 'small shelf');
  row.append(el('span', null, `fetched by the Librarian${s.at ? ` on ${String(s.at).slice(0, 10)}` : ''}${s.version ? `, arXiv ${s.version}` : ''}`
    + `${s.journalRef ? `, ${s.journalRef}` : ', a preprint as far as arXiv says'}${s.query ? ` · found with “${s.query}”` : ''} · nobody chose this paper`));
  return row;
}

/** The Critic's second reading of what a verbatim passage says about the statement (R-6 checks the words, not their sense).
 *  `read` says which reading it was: the entry the index files under the very name the step gives is read as the theorem
 *  being quoted, not as a paragraph of somebody's paper (agents/prompts.SENSE_CHECK_NAMED). */
export function senseNote(citation) {
  const s = citation.sense;
  if (!s) return null;
  const how = s.read ? ` (${s.read})` : '';
  return inlineEl('div', `small sense${s.agreed ? '' : ' disputed'}`, s.agreed
    ? `read the same way by the Critic${how}${s.why || s.second ? `: ${s.why || s.second}` : ''}`
    : `the Librarian read it as “${s.first}”, the Critic as “${s.second}”${how}: ${s.why || ''} · it gives no mark`);
}

/** The publication a remembered step names, found in zbMATH, Crossref or arXiv and compared part by part by code
 *  (R-150). `alone`: no passage of it was read, so the step's words are still a recollection; it gives no mark. */
export function referenceNote(ref, source, alone) {
  const box = el('div', `small reference${ref.differs.length ? ' differs' : ''}`);
  const head = alone ? `remembered${source ? ` as “${source}”` : ''} · the reference exists: ` : 'the reference: ';
  box.append(document.createTextNode(head));
  const a = document.createElement(ref.url ? 'a' : 'span');
  if (ref.url) { a.href = ref.url; a.target = '_blank'; a.rel = 'noopener'; }
  a.textContent = ref.label + (ref.completedBy ? ` + ${ref.completedBy}` : '');
  box.append(a);
  const parts = [];
  // found by the authors and the year under the record's own title, which two models read as the same work
  if (ref.otherTitle) parts.push(`under the record's title “${ref.otherTitle}”, read by two models as the same work`);
  if (ref.agrees.length) parts.push(`agrees in ${ref.agrees.join(', ')}`);
  for (const d of ref.differs) parts.push(`${d.part}: remembered ${[].concat(d.given).join('; ')}, the record ${[].concat(d.record).join('; ')}`);
  if (ref.unknown.length) parts.push(`not in the record: ${ref.unknown.join(', ')}`);
  if (alone) parts.push('verbatim passage not checked · no mark');
  box.append(document.createTextNode(parts.length ? ` · ${parts.join(' · ')}` : ''));
  return box;
}

/** The Experimenter put the step and the theorem it names in the same variables and compared them. It settles algebra,
 *  never the mark: the Critic reads the passage once more with this in hand and decides alone (invariant 1). */
export function sameResultNote(same) {
  const said = { same: 'the same result, written differently', 'not the same': 'two different statements',
    undecided: 'could not settle it' }[same.verdict] || same.verdict;
  return inlineEl('div', 'small checked', `the Experimenter compared the two forms by computer algebra: ${said}`
    + `${same.why ? ` · ${same.why}` : ''} · it grants no mark`);
}

/** One reply: the question as read, the short answer, the steps, the Critic's open objections, further ideas, provenance.
 *  A quick answer (first stage: from memory, one quick reading by the Critic) says so and carries "Try harder", which asks
 *  for the thorough stage; `harder` is {ask(), pending} or null. */
/** The plan of the selected answer (doc/spec/4-proof/hidden-step-trees.md): its adopted claim steps are the conditions
 *  of the row's proof, the rest its hidden steps, searched when Prove starts the tree; a step becomes a row only by its
 *  own adopt, never all at once (a row of every step leaves rows that are forgotten). `plan` is the record's plan view
 *  and the row's ref. */
function planBlock(reply, plan) {
  const v = plan && plan.view;
  if (!v || v.replyId !== reply.id || !(v.conditions.length || v.hidden.length)) return null;
  const d = el('div', 'plan small');
  const adopted = v.conditions.map(x => `${x.ref} (${x.signed ? 'signed' : x.stated ? 'stated, not signed' : 'not stated'})`);
  d.append(el('div', null, `The plan of ${plan.ref || 'this row'}: ${adopted.length ? `adopted ${adopted.join(', ')}` : 'no step adopted'}`
    + (v.hidden.length ? ` · hidden: ${v.hidden.map(h => `${plan.ref ? `${plan.ref}.` : ''}${h.item.slice(1)}`).join(', ')}, searched when Prove starts` : '')));
  if (v.waits.length) d.append(el('div', 'ind gap waits', `Prove waits for the signature of ${v.waits.join(', ')}.`));
  return d;
}

// An attack of the Critic: what it found, in words; never "false", which only the kernel may say.
const ATTACK_HEADS = { counterexample: 'Attack, by the Critic: a counterexample', hole: 'Attack, by the Critic: a hole in the statement',
  stands: 'Attack, by the Critic: no hole found', unanswered: 'Attack, by the Critic: nothing found to say' };

/** What changed since an output was written among the definitions its job was told (server/store._outdated_since):
 *  "written with d1, forgotten since", "written before d1, d3 were reordered". */
export function outdatedWords(gone) {
  return (gone || []).map(g => g.why === 'reordered' ? `written before ${g.ref} were reordered` : `written with ${g.ref}, ${g.why} since`).join('; ');
}

/** An output written with definitions the page has changed since: folded under one line, open on a tap. */
export function outdatedFold(block, gone, again) {
  const d = document.createElement('details');
  d.className = 'outdated';
  d.append(el('summary', null, `⟳ ${outdatedWords(gone)} · ${again} reads the page as it is · tap to show the old one`), block);
  return d;
}

export function replyBlock(reply, adopt, harder = null, plan = null) {
  const num = (i) => (plan && plan.ref ? `${plan.ref}.${i + 1}` : String(i + 1));     // c1.3: a note in ink may name it
  const quick = reply.stage === 'quick';
  const d = el('div', `reply ${reply.outcome}${quick ? ' quick' : ''}`);
  if (reply.earlier) d.append(el('div', 'small stale-def', '⟳ about an earlier statement of this row'));
  if (reply.mode === 'plan') {
    // the planning stage of a stuck proof search (R-115): lemmas that compile with the signed theorem proved
    // from them, each tried by automation (a status, not a proof); each is a helper row, signed together below
    d.append(el('h4', null, reply.outcome === 'answered' ? 'Plan, by the Formaliser · open' : 'No plan, by the Formaliser · open'));
    d.append(inlineEl('p', 'short', reply.short || ''));
    const rows = plan ? plan.rows : [];
    (reply.steps || []).forEach((s, i) => {
      const row = rows.find(x => x.item === `s${i + 1}`);
      const line = el('div', 'planstmt');
      line.append(el('b', null, `${row ? row.ref : i + 1} · `), el('span', 'small', s.status === 'closes by automation'
        ? `closes by automation${s.suggestion ? ` (${s.suggestion})` : ''}, once signed` : 'open'));
      line.append(el('pre', 'lean', s.text || ''));
      d.append(line);
    });
    d.append(el('div', 'small provenance', `compiled, never certified · ${reply.model || ''}`));
    return d;
  }
  if (reply.mode === 'attack') {
    d.append(el('h4', null, `${ATTACK_HEADS[reply.outcome] || 'Attack, by the Critic'} · open`));
    d.append(inlineEl('div', 'small', `Read as: ${reply.restated || ''}`));
    d.append(inlineEl('p', 'short', reply.short || ''));
    const w = reply.witness;
    if (w) d.append(inlineEl('div', `small witness ${w.verdict === 'confirmed' ? 'ok' : 'no'}`,
      `witness: ${w.text} · second program: ${w.verdict}${w.why ? ` · ${w.why}` : ''}`));
    (reply.steps || []).forEach((s, i) => d.append(part(s, s.label, String(i + 1), reply, adopt)));
    if ((reply.further || []).length) {
      d.append(el('h4', null, 'Repairs and further'));
      reply.further.forEach((f, i) => d.append(part(f, 'idea', String.fromCharCode(97 + i), reply, adopt)));
    }
    const prov = el('div', 'small provenance', reply.provenance || '');
    const sp = reply.spent || {};
    prov.title = `what was done (R-58)\n${reply.model || '?'}\n${sp.seconds != null ? `${sp.seconds} s` : ''}${sp.usd != null ? ` · $${Number(sp.usd).toFixed(3)}` : ''}`;
    d.append(prov);
    return d;
  }
  const head = { answered: reply.mode === 'ideas' ? 'Ideas, by the Genius' : (quick ? 'Quick answer, by the Genius' : 'Answer, by the Genius'), unanswered: 'The Genius could not answer this',
    'ill-posed': 'The Genius: the question is ill-posed' }[reply.outcome] || 'The Genius';
  d.append(el('h4', null, `${head} · open`));
  if (reply.drafted) {                           // what the unchecked draft said, withdrawn by the checks (R-233)
    d.append(inlineEl('div', 'small withdrawn', `the unchecked draft said: ${reply.drafted.short || ''} (${reply.drafted.outcome}) · withdrawn after the checks${(reply.objections || []).length ? ', for the objections below' : ''}`));
  }
  const fc = forecastEl(reply.forecast);         // the verdict, first, above the steps
  if (fc) d.append(fc);
  d.append(inlineEl('div', 'small', `${reply.mode === 'ideas' ? 'Read as' : 'Question as read'}: ${reply.restated || ''}`));
  d.append(inlineEl('p', 'short', reply.short || ''));
  (reply.steps || []).forEach((s, i) => d.append(part(s, s.label, num(i), reply, adopt)));
  const pb = planBlock(reply, plan);
  if (pb) d.append(pb);
  if (plan && plan.answer) {                      // a question's answer as a claim, read back and signed
    const a = plan.answer;
    if (a.done) d.append(el('div', 'small', `the answer is formalised as ${a.done.ref} · ${(a.done.marks || ['open']).join(' + ')}`));
    else {
      const b = el('button', null, 'Formalise the answer');
      b.title = 'state the answer as a claim of its own, complete ("exactly these"), to read back and sign; its negation is searched from the start; the question stays a question';
      b.addEventListener('click', () => { b.disabled = true; a.tap().catch((err) => { b.disabled = false; b.textContent = `refused: ${err.message}`; }); });
      const row = el('div', 'actions');
      row.append(b);
      d.append(row);
    }
  }
  if (quick) {
    const row = el('div', 'harder');
    row.append(inlineEl('span', 'small', `answered at once, without reasoning · the Critic agrees on one quick reading${reply.critic && reply.critic.why ? `: ${reply.critic.why}` : ''}`));
    if (harder) {
      // while it runs the button is the stop, as every worked verb's is (R-76): the tap is the same request, and
      // the driver turns a tap on a lane already at work into an undo
      const b = el('button', harder.pending ? 'stop' : null, harder.pending ? 'stop trying harder' : 'Try harder');
      b.title = harder.pending ? 'the Genius is on it · tap to stop and put the row back where it was'
        : 'think it through: reasoning on, the Critic step by step over several rounds, the Experimenter\'s test, the Librarian';
      b.addEventListener('click', () => { b.disabled = true; harder.ask().catch((err) => { b.disabled = false; console.warn('request refused', err.message); }); });
      row.append(b);
    }
    d.append(row);
  }
  for (const o of reply.objections || []) {
    const ob = el('div', 'objection');
    ob.append(el('b', null, `Critic${o.step ? ` · step ${o.step}` : ''} · open objection. `));
    ob.append(inlineEl('span', null, o.text));
    d.append(ob);
  }
  // a plan's easier routes, the Critic's advice, never an objection
  for (const s of reply.suggestions || []) {
    const sg = el('div', 'small suggestion');
    sg.append(el('b', null, `Critic${s.step ? ` · step ${s.step}` : ''} · suggests an easier route. `));
    sg.append(inlineEl('span', null, s.text));
    d.append(sg);
  }
  if ((reply.resolved || []).length) {
    d.append(joined('div', 'small', 'met in revision: ', reply.resolved.map(o => o.text), ' · '));
  }
  if ((reply.further || []).length) {
    d.append(el('h4', null, 'Further · not asked'));
    reply.further.forEach((f, i) => d.append(part(f, 'idea', String.fromCharCode(97 + i), reply, adopt)));
  }
  const prov = el('div', 'small provenance', reply.provenance || '');
  const sp = reply.spent || {};
  prov.title = `what was done, in place of a confidence figure (R-58)\n${reply.model || '?'} · verified by ${reply.criticModel || 'nobody'}\n`
    + `${sp.seconds != null ? `${sp.seconds} s` : ''}${sp.usd != null ? ` · $${Number(sp.usd).toFixed(3)}` : ''}${reply.note ? `\n${reply.note}` : ''}`;
  d.append(prov);
  if (reply.note) d.append(inlineEl('div', 'small note', reply.note));
  return d;
}

/** The Genius's answer as written, before the Critic's checks end (R-233, R-56): on the row at once, marked unchecked,
 *  saying who checks it now; no tap on it, no mark. The reply it names replaces it. `note` is the job's newest
 *  progress note, or null when the job ended without its reply. */
export function draftBlock(draft, note) {
  const d = el('div', `reply draft ${draft.outcome}`);
  const head = { answered: draft.mode === 'ideas' ? 'Ideas, by the Genius' : 'Answer, by the Genius', unanswered: 'The Genius could not answer this',
    'ill-posed': 'The Genius: the question is ill-posed' }[draft.outcome] || 'The Genius';
  d.append(el('h4', null, `${head} · draft, not yet checked`));
  d.append(el('div', 'small checking', note
    ? `being checked: ${note.agent || ''} · ${note.text || ''}`
    : 'the checks ended without a checked reply'));
  d.append(inlineEl('div', 'small', `${draft.mode === 'ideas' ? 'Read as' : 'Question as read'}: ${draft.restated || ''}`));
  d.append(inlineEl('p', 'short', draft.short || ''));
  (draft.steps || []).forEach((s, i) => d.append(part(s, s.label, String(i + 1), draft, null)));
  if ((draft.further || []).length) {
    d.append(el('h4', null, 'Further · not asked'));
    draft.further.forEach((f, i) => d.append(part(f, 'idea', String.fromCharCode(97 + i), draft, null)));
  }
  d.append(el('div', 'small provenance', `written by the Genius${draft.round > 1 ? `, revision ${draft.round}` : ''}${draft.seconds != null ? ` after ${Math.round(draft.seconds)} s` : ''} · `
    + 'nothing on it is checked or looked up yet · the checked answer takes its place'));
  return d;
}

/** The Experimenter's runs on a claim: what the program's own last line said, the sandbox's numbers, the program behind a tap. */
export function evidenceBlock(runs, fetchEvent, earlier = 0) {
  const d = el('div', 'evidence');
  d.append(el('h4', null, 'Evidence, by the Experimenter · not a proof'));
  // the record holds the latest results; how many came before is said, never left silent
  if (earlier > 0) d.append(el('div', 'small', `the latest ${runs.length}; and ${earlier} earlier result${earlier === 1 ? '' : 's'}`));
  for (const e of runs) {
    const row = el('div', e.outdated ? 'run outdated' : 'run');
    if (e.outdated) row.append(el('div', 'small stale-def', `⟳ ${outdatedWords(e.outdated)}`));
    if (e.earlier) row.append(el('div', 'small stale-def', '⟳ about an earlier statement of this row'));
    row.append(el('div', null, e.text || e.status));          // the program's own words and numbers: plain text, not typeset
    const sb = e.sandbox || {};
    row.append(el('div', 'small', [e.purpose, e.language, sb.wallS != null ? `${sb.wallS} s in the sandbox` : null, sb.memPeakMb != null ? `${sb.memPeakMb} MB` : null,
      sb.killed ? `killed: ${sb.killed}` : null, e.turns > 1 ? `${e.turns} turns` : null].filter(Boolean).join(' · ')));
    for (const r of e.rechecks || [])              // a counterexample counts only after a second program evaluated the statement at it
      row.append(el('div', 'small', `reported “${r.counterexample}” · second program: ${r.verdict}${r.why ? ` · ${r.why}` : ''}`));
    const show = el('button', 'show', 'program');
    show.addEventListener('click', async () => {
      show.disabled = true;
      try {
        const whole = await fetchEvent(e.id);
        const second = (whole.rechecks || []).map((r, i) => `\n\n# --- second program ${i + 1}, for “${r.counterexample}”: ${r.verdict} ---\n${r.code || '(no program)'}\n\n# --- its output ---\n${r.stdout || ''}`).join('');
        const pre = el('pre', 'lean', `${whole.code || '(no program)'}\n\n# --- output ---\n${whole.stdout || ''}${second}`);
        show.replaceWith(pre);
      } catch (err) { show.disabled = false; }
    });
    row.append(show);
    d.append(row);
  }
  return d;
}

/** What the Librarian asked of the outside for this claim: the words that left this machine, and what came back. */
export function lookupsBlock(lookups) {
  const d = el('div', 'lookups');
  d.append(el('h4', null, 'Looked up outside, by the Librarian'));
  for (const l of lookups) {
    d.append(el('div', 'small', `${l.service} · “${l.query}” · ${l.hits} hit${l.hits === 1 ? '' : 's'}`
      + `${(l.fetched || []).length ? ` · fetched ${l.fetched.join(', ')}` : ''}${l.error ? ` · ${l.error}` : ''}`
      + `${(l.titles || []).filter(Boolean).length ? ` · ${l.titles.filter(Boolean)[0]}` : ''}`));
  }
  return d;
}
