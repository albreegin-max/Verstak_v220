"""Гравировка рельефа: фреза идёт как по выборке, но с учётом высот карты. Растровые проходы (чернов + чистовой) с компенсацией
формы фрезы (шар/конус/фасонная — по её профилю). Без Qt."""
from __future__ import annotations

import numpy as np

from .post import Move


def tip_surface(hm, tool, allowance: float = 0.0) -> np.ndarray:
    """Z кончика фрезы (≤0), при котором фреза касается поверхности рельефа: max по пятну фрезы (поверхность − высота фрезы над кончиком)."""
    from scipy.ndimage import grey_dilation
    R = tool.diameter / 2.0
    k = max(int(np.ceil(R / hm.step)), 1)
    u = np.arange(-k, k + 1) * hm.step
    rho = np.hypot(*np.meshgrid(u, u))
    foot = rho <= R + 1e-9
    hh = tool.profile_h(rho) if tool.is_profile else np.zeros_like(rho)
    hh = np.where(foot & np.isfinite(hh), hh, 0.0)
    surf = -hm.depth.astype(np.float64)
    surf = np.where(hm.mask, surf, 0.0)
    z = grey_dilation(surf, footprint=foot, structure=-hh, mode="nearest")
    return z + allowance


def _line_runs(zrow, ok):
    """Непрерывные отрезки строки, где можно резать."""
    runs, s = [], None
    for i, v in enumerate(ok):
        if v and s is None:
            s = i
        elif not v and s is not None:
            runs.append((s, i - 1))
            s = None
    if s is not None:
        runs.append((s, len(ok) - 1))
    return runs


def _simplify(xs, zs, tol=0.02):
    """Убрать точки, лежащие на прямой в (x, z) в пределах tol."""
    keep = [0]
    for i in range(1, len(xs) - 1):
        a = keep[-1]
        if np.max(np.abs(np.interp(xs[a:i + 2], [xs[a], xs[i + 1]], [zs[a], zs[i + 1]]) - zs[a:i + 2])) > tol:
            keep.append(i)
    keep.append(len(xs) - 1)
    return keep


def relief_moves(hm, tool, cs, allowance: float = 0.0, finish_step: float = 0.0, rough_step: float = 0.0,
                 rough: bool = True, xf=None, vertical: bool = False) -> list[Move]:
    """Список движений. xf(x, y) -> (X, Y) переводит координаты эскиза в координаты программы (раскладка + станок)."""
    tip = tip_surface(hm, tool)
    D = tool.diameter
    fs = finish_step if finish_step > 0 else max(0.15, min(D * 0.1, 1.0))
    rs = rough_step if rough_step > 0 else max(fs, min(D * 0.5, tool.step_over if tool.step_over > 0 else D * 0.5))
    ok_all = hm.mask & (tip < -1e-3)
    if not ok_all.any():
        return []
    xs, ys = hm.xs(), hm.ys()
    T = (lambda x, y: xf(x, y)) if xf else (lambda x, y: (x, y))
    mv: list[Move] = [Move("rapid", z=cs.home_z)]

    def passes_at(z_floor, spacing, allow, zmin_levels):
        out = []
        rows = np.arange(0, hm.depth.shape[0], max(int(round(spacing / hm.step)), 1))
        zt = np.maximum(tip + allow, z_floor)
        ok = hm.mask & (tip < -1e-3) & (zt < -1e-3)
        for n, iy in enumerate(rows):
            for a, b in _line_runs(None, ok[iy]):
                idx = np.arange(a, b + 1)
                if n % 2:
                    idx = idx[::-1]
                out.append((iy, idx, zt[iy, idx]))
        return out

    def emit(items):
        last = None
        for iy, idx, zz in items:
            xx = xs[idx]
            keep = _simplify(xx, zz)
            px, pz = xx[keep], zz[keep]
            y = ys[iy]
            X0, Y0 = T(float(px[0]), float(y))
            if last is None or np.hypot(X0 - last[0], Y0 - last[1]) > 2.5 * D:
                mv.append(Move("rapid", z=cs.clearance))
                mv.append(Move("rapid", x=X0, y=Y0))
                mv.append(Move("feed", z=float(pz[0]), f=cs.plunge_feed))
            else:
                mv.append(Move("feed", x=X0, y=Y0, f=cs.feed))
                mv.append(Move("feed", z=float(pz[0]), f=cs.plunge_feed))
            for x, z in zip(px[1:], pz[1:]):
                X, Y = T(float(x), float(y))
                mv.append(Move("feed", x=X, y=Y, z=float(z), f=cs.feed))
            last = (X, Y) if len(px) > 1 else (X0, Y0)
        mv.append(Move("rapid", z=cs.clearance))

    if rough:
        deepest = float(-tip[ok_all].min())
        n = max(int(np.ceil(deepest / max(cs.max_step, 0.5))), 1)
        for k in range(1, n):
            emit(passes_at(-deepest * k / n, rs, max(allowance, 0.0) + 0.3, None))
        emit(passes_at(-1e9, rs, max(allowance, 0.0) + 0.3, None)) if n >= 1 else None
    emit(passes_at(-1e9, fs, allowance, None))
    mv.append(Move("rapid", z=cs.home_z))
    return mv
