// Lassoed regions: every lasso around ink is remembered as a region with a lifetime the
// server's fold computes — recognising, conjecturing, done, stale — and each claim in the margin stands on one.
// In lasso mode every region is shaded by its state; in pen or eraser mode none is, except the region of the
// claim tapped in the margin. Nothing here decides a state: the fold does, and this only draws it.

import { pointInPolygon } from './lasso.js';

const SPACING = 9;          // screen px between the pattern's lines
const DRIFT = 6;            // screen px per second: "slowly moving"
const LINE = 'rgba(95, 99, 104, 0.55)';
const WASH = 'rgba(95, 99, 104, 0.06)';
const DONE = 'rgba(120, 120, 120, 0.20)';
const STALE = 'rgba(214, 64, 52, 0.18)';
const EDGE = { recognising: 'rgba(95,99,104,.55)', conjecturing: 'rgba(95,99,104,.55)', done: 'rgba(110,110,110,.55)', stale: 'rgba(200,60,50,.65)' };

function loopPath(polygon) {
  const p = new Path2D();
  if (!polygon.length) return p;
  p.moveTo(polygon[0][0], polygon[0][1]);
  for (let i = 1; i < polygon.length; i++) p.lineTo(polygon[i][0], polygon[i][1]);
  p.closePath();
  return p;
}

export function boxOf(polygon) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of polygon) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  return { x0, y0, x1, y1 };
}

export class Regions {
  constructor(layers) {
    this.layers = layers;
    this.list = [];              // from the fold, oldest first
    this.pending = new Map();    // lasso id -> region drawn at once, until the fold carries it
    this.visible = false;        // lasso mode
    this.focus = null;           // lasso id of the claim tapped in the margin: shaded whatever the tool
    this.drag = null;            // { lassoId, dx, dy } while a region is being moved
    this.t0 = performance.now();
  }

  /** The fold's regions; a pending one gives way when the server has it. */
  update(regions) {
    this.list = (regions || []).map(r => ({ ...r, path: loopPath(r.polygon), box: boxOf(r.polygon) }));
    for (const r of this.list) this.pending.delete(r.lassoId);
    if (this.focus && !this.get(this.focus)) this.focus = null;
    this.layers.requestFrame();
  }

  addPending(lassoId, polygon, strokeIds) {
    this.pending.set(lassoId, { lassoId, polygon, strokeIds, state: 'recognising', claimIds: [], pending: true, t0: Date.now(),
      path: loopPath(polygon), box: boxOf(polygon) });
    this.layers.requestFrame();
  }

  all() { return [...this.list, ...this.pending.values()]; }
  get(lassoId) { return this.all().find(r => r.lassoId === lassoId) || null; }
  byRecognition(id) { return id ? this.list.find(r => r.recognitionId === id) || null : null; }

  setVisible(on) { this.visible = on; this.layers.requestFrame(); }
  setFocus(lassoId) { this.focus = lassoId; this.layers.requestFrame(); }

  /** The newest region under a page point. */
  hit(x, y) {
    const all = this.all();
    for (let i = all.length - 1; i >= 0; i--) {
      const r = all[i], b = r.box;
      if (x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1 && pointInPolygon(x, y, r.polygon)) return r;
    }
    return null;
  }

  startDrag(lassoId) { this.drag = { lassoId, dx: 0, dy: 0 }; this.layers.requestFrame(); }
  moveDrag(dx, dy) { if (this.drag) { this.drag.dx = dx; this.drag.dy = dy; this.layers.requestFrame(); } }
  endDrag() { this.drag = null; this.layers.requestFrame(); }

  /** Shift a region at once after a move, before the fold confirms it. */
  shift(lassoId, dx, dy) {
    const r = this.get(lassoId);
    if (!r) return;
    r.polygon = r.polygon.map(([x, y]) => [x + dx, y + dy]);
    r.path = loopPath(r.polygon); r.box = boxOf(r.polygon);
    this.layers.requestFrame();
  }

  shown() {
    const all = this.all();
    return this.visible ? all : all.filter(r => r.lassoId === this.focus);
  }

  /** True while something on screen moves, so the ink layer asks for the next frame. */
  animating() {
    return !!this.drag || this.shown().some(r => r.state === 'recognising' || r.state === 'conjecturing');
  }

  /** Paint on the live layer, page space set up by the caller. */
  paint(ctx, zoom) {
    const secs = (performance.now() - this.t0) / 1000;
    for (const r of this.shown()) {
      const moving = this.drag && this.drag.lassoId === r.lassoId;
      ctx.save();
      if (moving) ctx.translate(this.drag.dx, this.drag.dy);
      const s = r.state;
      if (s === 'recognising' || s === 'conjecturing') {
        ctx.save();
        ctx.clip(r.path);
        ctx.fillStyle = WASH; ctx.fill(r.path);
        const gap = SPACING / zoom, off = ((secs * DRIFT) / zoom) % gap, b = r.box;
        ctx.strokeStyle = LINE; ctx.lineWidth = 1 / zoom;
        ctx.beginPath();
        for (let x = b.x0 - gap + off; x <= b.x1; x += gap) { ctx.moveTo(x, b.y0); ctx.lineTo(x, b.y1); }        // drifting right
        if (s === 'conjecturing') {
          for (let y = b.y0 - gap + off; y <= b.y1; y += gap) { ctx.moveTo(b.x0, y); ctx.lineTo(b.x1, y); }      // and down
        }
        ctx.stroke();
        ctx.restore();
      } else {
        ctx.fillStyle = s === 'stale' ? STALE : DONE;
        ctx.fill(r.path);
      }
      ctx.lineWidth = (moving ? 1.6 : 1) / zoom;
      ctx.strokeStyle = moving ? 'rgba(27, 94, 156, 0.9)' : (EDGE[s] || EDGE.done);
      if (moving) {                                  // a dashed border that slowly goes round
        ctx.setLineDash([7 / zoom, 5 / zoom]);
        ctx.lineDashOffset = -(secs * 14) / zoom;
      } else if (r.lassoId === this.focus) {
        ctx.lineWidth = 2 / zoom; ctx.strokeStyle = 'rgba(27, 94, 156, 0.85)';
      }
      ctx.stroke(r.path);
      ctx.restore();
    }
  }
}
