"""Рулетка: привязки для замера расстояния между точками. Без Qt.

2D — вершины контуров, середины сегментов, ближайшая точка ребра, углы листа.
3D — как в 3ds Max: вершины, середины рёбер, рёбра, затем поверхности (верх плиты и дно выборок)."""
from __future__ import annotations

import math

import numpy as np


def inside(poly: np.ndarray, x: float, y: float) -> bool:
    """Точка внутри многоугольника (чётность пересечений луча)."""
    if len(poly) < 3:
        return False
    px, py = poly[:, 0], poly[:, 1]
    qx, qy = np.roll(px, -1), np.roll(py, -1)
    cond = (py > y) != (qy > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = px + (y - py) * (qx - px) / (qy - py)
    return bool(np.count_nonzero(cond & (x < xi)) % 2)


def _nearest_on_segments(A: np.ndarray, B: np.ndarray, q: np.ndarray):
    """Ближайшая точка отрезков A→B к точке q (любая размерность). -> (индекс, t, расстояние)."""
    AB = B - A
    L2 = np.maximum((AB ** 2).sum(1), 1e-18)
    t = np.clip(((q - A) * AB).sum(1) / L2, 0.0, 1.0)
    P = A + t[:, None] * AB
    d = np.sqrt(((P - q) ** 2).sum(1))
    i = int(d.argmin())
    return i, float(t[i]), float(d[i])


# ------------------------------------------------------------------ 2D
def snap2d(polys, x: float, y: float, tol: float, extra=()):
    """Привязка в плоскости. polys — замкнутые контуры [(N,2)], extra — прочие точки (углы листа). -> ((x, y), вид) или None."""
    q = np.array([x, y], float)
    best = None
    for kind, pts in (("вершина", [p for poly in polys for p in poly] + list(extra)),):
        if not pts:
            continue
        P = np.asarray(pts, float)
        d = np.hypot(*(P - q).T)
        i = int(d.argmin())
        if d[i] <= tol:
            return (float(P[i, 0]), float(P[i, 1])), kind
    mids, edges = [], []
    for poly in polys:
        if len(poly) < 2:
            continue
        B = np.roll(poly, -1, axis=0)
        mids.append((poly + B) / 2.0)
        edges.append((poly, B))
    if mids:
        M = np.vstack(mids)
        d = np.hypot(*(M - q).T)
        i = int(d.argmin())
        if d[i] <= tol:
            return (float(M[i, 0]), float(M[i, 1])), "середина"
        for A, B in edges:
            i, t, dist = _nearest_on_segments(A, B, q)
            if dist <= tol and (best is None or dist < best[0]):
                p = A[i] + t * (B[i] - A[i])
                best = (dist, (float(p[0]), float(p[1])))
    return (best[1], "ребро") if best else None


# ------------------------------------------------------------------ 3D
class Snap3D:
    """Узлы и рёбра твёрдой модели для привязки. levels: [(z, [loops (N,2) в координатах сцены])], rect (4,2) — контур плиты."""

    def __init__(self, levels, rect: np.ndarray, T: float, cap: int = 40000):
        self.T = float(T)
        self.rect = np.asarray(rect, float)
        self.levels = [(float(z), [np.asarray(q, float) for q in loops]) for z, loops in levels]
        V, EA, EB = [], [], []

        def ring(q, z):
            n = len(q)
            if n < 2:
                return
            P = np.column_stack([q, np.full(n, z)])
            V.append(P)
            EA.append(P)
            EB.append(np.roll(P, -1, axis=0))

        def posts(q, z0, z1):
            n = len(q)
            EA.append(np.column_stack([q, np.full(n, z0)]))
            EB.append(np.column_stack([q, np.full(n, z1)]))

        ring(self.rect, 0.0)
        ring(self.rect, self.T)
        posts(self.rect, 0.0, self.T)
        for z, loops in self.levels:
            for q in loops:
                if z > 0.01:
                    ring(q, z)
                if z < self.T - 0.01:
                    ring(q, self.T)
                    posts(q, z, self.T)
        self.V = np.vstack(V) if V else np.zeros((0, 3))
        self.A = np.vstack(EA) if EA else np.zeros((0, 3))
        self.B = np.vstack(EB) if EB else np.zeros((0, 3))
        if len(self.A) > cap:                              # очень густая модель — берём каждый k-й ребро
            k = int(math.ceil(len(self.A) / cap))
            self.A, self.B = self.A[::k], self.B[::k]
        if len(self.V) > cap:
            self.V = self.V[:: int(math.ceil(len(self.V) / cap))]
        self.M = (self.A + self.B) / 2.0

    def floor_at(self, x: float, y: float) -> float:
        """Высота поверхности в точке: самый низкий уровень, область которого содержит точку, иначе верх плиты."""
        for z, loops in self.levels:
            if z <= 0.01:
                n = sum(1 for q in loops if inside(q, x, y))
            else:
                n = sum(1 for q in loops if inside(q, x, y))
            if n % 2 == 1:
                return z
        return self.T

    def pick(self, sx: float, sy: float, proj, unproj, tol: float):
        """Точка под курсором: вершина → середина ребра → ребро → поверхность. proj(X,Y,Z) -> (sx, sy, глубина), векторно;
        unproj(sx, sy, Z) -> (X, Y, глубина) или None. -> (xyz, вид) или None."""
        s = np.array([sx, sy], float)
        if len(self.V):
            px, py, _ = proj(self.V[:, 0], self.V[:, 1], self.V[:, 2])
            d = np.hypot(px - sx, py - sy)
            i = int(d.argmin())
            if d[i] <= tol:
                return self.V[i].copy(), "вершина"
        if len(self.M):
            px, py, _ = proj(self.M[:, 0], self.M[:, 1], self.M[:, 2])
            d = np.hypot(px - sx, py - sy)
            i = int(d.argmin())
            if d[i] <= tol:
                return self.M[i].copy(), "середина ребра"
        if len(self.A):
            ax, ay, _ = proj(self.A[:, 0], self.A[:, 1], self.A[:, 2])
            bx, by, _ = proj(self.B[:, 0], self.B[:, 1], self.B[:, 2])
            i, t, d = _nearest_on_segments(np.column_stack([ax, ay]), np.column_stack([bx, by]), s)
            if d <= tol * 0.8:
                return self.A[i] + t * (self.B[i] - self.A[i]), "ребро"
        best = None                                       # поверхность: ближайшая к камере из подходящих плоскостей
        for z in sorted({self.T, *[lv[0] for lv in self.levels]}):
            r = unproj(sx, sy, z)
            if r is None:
                continue
            X, Y, depth = r
            if abs(self.floor_at(X, Y) - z) > 0.011:
                continue
            if z >= self.T - 0.011 and not inside(self.rect, X, Y):
                continue
            if best is None or depth < best[0]:
                best = (depth, np.array([X, Y, z]))
        return (best[1], "поверхность") if best else None
