"""Запасной (растровый) расчёт смещений контура — когда точное смещение (offset_loop) «схлопывается» целиком из‑за узкой
детали (паз уже фрезы, перемычка). Знаковое поле расстояний + изолинии (marching squares): каждая ветка области режется
до своего конца, а не обрывается вся выборка/гравировка. Точность ≈ 0,3 шага растра (0,1–0,3 мм) — для внутренних колец достаточно."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt

# рёбра клетки: 0=верх(T) 1=право(R) 2=низ(B) 3=лево(L); пары — какие рёбра соединяет отрезок изолинии
_T, _R, _B, _L = 0, 1, 2, 3
_CASES = {1: [(_L, _T)], 2: [(_T, _R)], 3: [(_L, _R)], 4: [(_R, _B)], 6: [(_T, _B)], 7: [(_L, _B)], 8: [(_B, _L)], 9: [(_T, _B)],
          11: [(_R, _B)], 12: [(_R, _L)], 13: [(_T, _R)], 14: [(_T, _L)]}


class Field:
    def __init__(self, pts, h: float | None = None, max_px: float = 3.0e6):
        p = np.asarray(pts, float)
        x0, y0 = p.min(axis=0)
        x1, y1 = p.max(axis=0)
        if h is None:
            h = max(0.1, float(np.sqrt(max((x1 - x0) * (y1 - y0), 1.0) / max_px)))
        self.h = h
        pad = 3
        self.x0, self.y0 = x0 - pad * h, y0 - pad * h
        nx = int((x1 - x0) / h) + 2 * pad + 2
        ny = int((y1 - y0) / h) + 2 * pad + 2
        img = Image.new("L", (nx, ny), 0)
        ImageDraw.Draw(img).polygon([((a - self.x0) / h, (b - self.y0) / h) for a, b in p], fill=1)
        m = np.asarray(img, bool)
        inside = distance_transform_edt(m) * h - 0.5 * h
        outside = distance_transform_edt(~m) * h - 0.5 * h
        self.F = np.where(m, inside, -outside)            # расстояние до границы: >0 внутри

    def loops(self, level: float, min_len: int = 4):
        """Замкнутые изолинии F = level → список контуров (n,2) в координатах чертежа."""
        F = self.F
        a, b, c, d = F[:-1, :-1], F[:-1, 1:], F[1:, 1:], F[1:, :-1]
        mask = (a >= level).astype(np.int8) | ((b >= level) << 1) | ((c >= level) << 2) | ((d >= level) << 3)
        ii, jj = np.nonzero((mask > 0) & (mask < 15))
        h, x0, y0 = self.h, self.x0, self.y0

        def edge_pt(e, i, j):
            if e == _T:
                v0, v1, x, y, dx, dy = F[i, j], F[i, j + 1], j, i, 1, 0
            elif e == _B:
                v0, v1, x, y, dx, dy = F[i + 1, j], F[i + 1, j + 1], j, i + 1, 1, 0
            elif e == _L:
                v0, v1, x, y, dx, dy = F[i, j], F[i + 1, j], j, i, 0, 1
            else:
                v0, v1, x, y, dx, dy = F[i, j + 1], F[i + 1, j + 1], j + 1, i, 0, 1
            t = (level - v0) / (v1 - v0) if v1 != v0 else 0.5
            return (x0 + (x + dx * t) * h, y0 + (y + dy * t) * h)

        def key(e, i, j):                                  # общий идентификатор ребра для соседних клеток
            if e == _T:
                return ("h", i, j)
            if e == _B:
                return ("h", i + 1, j)
            if e == _L:
                return ("v", i, j)
            return ("v", i, j + 1)

        segs = []
        for i, j in zip(ii.tolist(), jj.tolist()):
            m = int(mask[i, j])
            if m in (5, 10):
                cen = (F[i, j] + F[i, j + 1] + F[i + 1, j + 1] + F[i + 1, j]) / 4.0 >= level
                if m == 5:
                    pr = [(_L, _B), (_T, _R)] if cen else [(_L, _T), (_R, _B)]
                else:
                    pr = [(_L, _T), (_R, _B)] if cen else [(_T, _R), (_L, _B)]
            else:
                pr = _CASES[m]
            for e1, e2 in pr:
                segs.append((key(e1, i, j), key(e2, i, j), edge_pt(e1, i, j), edge_pt(e2, i, j)))
        nb: dict = {}
        for k, s in enumerate(segs):
            nb.setdefault(s[0], []).append(k)
            nb.setdefault(s[1], []).append(k)
        used = [False] * len(segs)
        out = []
        for k0 in range(len(segs)):
            if used[k0]:
                continue
            used[k0] = True
            pts = [segs[k0][2], segs[k0][3]]
            end = segs[k0][1]
            start = segs[k0][0]
            while end != start:
                nxt = next((k for k in nb.get(end, []) if not used[k]), None)
                if nxt is None:
                    break
                used[nxt] = True
                s = segs[nxt]
                if s[0] == end:
                    pts.append(s[3])
                    end = s[1]
                else:
                    pts.append(s[2])
                    end = s[0]
            if len(pts) >= min_len:
                arr = np.array(pts[:-1] if end == start else pts, float)
                out.append(_thin(arr, 0.02))
        return out


def _thin(q: np.ndarray, tol: float) -> np.ndarray:
    """Убрать почти коллинеарные вершины (след растра), сохраняя форму с допуском tol."""
    if len(q) < 8:
        return q
    keep = [0]
    for i in range(1, len(q) - 1):
        a, b, c = q[keep[-1]], q[i], q[i + 1]
        ab, ac = c - a, b - a
        L = float(np.hypot(*ab))
        if L < 1e-9 or abs(ab[0] * ac[1] - ab[1] * ac[0]) / L > tol or float(np.hypot(*ac)) > 6.0:
            keep.append(i)
    keep.append(len(q) - 1)
    return q[keep]


def _inside(poly: np.ndarray, p) -> bool:
    x, y = p
    n = len(poly)
    c = False
    j = n - 1
    for i in range(n):
        xi, yi, xj, yj = poly[i][0], poly[i][1], poly[j][0], poly[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-18) + xi:
            c = not c
        j = i
    return c


def level_rings(pts, levels, field: Field | None = None):
    """Кольца на заданных расстояниях от границы, в порядке обхода «ветка за веткой» (родитель → потомки).
    -> [(loop, level_index, lift)] ; lift=True — переход к кольцу не из родителя (перед ним фрезу надо поднять)."""
    fld = field or Field(pts)
    per = []
    for L in levels:
        lp = fld.loops(L)
        if not lp:
            break
        per.append(lp)
    parent: dict = {}
    for k in range(1, len(per)):
        for ci, c in enumerate(per[k]):
            parent[(k, ci)] = next((pi for pi, pl in enumerate(per[k - 1]) if _inside(pl, c[0])), None)
    children: dict = {}
    for (k, ci), pi in parent.items():
        children.setdefault((k - 1, pi), []).append((k, ci))
    out = []
    prev = None

    def walk(node):
        nonlocal prev
        k, ci = node
        out.append((per[k][ci], k, prev is not None and prev != (k - 1, parent.get(node))))
        prev = node
        for ch in children.get(node, []):
            walk(ch)

    import sys
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 3000))
    for ci in range(len(per[0]) if per else 0):
        walk((0, ci))
    return out
