// A tutor page's two conversations and the lesson's order (doc/spec/5-agents/tutor.md, R-269, R-270). The page's thread
// holds both: the lesson, which is the tutor's, and the conversation with the Chair beside it, whose messages, replies
// and stops say `aside`. The lesson is laid out by the syllabus's sections from what the record already says: the
// section a reply's rows name, else the section of the "Teach me this" tap it answers, else the section before it.
// Nothing here is asked of a model, and a page recorded before any of it is one lesson with its sections as its rows say.

const TEACHING = ['definition', 'claim', 'example', 'note', 'exercise'];       // the rows a lesson's outline lists

/** Whether an item of the thread is in the conversation beside the lesson: one that says so, and the Critic's reading
 *  of such a reply with the message that asked for it (server/tutor.aside). */
export function aside(e, thread) {
  if (e.aside) return true;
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
