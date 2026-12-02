// Straighten and shapes: a stroke held still at its end for half a second becomes the shape it looks like,
// if one fits closely: a line, an arrow, a polyline, a polygon (a rectangle when its corners are nearly square), a
// circle, an ellipse, an arc. Near-horizontal and near-vertical lines become exact, and an end that lands near the end,
// corner or centre of another shape joins it. Nothing fits handwriting: a shape must be long and close to its fit.
//
// Pure functions over points [x, y, pressure, …] in page px; `o.px` is page px per screen px (1 / zoom), so that the
// thresholds that are about the hand (how long, how near) are in screen px whatever the zoom. No DOM: checked by
// client/probe/shapes-check.html in headless Chrome (tests/test_shapes.py).

export const SHAPE_KINDS = ['line', 'arrow', 'polyline', 'polygon', 'circle', 'ellipse', 'arc'];
export const DEFAULTS = {
  px: 1,               // page px per screen px
  minLen: 60,          // screen px of ink below which nothing is a shape: the long strokes of letters are 40 to 70
  minSize: 40,         // screen px across below which no loop or arc is a shape (a letter o)
  axisDeg: 5,          // a line this close to horizontal or vertical becomes exactly so
  lineTol: 0.06,       // a line strays at most this share of its length
  roundTol: 0.09,      // a circle or ellipse strays at most this share of its radius (rms)
  arcTol: 0.06,
  squareDeg: 12,       // a quadrilateral whose corners are this close to right angles is a rectangle
  join: true,
  joinPx: 12,          // screen px within which an end joins another shape's end, corner or centre
  headDeg: 28,         // the half-angle of an arrow's head
};

const d2 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const pathLen = (p) => { let s = 0; for (let i = 1; i < p.length; i++) s += d2(p[i - 1], p[i]); return s; };
function perp(p, a, b) {
  const L = d2(a, b);
  if (L === 0) return d2(p, a);
  return Math.abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / L;
}
function segDist(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
  const t = L2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2)) : 0;
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}
function bbox(p) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const q of p) { x0 = Math.min(x0, q[0]); y0 = Math.min(y0, q[1]); x1 = Math.max(x1, q[0]); y1 = Math.max(y1, q[1]); }
  return { x0, y0, x1, y1, diag: Math.hypot(x1 - x0, y1 - y0) };
}
/** n points evenly spaced along the path (the pen's speed must not weigh a fit). */
function resample(p, n) {
  const L = pathLen(p);
  if (p.length < 2 || L === 0) return p.map(q => [q[0], q[1]]);
  const out = [[p[0][0], p[0][1]]], step = L / (n - 1);
  let acc = 0, i = 1, prev = [p[0][0], p[0][1]];
  while (out.length < n - 1 && i < p.length) {
    const seg = d2(prev, p[i]);
    if (acc + seg >= step) {
      const t = (step - acc) / seg;
      prev = [prev[0] + t * (p[i][0] - prev[0]), prev[1] + t * (p[i][1] - prev[1])];
      out.push(prev); acc = 0;
    } else { acc += seg; prev = [p[i][0], p[i][1]]; i++; }
  }
  out.push([p[p.length - 1][0], p[p.length - 1][1]]);
  return out;
}
function simplify(p, tol) {                    // Douglas–Peucker
  if (p.length < 3) return p.slice();
  let idx = 0, max = 0;
  for (let i = 1; i < p.length - 1; i++) { const d = perp(p[i], p[0], p[p.length - 1]); if (d > max) { max = d; idx = i; } }
  if (max <= tol) return [p[0], p[p.length - 1]];
  return simplify(p.slice(0, idx + 1), tol).slice(0, -1).concat(simplify(p.slice(idx), tol));
}
const angleOf = (a, b) => Math.atan2(b[1] - a[1], b[0] - a[0]);
const deg = (r) => r * 180 / Math.PI;
function turn(a, b, c) {                        // the change of direction at b, in degrees, 0 for straight on
  let t = deg(angleOf(b, c) - angleOf(a, b));
  while (t > 180) t -= 360;
  while (t < -180) t += 360;
  return Math.abs(t);
}

/** A segment from a to b made exactly horizontal or vertical when it is within `axisDeg` of it; b moves. */
function axisSnap(a, b, axisDeg) {
  const t = Math.abs(deg(angleOf(a, b))) % 180;
  if (Math.min(t, 180 - t) <= axisDeg) return [b[0], a[1]];
  if (Math.abs(t - 90) <= axisDeg) return [a[0], b[1]];
  return b;
}

function circleFit(p) {                         // Kåsa's algebraic fit: centre and radius
  let sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0, sxz = 0, syz = 0, sz = 0;
  const n = p.length;
  for (const [x, y] of p) { const z = x * x + y * y; sx += x; sy += y; sxx += x * x; syy += y * y; sxy += x * y; sxz += x * z; syz += y * z; sz += z; }
  const A = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]], B = [sxz, syz, sz];
  const det = (m) => m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
  const D = det(A);
  if (Math.abs(D) < 1e-9) return null;
  const col = (k) => A.map((r, i) => r.map((v, j) => (j === k ? B[i] : v)));
  const a = det(col(0)) / D, b = det(col(1)) / D, c = det(col(2)) / D;
  const cx = a / 2, cy = b / 2, r2 = c + cx * cx + cy * cy;
  if (!(r2 > 0)) return null;
  const r = Math.sqrt(r2);
  const rms = Math.sqrt(p.reduce((s, q) => s + (d2(q, [cx, cy]) - r) ** 2, 0) / n);
  return { c: [cx, cy], r, rel: rms / r };
}

function ellipseFit(p) {                        // the principal axes of evenly spaced points on a closed loop
  const n = p.length;
  const mx = p.reduce((s, q) => s + q[0], 0) / n, my = p.reduce((s, q) => s + q[1], 0) / n;
  let sxx = 0, syy = 0, sxy = 0;
  for (const [x, y] of p) { sxx += (x - mx) ** 2; syy += (y - my) ** 2; sxy += (x - mx) * (y - my); }
  sxx /= n; syy /= n; sxy /= n;
  const angle = 0.5 * Math.atan2(2 * sxy, sxx - syy);
  const c = Math.cos(angle), s = Math.sin(angle);
  let vu = 0, vv = 0;
  const uv = p.map(([x, y]) => { const u = (x - mx) * c + (y - my) * s, v = -(x - mx) * s + (y - my) * c; vu += u * u; vv += v * v; return [u, v]; });
  const rx = Math.sqrt(2 * vu / n), ry = Math.sqrt(2 * vv / n);
  if (!(rx > 0 && ry > 0)) return null;
  const rms = Math.sqrt(uv.reduce((sum, [u, v]) => sum + (Math.hypot(u / rx, v / ry) - 1) ** 2, 0) / n);
  return { c: [mx, my], rx, ry, angle, rel: rms };
}

/** Which shape the stroke is, or null. Returns the shape: {kind, …geometry}. */
export function fitShape(raw, opts = {}) {
  const o = { ...DEFAULTS, ...opts };
  const why = (m) => { if (o.why) o.why.push(m); };
  if (!raw || raw.length < 3) return null;
  const p = raw.map(q => [q[0], q[1]]);
  const smooth = (q) => pathLen(simplify(q, 1.5 * o.px));           // a length the pen's tremor does not inflate
  const len = smooth(p);
  if (len < o.minLen * o.px) { why(`short: ${Math.round(len)} < ${Math.round(o.minLen * o.px)}`); return null; }
  const a = p[0], b = p[p.length - 1], chord = d2(a, b), box = bbox(p);

  // a line: close to its chord, and not doubling back
  const maxDev = Math.max(...p.map(q => perp(q, a, b)));
  if (chord > 0 && maxDev <= o.lineTol * chord && len <= 1.15 * chord) return { kind: 'line', a, b: axisSnap(a, b, o.axisDeg) };

  // an arrow: a straight shaft to the point furthest from the start, then a short hook or V back from it
  // the tip is the first point about as far from the start as any: an arrow's head passes it twice
  const far = Math.max(...p.map(q => d2(q, a)));
  const tipI = p.findIndex(q => d2(q, a) >= 0.97 * far);
  const shaft = p.slice(0, tipI + 1), tail = p.slice(tipI);
  if (shaft.length >= 3 && tail.length >= 2) {
    const tip = p[tipI], tailLen = smooth(tail), spread = Math.max(...tail.map(q => d2(q, tip)));
    const shaftDev = Math.max(...shaft.map(q => perp(q, a, tip)));
    // the head turns back against the shaft (the end curl of an l or a d turns sideways), and is big enough to see
    const u = [(tip[0] - a[0]) / far, (tip[1] - a[1]) / far];
    const back = tail.some(q => { const d = d2(q, tip); return d > 0.6 * spread && ((q[0] - tip[0]) * u[0] + (q[1] - tip[1]) * u[1]) / d < -0.5; });
    why(`arrow far ${Math.round(far)} shaftDev ${(shaftDev / far).toFixed(3)} tail ${(tailLen / far).toFixed(2)} spread ${(spread / far).toFixed(2)} back ${back}`);
    if (shaftDev <= o.lineTol * far && tailLen >= 0.06 * far && tailLen <= 0.7 * far && spread <= 0.35 * far && spread >= Math.max(0.05 * far, 8 * o.px) && back) {
      return { kind: 'arrow', a, b: axisSnap(a, tip, o.axisDeg), head: Math.min(0.3 * far, Math.max(0.08 * far, spread)) };
    }
  }

  const closed = chord < 0.2 * box.diag;
  const big = box.diag >= o.minSize * o.px;
  // A closed shape ends where it came back to its start: an overshoot, or the small hook of a pen coming to rest, is cut
  // off (an ellipse with such a hook failed its fit on the tablet).
  let loop = p;
  if (closed) {
    let cut = p.length - 1, best = Infinity;
    for (let i = Math.floor(0.6 * p.length); i < p.length; i++) { const d = d2(p[i], a); if (d < best) { best = d; cut = i; } }
    loop = p.slice(0, cut + 1);
  }
  const even = resample(loop, 64);

  // a circle or an ellipse: a closed loop close to its fit
  if (closed && big) {
    const e = ellipseFit(even.slice(0, -1));
    why(`ellipse rel ${e && e.rel.toFixed(3)}`);
    if (e && e.rel <= o.roundTol) {
      if (Math.max(e.rx, e.ry) / Math.min(e.rx, e.ry) < 1.15) return { kind: 'circle', c: e.c, r: (e.rx + e.ry) / 2 };
      return { kind: 'ellipse', c: e.c, rx: e.rx, ry: e.ry, angle: e.angle };
    }
  }

  // an arc: an open curve of constant curvature (an angle mark)
  if (!closed && big) {
    const c = circleFit(even);
    if (c && c.rel <= o.arcTol && c.r < 2 * chord) {
      const a0 = angleOf(c.c, a);
      let sweep = 0;
      for (let i = 1; i < even.length; i++) {
        let t = angleOf(c.c, even[i]) - angleOf(c.c, even[i - 1]);
        while (t > Math.PI) t -= 2 * Math.PI;
        while (t < -Math.PI) t += 2 * Math.PI;
        sweep += t;
      }
      if (Math.abs(deg(sweep)) >= 30 && Math.abs(deg(sweep)) <= 320) return { kind: 'arc', c: c.c, r: c.r, a0, sweep };
    }
  }

  // straight pieces between sharp corners: a polyline, or a polygon when it closes
  // Wobbly sides make false corners: coarser simplifications are tried until the pieces are few and long.
  const corners = (frac) => {
    const w = simplify(even, Math.max(3 * o.px, frac * box.diag));
    for (let changed = true; changed && w.length > 2;) {           // a corner that barely turns is no corner
      changed = false;
      for (let i = 1; i < w.length - 1; i++) if (turn(w[i - 1], w[i], w[i + 1]) < 25) { w.splice(i, 1); changed = true; break; }
    }
    return w;
  };
  const longPieces = (w) => w.slice(1).every((q, i) => d2(w[i], q) >= Math.max(20 * o.px, 0.1 * len));
  let v = corners(0.05);
  for (const frac of [0.07, 0.09, 0.11]) { if (longPieces(v) && v.length <= 7) break; v = corners(frac); }
  // Straight pieces, and few, long ones: every point near its piece (3 screen px, or 10 % of the piece: a hand rounds
  // its corners), every piece at least 20 screen px and a tenth of the whole, and the whole at least twice the least
  // shape. Handwriting fails this: on handwritten questions a looser rule turns a third of the letters into polylines,
  // and a stricter one (4 %) refuses every square drawn on the tablet.
  const pieces = v.slice(1).map((q, i) => [v[i], q]);
  why(`closed ${closed} corners ${v.length} pieces ${pieces.map(([s0, s1]) => Math.round(d2(s0, s1))).join(',')} len ${Math.round(len)} worst ${Math.round(Math.max(...p.map(q => Math.min(...pieces.map(([s0, s1]) => segDist(q, s0, s1))))))}`);
  const straight = len >= 2 * o.minLen * o.px && v.length <= 7
    && longPieces(v)
    && loop.every(q => pieces.some(([s0, s1]) => segDist(q, s0, s1) <= Math.max(3 * o.px, 0.1 * d2(s0, s1))));
  if (straight && closed && v.length >= 4) {
    const corners = v.slice(0, -1);
    corners[0] = [(corners[0][0] + v[v.length - 1][0]) / 2, (corners[0][1] + v[v.length - 1][1]) / 2];
    if (corners.length === 4) {
      const angles = corners.map((q, i) => turn(corners[(i + 3) % 4], q, corners[(i + 1) % 4]));
      if (angles.every(t => Math.abs(t - 90) <= o.squareDeg)) return rectangle(corners, o);
    }
    return { kind: 'polygon', v: snapEdges(corners, o.axisDeg, true) };
  }
  if (straight && !closed && v.length >= 3) return { kind: 'polyline', v: snapEdges(v, o.axisDeg, false) };

  return null;
}

function rectangle(corners, o) {
  const c = corners.reduce((s, q) => [s[0] + q[0] / 4, s[1] + q[1] / 4], [0, 0]);
  let t = angleOf(corners[0], corners[1]);                          // the orientation of one side
  const td = ((deg(t) % 90) + 90) % 90;
  if (Math.min(td, 90 - td) <= o.axisDeg) t = Math.round(deg(t) / 90) * Math.PI / 2;
  const u = [Math.cos(t), Math.sin(t)], w = [-u[1], u[0]];
  const proj = corners.map(q => [(q[0] - c[0]) * u[0] + (q[1] - c[1]) * u[1], (q[0] - c[0]) * w[0] + (q[1] - c[1]) * w[1]]);
  const hu = proj.reduce((s, q) => s + Math.abs(q[0]), 0) / 4, hw = proj.reduce((s, q) => s + Math.abs(q[1]), 0) / 4;
  const at = (su, sw) => [c[0] + su * hu * u[0] + sw * hw * w[0], c[1] + su * hu * u[1] + sw * hw * w[1]];
  return { kind: 'polygon', v: [at(-1, -1), at(1, -1), at(1, 1), at(-1, 1)], rect: true };
}

function snapEdges(v, axisDeg, closed) {
  const out = v.map(q => [q[0], q[1]]);
  for (let i = 1; i < out.length; i++) out[i] = axisSnap(out[i - 1], out[i], axisDeg);
  if (closed) out[0] = axisSnap(out[out.length - 1], out[0], axisDeg);
  return out;
}

// ---- the shape tools: a drag from a to b with the mouse makes the shape outright, no fit. ----
export const DRAG_KINDS = ['box', 'arrow', 'ellipse', 'line'];
const STEP_DEG = 15;               // Shift turns a line or an arrow in these steps

/** b moved so that a→b spans a square: the larger side wins, each sign kept. */
function squareFrom(a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], s = Math.max(Math.abs(dx), Math.abs(dy));
  return [a[0] + (dx < 0 ? -s : s), a[1] + (dy < 0 ? -s : s)];
}
/** b turned about a to the nearest multiple of STEP_DEG, its length kept. */
function stepFrom(a, b) {
  const L = d2(a, b), k = STEP_DEG * Math.PI / 180, t = Math.round(angleOf(a, b) / k) * k;
  return [a[0] + L * Math.cos(t), a[1] + L * Math.sin(t)];
}

/** The shape a drag from `a` to `b` (page px) makes with a shape tool, in the kinds a snapped stroke has, so that its
 *  points, moves and record are the snap's. `o.square`: Shift held (a square, a circle, steps of 15°). `o.anchors`: the
 *  other shapes' ends, corners and centres; the drag's start and end join one within `joinPx` screen px, and an end
 *  that joins is not turned by the axis or by Shift. */
export function dragShape(tool, a, b, opts = {}) {
  const o = { ...DEFAULTS, anchors: [], ...opts };
  const r = o.joinPx * o.px;
  const near = (q) => {
    if (!o.join) return null;
    let best = null, bd = r;
    for (const p of o.anchors) { const d = d2(q, p); if (d <= bd) { best = p; bd = d; } }
    return best && [best[0], best[1]];
  };
  a = near(a) || a;
  const joined = near(b);
  if (tool === 'line' || tool === 'arrow') {
    const end = joined || (o.square ? stepFrom(a, b) : axisSnap(a, b, o.axisDeg));
    if (tool === 'line') return { kind: 'line', a, b: end };
    return { kind: 'arrow', a, b: end, head: Math.min(30, Math.max(6, 0.2 * d2(a, end))) };
  }
  const q = joined || (o.square ? squareFrom(a, b) : b);
  const x0 = Math.min(a[0], q[0]), x1 = Math.max(a[0], q[0]), y0 = Math.min(a[1], q[1]), y1 = Math.max(a[1], q[1]);
  if (tool === 'box') return { kind: 'polygon', v: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], rect: true };
  if (tool === 'ellipse') {
    const c = [(x0 + x1) / 2, (y0 + y1) / 2], rx = Math.max(0.5, (x1 - x0) / 2), ry = Math.max(0.5, (y1 - y0) / 2);
    if (o.square || Math.max(rx, ry) / Math.min(rx, ry) < 1.15) return { kind: 'circle', c, r: (rx + ry) / 2 };   // as fitShape
    return { kind: 'ellipse', c, rx, ry, angle: 0 };
  }
  return null;
}

/** The points another shape may be joined at: its ends, its corners, its centre. */
export function anchorsOf(s) {
  if (!s) return [];
  if (s.kind === 'line' || s.kind === 'arrow') return [s.a, s.b];
  if (s.kind === 'polyline' || s.kind === 'polygon') return s.v;
  if (s.kind === 'circle' || s.kind === 'ellipse') return [s.c];
  if (s.kind === 'arc') return [s.c, arcEnd(s, 0), arcEnd(s, 1)];
  return [];
}
const arcEnd = (s, t) => [s.c[0] + s.r * Math.cos(s.a0 + t * s.sweep), s.c[1] + s.r * Math.sin(s.a0 + t * s.sweep)];

/** Ends of the new shape that land within `joinPx` screen px of an anchor are moved onto it. */
export function joinShape(s, anchors, opts = {}) {
  const o = { ...DEFAULTS, ...opts };
  if (!o.join || !anchors.length) return s;
  const r = o.joinPx * o.px;
  const near = (q) => { let best = null, bd = r; for (const a of anchors) { const d = d2(q, a); if (d <= bd) { best = a; bd = d; } } return best ? [best[0], best[1]] : q; };
  if (s.kind === 'line' || s.kind === 'arrow') return { ...s, a: near(s.a), b: near(s.b) };
  if (s.kind === 'polyline') { const v = s.v.slice(); v[0] = near(v[0]); v[v.length - 1] = near(v[v.length - 1]); return { ...s, v }; }
  if (s.kind === 'polygon') return { ...s, v: s.v.map(near) };
  if (s.kind === 'circle' || s.kind === 'ellipse') return { ...s, c: near(s.c) };
  return s;
}

/** After the snap, while the pen stays down: a line's end follows it, a circle or ellipse grows to pass through it, a
 *  polyline's last corner follows it. */
export function adjustShape(s, pen, opts = {}) {
  const o = { ...DEFAULTS, ...opts };
  if (s.kind === 'line' || s.kind === 'arrow') return { ...s, b: axisSnap(s.a, pen, o.axisDeg) };
  if (s.kind === 'circle') return { ...s, r: Math.max(1, d2(s.c, pen)) };
  if (s.kind === 'ellipse') {
    const c = Math.cos(s.angle), sn = Math.sin(s.angle), x = pen[0] - s.c[0], y = pen[1] - s.c[1];
    const k = Math.hypot((x * c + y * sn) / s.rx, (-x * sn + y * c) / s.ry);
    return k > 0 ? { ...s, rx: s.rx * k, ry: s.ry * k } : s;
  }
  if (s.kind === 'polyline') { const v = s.v.slice(); v[v.length - 1] = axisSnap(v[v.length - 2], pen, o.axisDeg); return { ...s, v }; }
  return s;
}

/** The shape as ink: points every few page px along it, each [x, y, pressure, 0, 0, dt]. */
export function shapePoints(s, pressure = 0.5, opts = {}) {
  const o = { ...DEFAULTS, ...opts };
  const step = 3;
  const line = (a, b) => { const n = Math.max(1, Math.ceil(d2(a, b) / step)); return Array.from({ length: n + 1 }, (_, i) => [a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n]); };
  const chain = (pts) => pts.slice(1).reduce((acc, q, i) => acc.concat(line(pts[i], q).slice(i ? 1 : 0)), []);
  let xy;
  if (s.kind === 'line') xy = line(s.a, s.b);
  else if (s.kind === 'arrow') {
    const t = angleOf(s.a, s.b), h = s.head, k = o.headDeg * Math.PI / 180;
    const barb = (sgn) => [s.b[0] - h * Math.cos(t + sgn * k), s.b[1] - h * Math.sin(t + sgn * k)];
    xy = chain([s.a, s.b, barb(1), s.b, barb(-1)]);
  } else if (s.kind === 'polyline') xy = chain(s.v);
  else if (s.kind === 'polygon') xy = chain([...s.v, s.v[0]]);
  else if (s.kind === 'circle' || s.kind === 'ellipse' || s.kind === 'arc') {
    const rx = s.kind === 'ellipse' ? s.rx : s.r, ry = s.kind === 'ellipse' ? s.ry : s.r, ang = s.angle || 0;
    const a0 = s.kind === 'arc' ? s.a0 : 0, sweep = s.kind === 'arc' ? s.sweep : 2 * Math.PI;
    const n = Math.max(24, Math.ceil(Math.abs(sweep) * Math.max(rx, ry) / step));
    const c = Math.cos(ang), sn = Math.sin(ang);
    xy = Array.from({ length: n + 1 }, (_, i) => { const t = a0 + sweep * i / n, x = rx * Math.cos(t), y = ry * Math.sin(t); return [s.c[0] + x * c - y * sn, s.c[1] + x * sn + y * c]; });
  } else return null;
  const r1 = (v) => Math.round(v * 10) / 10;
  return xy.map(([x, y], i) => [r1(x), r1(y), pressure, 0, 0, i * 8]);
}

/** The shape with its numbers rounded as the record keeps it: page px to 0.1, angles (radians) to 1e-4. */
export function roundShape(s) {
  const ANGLES = ['angle', 'a0', 'sweep'];
  const deep = (v, k) => (Array.isArray(v) ? v.map(x => deep(x, k)) : typeof v === 'number' ? Math.round(v * k) / k : v);
  return Object.fromEntries(Object.entries(s).map(([name, v]) => [name, deep(v, ANGLES.includes(name) ? 1e4 : 10)]));
}

/** A shape moved by (dx, dy): its points move, sizes and angles stay (server/store.shift_shape). */
export function shiftShape(s, dx, dy) {
  const out = { ...s };
  for (const k of ['a', 'b', 'c']) if (Array.isArray(out[k])) out[k] = [out[k][0] + dx, out[k][1] + dy];
  if (Array.isArray(out.v)) out.v = out.v.map(q => [q[0] + dx, q[1] + dy]);
  return out;
}

/** A stroke moved by (dx, dy), with its shape and what was drawn (server/store._shift). */
export function shiftStroke(ev, dx, dy) {
  const mv = (pts) => pts.map(p => [p[0] + dx, p[1] + dy, ...p.slice(2)]);
  return { ...ev, points: mv(ev.points), ...(ev.shape ? { shape: shiftShape(ev.shape, dx, dy) } : {}), ...(ev.drawn ? { drawn: mv(ev.drawn) } : {}) };
}
