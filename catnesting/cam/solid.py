"""Твёрдотельная модель плиты после обработки (только numpy, без Qt).

Плита — объём толщиной T. Фреза — цилиндр радиуса r. Для каждой траектории пятно контакта (капсулы вдоль ходов на
конечной глубине) вычитается из плиты. Вместо картинки получается набор многоугольников:

* для каждого уровня дна z (0 — насквозь, T−глубина — выборки и глухие отверстия) — граница накопленной области
  «поверхность не выше z» (замкнутые ломаные; воздух слева по ходу);
* верхняя грань плиты = прямоугольник минус область самого глубокого уровня; стенки — вертикальные грани по границам.

Границы берутся изолинией знакового расстояния (marching squares с интерполяцией), поэтому они гладкие и точные
(~0.05 мм при шаге сетки 1 мм), а не «лесенка» растра.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .sim import path_moves


@dataclass
class Level:
    z: float                      # высота дна, мм над столом (0 — насквозь)
    loops: list = field(default_factory=list)       # границы накопленной области A_z: [(N,2)] в координатах листа, воздух слева
    floor: bool = True            # рисовать дно уровня; False — уровень лишь даёт стенку корпуса фасонной фрезы, дно рисует рельеф


@dataclass
class Solid:
    width: float
    height: float
    thickness: float
    g: float
    levels: list                  # по возрастанию z
    relief: object = None         # cam.relief.Relief — гладкий рельеф от фасонных фрез (или None)
    rquads: object = None         # четырёхугольники рельефа (n,4,3), уже без попавших в воздух/выборки прямых фрез
    rquads_lo: object = None      # то же, грубее (для вращения вида)
    rlod: object = None           # {шаг сетки в ячейках: четырёхугольники} — уровни детализации рельефа

    def stats(self) -> str:
        n = sum(len(l.loops) for l in self.levels)
        v = sum(len(q) for l in self.levels for q in l.loops)
        r = f" · рельеф {len(self.rquads)} граней" if self.rquads is not None and len(self.rquads) else ""
        return f"уровней {len(self.levels)} · контуров {n} · точек {v}{r}"


# ---------------------------------------------------------------- поле расстояния

def _stamp_sdf(phi: np.ndarray, g: float, x0, y0, x1, y1, r: float) -> None:
    """phi = min(phi, расстояние до отрезка − r) в окрестности отрезка. Узел (j,i) лежит в ((i−0.5)g, (j−0.5)g)."""
    Hn, Wn = phi.shape
    m = r + 1.5 * g
    ix0 = max(0, int(math.floor((min(x0, x1) - m) / g + 0.5)))
    ix1 = min(Wn, int(math.ceil((max(x0, x1) + m) / g + 0.5)) + 1)
    iy0 = max(0, int(math.floor((min(y0, y1) - m) / g + 0.5)))
    iy1 = min(Hn, int(math.ceil((max(y0, y1) + m) / g + 0.5)) + 1)
    if ix1 <= ix0 or iy1 <= iy0:
        return
    xs = (np.arange(ix0, ix1) - 0.5) * g
    ys = (np.arange(iy0, iy1) - 0.5) * g
    X, Y = np.meshgrid(xs, ys)
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    if L2 > 1e-12:
        t = np.clip(((X - x0) * dx + (Y - y0) * dy) / L2, 0.0, 1.0)
        d = np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy))
    else:
        d = np.hypot(X - x0, Y - y0)
    sub = phi[iy0:iy1, ix0:ix1]
    np.minimum(sub, (d - r).astype(np.float32), out=sub)


def _stamp_polyline(phi, g, pts, r, chunk=20.0):
    for k in range(len(pts) - 1):
        x0, y0 = pts[k]
        x1, y1 = pts[k + 1]
        L = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(L // chunk) + 1)
        if n == 1:
            _stamp_sdf(phi, g, x0, y0, x1, y1, r)
        else:
            for q in range(n):
                a, b = q / n, (q + 1) / n
                _stamp_sdf(phi, g, x0 + (x1 - x0) * a, y0 + (y1 - y0) * a, x0 + (x1 - x0) * b, y0 + (y1 - y0) * b, r)


# ---------------------------------------------------------------- marching squares

# угловые узлы клетки в осях (x вправо, y вверх): A(0,0) B(1,0) C(1,1) D(0,1); рёбра: T=AB, R=BC, B=CD(низ по j), L=AD
_CORN = {"A": (0, 0), "B": (1, 0), "C": (1, 1), "D": (0, 1)}
_MID = {"T": (0.5, 0), "R": (1, 0.5), "B": (0.5, 1), "L": (0, 0.5)}


def _entry(e1, e2, ref, ref_neg):
    """Ориентация отрезка e1→e2 так, чтобы «воздух» (φ<0) был слева."""
    p, q, r = _MID[e1], _MID[e2], _CORN[ref]
    cr = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    left_ok = (cr > 0) == ref_neg
    return (e1, e2) if left_ok else (e2, e1)


_CASES = {
    1: [("T", "L", "A", True)], 2: [("T", "R", "B", True)], 4: [("R", "B", "C", True)], 8: [("B", "L", "D", True)],
    14: [("T", "L", "A", False)], 13: [("T", "R", "B", False)], 11: [("R", "B", "C", False)], 7: [("B", "L", "D", False)],
    3: [("L", "R", "A", True)], 12: [("L", "R", "D", True)], 9: [("T", "B", "A", True)], 6: [("T", "B", "B", True)],
}
_SADDLE = {  # idx: (если центр<0, иначе)
    5: ([("T", "R", "B", False), ("B", "L", "D", False)], [("T", "L", "A", True), ("R", "B", "C", True)]),
    10: ([("T", "L", "A", False), ("R", "B", "C", False)], [("T", "R", "B", True), ("B", "L", "D", True)]),
}


def iso_loops(phi: np.ndarray, g: float) -> list:
    """Замкнутые ломаные изолинии φ=0; воздух (φ<0) слева по ходу. Координаты — листа (узел (j,i) → ((i−.5)g,(j−.5)g))."""
    Hn, Wn = phi.shape
    neg = phi < 0
    idx = (neg[:-1, :-1].astype(np.int8) | (neg[:-1, 1:].astype(np.int8) << 1)
           | (neg[1:, 1:].astype(np.int8) << 2) | (neg[1:, :-1].astype(np.int8) << 3))
    Hh = Hn * (Wn - 1)

    def eid(name, j, i):
        if name == "T":
            return j * (Wn - 1) + i
        if name == "B":
            return (j + 1) * (Wn - 1) + i
        if name == "L":
            return Hh + j * Wn + i
        return Hh + j * Wn + i + 1                         # R

    starts, ends = [], []

    def emit(cells, spec):
        j, i = cells
        if not len(j):
            return
        a, b = _entry(*spec)
        starts.append(eid(a, j, i))
        ends.append(eid(b, j, i))

    for code, specs in _CASES.items():
        j, i = np.nonzero(idx == code)
        for sp in specs:
            emit((j, i), sp)
    for code, (neg_c, pos_c) in _SADDLE.items():
        j, i = np.nonzero(idx == code)
        if not len(j):
            continue
        cen = (phi[j, i] + phi[j, i + 1] + phi[j + 1, i + 1] + phi[j + 1, i]) / 4.0
        m = cen < 0
        for sub, specs in ((m, neg_c), (~m, pos_c)):
            for sp in specs:
                emit((j[sub], i[sub]), sp)
    if not starts:
        return []
    S = np.concatenate(starts).astype(np.int64)
    E = np.concatenate(ends).astype(np.int64)
    nxt = dict(zip(S.tolist(), E.tolist()))
    seen = set()
    chains = []
    for s in nxt:
        if s in seen:
            continue
        ch = []
        cur = s
        while cur not in seen and cur in nxt:
            seen.add(cur)
            ch.append(cur)
            cur = nxt[cur]
        if len(ch) >= 3:
            chains.append(ch)
    if not chains:
        return []
    allid = np.concatenate([np.asarray(c, np.int64) for c in chains])
    horiz = allid < Hh
    X = np.empty(len(allid))
    Y = np.empty(len(allid))
    h = allid[horiz]
    j, i = h // (Wn - 1), h % (Wn - 1)
    v0, v1 = phi[j, i].astype(np.float64), phi[j, i + 1].astype(np.float64)
    t = v0 / np.where(np.abs(v0 - v1) < 1e-12, 1e-12, v0 - v1)
    X[horiz] = (i + t - 0.5) * g
    Y[horiz] = (j - 0.5) * g
    v = allid[~horiz] - Hh
    j, i = v // Wn, v % Wn
    v0, v1 = phi[j, i].astype(np.float64), phi[j + 1, i].astype(np.float64)
    t = v0 / np.where(np.abs(v0 - v1) < 1e-12, 1e-12, v0 - v1)
    X[~horiz] = (i - 0.5) * g
    Y[~horiz] = (j + t - 0.5) * g
    pts = np.column_stack([X, Y])
    out, k = [], 0
    for c in chains:
        out.append(pts[k:k + len(c)])
        k += len(c)
    return out


def simplify_loop(P: np.ndarray, tol: float, rounds: int = 4) -> np.ndarray:
    """Прореживание замкнутой ломаной: убираем вершины, отстоящие от прямой соседей меньше tol (чётные/нечётные по очереди)."""
    P = np.asarray(P, float)
    if tol <= 0 or len(P) < 8:
        return P
    for _ in range(rounds):
        before = len(P)
        for par in (0, 1):
            n = len(P)
            if n < 6:
                break
            ii = np.arange(par, n, 2)
            a, b, c = P[ii - 1], P[ii], P[(ii + 1) % n]
            ac = c - a
            L = np.hypot(ac[:, 0], ac[:, 1])
            cross = np.abs(ac[:, 0] * (b[:, 1] - a[:, 1]) - ac[:, 1] * (b[:, 0] - a[:, 0]))
            dist = np.where(L > 1e-12, cross / np.maximum(L, 1e-12), np.hypot(*(b - a).T))
            keep = np.ones(n, bool)
            keep[ii[dist < tol]] = False
            if keep.sum() < 3:
                break
            P = P[keep]
        if len(P) == before:
            break
    return P


def loop_area(P: np.ndarray) -> float:
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


# ---------------------------------------------------------------- построение

def _put(res, base_lvl, steps, poly, thickness, prof=False):
    for dz, rr in steps:
        lv = round(base_lvl + dz, 1)
        if lv < thickness - 0.05 or len(steps) == 1:
            res.setdefault(lv, []).append((poly, rr, prof))


def _levels_of(paths, thickness):
    """{уровень дна: [ломаные оси фрезы с радиусом]} по рабочим ходам на конечной глубине каждой траектории."""
    res: dict = {}
    for p in paths:
        if not p.enabled:
            continue
        moves = path_moves(p)
        zs = [m.z for m in moves if m.kind == "feed" and m.z is not None]
        if not zs:
            continue
        zmin = min(zs)
        base_lvl = max(thickness + zmin, 0.0)
        r = p.tool.diameter / 2.0
        if p.tool.is_profile:                                               # скос профиля — гладкий рельеф (cam.relief);
            hR = float(p.tool.profile_h(r))                                 # здесь — только вертикальная стенка корпуса фрезы выше края профиля
            if not math.isfinite(hR) or base_lvl + hR >= thickness - 0.05:
                continue
            steps = [(hR, r)]
        else:
            steps = [(0.0, r)]
        x = y = 0.0
        z = 50.0
        poly = []
        for m in moves:
            nx = x if m.x is None else m.x
            ny = y if m.y is None else m.y
            nz = z if m.z is None else m.z
            if m.kind == "feed" and max(z, nz) <= zmin + 0.05:                  # ход на конечной глубине
                if poly and abs(poly[-1][0] - x) < 1e-6 and abs(poly[-1][1] - y) < 1e-6:
                    poly.append((nx, ny))
                else:
                    if len(poly) >= 1:
                        _put(res, base_lvl, steps, np.array(poly), thickness, p.tool.is_profile)
                    poly = [(x, y), (nx, ny)]
            x, y, z = nx, ny, nz
        if poly:
            _put(res, base_lvl, steps, np.array(poly), thickness, p.tool.is_profile)
    return res


def _profile_footprints(paths, thickness):
    """След фасонных фрез на верхней грани: радиус ρ, где поверхность фрезы ещё ниже верха плиты."""
    from .relief import profile_passes
    out = []
    for poly, z0, tool in profile_passes(paths, thickness):
        R = tool.diameter / 2.0
        rho = np.linspace(0.0, R, 400)
        ok = (z0 + tool.profile_h(rho)) < thickness - 0.01
        if ok.any():
            out.append((poly, float(rho[ok].max()) + 0.05))
    return out


def build_solid(width: float, height: float, thickness: float, paths: list, g: float = 1.0, cap: float = 6e6,
                tol: float = 0.04, progress=None) -> Solid:
    thickness = float(max(thickness, 0.5))
    lv = _levels_of(paths, thickness)
    fp = _profile_footprints(paths, thickness)                          # [(ломаная, радиус следа на верхней грани)] фасонных проходов
    rp = [r for v in lv.values() for _p, r, pf in v if pf] + [r for _q, r in fp]
    if rp:                                                              # узкая фасонная фреза: стенка корпуса нужна точнее (шаг ~R/5, не грубее 1 мм)
        g = min(g, max(min(rp) / 5.0, 0.3))
        cap = max(cap, 2.5e7)
    while (width / g + 3) * (height / g + 3) > cap:
        g *= 1.25
    nx, ny = int(math.ceil(width / g)), int(math.ceil(height / g))
    levels: list = []
    cum = None
    total = sum(len(v) for v in lv.values()) or 1
    done = 0
    for z in sorted(lv):
        phi = np.full((ny + 2, nx + 2), 1e3, np.float32)
        for poly, r, _pf in lv[z]:
            _stamp_polyline(phi, g, poly, r)
            done += 1
            if progress:
                progress(done, total)
        cum = phi if cum is None else np.minimum(cum, phi)
        edge = cum.copy()
        edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = g          # рамка из «материала»: контуры замкнуты в пределах листа
        loops = [simplify_loop(q, tol) for q in iso_loops(edge, g)]
        loops = [q for q in loops if len(q) >= 3 and abs(loop_area(q)) > 0.05]
        levels.append(Level(float(z), loops, floor=not all(pf for _, _, pf in lv[z])))
    if fp:                                                              # отверстие в верхней грани по следу скоса профиля (рельеф виден через него)
        phi = np.full((ny + 2, nx + 2), 1e3, np.float32)
        for poly, r in fp:
            _stamp_polyline(phi, g, poly, r)
        cum = phi if cum is None else np.minimum(cum, phi)
        edge = cum.copy()
        edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = g
        loops = [simplify_loop(q, tol) for q in iso_loops(edge, g)]
        loops = [q for q in loops if len(q) >= 3 and abs(loop_area(q)) > 0.05]
        levels.append(Level(float(thickness - 0.02), loops, floor=False))
    sol = Solid(float(width), float(height), thickness, g, levels)
    try:
        from .relief import build_relief
        rel = build_relief(width, height, thickness, paths)
    except Exception:                                                        # рельеф — украшение: сбой не должен ронять вид
        rel = None
    if rel is not None:
        def _clean(Q):
            if len(Q) and levels:                                            # грани внутри более глубоких прямых вырезов не рисуем
                C = Q[:, :, :2].mean(1)
                zc = Q[:, :, 2].mean(1)
                keep = np.ones(len(Q), bool)
                for lv in levels:
                    if not lv.loops:
                        continue
                    m = keep & (zc > lv.z + 0.01)
                    if m.any():
                        idx = np.nonzero(m)[0]
                        keep[idx[_inside_many(C[idx], lv.loops)]] = False
                Q = Q[keep]
            return Q
        sol.relief = rel
        sol.rlod = {k: _clean(rel.quads(k)) for k in (1, 2, 4, 8, 16)}
        sol.rquads, sol.rquads_lo = sol.rlod[1], sol.rlod[4]
    return sol


# ---------------------------------------------------------------- стенки для 3D-вида

def _inside_many(P: np.ndarray, loops, chunk: int = 400) -> np.ndarray:
    """Какие из точек P (m,2) лежат внутри области, заданной контурами (чётность пересечений луча по всем контурам)."""
    m = len(P)
    parity = np.zeros(m, bool)
    for q in loops:
        if len(q) < 3:
            continue
        px, py = q[:, 0][None, :], q[:, 1][None, :]
        qx, qy = np.roll(q[:, 0], -1)[None, :], np.roll(q[:, 1], -1)[None, :]
        for a in range(0, m, chunk):
            x, y = P[a:a + chunk, 0][:, None], P[a:a + chunk, 1][:, None]
            cond = (py > y) != (qy > y)
            with np.errstate(divide="ignore", invalid="ignore"):
                xi = px + (y - py) * (qx - px) / (qy - py)
            parity[a:a + chunk] ^= (np.count_nonzero(cond & (x < xi), axis=1) % 2).astype(bool)
    return parity


def level_walls(levels, T: float, eps: float = 0.3):
    """Стенки уровней: для каждого уровня [(z, [контуры])] -> (S0, S1, N, top) — отрезки границы, единичные нормали в сторону воздуха
    и высота верха каждой стенки. Стенка идёт вверх, пока снаружи (в воздухе) выше уже не открывается более широкая выборка:
    сквозное отверстие внутри выборки — стенка только до дна выборки, а не до верха плиты."""
    out = []
    for k, (z, loops) in enumerate(levels):
        S0, S1, N = [], [], []
        for q in loops:
            if len(q) < 2:
                continue
            nxt = np.roll(q, -1, axis=0)
            dv = nxt - q
            nrm = np.column_stack([-dv[:, 1], dv[:, 0]])
            ln = np.hypot(nrm[:, 0], nrm[:, 1])
            ok = ln > 1e-9
            S0.append(q[ok])
            S1.append(nxt[ok])
            N.append(nrm[ok] / ln[ok, None])
        if not S0:
            zz = np.zeros((0, 2))
            out.append((zz, zz, zz, np.zeros(0)))
            continue
        S0, S1, N = np.vstack(S0), np.vstack(S1), np.vstack(N)
        top = np.full(len(S0), float(T))
        pts = (S0 + S1) / 2.0 + N * eps
        left = np.arange(len(S0))
        for j in range(k + 1, len(levels)):
            if not len(left):
                break
            ins = _inside_many(pts[left], levels[j][1])
            top[left[ins]] = levels[j][0]
            left = left[~ins]
        out.append((S0, S1, N, top))
    return out
