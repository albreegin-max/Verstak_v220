"""Рельеф от фасонных фрез (V-образная, шаровая, радиусная, по профилю).

Остаток материала в точке (x,y) = min(T, min по проходам [z0 + h(d)]), где d — расстояние до оси прохода,
h(ρ) — высота поверхности фрезы над кончиком (Tool.profile_h). Поле расстояния даёт гладкий скошенный профиль
вдоль траектории и естественное скругление на углах (радиус — по профилю фрезы), без «ламелей» и шипов.
Модуль не зависит от Qt.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .sim import path_moves


TS = 64      # размер плитки в ячейках сетки


@dataclass
class _Pass:
    tree: object
    z0: float
    tool: object
    R: float
    bbox: tuple


class Relief:
    """Поле высоты материала от фасонных проходов; считается по запросу, сетка — плитками (память ~ длине реза)."""

    def __init__(self, T: float, g: float, passes: list, tiles: set):
        self.T, self.g, self.passes, self.tiles = float(T), float(g), passes, tiles
        self._rmin = max(min((ps.R for ps in passes), default=1.0), 1e-6)

    def eval(self, P, box=None):
        """(z, rat): высота материала и расстояние до оси / радиус (min по проходам) в точках P (m,2)."""
        P = np.asarray(P, float).reshape(-1, 2)
        z = np.full(len(P), self.T)
        rat = np.full(len(P), np.inf)
        for ps in self.passes:
            if box is not None and (box[0] > ps.bbox[2] or box[2] < ps.bbox[0] or box[1] > ps.bbox[3] or box[3] < ps.bbox[1]):
                continue
            d, _ = ps.tree.query(P, distance_upper_bound=ps.R + 1e-6)
            fin = np.isfinite(d)
            if not fin.any():
                continue
            h = ps.z0 + ps.tool.profile_h(np.minimum(np.where(fin, d, 0.0), ps.R))     # d>R: стенка корпуса фрезы — в solid
            z = np.minimum(z, np.where(fin & np.isfinite(h), h, self.T))
            rat = np.minimum(rat, np.where(fin, d / ps.R, np.inf))
        return np.clip(z, 0.0, self.T), rat

    def height_at(self, P) -> np.ndarray:
        return self.eval(P)[0]

    @property
    def zmin(self) -> float:
        zs = [ps.z0 for ps in self.passes]
        return min(zs) if zs else self.T

    def quads(self, stride: int = 1, eps: float = 0.005) -> np.ndarray:
        """Четырёхугольники (n,4,3) скоса профиля внутри следа фрезы; stride>1 — грубая версия (для вращения вида)."""
        T, h = self.T, self.g * stride
        n = TS // stride
        out = []
        for ti, tj in sorted(self.tiles):
            x = (ti * TS + np.arange(n + 1) * stride) * self.g
            y = (tj * TS + np.arange(n + 1) * stride) * self.g
            XX, YY = np.meshgrid(x, y)
            box = (x[0], y[0], x[-1], y[-1])
            z, rat = self.eval(np.stack([XX.ravel(), YY.ravel()], 1), box)
            z, rat = z.reshape(XX.shape), rat.reshape(XX.shape)
            a, b, c, d = z[:-1, :-1], z[:-1, 1:], z[1:, 1:], z[1:, :-1]
            ra, rb, rc, rd = rat[:-1, :-1], rat[:-1, 1:], rat[1:, 1:], rat[1:, :-1]
            thru = np.maximum(np.maximum(a, b), np.maximum(c, d)) <= 0.01            # ячейка насквозь (материала нет)
            tp = np.pad(thru, 1, constant_values=True)
            wide = thru.copy()                                                    # «окно» — только широкое: узкая щель (кончик шара/V) остаётся поверхностью
            for dj in (-1, 0, 1):
                for di in (-1, 0, 1):
                    wide &= tp[1 + dj:1 + dj + thru.shape[0], 1 + di:1 + di + thru.shape[1]]
            cut = ((np.minimum(np.minimum(a, b), np.minimum(c, d)) < T - eps) & ~wide
                   & ((ra + rb + rc + rd) / 4.0 <= 1.0 + 2.5 * h / self._rmin))
            jj, ii = np.nonzero(cut)
            if not len(jj):
                continue
            Q = np.empty((len(jj), 4, 3))
            Q[:, 0] = np.stack([x[ii], y[jj], a[jj, ii]], 1)
            Q[:, 1] = np.stack([x[ii] + h, y[jj], b[jj, ii]], 1)
            Q[:, 2] = np.stack([x[ii] + h, y[jj] + h, c[jj, ii]], 1)
            Q[:, 3] = np.stack([x[ii], y[jj] + h, d[jj, ii]], 1)
            out.append(Q)
        return np.concatenate(out) if out else np.zeros((0, 4, 3))


def profile_passes(paths, thickness: float) -> list:
    """[(ломаная (n,2), z0, tool)] — проходы фасонных фрез на конечной глубине."""
    out = []
    for p in paths:
        if not p.enabled or not p.tool.is_profile:
            continue
        if p.op == "engrave":                                   # каждое кольцо — отдельный проход на своей глубине
            for q, z in zip(p.contours(None), p.ring_depths()):
                if z >= 0.02:
                    out.append((np.vstack([q, q[:1]]), max(thickness - z, 0.0), p.tool))
            continue
        moves = path_moves(p)
        zs = [m.z for m in moves if m.kind == "feed" and m.z is not None]
        if not zs:
            continue
        zmin = min(zs)
        z0 = max(thickness + zmin, 0.0)
        x = y = 0.0
        z = 50.0
        poly = []
        for m in moves:
            nx = x if m.x is None else m.x
            ny = y if m.y is None else m.y
            nz = z if m.z is None else m.z
            if m.kind == "feed" and max(z, nz) <= zmin + 0.05:
                if poly and abs(poly[-1][0] - x) < 1e-6 and abs(poly[-1][1] - y) < 1e-6:
                    poly.append((nx, ny))
                else:
                    if poly:
                        out.append((np.array(poly), z0, p.tool))
                    poly = [(x, y), (nx, ny)]
            x, y, z = nx, ny, nz
        if poly:
            out.append((np.array(poly), z0, p.tool))
    return out


def _densify(pts: np.ndarray, step: float) -> np.ndarray:
    if len(pts) == 1:
        return pts
    res = [pts[0:1]]
    for a, b in zip(pts[:-1], pts[1:]):
        L = float(np.hypot(*(b - a)))
        n = max(1, int(math.ceil(L / step)))
        t = (np.arange(1, n + 1) / n)[:, None]
        res.append(a + (b - a) * t)
    return np.vstack(res)


def build_relief(width: float, height: float, thickness: float, paths, budget: int = 400000, progress=None):
    """Relief или None, если фасонных проходов нет. budget — желаемое число граней (шаг сетки подбирается под него)."""
    from scipy.spatial import cKDTree
    T = float(thickness)
    raw = profile_passes(paths, T)
    if not raw:
        return None
    rmin = min(t.diameter / 2.0 for _, _, t in raw)
    area = 0.0
    for q, _, t in raw:
        area += float(np.hypot(*np.diff(q, axis=0).T).sum()) * t.diameter + math.pi * (t.diameter / 2.0) ** 2
    g = min(max(math.sqrt(max(area, 1.0) / budget), 0.15), max(rmin / 5.0, 0.15))
    g = math.ceil(g * 50) / 50.0
    passes, tiles = [], set()
    ts = TS * g
    for k, (poly, z0, tool) in enumerate(raw):
        R = tool.diameter / 2.0
        pts = _densify(poly, min(g, R) / 2.0)
        passes.append(_Pass(cKDTree(pts), z0, tool, R,
                            (pts[:, 0].min() - R, pts[:, 1].min() - R, pts[:, 0].max() + R, pts[:, 1].max() + R)))
        ij = np.unique(np.floor(pts / ts).astype(int), axis=0)
        r = int(math.ceil(R / ts))
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1):
                tiles.update(map(tuple, (ij + [di, dj]).tolist()))
        if progress:
            progress(k + 1, len(raw))
    lim_x, lim_y = int(math.ceil(width / ts)), int(math.ceil(height / ts))
    tiles = {t for t in tiles if 0 <= t[0] < lim_x and 0 <= t[1] < lim_y}
    return Relief(T, g, passes, tiles)


def quad_normals(Q: np.ndarray) -> np.ndarray:
    """Единичные нормали граней (n,4,3), направленные вверх (по диагоналям четырёхугольника)."""
    n = np.cross(Q[:, 2] - Q[:, 0], Q[:, 3] - Q[:, 1])
    n *= np.where(n[:, 2:3] < 0, -1.0, 1.0)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
