"""Углы объекта, как на панели «Углы» в CorelDRAW: скругление, выемка (дуга внутрь), фаска. Без Qt.

Работает с замкнутыми и разомкнутыми ломаными (poly) и с кривыми (path): обрабатываются только углы между двумя прямыми
сегментами. Результат ломаной — точные дуги (bulge), у кривой — кубические дуги.
"""
from __future__ import annotations

import math

import numpy as np

from . import path as bzpath
from .path import BNode

ROUND, SCALLOP, CHAMFER = "round", "scallop", "chamfer"
MODES = {ROUND: "Скругление", SCALLOP: "Выемка", CHAMFER: "Фаска"}


def _unit(v):
    n = float(np.hypot(*v))
    return v / n if n > 1e-12 else None


def corner(prev, p, nxt, mode: str, r: float, a: float, b: float, limit: float):
    """Угол в вершине p между сегментами prev→p и p→nxt. -> (T1, T2, дуга) или None.
    Дуга: (центр, радиус, против_часовой, угол_дуги) либо None для фаски. limit — максимум отступа от вершины вдоль сегмента."""
    prev, p, nxt = (np.asarray(x, float) for x in (prev, p, nxt))
    u_in, u_out = _unit(p - prev), _unit(nxt - p)
    if u_in is None or u_out is None:
        return None
    cross = float(u_in[0] * u_out[1] - u_in[1] * u_out[0])
    dot = float(u_in @ u_out)
    phi = math.atan2(abs(cross), dot)                 # угол поворота траектории в вершине
    if phi < 1e-4 or phi > math.pi - 1e-4:            # прямая или разворот
        return None
    alpha = math.pi - phi                             # внутренний угол
    left = cross > 0
    if mode == CHAMFER:
        da, db = min(a, limit), min(b, limit)
        if da < 1e-6 or db < 1e-6:
            return None
        return p - u_in * da, p + u_out * db, None
    if mode == ROUND:
        d = r / math.tan(alpha / 2.0)
        s = min(1.0, limit / d) if d > 1e-12 else 1.0
        d, R = d * s, r * s
        t1, t2 = p - u_in * d, p + u_out * d
        bis = _unit(-u_in + u_out)
        c = p + bis * (R / math.sin(alpha / 2.0))
        return t1, t2, (c, R, left, phi)
    d = min(r, limit)                                 # выемка: дуга вокруг вершины, радиус = отступ
    if d < 1e-6:
        return None
    t1, t2 = p - u_in * d, p + u_out * d
    return t1, t2, (p.copy(), d, not left, alpha)


def _bulge(arc) -> float:
    _c, _R, ccw, sweep = arc
    return math.tan(sweep / 4.0) * (1.0 if ccw else -1.0)


def _cubic_nodes(t1, t2, arc):
    c, R, ccw, sweep = arc
    k = 4.0 / 3.0 * math.tan(sweep / 4.0) * R
    sg = 1.0 if ccw else -1.0

    def tan(pt):
        v = (pt - c) / R
        return np.array([-v[1], v[0]]) * sg

    n1, n2 = BNode((float(t1[0]), float(t1[1]))), BNode((float(t2[0]), float(t2[1])))
    h1, h2 = t1 + tan(t1) * k, t2 - tan(t2) * k
    n1.b, n2.a = (float(h1[0]), float(h1[1])), (float(h2[0]), float(h2[1]))
    return n1, n2


def apply_poly(e, mode: str, r: float, a: float, b: float, only=None) -> int:
    """Углы ломаной (kind == 'poly') на месте. only — множество индексов вершин или None (все). -> число обработанных углов."""
    pts = [np.asarray(p, float) for p in e.pts]
    n = len(pts)
    if n < 3 and not (n == 3):
        return 0
    bl = list(e.bulges) + [0.0] * (n - len(e.bulges))
    closed = e.closed
    idx = range(n) if closed else range(1, n - 1)
    todo = {i for i in idx if (only is None or i in only)}
    done: dict = {}
    for i in sorted(todo):
        pi, ni = (i - 1) % n, (i + 1) % n
        if abs(bl[pi]) > 1e-9 or abs(bl[i]) > 1e-9:
            continue                                   # рядом дуга — угол не трогаем
        lin = float(np.hypot(*(pts[i] - pts[pi])))
        lout = float(np.hypot(*(pts[ni] - pts[i])))
        f_in = 0.5 if (pi in todo) else 1.0
        f_out = 0.5 if (ni in todo) else 1.0
        res = corner(pts[pi], pts[i], pts[ni], mode, r, a, b, min(lin * f_in, lout * f_out))
        if res is not None:
            done[i] = res
    if not done:
        return 0
    out_p, out_b = [], []
    for i in range(n):
        if i in done:
            t1, t2, arc = done[i]
            out_p += [(float(t1[0]), float(t1[1])), (float(t2[0]), float(t2[1]))]
            out_b += [_bulge(arc) if arc else 0.0, bl[i]]
        else:
            out_p.append((float(pts[i][0]), float(pts[i][1])))
            out_b.append(bl[i])
    e.pts, e.bulges = out_p, out_b
    return len(done)


def apply_path(e, mode: str, r: float, a: float, b: float, only=None) -> int:
    """То же для кривой (kind == 'path'): обрабатываются узлы без ручек между двумя прямыми сегментами."""
    nodes = e.bz
    n = len(nodes)
    if n < 3:
        return 0
    closed = e.closed
    idx = range(n) if closed else range(1, n - 1)

    def straight(i):
        nd = nodes[i % n]
        return nd.a is None and nd.b is None

    todo = {i for i in idx if (only is None or i in only) and straight(i) and straight(i - 1) is not None
            and nodes[(i - 1) % n].b is None and nodes[(i + 1) % n].a is None}
    done: dict = {}
    for i in sorted(todo):
        pv, nx = nodes[(i - 1) % n].p, nodes[(i + 1) % n].p
        lin = float(np.hypot(nodes[i].p[0] - pv[0], nodes[i].p[1] - pv[1]))
        lout = float(np.hypot(nx[0] - nodes[i].p[0], nx[1] - nodes[i].p[1]))
        f_in = 0.5 if ((i - 1) % n in todo) else 1.0
        f_out = 0.5 if ((i + 1) % n in todo) else 1.0
        res = corner(pv, nodes[i].p, nx, mode, r, a, b, min(lin * f_in, lout * f_out))
        if res is not None:
            done[i] = res
    if not done:
        return 0
    for i in sorted(done, reverse=True):
        t1, t2, arc = done[i]
        if arc is None:
            new = [BNode((float(t1[0]), float(t1[1]))), BNode((float(t2[0]), float(t2[1])))]
        else:
            new = list(_cubic_nodes(t1, t2, arc))
        nodes[i:i + 1] = new
    bzpath._auto_types(nodes, closed)
    return len(done)


def apply(e, mode: str, r: float, a: float = 0.0, b: float = 0.0, only=None) -> int:
    """Применить к объекту любого подходящего вида; окружности и дуги пропускаются."""
    if e.kind == "poly":
        return apply_poly(e, mode, r, a, b, only)
    if e.kind == "path":
        return apply_path(e, mode, r, a, b, only)
    if e.kind == "line":
        return 0
    return 0
