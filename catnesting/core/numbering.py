"""Номера деталей: берутся из названия позиции; недостающие назначаются автоматически по порядку,
пропуская номера, которые уже встречаются в названиях."""
from __future__ import annotations

import re

import numpy as np

from .geometry import point_in_poly

_NUM = re.compile(r"\d+")


def number_from_name(name: str) -> int:
    m = _NUM.search(name or "")
    return int(m.group()) if m else 0


def assign_numbers(groups) -> dict:
    """Проставляет g.number у всех позиций. Возвращает {индекс позиции: номер}."""
    used = {number_from_name(g.name) for g in groups} - {0}
    nxt = 1
    out = {}
    for i, g in enumerate(groups):
        n = number_from_name(g.name)
        if n == 0:
            while nxt in used:
                nxt += 1
            n = nxt
            used.add(n)
        g.number = n
        out[i] = n
    return out


def label_spot(part):
    """(x, y, высота шрифта) для подписи номера в исходных координатах детали: точка внутри тела,
    максимально удалённая от границ."""
    c = getattr(part, "_label_spot", None)
    if c is not None:
        return c
    from scipy.spatial import cKDTree
    loops = [part.outer.polygon] + [h.polygon for h in part.holes]
    pts = []
    for p in loops:
        q = np.roll(p, -1, axis=0)
        n = np.maximum(1, np.ceil(np.hypot(*(q - p).T) / 3.0)).astype(int)
        for a, b, k in zip(p, q, n):
            t = np.arange(k)[:, None] / k
            pts.append(a + (b - a) * t)
    tree = cKDTree(np.vstack(pts))
    x0, y0 = loops[0].min(axis=0)
    x1, y1 = loops[0].max(axis=0)
    best = (0.0, (x0 + x1) / 2, (y0 + y1) / 2)
    for gx in np.linspace(x0, x1, 25)[1:-1]:
        for gy in np.linspace(y0, y1, 25)[1:-1]:
            pt = (gx, gy)
            if not point_in_poly(pt, loops[0]) or any(point_in_poly(pt, h) for h in loops[1:]):
                continue
            d = tree.query(pt)[0]
            if d > best[0]:
                best = (float(d), float(gx), float(gy))
    d, x, y = best
    c = (x, y, float(min(16.0, max(2.5, d * 1.1))))
    part._label_spot = c
    return c


def sheet_labels(sheet):
    """[(x, y, высота, текст)] в координатах листа."""
    out = []
    for p in sheet.placed:
        n = getattr(p.group, "number", 0)
        if not n:
            continue
        x, y, h = label_spot(p.part)
        X, Y = (p.matrix @ np.array([x, y, 1.0]))[:2]
        txt = str(n)
        if len(txt) > 2:
            h = h * 2.0 / len(txt)
        out.append((float(X), float(Y), float(h), txt))
    return out
