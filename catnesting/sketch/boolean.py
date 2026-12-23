"""Булевы операции над областями (списки замкнутых контуров): объединение, вычитание, пересечение.

Область — список контуров (N,2); внешние идут против часовой, дыры — по часовой. Принадлежность точки — чётно-нечётная.
Метод: рёбра обеих областей режутся в точках пересечения, каждое ребро классифицируется (внутри / снаружи / на границе другой
области), нужные рёбра собираются в контуры. Дуги превращаются в ломаные (допуск ~0.02 мм) — на ЧПУ дуги восстановит fit_arcs.
"""
from __future__ import annotations

import numpy as np

EPS = 1e-7


def signed_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def ccw(p: np.ndarray) -> np.ndarray:
    return p if signed_area(p) >= 0 else p[::-1].copy()


def _edges(loops):
    out = []
    for lp in loops:
        n = len(lp)
        for i in range(n):
            out.append((lp[i], lp[(i + 1) % n]))
    return out


def _seg_arrays(loops):
    a = np.vstack([lp for lp in loops])
    b = np.vstack([np.roll(lp, -1, axis=0) for lp in loops])
    return a, b


def points_in_region(pts: np.ndarray, loops) -> np.ndarray:
    """Чётно-нечётное правило для набора контуров; pts (M,2) -> bool (M,)."""
    inside = np.zeros(len(pts), bool)
    x, y = pts[:, 0], pts[:, 1]
    for lp in loops:
        xi, yi = lp[:, 0], lp[:, 1]
        xj, yj = np.roll(xi, 1), np.roll(yi, 1)
        for k in range(len(lp)):
            cond = (yi[k] > y) != (yj[k] > y)
            if not cond.any():
                continue
            xin = (xj[k] - xi[k]) * (y - yi[k]) / (yj[k] - yi[k] + 1e-300) + xi[k]
            inside ^= cond & (x < xin)
    return inside


def _split_points(loops, others) -> list[list[np.ndarray]]:
    """Для каждого контура — вершины с добавленными точками пересечения/касания с рёбрами другой области."""
    oa, ob = _seg_arrays(others)
    res = []
    for lp in loops:
        n = len(lp)
        new = []
        for i in range(n):
            p, q = lp[i], lp[(i + 1) % n]
            d = q - p
            L2 = float(d @ d)
            pts = [(0.0, p)]
            if L2 > EPS:
                e = ob - oa
                den = d[0] * e[:, 1] - d[1] * e[:, 0]
                w = oa - p
                with np.errstate(divide="ignore", invalid="ignore"):
                    t = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / den
                    u = (w[:, 0] * d[1] - w[:, 1] * d[0]) / den
                ok = (np.abs(den) > 1e-12) & (t > 1e-9) & (t < 1 - 1e-9) & (u > -1e-9) & (u < 1 + 1e-9)
                for tt in t[ok]:
                    pts.append((float(tt), p + tt * d))
                # вершины другой области, лежащие на этом ребре (касание и совпадающие участки)
                v = oa - p
                tv = (v @ d) / L2
                dist = np.abs(v[:, 0] * d[1] - v[:, 1] * d[0]) / np.sqrt(L2)
                okv = (dist < 1e-6) & (tv > 1e-9) & (tv < 1 - 1e-9)
                for tt in tv[okv]:
                    pts.append((float(tt), p + tt * d))
            pts.sort(key=lambda z: z[0])
            new += [z[1] for z in pts]
        res.append(new)
    return res


def _classify(mids: np.ndarray, dirs: np.ndarray, others):
    """0 — снаружи, 1 — внутри, 2 — на границе в ту же сторону, 3 — на границе навстречу."""
    oa, ob = _seg_arrays(others)
    e = ob - oa
    L2 = np.maximum((e ** 2).sum(1), 1e-18)
    state = np.zeros(len(mids), int)
    state[points_in_region(mids, others)] = 1
    for s in range(0, len(mids), 256):
        m = mids[s:s + 256]
        t = np.clip(((m[:, None, :] - oa[None]) * e[None]).sum(2) / L2[None], 0, 1)
        proj = oa[None] + t[..., None] * e[None]
        dist = np.hypot(*(proj - m[:, None, :]).transpose(2, 0, 1))
        j = dist.argmin(1)
        dmin = dist[np.arange(len(m)), j]
        on = dmin < 1e-5
        dot = (dirs[s:s + 256] * e[j]).sum(1)
        for k in np.nonzero(on)[0]:
            state[s + k] = 2 if dot[k] > 0 else 3
    return state


def _chain(edges) -> list[np.ndarray]:
    key = lambda p: (round(float(p[0]) / 1e-6), round(float(p[1]) / 1e-6))
    starts: dict = {}
    for i, (a, b) in enumerate(edges):
        starts.setdefault(key(a), []).append(i)
    used = [False] * len(edges)
    loops = []
    for i in range(len(edges)):
        if used[i]:
            continue
        loop = []
        j = i
        guard = 0
        while j is not None and not used[j] and guard < len(edges) + 5:
            used[j] = True
            a, b = edges[j]
            loop.append(a)
            nxt = [k for k in starts.get(key(b), []) if not used[k]]
            j = nxt[0] if nxt else None
            guard += 1
        if len(loop) >= 3:
            lp = np.array(loop)
            if abs(signed_area(lp)) > 1e-6:
                loops.append(lp)
    return loops


def _simplify(lp: np.ndarray, tol: float = 0.003) -> np.ndarray:
    """Убрать вершины, лежащие на прямой между соседями."""
    if len(lp) < 4:
        return lp
    keep = []
    n = len(lp)
    for i in range(n):
        a, b, c = lp[i - 1], lp[i], lp[(i + 1) % n]
        ab, ac = c - a, b - a
        L = float(np.hypot(*ab))
        if L < 1e-12 or abs(ab[0] * ac[1] - ab[1] * ac[0]) / L > tol or float(ac @ ab) < 0:
            keep.append(b)
    return np.array(keep) if len(keep) >= 3 else lp


def combine(op: str, A: list, B: list) -> list:
    """op: union | diff (A−B) | inter. A и B — области (списки контуров). Результат — область."""
    A = [np.asarray(x, float) for x in A]
    B = [np.asarray(x, float) for x in B]
    sa = _split_points(A, B)
    sb = _split_points(B, A)

    def edges_of(split):
        out = []
        for pts in split:
            n = len(pts)
            for i in range(n):
                p, q = np.asarray(pts[i]), np.asarray(pts[(i + 1) % n])
                if float(np.hypot(*(q - p))) > 1e-9:
                    out.append((p, q))
        return out

    ea, eb = edges_of(sa), edges_of(sb)

    def cls(edges, others):
        if not edges:
            return np.zeros(0, int)
        mids = np.array([(p + q) / 2 for p, q in edges])
        dirs = np.array([q - p for p, q in edges])
        return _classify(mids, dirs, others)

    ca, cb = cls(ea, B), cls(eb, A)
    out = []
    if op == "union":
        out += [e for e, s in zip(ea, ca) if s in (0, 2)]
        out += [e for e, s in zip(eb, cb) if s == 0]
    elif op == "inter":
        out += [e for e, s in zip(ea, ca) if s in (1, 2)]
        out += [e for e, s in zip(eb, cb) if s == 1]
    elif op == "diff":
        out += [e for e, s in zip(ea, ca) if s in (0, 3)]
        out += [(q, p) for (p, q), s in zip(eb, cb) if s == 1]
    else:
        raise ValueError(op)
    return [_simplify(lp) for lp in _chain(out)]


def region_area(loops) -> float:
    return sum(signed_area(lp) for lp in loops)


def _region_area(loops) -> float:
    tot = 0.0
    for lp in loops:
        x, y = np.asarray(lp, float).T
        tot += 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
    return tot


def union_hollow(A: list, B: list) -> list:
    """Объединение, но если один объект целиком лежит внутри другого — получается один объект с пустотой (как «Объединить» Ctrl+L в CorelDRAW):
    внешний контур + вложенный как дыра. В остальных случаях — обычная сумма областей."""
    aa, ab = abs(_region_area(A)), abs(_region_area(B))
    ai = abs(_region_area(combine("inter", A, B)))
    tol = 1e-6 * max(aa, ab, 1.0)
    if ai > tol:
        if abs(ai - ab) <= tol and aa > ab + tol:           # B внутри A
            return [np.asarray(x, float) for x in A] + [np.asarray(x, float)[::-1].copy() for x in B]
        if abs(ai - aa) <= tol and ab > aa + tol:           # A внутри B
            return [np.asarray(x, float) for x in B] + [np.asarray(x, float)[::-1].copy() for x in A]
    return combine("union", A, B)


SNAP_TOL = 0.3          # мм: вершины, лежащие ближе этого к чужому контуру, считаются «хотели совпасть»


def snap_to(B: list, A: list, tol: float = SNAP_TOL) -> list:
    """Подтягивает вершины контуров B к контурам A (сначала к вершинам, потом к рёбрам), если они ближе tol.
    Так вычитание/объединение почти одинаковых по размеру деталей не оставляет «остатков» шириной в сотые доли мм."""
    from scipy.spatial import cKDTree
    A = [np.asarray(l, float) for l in A if len(l) >= 2]
    if not A or tol <= 0:
        return [np.asarray(l, float).copy() for l in B]
    av = np.vstack(A)
    tree = cKDTree(av)
    a0 = np.vstack([l for l in A])
    a1 = np.vstack([np.roll(l, -1, axis=0) for l in A])
    ab = a1 - a0
    L2 = np.maximum((ab ** 2).sum(1), 1e-12)
    out = []
    for lp in B:
        P = np.asarray(lp, float).copy()
        d, idx = tree.query(P)
        near_v = d <= tol
        P[near_v] = av[idx[near_v]]
        rest = np.where(~near_v)[0]
        for s in range(0, len(rest), 400):
            ii = rest[s:s + 400]
            Q = P[ii][:, None, :]
            t = np.clip(((Q - a0[None]) * ab[None]).sum(2) / L2[None], 0, 1)
            proj = a0[None] + t[..., None] * ab[None]
            dd = np.hypot(*(proj - Q).transpose(2, 0, 1))
            j = dd.argmin(1)
            ok = dd[np.arange(len(ii)), j] <= tol
            P[ii[ok]] = proj[np.arange(len(ii)), j][ok]
        # убрать подряд идущие совпавшие вершины
        keep = [0]
        for k in range(1, len(P)):
            if float(np.hypot(*(P[k] - P[keep[-1]]))) > 1e-9:
                keep.append(k)
        if len(keep) > 1 and float(np.hypot(*(P[keep[-1]] - P[keep[0]]))) <= 1e-9:
            keep.pop()
        out.append(P[keep])
    return out


def drop_slivers(loops: list, tol: float = SNAP_TOL) -> list:
    """Выбрасывает контуры-«волоски»: средняя ширина (2·площадь/периметр) меньше половины tol."""
    res = []
    for lp in loops:
        P = np.asarray(lp, float)
        if len(P) < 3:
            continue
        a = abs(0.5 * float(np.sum(P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1])))
        per = float(np.hypot(*(np.roll(P, -1, axis=0) - P).T).sum())
        if per < 1e-9 or 2 * a / per < tol * 0.5 or a < 0.02:
            continue
        res.append(lp)
    return res
