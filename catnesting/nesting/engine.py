"""Раскладка деталей по реальным контурам (True Shape Nesting). Без зависимости от Qt.

Как это работает
1. Лист представлен растровой сеткой (шаг settings.resolution, мм). Занятые детали
   расширяются на зазор, и свободные клетки (включая отверстия и вырезы других деталей)
   ищутся быстрой корреляцией (FFT) маски детали с картой занятости.
2. Каждая найденная позиция проверяется ТОЧНО по контурам: расстояние между границами,
   отсутствие пересечений и вложений «в тело» детали, границы листа и отступ от края.
3. После проверки деталь «досдвигается» влево и вниз мелкими шагами до реального зазора.
4. Прогоняется несколько стратегий порядка деталей; возвращаются все варианты, лучший первым.
"""
from __future__ import annotations

import math
import multiprocessing
import os
import random
import time
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw
from scipy import fft as sfft
from scipy import ndimage
from scipy.spatial import cKDTree

from ..core.geometry import apply_mat, mat_rotate, mat_translate, point_in_poly
from ..core.model import Part, PartGroup
from ..core.project import SheetSettings


# ------------------------------------------------------------------ результат
@dataclass
class PlacedPart:
    group_index: int
    group: PartGroup
    part: Part
    angle: float
    matrix: np.ndarray      # исходная геометрия -> координаты листа (мм)
    bbox: tuple
    flip: bool = False      # деталь отражена (зеркально)
    frozen: bool = False    # заморожена: при перераскладке остаётся на месте
    lock_rot: bool = False  # вращение заблокировано: при перераскладке можно двигать, но не вращать
    gid: int = 0            # номер группы (0 — вне группы)


@dataclass
class NestSheet:
    index: int
    width: float
    height: float
    margin: float
    placed: list = field(default_factory=list)
    cuts: list = field(default_factory=list)       # пильный режим: линии резов (x0, y0, x1, y1)

    @property
    def used_area(self) -> float:
        return sum(p.part.area for p in self.placed)

    @property
    def extent_area(self) -> float:
        """Площадь прямоугольника, занятого деталями (от угла поля раскладки)."""
        if not self.placed:
            return 0.0
        return \
            (max(p.bbox[2] for p in self.placed) - self.margin) * (max(p.bbox[3] for p in self.placed) - self.margin)


@dataclass
class NestResult:
    strategy: str
    sheets: list
    unplaced: list          # [(PartGroup, количество, причина)]
    settings: SheetSettings
    requested: int
    stats: dict = field(default_factory=dict)
    _verify: object = None
    manual_note: object = None      # после ручной правки проверка не пересчитывается

    @property
    def verify(self):
        """Независимая проверка раскладки. Считается лениво, при первом обращении (около секунды на лист):
        для вариантов, которые никто не открывал, она не нужна."""
        if self._verify is None and not self.manual_note:
            self._verify = verify_result(self)
        return self._verify

    @verify.setter
    def verify(self, value):
        self._verify = value

    @property
    def placed_count(self) -> int:
        return sum(len(s.placed) for s in self.sheets)


def compute_stats(sheets, settings: SheetSettings, requested: int) -> dict:
    n = len(sheets)
    placed = sum(len(s.placed) for s in sheets)
    used = sum(s.used_area for s in sheets)
    usable_total = n * settings.usable_w * settings.usable_h
    # плотность по занятой области: полные листы целиком + у последнего листа только занятый прямоугольник
    occupied = (n - 1) * settings.usable_w * settings.usable_h + (sheets[-1].extent_area if n else 0.0)
    return {
        "density": (100.0 * used / occupied) if occupied > 0 else 0.0,
        "sheets": n,
        "placed": placed,
        "requested": requested,
        "parts_area": used,
        "sheet_area": n * settings.width * settings.height,
        "usable_area": usable_total,
        "waste_area": max(0.0, usable_total - used),
        "utilization": (100.0 * used / usable_total) if usable_total > 0 else 0.0,
    }


# ------------------------------------------------------------ вспомогательное
def auto_angles(part: Part, limit: int = 20) -> list[float]:
    """Углы для свободного вращения: 0/90/180/270 и углы, при которых самые длинные стороны
    выпуклой оболочки детали ложатся вдоль осей листа (так косые и наклонные детали встают ровно)."""
    cached = getattr(part, "_auto_angles", None)
    if cached is not None:
        return cached
    angles = [0.0, 90.0, 180.0, 270.0]
    try:
        from scipy.spatial import ConvexHull
        pts = part.outer.polygon
        hp = pts[ConvexHull(pts).vertices]
        e = np.roll(hp, -1, axis=0) - hp
        length = np.hypot(e[:, 0], e[:, 1])
        theta = np.degrees(np.arctan2(e[:, 1], e[:, 0]))
        for i in np.argsort(-length)[:4]:
            if length[i] < 1e-6:
                continue
            for k in range(4):
                a = float((-theta[i] + 90.0 * k) % 360.0)
                if all(min(abs(a - b), 360.0 - abs(a - b)) > 1.0 for b in angles):
                    angles.append(round(a, 3))
    except Exception:  # noqa: BLE001 — вырожденная оболочка: остаются углы, кратные 90°
        pass
    angles = angles[:limit]
    part._auto_angles = angles
    return angles


def allowed_angles(g: PartGroup, settings: SheetSettings, step: float = 15.0) -> list[float]:
    mode = 3 if settings.free_rotation else g.rotation
    # волокна идут вдоль нарисованной оси X детали; текстура листа «вертикально» — деталь повёрнута на 90°
    base = 90.0 if (settings.keep_texture and g.grain and settings.texture_vertical) else 0.0
    if mode <= 0:
        return [base]
    if settings.keep_texture and g.grain:
        return [base, base + 180.0]  # направление волокон сохраняется
    if mode == 1:
        return [0.0, 180.0]
    if mode == 2:
        return [0.0, 90.0, 180.0, 270.0]
    base = list(auto_angles(g.sample))
    k = 0.0
    while k < 360.0 - 1e-6:           # равномерная сетка углов: дуги и скобы сцепляются под любым наклоном
        if all(min(abs(k - b), 360.0 - abs(k - b)) > 1.0 for b in base):
            base.append(k)
        k += step
    return base


def _densify(poly: np.ndarray, step: float) -> np.ndarray:
    q = np.roll(poly, -1, axis=0)
    seg = q - poly
    length = np.hypot(seg[:, 0], seg[:, 1])
    n = np.maximum(1, np.ceil(length / step)).astype(int)
    idx = np.repeat(np.arange(len(poly)), n)
    start = np.cumsum(n) - n
    t = (np.arange(n.sum()) - np.repeat(start, n)) / np.repeat(n, n)
    return poly[idx] + seg[idx] * t[:, None]


def _raster(loops, extent_w: float, extent_h: float, r: float, ox: float = 0.0, oy: float = 0.0,
            sup: int = 4) -> np.ndarray:
    """Консервативная маска: клетка занята, если до неё дотрагивается деталь."""
    w = max(1, int(math.ceil((extent_w) / r - 1e-9)))
    h = max(1, int(math.ceil((extent_h) / r - 1e-9)))
    img = Image.new("L", (w * sup, h * sup), 0)
    d = ImageDraw.Draw(img)
    k = sup / r

    def pts(p):
        return [((float(x) + ox) * k, (float(y) + oy) * k) for x, y in p]

    d.polygon(pts(loops[0]), fill=255, outline=255)
    for hole in loops[1:]:
        d.polygon(pts(hole), fill=0, outline=255)
    arr = np.asarray(img) > 0
    return arr.reshape(h, sup, w, sup).any(axis=(1, 3))


def _in_solid(pt, loops) -> bool:
    if not point_in_poly(pt, loops[0]):
        return False
    return not any(point_in_poly(pt, h) for h in loops[1:])


class Orient:
    """Деталь, повёрнутая на угол: локальные контуры (bbox в нуле), маска, образцы границы."""

    def __init__(self, part: Part, angle: float, r: float, sample_step: float, flip: bool = False, matrix=None, mirror=(False, False)):
        R = mat_rotate(math.radians(angle))
        if flip:
            R = R @ np.diag([-1.0, 1.0, 1.0])
        if mirror[0] or mirror[1]:                  # раскладка от другого угла: считаем в зеркальной системе, потом отражаем лист целиком
            R = np.diag([-1.0 if mirror[0] else 1.0, -1.0 if mirror[1] else 1.0, 1.0]) @ R
        if matrix is not None:
            R = np.asarray(matrix, float)       # готовая матрица (замороженная деталь)
        self.flip = flip
        loops = [part.outer.polygon] + [h.polygon for h in part.holes]
        rot = [apply_mat(R, p) for p in loops]
        mn = rot[0].min(axis=0)
        mx = rot[0].max(axis=0)
        self.loops = [p - mn for p in rot]
        self.bw = float(mx[0] - mn[0])
        self.bh = float(mx[1] - mn[1])
        self.base = mat_translate(-mn[0], -mn[1]) @ R
        self.angle = angle
        self.r = r
        self.mask = _raster(self.loops, self.bw, self.bh, r)
        self.samples = np.vstack([_densify(p, sample_step) for p in self.loops])
        self.first_pts = [p[0] for p in self.loops]
        self.mf = None          # (ключ размера, спектр маски) — кэш для быстрого поиска позиций


class _Item:
    __slots__ = ("gi", "orient", "x", "y", "bbox", "pts", "loops", "frozen", "lock", "gid")

    def __init__(self, gi, orient: Orient, x, y):
        self.gi = gi
        self.orient = orient
        self.x, self.y = x, y
        self.bbox = (x, y, x + orient.bw, y + orient.bh)
        self.pts = orient.samples + (x, y)
        self.loops = [p + (x, y) for p in orient.loops]
        self.frozen = False
        self.lock = False
        self.gid = 0


class _Sheet:
    def __init__(self, H: int, W: int):
        self.blocked = np.zeros((H, W), dtype=np.float32)
        self.fcache: dict = {}  # спектры карты занятости по размерам окна (общие для всех углов детали)
        self.items: list[_Item] = []
        self.fail: set = set()
        self.cur_r = 0          # правая граница занятой области, клеток
        self.cur_t = 0          # верхняя граница занятой области, клеток


# ------------------------------------------------------------------- движок
class _Engine:
    def __init__(self, groups: list[PartGroup], settings: SheetSettings, fixed=None, locked=None):
        self.groups = groups
        # fixed — замороженные детали (остаются на месте), locked — детали с заблокированным вращением
        self.fixed = list(fixed or [])
        self.locked = list(locked or [])
        self.n = len(groups)
        self.taken = [0] * self.n
        for f in self.fixed + self.locked:
            self.taken[f["gi"]] += 1
        self.s = settings
        org = getattr(settings, "origin", "bl") or "bl"
        self.mirror = (org in ("br", "tr"), org in ("tl", "tr"))
        self.r = max(0.5, settings.resolution)
        self.need = max(settings.eff_gap, 0.05)
        self.rad = self.need / self.r + 0.9           # радиус блокировки в клетках (с запасом)
        self.uw, self.uh = settings.usable_w, settings.usable_h
        self.W = int(math.ceil(self.uw / self.r - 1e-9))
        self.H = int(math.ceil(self.uh / self.r - 1e-9))
        self.sample_step = min(1.5, max(0.4, self.need / 3.0))
        self.orients: dict = {}
        self._mf_lru: dict = {}           # ограничение памяти под спектры масок
        pieces = sum(g.qty for g in groups if g.enabled)
        self.angle_step = 15.0 if pieces <= 40 else 30.0 if pieces <= 120 else 45.0

    def _fu(self) -> np.ndarray:
        """Отражение поля раскладки (без отступов) для выбранного угла начала; единичная матрица — от нижнего левого."""
        mx, my = self.mirror
        return np.array([[-1.0 if mx else 1.0, 0.0, self.uw if mx else 0.0],
                         [0.0, -1.0 if my else 1.0, self.uh if my else 0.0], [0.0, 0.0, 1.0]])

    def _to_nest(self, M: np.ndarray) -> np.ndarray:
        return self._fu() @ M                 # отражение — собственная обратная

    def src(self, vi: int) -> int:
        return vi if vi < self.n else self.locked[vi - self.n]["gi"]

    def qty_of(self, vi: int) -> int:
        return 1 if vi >= self.n else max(0, self.groups[vi].qty - self.taken[vi])

    def angles_of(self, vi: int):
        if vi >= self.n:
            return [float(self.locked[vi - self.n]["angle"])]
        return allowed_angles(self.groups[vi], self.s, self.angle_step)

    def flip_of(self, vi: int) -> bool:
        return bool(self.locked[vi - self.n].get("flip")) if vi >= self.n else False

    def orient(self, gi: int, angle: float) -> Orient:
        key = (gi, angle)
        o = self.orients.get(key)
        if o is None:
            o = Orient(self.groups[self.src(gi)].sample, angle, self.r, self.sample_step, self.flip_of(gi), mirror=self.mirror)
            smp = self.groups[self.src(gi)].sample
            o.maxdim = int(math.ceil(math.hypot(smp.width, smp.height) / self.r)) + 3   # любой угол влезает
            self.orients[key] = o
        return o

    # ---- точная проверка
    def _neighbors(self, sh: _Sheet, box, infl):
        if not sh.items:
            return None, []
        bb = np.array([it.bbox for it in sh.items])
        m = ((bb[:, 0] <= box[2] + infl) & (bb[:, 2] >= box[0] - infl) &
             (bb[:, 1] <= box[3] + infl) & (bb[:, 3] >= box[1] - infl))
        ids = np.flatnonzero(m)
        if len(ids) == 0:
            return None, []
        items = [sh.items[i] for i in ids]
        tree = cKDTree(np.vstack([it.pts for it in items]))
        return tree, items

    def _exact_ok(self, o: Orient, x: float, y: float, tree, items) -> bool:
        eps = 1e-6
        if x < -eps or y < -eps or x + o.bw > self.uw + eps or y + o.bh > self.uh + eps:
            return False
        if tree is None:
            return True
        d, _ = tree.query(o.samples + (x, y), distance_upper_bound=self.need)
        if np.isfinite(d).any():
            return False
        box = (x, y, x + o.bw, y + o.bh)
        new_loops = None
        for it in items:
            b = it.bbox
            if b[0] > box[2] or b[2] < box[0] or b[1] > box[3] or b[3] < box[1]:
                continue
            if new_loops is None:
                new_loops = [p + (x, y) for p in o.loops]
            for pt in o.first_pts:
                if _in_solid(pt + (x, y), it.loops):
                    return False
            for lp in it.loops:
                if _in_solid(lp[0], new_loops):
                    return False
        return True

    # ---- размещение одной детали на одном листе
    def _candidates(self, sh: _Sheet, o: Orient, limit: int = 10):
        h, w = o.mask.shape
        if h > self.H or w > self.W:
            return []
        imax = min(self.H - h, int(math.floor((self.uh - o.bh) / self.r + 1e-9)))
        jmax = min(self.W - w, int(math.floor((self.uw - o.bw) / self.r + 1e-9)))
        if imax < 0 or jmax < 0:
            return []
        # Справа и выше уже занятой области позиции только хуже (прямоугольник раскладки растёт),
        # поэтому сначала ищем лишь рядом с ней — это в разы быстрее; если не нашлось, ищем по всему листу.
        pad = int(math.ceil(self.rad)) + 2
        sub = None
        near = (min(imax, sh.cur_t + pad), min(jmax, sh.cur_r + pad))
        # окно поиска округляется вверх кратно 32 клеткам: один и тот же спектр карты служит всем углам детали,
        # а спектр маски повторно используется, пока окно не вырастет до следующего шага
        B = 32
        win_near = (min(self.H, -(-(sh.cur_t + pad + o.maxdim) // B) * B),
                    min(self.W, -(-(sh.cur_r + pad + o.maxdim) // B) * B))
        for (ilim, jlim), (R, C) in ((near, win_near), ((imax, jmax), (self.H, self.W))):
            corr = self._correlate(sh, o, R, C)
            sub = corr[:ilim + 1, :jlim + 1] < 0.5
            if sub.any() or (ilim, jlim) == (imax, jmax):
                break
        idx = np.flatnonzero(sub)
        if idx.size == 0:
            return []
        ii, jj = np.unravel_index(idx, sub.shape)
        # цель — как можно меньший прямоугольник, занятый раскладкой (плотная компоновка)
        nr = np.maximum(sh.cur_r, jj + w).astype(np.float64)
        nt = np.maximum(sh.cur_t, ii + h).astype(np.float64)
        score = nr * nt + 1e-3 * (jj + 0.5 * ii)
        k = min(limit, len(score))
        sel = np.argpartition(score, k - 1)[:k]
        sel = sel[np.argsort(score[sel])]
        return [(float(score[s]), int(ii[s]), int(jj[s])) for s in sel]

    def _correlate(self, sh: _Sheet, o: Orient, R: int, C: int) -> np.ndarray:
        """Корреляция маски детали с картой занятости в окне R x C (FFT, float32). Возвращает значения для
        всех допустимых смещений (i <= R-h, j <= C-w): 0 — деталь целиком в свободном месте."""
        fr, fc = sfft.next_fast_len(R, real=True), sfft.next_fast_len(C, real=True)
        key = (R, C)
        fb = sh.fcache.get(key)
        if fb is None:
            if len(sh.fcache) > 6:
                sh.fcache.clear()
            fb = sfft.rfft2(sh.blocked[:R, :C], s=(fr, fc))
            sh.fcache[key] = fb
        if o.mf is None or o.mf[0] != key:
            fm = np.conj(sfft.rfft2(o.mask.astype(np.float32), s=(fr, fc)))
            o.mf = (key, fm)
            self._mf_lru.pop(id(o), None)
            self._mf_lru[id(o)] = o
            while len(self._mf_lru) > 80:
                old = self._mf_lru.pop(next(iter(self._mf_lru)))
                old.mf = None
        h, w = o.mask.shape
        return sfft.irfft2(fb * o.mf[1], s=(fr, fc))[:R - h + 1, :C - w + 1]

    def _compact(self, sh: _Sheet, o: Orient, x: float, y: float):
        """Досдвиг влево и вниз до реального зазора. Путь ограничен cap, и соседи выбираются
        с запасом на весь этот путь — иначе деталь могла бы проскочить мимо непроверенной соседки."""
        cap = 8.0 * self.r
        box = (x, y, x + o.bw, y + o.bh)
        tree, items = self._neighbors(sh, box, self.need + cap + 2.0 * self.r)
        steps = [self.r / (2 ** k) for k in range(0, 5)]
        moved = {0: 0.0, 1: 0.0}
        for _ in range(2):
            for dx, dy, ax in ((-1, 0, 0), (0, -1, 1)):
                for st in steps:
                    for _n in range(12):
                        if moved[ax] + st > cap + 1e-9:
                            break
                        nx, ny = x + dx * st, y + dy * st
                        if self._exact_ok(o, nx, ny, tree, items):
                            x, y = nx, ny
                            moved[ax] += st
                        else:
                            break
        return x, y

    def _commit(self, sh: _Sheet, gi: int, o: Orient, x: float, y: float):
        it = _Item(gi, o, x, y)
        if gi >= self.n:
            it.lock = True
            it.gid = int(self.locked[gi - self.n].get("gid", 0))
        sh.items.append(it)
        sh.fcache.clear()                       # карта занятости изменилась
        sh.cur_r = max(sh.cur_r, int(math.ceil((x + o.bw) / self.r - 1e-9)))
        sh.cur_t = max(sh.cur_t, int(math.ceil((y + o.bh) / self.r - 1e-9)))
        j0, i0 = int(math.floor(x / self.r)), int(math.floor(y / self.r))
        fx, fy = x - j0 * self.r, y - i0 * self.r
        mask = _raster(o.loops, o.bw + fx, o.bh + fy, self.r, fx, fy)
        h, w = mask.shape
        pad = int(math.ceil(self.rad)) + 1
        patch = np.zeros((h + 2 * pad, w + 2 * pad), dtype=bool)
        patch[pad:pad + h, pad:pad + w] = mask
        blocked = ndimage.distance_transform_edt(~patch) <= self.rad
        ys, xs = i0 - pad, j0 - pad
        y0, x0 = max(0, ys), max(0, xs)
        y1, x1 = min(self.H, ys + blocked.shape[0]), min(self.W, xs + blocked.shape[1])
        if y1 > y0 and x1 > x0:
            part = blocked[y0 - ys:y1 - ys, x0 - xs:x1 - xs]
            region = sh.blocked[y0:y1, x0:x1]
            np.maximum(region, part.astype(np.float32), out=region)

    def try_place(self, sh: _Sheet, gi: int) -> bool:
        key = gi
        if key in sh.fail:
            return False
        found = []
        for ang in self.angles_of(gi):
            o = self.orient(gi, ang)
            cands = self._candidates(sh, o)
            if cands:
                found.append((cands[0][0], ang, o, cands))
        found.sort(key=lambda t: t[0])
        for _, ang, o, cands in found:
            for _score, i, j in cands:
                x, y = j * self.r, i * self.r
                tree, items = self._neighbors(sh, (x, y, x + o.bw, y + o.bh), self.need + 1.0)
                if not self._exact_ok(o, x, y, tree, items):
                    continue
                x, y = self._compact(sh, o, x, y)
                self._commit(sh, gi, o, x, y)
                return True
        sh.fail.add(key)
        return False

    # ---- один прогон
    def run(self, order: list[int], name: str, progress=None, cancel=None) -> NestResult:
        s = self.s
        unplaced: dict[int, list] = {}
        too_big: set[int] = set()
        total = sum(self.qty_of(gi) for gi in order)
        done = 0
        sheets = self._initial_sheets()
        for gi in order:
            for _ in range(self.qty_of(gi)):
                if cancel and cancel():
                    raise InterruptedError
                done += 1
                if progress and done % 3 == 0:
                    progress(done / max(1, total))
                if gi in too_big:
                    unplaced[gi][0] += 1
                    continue
                placed = False
                for sh in sheets:
                    if self.try_place(sh, gi):
                        placed = True
                        break
                if placed:
                    continue
                if s.count > 0 and len(sheets) >= s.count:
                    unplaced.setdefault(gi, [0, "не хватило листов"])[0] += 1
                    continue
                sh = _Sheet(self.H, self.W)
                if self.try_place(sh, gi):
                    sheets.append(sh)
                else:
                    too_big.add(gi)
                    unplaced[gi] = [1, "деталь не помещается на лист"]
        return self._finish(sheets, unplaced, name)

    def _initial_sheets(self) -> list:
        """Листы с замороженными деталями: они стоят на своих местах, остальные раскладываются вокруг."""
        sheets: list[_Sheet] = []
        m = self.s.margin
        for f in self.fixed:
            while len(sheets) <= f["sheet"]:
                sheets.append(_Sheet(self.H, self.W))
            sh = sheets[f["sheet"]]
            M = self._to_nest(mat_translate(-m, -m) @ np.asarray(f["matrix"], float))
            o = Orient(self.groups[f["gi"]].sample, float(f.get("angle", 0.0)), self.r, self.sample_step,
                       bool(f.get("flip", False)), M)
            smp = self.groups[f["gi"]].sample
            o.maxdim = int(math.ceil(math.hypot(smp.width, smp.height) / self.r)) + 3
            # положение угла габарита в координатах поля раскладки
            pts = apply_mat(M, smp.outer.polygon)
            x, y = float(pts[:, 0].min()), float(pts[:, 1].min())
            self._commit(sh, f["gi"], o, x, y)
            it = sh.items[-1]
            it.frozen = True
            it.lock = bool(f.get("lock_rot", False))
            it.gid = int(f.get("gid", 0))
        return sheets

    def _finish(self, sheets, unplaced, name) -> NestResult:
        s = self.s
        out = []
        requested = sum(g.qty for g in self.groups)
        for k, sh in enumerate(sheets, 1):
            ns = NestSheet(k, s.width, s.height, s.margin)
            for it in sh.items:
                si = self.src(it.gi)
                g = self.groups[si]
                Fu = self._fu()
                m = mat_translate(s.margin, s.margin) @ Fu @ mat_translate(it.x, it.y) @ it.orient.base
                xs = sorted((Fu[0, 0] * it.x + Fu[0, 2], Fu[0, 0] * (it.x + it.orient.bw) + Fu[0, 2]))
                ys = sorted((Fu[1, 1] * it.y + Fu[1, 2], Fu[1, 1] * (it.y + it.orient.bh) + Fu[1, 2]))
                bb = (s.margin + xs[0], s.margin + ys[0], s.margin + xs[1], s.margin + ys[1])
                ns.placed.append(PlacedPart(si, g, g.sample, it.orient.angle, m, bb, bool(it.orient.flip),
                                            it.frozen, it.lock, it.gid))
            out.append(ns)
        merged: dict[int, list] = {}
        for vi, (n, why) in unplaced.items():
            e = merged.setdefault(self.src(vi), [0, why])
            e[0] += n
        un = [(self.groups[gi], n, why) for gi, (n, why) in merged.items()]
        res = NestResult(name, out, un, s, requested)
        res.stats = compute_stats(out, s, requested)
        return res


# --------------------------------------------------------------- стратегии
def _strategies(groups: list[PartGroup], count: int):
    idx = list(range(len(groups)))

    def by(keyf):
        return sorted(idx, key=keyf)

    st = [
        ("по площади", by(lambda i: -groups[i].sample.outer.area)),
        ("по длинной стороне", by(lambda i: -max(groups[i].width, groups[i].height))),
        ("по периметру", by(lambda i: -groups[i].sample.perimeter)),
        ("по ширине", by(lambda i: -groups[i].width)),
        ("по высоте", by(lambda i: -groups[i].height)),
    ]
    rng = random.Random(12345)
    k = 1
    while len(st) < count:
        order = by(lambda i: -groups[i].sample.outer.area * rng.uniform(0.55, 1.45))
        st.append((f"случайный порядок {k}", order))
        k += 1
    return st[:max(1, count)]


def nest(entries: list[PartGroup], settings: SheetSettings, progress=None, cancel=None,
         fixed=None, locked=None) -> list[NestResult]:
    """Возвращает список вариантов раскладки, лучший первым.

    entries — позиции (PartGroup); индекс в списке = номер позиции на чертеже.
    Позиции с qty=0 или enabled=False пропускаются.
    """
    if getattr(settings, "cut_mode", "mill") == "saw":          # раскрой под пилу: гильотинный алгоритм
        from .saw import saw_nest
        res = saw_nest(entries, settings, progress, cancel, fixed, locked)
        if not fixed and not locked:
            for r in res:
                _reflect_layout(r, settings)
        return res
    groups = list(entries)
    active = [i for i, g in enumerate(groups) if g.enabled and g.qty > 0]
    strategies = _strategies([groups[i] for i in active], settings.variants)
    lock_ids = [len(groups) + k for k in range(len(locked or []))]
    jobs = [(name, lock_ids + [active[i] for i in order_local]) for name, order_local in strategies]
    nv = len(jobs)
    workers = settings.workers if settings.workers > 0 else (os.cpu_count() or 1)
    workers = max(1, min(workers, nv))
    results = None
    if workers > 1:
        try:
            results = _nest_parallel(groups, settings, jobs, workers, progress, cancel, fixed, locked)
        except InterruptedError:
            raise
        except Exception:  # noqa: BLE001 — нет процессов/ограничения системы: считаем в одном
            results = None
    if results is None:
        eng = _Engine(groups, settings, fixed, locked)
        results = []
        for v, (name, order) in enumerate(jobs):
            def cb(f, v=v, name=name):
                if progress:
                    progress((v + f) / nv, f"Вариант {v + 1} из {nv}: {name}")

            res = eng.run(order, name, cb, cancel)
            results.append(res)
            if progress:
                progress((v + 1) / nv, f"Вариант {v + 1} из {nv} готов")
    if getattr(settings, "bbox_check", True) and not fixed and not locked:
        cand = _bbox_candidate(groups, settings, cancel)
        if cand is not None:
            _reflect_layout(cand, settings)
            results.append(cand)
    results.sort(key=lambda r: (sum(n for _, n, _ in r.unplaced), r.stats["sheets"],
                                r.sheets[-1].extent_area if r.sheets else 0.0))
    return results


def _reflect_layout(res, settings: SheetSettings) -> None:
    """Прямоугольная укладка (габаритные рамки, пила): сдвигаем рамки к выбранному углу листа. Детали не отражаются —
    переносится только положение рамок, поэтому раскладка остаётся допустимой."""
    org = getattr(settings, "origin", "bl") or "bl"
    mx, my = org in ("br", "tr"), org in ("tl", "tr")
    if not (mx or my):
        return
    for sh in res.sheets:
        W, H = sh.width, sh.height
        for p in sh.placed:
            x0, y0, x1, y1 = p.bbox
            dx = (W - x1 - x0) if mx else 0.0
            dy = (H - y1 - y0) if my else 0.0
            p.matrix = mat_translate(dx, dy) @ p.matrix
            p.bbox = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        sh.cuts = [((W - c[0]) if mx else c[0], (H - c[1]) if my else c[1], (W - c[2]) if mx else c[2], (H - c[3]) if my else c[3])
                   for c in sh.cuts]


def _bbox_candidate(groups, settings: SheetSettings, cancel=None):
    """Для фрезеровки: тот же раскрой габаритными рамками (прямоугольная укладка, как под пилу), зазор = зазору/фрезе.
    Для деталей простой формы, особенно одинаковых, такая укладка часто плотнее и проще, чем по контуру."""
    try:
        from .saw import saw_nest
        s2 = dataclasses_replace(settings, cut_mode="saw", saw_kerf=settings.eff_gap, saw_depth=1, workers=1, bbox_tilt=False)
        r = saw_nest(groups, s2, None, cancel)[0]
    except InterruptedError:
        raise
    except Exception:  # noqa: BLE001
        return None
    r.mode = "mill"
    r.settings = settings
    for sh in r.sheets:
        sh.cuts = []
    r.strategy = "габаритная рамка (прямоугольная укладка)"
    r.stats = compute_stats(r.sheets, settings, r.requested)
    return r


def nest_kits(entries, settings: SheetSettings, kits: int = 0, progress=None, cancel=None,
              fixed=None, locked=None):
    """Режим комплектов: qty в позициях — число деталей в ОДНОМ комплекте.

    kits > 0 — раскладывается ровно столько комплектов.
    kits = 0 — автоподбор: перебирается число комплектов, и выбирается то, при котором коэффициент использования
    материала (КИМ = площадь деталей / площадь использованных листов) максимален. Единственное ограничение —
    лимит листов settings.count (если 0 — берётся 10).
    Возвращает (варианты раскладки, число комплектов); у первого варианта есть .kit_info со сводкой подбора."""
    import copy
    base = list(entries)
    active = [g for g in base if g.enabled and g.qty > 0]
    kit_area = sum(g.sample.area * g.qty for g in active) or 1.0
    sheet_area = settings.width * settings.height
    limit = settings.count if settings.count > 0 else 10
    limit_given = settings.count > 0
    usable = settings.usable_w * settings.usable_h

    def scaled(k):
        out = []
        for g in base:
            c = copy.copy(g)
            c.qty = g.qty * k
            out.append(c)
        return out

    scout = dataclasses_replace(settings, count=limit, variants=1, workers=1,
                                resolution=max(settings.resolution, 6.0))
    tried = []

    def evaluate(k):
        r = nest(scaled(k), scout, None, cancel, fixed, locked)[0]
        ok = not r.unplaced
        sheets = len([sh for sh in r.sheets if sh.placed]) or 1
        kim = k * kit_area / (sheets * sheet_area)
        tried.append((k, sheets, kim, ok))
        return ok, sheets, kim

    def report(f, msg):
        if progress is not None:
            progress(f, msg)

    if kits > 0:
        best_k = kits
    else:
        kmax = max(1, int(limit * usable * 0.97 / kit_area))
        cands = sorted(set(range(max(1, kmax - 8), kmax + 1)) | {1}, reverse=True)
        best = None
        for n, k in enumerate(cands):
            if cancel is not None and cancel():
                break
            report(0.4 * n / len(cands), f"Подбор комплектов: пробую {k} (КИМ считается по листам, лимит {limit})")
            ok, sheets, kim = evaluate(k)
            if ok and sheets <= limit and (best is None or kim > best[1] + 1e-9 or (abs(kim - best[1]) <= 1e-9 and k > best[0])):
                best = (k, kim, sheets)
        best_k = best[0] if best else 1
    res = nest(scaled(best_k), dataclasses_replace(settings, count=limit),
               (lambda f, m: progress(0.4 + 0.6 * f, m)) if progress else None, cancel, fixed, locked)
    for r in res:                                    # вернуть ссылки на исходные позиции
        for sh in r.sheets:
            for p in sh.placed:
                p.group = base[p.group_index]
        r.unplaced = [(base[_find_base(base, g)], n, why)
                      for g, n, why in r.unplaced]
    used = len([sh for sh in res[0].sheets if sh.placed]) if res else 0
    info = {"kits": best_k, "sheets": used, "limit": limit, "limit_given": limit_given,
            "kim": best_k * kit_area / (max(used, 1) * sheet_area), "tried": sorted(tried), "auto": kits <= 0}
    for r in res:
        r.kit_info = info
    return res, best_k


def nest_autofill(entries, settings: SheetSettings, progress=None, cancel=None, fixed=None, locked=None, blocks=None,
                  parts_share: float = 0.0, kits_only: bool = False):
    """Автоподбор количества.

    Два независимых уровня:
      1) блоки-комплекты (blocks = {имя: {"kits": n, "auto": bool}}, членство — по g.block): у блока с auto число
         комплектов подбирается так, чтобы заполнить лист(ы); количество деталей в комплекте (g.qty) не меняется;
      2) отдельные детали с флагом auto: подбираются ПОСЛЕ блоков и добирают оставшееся место.
    Остальное раскладывается в заданном количестве. Лимит — settings.count листов (если 0 — один лист).
    parts_share — доля листов (0..0.9), которую блоки не занимают: резерв под отдельные детали с «Авто».
    kits_only — только подобрать число комплектов (без чистовой раскладки): возвращает (None, {блок: n}).
    Возвращает (варианты, {индекс позиции: количество}); у вариантов есть .auto_info."""
    import copy
    base = list(entries)
    blocks = {k: dict(v) for k, v in (blocks or {}).items()}

    def bname(g):
        return g.block if getattr(g, "block", "") in blocks else ""

    autos = [i for i, g in enumerate(base) if g.enabled and g.auto and not bname(g)]
    abl = [n for n, b in blocks.items() if b.get("auto") and any(g.enabled and bname(g) == n for g in base)]
    limit = settings.count if settings.count > 0 else 1
    limit_given = settings.count > 0
    scout = dataclasses_replace(settings, count=limit, variants=1, workers=1,
                                resolution=max(settings.resolution, 6.0))

    def report(f, msg):
        if progress is not None:
            progress(f, msg)

    st = {"c": {i: 0 for i in autos},
          "k": {n: (0 if n in abl else max(0, int(b.get("kits", 1)))) for n, b in blocks.items()}}

    def groups_with(s):
        out = []
        for i, g in enumerate(base):
            c = copy.copy(g)
            if i in s["c"]:
                c.qty = s["c"][i]
            elif bname(g):
                c.qty = g.qty * s["k"][g.block]
            out.append(c)
        return out

    def build(which, keys, n, s0):
        d = dict(s0[which])
        for k in keys:
            d[k] = 0
        for j in range(n):
            d[keys[j % len(keys)]] += 1
        return {**s0, which: d}

    def fits(s):
        r = nest(groups_with(s), scout, None, cancel, fixed, locked)[0]
        return not r.unplaced and len([sh for sh in r.sheets if sh.placed]) <= limit

    probes = [0]

    def probe(s, label):
        if cancel is not None and cancel():
            raise InterruptedError
        probes[0] += 1
        report(min(0.55, 0.05 + 0.03 * probes[0]), f"Автоподбор количества: {label}")
        return fits(s)

    def phase(which, keys, unit_area, name_of, cap=None):
        nonlocal st
        if not keys:
            return
        usable = settings.usable_w * settings.usable_h
        zero = build(which, keys, 0, st)
        fixed_area = sum(g.sample.area * g.qty for g in groups_with(zero) if g.enabled)
        round_area = sum(unit_area(k) for k in keys)
        free = max(0.0, limit * usable * 0.97 - fixed_area)
        if cap is not None:
            free = max(0.0, min(free, cap - fixed_area))
        hi = max(int(free / max(round_area / len(keys), 1.0)) + len(keys), 1)
        lo = 0
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if probe(build(which, keys, mid, st), f"пробую {mid} шт."):
                lo = mid
            else:
                hi = mid - 1
        cur = build(which, keys, lo, st)
        grown, tail = True, 0
        while grown and tail < 3 * len(keys) + 3:        # поштучный добор: что ещё влезает
            grown = False
            for k in keys:
                tail += 1
                trial = {**cur, which: dict(cur[which])}
                trial[which][k] += 1
                if cap is not None and sum(g.sample.area * g.qty for g in groups_with(trial) if g.enabled) > cap:
                    continue
                if probe(trial, f"добираю «{name_of(k)}»"):
                    cur = trial
                    grown = True
        st = cur

    def block_area(n):
        return sum(g.sample.area * g.qty for g in base if g.enabled and bname(g) == n)

    cap = limit * settings.usable_w * settings.usable_h * 0.97 * (1 - min(max(parts_share, 0.0), 0.9)) \
        if (autos and parts_share > 0) else None
    phase("k", abl, block_area, lambda n: n, cap)
    if kits_only:
        return None, {n: st["k"][n] for n in abl}
    phase("c", autos, lambda i: base[i].sample.area, lambda i: base[i].name)

    for attempt in range(10):
        final = groups_with(st)
        res = nest(final, dataclasses_replace(settings, count=limit) if (abl or autos) else settings,
                   (lambda f, m: progress(0.55 + 0.45 * f, m)) if progress else None, cancel, fixed, locked)
        # чистовой расчёт точнее пробных — но может иначе уложить; лишние штуки/комплекты убираем
        cut = False
        cut_blocks = set()
        for g, n, _why in res[0].unplaced:
            i = _find_base(final, g)
            if i is None:
                continue
            if i in st["c"] and st["c"][i] > 0:
                st["c"][i] = max(0, st["c"][i] - n)
                cut = True
            elif bname(base[i]) in abl and base[i].block not in cut_blocks and st["k"][base[i].block] > 0:
                st["k"][base[i].block] -= 1
                cut_blocks.add(base[i].block)
                cut = True
        if not cut:
            break
    for r in res:                                        # вернуть ссылки на исходные позиции
        for sh in r.sheets:
            for p in sh.placed:
                p.group = base[p.group_index]
        r.unplaced = [(base[_find_base(base, g)], n, why)
                      for g, n, why in r.unplaced]
    for i, q in st["c"].items():
        base[i].qty = q
    info = {"counts": {base[i].name: q for i, q in st["c"].items()},
            "kits": {n: st["k"][n] for n in abl},
            "limit": limit, "limit_given": limit_given, "probes": probes[0]}
    for r in res:
        r.auto_info = info
    return res, dict(st["c"])


def _find_base(base, g) -> int:
    """Индекс исходной позиции для группы из результата. Результат расчёта может прийти из другого процесса
    (копии объектов), поэтому сравниваем не только по идентичности, но и по имени/размеру — а не падаем."""
    for i, b in enumerate(base):
        if b is g or b.parts is g.parts:
            return i
    for i, b in enumerate(base):
        if b.name == g.name and abs(b.sample.area - g.sample.area) < 1e-6:
            return i
    for i, b in enumerate(base):
        if b.name == g.name:
            return i
    return 0


def dataclasses_replace(s, **kw):
    import dataclasses
    return dataclasses.replace(s, **kw)


# ------------------------------------------------------ параллельный расчёт
_W: dict = {}


def _w_init(groups, settings, prog, cancel, fixed=None, locked=None):
    _W["eng"] = _Engine(groups, settings, fixed, locked)
    _W["prog"] = prog
    _W["cancel"] = cancel


def _w_run(v: int, name: str, order: list):
    prog, cancel = _W["prog"], _W["cancel"]

    def cb(f):
        prog[v] = f

    res = _W["eng"].run(order, name, cb, lambda: cancel.value == 1)
    prog[v] = 1.0
    return res


def _nest_parallel(groups, settings, jobs, workers, progress, cancel, fixed=None, locked=None):
    """Варианты раскладки считаются одновременно в отдельных процессах (по одному на ядро)."""
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    ctx = multiprocessing.get_context("spawn")
    nv = len(jobs)
    prog = ctx.Array("d", nv, lock=False)
    flag = ctx.Value("i", 0, lock=False)
    ex = ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_w_init,
                             initargs=(groups, settings, prog, flag, fixed, locked))
    try:
        futs = [ex.submit(_w_run, v, name, order) for v, (name, order) in enumerate(jobs)]
        pending = set(futs)
        while pending:
            done, pending = wait(pending, timeout=0.25, return_when=FIRST_COMPLETED)
            for f in done:
                f.result()                      # ошибка в процессе -> исключение, сработает запасной путь
            if cancel and cancel():
                flag.value = 1
                for f in pending:
                    f.cancel()
                raise InterruptedError
            if progress:
                finished = sum(1 for f in futs if f.done())
                progress(sum(prog) / nv, f"Готово вариантов: {finished} из {nv} (процессов: {workers})")
        results = [f.result() for f in futs]
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    for r in results:                           # вернуть ссылки на исходные объекты позиций
        for sh in r.sheets:
            for p in sh.placed:
                p.group = groups[p.group_index]
                p.part = p.group.sample
        r.unplaced = [(groups[groups.index(g)] if g in groups else g, n, why) for g, n, why in r.unplaced]
    return results


# -------------------------------------------------------- независимая проверка
def verify_result(res: NestResult) -> dict:
    """Независимая проверка: выход за границы, пересечения, минимальное расстояние.

    Использует свою растеризацию (0,5 мм) и плотные точки границ, а не данные движка.
    """
    s = res.settings
    problems = []
    min_dist = math.inf
    for sh in res.sheets:
        polys = []
        for p in sh.placed:
            loops = [apply_mat(p.matrix, lp.polygon) for lp in [p.part.outer] + p.part.holes]
            polys.append((p, loops))
            allp = loops[0]
            if (allp[:, 0].min() < s.margin - 0.01 or allp[:, 1].min() < s.margin - 0.01 or
                    allp[:, 0].max() > s.width - s.margin + 0.01 or allp[:, 1].max() > s.height - s.margin + 0.01):
                problems.append(f"лист {sh.index}: деталь {p.group_index + 1} выходит за поле раскладки")
        # перекрытия по растру
        res_mm = 0.5
        OFF = 4                                   # запас пикселей, чтобы деталь у края листа не выходила за растр
        W, H = int(sh.width / res_mm) + 2 * OFF, int(sh.height / res_mm) + 2 * OFF
        canvas = np.zeros((H, W), dtype=np.uint8)
        for p, loops in polys:
            x0, y0 = loops[0].min(axis=0)
            x1, y1 = loops[0].max(axis=0)
            gx, gy = int(x0 / res_mm) + OFF - 1, int(y0 / res_mm) + OFF - 1
            w, h = int((x1 - x0) / res_mm) + 4, int((y1 - y0) / res_mm) + 4
            img = Image.new("L", (w, h), 0)
            d = ImageDraw.Draw(img)
            sc = lambda q: [((float(a) / res_mm + OFF - gx), (float(b) / res_mm + OFF - gy)) for a, b in q]
            d.polygon(sc(loops[0]), fill=1)
            for hole in loops[1:]:
                d.polygon(sc(hole), fill=0)
            arr = np.asarray(img)
            canvas[gy:gy + h, gx:gx + w] += arr
        if (canvas > 1).any():
            problems.append(f"лист {sh.index}: пересечение деталей ({int((canvas > 1).sum())} пикс.)")
        # расстояния
        dense = [np.vstack([_densify(lp, 0.5) for lp in loops]) for _, loops in polys]
        bbs = np.array([p.bbox for p, _ in polys]) if polys else np.zeros((0, 4))
        need = s.eff_gap
        for a in range(len(polys)):
            for b in range(a + 1, len(polys)):
                A, B = bbs[a], bbs[b]
                if A[0] > B[2] + need + 1 or B[0] > A[2] + need + 1 or A[1] > B[3] + need + 1 or B[1] > A[3] + need + 1:
                    continue
                d, _ = cKDTree(dense[b]).query(dense[a])
                m = float(d.min())
                min_dist = min(min_dist, m)
                if m < need - 0.15:
                    problems.append(f"лист {sh.index}: зазор {m:.2f} мм между позициями "
                                    f"{polys[a][0].group_index + 1} и {polys[b][0].group_index + 1} (нужно {need:g})")
    return {"ok": not problems, "problems": problems, "min_distance": None if math.isinf(min_dist) else min_dist}
