// What the Genius wrote under a claim (Figure 8 of doc/spec/5-agents/genius.md), and what the Experimenter and the
// Librarian's lookups left.
// Everything here is open: the panel shows provenance, never a confidence, and no mark of its own. A step becomes a claim
// by one tap on "adopt", a row of the step's own kind (claim, definition, example; an idea may be a question); from then on
// the step shows the mark of the row it became.

import { passageEl } from './math.js';
import { inlineEl, inlineNodes } from './prose.js';
import { ICONS } from './icons.js';
import { linkOut, webHref } from './links.js';
import { fetchedPre, folds } from './fold.js';

const MARK_CLASS = { proved: 'p', known: 'k', open: 'o', refuted: 'r', answered: 'a' };
const LABEL_TITLE = {
  derived: 'argued here, from the page and the earlier steps',
  remembered: 'a result from memory: a recollection until the Librarian finds the passage',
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

/** The forecast at the top of a plan (doc/spec/4-proof/forecast.md), a fold headed "Proof cost estimate", shut: where
 * its Prove will most likely end in money and time, as a frequency; a red cross for "not today", the warning sign in
 * the hold's colour for "past the hold", both on the heading, so that they show while it is shut. */
export function forecastEl(f, ctx = null, key = 'reply') {
  if (!f || !f.line) return null;
  const head = [];
  if (f.sign) {
    const i = el('i', f.sign === 'cross' ? 'fc-cross' : 'fc-warn');
    i.innerHTML = f.sign === 'cross' ? ICONS.cross : ICONS.warn;
    i.title = f.sign === 'cross' ? 'not today' : 'triggers the automatic spending hold';
    head.push(i);
  }
  head.push(el('span', 'small', 'Proof cost estimate'));
  const stage = { plan: 'at the plan', prove: 'at the Prove', first: 'after the first rounds', running: 'as it runs', end: 'at its end' }[f.stage] || '';
  const d = (ctx ? ctx.fold : ownFolds)(`${key}#forecast`, head, (b) => b.append(el('div', 'small', f.line)), { cls: `forecast${f.sign ? ` ${f.sign}` : ''}` });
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

/** The title of a step as one line: its own title, else its first words. */
function stepTitle(p) {
  if (p.title) return p.title;
  const t = String(p.text || '').replace(/\s+/g, ' ').trim();
  return t.length > 110 ? `${t.slice(0, 110)}…` : t;
}

/** One step of an answer: one line (its number, its label, its title, the difficulty, the row it became), unfolding to
 *  its text, its hypotheses, what was found for it, and its Adopt or the row it became. */
function part(p, label, number, reply, adopt, ctx) {
  label = label || 'lemma';         // a plan's lemmas carry no label: one still to be proved, not "assumed"
  const kind = p.kind || 'claim';
  const head = [el('b', 'num', number)];
  const tag = el('span', `tag ${label}`, label);
  tag.title = LABEL_TITLE[label] || '';
  if (KIND_ICON[kind]) {
    const k = el('i', 'kd text', KIND_ICON[kind]);
    k.title = `a ${kind}: adopted, it is a row of this kind`;
    tag.prepend(k);
  }
  head.push(tag, inlineEl('span', 'step-title', stepTitle(p)));
  const end = el('span', 'step-end');
  if (p.hard) {                                   // where the difficulty lies: a hint for what to adopt, nothing more
    const h = el('span', 'hard', 'hard');
    h.title = p.hardBy ? `hard: ${p.hardBy}` : 'hard: the Genius says the difficulty lies here';
    end.append(h, ' ');
  }
  const ck = costlyEl(p.costly);
  if (ck) end.append(ck, ' ');
  if (p.adopted) {                                // the mark is the adopted row's, not the reply's
    const a = el('span', 'adopted');
    for (const m of p.adopted.marks || []) if (kind === 'claim' || m !== 'open') a.append(el('span', `mk ${MARK_CLASS[m] || 'o'}`));
    a.append(refLink(p.adopted, ctx, '→ '));
    a.title = `this step is now a ${kind} of its own in the margin; a mark shown is that row's`;
    end.append(a);
  }
  head.push(end);
  const body = (b) => {
    b.classList.add('body');
    if (p.title) b.append(inlineEl('div', 'step-title', p.title));
    b.append(inlineEl('div', null, p.text));
    if (p.hypotheses && p.hypotheses.length) b.append(joined('div', 'small', 'hypotheses: ', p.hypotheses, '; '));
    for (const n of p.notes || []) b.append(inlineEl('div', 'small step-note', `${n.ref}: ${n.prose}`));     // a note on this step
    citationOf(p, label, b);
    if (p.adopted) {
      const a = el('div', 'adopted small');
      a.append('adopted as ', refLink(p.adopted, ctx), ` · ${p.adopted.smallPrint || ''}`);
      b.append(a);
    } else if (adopt) {                           // an unchecked draft's step: nothing to adopt until the checks end (R-233)
      const btn = el('button', 'adopt', 'adopt');
      btn.title = (ADOPT_TITLE[kind] || ADOPT_TITLE.claim).replace('proposed by the Genius', `proposed by the ${reply.mode === 'attack' ? 'Critic' : 'Genius'}`);
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        btn.disabled = true;
        adopt(reply.id, p.item).catch((err) => {            // a refusal is said where the tap was, not only in the console
          btn.disabled = false;
          btn.textContent = `adopt · refused: ${err.message}`;
          console.warn('adopt refused', err.message);
        });
      });
      const row = el('div', 'actions');
      row.append(btn);
      b.append(row);
    }
  };
  return ctx.fold(`${ctx.key}#${reply.id || 'draft'}#${number}`, head, body, { cls: 'step' });
}

/** A row's identifier as a link to the row, where the margin can select it; plain text elsewhere. */
function refLink(row, ctx, before = '') {
  if (!ctx.select || !row.claimId) return el('span', 'ref', `${before}${row.ref || ''}`);
  const a = el('a', 'ref-link', `${before}${row.ref || ''}`);
  a.href = '#';
  a.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); ctx.select(row.claimId); });
  return a;
}

/** What was found for a step: the verbatim passage, the reference, or where a remembered step was looked for. */
function citationOf(p, label, body) {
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
      scan ? 'verbatim from the scan’s OCR text' : 'verbatim from the local copy'].filter(Boolean).join(' · ')));
    if (scan && webHref(p.citation.url)) {
      const a = el('a', 'small', 'the scan'); linkOut(a, p.citation.url);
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
}

/** The fold kit and the keys a reply's parts are kept open by; outside the margin (a check page) a kit of its own. */
const ownFolds = folds();
function ctxOf(ctx, reply) {
  return { fold: (ctx && ctx.fold) || ownFolds, key: (ctx && ctx.key) || 'reply', select: (ctx && ctx.select) || null, decided: !!(ctx && ctx.decided) };
}

/** The steps of an answer, open, each one line; and what it was not asked, folded. Each list says how many. */
function stepLists(d, reply, adopt, ctx, num, heads = ['Steps, as asked', 'Further, not asked']) {
  const steps = reply.steps || [], further = reply.further || [];
  if (steps.length) {
    const counts = {};
    for (const s of steps) counts[s.label || 'lemma'] = (counts[s.label || 'lemma'] || 0) + 1;
    d.append(ctx.fold(`${ctx.key}#${reply.id || 'draft'}#steps`,
      [el('b', 'lh', heads[0]), ` · ${Object.entries(counts).map(([k, v]) => `${v} ${k}`).join(', ')}`],
      (b) => steps.forEach((s, i) => b.append(part(s, s.label, num(i), reply, adopt, ctx))), { open: true, cls: 'list steps' }));
  }
  if (further.length) {
    d.append(ctx.fold(`${ctx.key}#${reply.id || 'draft'}#further`, [el('b', 'lh', heads[1]), ` · ${further.length}`],
      (b) => further.forEach((f, i) => b.append(part(f, 'idea', String.fromCharCode(97 + i), reply, adopt, ctx))), { cls: 'list further' }));
  }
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
  const a = document.createElement(webHref(ref.url) ? 'a' : 'span');
  linkOut(a, ref.url);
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
  const hidden = v.hidden.map(h => `${plan.ref ? `${plan.ref}.` : ''}${h.item.slice(1)}`);
  d.append(el('div', null, `${adopted.length ? `Adopted as rows: ${adopted.join(', ')}` : 'No step adopted as a row'}`
    + (hidden.length ? ` · Prove tries ${hidden.join(', ')} as hidden steps of the proof` : '')));
  return d;
}

// An attack of the Critic: what it found, in words; never "false", which only the kernel may say.
const ATTACK_HEADS = { counterexample: 'Attack: a counterexample', hole: 'Attack: a hole in the statement',
  stands: 'Attack: no hole found', unanswered: 'Attack: nothing found to say' };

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

export function replyBlock(reply, adopt, harder = null, plan = null, ctx0 = null) {
  const ctx = ctxOf(ctx0, reply);
  const num = (i) => (plan && plan.ref ? `${plan.ref}.${i + 1}` : String(i + 1));     // c1.3: a note in ink may name it
  const quick = reply.stage === 'quick';
  const d = el('div', `reply ${reply.outcome}${quick ? ' quick' : ''}`);
  if (reply.earlier && reply.mode in { plan: 1, attack: 1 }) d.append(el('div', 'small stale-def', '⟳ about an earlier statement of this row'));
  if (reply.mode === 'plan') {
    // the planning stage of a stuck proof search (R-115): lemmas that compile with the signed theorem proved
    // from them, each tried by automation (a status, not a proof); each is a helper row, signed together below
    d.append(shortEl(reply.outcome === 'answered' ? 'Plan' : 'No plan', reply.short, 'Formaliser'));
    const rows = plan ? plan.rows : [];
    const steps = reply.steps || [];
    if (steps.length) {
      d.append(ctx.fold(`${ctx.key}#${reply.id}#lemmas`, [el('b', 'lh', 'Lemmas of the plan'), ` · ${steps.length}`], (b) => steps.forEach((s, i) => {
        const row = rows.find(x => x.item === `s${i + 1}`);
        const line = el('div', 'planstmt');
        line.append(el('b', null, `${row ? row.ref : i + 1} · `), el('span', 'small', s.status === 'closes by automation'
          ? `closes by automation${s.suggestion ? ` (${s.suggestion})` : ''}, once signed` : 'open'));
        line.append(el('pre', 'lean', s.text || ''));
        b.append(line);
      }), { open: true, cls: 'list' }));
    }
    return d;
  }
  if (reply.mode === 'attack') {
    d.append(shortEl(ATTACK_HEADS[reply.outcome] || 'Attack', reply.short, 'Critic'));
    if (reply.restated) d.append(readAs(ctx, reply, 'Read as'));
    const w = reply.witness;
    if (w) {
      d.append(inlineEl('div', `small witness ${w.verdict === 'confirmed' ? 'ok' : 'no'}`,
        `witness: ${w.text} · second program: ${w.verdict}${w.why ? ` · ${w.why}` : ''}`));
    }
    stepLists(d, reply, adopt, ctx, (i) => String(i + 1), ['What the attack tried', 'Repairs and further']);
    const sp = reply.spent || {};
    d.append(whatWasDone(ctx, reply, `what was done\n${reply.model || '?'}\n${sp.seconds != null ? `${sp.seconds} s` : ''}${sp.usd != null ? ` · $${Number(sp.usd).toFixed(3)}` : ''}`));
    return d;
  }
  const head = { answered: reply.mode === 'ideas' ? 'Ideas' : (quick ? 'Quick answer' : 'Answer'), unanswered: 'Not answered',
    'ill-posed': 'The question is ill-posed' }[reply.outcome] || 'The Genius';
  // a quick answer says how it was checked in its heading, once; how it was made is in what was done
  d.append(partHead(head, quick && reply.outcome === 'answered' ? 'Genius · checked by the Critic' : 'Genius'));
  // the estimate, folded, under the heading; gone once the row is proved or refuted, when it estimates nothing
  const fc = ctx.decided ? null : forecastEl(reply.forecast, ctx, `${ctx.key}#${reply.id || 'draft'}`);
  if (fc) d.append(fc);
  d.append(shortText(reply.short));
  // the steps right under the answer's text; the remarks on the answer after them (R-175)
  stepLists(d, reply, adopt, ctx, num);
  const pb = ctx.decided ? null : planBlock(reply, plan);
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
  if (reply.earlier) d.append(el('div', 'small stale-def', '⟳ about an earlier statement of this row'));
  if (reply.drafted) {                           // what the unchecked draft said, withdrawn by the checks (R-233)
    d.append(inlineEl('div', 'small withdrawn', `the unchecked draft said: ${reply.drafted.short || ''} (${reply.drafted.outcome}) · withdrawn after the checks${(reply.objections || []).length ? ', for the objections below' : ''}`));
  }
  if (reply.restated) d.append(readAs(ctx, reply, reply.mode === 'ideas' ? 'Read as' : 'Question as read'));
  for (const o of reply.objections || []) {
    const ob = el('div', 'objection');
    ob.append(el('b', null, `Critic${o.step ? ` · step ${o.step}` : ''} · open objection. `));
    ob.append(inlineEl('span', null, o.text));
    d.append(ob);
  }
  // a plan's easier routes, the Critic's advice, never an objection
  for (const s of ctx.decided ? [] : reply.suggestions || []) {     // an easier route to a proof found already says nothing
    const sg = el('div', 'objection suggestion');
    sg.append(el('b', null, `Critic${s.step ? ` · step ${s.step}` : ''} · suggests an easier route. `));
    sg.append(inlineEl('span', null, s.text));
    d.append(sg);
  }
  if ((reply.resolved || []).length) {             // what the Critic objected to and the revision met, folded
    d.append(ctx.fold(`${ctx.key}#${reply.id || 'draft'}#resolved`, [el('b', 'lh', 'Critic feedback applied'), ` · ${reply.resolved.length}`],
      (b) => reply.resolved.forEach(o => b.append(inlineEl('div', 'small', o.text))), { cls: 'list resolved' }));
  }
  if (quick) {
    const row = el('div', 'harder');
    if (harder) {
      // while it runs the button is the stop, as every worked verb's is (R-76): the tap is the same request, and
      // the driver turns a tap on a lane already at work into an undo
      const b = el('button', harder.pending ? 'stop' : null, harder.pending ? 'stop trying harder' : 'Try harder');
      b.title = harder.pending ? 'the Genius is on it · tap to stop and put the row back where it was'
        : 'think it through: reasoning on, the Critic step by step over several rounds, the Experimenter\'s test, the Librarian';
      b.addEventListener('click', () => { b.disabled = true; harder.ask().catch((err) => { b.disabled = false; console.warn('request refused', err.message); }); });
      row.append(b);
    }
    if (row.childNodes.length) d.append(row);
  }
  const sp = reply.spent || {};
  d.append(whatWasDone(ctx, reply, `what was done, in place of a confidence figure\n${reply.model || '?'} · verified by ${reply.criticModel || 'nobody'}\n`
    + `${sp.seconds != null ? `${sp.seconds} s` : ''}${sp.usd != null ? ` · $${Number(sp.usd).toFixed(3)}` : ''}${reply.note ? `\n${reply.note}` : ''}`
    + (quick ? `\nanswered at once, without reasoning; the Critic's one quick reading${reply.critic && reply.critic.why ? `: ${reply.critic.why}` : ''}` : '')));
  if (reply.note) d.append(inlineEl('div', 'small note', reply.note));
  return d;
}

/** A part's heading (R-278): what it is, in small capitals under a rule, and whose it is at the right; the same for
 *  every part of a row, so that a heading inside an agent's text never reads as the start of the next part. */
export function partHead(title, by = '') {
  const h = el('div', 'part-head');
  h.append(el('span', 'rh', title.replace(/\.$/, '')));
  if (by) h.append(el('span', 'by', by));
  return h;
}

/** An agent's text, set apart by a rule at its left so that where it ends is seen. */
function shortText(short) { return inlineEl('p', 'short', short || ''); }

/** The short answer under its part's heading. */
function shortEl(head, short, by) {
  const f = document.createDocumentFragment();
  f.append(partHead(head, by), shortText(short));
  return f;
}

/** The question as the agent read it, folded. */
function readAs(ctx, reply, words) {
  const head = words === 'Question as read' ? 'how the question was read' : 'how the claim was read';
  return ctx.fold(`${ctx.key}#${reply.id || 'draft'}#read`, [el('span', 'small', head)],
    (b) => b.append(inlineEl('div', 'small read-as', `${words}: ${reply.restated || ''}`)));
}

/** The provenance line (R-58), folded: what was done, in place of a confidence figure; who wrote it, who checked it,
 *  what it took. */
function whatWasDone(ctx, reply, title) {
  return ctx.fold(`${ctx.key}#${reply.id || 'draft'}#done`, [el('span', 'small', 'what was done')], (b) => {
    const prov = el('div', 'small provenance', reply.provenance || '');
    prov.title = title;
    b.append(prov, el('div', 'small', title.split('\n').slice(1).filter(Boolean).join(' · ')));
  });
}

/** The Genius's answer as written, before the Critic's checks end (R-233, R-56): on the row at once, marked unchecked,
 *  saying who checks it now; no tap on it, no mark. The reply it names replaces it. `note` is the job's newest
 *  progress note, or null when the job ended without its reply. */
export function draftBlock(draft, note, ctx0 = null, staged = false) {
  const ctx = ctxOf(ctx0, draft);
  const d = el('div', `reply draft ${draft.outcome}`);
  const head = { answered: draft.mode === 'ideas' ? 'Ideas' : 'Answer', unanswered: 'Not answered',
    'ill-posed': 'The question is ill-posed' }[draft.outcome] || 'The Genius';
  // that it is a draft, unchecked, is said once, in its heading; under it who checks it now and how long it took
  d.append(shortEl(`${head}, a draft`, draft.short, 'Genius · not checked yet'));
  const made = `drafted${draft.round > 1 ? `, revision ${draft.round},` : ''}${draft.seconds != null ? ` in ${Math.round(draft.seconds)} s` : ''}`;
  // with the Genius's work shown stage by stage (R-294), who checks it now is its running stage's line
  if (!staged) {
    d.append(el('div', 'small checking', note
      ? `being checked: ${note.agent || ''} · ${note.text || ''} · ${made}`
      : `the checks ended without a checked reply · ${made}`));
  }
  if (draft.restated) d.append(readAs(ctx, draft, draft.mode === 'ideas' ? 'Read as' : 'Question as read'));
  stepLists(d, draft, null, ctx, (i) => String(i + 1));
  return d;
}

/** The Experimenter's runs on a claim: the latest run's own words as text, then the runs folded, each with what the
 *  program's own last line said, the sandbox's numbers, and its program and output in a fold, fetched from the record
 *  when the fold opens. `cache` keeps what was fetched across the margin's re-renders. */
export function evidenceBlock(runs, fetchEvent, earlier = 0, ctx0 = null, cache = new Map()) {
  const ctx = ctxOf(ctx0, {});
  const d = el('div', 'evidence');
  const last = runs[runs.length - 1];
  const p = el('p', 'short');
  // the program's own words and numbers: plain text, not typeset
  p.append(document.createTextNode(last.text || last.status || ''));
  d.append(partHead('Evidence', 'Experimenter · not a proof'), p);
  // what makes the latest run stale is said on the line that shows it, not only in the folded runs
  if (last.outdated) d.append(el('div', 'small stale-def head-stale', `⟳ ${outdatedWords(last.outdated)}`));
  else if (last.earlier) d.append(el('div', 'small stale-def head-stale', '⟳ about an earlier statement of this row'));
  // the record holds the latest results; how many came before is said, never left silent
  const more = earlier > 0 ? ` · the latest ${runs.length}; and ${earlier} earlier result${earlier === 1 ? '' : 's'}` : '';
  d.append(ctx.fold(`${ctx.key}#runs`, [el('b', 'lh', 'The runs'), ` · ${runs.length}${more}`], (b) => {
    for (const e of [...runs].reverse()) {
      const row = el('div', e.outdated ? 'run outdated' : 'run');
      if (e.outdated) row.append(el('div', 'small stale-def', `⟳ ${outdatedWords(e.outdated)}`));
      if (e.earlier) row.append(el('div', 'small stale-def', '⟳ about an earlier statement of this row'));
      row.append(el('div', 'run-text', e.text || e.status));
      const sb = e.sandbox || {};
      row.append(el('div', 'small', [e.purpose, e.language, sb.wallS != null ? `${sb.wallS} s in the sandbox` : null, sb.memPeakMb != null ? `${sb.memPeakMb} MB` : null,
        sb.killed ? `killed: ${sb.killed}` : null, e.turns > 1 ? `${e.turns} turns` : null].filter(Boolean).join(' · ')));
      for (const r of e.rechecks || []) {           // a counterexample counts only after a second program evaluated the statement at it
        row.append(el('div', 'small', `reported “${r.counterexample}” · second program: ${r.verdict}${r.why ? ` · ${r.why}` : ''}`));
      }
      row.append(ctx.fold(`${ctx.key}#run#${e.id}`, [el('span', 'small', 'the program and its output')], (pb) => {
        pb.append(fetchedPre(cache, `program:${e.id}`, () => fetchEvent(e.id), (whole) => {
          const second = (whole.rechecks || []).map((r, i) => `\n\n# --- second program ${i + 1}, for “${r.counterexample}”: ${r.verdict} ---\n${r.code || '(no program)'}\n\n# --- its output ---\n${r.stdout || ''}`).join('');
          return `${whole.code || '(no program)'}\n\n# --- output ---\n${whole.stdout || ''}${second}`;
        }));
      }, { lazy: true, cls: 'program' }));
      b.append(row);
    }
  }, { cls: 'list' }));
  return d;
}

/** What the Librarian asked of the outside for this claim: the words that left this machine, and what came back. */
export function lookupsBlock(lookups) {
  const d = el('div', 'lookups');
  for (const l of lookups) {
    d.append(el('div', 'small', `${l.service} · “${l.query}” · ${l.hits} hit${l.hits === 1 ? '' : 's'}`
      + `${(l.fetched || []).length ? ` · fetched ${l.fetched.join(', ')}` : ''}${l.error ? ` · ${l.error}` : ''}`
      + `${(l.titles || []).filter(Boolean).length ? ` · ${l.titles.filter(Boolean)[0]}` : ''}`));
  }
  return d;
}
