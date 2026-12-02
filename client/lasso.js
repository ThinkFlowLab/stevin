// The lasso is the unit of address: it computes which strokes it encloses and sends that to the server.

export const ENCLOSED_FRACTION = 0.8;

/** Ray-casting point-in-polygon. polygon: [[x, y], ...] */
export function pointInPolygon(x, y, polygon) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const xi = polygon[i][0], yi = polygon[i][1], xj = polygon[j][0], yj = polygon[j][1];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Ids of strokes with at least ENCLOSED_FRACTION of their points inside the polygon. */
export function enclosed(strokes, polygon) {
  if (polygon.length < 3) return [];
  const ids = [];
  for (const rec of strokes.values()) {
    const pts = rec.ev.points;
    let inside = 0;
    for (const p of pts) if (pointInPolygon(p[0], p[1], polygon)) inside++;
    if (inside / pts.length >= ENCLOSED_FRACTION) ids.push(rec.ev.id);
  }
  return ids;
}

/** Thin the loop for storage: drop points closer than `minDist` to the previous kept one. */
export function simplify(polygon, minDist = 2) {
  const out = [];
  for (const p of polygon) {
    const q = out[out.length - 1];
    if (!q || Math.hypot(p[0] - q[0], p[1] - q[1]) >= minDist) out.push([Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]);
  }
  return out;
}

/** Draw the loop dashed; closed once the pen lifts. */
export function drawLoop(ctx, polygon, closed, zoom = 1) {
  if (polygon.length < 2) return;
  ctx.save();
  ctx.setLineDash([6 / zoom, 5 / zoom]);
  ctx.lineWidth = 1.5 / zoom;
  ctx.strokeStyle = '#1b5e9c';
  ctx.beginPath();
  ctx.moveTo(polygon[0][0], polygon[0][1]);
  for (let i = 1; i < polygon.length; i++) ctx.lineTo(polygon[i][0], polygon[i][1]);
  if (closed) ctx.closePath();
  ctx.stroke();
  ctx.restore();
}
