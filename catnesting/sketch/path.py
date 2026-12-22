"""Кривые с узлами как в Corel: узел = точка + две ручки (a — входящая, b — исходящая) + тип (острый / гладкий / симметричный).

Сегмент между узлами i и i+1: прямой, если у обоих концов нет ручек в его сторону, иначе кубическая кривая Безье.
Чистые функции без Qt, нод-списки правятся «на месте». Точки — кортежи (x, y)."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass

import numpy as np

from ..core.geometry import CubicSeg, EllipseSeg, LineSeg, Segment

CUSP, SMOOTH, SYM = "cusp", "smooth", "sym"


@dataclass
class BNode:
    p: tuple
    a: tuple | None = None        # ручка входящего сегмента (абсолютная точка) или None
    b: tuple | None = None        # ручка исходящего сегмента
    t: str = CUSP


def _v(p):
    return np.asarray(p, float)


def _t(v):
    return (float(v[0]), float(v[1]))


def clone(nodes):
    return copy.deepcopy(nodes)


def seg_count(nodes, closed):
    return len(nodes) if closed else max(0, len(nodes) - 1)


def seg_ctrl(nodes, closed, i):
    """Опорные точки сегмента i: (p0, c1, c2, p3, кривая?)."""
    n = len(nodes)
    A, B = nodes[i], nodes[(i + 1) % n]
    curve = A.b is not None or B.a is not None
    return _v(A.p), _v(A.b if A.b is not None else A.p), _v(B.a if B.a is not None else B.p), _v(B.p), curve


def segments(nodes, closed) -> list[Segment]:
    out: list[Segment] = []
    for i in range(seg_count(nodes, closed)):
        p0, c1, c2, p3, curve = seg_ctrl(nodes, closed, i)
        if float(np.hypot(*(p3 - p0))) < 1e-9 and not curve:
            continue
        out.append(CubicSeg(p0, c1, c2, p3) if curve else LineSeg(p0, p3))
    return out


# ------------------------------------------------------------------ из других объектов
def ellipse_cubics(s: EllipseSeg) -> list[CubicSeg]:
    """Эллипс/дуга эллипса → кубики Безье (не больше 90° на кусок, точность ~1e-4 радиуса)."""
    sweep = s.t1 - s.t0
    k = max(1, int(math.ceil(abs(sweep) / (math.pi / 2) - 1e-9)))
    th = sweep / k
    kap = 4.0 / 3.0 * math.tan(th / 4.0)
    out = []
    for j in range(k):
        t0, t1 = s.t0 + th * j, s.t0 + th * (j + 1)
        p0, p3 = s.point(t0)[0], s.point(t1)[0]
        d0 = -s.u * math.sin(t0) + s.v * math.cos(t0)
        d3 = -s.u * math.sin(t1) + s.v * math.cos(t1)
        out.append(CubicSeg(p0, p0 + kap * d0, p3 - kap * d3, p3))
    return out


def cubic_pieces(segs) -> list:
    """Сплайны (NURBS) заменяются кубиками Безье; остальное без изменений."""
    from ..core.geometry import SplineSeg
    out = []
    for sg in segs:
        if isinstance(sg, SplineSeg):
            from ..export.writers import spline_to_cubics
            out += spline_to_cubics(sg, 0.005)
        else:
            out.append(sg)
    return out


def from_segments(segs, closed: bool):
    """Список сегментов (Line/Ellipse/Cubic) -> узлы. Дуги режутся на кубические куски не больше 90°."""
    nodes: list[BNode] = []

    def pieces(s):
        if isinstance(s, LineSeg):
            return [(s.p0, None, None, s.p1)]
        if isinstance(s, CubicSeg):
            return [(s.p0, s.p1, s.p2, s.p3)]
        if isinstance(s, EllipseSeg) and abs(float(np.hypot(*s.u)) - float(np.hypot(*s.v))) < 1e-6:
            r = float(np.hypot(*s.u))
            rot = math.atan2(s.u[1], s.u[0])
            sweep = s.t1 - s.t0
            k = max(1, int(math.ceil(abs(sweep) / (math.pi / 2) - 1e-9)))
            th = sweep / k
            kap = 4.0 / 3.0 * math.tan(th / 4.0)
            out = []
            for j in range(k):
                a0 = rot + s.t0 + th * j
                a1 = a0 + th
                P0 = s.c + r * np.array([math.cos(a0), math.sin(a0)])
                P3 = s.c + r * np.array([math.cos(a1), math.sin(a1)])
                P1 = P0 + kap * r * np.array([-math.sin(a0), math.cos(a0)])
                P2 = P3 - kap * r * np.array([-math.sin(a1), math.cos(a1)])
                out.append((P0, P1, P2, P3))
            return out
        if isinstance(s, EllipseSeg):                 # эллипс — настоящими кубическими кривыми
            return [(c.p0, c.p1, c.p2, c.p3) for c in ellipse_cubics(s)]
        o = s.flatten(0.02)
        return [(o[i], None, None, o[i + 1]) for i in range(len(o) - 1)]

    for s in segs:
        for p0, c1, c2, p3 in pieces(s):
            if not nodes:
                nodes.append(BNode(_t(p0)))
            nodes[-1].b = _t(c1) if c1 is not None else None
            nodes.append(BNode(_t(p3), a=_t(c2) if c2 is not None else None))
    if closed and len(nodes) >= 2 and float(np.hypot(*(_v(nodes[-1].p) - _v(nodes[0].p)))) < 1e-6:
        last = nodes.pop()
        nodes[0].a = last.a
    _auto_types(nodes, closed)
    return nodes


def _auto_types(nodes, closed):
    """Узлы, где ручки лежат на одной прямой, — гладкие."""
    n = len(nodes)
    for i, nd in enumerate(nodes):
        if nd.a is not None and nd.b is not None:
            a, b, p = _v(nd.a) - _v(nd.p), _v(nd.b) - _v(nd.p), _v(nd.p)
            la, lb = float(np.hypot(*a)), float(np.hypot(*b))
            if la > 1e-9 and lb > 1e-9 and abs(float(a[0] * b[1] - a[1] * b[0])) / (la * lb) < 1e-3 and float(a @ b) < 0:
                nd.t = SYM if abs(la - lb) < 1e-3 * max(la, lb) else SMOOTH


# ------------------------------------------------------------------ геометрия и поиск
def nearest(nodes, closed, x, y):
    """Ближайшая точка кривой: (индекс сегмента, t, расстояние, (px,py))."""
    best = (-1, 0.0, 1e18, (0.0, 0.0))
    q = np.array([x, y], float)
    for i in range(seg_count(nodes, closed)):
        p0, c1, c2, p3, curve = seg_ctrl(nodes, closed, i)
        N = 48 if curve else 1
        ts = np.linspace(0, 1, N + 1)
        if curve:
            pts = CubicSeg(p0, c1, c2, p3).point(ts)
        else:
            pts = np.array([p0, p3])
        a, b = pts[:-1], pts[1:]
        ab = b - a
        L2 = np.maximum((ab ** 2).sum(1), 1e-12)
        u = np.clip(((q - a) * ab).sum(1) / L2, 0, 1)
        proj = a + u[:, None] * ab
        d = np.hypot(proj[:, 0] - x, proj[:, 1] - y)
        k = int(d.argmin())
        if d[k] < best[2]:
            best = (i, float((k + u[k]) / (len(a))), float(d[k]), _t(proj[k]))
    return best


def split_segment(nodes, closed, i, t) -> int:
    """Вставить узел в сегмент i на параметре t (форма сохраняется). Возвращает индекс нового узла."""
    n = len(nodes)
    p0, c1, c2, p3, curve = seg_ctrl(nodes, closed, i)
    j = (i + 1) % n
    if not curve:
        p = p0 + (p3 - p0) * t
        new = BNode(_t(p))
    else:
        a, b, c = p0 + (c1 - p0) * t, c1 + (c2 - c1) * t, c2 + (p3 - c2) * t
        d, e = a + (b - a) * t, b + (c - b) * t
        m = d + (e - d) * t
        nodes[i].b = _t(a)
        nodes[j].a = _t(c)
        new = BNode(_t(m), a=_t(d), b=_t(e), t=SMOOTH)
    nodes.insert(i + 1, new)
    return i + 1


def delete_nodes(nodes, closed, idx) -> bool:
    keep_min = 3 if closed else 2
    idx = sorted(set(idx), reverse=True)
    if len(nodes) - len(idx) < keep_min:
        return False
    for i in idx:
        del nodes[i]
    return True


def move_node(nodes, i, delta):
    d = _v(delta)
    nd = nodes[i]
    nd.p = _t(_v(nd.p) + d)
    if nd.a is not None:
        nd.a = _t(_v(nd.a) + d)
    if nd.b is not None:
        nd.b = _t(_v(nd.b) + d)


def set_node_pos(nodes, i, pos):
    move_node(nodes, i, _v(pos) - _v(nodes[i].p))


def set_handle(nodes, i, which, pt):
    """Двигает ручку; у гладкого узла противоположная ручка остаётся на одной прямой, у симметричного — и той же длины."""
    nd = nodes[i]
    setattr(nd, which, _t(pt))
    other = "b" if which == "a" else "a"
    o = getattr(nd, other)
    if nd.t == CUSP or o is None:
        return
    p = _v(nd.p)
    v = p - _v(pt)
    L = float(np.hypot(*v))
    if L < 1e-9:
        return
    lo = float(np.hypot(*(_v(o) - p))) if nd.t == SMOOTH else L
    setattr(nd, other, _t(p + v / L * lo))


def auto_smooth(nodes, closed, i):
    """Дать узлу ручки вдоль хорды соседей (по трети расстояния до каждого соседа) — узел станет гладким."""
    n = len(nodes)
    nd = nodes[i]
    p = _v(nd.p)
    prv = _v(nodes[(i - 1) % n].p) if (closed or i > 0) else None
    nxt = _v(nodes[(i + 1) % n].p) if (closed or i < n - 1) else None
    if prv is None and nxt is None:
        return
    d = (nxt if nxt is not None else p) - (prv if prv is not None else p)
    L = float(np.hypot(*d))
    if L < 1e-9:
        return
    d = d / L
    if nd.b is None and nxt is not None:
        nd.b = _t(p + d * float(np.hypot(*(nxt - p))) / 3)
    if nd.a is None and prv is not None:
        nd.a = _t(p - d * float(np.hypot(*(p - prv))) / 3)


def set_type(nodes, i, t, closed=None):
    nd = nodes[i]
    nd.t = t
    if t == CUSP:
        return
    if closed is not None and (nd.a is None or nd.b is None):
        auto_smooth(nodes, closed, i)
    p = _v(nd.p)
    if nd.a is not None and nd.b is not None:
        va, vb = _v(nd.a) - p, _v(nd.b) - p
        d = vb - va
        L = float(np.hypot(*d))
        if L < 1e-9:
            d, L = np.array([1.0, 0.0]), 1.0
        d = d / L
        la, lb = float(np.hypot(*va)), float(np.hypot(*vb))
        if t == SYM:
            la = lb = (la + lb) / 2
        nd.a, nd.b = _t(p - d * la), _t(p + d * lb)


def set_segment_kind(nodes, closed, i, kind):
    n = len(nodes)
    A, B = nodes[i], nodes[(i + 1) % n]
    if kind == "line":
        A.b, B.a = None, None
        return
    if A.b is None and B.a is None:
        p, q = _v(A.p), _v(B.p)
        A.b, B.a = _t(p + (q - p) / 3), _t(q - (q - p) / 3)


def break_at(nodes, closed, i):
    """Разорвать кривую в узле i. Возвращает список новых узловых списков (замкнутость — открытые)."""
    nodes = clone(nodes)
    if closed:
        rot = nodes[i:] + nodes[:i]
        end = clone([rot[0]])[0]
        end.b = None
        rot[0].a = None
        rot.append(end)
        return [rot]
    if i <= 0 or i >= len(nodes) - 1:
        return [nodes]
    first, second = nodes[:i + 1], nodes[i:]
    first[-1] = clone([first[-1]])[0]
    first[-1].b = None
    second[0] = clone([second[0]])[0]
    second[0].a = None
    return [first, second]


def reverse(nodes):
    nodes.reverse()
    for nd in nodes:
        nd.a, nd.b = nd.b, nd.a


def move_segment(nodes, closed, i, delta):
    """Сдвинуть оба конца сегмента (вектор) вместе с ручками."""
    n = len(nodes)
    for j in {i, (i + 1) % n}:
        move_node(nodes, j, delta)


def reshape_segment(nodes, closed, i, t, target):
    """Как в Corel: потянули кривую за точку на параметре t — она проходит через target; концы остаются на месте."""
    t = min(0.9, max(0.1, t))
    set_segment_kind(nodes, closed, i, "curve")
    p0, c1, c2, p3, _ = seg_ctrl(nodes, closed, i)
    cur = CubicSeg(p0, c1, c2, p3).point(np.array([t]))[0]
    d = (_v(target) - cur) / (3 * t * (1 - t))
    n = len(nodes)
    A, B = nodes[i], nodes[(i + 1) % n]
    A.b = _t(_v(A.b) + d)
    B.a = _t(_v(B.a) + d)
    for nd in (A, B):                       # гладкие узлы сохраняют касательную
        if nd.t != CUSP:
            set_handle(nodes, nodes.index(nd), "b" if nd is A else "a", getattr(nd, "b" if nd is A else "a"))


def constraint_dir(nodes, closed, i, delta):
    """Направление скольжения узла «строго по линии вектора»: касательная соседнего сегмента, лучше всего совпадающая с движением."""
    n = len(nodes)
    nd = nodes[i]
    p = _v(nd.p)
    cands = []
    nxt, prv = nodes[(i + 1) % n], nodes[(i - 1) % n]
    if closed or i < n - 1:
        tgt = _v(nd.b) if nd.b is not None else (_v(nxt.a) if nxt.a is not None else _v(nxt.p))
        cands.append(tgt - p)
    if closed or i > 0:
        tgt = _v(nd.a) if nd.a is not None else (_v(prv.b) if prv.b is not None else _v(prv.p))
        cands.append(p - tgt)
    d = _v(delta)
    best, bs = np.array([1.0, 0.0]), -1.0
    for c in cands:
        L = float(np.hypot(*c))
        if L < 1e-9:
            continue
        c = c / L
        s = abs(float(c @ d))
        if s > bs:
            best, bs = c, s
    return best


def to_polyline_points(nodes, closed, tol=0.02):
    segs = segments(nodes, closed)
    if not segs:
        return np.zeros((0, 2))
    return np.vstack([segs[0].flatten(tol)] + [s.flatten(tol)[1:] for s in segs[1:]])


def transform(nodes, m):
    from ..core.geometry import apply_mat
    for nd in nodes:
        nd.p = _t(apply_mat(m, _v(nd.p)))
        if nd.a is not None:
            nd.a = _t(apply_mat(m, _v(nd.a)))
        if nd.b is not None:
            nd.b = _t(apply_mat(m, _v(nd.b)))


def delete_segment(nodes, closed, i):
    """Удалить сегмент i (между узлами i и i+1). Замкнутый контур становится разомкнутым, разомкнутый делится на две части.
    -> список новых узловых списков (пустые и из одного узла отбрасываются)."""
    n = len(nodes)
    ns = clone(nodes)
    if closed:
        order = [(i + 1 + k) % n for k in range(n)]          # начинаем сразу за удалённым сегментом
        pieces = [[ns[j] for j in order]]
    else:
        pieces = [ns[:i + 1], ns[i + 1:]]
    out = []
    for pc in pieces:
        if len(pc) < 2:
            continue
        pc[0].a = None
        pc[-1].b = None
        out.append(pc)
    return out
