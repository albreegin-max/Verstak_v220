"""Симуляция обработки (карта высот): из плиты вычитается пятно контакта фрезы вдоль траекторий. Только numpy."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .toolpath import contour_moves


@dataclass
class Sim:
    h: np.ndarray            # высота оставшегося материала над столом, мм; строка j ↔ y = (j+0.5)/s листа, столбец i ↔ x
    s: float                 # пикселей на мм
    width: float
    height: float
    thickness: float


def _stamp(h: np.ndarray, s: float, thick: float, x0, y0, x1, y1, z0, z1, r, dz: float = 0.0, prof=None) -> None:
    """Капсула (фреза радиуса r, идущая из точки 0 в точку 1 с наклоном по z) срезает материал до высоты кончика."""
    if min(z0, z1) + dz >= -1e-6:
        return                                                          # фреза над плитой
    H, W = h.shape
    ix0 = max(0, int((min(x0, x1) - r) * s) - 1)
    ix1 = min(W, int((max(x0, x1) + r) * s) + 2)
    iy0 = max(0, int((min(y0, y1) - r) * s) - 1)
    iy1 = min(H, int((max(y0, y1) + r) * s) + 2)
    if ix1 <= ix0 or iy1 <= iy0:
        return
    xs = (np.arange(ix0, ix1) + 0.5) / s
    ys = (np.arange(iy0, iy1) + 0.5) / s
    X, Y = np.meshgrid(xs, ys)
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = np.clip(((X - x0) * dx + (Y - y0) * dy) / L2, 0.0, 1.0) if L2 > 1e-12 else np.zeros_like(X)
    d2 = (X - (x0 + t * dx)) ** 2 + (Y - (y0 + t * dy)) ** 2
    lvl = np.maximum(thick + dz + (z0 + (z1 - z0) * t), 0.0) if L2 > 1e-12 else np.full_like(X, max(thick + dz + min(z0, z1), 0.0))
    sub = h[iy0:iy1, ix0:ix1]
    if prof is not None:                                                # фасонная: высота материала растёт по профилю фрезы
        lvl = lvl + prof(np.sqrt(d2))
    np.minimum(sub, np.where(d2 <= r * r, lvl, np.inf), out=sub)


def _walk(h, s, thick, moves, r, chunk=25.0, prof=None):
    x = y = 0.0
    z = 50.0
    for m in moves:
        nx = x if m.x is None else m.x
        ny = y if m.y is None else m.y
        nz = z if m.z is None else m.z
        if m.kind == "feed":
            L = math.hypot(nx - x, ny - y)
            n = max(1, int(L // chunk) + 1)
            for k in range(n):
                a, b = k / n, (k + 1) / n
                _stamp(h, s, thick, x + (nx - x) * a, y + (ny - y) * a, x + (nx - x) * b, y + (ny - y) * b,
                       z + (nz - z) * a, z + (nz - z) * b, r, 0.0, prof)
        x, y, z = nx, ny, nz


def path_moves(p):
    """Рабочие ходы траектории для симуляции (дуги заменены ломаной)."""
    from .paths import drill_moves
    cs = p.cam_settings(arcs=False)
    if p.op == "drill" and p.center_drill:
        return drill_moves(p, cs, p.loop.center)
    if p.op == "engrave":
        from .paths import engrave_moves
        return engrave_moves(p, p.contours(None), cs)
    mv = []
    for q in p.contours(None):
        mv += contour_moves([(q, True)], cs)
    return mv


def simulate(width: float, height: float, thickness: float, paths: list, max_px: int = 1200, progress=None) -> Sim:
    s = min(1.0, max_px / max(width, height, 1.0))
    h = np.full((max(1, int(height * s)), max(1, int(width * s))), float(thickness), np.float32)
    ps = [p for p in paths if p.enabled]
    for k, p in enumerate(ps):
        _walk(h, s, thickness, path_moves(p), p.tool.diameter / 2.0, prof=p.tool.profile_h if p.tool.is_profile else None)
        if progress:
            progress(k + 1, len(ps))
    return Sim(h, s, float(width), float(height), float(thickness))


def slice_levels(sim: Sim, step_mm: float, quant: float = 0.5, cap: int = 40) -> list[float]:
    """Высоты срезов для послойной отрисовки: равномерные + реальные уровни дна выборок (округлены)."""
    t = sim.thickness
    n = max(2, min(cap, int(math.ceil(t / max(step_mm, 0.2)))))
    lv = {round(t * k / n, 2) for k in range(0, n + 1)}
    sample = sim.h[::4, ::4]
    q = np.unique(np.round(sample[(sample > 0.05) & (sample < t - 0.05)] / quant) * quant)
    lv |= {round(float(v), 2) for v in q[:cap]}
    lv.add(round(t, 2))
    out = sorted(lv)
    if len(out) > cap + 10:                              # слишком много уровней — оставляем равномерно
        idx = np.linspace(0, len(out) - 1, cap + 10).astype(int)
        out = sorted({out[i] for i in idx} | {round(t, 2)})
    return out
