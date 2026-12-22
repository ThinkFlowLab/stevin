// A tutor page's two conversations and the lesson's sections (doc/spec/5-agents/tutor.md, R-283, R-284). The page's
// thread holds both: the lesson, which is the tutor's, and the conversation with the Chair beside it, whose messages,
// replies and stops say `aside`. The lesson stands in the margin as the syllabus's sections, from what the record already
// says: the section a reply's rows name, else the section of the "Teach me this" tap it answers, else the section before
// it; in a section, the tutor's text with its rows set in where it names them. Nothing here is asked of a model, and a
// page recorded before any of it is laid out by the same rule.

const TEACHING = ['definition', 'claim', 'example', 'note', 'exercise'];       // the rows a lesson's outline lists

/** Whether an item of the thread is in the conversation beside the lesson: one that says so, the Critic's reading of
 *  such a reply with the message that asked for it, and a notice of the workspace's, which is about the installation and
 *  not the lesson (server/tutor.aside). */
export function aside(e, thread) {
  if (e.aside || e.role === 'notice') return true;
  const of = e.role === 'critic' ? e.replyTo : e.type === 'say' ? e.critic : null;
  return !!of && thread.some(r => r.id === of && r.aside);
}

export const lessonOf = (thread) => thread.filter(e => !aside(e, thread));
export const asidesOf = (thread) => thread.filter(e => aside(e, thread));

const plainReply = (e) => e.type === 'chair' && (e.role || 'reply') === 'reply';

/** The lesson as it is shown. `thread`: the lesson's items in order; `claims`: the page's rows.
 *  Returns {titles, begun, groups, newest, rows, at}:
 *   titles  the syllabus's sections, [] before there is a syllabus;
 *   begun   the sections with a row or an answered "Teach me this", from 0 (the fold's `taught`);
 *   groups  [{section, items}] in the thread's order, section from 1, 0 for what no section holds (the intake); a
 *           section the tutor comes back to is a group again;
 *   newest  the id of the tutor's last reply that stands, whose choices are the ones to tap;
 *   rows    section -> the tutor's teaching rows in it;
 *   at      a row's id -> the id of the reply that wrote it. */
export function lessonPlan(thread, claims) {
  const live = (claims || []).filter(c => !c.forgotten);
  const syllabus = live.find(c => c.kind === 'syllabus') || null;
  const titles = (syllabus && syllabus.sections) || [];
  const inSyllabus = (n) => Number.isInteger(n) && n >= 1 && n <= titles.length;
  const says = new Map(thread.filter(e => e.type === 'say').map(e => [e.id, e]));
  const written = new Map();
  for (const c of live) {
    if (!c.chairId || c.proposedBy !== 'chair') continue;
    if (!written.has(c.chairId)) written.set(c.chairId, []);
    written.get(c.chairId).push(c);
  }
  const sectionOf = new Map();
  let cur = 0, newest = null;
  for (const e of thread) {
    if (!plainReply(e)) continue;
    const row = (written.get(e.id) || []).find(c => inSyllabus(c.section));
    const tap = (e.sayIds || []).map(i => says.get(i)).find(s => s && s.syllabus && inSyllabus(s.syllabus.section + 1));
    cur = row ? row.section : tap ? tap.syllabus.section + 1 : cur;
    sectionOf.set(e.id, cur);
    for (const i of e.sayIds || []) if (says.has(i)) sectionOf.set(i, cur);     // a message stands with its answer
    if (!e.cancelled && !e.error) newest = e.id;
  }
  const groups = [];
  let at = 0;
  for (const e of thread) {
    const s = sectionOf.has(e.id) ? sectionOf.get(e.id) : e.role === 'critic' && sectionOf.has(e.replyTo) ? sectionOf.get(e.replyTo) : at;
    if (!groups.length || groups[groups.length - 1].section !== s) groups.push({ section: s, items: [] });
    groups[groups.length - 1].items.push(e);
    at = s;
  }
  const rows = new Map(), where = new Map();
  for (const c of live) {
    if (c.proposedBy !== 'chair' || !TEACHING.includes(c.kind)) continue;
    if (c.chairId) where.set(c.id, c.chairId);
    if (!inSyllabus(c.section)) continue;
    if (!rows.has(c.section)) rows.set(c.section, []);
    rows.get(c.section).push(c);
  }
  return { titles, begun: new Set((syllabus && syllabus.taught) || []), groups, newest, rows, at: where };
}

const REF = '[a-z]{1,2}\\d+';
// a result's or a definition's heading, as the tutor's skill has it: **Proposition 1.3** (c1), **Theorem 2** (c4, c5)
const HEADING = new RegExp(`^[ \\t>]*\\*\\*[^*\\n]+\\*\\*\\s*\\((${REF}(?:\\s*,\\s*${REF})*)\\)`);
const BREAK = /^[ \t]*-{3,}[ \t]*$/;          // a line of three dashes or more alone: what follows is the conversation
const HEAD_LINE = /^[ \t]*#{1,6}[ \t]/;

/** A text's lines with whether each is inside a fenced block or a displayed formula, where nothing is read. */
function lines(text) {
  const out = [];
  let fence = false, display = false;
  for (const line of String(text || '').split('\n')) {
    const inside = fence || display;
    if (/^\s*```/.test(line)) fence = !fence;
    else if (!fence) display = ((line.match(/\$\$/g) || []).length % 2 === 1) !== display;
    out.push({ line, inside: inside || /^\s*```/.test(line) });
  }
  return out;
}

/** A text's blocks as Markdown has them: split at blank lines, never inside a fenced block or a displayed formula. */
export function blocks(text) {
  const out = [];
  let cur = [];
  for (const { line, inside } of lines(text)) {
    if (!inside && !line.trim()) { if (cur.length) out.push(cur.join('\n')); cur = []; continue; }
    cur.push(line);
  }
  if (cur.length) out.push(cur.join('\n'));
  return out;
}

/** A tutor reply's text as a section shows it (R-283). What stands below its last line of three dashes alone is the
 *  conversation, which folds at the section's foot; above it, the lesson's text. A reply written before the tutor was
 *  told so may use such a line as a separator: a line followed by a heading that names rows is not the cut. The
 *  reply's first `#` heading line is the section's title and is left out; any other heading stays. A block whose first
 *  line is a heading naming rows `refs` holds (the rows this reply wrote, not set in yet) is those rows, set in by
 *  code, then the rest of the block as text: the tutor names a row and does not state it again, and where an older
 *  reply did, on the heading's line, the row's own statement takes its place.
 *  Returns {parts: [{text} | {rows: [ref]}], talk: [text]}. */
export function lessonText(text, refs) {
  const ls = lines(text);
  const named = (line) => { const m = line.match(HEADING); return m ? m[1].split(/\s*,\s*/) : []; };
  let cut = -1;
  for (let k = ls.length - 1; k >= 0; k--) {
    if (ls[k].inside || !BREAK.test(ls[k].line)) continue;
    if (!ls.slice(k + 1).some(x => !x.inside && named(x.line).length)) cut = k;
    break;                                        // the last such line only
  }
  const join = (xs) => xs.map(x => x.line).join('\n');
  const lesson = cut < 0 ? join(ls) : join(ls.slice(0, cut)), talk = cut < 0 ? [] : blocks(join(ls.slice(cut + 1)));
  const parts = [];
  let titled = false;
  for (const b of blocks(lesson)) {
    let rest = b.split('\n');
    if (!titled && HEAD_LINE.test(rest[0])) { titled = true; rest = rest.slice(1); }       // the section's own heading is its title
    const rows = named(rest[0] || '');
    if (rows.length && rows.every(r => refs.has(r))) {
      for (const r of rows) refs.delete(r);
      parts.push({ rows });
      rest = rest.slice(1);
    }
    const t = rest.join('\n');
    if (t.trim() && !BREAK.test(t)) parts.push({ text: t });
  }
  return { parts, talk };
}
