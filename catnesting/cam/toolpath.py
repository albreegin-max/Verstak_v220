"""Траектория фрезы по раскладке листа: смещение контура на радиус фрезы, проходы по глубине, порядок обхода."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from ..export.writers import sheet_loops
from ..export.simplify import fit_arcs
from .post import Move, Post, ToolInfo


@dataclass
class CamSettings:
    """Значения по умолчанию взяты из рабочего проекта пользователя в ArtCAM (фреза 8 мм, 18000 об/мин, 12 м/мин, шаг по Z 10,
    последний проход 1 мм, встречное фрезерование, врезание по рампе зигзагом, безопасная Z 50, порядок «сверху вниз»)."""
    tool_diameter: float = 8.0
    tool_number: int = 1
    tool_desc: str = "Frez"
    rpm: float = 18000
    feed: float = 12000.0          # мм/мин по контуру (12 м/мин)
    plunge_feed: float = 12000.0   # мм/мин при врезании
    thickness: float = 16.0
    overcut: float = 0.2           # заглубление ниже плиты, мм (Z=0 — верх плиты): глубина 16,2 при толщине 16
    max_step: float = 10.0         # шаг по Z (макс. глубина за проход)
    last_pass: float = 1.0         # толщина последнего прохода (0 — не выделять)
    first_pass: float = 0.0        # глубина первого прохода (0 — не выделять): аккуратный первый заход
    clearance: float = 5.0         # высота быстрых перемещений над плитой (без рампы)
    home_z: float = 50.0           # безопасная высота (в посте [ZH])
    flat_tol: float = 0.01         # точность разбиения кривых на отрезки
    arc_tol: float = 0.025         # допуск замены отрезков дугами G2/G3
    arcs: bool = True
    holes_first: bool = True
    climb: bool = False            # False — встречное фрезерование (как в ArtCAM «Встречное»), True — попутное
    order: str = "top_down"        # top_down (сверху вниз) | nearest (ближайший сосед)
    ramp: bool = True              # врезание по рампе зигзагом вместо вертикального
    ramp_angle: float = 60.0       # макс. угол врезания, °
    ramp_len: float = 10.0         # макс. длина рампы, мм
    ramp_start: float = 1.0        # начальная высота врезания над уровнем, мм
    tab_n: int = 0                 # перемычки (tabs): сколько штук на контур (0 — без перемычек)
    tab_w: float = 6.0             # длина перемычки вдоль контура, мм
    tab_h: float = 3.0             # высота перемычки над низом плиты, мм


def _area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def loop_points(segs, tol: float) -> np.ndarray:
    pts = []
    for s in segs:
        a = np.asarray(s.flatten(tol), float)
        pts.extend(a if not pts else a[1:])
    p = np.array(pts)
    if len(p) > 1 and np.allclose(p[0], p[-1], atol=1e-6):
        p = p[:-1]
    keep = [0] + [i for i in range(1, len(p)) if np.hypot(*(p[i] - p[i - 1])) > 1e-6]
    return p[keep]


def clean_polygon(p: np.ndarray, tol: float = 5e-3) -> np.ndarray:
    """Убирает повторные вершины, «шипы» (линия туда-обратно) и вершины на одной прямой — из Базис/DXF они приходят
    часто, а смещение контура на них ломается (деление на ноль, ложное «фреза не помещается»)."""
    p = np.asarray(p, float)
    for _ in range(50):
        n = len(p)
        if n < 4:
            break
        e = np.roll(p, -1, axis=0) - p
        ln = np.hypot(e[:, 0], e[:, 1])
        keep = ln > tol
        if not keep.all():
            p = p[keep]
            continue
        prev = np.roll(e, 1, axis=0)                       # ребро, входящее в вершину i
        cross = prev[:, 0] * e[:, 1] - prev[:, 1] * e[:, 0]
        dot = (prev * e).sum(1)
        scale = np.roll(ln, 1) * ln
        drop = (np.abs(cross) <= 1e-9 * scale) & (dot < 0) | ((np.abs(cross) <= 1e-9 * scale) & (dot >= 0))   # шип или прямой
        if not drop.any():
            break
        i = int(np.argmax(drop))
        p = np.delete(p, i, axis=0)
    return p


def offset_loop(pts: np.ndarray, d: float):
    """Смещение замкнутого контура на d (d>0 — наружу, d<0 — внутрь). Скругление на выпуклых углах.
    Возвращает None, если контур схлопнулся (отверстие меньше фрезы)."""
    p = np.asarray(pts, float)
    if _area(p) < 0:
        p = p[::-1]
    p = clean_polygon(p)
    if len(p) < 3:
        return None
    n = len(p)
    e = np.roll(p, -1, axis=0) - p
    ln = np.hypot(e[:, 0], e[:, 1])
    e = e / ln[:, None]
    nor = np.stack([e[:, 1], -e[:, 0]], axis=1)          # наружная нормаль для контура против часовой
    out = []
    for i in range(n):
        n1, n2 = nor[i - 1], nor[i]
        cross = e[i - 1][0] * e[i][1] - e[i - 1][1] * e[i][0]
        dot = float(n1 @ n2)
        v = p[i]
        if cross * d > 1e-9:                              # внешний угол — дуга
            a1, a2 = math.atan2(n1[1], n1[0]), math.atan2(n2[1], n2[0])
            da = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
            k = max(1, int(abs(da) / math.radians(8)))
            for j in range(k + 1):
                a = a1 + da * j / k
                out.append(v + d * np.array([math.cos(a), math.sin(a)]))
        else:                                             # внутренний угол — пересечение смещённых прямых
            den = 1.0 + dot
            out.append(v + d * (n1 + n2) / max(den, 0.05))
    q = np.array(out)
    if d < 0 and not _clear_of(q, p, -d):
        return None
    return q


def _clear_of(q: np.ndarray, p: np.ndarray, dist: float) -> bool:
    """Все точки q лежат внутри p и не ближе dist (с допуском) к его границе — иначе контур схлопнулся."""
    a = p
    b = np.roll(p, -1, axis=0)
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-12)
    qa = q[:, None, :] - a[None, :, :]
    t = np.clip((qa * ab[None]).sum(2) / L2[None], 0, 1)
    proj = a[None] + t[..., None] * ab[None]
    dmin = np.hypot(*(q[:, None, :] - proj).transpose(2, 0, 1)).min(1)
    if (dmin < dist * 0.95).any():
        return False
    inside = np.zeros(len(q), bool)                       # чётно-нечётный тест луча
    for (x1, y1), (x2, y2) in zip(a, b):
        cond = (y1 > q[:, 1]) != (y2 > q[:, 1])
        xi = x1 + (q[:, 1] - y1) * (x2 - x1) / (y2 - y1 + 1e-18)
        inside ^= cond & (q[:, 0] < xi)
    return bool(inside.all())


def _closest_rotate(q: np.ndarray, pt: np.ndarray) -> np.ndarray:
    k = int(np.argmin(np.hypot(q[:, 0] - pt[0], q[:, 1] - pt[1])))
    return np.roll(q, -k, axis=0)


def sheet_toolpaths(sheet, cs: CamSettings):
    """-> (контуры [(точки, замкнут)], предупреждения). Порядок: отверстия, затем внешние контуры (ближайший сосед)."""
    r = cs.tool_diameter / 2.0
    warn: list[str] = []
    holes, outers = [], []
    for layer, segs in sheet_loops(sheet):
        pts = loop_points(segs, cs.flat_tol)
        if len(pts) < 3:
            continue
        q = offset_loop(pts, r if layer == "CUT_OUTER" else -r)
        if q is None:
            warn.append(f"Отверстие {abs(_area(pts)):.0f} мм² меньше фрезы Ø{cs.tool_diameter:g} — пропущено")
            continue
        # попутное фрезерование: наружный контур — против часовой, отверстие — по часовой
        ccw = _area(q) > 0
        want_ccw = (layer == "CUT_OUTER") == cs.climb
        if ccw != want_ccw:
            q = q[::-1]
        (outers if layer == "CUT_OUTER" else holes).append(q)

    def order(loops, start):
        if cs.order == "top_down":                       # сверху вниз, внутри ряда слева направо
            res = sorted(loops, key=lambda q: (-round(float(q[:, 1].max()), 0), float(q[:, 0].min())))
            res = [_closest_rotate(q, (float(q[:, 0].min()), float(q[:, 1].max()))) for q in res]
            return res, (res[-1][0] if res else np.array(start, float))
        left, res, cur = list(loops), [], np.array(start, float)
        while left:
            k = min(range(len(left)), key=lambda i: float(np.min(np.hypot(left[i][:, 0] - cur[0], left[i][:, 1] - cur[1]))))
            q = _closest_rotate(left.pop(k), cur)
            res.append(q)
            cur = q[0]
        return res, cur

    seq, cur = [], (0.0, 0.0)
    if cs.holes_first:
        h, cur = order(holes, cur)
        seq += h
    o, cur = order(outers, cur)
    seq += o
    if not cs.holes_first:
        h, cur = order(holes, cur)
        seq += h
    return [(q, True) for q in seq], warn


def passes(depth: float, step: float, last: float = 0.0, first: float = 0.0) -> list[float]:
    """Уровни Z (отрицательные). Первый проход — на глубину `first`, последний — толщиной `last`, между ними равные шаги не больше `step`."""
    top = first if (first > 0 and first < depth - 0.05) else 0.0
    bottom = depth - last if (last > 0 and depth - top > last + 0.05) else depth
    out = [-top] if top > 0 else []
    span = bottom - top
    if span > 0.05:
        n = max(1, math.ceil(span / step - 1e-9))
        out += [-(top + span * (k + 1) / n) for k in range(n)]
    if bottom < depth - 1e-9:
        out.append(-depth)
    return out or [-depth]


def _bulge_move(p0, p1, b: float, f=None) -> Move:
    c = np.asarray(p1, float) - np.asarray(p0, float)
    L = float(np.hypot(*c))
    r = L * (1 + b * b) / (4 * abs(b))
    nrm = np.array([-c[1], c[0]]) / L
    ctr = (np.asarray(p0, float) + np.asarray(p1, float)) / 2 + nrm * (L / 2) * (1 - b * b) / (2 * b)
    return Move("ccw" if b > 0 else "cw", x=float(p1[0]), y=float(p1[1]), i=float(ctr[0] - p0[0]), j=float(ctr[1] - p0[1]),
                r=(r if abs(b) <= 1 else -r), f=f)


def _cut_poly(pts: np.ndarray, cs: CamSettings) -> list[Move]:
    """Ломаная pts (первая точка — где стоим) на текущей глубине: дуги G2/G3 там, где отрезки ложатся на дугу."""
    pts = np.asarray(pts, float)
    if len(pts) < 2:
        return []
    if not cs.arcs:
        return [Move("feed", x=float(x), y=float(y), f=cs.feed) for x, y in pts[1:]]
    fa = fit_arcs(pts, cs.arc_tol)
    mv = []
    for k, (pt, b) in enumerate(fa):
        end = fa[k + 1][0] if k + 1 < len(fa) else pts[-1]
        if abs(b) < 1e-9 or float(np.hypot(*(np.asarray(end) - np.asarray(pt)))) < 1e-6:
            mv.append(Move("feed", x=float(end[0]), y=float(end[1]), f=cs.feed))
        else:
            mv.append(_bulge_move(pt, end, b, cs.feed))
    return mv


def _cut_loop(q: np.ndarray, cs: CamSettings, z: float | None) -> list[Move]:
    """Замкнутый контур, начиная с q[0], на текущей глубине."""
    return _cut_poly(np.vstack([q, q[:1]]), cs)


def tab_zones(per: float, n: int, w: float) -> list[tuple[float, float]]:
    """Перемычки по длине контура: n штук с равными промежутками, каждая длиной w; первая — не у самого начала (там врезание)."""
    if n <= 0 or w <= 0 or per <= 0:
        return []
    n = max(1, min(n, int(per // (w * 3.0)) or 1))
    return [(per * (k + 0.5) / n - w / 2.0, per * (k + 0.5) / n + w / 2.0) for k in range(n)]


def _split_by_length(q: np.ndarray, zones) -> list[tuple[np.ndarray, bool]]:
    """Замкнутый контур q (с q[0] в начале) → куски вдоль него: (ломаная, это_перемычка?). Границы перемычек вставляются точками."""
    pts = np.vstack([q, q[:1]])
    seg = np.hypot(*np.diff(pts, axis=0).T)
    cum = np.r_[0.0, np.cumsum(seg)]
    per = float(cum[-1])
    cuts = sorted({0.0, per, *[min(max(a, 0.0), per) for z in zones for a in z]})

    def at(s_: float):
        k = int(np.searchsorted(cum, s_, side="right")) - 1
        k = min(max(k, 0), len(seg) - 1)
        t = 0.0 if seg[k] < 1e-12 else (s_ - cum[k]) / seg[k]
        return pts[k] + (pts[k + 1] - pts[k]) * t

    out = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        if b - a < 1e-6:
            continue
        mid = at(a), *[pts[k] for k in range(len(pts)) if a + 1e-9 < cum[k] < b - 1e-9], at(b)
        in_tab = any(za - 1e-9 <= (a + b) / 2 <= zb + 1e-9 for za, zb in zones)
        out.append((np.array(mid, float), in_tab))
    return out


def _cut_loop_tabs(q: np.ndarray, cs: CamSettings, z: float) -> list[Move]:
    """Контур на глубине z с перемычками: на их участках фреза поднимается до верха перемычки и опускается обратно."""
    per = float(np.sum(np.hypot(*(np.roll(q, -1, axis=0) - q).T)))
    zones = tab_zones(per, cs.tab_n, cs.tab_w)
    z_top = -(cs.thickness - cs.tab_h)
    if not zones or z >= z_top - 1e-6 or cs.tab_h <= 0 or cs.tab_h >= cs.thickness:
        return _cut_loop(q, cs, z)
    mv: list[Move] = []
    for pts, tab in _split_by_length(q, zones):
        if tab:
            mv.append(Move("feed", z=float(z_top), f=cs.plunge_feed))
            mv += [Move("feed", x=float(x), y=float(y), f=cs.feed) for x, y in pts[1:]]
            mv.append(Move("feed", z=float(z), f=cs.plunge_feed))
        else:
            mv += _cut_poly(pts, cs)
    return mv


def _ramp_index(q: np.ndarray, want: float) -> int:
    """Индекс точки контура на расстоянии ~want мм (по длине) от q[0]."""
    d = np.hypot(*(np.roll(q, -1, axis=0) - q).T)
    cum = np.cumsum(d)
    total = float(cum[-1])
    want = min(want, total / 2.0)
    k = int(np.searchsorted(cum, want))
    return max(1, min(k + 1, len(q) - 1))


def _insert_at_length(q: np.ndarray, want: float):
    """Вставить в замкнутый контур вершину на расстоянии want мм (по длине) от q[0]. -> (контур, индекс новой вершины, периметр)."""
    n = len(q)
    nxt = np.roll(q, -1, axis=0)
    seg = np.hypot(*(nxt - q).T)
    per = float(seg.sum())
    want = max(0.0, min(want, per / 2.0))
    acc = 0.0
    for i in range(n):
        if acc + seg[i] >= want - 1e-9 and seg[i] > 1e-9:
            t = (want - acc) / seg[i]
            if t >= 1 - 1e-9:
                return q, (i + 1) % n if (i + 1) % n != 0 else n - 1, per
            if t <= 1e-9:
                return q, max(i, 1), per
            pt = q[i] + (nxt[i] - q[i]) * t
            return np.vstack([q[: i + 1], pt, q[i + 1:]]), i + 1, per
        acc += seg[i]
    return q, max(1, n - 1), per


def straight_entry(cs: CamSettings) -> bool:
    """Угол 90° — прямой вход (вертикально, без зигзага); меньше — наклонный вход под этим углом к поверхности."""
    return cs.ramp_angle >= 89.5


def _walk(pts, z0: float, z1: float, f: float) -> list[Move]:
    """Спуск вдоль ломаной pts (первая точка — где стоим) от z0 до z1 строго пропорционально пройденной длине."""
    d = np.hypot(*np.diff(np.asarray(pts, float), axis=0).T)
    tot = float(d.sum())
    out, acc = [], 0.0
    for m in range(1, len(pts)):
        acc += float(d[m - 1])
        z = z0 + (z1 - z0) * (acc / tot if tot > 1e-12 else 1.0)
        out.append(Move("feed", x=float(pts[m][0]), y=float(pts[m][1]), z=float(z), f=f))
    return out


class _Entry:
    """Заход в контур: зигзаг вдоль первых L мм контура, а на малых контурах (отверстия) — спираль."""

    def __init__(self, q: np.ndarray, cs: CamSettings):
        self.cs = cs
        self.tan = math.tan(math.radians(max(1.0, min(cs.ramp_angle, 89.0))))
        self.q, self.k, self.per = _insert_at_length(np.asarray(q, float), cs.ramp_len)
        self.helix = self.per <= 8.0 * max(cs.ramp_len, 1.0)
        self.at = 0
        if not self.helix:
            ramp = self.q[: self.k + 1]
            self.rlen = float(np.sum(np.hypot(*np.diff(ramp, axis=0).T)))

    def descend(self, z_from: float, z_to: float) -> list[Move]:
        """Опуститься с z_from до z_to; после вызова фреза стоит в начале (или конце входа) контура на глубине z_to."""
        cs, mv = self.cs, []
        dz = z_from - z_to
        if dz <= 1e-9:
            return mv
        if self.helix:                                      # спираль: целое число витков по контуру
            loop = np.vstack([self.q, self.q[:1]])
            laps = max(1, math.ceil(dz / max(self.per * self.tan, 1e-6) - 1e-9))
            for n in range(laps):
                za = z_from - dz * n / laps
                zb = z_from - dz * (n + 1) / laps
                mv += _walk(loop, za, zb, cs.plunge_feed)
            self.at = 0
            return mv
        legs = max(1, math.ceil(dz / max(self.rlen * self.tan, 1e-6) - 1e-9))
        for n in range(legs):
            za = z_from - dz * n / legs
            zb = z_from - dz * (n + 1) / legs
            pts = self.q[: self.k + 1] if self.at == 0 else self.q[: self.k + 1][::-1]
            mv += _walk(pts, za, zb, cs.plunge_feed)
            self.at = self.k if self.at == 0 else 0
        return mv

    def loop_from_here(self) -> np.ndarray:
        return np.roll(self.q, -self.at, axis=0)


def contour_moves(loops, cs: CamSettings) -> list[Move]:
    mv: list[Move] = []
    zs = passes(cs.thickness + cs.overcut, cs.max_step, cs.last_pass, cs.first_pass)
    for q, closed in loops:
        mv.append(Move("rapid", z=cs.home_z))
        mv.append(Move("rapid", x=float(q[0][0]), y=float(q[0][1])))
        if not (cs.ramp and len(q) >= 3) or straight_entry(cs):
            mv.append(Move("rapid", z=cs.clearance))
            for z in zs:
                mv.append(Move("feed", z=z, f=cs.plunge_feed))
                mv += _cut_loop_tabs(q, cs, z) if cs.tab_n else _cut_loop(q, cs, z)
            mv.append(Move("rapid", z=cs.home_z))
            continue
        ent = _Entry(q, cs)
        z_prev = cs.ramp_start
        mv.append(Move("rapid", z=cs.ramp_start))
        for z in zs:
            mv += ent.descend(z_prev, z)                    # вход на каждом проходе — заново, под заданным углом
            lp = ent.loop_from_here()
            mv += _cut_loop_tabs(lp, cs, z) if cs.tab_n else _cut_loop(lp, cs, z)    # дальше — по контуру на постоянной глубине
            z_prev = z
        mv.append(Move("rapid", z=cs.home_z))
    return mv


def pocket_moves(rings: list, cs: CamSettings, lifts=()) -> list[Move]:
    """Выборка: кольца от края к центру на каждой глубине без подъёма фрезы между кольцами (переход — подачей на глубине).
    Между уровнями по Z фреза лишь чуть поднимается и возвращается к началу первого кольца (уже очищенная зона)."""
    mv: list[Move] = []
    keep = [i for i, q in enumerate(rings) if q is not None and len(q) >= 3]
    lifts = {keep.index(i) for i in lifts if i in keep}
    rings = [np.asarray(rings[i], float) for i in keep]
    if not rings:
        return mv
    zs = passes(cs.thickness + cs.overcut, cs.max_step, 0.0, cs.first_pass)
    q0 = rings[0]
    use_ramp = cs.ramp and len(q0) >= 3 and not straight_entry(cs)
    ent = _Entry(q0, cs) if use_ramp else None
    mv.append(Move("rapid", z=cs.home_z))
    mv.append(Move("rapid", x=float(q0[0][0]), y=float(q0[0][1])))
    z_prev = cs.ramp_start if use_ramp else 0.0
    mv.append(Move("rapid", z=cs.ramp_start if use_ramp else cs.clearance))
    for li, z in enumerate(zs):
        if li > 0:                                          # к началу первого кольца по уже очищенному
            mv.append(Move("rapid", z=min(cs.clearance, z_prev + 1.0)))
            mv.append(Move("rapid", x=float(q0[0][0]), y=float(q0[0][1])))
            mv.append(Move("rapid", z=z_prev + 0.5))
            z_prev_r = z_prev + 0.5
            if ent is not None:
                ent.at = 0
        else:
            z_prev_r = z_prev
        if use_ramp:
            mv += ent.descend(z_prev_r, z)
            mv += _cut_loop(ent.loop_from_here(), cs, z)
        else:
            mv.append(Move("feed", z=z, f=cs.plunge_feed))
            mv += _cut_loop(q0, cs, z)
        for ri, q in enumerate(rings[1:], 1):
            if ri in lifts:                                  # другая ветка области: поднять, перейти, опуститься (не режем стенку)
                mv.append(Move("rapid", z=min(cs.clearance, z + 1.5)))
                mv.append(Move("rapid", x=float(q[0][0]), y=float(q[0][1])))
                mv.append(Move("feed", z=z, f=cs.plunge_feed))
            else:
                mv.append(Move("feed", x=float(q[0][0]), y=float(q[0][1]), f=cs.feed))
            mv += _cut_loop(q, cs, z)
        z_prev = z
    mv.append(Move("rapid", z=cs.home_z))
    return mv


def sheet_program(sheet, post: Post, cs: CamSettings, name: str = "sheet"):
    """Готовый текст управляющей программы для одного листа и предупреждения."""
    loops, warn = sheet_toolpaths(sheet, cs)
    if cs.arcs and not post.has_arcs:
        cs = replace(cs, arcs=False)                     # пост без G2/G3 — контур отрезками
    tool = ToolInfo(number=cs.tool_number, desc=f"{cs.tool_desc} D{cs.tool_diameter:g}", rpm=cs.rpm, home_z=cs.home_z)
    text = post.generate([(tool, contour_moves(loops, cs))], name,
                         (getattr(sheet, "width", 0), getattr(sheet, "height", 0), cs.thickness))
    return text, warn
