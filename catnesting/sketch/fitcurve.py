"""Подгонка кубических Безье к плотной ломаной (алгоритм Шнайдера) — как «Сгладить» / «Подогнать кривую» в Corel.

Булевы операции, подрезка и импорт дают контур россыпью точек. Чтобы в эскизе были настоящие гладкие кривые,
а не «заломы», такие контуры превращаются обратно в узлы с ручками: углы остаются острыми, гладкие участки —
одна-две кривые на дугу, прямые участки — прямыми. Без Qt."""
from __future__ import annotations

import math

import numpy as np

from .path import BNode, _auto_types, _t

CORNER_DEG = 32.0          # поворот на вершине больше — это угол, а не часть кривой
MAX_POINTS = 40000


def _unit(v):
    n = float(np.hypot(*v))
    return v / n if n > 1e-12 else v


def _dedupe(P, closed, tol=0.008):
    """Выбросить точки ближе tol друг к другу (булевы операции оставляют у стыков мелкую «пыль»)."""
    out = [P[0]]
    for p in P[1:]:
        if float(np.hypot(*(p - out[-1]))) > tol:
            out.append(p)
    while closed and len(out) > 2 and float(np.hypot(*(out[0] - out[-1]))) <= tol:
        out.pop()
    return np.array(out)


def _bez(b, t):
    t = np.asarray(t)[:, None]
    m = 1 - t
    return m ** 3 * b[0] + 3 * m ** 2 * t * b[1] + 3 * m * t ** 2 * b[2] + t ** 3 * b[3]


def _bez1(b, t):
    t = np.asarray(t)[:, None]
    m = 1 - t
    return 3 * m ** 2 * (b[1] - b[0]) + 6 * m * t * (b[2] - b[1]) + 3 * t ** 2 * (b[3] - b[2])


def _bez2(b, t):
    t = np.asarray(t)[:, None]
    m = 1 - t
    return 6 * m * (b[2] - 2 * b[1] + b[0]) + 6 * t * (b[3] - 2 * b[2] + b[1])


def _chord(P):
    d = np.r_[0.0, np.cumsum(np.hypot(*(P[1:] - P[:-1]).T))]
    return d / d[-1] if d[-1] > 0 else np.linspace(0, 1, len(P))


def _generate(P, u, t1, t2):
    p0, p3 = P[0], P[-1]
    m = 1 - u
    b0, b1, b2, b3 = m ** 3, 3 * m ** 2 * u, 3 * m * u ** 2, u ** 3
    A1 = t1[None, :] * b1[:, None]
    A2 = t2[None, :] * b2[:, None]
    C = np.array([[(A1 * A1).sum(), (A1 * A2).sum()], [(A1 * A2).sum(), (A2 * A2).sum()]])
    tmp = P - (np.outer(b0 + b1, p0) + np.outer(b2 + b3, p3))
    X = np.array([(A1 * tmp).sum(), (A2 * tmp).sum()])
    det = C[0, 0] * C[1, 1] - C[0, 1] * C[1, 0]
    seg = float(np.hypot(*(p3 - p0)))
    a1 = a2 = seg / 3.0
    if abs(det) > 1e-12:
        x1 = (X[0] * C[1, 1] - X[1] * C[0, 1]) / det
        x2 = (C[0, 0] * X[1] - C[1, 0] * X[0]) / det
        if 1e-6 * seg < x1 < 1.3 * seg and 1e-6 * seg < x2 < 1.3 * seg:
            a1, a2 = x1, x2
    return np.array([p0, p0 + t1 * a1, p3 + t2 * a2, p3])


def _reparam(b, P, u):
    d1, d2 = _bez1(b, u), _bez2(b, u)
    diff = _bez(b, u) - P
    num = (diff * d1).sum(1)
    den = (d1 * d1).sum(1) + (diff * d2).sum(1)
    ok = np.abs(den) > 1e-12
    out = u.copy()
    out[ok] = u[ok] - num[ok] / den[ok]
    return np.clip(out, 0.0, 1.0)


def _max_err(b, P, u):
    d = np.hypot(*(_bez(b, u) - P).T)
    i = int(np.argmax(d[1:-1])) + 1 if len(P) > 2 else 0
    return float(d[i]), i


def _fit(P, t1, t2, err, out, depth=0):
    n = len(P)
    if n == 2:
        d = float(np.hypot(*(P[1] - P[0]))) / 3.0
        out.append(np.array([P[0], P[0] + t1 * d, P[1] + t2 * d, P[1]]))
        return
    u = _chord(P)
    b = _generate(P, u, t1, t2)
    e, split = _max_err(b, P, u)
    if e < err:
        out.append(b)
        return
    if e < err * 16:
        for _ in range(12):
            u = _reparam(b, P, u)
            b = _generate(P, u, t1, t2)
            e, split = _max_err(b, P, u)
            if e < err:
                out.append(b)
                return
    if depth > 40 or n < 4:
        out.append(b)
        return
    split = min(max(split, 1), n - 2)
    tc = _unit(P[split - 1] - P[split + 1])
    _fit(P[:split + 1], t1, tc, err, out, depth + 1)
    _fit(P[split:], -tc, t2, err, out, depth + 1)


def _verify(pieces, P, closed, lim=0.08):
    """Страховка: кривые не должны уходить от исходного контура дальше lim мм (иначе — оставить ломаную)."""
    Q = np.vstack([P, P[:1]]) if closed else P
    A, B = Q[:-1], Q[1:]
    D = B - A
    L2 = np.maximum((D * D).sum(1), 1e-18)
    t = np.linspace(0.0, 1.0, 14)
    for b, _ in pieces:
        S = _bez(b, t)                                            # (14, 2)
        if len(A) * len(S) > 6_000_000:
            continue
        rel = S[:, None, :] - A[None, :, :]                       # (14, n, 2)
        u = np.clip((rel * D[None]).sum(2) / L2[None], 0.0, 1.0)
        proj = A[None] + u[..., None] * D[None]
        d = np.hypot(*(S[:, None, :] - proj).transpose(2, 0, 1)).min(1)
        if float(d.max()) > lim:
            return False
    return True


def _is_straight(b, tol):
    ch = b[3] - b[0]
    L = float(np.hypot(*ch))
    if L < 1e-9:
        return False
    nrm = np.array([-ch[1], ch[0]]) / L
    return abs(float((b[1] - b[0]) @ nrm)) <= tol and abs(float((b[2] - b[0]) @ nrm)) <= tol


def _end_tangent(P, at_start, reach=0.6):
    """Касательная на конце участка — по точке, отстоящей по длине кривой на reach мм (или ~четверть участка),
    чтобы не зависеть от мелких зигзагов у стыков."""
    Q = P if at_start else P[::-1]
    seg = np.hypot(*(Q[1:] - Q[:-1]).T)
    total = float(seg.sum())
    want = min(reach, max(total * 0.25, 1e-6))
    acc = np.cumsum(seg)
    k = int(np.searchsorted(acc, want)) + 1
    k = min(max(k, 1), len(Q) - 1)
    t = _unit(Q[k] - Q[0])
    return t if at_start else t


def _corners(P, closed):
    n = len(P)
    idx = []
    cs = math.cos(math.radians(CORNER_DEG))
    rng = range(n) if closed else range(1, n - 1)
    for i in rng:
        a = P[i] - P[i - 1]
        b = P[(i + 1) % n] - P[i]
        la, lb = float(np.hypot(*a)), float(np.hypot(*b))
        if la < 1e-9 or lb < 1e-9:
            continue
        if float(a @ b) / (la * lb) < cs:
            idx.append(i)
    return idx


def fit_polygon(pts, closed: bool, err: float = 0.02, straight_tol: float = 0.003):
    """Ломаная → список BNode. Вернёт None, если кривых в контуре нет (обычный многоугольник остаётся как есть)."""
    P = np.asarray(pts, float)
    if len(P) < 4 or len(P) > MAX_POINTS:
        return None
    P = _dedupe(P, closed)
    n = len(P)
    if n < 4:
        return None
    cor = _corners(P, closed)
    # участки между углами: (индексы точек от угла до следующего угла)
    runs = []
    if closed:
        if not cor:
            tc = _unit(P[1] - P[-1])
            runs.append((np.vstack([P, P[:1]]), tc, tc))
        else:
            for k, c in enumerate(cor):
                c2 = cor[(k + 1) % len(cor)]
                ids = list(range(c, c2 + 1)) if c2 > c else list(range(c, n)) + list(range(0, c2 + 1))
                if len(cor) == 1:
                    ids = list(range(c, n)) + list(range(0, c + 1))
                Q = P[ids]
                runs.append((Q, _end_tangent(Q, True), _end_tangent(Q, False)))
    else:
        bounds = [0] + cor + [n - 1]
        for a, b in zip(bounds[:-1], bounds[1:]):
            Q = P[a:b + 1]
            if len(Q) >= 2:
                runs.append((Q, _end_tangent(Q, True), _end_tangent(Q, False)))

    pieces = []                                   # кубики [p0,c1,c2,p3] подряд по контуру
    for Q, t1, t2 in runs:
        out = []
        if len(Q) == 2:
            out.append(np.array([Q[0], Q[0], Q[1], Q[1]]))
        else:
            _fit(Q, t1, t2, err, out)
        for b in out:
            pieces.append((b, _is_straight(b, straight_tol)))
    if not any(not s for _, s in pieces):
        return None
    if not _verify(pieces, P, closed):
        return None

    nodes = [BNode(_t(pieces[0][0][0]))]
    for b, straight in pieces:
        nodes[-1].b = None if straight else _t(b[1])
        nodes.append(BNode(_t(b[3]), a=None if straight else _t(b[2])))
    if closed and len(nodes) >= 2:
        last = nodes.pop()
        nodes[0].a = last.a
    _auto_types(nodes, closed)
    return nodes
