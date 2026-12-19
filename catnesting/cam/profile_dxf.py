"""Профиль своей фасонной фрезы из DXF. Без Qt.

Чертёж: сечение режущей части в плоскости оси. Ось фрезы — вертикаль X = 0, кончик — Y = 0 (если чертёж ниже или выше —
сдвигаем по самой нижней точке). Можно нарисовать одну сторону или оба; незамкнутой линией или замкнутым контуром сечения.
Результат: список [ρ, h] — радиус от оси и высота над кончиком, вдоль линии."""
from __future__ import annotations

import numpy as np

from ..formats.dxf_reader import read_dxf


def _chain(polys):
    """Склеить ломаные в одну цепочку (жадно по ближайшим концам), начиная с конца, ближайшего к кончику (низ, ближе к оси)."""
    polys = [np.asarray(p, float) for p in polys if len(p) >= 2]
    if not polys:
        return np.zeros((0, 2))
    if len(polys) == 1:
        return polys[0]
    ends = [(i, e) for i, p in enumerate(polys) for e in (0, 1)]
    start_i, start_e = min(ends, key=lambda ie: (polys[ie[0]][0 if ie[1] == 0 else -1][1], abs(polys[ie[0]][0 if ie[1] == 0 else -1][0])))
    cur = polys.pop(start_i)
    out = cur if start_e == 0 else cur[::-1]
    while polys:
        tail = out[-1]
        best, bd, brev = None, 1e18, False
        for k, p in enumerate(polys):
            for rev, q in ((False, p[0]), (True, p[-1])):
                d = float(np.hypot(*(q - tail)))
                if d < bd:
                    best, bd, brev = k, d, rev
        p = polys.pop(best)
        out = np.vstack([out, p[::-1] if brev else p])
    return out


def fold(pts: np.ndarray) -> np.ndarray:
    """Сложить профиль по оси: ρ = |x|. Отрезки, пересекающие ось, режутся в точке пересечения."""
    out = [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        if (a[0] < 0 < b[0]) or (a[0] > 0 > b[0]):
            t = a[0] / (a[0] - b[0])
            out.append(a + t * (b - a))
        out.append(b)
    q = np.array(out, float)
    q[:, 0] = np.abs(q[:, 0])
    return q


def profile_from_polylines(polys, tol: float = 1e-3) -> list:
    pts = _chain(polys)
    if len(pts) < 2:
        raise ValueError("В чертеже не нашлось линий профиля.")
    q = fold(pts)
    q[:, 1] -= q[:, 1].min()                         # кончик — на нуле
    if q[:, 0].max() < 0.05:
        raise ValueError("Профиль лежит на оси: нарисуйте сечение с шириной (X) от оси фрезы.")
    # убрать повторные точки подряд
    keep = [0] + [i for i in range(1, len(q)) if float(np.hypot(*(q[i] - q[i - 1]))) > tol]
    q = q[keep]
    return [[round(float(r), 4), round(float(h), 4)] for r, h in q]


def profile_from_dxf(path: str) -> list:
    raw = read_dxf(path)
    polys = []
    for p in raw.paths:
        pts = []
        for s in p.segments:
            f = np.asarray(s.flatten(0.02), float)
            pts += list(f) if not pts else list(f[1:])
        if len(pts) >= 2:
            polys.append(np.array(pts))
    return profile_from_polylines(polys)


# ------------------------------------------------------------------ огибающая профиля
def envelope(profile, n: int = 400):
    """Нижняя огибающая: (ρ-сетка, h(ρ)) — высота режущей поверхности над кончиком на каждом радиусе (inf вне профиля)."""
    P = np.asarray(profile, float)
    R = float(P[:, 0].max())
    grid = np.linspace(0.0, R, n + 1)
    h = np.full(n + 1, np.inf)
    for a, b in zip(P[:-1], P[1:]):
        lo, hi = min(a[0], b[0]), max(a[0], b[0])
        m = (grid >= lo - 1e-9) & (grid <= hi + 1e-9)
        if not m.any():
            continue
        if hi - lo < 1e-9:
            hh = np.full(m.sum(), min(a[1], b[1]))
        else:
            t = (grid[m] - a[0]) / (b[0] - a[0])
            hh = a[1] + t * (b[1] - a[1])
        h[m] = np.minimum(h[m], hh)
    return grid, h
