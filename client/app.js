// Wiring: tools, pointer events, coordinates, latency readout, server link; the margin,
// and the status strip render what the server's fold sends and send taps back.

import './csrf.js';                         // first: requests that change something carry the door's token
import { InkLayers, newId, outlinePath, PEN_WIDTHS, PEN_THINNING, PALETTE, figureStrokes, textStrokes } from './ink.js';
import { ICONS, iconify } from './icons.js';
import { scribble, scratched } from './scratch.js';
import { fitShape, joinShape, anchorsOf, adjustShape, shapePoints, roundShape, shiftStroke, dragShape, DRAG_KINDS } from './shapes.js';
import { enclosed, drawLoop, simplify } from './lasso.js';
import { Link } from './ws.js';
import { Margin, busy, reading, setVerbsOff, setOnHold } from './margin.js';
import { Consent } from './consent.js';
import { Providers } from './providers.js';
import { showDevices } from './door.js';
import { PapersPanel, domainsList } from './papers.js';
import { SpendingPanel, StoragePanel, HoldBar } from './spending.js';
import { LessonsPanel } from './lessons.js';
import { Regions, boxOf } from './regions.js';
import { setAgents, setLink, setOwnWork, startStatus } from './status.js';
import { ReportButton } from './report.js';
import { ExportButton } from './download.js';
import { TutorButton, openTutor } from './tutor.js';
import { ModelChoice } from './models.js';
import { initMargin } from './layout.js';
import { keyAction, KEYMAP, TOOL_KEYS } from './keys.js';
import { TextBox, TEXT_SIZES, ASCENT } from './textbox.js';
import { layout as typesetLayout, typesetStroke, ENGINE as TYPESET_ENGINE } from './typeset.js';
import { FormulaCopy } from './formulacopy.js';
import { attach as attachLean, loadTable as loadLeanTable } from './leaninput.js';
import { ChairPanel } from './chair.js';
import { Voice } from './voice.js';
import { announce, announceRelease, checkVersion } from './update.js';
import { HistoryPanel, commitBand, branchDialog, copyDialog } from './history.js';
import { PendingBar } from './pending.js';
import { FixBar } from './fix.js';
import { Review } from './review.js';

const params = new URLSearchParams(location.search);
const BOARD = params.get('board') || 'sum-free';   // ?board=…&page=… opens another page; page 1 of sum-free by default
const PAGE = params.get('page') || '1';
// the page's history (doc/spec/3-statements/page-history-and-review.md): ?commit=<id> opens a commit read-only,
// ?branch=<name> a branch's working copy; neither is the main working copy
const COMMIT = params.get('commit') || null;
const BRANCH = params.get('branch') || 'main';
// who writes here: the installation's `[instance] author` (a hosted box has one per account), else the author
let papersPanel = null;                    // client/papers.js, made with the gear's consent below
let lastPapers = [];
let lastSources = [];
let lastReviews = [];
function showPapers(papers, sources, reviews) { lastPapers = papers || []; lastSources = sources || []; lastReviews = reviews || []; if (papersPanel) papersPanel.update(lastPapers, lastSources, lastReviews); }
let reportButton = null;                   // client/report.js, made with the toolbar below
let exportButton = null;                   // client/download.js, the Export button
let lastReports = [];
function showReports(reports) { lastReports = reports || []; if (reportButton) reportButton.update(lastReports); }
let tutorButton = null;                    // client/tutor.js, made with the toolbar below
let lastPageKind = null, tutorOpened = false;
/** The page's kind (state.page): on a tutor page the Tutor button goes and the Chair's panel opens once. */
function showPageKind(page) {
  lastPageKind = page || null;
  chairPanel.setBeside(onTutorPage());     // on a tutor page the Chair's panel is the conversation beside the lesson (R-284)
  if (!tutorButton) return;
  if (tutorButton.update(lastPageKind) && !tutorOpened) { tutorOpened = true; layout.setCollapsed(false); }   // the lesson is the margin's (R-283)
}
const onTutorPage = () => (lastPageKind || {}).kind === 'tutor';
const AUTHOR = await fetch('api/me').then(r => r.json()).then(d => d.author || 'mathematician').catch(() => 'mathematician');
const ERASER_RADIUS = 6;           // screen px; divided by the zoom in page space
// The page is unbounded in every direction (a large sheet); coordinates may be negative.
const ZOOM_MIN = 0.1, ZOOM_MAX = 8;
const MOUSE_PRESSURE = 0.5;        // desk testing without the pen
const MIN_LASSO = 12;              // CSS px: a loop smaller than this in both directions is a tap
const HOLD_MS = 1000;              // holding the pen this long on a region picks it up to drag it
const HOLD_SLOP = 8;               // CSS px the pen may wander while held before the press becomes a new lasso
const DOUBLE_TAP_MS = 400, DOUBLE_TAP_PX = 8;   // a second tap this soon and this near is a double tap (the text tool's edit)
// Palm rejection (the Huawei Browser reports the resting hand as touch while the pen writes,
// and a touch pans). A touch that begins while the pen is down, or within PALM_MS of the pen last being seen on
// or above the glass, is a palm and does nothing. A touch already panning when the pen appears within
// PALM_GRACE_MS of its start was a palm too: its pan is undone. Fingers alone still navigate.
const PALM_MS = 800;
const PALM_GRACE_MS = 400;

const $ = (id) => document.getElementById(id);
const sheet = $('sheet'), paper = $('paper');
// The sheet is a viewport over the page (R-32): pan and zoom move the view, never a scroll of the element, which would
// move the ink away from where the pen maps. A focus or a caret that scrolls it is taken back at once.
sheet.addEventListener('scroll', () => { if (sheet.scrollTop || sheet.scrollLeft) { sheet.scrollTop = 0; sheet.scrollLeft = 0; } });
const layers = new InkLayers($('ink'), $('live'));
const regions = new Regions(layers);
layers.underlay = regions;

let tool = 'pen';
let selection = null;              // the ink the lasso's bar acts on: { lassoId, ids, moving }
const lassoBar = $('lasso-bar');
let paperRect = paper.getBoundingClientRect();
let spaceHeld = false;
const touches = new Map();         // touch pointers: fingers navigate, the pen draws
let pinch = null;
let active = null;                 // current pointer interaction
let touchIgnored = 0;
let penSeen = 0;                   // Date.now() of the last pen event, hovering included
let penDown = false;
const palms = new Set();           // touch pointers rejected as the palm, until their up
let palmsRejected = 0;             // since the last pen timing event
const latencies = [];
let pendingLatency = null;

// ---- link ----
// Relative to the page's address: behind the front an installation lives at /<name>/, not at the root.
const SOCKET = new URL(`ws?board=${BOARD}&page=${PAGE}${BRANCH !== 'main' ? `&branch=${encodeURIComponent(BRANCH)}` : ''}`, location.href);
SOCKET.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
const link = new Link(SOCKET.href, {
  onState: (s) => setLink(s),            // one dot for the services: the link is one of them
  onHello: (h) => { if (checkVersion(h.commit)) return; if (h.seq > link.seq) loadPage(); },   // another commit: the server was updated (R-143)
  onServerEvent: (ev) => applyRemote(ev),
});

// The tablet suspends a page it hides (the screen dims, another app comes forward), and its socket may close meanwhile
// with no timer left to reopen it (marks would show only after a reload). Back in view,
// or back online, the page reconnects and reads its state again.
let hiding = 0;                        // a tab out of view for 20 s lets go of its socket (client/ws.js suspend)
function wake() {
  clearTimeout(hiding);
  if (document.hidden) { hiding = setTimeout(() => { if (document.hidden) link.suspend(); }, 20000); return; }
  link.wake(); loadPage().catch(() => {});
}
document.addEventListener('visibilitychange', wake);
window.addEventListener('pageshow', (e) => { if (e.persisted) wake(); });
window.addEventListener('online', wake);

let loads = 0;
async function loadPage(again = 2) {
  const q = COMMIT ? `?commit=${encodeURIComponent(COMMIT)}` : BRANCH !== 'main' ? `?branch=${encodeURIComponent(BRANCH)}` : '';
  const mine = ++loads;
  const r = await fetch(`api/pages/${BOARD}/${PAGE}${q}`);
  const state = await r.json();
  if (mine !== loads) return;                                   // a later load is on its way: never an older fold over a newer one
  if (!COMMIT && state.seq < link.seq && again > 0) return loadPage(again - 1);   // the page moved on while this was fetched
  showHistory(state);
  layers.strokes.clear();
  for (const ev of state.strokes) layers.add(ev, false);
  layers.redrawAll();
  link.seq = Math.max(link.seq, state.seq);
  showLookupsMode(state.settings);
  regions.update(state.regions);
  margin.update(state);
  chairPanel.setThread(state.thread);
  showPapers(state.papers, state.sources, state.reviews);
  showReports(state.reports);
  showPageKind(state.page);
  trackAgents(state);
  layout.setCount(atWork(state));
  console.info(`page ${BOARD}/${PAGE}: ${state.strokes.length} strokes, ${(state.claims || []).length} claims, seq ${state.seq}`);
}

// ---- agents indicator: are the agents on this page, and what are they doing right now ----
let activity = { agents: 0, notes: [] };
let agentsOnCall = false;              // the server starts a driver on the first lasso or tap (config [agents] autostart)
function trackAgents(state) {
  const notes = [];
  for (const c of state.claims || []) {            // one note per lane at work on the claim; older servers send only the newest
    const r = c.record || {};
    for (const n of (r.notes && r.notes.length ? r.notes : r.progress ? [r.progress] : [])) notes.push({ ...n, on: c.prose });
  }
  for (const r of state.recognitions || []) if (r.progress) notes.push({ ...r.progress, on: `lasso of ${(r.strokeIds || []).length} strokes` });
  notes.sort((a, b) => (b.t0 || 0) - (a.t0 || 0));
  activity = { agents: state.agents || 0, notes };
  renderAgents();
}
/** The agents in the strip: nothing while they are idle or on call; their work while they work; a fault
 *  when none runs on this page and none will start. */
function renderAgents() {
  if (!activity.agents) {
    setAgents(agentsOnCall ? {} : { fault: 'agents not running on this page', title: 'start ./stevinctl agents start --board … --page …' });
    return;
  }
  const notes = activity.notes;
  if (!notes.length) { setAgents({}); return; }
  const secs = (n) => Math.max(0, Math.round((Date.now() - (n.t0 || Date.now())) / 1000));
  const n = notes[0];
  setAgents({ text: `${n.agent}: ${n.text} · ${secs(n)} s` + (notes.length > 1 ? ` · and ${notes.length - 1} more` : ''),
    title: notes.map(x => `${x.agent} on ${x.on}: ${x.text} · ${secs(x)} s`).join('\n') });
}
setInterval(renderAgents, 1000);

// Ink events change the canvas; a `margin` message is the server's fold after any claim-side event and
// carries the marks (R-28). The raw claim-side events are not needed here and are ignored.
function applyRemote(ev) {
  if (COMMIT && !['hold', 'closed', 'margin'].includes(ev.type)) return;     // a commit never changes: the working copy's events are not its
  if (COMMIT && ev.type === 'margin') { if (ev.history) historyPanel.update(ev.history); return; }
  if (ev.type === 'stroke') layers.add(ev);
  else if (ev.type === 'figure') { for (const st of figureStrokes(ev)) layers.add(st); }        // an agent's plot or diagram, placed by the server
  else if (ev.type === 'text') { for (const st of textStrokes(ev)) layers.add(st); margin.refresh(); }   // typed in another tab
  else if (ev.type === 'typeset') { layers.add(typesetStroke(ev)); margin.refresh(); }                   // the same, typeset
  else if (ev.type === 'mask') layers.addMask(ev);                                                          // the eraser over it
  else if (ev.type === 'say' || ev.type === 'chair' || ev.type === 'stop') chairPanel.add(ev);   // the conversation: another tab's message, a reply
  else if (ev.type === 'ticker') (ev.reportId ? reportButton && reportButton.ticker(ev) : ev.claimId ? margin.ticker(ev) : onTutorPage() && !ev.aside ? margin.lessonTick(ev) : chairPanel.ticker(ev));   // a job's or a turn's live count, never logged
  else if (ev.type === 'hold') showHold(ev.hold, ev.storage);                    // all agent work held or released (doc/spec/6-runtime/money-and-storage.md), never logged
  else if (ev.type === 'erase') { for (const id of ev.strokeIds) { const rec = layers.strokes.get(id); if (rec) erased.set(id, rec.ev); } layers.remove(ev.strokeIds); margin.refresh(); }
  else if (ev.type === 'restore') { for (const st of [...ev.strokes || [], ...ev.masks || []]) { layers.add(st); erased.delete(st.id); } margin.refresh(); }
  else if (ev.type === 'move') { layers.moveStrokes(ev.strokeIds || [], ev.dx, ev.dy); margin.refresh(); }
  else if (ev.type === 'recolour') layers.recolour(ev.strokeIds || [], ev.colour);
  else if (ev.type === 'margin') { showHistory(ev); showLookupsMode(ev.settings); regions.update(ev.regions); margin.update(ev); trackAgents(ev); lassoTimings(ev); layout.setCount(atWork(ev)); showPapers(ev.papers, ev.sources, ev.reviews); showReports(ev.reports); showPageKind(ev.page); }
  else if (ev.type === 'closed') { link.close(); if (!leaving) { leaving = true; console.warn('page closed:', ev.reason); afterClosed(); } }
  if (ev.seq) link.seq = Math.max(link.seq, ev.seq);
}

// ---- undo and redo (edit actions on the log, not pen tools: R-3 keeps four) ----
// Each browser undoes its own actions only. A stroke is undone by an erase event, an erase by a
// restore event; redo is the inverse. The log stays append-only.
const erased = new Map();          // id -> stroke event, kept so a restore can redraw without a fetch
const undoStack = [], redoStack = [];

function record(action) { undoStack.push(action); redoStack.length = 0; updateHistoryButtons(); }

function updateHistoryButtons() {
  const u = $('undo'), r = $('redo');
  if (u) u.disabled = undoStack.length === 0;
  if (r) r.disabled = redoStack.length === 0;
}

function eraseIds(ids, extra = {}) {
  if (!ids.length) return;
  for (const id of ids) { const rec = layers.strokes.get(id), m = !rec && layers.maskOf(id); if (rec || m) erased.set(id, rec ? rec.ev : m); }
  layers.remove(ids);
  margin.refresh();
  send({ type: 'erase', id: newId('e'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), strokeIds: ids, ...extra });
}

function restoreIds(ids) {
  if (!ids.length) return;
  for (const id of ids) { const ev = erased.get(id); if (ev) { layers.add(ev); erased.delete(id); } }
  margin.refresh();
  send({ type: 'restore', id: newId('u'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), strokeIds: ids });
}

/** Ink in another colour, here at once and for every tab through a `recolour` event. */
function recolourIds(ids, colour) {
  layers.recolour(ids, colour);
  send({ type: 'recolour', id: newId('rc'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), strokeIds: ids, colour });
}

/** Insert space: the ink below a line and its regions moved by dy, in one `move` event (one undo). */
function shiftSpace(ids, lassoIds, dy) {
  layers.moveStrokes(ids, 0, dy);
  for (const lid of lassoIds) regions.shift(lid, 0, dy);
  margin.refresh();
  send({ type: 'move', id: newId('m'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), lassoId: newId('space'), lassoIds, strokeIds: ids, dx: 0, dy });
}
/** The line where space is inserted, and where the ink below it now begins. */
function drawSpace(ctx, z, a) {
  if (!a) return;
  const v = layers.view, x0 = v.x, x1 = v.x + layers.width / v.zoom;
  ctx.save();
  ctx.lineWidth = 1.5 / z; ctx.strokeStyle = '#1b5e9c';
  ctx.setLineDash([6 / z, 5 / z]);
  ctx.beginPath(); ctx.moveTo(x0, a.y0); ctx.lineTo(x1, a.y0); ctx.stroke();
  if (Math.abs(a.dy) > 0.5) {
    ctx.setLineDash([]);
    ctx.fillStyle = a.dy > 0 ? 'rgba(27, 94, 156, 0.07)' : 'rgba(160, 50, 26, 0.07)';
    ctx.fillRect(x0, Math.min(a.y0, a.y0 + a.dy), x1 - x0, Math.abs(a.dy));
    ctx.beginPath(); ctx.moveTo(x0, a.y0 + a.dy); ctx.lineTo(x1, a.y0 + a.dy); ctx.stroke();
  }
  ctx.restore();
}

/** Move a region and its ink, here at once and for every tab through a `move` event. */
function moveRegion(lassoId, ids, dx, dy) {
  layers.moveStrokes(ids, dx, dy);
  regions.shift(lassoId, dx, dy);
  margin.refresh();
  send({ type: 'move', id: newId('m'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), lassoId, strokeIds: ids, dx, dy });
}

function undo() {
  const a = undoStack.pop();
  if (!a) return;
  if (a.type === 'move') moveRegion(a.lassoId, a.ids, -a.dx, -a.dy);
  else if (a.type === 'space') shiftSpace(a.ids, a.lassoIds, -a.dy);
  else if (a.type === 'recolour') { const by = {}; for (const [id, c] of Object.entries(a.before)) (by[c] = by[c] || []).push(id); for (const [c, ids] of Object.entries(by)) recolourIds(ids, c); }
  else if (a.type === 'retype') { eraseIds(a.ids); restoreIds(a.oldIds); }
  else if (a.type === 'eraser') { restoreIds(a.ids); eraseIds(a.masks); }      // what it took back, its masks taken off
  else if (a.type === 'forget') margin.unforget(a.claimId).catch((err) => console.warn('unforget refused', err.message));
  else if (a.type === 'section') (a.notes ? Promise.all(a.notes.map(id => margin.unforget(id))) : margin.restoreSection(a.sectionId))
    .catch((err) => margin.refuse(`The section could not come back: ${err.message}`));   // R-281
  else if (a.type === 'withdraw') margin.withdraw(a.claimId, a.id).catch((err) => console.warn('undo of withdraw refused', err.message));
  else if (a.type === 'order') margin.sendOrder(a.before).catch((err) => console.warn('order refused', err.message));
  else if (a.type === 'adopt') margin.forgetIds(a.ids).then(() => Promise.all((a.replaced || []).map(id => margin.unforget(id))))
    .catch((err) => console.warn('forget refused', err.message));            // a replacement's undo brings the row it replaced back
  else if (a.type === 'stroke') eraseIds(a.ids); else restoreIds(a.ids);
  redoStack.push(a); updateHistoryButtons();
}

function redo() {
  const a = redoStack.pop();
  if (!a) return;
  if (a.type === 'move') moveRegion(a.lassoId, a.ids, a.dx, a.dy);
  else if (a.type === 'space') shiftSpace(a.ids, a.lassoIds, a.dy);
  else if (a.type === 'recolour') recolourIds(a.ids, a.colour);
  else if (a.type === 'retype') { eraseIds(a.oldIds); restoreIds(a.ids); }
  else if (a.type === 'eraser') { eraseIds(a.ids); restoreIds(a.masks); }
  else if (a.type === 'forget') margin.send({ type: 'forget', id: newId('f'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), claimId: a.claimId });
  else if (a.type === 'section') (a.notes ? margin.forgetIds(a.notes)
    : margin.send({ type: 'forget', id: newId('f'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), sectionId: a.sectionId }))
    .catch((err) => console.warn('remove refused', err.message));
  else if (a.type === 'withdraw') {                     // withdrawn again: a fresh withdraw, which the next ctrl+z takes back
    const id = newId('wd');
    margin.send({ type: 'withdraw', id, board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), claimId: a.claimId }).then(() => { a.id = id; })
      .catch((err) => console.warn('withdraw refused', err.message));
  }
  else if (a.type === 'order') margin.sendOrder(a.after).catch((err) => console.warn('order refused', err.message));
  else if (a.type === 'adopt') Promise.all(a.ids.map(id => margin.unforget(id))).then(() => margin.forgetIds(a.replaced || []))
    .catch((err) => console.warn('unforget refused', err.message));
  else if (a.type === 'stroke') restoreIds(a.ids); else eraseIds(a.ids);
  undoStack.push(a); updateHistoryButtons();
}
if ($('undo')) $('undo').addEventListener('click', undo);
if ($('redo')) $('redo').addEventListener('click', redo);

// ---- the text tool: typed text becomes ink the server lays out (client/textbox.js, server/typed.py) ----
// Lean's input method in the box (client/leaninput.js): `\forall` becomes ∀ as it is typed
let leanTable = null;
loadLeanTable().then((t) => { leanTable = t; }).catch((err) => console.warn('no Lean abbreviations:', err));
const textBox = new TextBox(paper, { toScreen: (x, y) => layers.toScreen(x, y), zoom: () => layers.view.zoom, commit: commitText,
  onOpen: (ta) => (leanTable ? attachLean(ta, leanTable) : null) });
/** The ink a retyped text or object stands on: a typed text's glyph strokes, or the typeset object itself. */
function inkOfText(tid) {
  if (layers.strokes.has(tid) && layers.strokes.get(tid).ev.typeset) return [tid];
  return [...layers.strokes.values()].filter(r => r.ev.typed === tid).map(r => r.ev.id);
}

/** The text box committed: the source typeset (client/typeset.js), drawn at once and sent as a `typeset` event with its
 *  outline; the first line's base line where the box's was. A retyped text's old ink goes, and one undo brings it back. */
async function commitText({ x, y, size, colour, source, replaces }) {
  const oldIds = replaces ? inkOfText(replaces) : [];
  if (!source) { if (oldIds.length) { eraseIds(oldIds); record({ type: 'erase', ids: oldIds }); } return; }   // emptied: deleted
  return sendTypeset({ source, size, colour, replaces, oldIds, at: (outline) => [x, Math.round((y + ASCENT * size - outline.base) * 100) / 100] });
}

/** A source typeset and put on the sheet: drawn at once and sent, one undo taking it back (and bringing back what it
 *  replaces); `at(outline)` is the object's top left corner. */
async function sendTypeset({ source, size, colour, replaces, oldIds = [], at }) {
  let outline;
  try { outline = await typesetLayout(source, size); } catch (err) { console.warn('not typeset:', err.message); return; }
  if (!outline.paths.length) return;
  if (oldIds.length) eraseIds(oldIds);
  const [x, y] = at(outline);
  const ev = { type: 'typeset', id: newId('ty'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), x, y,
    size, colour, source, engine: TYPESET_ENGINE, outline, ...(replaces ? { replaces } : {}) };
  layers.add(typesetStroke(ev));
  if (oldIds.length) record({ type: 'retype', ids: [ev.id], oldIds });
  else record({ type: 'stroke', ids: [ev.id] });
  margin.refresh();
  return link.send(ev).catch((err) => {            // refused: it goes from the page again, and the strip says why
    layers.remove([ev.id]);
    if (oldIds.length) restoreIds(oldIds);
    margin.refresh();
    refusedOnSheet('the text', err.message);
  });
}

/** The typed text or typeset object under a page point: the newest whose box (padded a little) holds it. */
function typedAt(x, y) {
  const boxes = new Map();
  for (const r of layers.strokes.values()) {
    const t = r.ev.typeset ? r.ev.id : r.ev.typed;
    if (!t) continue;
    const b = boxes.get(t), q = r.bbox;
    boxes.set(t, b ? { x0: Math.min(b.x0, q.x0), y0: Math.min(b.y0, q.y0), x1: Math.max(b.x1, q.x1), y1: Math.max(b.y1, q.y1), seq: Math.max(b.seq, r.ev.seq || 0) }
      : { ...q, seq: r.ev.seq || 0 });
  }
  const pad = 4 / layers.view.zoom;
  let best = null;
  for (const [t, b] of boxes) if (x >= b.x0 - pad && x <= b.x1 + pad && y >= b.y0 - pad && y <= b.y1 + pad && (!best || b.seq >= best.seq)) best = { t, seq: b.seq };
  return best && best.t;
}

/** A double tap with the text tool: the source back in the box where the text now lies, the commit replacing it. A
 *  typeset object's source is its own, whatever the eraser took; typed ink's is the fold's, glyphs erased taken out. */
async function editText(tid) {
  const rec = layers.strokes.get(tid);
  if (rec && rec.ev.typeset) {
    const e = rec.ev, base = (e.outline && e.outline.base) || ASCENT * e.size;
    textBox.openAt(e.x, e.y + base - ASCENT * e.size, e.size, e.colour || 'graphite', PALETTE[e.colour] || PALETTE.graphite, { value: e.source, replaces: tid });
    return;
  }
  let t = null;
  try { t = ((await (await fetch(`api/pages/${BOARD}/${PAGE}`)).json()).texts || []).find(x => x.id === tid); } catch (_) { /* server down */ }
  if (!t) return;
  textBox.openAt(t.x + t.dx, t.y + t.dy, t.size, t.colour || 'graphite', PALETTE[t.colour] || PALETTE.graphite, { value: t.current, replaces: tid });
}
let lastTextTap = null;                        // { t, x, y } of the last tap with the text tool, for the double tap

// ---- the margin: the agents' side of the page; ink stays ink (R-2) ----
function sendTap(ev) { return link.send(ev); }      // resolves on the server's ack; the margin message follows

/** Centre the view on a page-space box, at the zoom it has. */
function centreOn(b) {
  const v = layers.view;
  applyView({ ...v, x: (b.x0 + b.x1) / 2 - layers.width / (2 * v.zoom), y: (b.y0 + b.y1) / 2 - layers.height / (2 * v.zoom) });
}

/** A row tapped in the margin: its lassoed region is shaded, whatever the tool, and the view centres on it (R-9).
 *  A claim read before regions existed has none; its strokes are lit instead. */
function revealRow(row) {
  const g = row.region || (row.claim && regions.byRecognition(row.claim.recognitionId))
    || (row.recognition && regions.byRecognition(row.recognition.id));
  layers.setHighlight([]);
  if (g) { regions.setFocus(g.lassoId); centreOn(boxOf(g.polygon)); return; }
  regions.setFocus(null);
  const ids = row.claim ? row.claim.strokeIds || [] : (row.recognition ? row.recognition.strokeIds || [] : []);
  layers.setHighlight(ids);
  const b = layers.bboxOf(ids);
  if (b) centreOn(b);
}

const margin = new Margin($('claims'), $('questions'), {
  send: sendTap, author: AUTHOR, board: BOARD, page: PAGE, strokes: () => layers.strokes, onReveal: revealRow,
  onExpand: () => layout.setCollapsed(false),          // a row selected or revealed opens a collapsed margin first
  pendingRegions: () => [...regions.pending.values()], // a lasso has its row at once, before the server has it
  onForget: (claimId) => record({ type: 'forget', claimId }),   // ctrl+z brings a forgotten row back
  onWithdraw: (claimId, id) => record({ type: 'withdraw', claimId, id }),   // ctrl+z brings the withdrawn versions back
  onOrder: (before, after) => record({ type: 'order', before, after }),   // ctrl+z puts the rows back as they stood
  onAdopt: (ids) => record({ type: 'adopt', ids }),                        // ctrl+z takes an adopted row back
  onSection: (sectionId, notes) => record({ type: 'section', sectionId, ...(notes ? { notes } : {}) }),   // ctrl+z brings a removed section back
  onCopy: (c) => copyDialog(c, { board: BOARD, page: PAGE, branch: BRANCH, commit: COMMIT, author: AUTHOR,     // server/copy.py
    open: (page, branch) => { leaving = true; location.search = `?board=${encodeURIComponent(BOARD)}&page=${encodeURIComponent(page)}${branch && branch !== 'main' ? `&branch=${encodeURIComponent(branch)}` : ''}`; } }),
  onSay: (text, extra) => chairPanel.sayLesson(text, 'keyboard', extra),   // a syllabus section tapped, or the learner's line: the lesson's
  thread: () => chairPanel.thread,                     // on a tutor page the lesson stands in the margin (R-283)
  onProposal: (reply, p) => actOnProposal(reply, p),
  onStop: (open) => chairPanel.stop(open),
});
// the margin's width and its collapse: per browser, like the pen's width; the handle ignores the palm while the pen is near
const layout = initMargin({ main: document.querySelector('main'), handle: $('margin-handle'), collapse: $('margin-collapse'),
  expand: $('margin-expand'), count: $('margin-count'), penNear });

// The Chair's panel (client/chair.js): on the side away from the margin; rows it names select the row in the margin.
const chairPanel = new ChairPanel({ panel: $('chair'), grip: $('chair-grip'), button: $('chair-open'), stuck: $('chair-ask'), sheet }, {
  send: (ev) => link.send(ev), board: BOARD, page: PAGE, author: AUTHOR,
  known: (ref) => margin.claims.some(c => c.ref === ref),
  onRef: (ref) => { const c = margin.claims.find(k => k.ref === ref); if (c) { layout.setCollapsed(false); margin.select(c.id); } },
  act: actOnProposal,
  penNear: () => penNear(),             // a touch while the pen is near is the palm (the paper's rule)
  onThread: () => { if (onTutorPage()) margin.render(); },
  openConsent: (component) => openConsent(component),
});
/** A tap on one of the Chair's proposals: the mathematician's own event, marked as taking that proposal. */
// ---- a formula copied from a row, a reply or the Chair's conversation onto the sheet (client/formulacopy.js) ----
let placing = null;                       // the source waiting for the pen's next tap on the sheet
const placeHint = document.createElement('div');
placeHint.id = 'place-hint'; placeHint.hidden = true;
placeHint.textContent = 'Tap the sheet where the formula goes · Escape to cancel';
paper.append(placeHint);
function setPlacing(source) {
  placing = source;
  placeHint.hidden = !source;
  sheet.classList.toggle('placing', !!source);
}
function placeAt([x, y]) {
  const source = placing;
  setPlacing(null);
  if (source) sendTypeset({ source, size: TEXT_SIZES[textSizeName], colour: penColour, at: () => [Math.round(x * 100) / 100, Math.round(y * 100) / 100] });
}
const formulaCopy = new FormulaCopy([$('margin'), $('chair')], { place: (source) => { textBox.commit(); hideLassoBar(); setPlacing(source); } });

async function actOnProposal(reply, p) {
  const via = { via: 'chair', chairId: reply.id, proposal: p.id };
  const base = { board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), ...via };
  const idOf = (ref) => { const c = margin.claims.find(k => k.ref === ref); if (!c) throw new Error(`${ref} is not on the page`); return c.id; };
  if (p.kind === 'offer') {                // Review this change, from the Chair's comparison of offers
    await link.send({ type: 'review', id: newId('rv'), ...base, action: 'offer', claimId: p.claimId, statementId: p.statementId, offer: p.offer });
  } else if (p.kind === 'forget') {
    const claimId = idOf(p.row);
    await link.send({ type: 'forget', id: newId('f'), ...base, claimId });
    record({ type: 'forget', claimId });                       // ctrl+z brings it back
  } else if (p.kind === 'lesson') {        // a lesson kept: into the installation's store, the tap in the page's log
    await link.send({ type: 'lesson', id: newId('ls'), ...base });
  } else if (p.kind === 'tutor') {         // a tutor page on a subject (R-144): opened by this tap, linked to this page
    goTo(await openTutor(BOARD, p.subject, { page: PAGE }, via));
  } else if (p.kind === 'fetch') {         // a URL fetched as a source (R-289): the server takes the URL from the proposal
    await link.send({ type: 'source', id: newId('so'), ...base });
  } else if (p.kind === 'review') {        // a theorem of a Lean source reviewed (R-290): the server takes what from the proposal
    await link.send({ type: 'sourceReview', id: newId('sr'), ...base });
  } else if (p.kind === 'research') {      // a research task the Chair proposed (R-65): this tap is the mathematician's request
    await link.send({ type: 'request', id: newId('rq'), ...base, claimId: idOf(p.row), verb: 'research' });
  } else if (p.kind === 'task') {          // an offer of the Chair's, tapped: a message with its words, which starts the task
    await (onTutorPage() && !reply.aside ? chairPanel.sayLesson(p.text, 'keyboard', via) : chairPanel.say(p.text, 'keyboard', null, via));   // in the reply's conversation
  } else if (p.kind === 'order') {
    const before = [...margin.fold.order], rows = p.rows.map(idOf);
    await link.send({ type: 'order', id: newId('o'), ...base, rows });
    record({ type: 'order', before, after: rows });            // ctrl+z puts the rows back
  } else if (p.kind === 'row') {
    const ack = await link.send({ type: 'adopt', id: newId('ad'), ...base, claimId: '' });      // no row of its own: the proposal names where it goes
    if (ack && (ack.claimIds || []).length) record({ type: 'adopt', ids: ack.claimIds, replaced: ack.replaced || [] });      // ctrl+z takes it back
  } else if (p.kind === 'answer') {
    // the learner's own message as their answer (R-285): typeset as the text tool does it and sent in their name; the
    // server checks the words against the log, puts the object under the exercise or where the view is empty, and
    // writes the note on the exercise with Check answer started, whose wait shows on the exercise's row
    const say = chairPanel.thread.find(e => e.type === 'say' && e.id === p.sayId);
    const source = String((say || {}).text || '').trim(), size = TEXT_SIZES[textSizeName];
    if (!source) throw new Error('the message is no longer in the conversation');
    const outline = await typesetLayout(source, size);
    const ack = await link.send({ type: 'typeset', id: newId('ty'), ...base, x: 0, y: 0, size, colour: penColour, source,
      engine: TYPESET_ENGINE, outline });
    if (ack && ack.event) { layers.add(typesetStroke(ack.event)); record({ type: 'stroke', ids: [ack.event.id] }); margin.refresh(); }
  }
}
loadLeanTable().then((t) => { chairPanel.ime = attachLean(chairPanel.input, t); }).catch(() => {});
function placeChair() { sheet.classList.toggle('chair-left', layout.hand === 'left'); }
// Voice (client/voice.js): tap the toolbar's or the panel's talk button, tap again to send; or hold the pen's barrel
// button on the paper. While it records, a red frame pulses round the screen and the bar says so with Send and Cancel.
const recBar = $('rec-bar'), recFrame = $('rec-frame');
let recTimer = null;
function showRecording(on) {
  recBar.hidden = recFrame.hidden = !on;
  clearInterval(recTimer);
  if (!on) return;
  const t0 = performance.now(), secs = recBar.querySelector('.secs');
  const tick = () => { const s = Math.floor((performance.now() - t0) / 1000); secs.textContent = s < 60 ? `${s} s` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
  tick(); recTimer = setInterval(tick, 500);
}
const voice = new Voice({ url: `api/pages/${encodeURIComponent(BOARD)}/${encodeURIComponent(PAGE)}/speech`,
  onState: (s, detail) => { chairPanel.voiceState(s, detail); $('talk').classList.toggle('live', s === 'listening'); showRecording(s === 'listening'); },
  onResult: (r) => chairPanel.say(r.transcript, 'voice', null, { transcript: r.transcript, audio: r.audioId }) });
recBar.querySelector('.send').addEventListener('click', () => voice.stop());
recBar.querySelector('.cancel').addEventListener('click', () => voice.cancel());
for (const t of ['pointerdown', 'pointerup']) recBar.addEventListener(t, (e) => e.stopPropagation());
if (voice.available) { voice.bind($('talk')); voice.bind(chairPanel.talk); $('talk').title = 'tap to talk to the Chair, tap again to send'; }
else { $('talk').title = 'voice needs a secure page: localhost here, HTTPS on the tablet'; }
placeChair();

/** A region tapped in lasso mode: its rows brought into view in the margin, the first at the top, all flickering. */
function openRegion(g) {
  margin.reveal(g.claimIds || []);
}

// Lasso timing: from pen-up until the region's recognition is in the fold, which is what the
// mathematician waits for until the region's rows stand in the margin.
const lassoClock = new Map();      // lasso id -> { tUp, strokes }
function lassoTimings(fold) {
  for (const g of fold.regions || []) {
    const c = lassoClock.get(g.lassoId);
    if (!c || g.state === 'recognising') continue;
    lassoClock.delete(g.lassoId);
    const rec = (fold.recognitions || []).find(r => r.id === g.recognitionId);
    const ms = Math.round(performance.now() - c.tUp);
    console.info(`lasso ${g.lassoId}: ${g.error ? 'recognition failed' : `read as ${rec ? rec.kind : '?'}`} ${ms} ms after pen-up`);
    if (g.error || !g.recognitionId) continue;
    send({ type: 'timing', id: newId('tm'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), kind: 'lasso', lassoId: g.lassoId,
      recognitionId: g.recognitionId, recognitionKind: rec ? rec.kind : null, strokes: c.strokes, modelSeconds: rec ? rec.seconds : null,
      lassoToRecognitionMs: ms });
  }
}

// ---- layout and view (zoom and pan; the pen draws, everything else navigates) ----
const VIEW_KEY = `stevin.view.${BOARD}.${PAGE}`;

/** Rows with a lane at work: what a collapsed margin still shows. */
function atWork(state) { return (state.claims || []).filter(busy).length; }

/** Where the paper is on the screen, which the pointer's handlers subtract from every point. The paper moves without
 *  the sheet changing size when the margin changes sides, and no ResizeObserver reports that: so whatever moves the
 *  paper calls this, and so does every press, since ink beside the pen is the one fault a page cannot have. */
function placePaper() { paperRect = paper.getBoundingClientRect(); }

function fit() {
  layers.fit(sheet.clientWidth, sheet.clientHeight);
  placePaper();
  layers.checkScaling();
  applyView(layers.view);
}
window.addEventListener('resize', fit);
if (window.ResizeObserver) new ResizeObserver(() => fit()).observe(sheet);   // the status strip may wrap and resize the sheet

function applyView(v) {
  const zoom = Math.min(Math.max(v.zoom, ZOOM_MIN), ZOOM_MAX);
  const x = Number.isFinite(v.x) ? v.x : 0, y = Number.isFinite(v.y) ? v.y : 0;
  layers.setView({ zoom, x, y });
  paper.style.backgroundSize = `${24 * zoom}px ${24 * zoom}px`;
  paper.style.backgroundPosition = `${(12 - x) * zoom}px ${(12 - y) * zoom}px`;
  const readout = $('zoom'); if (readout) readout.textContent = `${Math.round(zoom * 100)}%`;
  placeLassoBar();
  textBox.place();
  try { localStorage.setItem(VIEW_KEY, JSON.stringify(layers.view)); } catch (_) { /* private mode */ }
  reportView();
}

// Where the mathematician looks, for the record and for placing an agent's figure in it (server/figures.py): a `view`
// event once the view has been still for VIEW_STILL_MS and differs from the last one sent by more than a tenth of its size.
const VIEW_STILL_MS = 1500;
let viewTimer = 0, viewSent = null;
function reportView(now = false) {
  clearTimeout(viewTimer);
  viewTimer = setTimeout(() => {
    if (!layers.width || !layers.height) return;                  // queued by the link while it is down
    const [x0, y0] = layers.toPage(0, 0), [x1, y1] = layers.toPage(layers.width, layers.height);
    const v = { x0: Math.round(x0), y0: Math.round(y0), x1: Math.round(x1), y1: Math.round(y1) };
    const w = v.x1 - v.x0, h = v.y1 - v.y0;
    if (viewSent && Math.abs(v.x0 - viewSent.x0) < w / 10 && Math.abs(v.y0 - viewSent.y0) < h / 10
        && Math.abs(w - (viewSent.x1 - viewSent.x0)) < w / 10) return;
    viewSent = v;
    send({ type: 'view', id: newId('vw'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), ...v, zoom: Math.round(layers.view.zoom * 1000) / 1000 });
  }, now ? 0 : VIEW_STILL_MS);
}

function zoomAt(factor, sx, sy) {                // keep the page point under (sx, sy) fixed
  const v = layers.view;
  const zoom = Math.min(Math.max(v.zoom * factor, ZOOM_MIN), ZOOM_MAX);
  applyView({ zoom, x: v.x + sx / v.zoom - sx / zoom, y: v.y + sy / v.zoom - sy / zoom });
}

function panBy(dx, dy) { const v = layers.view; applyView({ ...v, x: v.x + dx / v.zoom, y: v.y + dy / v.zoom }); }

function resetView() { applyView({ zoom: 1, x: 0, y: 0 }); }

/** Bring every stroke on the page into view, with a margin; the way back when the sheet is unbounded. */
function fitInk() {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const rec of layers.strokes.values()) { const b = rec.bbox; x0 = Math.min(x0, b.x0); y0 = Math.min(y0, b.y0); x1 = Math.max(x1, b.x1); y1 = Math.max(y1, b.y1); }
  if (!isFinite(x0)) { resetView(); return; }
  const pad = 40;
  const zoom = Math.min(layers.width / (x1 - x0 + 2 * pad), layers.height / (y1 - y0 + 2 * pad), ZOOM_MAX);
  applyView({ zoom, x: x0 - pad - (layers.width / zoom - (x1 - x0 + 2 * pad)) / 2, y: y0 - pad });
}

sheet.addEventListener('wheel', (e) => {
  e.preventDefault();
  const sx = e.clientX - paperRect.left, sy = e.clientY - paperRect.top;
  if (e.ctrlKey || e.metaKey) zoomAt(Math.exp(-e.deltaY * 0.002), sx, sy);
  else if (e.shiftKey && !e.deltaX) panBy(e.deltaY, 0);
  else panBy(e.deltaX, e.deltaY);
}, { passive: false });
$('fit').addEventListener('click', fitInk);

function toPage(e) {
  const [x, y] = layers.toPage(e.clientX - paperRect.left, e.clientY - paperRect.top);
  return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
}

function extent(polygon) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of polygon) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  return Math.max(x1 - x0, y1 - y0);
}

function pressureOf(e) {
  if (e.pointerType === 'mouse') return MOUSE_PRESSURE;
  return Math.round(e.pressure * 1000) / 1000;
}

// ---- tools ----
// A button with variants (the lasso, free or rectangle; the shapes) shows the last one picked, remembered
// per browser; a click picks it, and a second click, or its chevron, lists the variants.
const TOOL_TITLES = {
  lasso: $('tool-group').querySelector('[data-tool="lasso"]').title,
  marquee: 'rectangular lasso (m): drag a rectangle round the ink to read it; tap a region for its rows, hold to move it',
  box: 'box (r): drag from corner to corner; Shift for a square',
  arrow: 'arrow (a): drag from its tail to its tip; Shift turns it in steps of 15°',
  ellipse: 'circle or ellipse (o): drag across it; Shift for a circle',
  line: 'line (i): drag from end to end; Shift turns it in steps of 15°',
};
const TOOL_NAMES = { lasso: 'lasso', marquee: 'rectangular lasso', box: 'box', arrow: 'arrow', ellipse: 'circle or ellipse', line: 'line' };
const KEY_OF = Object.fromEntries(Object.entries(TOOL_KEYS).map(([k, t]) => [t, k]));
const PICKS_KEY = 'stevin.toolPicks';
const groupButtons = [...document.querySelectorAll('#tool-group button[data-variants]')];
const variantsOf = (b) => b.dataset.variants.split(' ');
function showVariant(b, t) {
  b.dataset.tool = t;
  b.title = TOOL_TITLES[t];
  b.removeAttribute('aria-label');
  iconify(b, t);
}
for (const b of document.querySelectorAll('#tool-group button[data-tool]')) {
  b.addEventListener('click', () => {
    if (b.dataset.variants && variantsOf(b).includes(tool)) { togglePopover(toolPick(b), b); return; }
    setTool(b.dataset.tool);
  });
}
for (const c of document.querySelectorAll('#tool-group button[data-pick]')) {
  c.addEventListener('click', () => { const b = c.previousElementSibling; togglePopover(toolPick(b), b); });
}
/** The list of a button's variants, filled for that button. */
function toolPick(b) {
  const pop = $('tool-pick');
  pop.replaceChildren(...variantsOf(b).map((t) => {
    const item = document.createElement('button');
    item.type = 'button'; item.dataset.variant = t; item.setAttribute('role', 'menuitem'); item.title = TOOL_TITLES[t];
    item.innerHTML = ICONS[t];
    const name = document.createElement('span'); name.textContent = TOOL_NAMES[t];
    const key = document.createElement('kbd'); key.textContent = KEY_OF[t] || '';
    item.append(name, key);
    item.classList.toggle('active', t === tool);
    item.addEventListener('click', () => { pop.hidden = true; setTool(t); });
    return item;
  }));
  return pop;
}
function setTool(t) {
  tool = t;
  for (const b of groupButtons) if (variantsOf(b).includes(t) && b.dataset.tool !== t) {
    showVariant(b, t);
    try { localStorage.setItem(PICKS_KEY, JSON.stringify(groupButtons.map(g => g.dataset.tool))); } catch (_) { /* private mode */ }
  }
  if (t !== 'text') textBox.commit();          // another tool puts what was typed on the page
  const lassoing = t === 'lasso' || t === 'marquee';
  if (!lassoing) hideLassoBar();
  regions.setVisible(lassoing);                // regions are shaded in lasso mode only
  for (const b of document.querySelectorAll('#tool-group button[data-tool]')) {
    const on = b.dataset.tool === t;
    b.classList.toggle('active', on);
    b.setAttribute('aria-pressed', on);
  }
  sheet.style.cursor = t === 'eraser' ? 'cell' : t === 'space' ? 'row-resize' : t === 'text' ? 'text' : 'crosshair';
}
// The keys (client/keys.js): typing into a box or a field never reaches them.
document.addEventListener('keydown', (e) => {
  const a = keyAction(e, { active: !!active, selection: !!selection, overlay: !!document.querySelector('.logview') });
  if (!a) return;
  e.preventDefault();
  if (a.act === 'undo') undo(); else if (a.act === 'redo') redo();
  else if (a.act === 'tool') setTool(a.tool);
  else if (a.act === 'zoom') zoomAt(a.factor, layers.width / 2, layers.height / 2);
  else if (a.act === 'reset') resetView();
  else if (a.act === 'fit') fitInk();
  else if (a.act === 'pan') panBy(a.dx, a.dy);
  else if (a.act === 'grab') { spaceHeld = true; sheet.style.cursor = 'grab'; }
  else if (a.act === 'delete') deleteSelection();
  else if (a.act === 'escape') escapeAll();
  else if (a.act === 'keymap') toggleKeymap();
});
document.addEventListener('keyup', (e) => { if (e.key === ' ' && spaceHeld) { spaceHeld = false; setTool(tool); } });

/** Escape: whatever stands over the page closes, the lasso's bar and loop, a lit row, a popover; an
 *  interaction under way (a lasso, a drag) is cancelled as a pointercancel would. */
function escapeAll() {
  if (voice.recording) { voice.cancel(); return; }            // Escape throws a recording away first
  if (placing) { setPlacing(null); return; }                  // then a formula waiting for its place
  if (active && active.kind !== 'pen') {
    const a = active; active = null;
    clearTimeout(a.timer);
    if (a.kind === 'drag') { regions.endDrag(); if (a.fromBar && selection) selection.moving = false; }
    layers.setOffset(null);
    if (a.kind === 'eraser') {
      for (const id of a.ids) { const ev = erased.get(id); if (ev) { layers.add(ev); erased.delete(id); } }
      layers.remove([...a.masks.values()].map(m => m.id));      // the masks drawn so far go
    }
    if (a.kind === 'pan') sheet.classList.remove('panning');
    if (a.kind === 'shapedrag') layers.cancelLive();
    try { sheet.releasePointerCapture(a.pointerId); } catch (_) { /* fine */ }
  }
  textBox.commit();
  hideLassoBar();
  layers.setOverlay(null);
  layers.setHighlight([]);
  regions.setFocus(null);
  for (const p of document.querySelectorAll('.popover')) p.hidden = true;
}

// ---- pointer events ----
function coalesced(e) { return e.getCoalescedEvents ? (e.getCoalescedEvents().length ? e.getCoalescedEvents() : [e]) : [e]; }

function penNear() { return penDown || Date.now() - penSeen < PALM_MS; }
/** Every pen event, hovering included: any touch that began just before was the palm landing first. */
function notePen(e) {
  penSeen = Date.now();
  if (!touches.size) return;
  let view0 = null;
  for (const [id, t] of touches) {
    if (penSeen - t.t0 >= PALM_GRACE_MS) continue;
    if (!view0 || t.t0 < view0.t0) view0 = t;
    palms.add(id); touches.delete(id); palmsRejected++;
  }
  if (view0) { pinch = null; applyView(view0.view); }
}
function touchNavStart(e) {
  if (penNear()) { palms.add(e.pointerId); palmsRejected++; return; }
  touches.set(e.pointerId, { x: e.clientX, y: e.clientY, t0: Date.now(), view: { ...layers.view } });
  sheet.setPointerCapture(e.pointerId);
  const pts = [...touches.values()];
  pinch = pts.length >= 2 ? { d: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y), cx: (pts[0].x + pts[1].x) / 2, cy: (pts[0].y + pts[1].y) / 2 } : null;
}

function touchNavMove(e) {
  if (palms.has(e.pointerId)) return;
  const prev = touches.get(e.pointerId);
  if (!prev) return;
  const cur = { x: e.clientX, y: e.clientY };
  touches.set(e.pointerId, cur);
  const pts = [...touches.values()];
  if (pts.length >= 2 && pinch) {                 // two fingers: pinch to zoom about the midpoint, drag to pan
    const d = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
    const cx = (pts[0].x + pts[1].x) / 2, cy = (pts[0].y + pts[1].y) / 2;
    if (pinch.d > 0) zoomAt(d / pinch.d, cx - paperRect.left, cy - paperRect.top);
    panBy(pinch.cx - cx, pinch.cy - cy);
    pinch = { d, cx, cy };
  } else if (pts.length === 1) panBy(prev.x - cur.x, prev.y - cur.y);
}

function touchNavEnd(e) {
  if (palms.delete(e.pointerId)) return;
  touches.delete(e.pointerId);
  pinch = null;
  try { sheet.releasePointerCapture(e.pointerId); } catch (_) { /* fine */ }
}

sheet.addEventListener('pointerdown', (e) => {
  placePaper();
  if (e.pointerType === 'touch') { touchIgnored++; touchNavStart(e); return; }   // fingers navigate, palms do nothing
  if (e.pointerType === 'pen') { notePen(e); penDown = true; }
  // Middle button, or space held, pans with any pointer.
  if (e.button === 1 || (spaceHeld && e.button === 0)) {
    active = { kind: 'pan', pointerId: e.pointerId, x: e.clientX, y: e.clientY };
    sheet.setPointerCapture(e.pointerId); sheet.classList.add('panning'); e.preventDefault(); return;
  }
  // Only the primary button draws. A pen's barrel button (button 2) is reserved for talk
  // and, pressed while hovering, arrives as a pointerdown with zero pressure; its eraser end is button 5.
  // The pen's barrel button (button 2) is talk: held anywhere on the paper it records for the Chair.
  if (e.pointerType === 'pen' && e.button === 2) {
    active = { kind: 'talk', pointerId: e.pointerId };
    sheet.setPointerCapture(e.pointerId);
    if (!speechOff) voice.start();          // speech that may not leave and has nowhere of yours to go (invariant 6)
    e.preventDefault();
    return;
  }
  // The mouse's right button lassoes from any tool, as the pen's eraser end erases.
  const rightLasso = e.pointerType === 'mouse' && e.button === 2;
  if (e.button !== 0 && e.button !== 5 && !rightLasso) return;
  sheet.setPointerCapture(e.pointerId);
  if (selection && selection.moving && !rightLasso) {         // the bar's move: this drag moves the lassoed ink, whatever the tool
    active = { kind: 'drag', pointerId: e.pointerId, region: { lassoId: selection.lassoId }, ids: selection.ids, x: e.clientX, y: e.clientY, fromBar: true };
    regions.startDrag(selection.lassoId);
    layers.setOffset(selection.ids, 0, 0);
    e.preventDefault();
    return;
  }
  if (placing && !rightLasso && e.button === 0) {          // a copied formula waits for this tap (client/formulacopy.js)
    active = { kind: 'place', pointerId: e.pointerId, x: e.clientX, y: e.clientY, at: toPage(e) };
    e.preventDefault();
    return;
  }
  hideLassoBar();                              // any other pointerdown on the page closes the lasso's bar
  layers.setOverlay(null);                     // any pointerdown clears a standing lasso loop
  layers.setHighlight([]);                     // and the lit ink or region of a margin row
  regions.setFocus(null);
  const t0 = Date.now();
  const base = { board: BOARD, page: PAGE, author: AUTHOR, t0 };
  // A pen's eraser end (Pointer Events button 5 / buttons bit 32) erases regardless of the tool.
  // The CTL-4100 pen has no eraser end; the tool button or the e key selects the eraser there.
  const eraserEnd = e.pointerType === 'pen' && (e.button === 5 || (e.buttons & 32) !== 0);
  const use = eraserEnd ? 'eraser' : rightLasso ? 'lasso' : tool;
  if (use === 'pen') {
    const ev = { type: 'stroke', id: newId('s'), ...base, pointerId: e.pointerId, pointerType: e.pointerType, tool: 'pen', colour: penColour, size: PEN_WIDTHS[penWidthName], thinning: penThinning, points: [] };
    active = { kind: 'pen', pointerId: e.pointerId, ev };
    layers.beginLive(ev);
    addPoints(e);
  } else if (DRAG_KINDS.includes(use)) {
    // The shape tools: the drag makes the shape outright; the record is a stroke a snap would have made.
    const ev = { type: 'stroke', id: newId('s'), ...base, pointerId: e.pointerId, pointerType: e.pointerType, tool: 'pen', colour: penColour, size: PEN_WIDTHS[penWidthName], thinning: penThinning, points: [] };
    const at = toPage(e);
    active = { kind: 'shapedrag', pointerId: e.pointerId, ev, use, from: at, x: e.clientX, y: e.clientY, raw: [rawPoint(e, ev, at)], anchors: shapeAnchors(ev.id) };
    layers.beginLive(ev);
  } else if (use === 'eraser') {
    active = { kind: 'eraser', pointerId: e.pointerId, ids: new Set(), masks: new Map(), base };
    erasePoints(e);
  } else if (use === 'space') {
    // Insert space: everything wholly below the line where the pen came down moves with the drag, across
    // the whole page. Up closes a gap, never past the ink below. A region moves when all of its ink moves (a
    // loop is drawn with a margin above its ink, so a line in that margin must not move the ink without the region); a
    // region the line cuts through stays, as a stroke the line crosses does; a region with no ink left moves when it
    // lies wholly below.
    const y0 = toPage(e)[1];
    const ids = [], lassoIds = [];
    let top = Infinity;
    for (const [id, rec] of layers.strokes) if (rec.bbox.y0 >= y0) { ids.push(id); top = Math.min(top, rec.bbox.y0); }
    const moving = new Set(ids);
    for (const g of regions.all()) {
      const own = (g.strokeIds || []).filter(id => layers.strokes.has(id));
      if (own.length ? own.every(id => moving.has(id)) : boxOf(g.polygon).y0 >= y0) lassoIds.push(g.lassoId);
    }
    active = { kind: 'space', pointerId: e.pointerId, y0, y: e.clientY, dy: 0, ids, lassoIds, room: isFinite(top) ? top - y0 : 0, base };
    layers.setOffset(ids, 0, 0);
    layers.setOverlay((ctx, z) => drawSpace(ctx, z, active && active.kind === 'space' ? active : null));
  } else if (use === 'text') {
    // a tap opens a box there; a box already open is put on the page first, as a tap elsewhere does
    textBox.commit();
    active = { kind: 'texttap', pointerId: e.pointerId, x: e.clientX, y: e.clientY, at: toPage(e) };
  } else if (use === 'lasso' || use === 'marquee') {
    const at = toPage(e);
    const g = regions.hit(at[0], at[1]);
    if (g) {                                   // on a region: a tap brings its rows into view, a held pen picks it up
      active = { kind: 'press', pointerId: e.pointerId, region: g, x: e.clientX, y: e.clientY, polygon: [at], base };
      const press = active;
      press.timer = setTimeout(() => {
        if (active !== press || press.region.state === 'stale' || press.region.pending) return;
        active = { ...press, kind: 'drag', ids: press.region.strokeIds || [] };
        regions.startDrag(press.region.lassoId);
        layers.setOffset(active.ids, 0, 0);
      }, HOLD_MS);
      if (use === 'marquee') active.rect = at;
    } else {
      startLasso(e, [at], base, use === 'marquee' ? at : null);
    }
  }
  e.preventDefault();
});

sheet.addEventListener('pointermove', (e) => {
  if (e.pointerType === 'touch') { touchNavMove(e); return; }
  if (e.pointerType === 'pen') notePen(e);                                        // hovering counts: the hand is on the glass
  if (!active) { hoverCursor(e); return; }
  if (e.pointerId !== active.pointerId) return;
  if (active.kind === 'pan') { panBy(active.x - e.clientX, active.y - e.clientY); active.x = e.clientX; active.y = e.clientY; return; }
  if (active.kind === 'pen') addPoints(e);
  else if (active.kind === 'eraser') erasePoints(e);
  else if (active.kind === 'lasso' && active.rect) { active.polygon = rectangle(active.rect, toPage(e)); layers.requestFrame(); }
  else if (active.kind === 'lasso') { for (const c of coalesced(e)) active.polygon.push(toPage(c)); layers.requestFrame(); }
  else if (active.kind === 'shapedrag') dragTo(e);
  else if (active.kind === 'space') {
    active.dy = Math.max((e.clientY - active.y) / layers.view.zoom, -Math.max(0, active.room - 4));   // up: not past the ink below
    layers.setOffset(active.ids, 0, active.dy);
  }
  else if (active.kind === 'press') {
    for (const c of coalesced(e)) active.polygon.push(toPage(c));
    if (Math.hypot(e.clientX - active.x, e.clientY - active.y) > HOLD_SLOP) {   // moved before the hold: a new lasso over the region
      clearTimeout(active.timer);
      startLasso(e, active.polygon, active.base, active.rect);
    }
  } else if (active.kind === 'drag') {
    const z = layers.view.zoom;
    active.dx = (e.clientX - active.x) / z; active.dy = (e.clientY - active.y) / z;
    regions.moveDrag(active.dx, active.dy);
    layers.setOffset(active.ids, active.dx, active.dy);
  }
});

/** The cursor says what a press would do: in lasso mode, a hand over a region (its rows, or hold to move it). */
function hoverCursor(e) {
  if ((tool !== 'lasso' && tool !== 'marquee') || spaceHeld) return;
  const at = toPage(e);
  sheet.style.cursor = regions.hit(at[0], at[1]) ? 'pointer' : 'crosshair';
}

/** A lasso under way; `rect`, where a rectangular one began, makes it the rectangle from there to the pointer. */
function startLasso(e, polygon, base, rect = null) {
  active = { kind: 'lasso', pointerId: e.pointerId, polygon: rect ? rectangle(rect, toPage(e)) : polygon, base, rect };
  layers.setOverlay((ctx, z) => drawLoop(ctx, active && active.kind === 'lasso' ? active.polygon : [], false, z));
}

function finish(e) {
  if (e.pointerType === 'touch') { touchNavEnd(e); return; }
  if (e.pointerType === 'pen') { notePen(e); penDown = false; }
  if (!active || e.pointerId !== active.pointerId) return;
  const a = active; active = null;
  if (a.kind === 'pan') { sheet.classList.remove('panning'); try { sheet.releasePointerCapture(e.pointerId); } catch (_) { /* fine */ } return; }
  if (a.kind === 'talk') { voice.stop(); try { sheet.releasePointerCapture(e.pointerId); } catch (_) { /* fine */ } return; }
  if (a.kind === 'pen') commitStroke(a);
  else if (a.kind === 'shapedrag') {
    // a tap, or a drag cancelled, draws nothing
    if (e.type === 'pointerup' && a.shape && Math.hypot(e.clientX - a.x, e.clientY - a.y) >= MIN_LASSO) commitStroke(a);
    else layers.cancelLive();
  } else if (a.kind === 'eraser') {
    const ids = [...a.ids], all = [...a.masks.values()];
    const masks = all.filter(m => layers.maskTakes(m));          // a pass beside an object, taking none of it, is no mask
    layers.remove(all.filter(m => !masks.includes(m)).map(m => m.id));
    if (ids.length) send({ type: 'erase', id: newId('e'), ...a.base, strokeIds: ids });
    for (const m of masks) {
      link.send({ ...m, ...a.base, id: m.id, type: 'mask' }).catch((err) => {    // refused: the object is drawn whole again
        layers.remove([m.id]);
        refusedOnSheet('the eraser', err.message);
      });
    }
    if (ids.length && !masks.length) record({ type: 'erase', ids });
    else if (masks.length) record({ type: 'eraser', ids, masks: masks.map(m => m.id) });      // one undo for the gesture
    if (ids.length || masks.length) margin.refresh();
  } else if (a.kind === 'space') {
    layers.setOffset(null);
    layers.setOverlay(null);
    const dy = Math.round((a.dy || 0) * 10) / 10;
    if (e.type === 'pointerup' && Math.abs(dy) >= 0.5 && a.ids.length) {
      shiftSpace(a.ids, a.lassoIds, dy);
      record({ type: 'space', ids: a.ids, lassoIds: a.lassoIds, dy });
    }
  } else if (a.kind === 'place') {             // a tap puts the formula there; a drag leaves it waiting
    if (e.type === 'pointerup' && Math.hypot(e.clientX - a.x, e.clientY - a.y) <= HOLD_SLOP) placeAt(a.at);
  } else if (a.kind === 'texttap') {           // a tap, not a drag, opens the text box; a double tap on typed ink edits it
    if (e.type === 'pointerup' && Math.hypot(e.clientX - a.x, e.clientY - a.y) <= HOLD_SLOP) {
      const now = performance.now(), prev = lastTextTap;
      lastTextTap = { t: now, x: e.clientX, y: e.clientY };
      const tid = prev && now - prev.t <= DOUBLE_TAP_MS && Math.hypot(e.clientX - prev.x, e.clientY - prev.y) <= DOUBLE_TAP_PX ? typedAt(a.at[0], a.at[1]) : null;
      if (tid) { lastTextTap = null; editText(tid); }
      else textBox.openAt(a.at[0], a.at[1], TEXT_SIZES[textSizeName], penColour, PALETTE[penColour]);
    }
  } else if (a.kind === 'press') {             // a tap on a region; a cancelled press is nothing
    clearTimeout(a.timer);
    if (e.type === 'pointerup') {
      const g = regions.get(a.region.lassoId) || a.region;
      openRegion(g);
      // the bar comes back with the tap: the ink can be recoloured, copied or deleted while it is read, and while its
      // reading asks a question (on the tablet the tap on the region would otherwise close the bar for good)
      if ((g.strokeIds || []).length) showLassoBar({ lassoId: g.lassoId, ids: g.strokeIds });
    }
  } else if (a.kind === 'drag') {
    regions.endDrag();
    layers.setOffset(null);
    const dx = Math.round((a.dx || 0) * 10) / 10, dy = Math.round((a.dy || 0) * 10) / 10;
    if (e.type === 'pointerup' && Math.abs(dx) + Math.abs(dy) >= 0.5) {   // a cancelled drag puts the region back
      moveRegion(a.region.lassoId, a.ids, dx, dy);
      record({ type: 'move', lassoId: a.region.lassoId, ids: a.ids, dx, dy });
    }
    if (a.fromBar) { selection.moving = false; showLassoBar(selection); }
  } else if (a.kind === 'lasso') {
    const tUp = performance.now();
    const polygon = simplify(a.polygon);
    const big = polygon.length >= 3 && extent(polygon) * layers.view.zoom >= MIN_LASSO;   // a tap is not a lasso (screen px)
    const strokeIds = big ? enclosed(layers.strokes, polygon) : [];
    layers.setOverlay(null);
    if (big) {
      // Around ink, a lasso is a region: the server reads it and the fold gives it its state from here on.
      const ev = { type: 'lasso', id: newId('l'), ...a.base, polygon, strokeIds, ...(strokeIds.length ? { region: true } : {}) };
      console.info('lasso encloses', strokeIds);
      if (strokeIds.length) { regions.addPending(ev.id, polygon, strokeIds); lassoClock.set(ev.id, { tUp, strokes: strokeIds.length }); margin.refresh(); }
      if (strokeIds.length) showLassoBar({ lassoId: ev.id, ids: strokeIds });
      link.send(ev).catch((err) => { regions.pending.delete(ev.id); layers.requestFrame(); margin.refresh(); console.warn(`lasso ${ev.id} refused:`, err.message); });
    }
  }
  try { sheet.releasePointerCapture(e.pointerId); } catch (_) { /* already released */ }
}
sheet.addEventListener('pointerup', finish);
sheet.addEventListener('pointercancel', finish);   // Windows Ink may cancel mid-stroke: commit, do not discard
sheet.addEventListener('contextmenu', (e) => e.preventDefault());

// ---- straighten and shapes: the pen held still at a stroke's end for SHAPE_HOLD_MS snaps it to the shape it
// looks like (client/shapes.js); while the pen stays down the shape follows it; lifting keeps the shape. The stroke keeps
// what was drawn in `drawn` and the shape's geometry in `shape`. Off, or without joining, in the pen popover.
const SHAPE_HOLD_MS = 500, SHAPE_SLOP = 4;          // CSS px the pen may tremble while held
function holdWatch(e) {
  if (!shapeCfg.on || !active || active.kind !== 'pen' || active.shape) return;
  const at = [e.clientX, e.clientY];
  if (active.holdAt && Math.hypot(at[0] - active.holdAt[0], at[1] - active.holdAt[1]) <= SHAPE_SLOP) return;
  active.holdAt = at;
  clearTimeout(active.holdTimer);
  const mine = active;
  active.holdTimer = setTimeout(() => { if (active === mine) snapShape(mine); }, SHAPE_HOLD_MS);
}
function shapeOpts() { return { px: 1 / layers.view.zoom, join: shapeCfg.join, joinPx: shapeCfg.joinPx }; }
function shapeAnchors(except) {
  const out = [];
  for (const [id, rec] of layers.strokes) if (id !== except && rec.ev.shape) out.push(...anchorsOf(rec.ev.shape));
  return out;
}
function snapShape(a) {
  const raw = a.ev.points.slice();
  const fit = fitShape(raw, shapeOpts());
  if (!fit) return;
  a.raw = raw;
  a.pressure = Math.round(Math.max(0.05, raw.reduce((s, p) => s + p[2], 0) / raw.length) * 1000) / 1000;
  a.anchors = shapeAnchors(a.ev.id);
  a.shape = joinShape(fit, a.anchors, shapeOpts());
  a.ev.shape = a.shape;
  layers.setLivePoints(shapePoints(a.shape, a.pressure));
}
function followShape(e) {
  const a = active;
  const moved = adjustShape(a.shape, toPage(e), shapeOpts());
  a.shape = joinShape(moved, a.anchors, shapeOpts());
  a.ev.shape = a.shape;
  layers.setLivePoints(shapePoints(a.shape, a.pressure));
}

// The shape tools' drag: from where it began to the pointer, Shift for a square, a circle or steps of 15°;
// ends join other shapes as a snap's do. `drawn` keeps the pointer's path, as a snapped stroke keeps the hand's.
function rawPoint(c, ev, at) { return [at[0], at[1], pressureOf(c), c.tiltX | 0, c.tiltY | 0, Math.max(0, Math.round(Date.now() - ev.t0))]; }
function dragTo(e) {
  const a = active;
  for (const c of coalesced(e)) a.raw.push(rawPoint(c, a.ev, toPage(c)));
  a.shape = dragShape(a.use, a.from, toPage(e), { ...shapeOpts(), square: e.shiftKey, anchors: a.anchors });
  a.raw = a.raw.slice(-20000);
  a.ev.shape = a.shape;
  layers.setLivePoints(shapePoints(a.shape, MOUSE_PRESSURE));
}
function rectangle(a, b) { return [[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]]; }

function addPoints(e) {
  const ev = active.ev;
  if (active.shape) { followShape(e); return; }
  holdWatch(e);
  let full = false;
  for (const c of coalesced(e)) {
    const [x, y] = toPage(c);
    full = layers.pushLive([x, y, pressureOf(c), c.tiltX | 0, c.tiltY | 0, Math.max(0, Math.round(Date.now() - ev.t0))]) || full;
  }
  pendingLatency = e.timeStamp;
  if (full) {                                  // long stroke: commit and continue in a new one
    const last = ev.points[ev.points.length - 1];
    commitStroke();
    const next = { ...ev, id: newId('s'), t0: Date.now(), points: [] };
    active.ev = next;
    layers.beginLive(next);
    layers.pushLive([last[0], last[1], last[2], last[3], last[4], 0]);
  }
}

// Scratch-out: a stroke that goes back and forth over ink erases the ink it runs over and is not kept; over
// empty paper it stays ink. One undo brings the ink back. Off in the pen popover.
function scratchOut(a) {
  if (!scratchCfg.on || !a || a.shape || !layers.live) return false;
  const pts = layers.live.ev.points, px = 1 / layers.view.zoom;
  const outline = scribble(pts, { px });
  if (!outline) return false;
  const xs = outline.map(q => q[0]), ys = outline.map(q => q[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const near = [...layers.strokes].filter(([, r]) => r.bbox.x1 >= x0 && r.bbox.x0 <= x1 && r.bbox.y1 >= y0 && r.bbox.y0 <= y1)
    .map(([id, r]) => [id, r.ev.points]);
  const ids = scratched(outline, near, pts, { px });
  if (!ids.length) return false;
  clearTimeout(a.holdTimer);
  layers.cancelLive();
  eraseIds(ids, { by: 'scratch' });
  record({ type: 'erase', ids });
  return true;
}

let lastPointerType = 'pen';
function commitStroke(a) {
  if (scratchOut(a)) return;
  if (a && a.shape) {                          // the shape, and what was drawn, for the record
    clearTimeout(a.holdTimer);
    a.ev.shape = roundShape(a.shape);
    a.ev.drawn = a.raw;
    if (a.kind === 'shapedrag') layers.setLivePoints(shapePoints(a.ev.shape, MOUSE_PRESSURE));
  } else if (a) clearTimeout(a.holdTimer);
  const ev = layers.endLive();
  if (ev) { send(ev); record({ type: 'stroke', ids: [ev.id] }); strokesSinceTiming++; lastPointerType = ev.pointerType; sendPenTiming(); }
}

function erasePoints(e) {
  const r = ERASER_RADIUS / layers.view.zoom;
  for (const c of coalesced(e)) {
    const [x, y] = toPage(c);
    for (const id of layers.hitTest(x, y, r)) active.ids.add(id);
    // over a typeset object the eraser takes what it touches: a mask of the eraser's width on it, from where it came in
    for (const tid of layers.typesetAt(x, y, r)) {
      let m = active.masks.get(tid);
      if (!m) { m = { type: 'mask', id: newId('mk'), target: tid, points: [], width: Math.round(2 * r * 100) / 100 }; active.masks.set(tid, m); }
      m.points.push([Math.round(x * 100) / 100, Math.round(y * 100) / 100]);
    }
  }
  for (const m of active.masks.values()) layers.addMask({ ...m, points: [...m.points] });
  if (active.ids.size) {                                 // hide at once; the event goes on pointerup
    for (const id of active.ids) { const rec = layers.strokes.get(id); if (rec) erased.set(id, rec.ev); }
    layers.remove([...active.ids]);
  }
}

function send(ev) {
  link.send(ev).catch((err) => console.warn(`${ev.type} ${ev.id} refused:`, err.message));
}

/** What the server refused on the sheet, said on the status strip for a while, so that the page does not show what the
 *  record does not hold without a word. */
let refusedTimer = null;
function refusedOnSheet(what, why) {
  console.warn(`${what} refused:`, why);
  setOwnWork({ warn: true, text: `${what} was not kept: ${why}` });
  clearTimeout(refusedTimer);
  refusedTimer = setTimeout(() => setOwnWork(null), 10000);
}

// ---- the page's history: commits, tags, branches; a commit opened read-only ----
const historyPanel = new HistoryPanel($('page-history'), $('history'), {
  board: BOARD, page: PAGE, branch: BRANCH, commit: COMMIT, author: AUTHOR, newId,
  send: (ev) => rawSend(ev), go: (q) => goToView(q) });
$('page-history').addEventListener('click', () => { historyPanel.render(); togglePopover($('history'), $('page-history')); });
const pendingBar = new PendingBar($('pending-bar'), { revise: () => openReview() });
const fixBar = new FixBar($('fix-bar'), {
  start: () => link.send({ type: 'fix', id: newId('fx'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), action: 'start' }) });
let lastHistory = null;
function showHistory(state) {
  if (!state || !state.history) return;
  lastHistory = state.history;
  if (!COMMIT) {
    lastState = state;
    if (state.pending && state.pending.review && !review.isOpen) openReview();     // open in another tab, or before a reload
    else review.update(state);
    margin.reviewing = !!(state.pending && state.pending.review);
  }
  historyPanel.update(state.history, state.pending);
  // on a tutor page Fix's bar takes the pending page's place (R-265)
  if (!COMMIT) pendingBar.show(fixBar.show(state.fix) ? null : state.pending);
  if (COMMIT) {
    const found = historyPanel.find(COMMIT);
    commitBand($('view-bar'), found && found.commit, BRANCH, () => goToView(found && found.branch.name !== 'main' ? { branch: found.branch.name } : {}));
  } else if (BRANCH !== 'main') {
    const bar = $('view-bar');
    bar.hidden = false;
    bar.replaceChildren();
    const say = document.createElement('span'); say.className = 'say'; say.textContent = `Branch ${BRANCH} · its own working copy`;
    const back = document.createElement('button'); back.textContent = 'to main';
    back.addEventListener('click', () => goToView({}));
    bar.append(say, back);
  }
}
function goToView(q) {
  leaving = true;
  const extra = q.commit ? `&commit=${encodeURIComponent(q.commit)}` : q.branch ? `&branch=${encodeURIComponent(q.branch)}` : '';
  location.search = `?board=${encodeURIComponent(BOARD)}&page=${encodeURIComponent(PAGE)}${extra}`;
}
// On a commit opened read-only, the first edit starts a branch from it: its name is asked for, filled in from the
// tag or the date, and the edit goes ahead on the new branch; the commit itself never changes.
const NOT_EDITS = new Set(['timing', 'view', 'commit', 'tag', 'branch', 'reset']);
const rawSend = link.send.bind(link);
let branching = null;
const AFTER_BRANCH = 'stevin-after-branch';
link.send = (ev) => {
  if (!COMMIT || NOT_EDITS.has(ev.type)) return rawSend(ev);
  if (!branching) branching = startBranch();
  return branching.then((name) => {
    if (!name) throw new Error('this commit is read-only: an edit starts a branch from it');
    try {                          // the edit goes ahead on the branch, sent from its own working copy after the reload
      const q = JSON.parse(sessionStorage.getItem(AFTER_BRANCH) || '[]');
      q.push({ board: BOARD, page: PAGE, branch: name, ev });
      sessionStorage.setItem(AFTER_BRANCH, JSON.stringify(q));
    } catch (_) { /* private mode: the edit is lost, the branch stands */ }
    clearTimeout(branchGo); branchGo = setTimeout(() => goToView({ branch: name }), 300);
    return { id: ev.id, seq: 0, queued: true };
  });
};
let branchGo = 0;
async function startBranch() {
  const found = historyPanel.find(COMMIT);
  if (!found) return null;
  const name = await branchDialog(found.commit, (lastHistory ? lastHistory.branches : []).map(b => b.name));
  if (!name) { branching = null; return null; }
  await rawSend({ type: 'branch', id: newId('br'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), name, fromCommit: COMMIT });
  return name;
}
function sendAfterBranch() {
  let q = [];
  try { q = JSON.parse(sessionStorage.getItem(AFTER_BRANCH) || '[]'); sessionStorage.removeItem(AFTER_BRANCH); } catch (_) { return; }
  for (const x of q) if (x.board === BOARD && x.page === PAGE && x.branch === BRANCH) rawSend(x.ev).then(() => loadPage()).catch(() => {});
}
// the review of a pending change: a screen of its own; the page is read-only while it is open
const review = new Review($('review'), { board: BOARD, page: PAGE, branch: BRANCH, author: AUTHOR, newId, send: (ev) => rawSend(ev),
  openChair: () => chairPanel.setOpen(true),
  fetchCommit: async (id) => (await fetch(`api/pages/${BOARD}/${PAGE}?commit=${encodeURIComponent(id)}&strokes=0`)).json() });
let lastState = null;
const openReview = () => { if (lastState) review.open(lastState).catch((err) => console.warn('review', err)); };

// ---- pages: list, go to, new, delete, export; page operations, not pen tools (R-3) ----
let leaving = false;
function goTo(page) { leaving = true; location.search = `?board=${encodeURIComponent(BOARD)}&page=${encodeURIComponent(page)}`; }

// The page menu: the button says the page's number only; the list it opens says each page in full.
async function loadPages() {
  const list = $('page-list');
  if (!list) return [];
  let pages = [];
  let info = {};
  try { const all = (await (await fetch(`api/boards/${BOARD}`)).json()).pages; pages = all.map(p => p.page); info = Object.fromEntries(all.map(p => [p.page, p])); } catch (_) { /* server down */ }
  if (!pages.includes(PAGE)) pages.push(PAGE);
  list.replaceChildren();
  for (const p of pages) {
    const b = document.createElement('button');
    b.type = 'button'; b.setAttribute('role', 'menuitem'); b.dataset.page = p;
    b.textContent = `page ${p}` + ((info[p] || {}).kind === 'tutor' ? ` · tutor: ${String(info[p].subject || '')}` : '');   // a tutor page says so
    if (p === PAGE) { b.className = 'active'; b.setAttribute('aria-current', 'page'); }
    b.addEventListener('click', () => { list.hidden = true; if (p !== PAGE) goTo(p); });
    list.append(b);
  }
  $('page-number').textContent = PAGE;
  $('page-menu').title = `page ${PAGE} of this board` + ((info[PAGE] || {}).kind === 'tutor' ? ` · tutor: ${info[PAGE].subject || ''}` : '') + ': tap for the others';
  $('page-export').href = `api/pages/${BOARD}/${PAGE}/archive`;
  return pages;
}
const PAGE_API = `api/pages/${encodeURIComponent(BOARD)}/${encodeURIComponent(PAGE)}`;
$('page-report').href = `${PAGE_API}/report.zip`;
const ownWork = () => setOwnWork((exportButton && exportButton.view()) || (reportButton && reportButton.view()));
exportButton = new ExportButton($('page-export'), { changed: ownWork });
reportButton = new ReportButton($('page-report'), $('report-menu'), { base: PAGE_API, changed: ownWork,
                                                                      toggle: (pop, b) => togglePopover(pop, b) });
reportButton.update(lastReports);
tutorButton = new TutorButton($('page-tutor'), $('tutor-menu'), { board: BOARD, page: PAGE, goTo, toggle: (pop, b) => togglePopover(pop, b),
                                                                  say: (text) => console.warn(text) });
showPageKind(lastPageKind);
setInterval(() => { if (reportButton.job || exportButton.job) ownWork(); }, 1000);
$('page-menu').addEventListener('click', async () => {
  const list = $('page-list');
  if (list.hidden) await loadPages();
  togglePopover(list, $('page-menu'));
});
$('page-new').addEventListener('click', async () => {
  try { const d = await (await fetch(`api/boards/${BOARD}/pages`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ origin: { page: PAGE } }),   // its settings come along (R-94)
  })).json(); goTo(d.page); } catch (err) { console.warn('new page failed', err); }
});
// Two taps delete: the first arms the button for four seconds, the second deletes. A second tap sooner than
// DELETE_MIN_GAP_MS after the first is the same touch bouncing, or a resting hand brushing the
// glass, and is ignored.
const DELETE_MIN_GAP_MS = 100;
let deleteArmed = 0, deleteArmedAt = 0;
$('page-delete').addEventListener('click', async () => {
  const b = $('page-delete');
  if (deleteArmed && Date.now() - deleteArmedAt < DELETE_MIN_GAP_MS) return;
  if (!deleteArmed) {                          // first tap arms for four seconds; the second one deletes
    deleteArmedAt = Date.now();
    b.classList.add('confirm'); b.title = `delete page ${PAGE}? tap again within four seconds`; showTip(b);
    deleteArmed = setTimeout(() => { deleteArmed = 0; b.classList.remove('confirm'); b.title = DELETE_TITLE; hideTip(); }, 4000);
    return;
  }
  clearTimeout(deleteArmed); deleteArmed = 0; b.disabled = true;
  leaving = true; link.close();
  try { await fetch(`api/pages/${BOARD}/${PAGE}`, { method: 'DELETE' }); } catch (err) { console.warn('delete failed', err); }
  await afterClosed();
});
async function afterClosed() {                 // this page is gone: the first remaining page, or a fresh one
  let pages = [];
  try { pages = (await (await fetch(`api/boards/${BOARD}`)).json()).pages.map(p => p.page).filter(p => p !== PAGE); } catch (_) { /* fine */ }
  if (pages.length) { goTo(pages[0]); return; }
  try { const d = await (await fetch(`api/boards/${BOARD}/pages`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ origin: { page: PAGE } }),   // its settings come along (R-94)
  })).json(); goTo(d.page); } catch (_) { goTo('1'); }
}
loadPages();

// ---- timing events: the client's own clocks, logged for the record; the fold ignores them ----
let lastPenTiming = Date.now(), strokesSinceTiming = 0;
function sendPenTiming(force = false) {
  if (latencies.length < 10 || (!force && Date.now() - lastPenTiming < 30000)) return;
  const s = [...latencies].sort((a, b) => a - b);
  send({ type: 'timing', id: newId('tm'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), kind: 'pen',
    medianMs: Math.round(s[s.length >> 1] * 10) / 10, p90Ms: Math.round(s[Math.floor(s.length * 0.9)] * 10) / 10, maxMs: Math.round(s[s.length - 1] * 10) / 10,
    samples: s.length, strokes: strokesSinceTiming, zoom: layers.view.zoom, dpr: layers.dpr, pointerType: lastPointerType,
    penWidth: PEN_WIDTHS[penWidthName], thinning: penThinning, palms: palmsRejected });
  lastPenTiming = Date.now(); strokesSinceTiming = 0; palmsRejected = 0;
}
document.addEventListener('visibilitychange', () => { if (document.hidden) sendPenTiming(true); });

// ---- latency readout (R-21: ink within 20 ms of the pen) ----
layers.onFrame(() => {
  if (pendingLatency == null) return;
  latencies.push(performance.now() - pendingLatency);
  pendingLatency = null;
  if (latencies.length > 60) latencies.shift();
  const s = [...latencies].sort((a, b) => a - b);
  $('latency').textContent = `latency ${s[s.length >> 1].toFixed(0)} ms`;
});

// ---- status strip (R-4, R-19): kernel, machine per model, spend and cloud-call count, every 10 s ----
// The page's standing settings (server/store.SETTINGS): part of the record, shared by every tab. The Librarian's lookups
// outside are the installation's consent, below.
let pageSettings = {};
function showLookupsMode(settings) {
  pageSettings = settings || pageSettings;
  modelChoice.setSettings(pageSettings);
}
// What leaves this computer (client/consent.js, invariant 6): the installation's check-marks, in the gear's panel. What is
// off greys the buttons that would use it, each saying why (the strip's poll brings `off` every ten seconds).
const consent = new Consent($('consent-rows'), (d) => { showOff(d.off || {}); showDomains(d); if (consentShown) pollStatus(); consentShown = true; },
  $('mcp-boards'));
const showDomains = domainsList($('paper-domains'), { show: (d) => consent.show(d) });
let consentShown = false;          // after the first load, a change asks the strip again: the margin's greyed verbs follow at once
consent.load().catch(() => {});
showDevices($('door-devices')).catch(() => {});
let speechOff = null;
function showOff(off, verbsOff) {
  speechOff = off.speech || null;
  for (const b of [$('talk'), chairPanel.talk]) {
    if (!voice.available) continue;
    b.disabled = !!speechOff;
    b.title = speechOff || 'hold to talk to the Chair; release to send';
  }
  const key = JSON.stringify(verbsOff || null);
  if (verbsOff && key !== verbsOffKey) { verbsOffKey = key; setVerbsOff(verbsOff); margin.render(); }    // only when it changed
}
let verbsOffKey = 'null';
// What the agents may spend, and the hold (client/spending.js): the gear's section, and the bar under the toolbar.
const spendingPanel = new SpendingPanel({ daily: $('daily-usd'), holdOn: $('hold-on'), holdPct: $('hold-pct'), now: $('spend-now'),
  planEarly: $('plan-early'), dailyRow: $('daily-row'), markersRow: $('markers-row'), dayMarker: $('day-marker'), splitMarker: $('split-marker'), week: $('week-now'), holdOf: $('hold-of') });
spendingPanel.load().catch(() => {});
// Who each model's calls leave out, and why (client/providers.js): read when the gear opens.
const providersPanel = new Providers($('providers'), $('provider-probes'), $('provider-probes-note'));
// Which pipeline writes statements (server/pipeline.py): the installation's choice, from the next formalisation.
async function loadPipeline() {
  const sel = $('formaliser-pipeline');
  if (!sel) return;
  const d = await (await fetch('api/formaliser')).json();
  sel.replaceChildren(...d.choices.map(c => { const o = document.createElement('option'); o.value = c.value; o.textContent = c.label; return o; }));
  sel.value = d.pipeline;
  sel.onchange = async () => {
    sel.disabled = true;
    try {
      const r = await fetch('api/formaliser', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ pipeline: sel.value }) });
      if (!r.ok) throw new Error(await r.text());
      sel.value = (await r.json()).pipeline;
    } catch (err) { console.warn('formaliser choice refused', err.message); await loadPipeline().catch(() => {}); }
    finally { sel.disabled = false; }
  };
}
loadPipeline().catch(() => {});
const lessonsPanel = new LessonsPanel({ list: $('lessons-list'), feed: $('lessons-feed'), filter: $('lessons-filter') });
lessonsPanel.load().catch(() => {});
const storagePanel = new StoragePanel({ budget: $('storage-gb'), holdOn: $('storage-hold-on'), holdPct: $('storage-hold-pct'), now: $('storage-now') });
const holdBar = new HoldBar($('hold-bar'), () => { pollStatus(); spendingPanel.load().catch(() => {}); storagePanel.load().catch(() => {}); });
let heldKey = 'null';
function showHold(report, storage) {
  holdBar.show(report, storage);
  // the proxy holds for both reasons (a storage hold asks it to), so its report says whether the agents are held
  const held = (report && report.held) || (storage && storage.held) || null;
  const key = JSON.stringify(held);
  if (key !== heldKey) { heldKey = key; setOnHold(!!held); margin.render(); chairPanel.held(report && report.held ? report : { ...(report || {}), held }); }
}
// The page's models and effort (client/models.js): settings of the page; the three models on the toolbar,
// each its vendor's logo with its price (client/logos.js), the shortlist and the effort in the gear.
const modelChoice = new ModelChoice({ buttons: { model: $('pick-agents'), prover_model: $('pick-prover'), critic_model: $('pick-critic') },
  pick: $('model-pick'), pickRole: $('model-pick-role'), pickNow: $('model-pick-now'), pickList: $('model-pick-list'), familyWarn: $('family-warn'),
  shortlist: $('shortlist'), effort: $('effort'), effortValue: $('effort-value'), effortRow: $('effort-row'), effortNote: $('effort-note'),
  dialog: $('models-dialog'), slots: $('quick-slots'), cheapEdits: $('cheap-edits'),
  search: $('models-search'), status: $('models-status'), list: $('models-list'), save: $('models-save'), cancel: $('models-cancel'),
  infoOpen: $('models-info-open'), info: $('models-info') }, {
  send: (key, value) => sendTap({ type: 'setting', id: newId('st'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), key, value })
    .then(() => pollStatus()).catch((err) => console.warn('setting refused', err.message)),
  open: (pop, button) => { if (pop) togglePopover(pop, button); else for (const p of document.querySelectorAll('.popover')) p.hidden = true; },
  openGear: (pop) => togglePopover(pop, $('settings-open')),
});
modelChoice.loadCatalogue();
$('models-choose').addEventListener('click', () => modelChoice.openDialog());
const pollStatus = startStatus({ services: $('services'), servicesDot: $('services-dot'), cloud: $('cloud'), cloudDot: $('cloud-dot'),
  storage: $('storage'), storageDot: $('storage-dot'),
  detail: { services: $('detail-services'), models: $('detail-models'), money: $('detail-money'), storage: $('detail-storage') } }, 10000, (d) => {
  agentsOnCall = !!(d && d.agents_autostart); renderAgents();
  modelChoice.setChoice(d && d.choice);
  if (d && d.off) showOff(d.off, d.verbsOff || {});
  if (d) showHold(d.hold, d.storage);
  if (d && d.consent) chairPanel.setMarks(d.consent.marks);
  consent.follow(d && d.consent);       // a consent changed or asked for elsewhere (R-231)
}, `?board=${encodeURIComponent(BOARD)}&page=${encodeURIComponent(PAGE)}`);

// ---- the lasso's bar: move, duplicate, recolour or delete the ink just lassoed, which is read all the same.
// It stands beside the ink on the side away from the writing hand, and closes at the next touch of the page.
for (const t of ['pointerdown', 'pointerup', 'pointermove', 'wheel']) lassoBar.addEventListener(t, (e) => e.stopPropagation());
function selectionBox() {                // the ink's box, and the lasso's loop around it when it is a region
  const b = selection && layers.bboxOf(selection.ids.filter(id => layers.strokes.has(id)));
  const g = b && regions.get(selection.lassoId);
  if (!g) return b;
  const r = boxOf(g.polygon);
  return { x0: Math.min(b.x0, r.x0), y0: Math.min(b.y0, r.y0), x1: Math.max(b.x1, r.x1), y1: Math.max(b.y1, r.y1) };
}
function placeLassoBar() {
  if (!selection || lassoBar.hidden) return;
  const b = selectionBox();
  if (!b) { hideLassoBar(); return; }
  const [lx, ty] = layers.toScreen(b.x0, b.y0), [rx] = layers.toScreen(b.x1, b.y1);
  const w = lassoBar.offsetWidth, h = lassoBar.offsetHeight, pw = paper.clientWidth;
  let x = layout.hand === 'left' ? rx + 12 : lx - 12 - w, y = ty;       // beside the ink, away from the hand
  if (x < 4 || x + w > pw - 4) { x = Math.max(4, Math.min(lx, pw - w - 4)); y = ty - h - 10; }
  lassoBar.style.left = `${x}px`; lassoBar.style.top = `${Math.max(4, y)}px`;
}
function showLassoBar(sel) {
  selection = { ...sel, moving: false };
  lassoBar.querySelector('[data-act="move"]').classList.remove('armed');
  lassoBar.querySelector('.hint').hidden = true;
  lassoBar.hidden = false;
  placeLassoBar();
}
function hideLassoBar() { if (!lassoBar.hidden) { lassoBar.hidden = true; } selection = null; }
/** The bar's delete, or the Delete key while the bar is open: the lassoed ink erased, one undo. */
function deleteSelection() {
  if (!selection) return;
  const ids = selection.ids.filter(id => layers.strokes.has(id));
  if (ids.length) { eraseIds(ids); record({ type: 'erase', ids }); }
  hideLassoBar();
}
for (const b of lassoBar.querySelectorAll('button[data-act]')) iconify(b, b.dataset.act === 'delete' ? 'trash' : b.dataset.act);
for (const [name, hex] of Object.entries(PALETTE)) {
  const b = document.createElement('button');
  b.title = `recolour: ${name}`; b.setAttribute('aria-label', `recolour ${name}`);
  const sw = document.createElement('span'); sw.className = 'swatch'; sw.style.setProperty('--c', hex); b.append(sw);
  b.addEventListener('click', () => {
    if (!selection) return;
    const ids = selection.ids.filter(id => layers.strokes.has(id));
    const before = Object.fromEntries(ids.map(id => [id, layers.strokes.get(id).ev.colour || 'graphite']));
    if (!ids.length || ids.every(id => before[id] === name)) return;
    recolourIds(ids, name);
    record({ type: 'recolour', ids, before, colour: name });
  });
  lassoBar.querySelector('.swatches').append(b);
}
lassoBar.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-act]');
  if (!b || !selection) return;
  const ids = selection.ids.filter(id => layers.strokes.has(id));
  if (b.dataset.act === 'close') hideLassoBar();
  else if (b.dataset.act === 'delete') deleteSelection();
  else if (b.dataset.act === 'move') {
    selection.moving = !selection.moving;
    b.classList.toggle('armed', selection.moving);
    lassoBar.querySelector('.hint').hidden = !selection.moving;
  } else if (b.dataset.act === 'duplicate' && ids.length) {
    // the copy goes just below the ink; it is ink of its own (new strokes), not read until it is lassoed
    const box = selectionBox(), dy = Math.round((box.y1 - box.y0 + 24) * 10) / 10;
    const copies = [], masks = [];
    for (const id of ids) {
      const src = layers.strokes.get(id).ev;
      if (src.typeset) {               // a typeset object is copied as one, with what the eraser took from it
        const c = { type: 'typeset', id: newId('ty'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), x: src.x, y: src.y + dy,
          size: src.size, colour: src.colour, source: src.source, engine: src.engine || TYPESET_ENGINE, outline: src.outline };
        copies.push(c);
        for (const m of src.masks || []) masks.push({ type: 'mask', id: newId('mk'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), target: c.id,
          width: m.width, points: m.points.map(q => [q[0], q[1] + dy]) });
        continue;
      }
      const { seq, ts, figureId, pointerId, typed, g, line, span, ...ev } = src;     // eslint-disable-line no-unused-vars
      copies.push({ ...shiftStroke(ev, 0, dy), id: newId('s'), board: BOARD, page: PAGE, author: AUTHOR, t0: Date.now(), type: 'stroke', tool: 'pen' });
    }
    for (const c of copies) { layers.add(c.type === 'typeset' ? typesetStroke(c) : c); send(c); }
    for (const m of masks) { layers.addMask(m); send(m); }
    record({ type: 'stroke', ids: copies.map(c => c.id) });
    showLassoBar({ lassoId: newId('sel'), ids: copies.map(c => c.id) });       // the copy is what the bar now acts on
  }
});

// ---- the toolbar: icons, the ink colour, popovers, long-press titles ----
const DELETE_TITLE = $('page-delete').title;
const ICON_OF = { 'pen-settings': 'width', undo: 'undo', redo: 'redo', talk: 'voice', 'chair-open': 'chat', 
  'boards-link': 'boards', 'page-new': 'newPage', 'page-delete': 'trash', 'page-export': 'export', 'page-report': 'report', fit: 'fit', 'settings-open': 'gear',
  'papers-open': 'books', 'page-tutor': 'tutor', 'page-history': 'history', 'keymap-open': 'keys' };
for (const b of document.querySelectorAll('#tool-group button[data-tool]')) iconify(b, b.dataset.tool);
for (const [id, name] of Object.entries(ICON_OF)) iconify($(id), name);
for (const s of document.querySelectorAll('#start [data-icon]')) s.innerHTML = ICONS[s.dataset.icon] || '';
try {
  const picks = JSON.parse(localStorage.getItem(PICKS_KEY) || '[]');
  groupButtons.forEach((b, i) => { if (variantsOf(b).includes(picks[i])) showVariant(b, picks[i]); });
} catch (_) { /* the first of each */ }

// The page's keys, every one: `?`, or the toolbar's keys button; Escape or `?` again closes it.
function toggleKeymap() {
  const pop = $('keymap');
  if (!pop.hidden) { pop.hidden = true; return; }
  const table = document.createElement('table');
  for (const [group, rows] of KEYMAP) {
    const h = table.insertRow().insertCell(); h.colSpan = 2; h.innerHTML = '<h3></h3>'; h.firstChild.textContent = group;
    for (const [key, what] of rows) {
      const r = table.insertRow();
      const k = document.createElement('kbd'); k.textContent = key; r.insertCell().append(k);
      r.insertCell().textContent = what;
    }
  }
  pop.replaceChildren(table);
  for (const p of document.querySelectorAll('.popover')) p.hidden = true;
  pop.hidden = false;
}
$('keymap-open').addEventListener('click', toggleKeymap);

// The ink colour, per browser: the five colours of the palette and no others (the server refuses any other). One button
// shows it; the five are behind it.
const COLOUR_KEY = 'stevin.penColour';
let penColour = 'graphite';
let penReady = false;                      // the width and response below are read after the colour
function setColour(c) {
  if (!PALETTE[c]) c = 'graphite';
  penColour = c;
  for (const b of document.querySelectorAll('#colour-pick button')) { const on = b.dataset.colour === c; b.classList.toggle('active', on); b.setAttribute('aria-checked', on); }
  $('colour').querySelector('.swatch').style.setProperty('--c', PALETTE[c]);
  $('colour').title = `the ink's colour: ${c}`;
  $('pen-settings').style.color = PALETTE[c];
  if (penReady) drawSample();
  try { localStorage.setItem(COLOUR_KEY, c); } catch (_) { /* private mode */ }
}
for (const [name, hex] of Object.entries(PALETTE)) {
  const b = document.createElement('button');
  b.dataset.colour = name; b.title = name; b.setAttribute('role', 'radio'); b.setAttribute('aria-label', name);
  const sw = document.createElement('span'); sw.className = 'swatch'; sw.style.setProperty('--c', hex);
  b.append(sw);
  b.append(document.createTextNode(name));
  b.addEventListener('click', () => {
    setColour(name); $('colour-pick').hidden = true;
    if (tool !== 'pen' && !DRAG_KINDS.includes(tool)) setTool('pen');       // a colour is for drawing
  });
  $('colour-pick').append(b);
}
$('colour').addEventListener('click', () => togglePopover($('colour-pick'), $('colour')));
try { setColour(localStorage.getItem(COLOUR_KEY) || 'graphite'); } catch (_) { setColour('graphite'); }

// Popovers open under their button and close on a tap anywhere else.
function togglePopover(pop, button) {
  const open = pop.hidden;
  for (const p of document.querySelectorAll('.popover')) p.hidden = true;
  if (!open) return;
  pop.hidden = false;
  const r = button.getBoundingClientRect();
  pop.style.top = `${r.bottom + 6}px`;
  pop.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - pop.offsetWidth - 8))}px`;
}
document.addEventListener('pointerdown', (e) => {
  if (e.target.closest('.popover') || e.target.closest('#pen-settings') || e.target.closest('#settings-open') || e.target.closest('#papers-open') || e.target.closest('#page-report') || e.target.closest('#page-tutor') || e.target.closest('#page-history')
      || e.target.closest('#colour') || e.target.closest('#page-menu') || e.target.closest('#keymap-open') || e.target.closest('#toolbar .model-button')
      || e.target.closest('#tool-group button[data-variants], #tool-group button[data-pick]')) return;
  for (const p of document.querySelectorAll('.popover')) p.hidden = true;
}, true);
$('pen-settings').addEventListener('click', () => togglePopover($('pen-popover'), $('pen-settings')));
// The page's papers (client/papers.js): what the agents read besides the page.
papersPanel = new PapersPanel($('papers'), $('papers-open'), { board: BOARD, page: PAGE, send, consent, author: AUTHOR });
papersPanel.update(lastPapers, lastSources, lastReviews);
$('papers-open').addEventListener('click', () => { if ($('papers').hidden) { consent.load().catch(() => {}); papersPanel.render(); } togglePopover($('papers'), $('papers-open')); });
// The gear's five tabs: Services, Models, Lessons, Money, Storage; the last one opened, per browser.
const TAB_KEY = 'stevin.settingsTab';
function showTab(name) {
  const tabs = [...document.querySelectorAll('#settings .tabs [data-tab]')];
  if (!tabs.some(t => t.dataset.tab === name)) name = 'services';
  for (const t of tabs) { const on = t.dataset.tab === name; t.classList.toggle('active', on); t.setAttribute('aria-selected', on); }
  for (const sec of document.querySelectorAll('#settings section[data-tab]')) sec.hidden = sec.dataset.tab !== name;
  try { localStorage.setItem(TAB_KEY, name); } catch (_) { /* private mode */ }
}
for (const t of document.querySelectorAll('#settings .tabs [data-tab]')) t.addEventListener('click', () => showTab(t.dataset.tab));
try { showTab(localStorage.getItem(TAB_KEY) || 'services'); } catch (_) { showTab('services'); }
/** The gear at one check-mark of Services, from a notice in the Chair's conversation (R-107). */
function openConsent(component) {
  if ($('settings').hidden) openSettings('services');
  else showTab('services');
  consent.point(component).catch(() => {});
}
function openSettings(tab) {
  if (tab) showTab(tab);
  pollStatus(); consent.load().catch(() => {}); spendingPanel.load().catch(() => {}); storagePanel.load().catch(() => {}); providersPanel.load().catch(() => {});
  togglePopover($('settings'), $('settings-open'));
}
$('settings-open').addEventListener('click', () => openSettings());

// The writing hand: the margin goes on the other side (client/layout.js). A button of its own on the
// toolbar; its icon shows the margin where it is.
function setHand(hand) {
  layout.setHand(hand);
  placePaper();
  $('handedness').value = layout.hand;
  iconify($('hand-toggle'), layout.hand === 'left' ? 'handLeft' : 'handRight');
  $('hand-toggle').title = layout.hand === 'left' ? 'writing hand: left, the margin on the right; tap for right' : 'writing hand: right, the margin on the left; tap for left';
  $('hand-toggle').setAttribute('aria-label', $('hand-toggle').title);
  placeChair();
}
$('handedness').value = layout.hand;
iconify($('hand-toggle'), layout.hand === 'left' ? 'handLeft' : 'handRight');
$('hand-toggle').title = layout.hand === 'left' ? 'writing hand: left, the margin on the right; tap for right' : 'writing hand: right, the margin on the left; tap for left';
$('hand-toggle').addEventListener('click', () => setHand(layout.hand === 'left' ? 'right' : 'left'));
$('handedness').addEventListener('change', (e) => setHand(e.target.value));

// A long press on a toolbar button shows its title: the tablet has no hover.
const tip = document.createElement('div'); tip.id = 'tip'; tip.hidden = true; document.body.append(tip);
function showTip(b) {
  tip.textContent = b.title.split('\n')[0]; tip.hidden = false;
  const r = b.getBoundingClientRect();
  tip.style.top = `${r.bottom + 6}px`; tip.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - tip.offsetWidth - 8))}px`;
}
function hideTip() { tip.hidden = true; }
let tipTimer = 0;
$('toolbar').addEventListener('pointerdown', (e) => {
  const b = e.target.closest('button, a.button, label');
  if (!b || !b.title || e.pointerType === 'mouse') return;
  clearTimeout(tipTimer); tipTimer = setTimeout(() => showTip(b), 550);
});
for (const t of ['pointerup', 'pointercancel', 'pointerleave']) $('toolbar').addEventListener(t, () => { clearTimeout(tipTimer); setTimeout(hideTip, 1200); });

// ---- start ----
document.title = `Stevin · ${BOARD}.board · page ${PAGE}${COMMIT ? ' · a commit' : BRANCH !== 'main' ? ` · ${BRANCH}` : ''}`;
$('board-name').textContent = `${BOARD} · page ${PAGE}`;
try { fit(); } catch (err) { console.error('fit failed', err); }
try { const v = JSON.parse(localStorage.getItem(VIEW_KEY)); if (v && v.zoom) applyView(v); } catch (_) { /* default view */ }

// ---- pen width, per browser (a view setting, not a tool: R-3 keeps four) ----
// and its response to pressure: both go into every new stroke (`size`, `thinning`), so a choice changes
// the strokes drawn after it and none before; the popover draws a sample stroke with the choice.
const PEN_WIDTH_KEY = 'stevin.penWidth', PEN_THINNING_KEY = 'stevin.penThinning', SHAPES_KEY = 'stevin.shapes', SCRATCH_KEY = 'stevin.scratch';
const scratchCfg = { on: true };
function setScratch(on) {
  scratchCfg.on = !!on; $('scratch-on').checked = scratchCfg.on;
  try { localStorage.setItem(SCRATCH_KEY, scratchCfg.on ? '1' : '0'); } catch (_) { /* private mode */ }
}
$('scratch-on').addEventListener('change', (e) => setScratch(e.target.checked));
try { setScratch(localStorage.getItem(SCRATCH_KEY) !== '0'); } catch (_) { setScratch(true); }
// straighten on hold, and join ends to nearby shapes within joinPx screen px: per browser
const shapeCfg = { on: true, join: true, joinPx: 12 };
function setShapes(cfg) {
  Object.assign(shapeCfg, cfg);
  shapeCfg.joinPx = Math.min(40, Math.max(4, Math.round(Number(shapeCfg.joinPx) || 12)));
  $('shape-on').checked = shapeCfg.on; $('shape-join').checked = shapeCfg.join; $('shape-join-px').value = String(shapeCfg.joinPx);
  $('shape-join-px').disabled = !shapeCfg.on || !shapeCfg.join; $('shape-join').disabled = !shapeCfg.on;
  $('shape-join-px-value').textContent = `${shapeCfg.joinPx} px`;
  try { localStorage.setItem(SHAPES_KEY, JSON.stringify(shapeCfg)); } catch (_) { /* private mode */ }
}
$('shape-on').addEventListener('change', (e) => setShapes({ on: e.target.checked }));
$('shape-join').addEventListener('change', (e) => setShapes({ join: e.target.checked }));
$('shape-join-px').addEventListener('input', (e) => setShapes({ joinPx: e.target.value }));
try { setShapes(JSON.parse(localStorage.getItem(SHAPES_KEY) || '{}')); } catch (_) { setShapes({}); }
let penWidthName = 'normal', penThinning = PEN_THINNING;
function drawSample() {
  const c = $('pen-sample'); if (!c || !penReady) return;
  const ctx = c.getContext('2d'); ctx.clearRect(0, 0, c.width, c.height);
  const pts = []; for (let i = 0; i <= 60; i++) { const t = i / 60; pts.push([12 + (c.width - 24) * t, c.height / 2, 0.05 + 0.95 * Math.sin(Math.PI * t), 0, 0, i * 8]); }
  ctx.fillStyle = PALETTE[penColour] || PALETTE.graphite;
  ctx.fill(outlinePath(pts, true, { size: PEN_WIDTHS[penWidthName], thinning: penThinning }));
}
function setPenWidth(name) {
  if (!PEN_WIDTHS[name]) name = 'normal';
  penWidthName = name;
  for (const b of document.querySelectorAll('#pen-widths button')) b.classList.toggle('active', b.dataset.width === name);
  try { localStorage.setItem(PEN_WIDTH_KEY, name); } catch (_) { /* private mode */ }
  drawSample();
}
function setPenThinning(t) {
  t = Math.round(Math.min(0.9, Math.max(0, Number(t))) * 10) / 10;
  if (!Number.isFinite(t)) t = PEN_THINNING;
  penThinning = t;
  $('pen-thinning').value = String(t);
  try { localStorage.setItem(PEN_THINNING_KEY, String(t)); } catch (_) { /* private mode */ }
  drawSample();
}
// the size of typed text, per browser like the pen's width
const TEXT_SIZE_KEY = 'stevin.textSize';
let textSizeName = 'normal';
function setTextSize(name) {
  if (!TEXT_SIZES[name]) name = 'normal';
  textSizeName = name;
  for (const b of document.querySelectorAll('#text-sizes button')) b.classList.toggle('active', b.dataset.size === name);
  try { localStorage.setItem(TEXT_SIZE_KEY, name); } catch (_) { /* private mode */ }
}
for (const [name, px] of Object.entries(TEXT_SIZES)) {
  const b = document.createElement('button');
  b.dataset.size = name; b.title = `${name}: capitals ${px} px high`; b.textContent = name;
  b.style.fontSize = `${Math.round(px * 0.55)}px`;
  b.addEventListener('click', () => setTextSize(name));
  $('text-sizes').append(b);
}
try { setTextSize(localStorage.getItem(TEXT_SIZE_KEY) || 'normal'); } catch (_) { setTextSize('normal'); }
for (const [name, px] of Object.entries(PEN_WIDTHS)) {
  const b = document.createElement('button');
  b.dataset.width = name; b.title = `${name}: ${px} px`;
  const sample = document.createElement('span'); sample.className = 'sample'; sample.style.height = `${px}px`;
  b.append(sample, document.createTextNode(name));
  b.addEventListener('click', () => setPenWidth(name));
  $('pen-widths').append(b);
}
$('pen-thinning').addEventListener('input', (e) => setPenThinning(e.target.value));
try { setPenWidth(localStorage.getItem(PEN_WIDTH_KEY) || 'normal'); } catch (_) { setPenWidth('normal'); }
try { const t = localStorage.getItem(PEN_THINNING_KEY); setPenThinning(t === null ? PEN_THINNING : t); } catch (_) { setPenThinning(PEN_THINNING); }
penReady = true; drawSample();
loadPage().then(() => {
  if (params.get('fit') === '1') fitInk();
  // ?open=settings|pen|models|agents|prover|critic|log and ?hand=left|right: the panels and the other hand, for ./stevinctl shot
  if (params.get('hand')) setHand(params.get('hand'));
  if (params.get('open') === 'chair') chairPanel.setOpen(true);
  if (params.get('open') === 'settings') openSettings(params.get('tab'));
  if (params.get('open') === 'papers') { papersPanel.render(); togglePopover($('papers'), $('papers-open')); }
  if (params.get('open') === 'pen') togglePopover($('pen-popover'), $('pen-settings'));
  if (params.get('open') === 'models') modelChoice.openDialog();
  const ROLE_OF = { agents: 'model', prover: 'prover_model', critic: 'critic_model' };    // a model button's list
  if (ROLE_OF[params.get('open')]) modelChoice.togglePick(ROLE_OF[params.get('open')]);
  if (params.get('open') === 'log') { const f = [...document.querySelectorAll('#claims li.failed')].pop(); if (f) f.click(); }   // the newest row with the warning sign
  const sel = params.get('select');           // ?select=<ref, short or id>: open that row's detail (for ./stevinctl shot)
  if (sel) { const c = margin.claims.find(k => k.ref === sel || k.short === sel || k.id === sel); if (c) margin.select(c.id); }
  link.connect();
  if (BRANCH !== 'main') sendAfterBranch();
}).catch((err) => { console.error('page load failed', err); link.connect(); });
if (!navigator.webdriver) announce();       // what changed since the notice was last dismissed (R-143); not in ./stevinctl shot or a probe
if (!navigator.webdriver) announceRelease();   // a release after this installation's (R-268)
window.stevin = { reportButton, exportButton, tutorButton, layers, link, margin, regions, layout, pollStatus, undo, redo, undoStack, redoStack, revealRow, openRegion, papersPanel, consent,
  get touchIgnored() { return touchIgnored; }, get palmsRejected() { return palmsRejected; }, setPenWidth, setPenThinning, setColour,
  get penColour() { return penColour; }, get tool() { return tool; }, get selection() { return selection; },
  textBox, typedAt, chairPanel, formulaCopy, get placing() { return placing; }, voice, showHold, historyPanel, review, pendingBar, spendingPanel,
  modelChoice, get pageSettings() { return pageSettings; } };   // for the console during checks, and for the page's drivers
// ?drive=<name>: client/probe/drive-<name>.js runs against this page with real input events (tests/test_page_browser.py)
const DRIVE = params.get('drive');
if (DRIVE && /^[a-z0-9-]+$/.test(DRIVE)) import(`./probe/drive-${DRIVE}.js`).then((m) => m.default(window.stevin));
// ?capture=1: what only this browser knows goes to the page's capture file (client/capture.js, a page's film)
if (params.get('capture') === '1') import('./capture.js').then((m) => m.startCapture(link));
