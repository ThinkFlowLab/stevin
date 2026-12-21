// Stroke model and the two ink layers (R-1, R-2).
// A stroke is stored exactly as it is sent: points are [x, y, pressure, tiltX, tiltY, dt]
// in page space (CSS px, independent of devicePixelRatio and scroll).

import { getStroke } from './vendor/perfect-freehand.mjs';
import { shiftStroke } from './shapes.js';
import { outlinePath2D } from './typeset.js';

export const INK_COLOUR = '#2b2e33';
// The palette of a stroke's `colour` (server/figures.PALETTE, sandbox/stevindraw PALETTE): the mathematician's pen is
// graphite by default and may take any of the five (the toolbar's colours); an agent's plot or diagram
// uses them too. An unknown name is graphite.
export const PALETTE = { graphite: INK_COLOUR, blue: '#1f5fa8', red: '#b3261e', green: '#2e7d32', orange: '#c96a00' };
export function colourOf(ev) { return PALETTE[ev && ev.colour] || INK_COLOUR; }
export const MAX_POINTS = 4000;

// The pen's width and its response to pressure are the stroke's own: a stroke carries the `size` (page px)
// and `thinning` (0: pressure changes nothing; 0.9: a light touch is a hairline) it was drawn with, so a new choice in
// the toolbar changes the strokes drawn after it and none before. A stroke without them is drawn as "normal" is,
// size 6 and thinning 0.6. The record keeps the raw pressure; the recogniser renders ink with its own constants (recog/render.py), so the look
// changes what is seen, never what is read.
export const PEN_WIDTHS = { fine: 3, medium: 4.5, normal: 6, bold: 8 };
export const PEN_THINNING = 0.6;                   // the default response to pressure
const OUTLINE = { size: PEN_WIDTHS.normal, thinning: PEN_THINNING, smoothing: 0.5, streamline: 0.4, simulatePressure: false };
const PEN_OUTLINES = new Map();          // "size/thinning" -> outline options, shared by the strokes drawn alike
function penOutline(size, thinning, shape) {
  const sz = size > 0 ? size : OUTLINE.size, th = thinning >= 0 ? thinning : OUTLINE.thinning;
  const key = `${sz}/${th}/${shape ? 1 : 0}`;
  // a shape's points are exact (client/shapes.js): no streamline, which would round its corners and shorten its ends
  if (!PEN_OUTLINES.has(key)) PEN_OUTLINES.set(key, { ...OUTLINE, size: sz, thinning: th, ...(shape ? { streamline: 0 } : {}) });
  return PEN_OUTLINES.get(key);
}
// A figure's stroke (`width: "fine"`): one short piece of a line an agent drew, cut so that the eraser takes only what
// it touches (server/figures.py). Even width and no streamline, so that the pieces meet end to end without a gap. Its
// `weight` (1 when absent) makes a line thicker or thinner, as pressure does the pen's; every piece of one
// line has the same weight.
export const FIGURE_SIZE = 2.2;         // page px of a figure's ordinary line (recog/render.FIGURE_SIZE)
const FIGURE_OUTLINE = { size: FIGURE_SIZE, thinning: 0, smoothing: 0.5, streamline: 0, simulatePressure: false };
const FIGURE_OUTLINES = new Map();       // weight -> outline options, so that a figure's thousands of strokes share a few
function figureOutline(weight) {
  const w = weight || 1;
  if (!FIGURE_OUTLINES.has(w)) FIGURE_OUTLINES.set(w, { ...FIGURE_OUTLINE, size: FIGURE_SIZE * w });
  return FIGURE_OUTLINES.get(w);
}
const optsOf = (ev) => (ev && ev.width === 'fine' ? figureOutline(ev.weight) : penOutline(ev && ev.size, ev && ev.thinning, !!(ev && ev.shape)));
const SETTLE_MS = 150;                  // a pan still this long gets the exact redraw (InkLayers._syncView)

/** The strokes of a placed `figure` event, as the server's fold makes them (server/figures.stroke_events). */
export function figureStrokes(fig) {
  return (fig.strokes || []).map((st, i) => ({
    type: 'stroke', id: `${fig.id}.${i}`, author: fig.author, tool: 'pen', figureId: fig.id, colour: st.colour, width: 'fine',
    ...(st.weight ? { weight: st.weight } : {}),
    points: st.points.map(q => [q[0], q[1], 0.5, 0, 0, 0]),
  }));
}

/** The strokes of a laid-out `text` event, as the server's fold makes them (server/typed.stroke_events): typed ink, each
 *  stroke one stroke of one glyph, tagged with the glyph `g`, its `line` and its `span` in the source. */
export function textStrokes(ev) {
  return (ev.strokes || []).map((st, i) => ({
    type: 'stroke', id: `${ev.id}.${i}`, author: ev.author, tool: 'pen', typed: ev.id, colour: ev.colour || 'graphite', width: 'fine',
    weight: ev.weight || 1, g: st.g, line: st.line, span: st.span,
    points: st.points.map(q => [q[0], q[1], 0.5, 0, 0, 0]),
  }));
}

export { newId } from './ids.js';

/** Outline of a stroke as a closed Path2D, from perfect-freehand's polygon; `ev` picks a figure's even width. */
export function outlinePath(points, last, ev) {
  const outline = getStroke(points.map(p => [p[0], p[1], p[2]]), { ...optsOf(ev), last });
  const path = new Path2D();
  if (outline.length < 2) return path;
  path.moveTo(outline[0][0], outline[0][1]);
  for (let i = 1; i < outline.length; i++) {
    const a = outline[i], b = outline[(i + 1) % outline.length];
    path.quadraticCurveTo(a[0], a[1], (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
  }
  path.closePath();
  return path;
}

let hitCtx = null;
function hitContext() {            // a context of its own, its transform the identity: paths are tested in page px
  if (!hitCtx) hitCtx = document.createElement('canvas').getContext('2d');
  return hitCtx;
}

/** A typeset object's record: its outline as one path, the eraser's masks as the outlines of even strokes of their
 *  width (client/typeset.js, server/typeset.py). */
function typesetRec(ev) {
  const masks = (ev.masks || []).map(m => outlinePath(m.points.map(q => [q[0], q[1], 0.5]), true, { width: 'fine', weight: m.width / FIGURE_SIZE }));
  return { ev, path: outlinePath2D(ev), masks, bbox: bbox(ev.points, 1) };
}

/** A typeset object moved: its place and its masks with it. */
function shiftTypeset(ev, dx, dy) {
  return { ...shiftStroke(ev, dx, dy), x: ev.x + dx, y: ev.y + dy,
    masks: (ev.masks || []).map(m => ({ ...m, points: m.points.map(q => [q[0] + dx, q[1] + dy]) })) };
}

/** Fill a stroke's record: a typeset object with masks is drawn on a canvas of its own at the device's resolution, the
 *  masks taken out of it there, so that they take only the object and the ink under or over it stays. */
function paint(ctx, rec) {
  if (!rec.masks || !rec.masks.length) { ctx.fill(rec.path); return; }
  const m = ctx.getTransform(), b = rec.bbox;
  const xs = [b.x0 * m.a + m.e, b.x1 * m.a + m.e], ys = [b.y0 * m.d + m.f, b.y1 * m.d + m.f];
  const dx0 = Math.floor(Math.min(...xs)), dy0 = Math.floor(Math.min(...ys));
  const w = Math.ceil(Math.max(...xs)) - dx0 + 1, h = Math.ceil(Math.max(...ys)) - dy0 + 1;
  if (w <= 0 || h <= 0 || w * h > 4e7) { ctx.fill(rec.path); return; }
  const off = document.createElement('canvas');
  off.width = w; off.height = h;
  const oc = off.getContext('2d');
  oc.setTransform(m.a, m.b, m.c, m.d, m.e - dx0, m.f - dy0);
  oc.fillStyle = ctx.fillStyle;
  oc.fill(rec.path);
  oc.globalCompositeOperation = 'destination-out';
  for (const p of rec.masks) oc.fill(p);
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(off, dx0, dy0);
  ctx.restore();
}

function bbox(points, pad) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of points) {
    if (p[0] < x0) x0 = p[0]; if (p[0] > x1) x1 = p[0];
    if (p[1] < y0) y0 = p[1]; if (p[1] > y1) y1 = p[1];
  }
  return { x0: x0 - pad, y0: y0 - pad, x1: x1 + pad, y1: y1 + pad };
}

function segDist2(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const l2 = dx * dx + dy * dy;
  let t = l2 ? ((px - ax) * dx + (py - ay) * dy) / l2 : 0;
  t = t < 0 ? 0 : t > 1 ? 1 : t;
  const qx = ax + t * dx - px, qy = ay + t * dy - py;
  return qx * qx + qy * qy;
}

function fitCanvas(canvas, w, h, dpr) {
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return ctx;
}

/**
 * Committed layer (canvas #ink) plus live layer (canvas #live).
 * Committed strokes cache their Path2D and bbox; the committed canvas is redrawn only
 * when the stroke set changes. The live layer is redrawn at most once per frame.
 */
export class InkLayers {
  constructor(inkCanvas, liveCanvas) {
    this.inkCanvas = inkCanvas;
    this.liveCanvas = liveCanvas;
    this.strokes = new Map();   // id -> { ev, path, bbox }; a typeset object's also its masks' paths
    this.maskOwner = new Map(); // a mask's id -> the typeset object it was drawn over
    this.width = 0; this.height = 0; this.dpr = 1;   // viewport size in CSS px
    this.view = { zoom: 1, x: 0, y: 0 };             // page-space point at the viewport's top-left, and the zoom
    this.live = null;           // { ev, dirty }
    this.overlay = null;        // optional function(ctx, zoom) drawn on the live layer (the lasso loop)
    this.underlay = null;       // optional { paint(ctx, zoom), animating() }: the lassoed regions, under the live stroke
    this.offset = null;         // { ids: Set, dx, dy }: strokes being dragged, drawn moved on the live layer
    this.highlight = new Set();  // stroke ids lit on the live layer: a claim's ink, from the margin (R-9)
    this._raf = 0;
    this._onFrame = null;
    this.drawn = null;          // { x, y, zoom }: the view the committed canvas shows, which a pan's copy keeps within a device pixel
    this._viewDirty = false;    // the view changed since the committed canvas was drawn: brought up to date once per frame
    this._settle = 0;           // the exact redraw once a pan has been still for SETTLE_MS
  }

  /** Size the two canvases to the viewport (CSS px); the page itself is unbounded and seen through the view. */
  fit(width, height) {
    this.width = width; this.height = height;
    this.dpr = window.devicePixelRatio || 1;
    this.ink = fitCanvas(this.inkCanvas, width, height, this.dpr);
    this.liveCtx = fitCanvas(this.liveCanvas, width, height, this.dpr);
    this.redrawAll();
    this.requestFrame();
  }

  /** A new view, drawn at the next frame: many wheel or pointer events in one frame cost one drawing (_syncView). */
  setView(view) {
    this.view = { ...this.view, ...view };
    this._viewDirty = true;
    this.requestFrame();
  }

  /** Page space -> device pixels for a context, then paths in page space draw at the right place and size. */
  _applyView(ctx, v = this.view) {
    const k = this.dpr * v.zoom;
    ctx.setTransform(k, 0, 0, k, -v.x * k, -v.y * k);
  }

  /** The committed canvas brought to the view. A pan at the same zoom copies what is drawn by whole device pixels and
   *  draws only the strips it uncovers, so a pan zoomed out does not fill every stroke on the page at every event;
   *  the exact redraw follows once the view is still. A zoom draws everything. */
  _syncView() {
    if (!this._viewDirty || !this.ink) return;
    this._viewDirty = false;
    const d = this.drawn, v = this.view, c = this.inkCanvas;
    if (!d || d.zoom !== v.zoom) { this.redrawAll(); return; }
    const k = this.dpr * v.zoom;
    const sx = Math.round((d.x - v.x) * k), sy = Math.round((d.y - v.y) * k);   // device px the drawn ink moves
    if (!sx && !sy) { this._settleSoon(); return; }
    if (Math.abs(sx) >= c.width || Math.abs(sy) >= c.height) { this.redrawAll(); return; }
    const o = { x: d.x - sx / k, y: d.y - sy / k, zoom: v.zoom };              // within a device pixel of the view
    if (!this._copy) this._copy = document.createElement('canvas');
    const cp = this._copy;
    if (cp.width !== c.width || cp.height !== c.height) { cp.width = c.width; cp.height = c.height; }
    const cc = cp.getContext('2d');
    cc.setTransform(1, 0, 0, 1, 0, 0); cc.clearRect(0, 0, cp.width, cp.height); cc.drawImage(c, 0, 0);
    this._clear(this.ink);
    this.ink.drawImage(cp, sx, sy);
    // The uncovered strips, in device px, then the strokes that meet them drawn clipped to them.
    const strips = [];
    if (sx > 0) strips.push([0, 0, sx, c.height]); else if (sx < 0) strips.push([c.width + sx, 0, -sx, c.height]);
    if (sy > 0) strips.push([0, 0, c.width, sy]); else if (sy < 0) strips.push([0, c.height + sy, c.width, -sy]);
    this.ink.save();
    this.ink.beginPath();
    for (const [x, y, w, h] of strips) this.ink.rect(x, y, w, h);
    this.ink.clip();
    this._applyView(this.ink, o);
    for (const [x, y, w, h] of strips) this._fillIn(o.x + x / k, o.y + y / k, o.x + (x + w) / k, o.y + (y + h) / k);
    this.ink.restore();
    this.drawn = o;
    this._settleSoon();
  }

  _settleSoon() {
    clearTimeout(this._settle);
    this._settle = setTimeout(() => {
      const d = this.drawn, v = this.view;
      if (d && (d.x !== v.x || d.y !== v.y || d.zoom !== v.zoom) && !this._viewDirty) this.redrawAll();
    }, SETTLE_MS);
  }

  /** Fill the strokes whose box meets a page-space box, the transform already set. */
  _fillIn(x0, y0, x1, y1) {
    for (const rec of this.strokes.values()) {
      const b = rec.bbox;
      if (b.x1 < x0 || b.x0 > x1 || b.y1 < y0 || b.y0 > y1) continue;
      if (this.offset && this.offset.ids.has(rec.ev.id)) continue;     // drawn moved on the live layer
      this.ink.fillStyle = colourOf(rec.ev);
      paint(this.ink, rec);
    }
  }

  _clear(ctx) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  }

  toScreen(x, y) { return [(x - this.view.x) * this.view.zoom, (y - this.view.y) * this.view.zoom]; }
  toPage(sx, sy) { return [sx / this.view.zoom + this.view.x, sy / this.view.zoom + this.view.y]; }

  /** Startup check for a scaling bug: CSS size and layout size must agree. */
  checkScaling() {
    const r = this.inkCanvas.getBoundingClientRect();
    const ok = Math.abs(r.width - this.width) < 1 && Math.abs(r.height - this.height) < 1;
    if (!ok) console.warn('canvas layout size differs from CSS size', r.width, r.height, this.width, this.height);
    return ok;
  }

  // ---- committed strokes ----
  add(ev, draw = true) {
    if (ev.type === 'mask') return this.addMask(ev);
    const rec = ev.typeset ? typesetRec(ev) : { ev, path: outlinePath(ev.points, true, ev), bbox: bbox(ev.points, optsOf(ev).size) };
    this.strokes.set(ev.id, rec);
    for (const m of ev.masks || []) this.maskOwner.set(m.id, ev.id);
    if (draw && this.ink) { this._applyView(this.ink, this.drawn || this.view); this.ink.fillStyle = colourOf(ev); paint(this.ink, rec); }
    return rec;
  }

  /** A stroke of the eraser over a typeset object ({id, target, points, width}): added, or its points replaced while
   *  the eraser still moves. */
  addMask(m) {
    const rec = this.strokes.get(m.target);
    if (!rec || !rec.ev.typeset) return null;
    const mask = { id: m.id, points: m.points, width: m.width };
    const masks = rec.ev.masks.some(x => x.id === m.id) ? rec.ev.masks.map(x => (x.id === m.id ? mask : x)) : [...rec.ev.masks, mask];
    const out = typesetRec({ ...rec.ev, masks });
    this.strokes.set(m.target, out);
    this.maskOwner.set(m.id, m.target);
    this.redrawAll();
    return out;
  }

  /** Whether a stroke of the eraser takes any of its object: a point along it, or on its edge, in the outline's fill
   *  (server/typeset.mask_meets is the same rule). */
  maskTakes(m) {
    const rec = this.strokes.get(m.target);
    if (!rec || !rec.ev.typeset) return false;
    const ctx = hitContext(), r = m.width / 2, pts = m.points, along = [...pts];
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i], n = Math.max(1, Math.floor(Math.hypot(x1 - x0, y1 - y0) / Math.max(r, 0.5)));
      for (let k = 1; k < n; k++) along.push([x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n]);
    }
    const ring = [[0, 0], ...[0, 1, 2, 3, 4, 5, 6, 7].map(a => [Math.cos(a * Math.PI / 4) * r, Math.sin(a * Math.PI / 4) * r])];
    return along.some(([x, y]) => ring.some(([dx, dy]) => ctx.isPointInPath(rec.path, x + dx, y + dy, 'evenodd')));
  }

  /** A mask as an event, to bring it back after it is taken away (undo); null for any other id. */
  maskOf(id) {
    const tid = this.maskOwner.get(id), rec = tid && this.strokes.get(tid);
    const m = rec && rec.ev.masks.find(x => x.id === id);
    return m ? { type: 'mask', ...m, target: tid } : null;
  }

  remove(ids) {
    let changed = false;
    for (const id of ids) {
      const tid = this.maskOwner.get(id), rec = tid && this.strokes.get(tid);
      if (rec) {                                   // a mask: taken off its object, which is drawn whole again there
        this.strokes.set(tid, typesetRec({ ...rec.ev, masks: rec.ev.masks.filter(x => x.id !== id) }));
        this.maskOwner.delete(id);
        changed = true;
      } else changed = this.strokes.delete(id) || changed;
    }
    if (changed) this.redrawAll();
    return changed;
  }

  /** The typeset objects whose box is within `radius` of (x, y): what the eraser masks there. */
  typesetAt(x, y, radius) {
    const out = [];
    for (const rec of this.strokes.values()) {
      const b = rec.bbox;
      if (rec.ev.typeset && x >= b.x0 - radius && x <= b.x1 + radius && y >= b.y0 - radius && y <= b.y1 + radius) out.push(rec.ev.id);
    }
    return out;
  }

  redrawAll() {
    if (!this.ink) return;
    this._viewDirty = false;
    this._clear(this.ink);
    this._applyView(this.ink);
    // Only strokes whose box meets the viewport are drawn; the rest cost nothing at high zoom.
    const [vx0, vy0] = [this.view.x, this.view.y];
    this._fillIn(vx0, vy0, vx0 + this.width / this.view.zoom, vy0 + this.height / this.view.zoom);
    this.drawn = { ...this.view };
  }

  /** Draw these strokes moved by (dx, dy) while they are dragged; null ends it. */
  setOffset(ids, dx = 0, dy = 0) {
    const had = !!this.offset;
    this.offset = ids ? { ids: new Set(ids), dx, dy } : null;
    if (!had || !ids) this.redrawAll();
    this.requestFrame();
  }

  /** Move strokes for good (a `move` event): new points, outline and box. */
  moveStrokes(ids, dx, dy) {
    for (const id of ids) {
      const rec = this.strokes.get(id);
      if (!rec) continue;
      if (rec.ev.typeset) { this.strokes.set(id, typesetRec(shiftTypeset(rec.ev, dx, dy))); continue; }
      const ev = shiftStroke(rec.ev, dx, dy);
      this.strokes.set(id, { ev, path: outlinePath(ev.points, true, ev), bbox: bbox(ev.points, optsOf(ev).size) });
    }
    this.redrawAll();
    this.requestFrame();
  }

  /** Lassoed ink in another colour (a `recolour` event): the outlines stay, the fill changes. */
  recolour(ids, colour) {
    for (const id of ids) { const rec = this.strokes.get(id); if (rec) this.strokes.set(id, { ...rec, ev: { ...rec.ev, colour } }); }
    this.redrawAll();
    this.requestFrame();
  }

  /** Ids of strokes within `radius` of (x, y), whole-stroke eraser semantics. */
  hitTest(x, y, radius) {
    const hits = [];
    for (const rec of this.strokes.values()) {
      if (rec.ev.typeset) continue;                // the eraser masks a typeset object (typesetAt), never takes it whole
      const r = radius + optsOf(rec.ev).size / 2, r2 = r * r;
      const b = rec.bbox;
      if (x < b.x0 - radius || x > b.x1 + radius || y < b.y0 - radius || y > b.y1 + radius) continue;
      const pts = rec.ev.points;
      if (pts.length === 1) {
        const dx = pts[0][0] - x, dy = pts[0][1] - y;
        if (dx * dx + dy * dy <= r2) hits.push(rec.ev.id);
        continue;
      }
      for (let i = 1; i < pts.length; i++) {
        if (segDist2(x, y, pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]) <= r2) { hits.push(rec.ev.id); break; }
      }
    }
    return hits;
  }

  // ---- live stroke ----
  beginLive(ev) { this.live = { ev, dirty: true }; this.requestFrame(); }

  /** The live stroke dropped without a trace: a scratch-out is not kept (client/scratch.js). */
  cancelLive() { this.live = null; this.requestFrame(); }

  /** The live stroke's points replaced, as a snapped shape replaces what was drawn (client/shapes.js). */
  setLivePoints(points) {
    if (!this.live) return;
    this.live.ev.points = points;
    this.live.dirty = true;
    this.requestFrame();
  }

  pushLive(point) {
    if (!this.live) return false;
    this.live.ev.points.push(point);
    this.live.dirty = true;
    this.requestFrame();
    return this.live.ev.points.length >= MAX_POINTS;
  }

  /** Finish the live stroke: commit to the ink layer and return its event, or null if empty. */
  endLive() {
    const live = this.live;
    this.live = null;
    this.requestFrame();
    if (!live || live.ev.points.length === 0) return null;
    this.add(live.ev);
    return live.ev;
  }

  setOverlay(fn) { this.overlay = fn; this.requestFrame(); }

  setHighlight(ids) { this.highlight = new Set(ids || []); this.requestFrame(); }

  /** Union bbox of the given strokes in page space, or null when none is on the page. */
  bboxOf(ids) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const id of ids) {
      const rec = this.strokes.get(id);
      if (!rec) continue;
      const b = rec.bbox;
      x0 = Math.min(x0, b.x0); y0 = Math.min(y0, b.y0); x1 = Math.max(x1, b.x1); y1 = Math.max(y1, b.y1);
    }
    return isFinite(x0) ? { x0, y0, x1, y1 } : null;
  }

  onFrame(fn) { this._onFrame = fn; }

  requestFrame() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => { this._raf = 0; this.drawLive(); });
  }

  drawLive() {
    const ctx = this.liveCtx;
    if (!ctx) return;
    this._syncView();
    this._clear(ctx);
    this._applyView(ctx);
    if (this.underlay) this.underlay.paint(ctx, this.view.zoom);
    if (this.offset) {
      ctx.save();
      ctx.translate(this.offset.dx, this.offset.dy);
      for (const id of this.offset.ids) { const rec = this.strokes.get(id); if (rec) { ctx.fillStyle = colourOf(rec.ev); paint(ctx, rec); } }
      ctx.restore();
    }
    if (this.live && this.live.ev.points.length) {
      ctx.fillStyle = colourOf(this.live.ev);
      ctx.fill(outlinePath(this.live.ev.points, false, this.live.ev));
      this.live.dirty = false;
    }
    if (this.highlight.size) {                     // lit ink: a tint over the strokes and a dashed box around them
      ctx.fillStyle = 'rgba(27, 94, 156, 0.35)';
      for (const id of this.highlight) { const rec = this.strokes.get(id); if (rec) ctx.fill(rec.path); }
      const b = this.bboxOf(this.highlight);
      if (b) {
        const z = this.view.zoom;
        ctx.strokeStyle = 'rgba(27, 94, 156, 0.8)'; ctx.lineWidth = 1 / z; ctx.setLineDash([4 / z, 3 / z]);
        ctx.strokeRect(b.x0 - 4, b.y0 - 4, b.x1 - b.x0 + 8, b.y1 - b.y0 + 8);
        ctx.setLineDash([]);
      }
    }
    if (this.overlay) this.overlay(ctx, this.view.zoom);
    if (this._onFrame) this._onFrame();
    if (this.underlay && this.underlay.animating()) this.requestFrame();   // patterns drift only while shown
  }
}
