"""stevindraw_solid: line drawings of solids, the way a textbook draws them: outlines and edges in full, hidden edges dashed.

A solid is a signed distance function, so solids combine by max and min: `Intersection(Cylinder(x), Cylinder(y),
Cylinder(z))` is the Steinmetz solid, `Union(Sphere(), Pyramid(...))` a pyramid on a sphere. Every smooth face of a
primitive has its own number; a combination keeps the number of the face that bounds it at each point, so an edge is
where that number changes.

`render(scene, camera)` casts one ray per cell of a grid (numpy, sphere tracing) and records every surface each ray
crosses, entering and leaving, with the face it crosses. On the first surface, the outline (where rays start to miss)
and the edges (where the face number changes) are drawn in full; on the surfaces behind, the edges are drawn dashed.
Contours come from contourpy (a dependency of matplotlib), so every line is smooth to a fraction of a cell.

    import stevindraw, stevindraw_solid as js
    cam = js.Camera(azimuth=35, elevation=25)
    scene = js.Intersection(js.Cylinder("x"), js.Cylinder("y"), js.Cylinder("z"))
    r = js.render(scene, cam)                 # a Rendered: .drawing is a stevindraw.Drawing in the picture plane
    r.axes(length=1.6, labels=("x", "y", "z"))  # 3D polylines, hidden parts dashed
    r.drawing.write(caption="Three unit cylinders along the axes, and their intersection")

Limits: a surface that hides part of itself without an edge (a torus seen from the side) shows its outline only where
it meets the background or another face. Orthographic by default; `Camera(..., perspective=d)` puts the eye at
distance d."""

from __future__ import annotations

import itertools
import math

import numpy as np

import stevindraw

_face_counter = itertools.count(1)


def _faces(n: int) -> list[int]:
    return [next(_face_counter) for _ in range(n)]


def _vec(v) -> np.ndarray:
    if isinstance(v, str):
        return {"x": np.array([1.0, 0, 0]), "y": np.array([0, 1.0, 0]), "z": np.array([0, 0, 1.0])}[v]
    a = np.asarray(v, dtype=float)
    return a / np.linalg.norm(a)


class Solid:
    """A signed distance function (negative inside) with a face number at every point. `field(p)` takes points of
    shape (n, 3) and returns (distance, face). `bounds()` is an axis-aligned box that holds the solid."""

    def field(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError

    def __and__(self, other):
        return Intersection(self, other)

    def __or__(self, other):
        return Union(self, other)

    def __sub__(self, other):
        return Difference(self, other)

    def moved(self, by) -> "Solid":
        return Moved(self, by)


class Sphere(Solid):
    def __init__(self, centre=(0, 0, 0), r: float = 1.0):
        self.c, self.r = np.asarray(centre, float), float(r)
        (self.face,) = _faces(1)

    def field(self, p):
        return np.linalg.norm(p - self.c, axis=1) - self.r, np.full(len(p), self.face)

    def bounds(self):
        return self.c - self.r, self.c + self.r


class Cylinder(Solid):
    """Radius r around the line through `centre` along `axis` ("x", "y", "z" or a vector); `h`, if given, is its full
    height, centred at `centre`, with two flat caps; else it is infinite and must be cut by another solid."""

    def __init__(self, axis="z", r: float = 1.0, centre=(0, 0, 0), h: float | None = None):
        self.a, self.r, self.c, self.h = _vec(axis), float(r), np.asarray(centre, float), h
        self.side, self.top, self.bottom = _faces(3)

    def field(self, p):
        q = p - self.c
        along = q @ self.a
        radial = np.linalg.norm(q - np.outer(along, self.a), axis=1) - self.r
        if self.h is None:
            return radial, np.full(len(p), self.side)
        cap = np.abs(along) - self.h / 2
        d = np.where((radial > 0) & (cap > 0), np.hypot(np.maximum(radial, 0), np.maximum(cap, 0)), np.maximum(radial, cap))
        face = np.where(radial >= cap, self.side, np.where(along > 0, self.top, self.bottom))
        return d, face

    def bounds(self):
        if self.h is None:
            big = 1e3
            ext = np.where(np.abs(self.a) > 1e-9, big, self.r)
            ext = np.maximum(ext, self.r)
            return self.c - ext, self.c + ext
        e = np.abs(self.a) * self.h / 2 + self.r * np.sqrt(np.clip(1 - self.a ** 2, 0, 1))
        return self.c - e, self.c + e


class Cone(Solid):
    """Apex at `apex`, base a disc of radius r at distance h along -axis from the apex."""

    def __init__(self, apex=(0, 0, 1), axis="z", r: float = 1.0, h: float = 1.0):
        self.apex, self.a, self.r, self.h = np.asarray(apex, float), _vec(axis), float(r), float(h)
        self.side, self.base = _faces(2)

    def field(self, p):
        q = p - self.apex
        down = -(q @ self.a)                                     # 0 at the apex, h at the base
        radial = np.linalg.norm(q + np.outer(down, self.a), axis=1)
        k = self.r / self.h
        side = (radial - k * down) / math.sqrt(1 + k * k)        # a lower bound of the distance to the side
        base = down - self.h
        apex = -down
        d = np.maximum.reduce([side, base, apex])
        face = np.where(side >= base, self.side, self.base)
        return d, face

    def bounds(self):
        base = self.apex - self.h * self.a
        return np.minimum(self.apex, base) - self.r, np.maximum(self.apex, base) + self.r


class ConvexPolyhedron(Solid):
    """The convex hull of `vertices`; every face of the hull is a face."""

    def __init__(self, vertices):
        from scipy.spatial import ConvexHull
        v = np.asarray(vertices, float)
        hull = ConvexHull(v)
        eq = np.unique(np.round(hull.equations, 9), axis=0)    # coplanar triangles make one face
        self.n, self.off = eq[:, :3], eq[:, 3]
        self.ids = np.array(_faces(len(eq)))
        self.v = v

    def field(self, p):
        d = p @ self.n.T + self.off
        k = np.argmax(d, axis=1)
        return d[np.arange(len(p)), k], self.ids[k]

    def bounds(self):
        return self.v.min(axis=0), self.v.max(axis=0)


def Box(centre=(0, 0, 0), size=(1, 1, 1)) -> ConvexPolyhedron:
    c, s = np.asarray(centre, float), np.asarray(size, float) / 2
    return ConvexPolyhedron([c + s * np.array(sg) for sg in itertools.product((-1, 1), repeat=3)])


def Pyramid(base_centre=(0, 0, 0), side: float = 1.0, height: float = 1.0, sides: int = 4, rotation: float = 0.0) -> ConvexPolyhedron:
    """A right pyramid standing on a regular polygon with `sides` corners, `side` long each, in the plane z = base z."""
    c = np.asarray(base_centre, float)
    R = side / (2 * math.sin(math.pi / sides))
    base = [c + [R * math.cos(rotation + 2 * math.pi * i / sides + math.pi / sides), R * math.sin(rotation + 2 * math.pi * i / sides + math.pi / sides), 0]
            for i in range(sides)]
    return ConvexPolyhedron(base + [c + [0, 0, height]])


class Intersection(Solid):
    def __init__(self, *parts: Solid):
        self.parts = parts

    def field(self, p):
        ds, fs = zip(*(s.field(p) for s in self.parts))
        d, f = np.stack(ds), np.stack(fs)
        k = np.argmax(d, axis=0)
        i = np.arange(len(p))
        return d[k, i], f[k, i]

    def bounds(self):
        lo, hi = zip(*(s.bounds() for s in self.parts))
        return np.max(lo, axis=0), np.min(hi, axis=0)


class Union(Solid):
    def __init__(self, *parts: Solid):
        self.parts = parts

    def field(self, p):
        ds, fs = zip(*(s.field(p) for s in self.parts))
        d, f = np.stack(ds), np.stack(fs)
        k = np.argmin(d, axis=0)
        i = np.arange(len(p))
        return d[k, i], f[k, i]

    def bounds(self):
        lo, hi = zip(*(s.bounds() for s in self.parts))
        return np.min(lo, axis=0), np.max(hi, axis=0)


class Difference(Solid):
    def __init__(self, a: Solid, b: Solid):
        self.a, self.b = a, b

    def field(self, p):
        da, fa = self.a.field(p)
        db, fb = self.b.field(p)
        return np.where(da >= -db, da, -db), np.where(da >= -db, fa, fb)

    def bounds(self):
        return self.a.bounds()


class Moved(Solid):
    def __init__(self, s: Solid, by):
        self.s, self.by = s, np.asarray(by, float)

    def field(self, p):
        return self.s.field(p - self.by)

    def bounds(self):
        lo, hi = self.s.bounds()
        return lo + self.by, hi + self.by


Scene = Union            # what a model reaches for first: a scene is the union of its solids


class Camera:
    """Looking at `target` from azimuth (degrees, counter-clockwise from +x in the xy-plane) and elevation (degrees
    above that plane); z is up in the picture. Orthographic unless `perspective` gives the eye's distance."""

    def __init__(self, azimuth: float = 35, elevation: float = 25, target=(0, 0, 0), perspective: float | None = None):
        az, el = math.radians(azimuth), math.radians(elevation)
        self.back = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])   # towards the eye
        self.right = np.array([-math.sin(az), math.cos(az), 0.0])
        self.up = np.cross(self.back, self.right)
        self.target = np.asarray(target, float)
        self.dist = perspective

    def project(self, pts) -> np.ndarray:
        """3D points (n, 3) to the picture plane (n, 2)."""
        q = np.atleast_2d(np.asarray(pts, float)) - self.target
        x, y = q @ self.right, q @ self.up
        if self.dist:
            z = self.dist - q @ self.back
            x, y = x * self.dist / z, y * self.dist / z
        return np.c_[x, y]

    def depth(self, pts) -> np.ndarray:
        """Distance in front of the picture plane through the target, larger is farther from the eye."""
        q = np.atleast_2d(np.asarray(pts, float)) - self.target
        return -(q @ self.back)

    def rays(self, xy: np.ndarray, start: float) -> tuple[np.ndarray, np.ndarray]:
        """Origins and unit directions for picture points xy, starting `start` in front of the target."""
        if self.dist:
            eye = self.target + self.dist * self.back
            aim = self.target + np.outer(xy[:, 0], self.right) + np.outer(xy[:, 1], self.up)
            d = aim - eye
            d /= np.linalg.norm(d, axis=1)[:, None]
            return np.repeat(eye[None], len(xy), axis=0), d
        o = self.target + start * self.back + np.outer(xy[:, 0], self.right) + np.outer(xy[:, 1], self.up)
        return o, np.repeat(-self.back[None], len(xy), axis=0)


def _march(scene: Solid, o: np.ndarray, d: np.ndarray, t_max: float, eps: float, layers: int, steps: int = 600):
    """Every surface crossing along each ray, up to `layers`: (t, face) arrays of shape (layers, n), NaN / 0 where none.

    After a crossing a ray is not armed until it is clearly on the other side (|distance| > 2 eps); if it comes back to
    the side it came from first, the ray only grazed the surface and the crossing is taken back. Without this a ray
    along a face registers an exit at once and every face near the outline sprouts false edges behind it."""
    n = len(o)
    ts = np.full((layers + 1, n), np.nan)
    faces = np.zeros((layers + 1, n), dtype=int)
    t = np.zeros(n)
    inside = np.zeros(n, dtype=bool)
    armed = np.ones(n, dtype=bool)
    found = np.zeros(n, dtype=int)
    live = np.ones(n, dtype=bool)
    for _ in range(steps):
        idx = np.nonzero(live)[0]
        if len(idx) == 0:
            break
        dist, face = scene.field(o[idx] + d[idx] * t[idx, None])
        signed = np.where(inside[idx], -dist, dist)             # positive on the side the ray is supposed to be on
        arm = ~armed[idx]
        if arm.any():
            a = idx[arm]
            ok = signed[arm] > 2 * eps
            back = signed[arm] < -2 * eps                        # it grazed: back where it came from
            armed[a[ok]] = True
            g = a[back]
            found[g] -= 1
            ts[found[g], g] = np.nan
            faces[found[g], g] = 0
            inside[g] = ~inside[g]
            armed[g] = True
        hit = armed[idx] & (signed < eps)
        if hit.any():
            h = idx[hit]
            ts[found[h], h] = t[h]
            faces[found[h], h] = face[hit]
            found[h] += 1
            inside[h] = ~inside[h]
            armed[h] = False
        step = np.where(armed[idx], np.maximum(signed, eps), np.maximum(np.abs(dist), eps))
        t[idx] += step
        live[idx] = (t[idx] < t_max) & (found[idx] < layers + 1)
    return ts[:layers], faces[:layers]


def _smooth(ln: np.ndarray, w: int = 3) -> np.ndarray:
    """A moving average over 2w+1 points, which takes the cells' staircase out of a contour; a closed one stays closed."""
    if len(ln) < 2 * w + 2:
        return ln
    closed = np.allclose(ln[0], ln[-1])
    k = np.ones(2 * w + 1) / (2 * w + 1)
    if closed:
        ring = np.r_[ln[-w - 1:-1], ln[:-1], ln[1:w + 1]]
        out = np.c_[np.convolve(ring[:, 0], k, "valid"), np.convolve(ring[:, 1], k, "valid")]
        return np.r_[out, out[:1]]
    pad = np.r_[np.repeat(ln[:1], w, 0), ln, np.repeat(ln[-1:], w, 0)]
    out = np.c_[np.convolve(pad[:, 0], k, "valid"), np.convolve(pad[:, 1], k, "valid")]
    out[0], out[-1] = ln[0], ln[-1]
    return out


def _contours(field: np.ndarray, level: float, xs: np.ndarray, ys: np.ndarray) -> list[np.ndarray]:
    import contourpy
    gen = contourpy.contour_generator(xs, ys, field, line_type=contourpy.LineType.Separate)
    return [ln for ln in gen.lines(level) if len(ln) > 1]


def _split_where(line: np.ndarray, keep: np.ndarray) -> list[np.ndarray]:
    out, cur = [], []
    for p, k in zip(line, keep):
        if k:
            cur.append(p)
        elif len(cur) > 1:
            out.append(np.asarray(cur))
            cur = []
        else:
            cur = []
    if len(cur) > 1:
        out.append(np.asarray(cur))
    return out


class Rendered:
    """The result of `render`: `.drawing` (a stevindraw.Drawing in the picture plane), and the first surface's depth, so that
    3D curves added afterwards are drawn solid where seen and dashed where hidden."""

    def __init__(self, drawing, camera, depth, xs, ys, scale):
        self.drawing, self.camera, self.depth, self.xs, self.ys, self.scale = drawing, camera, depth, xs, ys, scale

    def hidden(self, pts3) -> np.ndarray:
        """True for each 3D point that lies behind the first surface."""
        xy = self.camera.project(pts3)
        if self.camera.dist:
            eye = self.camera.target + self.camera.dist * self.camera.back
            z = np.linalg.norm(np.asarray(pts3, float) - eye, axis=1)
        else:
            z = self.camera.depth(pts3) + self._start
        i = np.clip(np.round((xy[:, 1] - self.ys[0]) / (self.ys[1] - self.ys[0])).astype(int), 0, len(self.ys) - 1)
        j = np.clip(np.round((xy[:, 0] - self.xs[0]) / (self.xs[1] - self.xs[0])).astype(int), 0, len(self.xs) - 1)
        front = self.depth[i, j]
        return np.isfinite(front) & (z > front + 0.01 * self.scale)

    def curve(self, pts3, colour="graphite", n: int | None = None) -> "Rendered":
        """A 3D polyline, resampled finely, solid where seen and dashed where the solids hide it."""
        p = np.asarray(pts3, float)
        if n is None:
            n = 200
        seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
        s = np.r_[0, np.cumsum(seg)]
        if s[-1] == 0:
            return self
        u = np.linspace(0, s[-1], max(n, len(p)))
        fine = np.c_[[np.interp(u, s, p[:, k]) for k in range(3)]].T
        hid = self.hidden(fine)
        xy = self.camera.project(fine)
        for part, dash in ((~hid, False), (hid, True)):
            for piece in _split_where(xy, part):
                self.drawing.polyline(piece, colour, dash)
        return self

    def arrow(self, a, b, colour="graphite", head: float | None = None) -> "Rendered":
        """A 3D arrow from a to b; the head drawn in the picture plane."""
        self.curve([a, b], colour)
        pa, pb = self.camera.project([a, b])
        n = float(np.hypot(*(pb - pa)))
        if n > 0:
            h = head if head is not None else min(0.2 * n, 0.08 * self.scale)
            u = (pb - pa) / n
            w = np.array([-u[1], u[0]])
            self.drawing.polyline([pb - h * u + 0.45 * h * w, pb, pb - h * u - 0.45 * h * w], colour)
        return self

    def label(self, text: str, at3, size: float | None = None, colour="graphite", anchor: str = "c") -> "Rendered":
        self.drawing.label(text, self.camera.project(at3)[0], size or 0.07 * self.scale, colour, anchor)
        return self

    def axes(self, length: float = 1.5, labels=("x", "y", "z"), colour="graphite", origin=(0, 0, 0)) -> "Rendered":
        o = np.asarray(origin, float)
        for k, name in enumerate(labels):
            e = np.zeros(3)
            e[k] = length
            self.arrow(o, o + e, colour)
            if name:
                self.label(name, o + 1.1 * e, colour=colour)
        return self


def render(scene: Solid, camera: Camera, grid: int = 400, hidden: bool = True, layers: int = 4, colour="graphite",
           hidden_colour=None, bounds=None) -> Rendered:
    """A line drawing of `scene`: outline and visible edges in full, edges behind the first surface dashed."""
    from scipy.ndimage import gaussian_filter

    if isinstance(scene, (list, tuple)):                 # a list of solids is their union
        scene = Union(*scene)
    lo, hi = (np.asarray(b, float) for b in (bounds or scene.bounds()))
    if np.any(hi - lo > 500):
        raise stevindraw.FigureError("the scene is unbounded: cut an infinite cylinder with another solid, or pass bounds=")
    corners = np.array(list(itertools.product(*zip(lo, hi))))
    xy = camera.project(corners)
    pad = 0.04 * float(np.max(xy.max(0) - xy.min(0)))
    (x0, y0), (x1, y1) = xy.min(0) - pad, xy.max(0) + pad
    scale = max(x1 - x0, y1 - y0)
    nx = max(16, int(grid * (x1 - x0) / scale))
    ny = max(16, int(grid * (y1 - y0) / scale))
    xs, ys = np.linspace(x0, x1, nx), np.linspace(y0, y1, ny)
    X, Y = np.meshgrid(xs, ys)
    pts = np.c_[X.ravel(), Y.ravel()]
    radius = float(np.linalg.norm(hi - lo)) / 2 + 1e-9
    start = float(np.max(np.abs(camera.depth(corners)))) + radius
    o, d = camera.rays(pts, start)
    eps = scale * 2e-4
    ts, faces = _march(scene, o, d, t_max=start + 3 * radius + (camera.dist or 0), eps=eps, layers=layers if hidden else 1)
    ts, faces = ts.reshape(len(ts), ny, nx), faces.reshape(len(faces), ny, nx)

    dr = stevindraw.Drawing()
    cell = (xs[1] - xs[0])
    hit0 = np.isfinite(ts[0])
    # the outline: where the rays start to miss
    for ln in _contours(gaussian_filter(hit0.astype(float), 0.8), 0.5, xs, ys):
        dr.polyline(_smooth(ln), colour)

    def edges(k: int, dash: bool, col):
        f = np.where(np.isfinite(ts[k]), faces[k], 0)
        blank = gaussian_filter((f == 0).astype(float), 1.0) > 0.02           # near a miss: the outline's business
        for face in np.unique(f):
            if face == 0:
                continue
            ind = gaussian_filter((f == face).astype(float), 0.8)
            for ln in _contours(ind, 0.5, xs, ys):
                # keep each edge once: from the face with the smaller number, where the other side is another face
                gy, gx = np.gradient(ind)
                j = np.clip(np.round((ln[:, 0] - x0) / cell).astype(int), 0, nx - 1)
                i = np.clip(np.round((ln[:, 1] - y0) / (ys[1] - ys[0])).astype(int), 0, ny - 1)
                g = np.c_[gx[i, j], gy[i, j]]
                g /= np.linalg.norm(g, axis=1)[:, None] + 1e-12
                out = ln - 2.0 * cell * g                                     # step out of the face
                jo = np.clip(np.round((out[:, 0] - x0) / cell).astype(int), 0, nx - 1)
                io = np.clip(np.round((out[:, 1] - y0) / (ys[1] - ys[0])).astype(int), 0, ny - 1)
                other = f[io, jo]
                keep = (other != 0) & (other > face) & ~blank[i, j]
                if k == 0:
                    keep &= True
                for piece in _split_where(ln, keep):
                    if len(piece) > 3 or not dash:
                        dr.polyline(_smooth(piece), col, dash)

    edges(0, False, colour)
    if hidden:
        for k in range(1, ts.shape[0]):
            if np.isfinite(ts[k]).any():
                edges(k, True, hidden_colour or colour)
    depth0 = np.where(hit0, ts[0], np.nan)
    r = Rendered(dr, camera, depth0, xs, ys, scale)
    r._start = start
    return r
