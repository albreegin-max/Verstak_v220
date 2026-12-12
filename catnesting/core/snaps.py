"""Точки привязки и поиск линий на листе (без Qt): углы, узлы, середины линий, центры деталей и отверстий,
пересечения линий и вспомогательных линий, углы листа, сетка. Используется для вспомогательных линий.

Вспомогательная линия — список: ["v", x], ["h", y] или ["l", x, y, угол°] (прямая через точку под углом)."""
from __future__ import annotations

import math

import numpy as np

from .geometry import EllipseSeg, LineSeg, apply_mat

KIND_CORNER, KIND_NODE, KIND_MID, KIND_CENTER, KIND_HOLE = "угол", "узел", "центр линии", "центр детали", "центр отверстия"
KIND_X, KIND_GX, KIND_GRID, KIND_SHEET = "пересечение линий", "пересечение вспомогательных линий", "сетка", "угол листа"
_PRIO = {KIND_CORNER: 0.0, KIND_NODE: 0.2, KIND_HOLE: 0.0, KIND_CENTER: 0.1, KIND_MID: 0.3, KIND_GX: 0.0,
         KIND_X: 0.1, KIND_SHEET: 0.1, KIND_GRID: 0.6}      # при близких расстояниях важные точки выигрывают

_CACHE: dict = {}


def _turn_deg(a: np.ndarray, b: np.ndarray) -> float:
    la, lb = float(np.hypot(*a)), float(np.hypot(*b))
    if la < 1e-12 or lb < 1e-12:
        return 0.0
    c = float(np.dot(a, b)) / (la * lb)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _local(part):
    """Геометрия детали в её координатах: узлы с типами, середины, центры, хорды."""
    c = _CACHE.get(id(part))
    if c is not None and c[0] is part:
        return c[1]
    nodes, mids, centers, chords = [], [], [], []
    for li, loop in enumerate([part.outer] + list(part.holes)):
        segs = loop.segments
        n = len(segs)
        for i, s in enumerate(segs):
            f = s.flatten(0.25)
            for a, b in zip(f[:-1], f[1:]):
                chords.append((a[0], a[1], b[0], b[1]))
            nxt = segs[(i + 1) % n]
            fn = nxt.flatten(0.25)
            t_in = f[-1] - f[-2] if len(f) > 1 else np.zeros(2)
            t_out = fn[1] - fn[0] if len(fn) > 1 else np.zeros(2)
            kind = KIND_CORNER if _turn_deg(t_in, t_out) > 8.0 else KIND_NODE
            nodes.append((s.end()[0], s.end()[1], kind))
            if isinstance(s, LineSeg):
                m = (s.p0 + s.p1) / 2
                mids.append((m[0], m[1]))
            elif isinstance(s, EllipseSeg):
                if s.is_full():
                    if li > 0:
                        centers.append((s.c[0], s.c[1]))
                else:
                    m = s.point((s.t0 + s.t1) / 2)[0]
                    mids.append((m[0], m[1]))
                    if li > 0:
                        centers.append((s.c[0], s.c[1]))
        if len(segs) == 1 and isinstance(segs[0], EllipseSeg) and segs[0].is_full() and li == 0:
            pass
    b = part.outer.bbox
    data = {"nodes": nodes, "mids": np.array(mids, float).reshape(-1, 2), "centers": np.array(centers, float).reshape(-1, 2),
            "chords": np.array(chords, float).reshape(-1, 4), "center": ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)}
    _CACHE[id(part)] = (part, data)
    return data


class SheetGeometry:
    """Все характерные точки и хорды листа в координатах листа (мм)."""

    def __init__(self, sheet):
        pts, kinds, chords = [], [], []
        for p in sheet.placed:
            d = _local(p.part)
            if d["nodes"]:
                xy = apply_mat(p.matrix, np.array([[n[0], n[1]] for n in d["nodes"]]))
                pts.append(xy)
                kinds += [n[2] for n in d["nodes"]]
            for key, kind in (("mids", KIND_MID), ("centers", KIND_HOLE)):
                if len(d[key]):
                    pts.append(apply_mat(p.matrix, d[key]))
                    kinds += [kind] * len(d[key])
            pts.append(apply_mat(p.matrix, np.array([d["center"]])))
            kinds.append(KIND_CENTER)
            if len(d["chords"]):
                a = apply_mat(p.matrix, d["chords"][:, :2])
                b = apply_mat(p.matrix, d["chords"][:, 2:])
                chords.append(np.hstack([a, b]))
        W, H, m = sheet.width, sheet.height, sheet.margin
        corners = [(0, 0), (W, 0), (W, H), (0, H), (m, m), (W - m, m), (W - m, H - m), (m, H - m)]
        pts.append(np.array(corners, float))
        kinds += [KIND_SHEET] * 8
        edge = [(0, 0, W, 0), (W, 0, W, H), (W, H, 0, H), (0, H, 0, 0),
                (m, m, W - m, m), (W - m, m, W - m, H - m), (W - m, H - m, m, H - m), (m, H - m, m, m)]
        chords.append(np.array(edge, float))
        self.pts = np.vstack(pts) if pts else np.zeros((0, 2))
        self.kinds = kinds
        self.chords = np.vstack(chords)


def guide_line(g):
    """(точка, единичное направление) вспомогательной линии."""
    if g[0] == "v":
        return np.array([g[1], 0.0]), np.array([0.0, 1.0])
    if g[0] == "h":
        return np.array([0.0, g[1]]), np.array([1.0, 0.0])
    a = math.radians(g[3])
    return np.array([g[1], g[2]]), np.array([math.cos(a), math.sin(a)])


def _line_line(p, d, q, e):
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-9:
        return None
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return p + d * t


def _line_seg(p, d, a, b):
    e = b - a
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-9:
        return None
    t = ((a[0] - p[0]) * e[1] - (a[1] - p[1]) * e[0]) / den
    u = ((a[0] - p[0]) * d[1] - (a[1] - p[1]) * d[0]) / den
    return p + d * t if -1e-9 <= u <= 1 + 1e-9 else None


def _seg_seg(a, b, c, d):
    e, f = b - a, d - c
    den = e[0] * f[1] - e[1] * f[0]
    if abs(den) < 1e-9:
        return None
    t = ((c[0] - a[0]) * f[1] - (c[1] - a[1]) * f[0]) / den
    u = ((c[0] - a[0]) * e[1] - (c[1] - a[1]) * e[0]) / den
    return a + e * t if (1e-9 < t < 1 - 1e-9 and 1e-9 < u < 1 - 1e-9) else None


def nearest_chord(geo: SheetGeometry, pt, radius: float):
    """Ближайшая к точке хорда (линия контура) в пределах radius: (расстояние, точка проекции, угол 0..180°) или None."""
    c = geo.chords
    if not len(c):
        return None
    a, b = c[:, :2], c[:, 2:]
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(axis=1), 1e-12)
    t = np.clip(((np.asarray(pt) - a) * ab).sum(axis=1) / L2, 0.0, 1.0)
    proj = a + ab * t[:, None]
    d = np.hypot(*(proj - np.asarray(pt)).T)
    k = int(np.argmin(d))
    if d[k] > radius:
        return None
    ang = math.degrees(math.atan2(ab[k, 1], ab[k, 0])) % 180.0
    return float(d[k]), proj[k], ang


def nearest_snap(geo: SheetGeometry, pt, radius: float, guides=(), grid: float = 0.0):
    """Ближайшая точка привязки в пределах radius мм: (точка, тип) или None."""
    pt = np.asarray(pt, float)
    cands = []
    if len(geo.pts):
        d = np.hypot(*(geo.pts - pt).T)
        for k in np.nonzero(d <= radius)[0]:
            cands.append((float(d[k]), geo.pts[k], geo.kinds[k]))
    # пересечения: вспомогательные линии между собой и с хордами рядом, хорды между собой рядом
    lines = [guide_line(g) for g in guides]
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            x = _line_line(*lines[i], *lines[j])
            if x is not None and np.hypot(*(x - pt)) <= radius:
                cands.append((float(np.hypot(*(x - pt))), x, KIND_GX))
    c = geo.chords
    near = []
    if len(c):
        lo, hi = pt - radius, pt + radius
        mask = ~((np.maximum(c[:, 0], c[:, 2]) < lo[0]) | (np.minimum(c[:, 0], c[:, 2]) > hi[0]) |
                 (np.maximum(c[:, 1], c[:, 3]) < lo[1]) | (np.minimum(c[:, 1], c[:, 3]) > hi[1]))
        near = c[mask][:80]
    for p, dv in lines:
        for ch in near:
            x = _line_seg(p, dv, ch[:2], ch[2:])
            if x is not None and np.hypot(*(x - pt)) <= radius:
                cands.append((float(np.hypot(*(x - pt))), x, KIND_X))
    for i in range(len(near)):
        for j in range(i + 1, len(near)):
            x = _seg_seg(near[i, :2], near[i, 2:], near[j, :2], near[j, 2:])
            if x is not None and np.hypot(*(x - pt)) <= radius:
                cands.append((float(np.hypot(*(x - pt))), x, KIND_X))
    if grid > 0:
        g = np.array([round(pt[0] / grid) * grid, round(pt[1] / grid) * grid])
        dg = float(np.hypot(*(g - pt)))
        if dg <= radius:
            cands.append((dg, g, KIND_GRID))
    if not cands:
        return None
    best = min(cands, key=lambda t: t[0] + _PRIO[t[2]] * radius * 0.25)
    return best[1], best[2]


def clip_line(p, d, rect):
    """Отрезок прямой (точка p, направление d) внутри прямоугольника (x0, y0, x1, y1) или None."""
    t0, t1 = -1e12, 1e12
    for k, (lo, hi) in enumerate(((rect[0], rect[2]), (rect[1], rect[3]))):
        if abs(d[k]) < 1e-12:
            if p[k] < lo or p[k] > hi:
                return None
        else:
            a, b = (lo - p[k]) / d[k], (hi - p[k]) / d[k]
            t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
    if t0 > t1:
        return None
    return p + d * t0, p + d * t1
