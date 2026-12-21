"""Гравировка V-образной фрезой (V-carve): острые углы, глубина сама подстраивается под ширину области.

Метод: внутренние смещения контура (с острыми углами на выпуклых вершинах). Кольцо на расстоянии d от границы режется на глубине
z = (d − r0)/tg(α/2), где r0 — полуширина плоского кончика: край фрезы на поверхности ровно касается границы, стенка получается
плоскостью, углы — острыми рёбрами по биссектрисам. Глубина не больше zmax (заданной / высоты режущей части / толщины);
шире — кольца идут на zmax с шагом (добор площади). Последнее кольцо — «схлопнутое» вдоль средней линии области."""
from __future__ import annotations

import numpy as np

from .toolpath import _area, offset_loop


def _exists(pts, d: float):
    p = pts if _area(pts) > 0 else pts[::-1]
    q = offset_loop(p, -d)
    if q is None or len(q) < 3 or _area(q) <= 1e-4:                                  # перевёрнутый (схлопнувшийся) контур имеет отрицательную площадь
        return None
    a, b = p, np.roll(p, -1, axis=0)                                                  # строго: все вершины кольца ≥ d от границы
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-12)
    qa = q[:, None, :] - a[None]
    t = np.clip((qa * ab[None]).sum(2) / L2[None], 0, 1)
    dm = np.hypot(*(q[:, None, :] - (a[None] + t[..., None] * ab[None])).transpose(2, 0, 1)).min(1)
    return q if bool((dm >= d - 0.03).all()) else None


def engrave_rings(pts, r0: float, tan_half: float, zmax: float, step: float = 1.0, max_rings: int = 600):
    """[(кольцо (n,2), z)] от границы к середине; z — глубина оси фрезы от поверхности (мм, положительная)."""
    pts = np.asarray(pts, float)
    tan_half = max(tan_half, 1e-6)
    step = max(step, 0.05)
    zmax = max(zmax, 0.0)
    if zmax < 1e-3:
        return []
    d_cap = r0 + zmax * tan_half
    ds = []
    k = 1
    while r0 + k * step < d_cap - 1e-6 and len(ds) < max_rings:
        ds.append(r0 + k * step)
        k += 1
    ds.append(d_cap)
    j = 1
    while len(ds) < max_rings:                                      # добор площади на предельной глубине
        ds.append(d_cap + j * step)
        j += 1
    rings = []
    last_d = 0.0
    for d in ds:
        q = _exists(pts, d)
        if q is None:
            break
        rings.append((q, min(zmax, max(d - r0, 0.0) / tan_half)))
        last_d = d
    # область ещё большая, а точное смещение схлопнулось из-за узкой детали (паз буквы, перемычка) — дальше растровые изолинии
    base = rings[-1][0] if rings else pts
    per = float(np.hypot(*(np.roll(base, -1, axis=0) - base).T).sum())
    if rings and abs(_area(base)) / max(per, 1e-9) > 1.5 * step and len(rings) < max_rings:
        from .rasterofs import level_rings
        lv = [last_d + step * (k + 1) for k in range(max_rings)]
        for ring, k, _lift in level_rings(pts, lv):
            d = lv[k]
            rings.append((ring, min(zmax, max(d - r0, 0.0) / tan_half)))
        return rings
    # схлопнувшийся хвост: ищем наибольшее d, при котором контур ещё существует, режем почти по средней линии
    lo, hi = last_d, last_d + step * 1.5
    if _exists(pts, hi) is not None:
        return rings
    for _ in range(14):
        mid = (lo + hi) / 2.0
        if _exists(pts, mid) is not None:
            lo = mid
        else:
            hi = mid
    d_end = lo - 0.005
    if d_end > last_d + 0.01:
        q = _exists(pts, d_end)
        if q is not None:
            rings.append((q, min(zmax, max(d_end - r0, 0.0) / tan_half)))
    return rings
