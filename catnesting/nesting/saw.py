"""Раскрой под панельную пилу (гильотинный): детали — прямоугольники, резы идут от края до края.

Как в БАЗИС-Мебельщик:
  * ширина диска пилы (рез) отнимается между всеми соседними деталями;
  * обрезка кромок листа — settings.margin;
  * криволинейная деталь пилится габаритной рамкой: берётся прямоугольник минимальной площади на оптимальном
    развороте детали (круг и обруч — квадрат, дуга — прямоугольник); если деталь с текстурой — разворот только по текстуре;
  * текстура: деталь с волокнами не поворачивается на 90° (если включено «беречь текстуру»);
  * глубина оптимизации 1..5 — сколько времени и перестановок тратится на поиск лучшего раскроя;
  * лимит листов, автоподбор количества деталей и комплектов работают через общий слой nest() — как у фрезеровки.

Алгоритм: свободные прямоугольники + гильотинное деление (каждое деление — сквозной рез), случайные правила
выбора места и деления, затем локальный поиск перестановками порядка деталей в пределах бюджета времени.
"""
from __future__ import annotations

import math
import random
import time

import numpy as np

from ..core.geometry import apply_mat, mat_rotate, mat_translate
from ..core.model import PartGroup
from ..core.project import SheetSettings
from .engine import NestResult, NestSheet, PlacedPart, compute_stats

DEPTH_SECONDS = {1: 0.4, 2: 1.5, 3: 5.0, 4: 15.0, 5: 45.0}
DEPTH_NAMES = {1: "быстро", 2: "умеренно", 3: "оптимально", 4: "глубоко", 5: "максимально"}


# ------------------------------------------------------------------ габаритная рамка детали
def _hull(poly: np.ndarray) -> np.ndarray:
    try:
        from scipy.spatial import ConvexHull
        return poly[ConvexHull(poly).vertices]
    except Exception:  # noqa: BLE001
        return poly


def min_area_rect_angle(poly: np.ndarray) -> tuple[float, float, float]:
    """Угол (градусы) поворота детали, при котором её габарит по осям — прямоугольник минимальной площади.
    Возвращает (угол, ширина, высота) после поворота."""
    hp = _hull(np.asarray(poly, float))
    e = np.roll(hp, -1, axis=0) - hp
    ang = np.arctan2(e[:, 1], e[:, 0])
    best = None
    for a in np.unique(np.round(ang, 9)):
        c, s = math.cos(-a), math.sin(-a)
        r = hp @ np.array([[c, -s], [s, c]]).T
        w = float(r[:, 0].max() - r[:, 0].min())
        h = float(r[:, 1].max() - r[:, 1].min())
        if best is None or w * h < best[0] - 1e-9:
            best = (w * h, math.degrees(-a), w, h)
    if best is None:
        return 0.0, 0.0, 0.0
    return best[1], best[2], best[3]


class _Piece:
    """Деталь для пилы: до двух ориентаций (0 и +90°), у каждой матрица и габарит."""
    __slots__ = ("gi", "o", "rot90")

    def __init__(self, gi: int, g: PartGroup, s: SheetSettings):
        self.gi = gi
        poly = g.sample.outer.polygon
        grain_locked = bool(s.keep_texture and g.grain)
        base = 90.0 if (grain_locked and s.texture_vertical) else 0.0
        a0 = base
        mode = 3 if s.free_rotation else g.rotation
        if not grain_locked and mode >= 1 and (getattr(s, "bbox_tilt", True) or mode >= 3):
            ang, w, h = min_area_rect_angle(poly)
            w0, h0 = _bbox_wh(poly, 0.0)
            if w * h < 0.995 * w0 * h0:               # криволинейная/косая деталь: рамка на оптимальном развороте
                a0 = ang
        self.rot90 = (not grain_locked) and mode >= 2
        self.o = []
        for k in range(2 if self.rot90 else 1):
            a = a0 + 90.0 * k
            R = mat_rotate(math.radians(a))
            pts = apply_mat(R, poly)
            mn = pts.min(axis=0)
            mx = pts.max(axis=0)
            self.o.append((mat_translate(-mn[0], -mn[1]) @ R, float(mx[0] - mn[0]), float(mx[1] - mn[1]), a))


def _bbox_wh(poly, a):
    pts = apply_mat(mat_rotate(math.radians(a)), poly)
    return float(pts[:, 0].max() - pts[:, 0].min()), float(pts[:, 1].max() - pts[:, 1].min())


# ------------------------------------------------------------------ упаковка
class _FreeSheet:
    __slots__ = ("free", "placed", "cuts")

    def __init__(self, W: float, H: float):
        self.free = [(0.0, 0.0, W, H)]
        self.placed = []          # (индекс детали, ориентация, x, y)
        self.cuts = []            # линии резов (x0, y0, x1, y1) в координатах поля раскладки


def _pack(order, pieces, W, H, kerf, limit, rule, split_rule, deadline=None):
    """Один проход. order — список индексов деталей (с повторами по количеству). Возвращает (листы, не уложено)."""
    sheets: list[_FreeSheet] = []
    unplaced = []
    for pi in order:
        pc = pieces[pi]
        done = False
        for sh in sheets + [None]:
            if sh is None:
                if limit > 0 and len(sheets) >= limit:
                    break
                sh = _FreeSheet(W + kerf, H + kerf)
                trial = _place(sh, pc, pi, kerf, rule, split_rule)
                if trial:
                    sheets.append(sh)
                    done = True
                break
            if _place(sh, pc, pi, kerf, rule, split_rule):
                done = True
                break
        if not done:
            unplaced.append(pi)
    return sheets, unplaced


def _place(sh: _FreeSheet, pc: _Piece, pi: int, kerf: float, rule: int, split_rule: int) -> bool:
    best = None
    for k, (_M, w, h, _a) in enumerate(pc.o):
        iw, ih = w + kerf, h + kerf
        for fi, (x, y, fw, fh) in enumerate(sh.free):
            if iw > fw + 1e-6 or ih > fh + 1e-6:
                continue
            lw, lh = fw - iw, fh - ih
            if rule == 0:                    # наименьшая остаточная площадь
                sc = (fw * fh - iw * ih, min(lw, lh))
            elif rule == 1:                  # короткая сторона остатка
                sc = (min(lw, lh), max(lw, lh))
            elif rule == 2:                  # длинная сторона остатка
                sc = (max(lw, lh), min(lw, lh))
            else:                            # в нижний левый угол
                sc = (y, x)
            if best is None or sc < best[0]:
                best = (sc, k, fi)
    if best is None:
        return False
    _sc, k, fi = best
    x, y, fw, fh = sh.free.pop(fi)
    _M, w, h, _a = pc.o[k]
    iw, ih = w + kerf, h + kerf
    lw, lh = fw - iw, fh - ih
    if split_rule == 0:
        horizontal = lw < lh                 # делим по короткой стороне остатка
    elif split_rule == 1:
        horizontal = lw >= lh
    elif split_rule == 2:
        horizontal = fw * lh >= lw * fh      # максимальный цельный остаток
    else:
        horizontal = fw >= fh
    if horizontal:                           # первый рез — вдоль листа на высоте детали, на всю ширину свободной области
        if lh > 1e-6:
            sh.free.append((x, y + ih, fw, lh))
            sh.cuts.append((x, y + ih - kerf / 2, x + fw - kerf, y + ih - kerf / 2))
        if lw > 1e-6:
            sh.free.append((x + iw, y, lw, ih))
            sh.cuts.append((x + iw - kerf / 2, y, x + iw - kerf / 2, y + ih - kerf))
    else:
        if lw > 1e-6:
            sh.free.append((x + iw, y, lw, fh))
            sh.cuts.append((x + iw - kerf / 2, y, x + iw - kerf / 2, y + fh - kerf))
        if lh > 1e-6:
            sh.free.append((x, y + ih, iw, lh))
            sh.cuts.append((x, y + ih - kerf / 2, x + iw - kerf, y + ih - kerf / 2))
    sh.placed.append((pi, k, x, y))
    return True


def _score(sheets, unplaced, pieces):
    n_un = len(unplaced)
    n = len(sheets)
    last = 0.0
    if sheets:
        sh = sheets[-1]
        last = max((x + pieces[pi].o[k][1] for pi, k, x, _y in sh.placed), default=0.0) * \
            max((y + pieces[pi].o[k][2] for pi, k, _x, y in sh.placed), default=0.0)
    return (n_un, n, last)


# ------------------------------------------------------------------ вход
def saw_nest(entries: list[PartGroup], settings: SheetSettings, progress=None, cancel=None,
             fixed=None, locked=None) -> list[NestResult]:
    groups = list(entries)
    kerf = max(0.0, float(getattr(settings, "saw_kerf", 4.0)))
    depth = int(min(5, max(1, getattr(settings, "saw_depth", 3))))
    W, H = settings.usable_w, settings.usable_h
    active = [i for i, g in enumerate(groups) if g.enabled and g.qty > 0]
    pieces = {i: _Piece(i, groups[i], settings) for i in active}
    order0, too_big = [], {}
    for i in active:
        fits = any(w <= W + 1e-6 and h <= H + 1e-6 for _M, w, h, _a in pieces[i].o)
        if not fits:
            too_big[i] = groups[i].qty
        else:
            order0 += [i] * groups[i].qty
    limit = settings.count
    rng = random.Random(7)

    def area(i):
        return pieces[i].o[0][1] * pieces[i].o[0][2]

    heur = {
        "по площади": sorted(order0, key=lambda i: -area(i)),
        "по длинной стороне": sorted(order0, key=lambda i: -max(pieces[i].o[0][1:3])),
        "по ширине": sorted(order0, key=lambda i: -pieces[i].o[0][1]),
        "по высоте": sorted(order0, key=lambda i: -pieces[i].o[0][2]),
        "по периметру": sorted(order0, key=lambda i: -(pieces[i].o[0][1] + pieces[i].o[0][2])),
    }
    pool = []                                  # (оценка, имя, порядок, правило, правило деления, листы, не уложено)

    def evaluate(order, rule, srule, name):
        sheets, un = _pack(order, pieces, W, H, kerf, limit, rule, srule)
        sc = _score(sheets, un, pieces)
        pool.append((sc, name, order, rule, srule, sheets, un))
        return sc

    budget = DEPTH_SECONDS[depth]
    t0 = time.time()
    lower = math.ceil(sum(area(i) for i in order0) / max(W * H, 1.0)) if order0 else 0
    best = None
    for name, order in heur.items():
        for rule in range(4):
            for srule in range(4):
                sc = evaluate(order, rule, srule, name)
                if best is None or sc < best[0]:
                    best = (sc, order, rule, srule, name)
        if cancel and cancel():
            raise InterruptedError
    if progress:
        progress(0.1, "Пила: начальные раскладки готовы")
    # локальный поиск: перестановки порядка, правила меняются случайно
    it = 0
    while order0 and time.time() - t0 < budget and not (best[0][0] == 0 and best[0][1] <= lower):
        it += 1
        if cancel and cancel():
            raise InterruptedError
        order = list(best[1])
        for _ in range(rng.choice((1, 1, 2, 3))):
            a, b = rng.randrange(len(order)), rng.randrange(len(order))
            if rng.random() < 0.5:
                order[a], order[b] = order[b], order[a]
            else:
                order.insert(b, order.pop(a))
        rule = best[2] if rng.random() < 0.6 else rng.randrange(4)
        srule = best[3] if rng.random() < 0.6 else rng.randrange(4)
        sc = evaluate(order, rule, srule, "перебор")
        if sc <= best[0]:
            best = (sc, order, rule, srule, "перебор")
        if progress and it % 20 == 0:
            progress(min(0.95, 0.1 + 0.85 * (time.time() - t0) / budget),
                     f"Пила: глубина «{DEPTH_NAMES[depth]}», перестановок {it}, листов {best[0][1]}")
        if len(pool) > 400:                     # не копим десятки тысяч раскладок
            pool.sort(key=lambda t: t[0])
            del pool[40:]
    pool.sort(key=lambda t: t[0])
    chosen, seen = [], set()
    for sc, name, order, rule, srule, sheets, un in pool:
        key = (sc, tuple(tuple(sorted((pi, k, round(x), round(y)) for pi, k, x, y in sh.placed)) for sh in sheets))
        if key in seen:
            continue
        seen.add(key)
        chosen.append((name, sheets, un))
        if len(chosen) >= max(1, settings.variants):
            break
    if not chosen:
        chosen = [("пусто", [], [])]
    results = []
    for name, sheets, un in chosen:
        results.append(_build(groups, pieces, settings, name, sheets, un, too_big, kerf))
    if progress:
        progress(1.0, f"Пила: готово, листов {results[0].stats['sheets']}")
    return results


def _build(groups, pieces, s: SheetSettings, name, sheets, un, too_big, kerf) -> NestResult:
    out = []
    for k, fs in enumerate(sheets, 1):
        ns = NestSheet(k, s.width, s.height, s.margin)
        for pi, o, x, y in fs.placed:
            g = groups[pi]
            M, w, h, a = pieces[pi].o[o]
            m = mat_translate(s.margin + x, s.margin + y) @ M
            bb = (s.margin + x, s.margin + y, s.margin + x + w, s.margin + y + h)
            ns.placed.append(PlacedPart(pi, g, g.sample, a, m, bb, False))
        ns.cuts = [(c[0] + s.margin, c[1] + s.margin, c[2] + s.margin, c[3] + s.margin) for c in fs.cuts]
        out.append(ns)
    merged: dict[int, list] = {}
    for pi in un:
        e = merged.setdefault(pi, [0, "не хватило листов"])
        e[0] += 1
    for pi, n in too_big.items():
        merged[pi] = [n, "деталь не помещается на лист"]
    unpl = [(groups[pi], n, why) for pi, (n, why) in merged.items()]
    requested = sum(g.qty for g in groups if g.enabled and g.qty > 0)
    res = NestResult("пила: " + name, out, unpl, s, requested)
    res.stats = compute_stats(out, s, requested)
    res.mode = "saw"
    return res
