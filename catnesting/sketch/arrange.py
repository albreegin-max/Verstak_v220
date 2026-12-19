"""Выравнивание и распределение объектов (панель «Выровнять и распределить», как в CorelDRAW). Без Qt. Y — вверх."""
from __future__ import annotations

import numpy as np

from ..core.geometry import mat_translate

ALIGN = ["left", "hcenter", "right", "top", "vcenter", "bottom"]


def units(sk, ids):
    """Выбранные объекты, склеенные в «единицы»: объединённые (group) двигаются как один. -> [(id-ы, bbox)]"""
    ids = set(sk.group_ids(ids)) if ids else set()
    seen, out = set(), []
    for e in sk.entities:
        if e.id not in ids or e.id in seen:
            continue
        mem = [x for x in sk.entities if x.id in ids and (x.id == e.id or (e.group and x.group == e.group))]
        seen.update(x.id for x in mem)
        bs = [x.bbox() for x in mem]
        out.append(({x.id for x in mem}, (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))))
    return out


def _shift(sk, shifts) -> int:
    """shifts: [(id-ы, dx, dy)] — одним шагом отмены."""
    shifts = [(i, dx, dy) for i, dx, dy in shifts if abs(dx) > 1e-9 or abs(dy) > 1e-9]
    if not shifts:
        return 0
    sk.snapshot()
    n = 0
    for k, e in enumerate(sk.entities):
        for ids, dx, dy in shifts:
            if e.id in ids:
                ne = e.transformed(mat_translate(dx, dy))
                ne.id = e.id
                sk.entities[k] = ne
                n += 1
                break
    return len(shifts)


def ref_box(sk, ids, ref: str = "sel", active_id=None, point=(0.0, 0.0)):
    us = units(sk, ids)
    if not us:
        return None
    if ref == "origin":
        return (0.0, 0.0, 0.0, 0.0)
    if ref == "point":
        return (point[0], point[1], point[0], point[1])
    if ref == "active" and active_id is not None:
        for mem, b in us:
            if active_id in mem:
                return b
    return (min(b[0] for _m, b in us), min(b[1] for _m, b in us), max(b[2] for _m, b in us), max(b[3] for _m, b in us))


def align(sk, ids, mode: str, ref: str = "sel", active_id=None, point=(0.0, 0.0)) -> int:
    us = units(sk, ids)
    rb = ref_box(sk, ids, ref, active_id, point)
    if not us or rb is None:
        return 0
    sh = []
    for mem, b in us:
        if ref == "active" and active_id in mem:
            continue
        dx = dy = 0.0
        if mode == "left":
            dx = rb[0] - b[0]
        elif mode == "right":
            dx = rb[2] - b[2]
        elif mode == "hcenter":
            dx = (rb[0] + rb[2]) / 2 - (b[0] + b[2]) / 2
        elif mode == "bottom":
            dy = rb[1] - b[1]
        elif mode == "top":
            dy = rb[3] - b[3]
        elif mode == "vcenter":
            dy = (rb[1] + rb[3]) / 2 - (b[1] + b[3]) / 2
        sh.append((mem, dx, dy))
    return _shift(sk, sh)


def distribute(sk, ids, axis: str, how: str, gap: float = 0.0, zone=None) -> int:
    """axis: 'x' | 'y'. how: min | center | max (равные шаги по левым/центрам/правым краям), gap (равные промежутки между крайними),
    fixed (промежуток gap, начиная с первого), zone (равные промежутки внутри рамки zone = (x0,y0,x1,y1))."""
    us = units(sk, ids)
    if len(us) < 2:
        return 0
    i0, i1 = (0, 2) if axis == "x" else (1, 3)
    us.sort(key=lambda u: (u[1][i0] + u[1][i1]) / 2)
    lo = lambda b: b[i0]
    hi = lambda b: b[i1]
    ctr = lambda b: (b[i0] + b[i1]) / 2
    n = len(us)
    targets = []                                        # новое положение «ключа» каждой единицы
    if how in ("min", "center", "max"):
        key = {"min": lo, "center": ctr, "max": hi}[how]
        a, b = key(us[0][1]), key(us[-1][1])
        targets = [a + (b - a) * k / (n - 1) for k in range(n)]
        cur = [key(u[1]) for u in us]
    else:
        sizes = [hi(u[1]) - lo(u[1]) for u in us]
        if how == "gap":
            start, end = lo(us[0][1]), hi(us[-1][1])
            g = (end - start - sum(sizes)) / (n - 1)
        elif how == "fixed":
            start, g = lo(us[0][1]), gap
        else:                                            # zone
            z0, z1 = (zone[0], zone[2]) if axis == "x" else (zone[1], zone[3])
            start = z0
            g = (z1 - z0 - sum(sizes)) / (n - 1)
        pos = start
        for s in sizes:
            targets.append(pos)
            pos += s + g
        cur = [lo(u[1]) for u in us]
    sh = []
    for (mem, _b), t, c in zip(us, targets, cur):
        d = t - c
        sh.append((mem, d if axis == "x" else 0.0, d if axis == "y" else 0.0))
    return _shift(sk, sh)
