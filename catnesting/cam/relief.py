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


@dataclass
class Relief:
    x0: float
    y0: float
    g: float
    H: np.ndarray            # (ny+1, nx+1): высота материала в узлах сетки; T — не тронуто
    T: float
    rat: object = None       # (ny+1,nx+1): расстояние до оси / радиус фрезы (min по проходам); ≤1 — внутри следа фрезы

    def height_at(self, P) -> np.ndarray:
        """Высота рельефа в точках P (m,2) (билинейно); вне области — T."""
        P = np.asarray(P, float).reshape(-1, 2)
        fx = (P[:, 0] - self.x0) / self.g
        fy = (P[:, 1] - self.y0) / self.g
        ny, nx = self.H.shape
        ok = (fx >= 0) & (fy >= 0) & (fx <= nx - 1) & (fy <= ny - 1)
        i = np.clip(np.floor(fx).astype(int), 0, nx - 2) if nx > 1 else np.zeros(len(P), int)
        j = np.clip(np.floor(fy).astype(int), 0, ny - 2) if ny > 1 else np.zeros(len(P), int)
        tx, ty = np.clip(fx - i, 0, 1), np.clip(fy - j, 0, 1)
        H = self.H
        i1, j1 = np.minimum(i + 1, nx - 1), np.minimum(j + 1, ny - 1)
        v = (H[j, i] * (1 - tx) + H[j, i1] * tx) * (1 - ty) + (H[j1, i] * (1 - tx) + H[j1, i1] * tx) * ty
        return np.where(ok, v, self.T)

    def quads(self, eps: float = 0.005) -> np.ndarray:
        """Четырёхугольники (n,4,3) поверхности там, где материал срезан; обход x0y0, x1y0, x1y1, x0y1."""
        H, T, g = self.H, self.T, self.g
        ny, nx = H.shape
        if nx < 2 or ny < 2:
            return np.zeros((0, 4, 3))
        a, b, c, d = H[:-1, :-1], H[:-1, 1:], H[1:, 1:], H[1:, :-1]
        cut = (np.minimum(np.minimum(a, b), np.minimum(c, d)) < T - eps)
        if self.rat is not None:                               # только внутри следа фрезы; вертикальные стенки выше — ступенчатое тело (solid)
            r = self.rat
            cut &= (r[:-1, :-1] + r[:-1, 1:] + r[1:, 1:] + r[1:, :-1]) / 4.0 <= 1.0
        jj, ii = np.nonzero(cut)
        if not len(jj):
            return np.zeros((0, 4, 3))
        X0, Y0 = self.x0 + ii * g, self.y0 + jj * g
        Q = np.empty((len(jj), 4, 3))
        Q[:, 0] = np.stack([X0, Y0, a[jj, ii]], 1)
        Q[:, 1] = np.stack([X0 + g, Y0, b[jj, ii]], 1)
        Q[:, 2] = np.stack([X0 + g, Y0 + g, c[jj, ii]], 1)
        Q[:, 3] = np.stack([X0, Y0 + g, d[jj, ii]], 1)
        return Q


def profile_passes(paths, thickness: float) -> list:
    """[(ломаная (n,2), z0, tool)] — проходы фасонных фрез на конечной глубине."""
    out = []
    for p in paths:
        if not p.enabled or not p.tool.is_profile:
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


def build_relief(width: float, height: float, thickness: float, paths, max_nodes: int = 1500000, progress=None):
    """Relief или None, если фасонных проходов нет."""
    from scipy.spatial import cKDTree
    T = float(thickness)
    passes = profile_passes(paths, T)
    if not passes:
        return None
    rr = [t.diameter / 2.0 for _, _, t in passes]
    x0 = max(min(float(q[:, 0].min()) - r for (q, _, _), r in zip(passes, rr)), 0.0)
    y0 = max(min(float(q[:, 1].min()) - r for (q, _, _), r in zip(passes, rr)), 0.0)
    x1 = min(max(float(q[:, 0].max()) + r for (q, _, _), r in zip(passes, rr)), width)
    y1 = min(max(float(q[:, 1].max()) + r for (q, _, _), r in zip(passes, rr)), height)
    if x1 <= x0 or y1 <= y0:
        return None
    g = max(0.25, math.sqrt((x1 - x0) * (y1 - y0) / max_nodes), min(rr) / 6.0)        # шаг ≈ радиус/6: канавка ~12 граней в ширину
    nx, ny = int(math.ceil((x1 - x0) / g)) + 1, int(math.ceil((y1 - y0) / g)) + 1
    H = np.full((ny, nx), T, np.float32)
    RAT = np.full((ny, nx), np.inf, np.float32)
    for k, (poly, z0, tool) in enumerate(passes):
        R = tool.diameter / 2.0
        pts = _densify(poly, g / 3.0)
        i0 = max(int(math.floor((pts[:, 0].min() - R - x0) / g)), 0)
        i1 = min(int(math.ceil((pts[:, 0].max() + R - x0) / g)) + 1, nx)
        j0 = max(int(math.floor((pts[:, 1].min() - R - y0) / g)), 0)
        j1 = min(int(math.ceil((pts[:, 1].max() + R - y0) / g)) + 1, ny)
        if i1 <= i0 or j1 <= j0:
            continue
        gx = x0 + np.arange(i0, i1) * g
        gy = y0 + np.arange(j0, j1) * g
        XX, YY = np.meshgrid(gx, gy)
        tree = cKDTree(pts)
        d, _ = tree.query(np.stack([XX.ravel(), YY.ravel()], 1), distance_upper_bound=R + 1e-6)
        d = d.reshape(XX.shape)
        fin = np.isfinite(d)
        h = np.where(fin, z0 + tool.profile_h(np.minimum(np.where(fin, d, 0.0), R)), np.inf)   # d>R: стенка цилиндра фрезы — отдельно (solid)
        sub = H[j0:j1, i0:i1]
        np.minimum(sub, np.where(np.isfinite(h), h, T).astype(np.float32), out=sub)
        rs = RAT[j0:j1, i0:i1]
        np.minimum(rs, np.where(fin, d / R, np.inf).astype(np.float32), out=rs)
        if progress:
            progress(k + 1, len(passes))
    np.clip(H, 0.0, T, out=H)
    return Relief(x0, y0, g, H, T, RAT)


def quad_normals(Q: np.ndarray) -> np.ndarray:
    """Единичные нормали граней (n,4,3), направленные вверх (по диагоналям четырёхугольника)."""
    n = np.cross(Q[:, 2] - Q[:, 0], Q[:, 3] - Q[:, 1])
    n *= np.where(n[:, 2:3] < 0, -1.0, 1.0)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
