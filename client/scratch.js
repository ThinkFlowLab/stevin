// Scratch-out: a pen stroke that goes back and forth over ink erases the ink under it, and is not kept.
// It is the pen's behaviour, not a tool, and it only ever erases: a scribble over empty paper stays ink, so writing an
// m or drawing a zigzag is never lost. Decided when the pen lifts.
//
// Pure functions over points [x, y, …] in page px; `o.px` is page px per screen px (1 / zoom). No DOM: checked by
// client/probe/shapes-check.html in headless Chrome (tests/test_shapes.py).

export const SCRATCH = {
  px: 1,
  minSize: 15,          // screen px: the scribble's larger side
  reversals: 3,         // turns back along one axis, each over at least `swing` of that axis's range
  swing: 0.4,
  density: 2.5,         // path length over the larger side
  cover: 0.6,           // share of a stroke's points inside the scribble's outline for the stroke to be erased
  touch: 4,             // screen px: and the scribble must run over it
  fill: 0.25,           // and what it erases must fill a quarter of its box: a scratch-out is the size of what it crosses
                        // out, and an i's dot inside a cursive word is not
};

const d2 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

/** Turns back along one axis (0: x, 1: y) that sweep at least `swing` of the range: a zigzag's passes. */
function reversals(p, axis, swing) {
  const vals = p.map(q => q[axis]);
  const range = Math.max(...vals) - Math.min(...vals);
  if (!(range > 0)) return 0;
  const need = swing * range;
  let n = 0, dir = 0, hi = vals[0], lo = vals[0];      // dir: 0 not yet moving, 1 going up the axis, -1 down
  for (const v of vals) {
    if (dir === 0) {
      hi = Math.max(hi, v); lo = Math.min(lo, v);
      if (hi - v >= need) { dir = -1; lo = v; } else if (v - lo >= need) { dir = 1; hi = v; }
    } else if (dir === 1) {
      if (v > hi) hi = v; else if (hi - v >= need) { n++; dir = -1; lo = v; }
    } else if (v < lo) lo = v; else if (v - lo >= need) { n++; dir = 1; hi = v; }
  }
  return n;
}

/** The convex hull of the points, counter-clockwise (Andrew's monotone chain). */
export function hull(points) {
  const p = points.map(q => [q[0], q[1]]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) return p;
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [], upper = [];
  for (const q of p) { while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], q) <= 0) lower.pop(); lower.push(q); }
  for (const q of p.reverse()) { while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], q) <= 0) upper.pop(); upper.push(q); }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

function inside(x, y, poly) {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}

/** Whether the stroke is a scribble; its outline (the convex hull) when it is, else null. */
export function scribble(points, opts = {}) {
  const o = { ...SCRATCH, ...opts };
  if (!points || points.length < 8) return null;
  const xs = points.map(q => q[0]), ys = points.map(q => q[1]);
  const w = Math.max(...xs) - Math.min(...xs), h = Math.max(...ys) - Math.min(...ys), side = Math.max(w, h);
  if (side < o.minSize * o.px) return null;
  let len = 0;
  for (let i = 1; i < points.length; i++) len += d2(points[i - 1], points[i]);
  if (len < o.density * side) return null;
  if (Math.max(reversals(points, 0, o.swing), reversals(points, 1, o.swing)) < o.reversals) return null;
  return hull(points);
}

/** The share of a stroke's points inside an outline. */
export function coverage(points, outline) {
  if (!points.length || outline.length < 3) return 0;
  let n = 0;
  for (const q of points) if (inside(q[0], q[1], outline)) n++;
  return n / points.length;
}

function segDist(q, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
  const t = L2 ? Math.max(0, Math.min(1, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2)) : 0;
  return Math.hypot(q[0] - a[0] - t * dx, q[1] - a[1] - t * dy);
}
/** Whether the scribble's path passes within `r` of any point of the stroke. */
function touches(path, pts, r) {
  for (const q of pts) for (let i = 1; i < path.length; i++) if (segDist(q, path[i - 1], path[i]) <= r) return true;
  return false;
}

/** The strokes a scribble erases: those mostly inside its outline that its path runs over. `strokes` is
 *  [[id, points], …]; `path` is the scribble's own points. */
export function scratched(outline, strokes, path, opts = {}) {
  const o = { ...SCRATCH, ...opts };
  const hit = strokes.filter(([, pts]) => coverage(pts, outline) >= o.cover && touches(path, pts, o.touch * o.px));
  const box = (pts) => { const xs = pts.map(q => q[0]), ys = pts.map(q => q[1]); return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]; };
  if (!hit.length) return [];
  const [a0, b0, a1, b1] = box(path), [c0, d0, c1, d1] = box(hit.flatMap(([, pts]) => pts));
  if ((c1 - c0) * (d1 - d0) < o.fill * (a1 - a0) * (b1 - b0)) return [];
  return hit.map(([id]) => id);
}
