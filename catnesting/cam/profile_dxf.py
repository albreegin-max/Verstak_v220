"""Профиль своей фасонной фрезы из DXF. Без Qt.

Чертёж: сечение режущей части в плоскости оси. Ось фрезы — вертикаль X = 0, кончик — Y = 0 (если чертёж ниже или выше —
сдвигаем по самой нижней точке). Можно нарисовать одну сторону или оба; незамкнутой линией или замкнутым контуром сечения.
Результат: список [ρ, h] — радиус от оси и высота над кончиком, вдоль линии."""
from __future__ import annotations

import math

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


# ------------------------------------------------------------------ узлы с настоящими дугами
AXES = ("auto", "right", "left", "zero")


def _elems(segs, tol: float = 0.004):
    """Сегменты чертежа → элементы (p0, p1, R): R=0 прямая; R≠0 круговая дуга (R>0 — центр слева по ходу). Дуги >150° режутся."""
    from ..core.geometry import EllipseSeg, LineSeg
    out = []
    for s in segs:
        if isinstance(s, LineSeg):
            a, b = np.asarray(s.start(), float), np.asarray(s.end(), float)
            if float(np.hypot(*(b - a))) > 1e-9:
                out.append((a, b, 0.0))
            continue
        circ = isinstance(s, EllipseSeg) and abs(float(np.hypot(*s.u)) - float(np.hypot(*s.v))) < 1e-6 * max(1.0, float(np.hypot(*s.u))) \
            and not s.is_full()
        if circ:
            r = float(np.hypot(*s.u))
            ccw = (float(s.u[0] * s.v[1] - s.u[1] * s.v[0]) > 0) == (s.t1 > s.t0)
            sweep = abs(s.t1 - s.t0)
            n = max(1, int(math.ceil(sweep / math.radians(150))))
            ts = np.linspace(s.t0, s.t1, n + 1)
            pts = s.point(ts)
            for k in range(n):
                out.append((pts[k], pts[k + 1], r if ccw else -r))
            continue
        f = np.asarray(s.flatten(tol), float)
        for a, b in zip(f[:-1], f[1:]):
            if float(np.hypot(*(b - a))) > 1e-9:
                out.append((a, b, 0.0))
    return out


def _chain_elems(el):
    """Склеить элементы в одну цепочку: старт — конец, ближайший к низу чертежа; следующий — ближайший по концам."""
    el = list(el)
    if not el:
        return []
    ends = [(i, e) for i in range(len(el)) for e in (0, 1)]

    def free(i, e):                                                  # конец, к которому ничего не примыкает
        q = el[i][e]
        return not any(j != i and float(np.hypot(*(el[j][k] - q))) < 1e-3 for j in range(len(el)) for k in (0, 1))
    cand = [ie for ie in ends if free(*ie)] or ends
    si, se = min(cand, key=lambda ie: (abs(el[ie[0]][ie[1]][0]), el[ie[0]][ie[1]][1]))   # свободный конец у оси, ниже
    a = el.pop(si)
    cur = a if se == 0 else (a[1], a[0], -a[2])
    out = [cur]
    while el:
        tail = out[-1][1]
        best, bd, brev = None, 1e18, False
        for k, e in enumerate(el):
            for rev, q in ((False, e[0]), (True, e[1])):
                d = float(np.hypot(*(q - tail)))
                if d < bd:
                    best, bd, brev = k, d, rev
        e = el.pop(best)
        out.append((e[1], e[0], -e[2]) if brev else e)
    return out


def profile_nodes_from_segments(segs, axis="auto"):
    """Сегменты чертежа → (узлы [[ρ, h, R], …], как определили ось). axis: auto | right | left | zero | число (X оси).
    right — рисовали ЛЕВУЮ половину, ось справа (по самой правой точке); left — правую половину, ось слева;
    zero — ось X=0 (если линия пересекает ось — складывается)."""
    el = _elems(segs)
    if not el:
        raise ValueError("В чертеже не нашлось линий профиля.")
    xs = np.array([p[0] for e in el for p in (e[0], e[1])])
    ys = np.array([p[1] for e in el for p in (e[0], e[1])])
    x0, x1 = float(xs.min()), float(xs.max())
    how = axis
    if axis == "auto":
        if x0 < -1e-6 < 1e-6 < x1:
            how = "zero"
        elif x0 >= -1e-6 and x0 < 1e-3:
            how = "zero"
        elif x1 <= 1e-6 and x1 > -1e-3:
            how = "zero"
        else:
            how = "right"
    if isinstance(how, (int, float)):
        ax, flip = float(how), False
        flip = x1 <= ax + 1e-9
    elif how == "right":
        ax, flip = x1, True
    elif how == "left":
        ax, flip = x0, False
    else:
        ax = 0.0
        flip = x1 <= 1e-9
        if x0 < -1e-6 < 1e-6 < x1:                                   # пересекает ось — старый путь: складываем по |x|
            pr = profile_from_polylines([np.array([e[0] for e in el] + [el[-1][1]])] if False else
                                        [np.array([e[0], e[1]]) for e in el])
            return [[r, h, 0.0] for r, h in pr], "по оси X=0 (сложено)"
    out = []
    for p0, p1, R in el:
        q0 = np.array([(ax - p0[0]) if flip else (p0[0] - ax), p0[1]])
        q1 = np.array([(ax - p1[0]) if flip else (p1[0] - ax), p1[1]])
        out.append((q0, q1, -R if flip else R))
    ch = _chain_elems([(a, b, r) for a, b, r in out])
    # цепочка должна начинаться у оси: если конец ближе к оси — развернуть
    if ch[-1][1][0] < ch[0][0][0] - 1e-9 and abs(ch[-1][1][0]) < abs(ch[0][0][0]):
        ch = [(b, a, -r) for a, b, r in reversed(ch)]
    h0 = min(min(e[0][1], e[1][1]) for e in ch)
    nodes = [[round(float(ch[0][0][0]), 4), round(float(ch[0][0][1] - h0), 4), 0.0]]
    for a, b, r in ch:
        gap = float(np.hypot(*(a - np.array([nodes[-1][0], nodes[-1][1] + h0]))))
        if gap > 1e-3:                                               # разрыв линии — соединяем прямой
            nodes.append([round(float(a[0]), 4), round(float(a[1] - h0), 4), 0.0])
        nodes.append([round(float(b[0]), 4), round(float(b[1] - h0), 4), round(float(r), 4) + 0.0])
    nodes = [[max(n[0], 0.0) + 0.0, n[1] + 0.0, n[2] + 0.0] for n in nodes]
    name = {"right": "справа (рисовали левую половину)", "left": "слева (правая половина)", "zero": "X = 0"}.get(how, f"X = {ax:g}")
    return nodes, name


def profile_nodes_from_dxf(path: str, axis="auto"):
    raw = read_dxf(path)
    segs = [s for p in raw.paths for s in p.segments]
    return profile_nodes_from_segments(segs, axis)


def nodes_to_left_poly(nodes):
    """Узлы профиля [[ρ, h, R], …] → левая половина для эскиза: вершины (−ρ, h) и выпуклости полилинии (bulge) на каждую вершину."""
    pts = [(-float(n[0]), float(n[1])) for n in nodes]
    bul = [0.0] * len(pts)
    for i in range(1, len(nodes)):
        r = float(nodes[i][2]) if len(nodes[i]) > 2 else 0.0
        if abs(r) < 1e-9:
            continue
        c = math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
        if c < 1e-9:
            continue
        R = max(abs(r), c / 2.0)
        th = 2.0 * math.asin(min(c / (2.0 * R), 1.0))
        bul[i - 1] = -math.copysign(math.tan(th / 4.0), r)            # зеркало по X меняет направление дуги
    return pts, bul


def v_params_from_profile(profile, tol: float = 0.06):
    """Профиль [[ρ, h], …] — это V-образная фреза? Возвращает (D, угол°, ширина кончика, высота) или None."""
    pts = np.asarray(profile, float)
    if len(pts) < 2:
        return None
    pts = pts[np.argsort(pts[:, 0], kind="stable")] if False else pts
    rmax = float(pts[:, 0].max())
    i_top = int(np.argmax(pts[:, 0] >= rmax - 1e-6))                 # первая точка с наибольшим ρ — конец клина (дальше — вертикаль хвостовика)
    seg = pts[:i_top + 1]
    if len(seg) < 2:
        return None
    flat = seg[seg[:, 1] <= 1e-6]
    r0 = float(flat[:, 0].max()) if len(flat) else 0.0               # ширина плоского кончика (половина)
    rise = seg[seg[:, 1] > 1e-6]
    if len(rise) == 0:
        return None
    a = np.array([r0, 0.0])
    b = seg[-1]
    if b[1] < 0.05 or b[0] - r0 < 0.05:
        return None
    d = (b - a) / np.hypot(*(b - a))
    for q in rise:                                                    # все точки клина лежат на одной прямой
        if abs((q[0] - a[0]) * d[1] - (q[1] - a[1]) * d[0]) > tol:
            return None
    ang = 2.0 * math.degrees(math.atan2(b[0] - r0, b[1]))
    return 2.0 * rmax, round(ang, 2), round(2.0 * r0, 3), float(b[1])
