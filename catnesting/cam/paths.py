"""Модель траекторий: контур детали + фреза + параметры → траектория → программа ЧПУ.

Ручной режим: пользователь выбирает контуры (Loop) и фрезу, программа создаёт CamPath с разумными значениями,
которые затем правятся. Одна траектория = один замкнутый контур, один инструмент.
"""
from __future__ import annotations

from dataclasses import replace as dc_replace

import math
from dataclasses import dataclass, field

import numpy as np

from ..core.layers import parse_layer
from ..export.writers import sheet_loops
from .post import Post, ToolInfo
from .post import Move
from .toolpath import CamSettings, _area, _closest_rotate, contour_moves, loop_points, offset_loop, passes, pocket_moves
from .tools import Tool

PLUNGE_SYMBOL = {"direct": "↓", "ramp": "⟋", "helix": "◎"}
PLUNGE_NAME = {"direct": "прямое", "ramp": "зигзаг", "helix": "спираль"}
SIDES = {"auto": "Авто (снаружи детали / внутри отверстия)", "out": "Снаружи контура", "in": "Внутри контура", "on": "По линии (ось фрезы на контуре)"}


@dataclass
class Loop:
    id: int
    sheet: int
    kind: str                 # outer | inner | drill (сверловка Z_D_H) | pocket (паз/выборка NZ_H)
    pts: np.ndarray           # (N, 2) замкнутый контур в координатах листа
    name: str = ""
    layer: str = ""           # исходный слой (Z_8_12, NZ_8, CUT_OUTER…)
    depth: float = 0.0        # глубина из имени слоя (0 — не задана / насквозь)
    diameter: float = 0.0     # диаметр отверстия (из слоя или по контуру)
    part: int = -1            # номер детали на листе (для выбора «вся деталь»)
    sub: str = ""             # chamfer | fillet — обработка кромки профильной фрезой (слой OP_…)
    op_tool: str = ""         # фреза из библиотеки, назначенная в эскизе (слой OP_…)
    allowance: float = 0.0    # припуск из слоя OP_…
    relief: str = ""          # id карты высот рельефа (слой OP_RELIEF_…@id)
    mat: tuple | None = None  # матрица деталь → лист (6 чисел), нужна рельефу
    back: bool = False        # обработка с обратной стороны (слой B_…): подсвечивается, в авто-режиме пропускается

    @property
    def area(self) -> float:
        return abs(_area(self.pts))

    @property
    def size(self) -> float:
        """Эквивалентный диаметр по площади."""
        return self.diameter or math.sqrt(4 * self.area / math.pi)

    @property
    def center(self):
        return (float(self.pts[:, 0].mean()), float(self.pts[:, 1].mean()))

    @property
    def bbox(self):
        return (float(self.pts[:, 0].min()), float(self.pts[:, 1].min()), float(self.pts[:, 0].max()), float(self.pts[:, 1].max()))


class LoopList(list):
    skipped_open = 0            # открытые линии (пазы линией) пока не обрабатываются


def extract_loops(sheet, sheet_index: int, flat_tol: float = 0.02) -> list[Loop]:
    """Все контуры листа: внешние, отверстия, а также сверловка и пазы неполной глубины со слоёв БАЗИС (Z_D_H, NZ_H)."""
    out = LoopList()
    items = sheet_loops(sheet)
    names = []
    owners = []
    for k, p in enumerate(sheet.placed):
        nm = getattr(getattr(p, "group", None), "name", "") or f"Деталь {k + 1}"
        names.append(nm)
        names += [nm] * len(p.part.holes)
        owners += [k] * (1 + len(p.part.holes))
    # sheet_loops отдаёт для каждой детали сначала внешний контур, затем отверстия — имена идут в том же порядке
    for i, (layer, segs) in enumerate(items):
        pts = loop_points(segs, flat_tol)
        if len(pts) < 3:
            continue
        out.append(Loop(len(out), sheet_index, "outer" if layer == "CUT_OUTER" else "inner", pts,
                        names[i] if i < len(names) else "", layer, part=owners[i] if i < len(owners) else -1))
    for k, p in enumerate(sheet.placed):
        nm = getattr(getattr(p, "group", None), "name", "") or f"Деталь {k + 1}"
        for segs, closed, layer in getattr(p.part, "drills", []):
            if not closed:
                out.skipped_open += 1
                continue
            pts = loop_points([sg.transformed(p.matrix) for sg in segs], flat_tol)
            if len(pts) < 3:
                continue
            op = parse_layer(layer)
            kind = "drill" if op.kind == "drill" else "pocket"
            out.append(Loop(len(out), sheet_index, kind, pts, nm, layer, op.depth, op.diameter, k, sub=op.sub,
                            op_tool=op.tool, allowance=op.allowance, relief=op.relief, mat=tuple(float(v) for v in np.asarray(p.matrix, float)[:2].ravel()),
                            back=op.back))
    return out


ORDERS = {"anchor": "К самой большой детали (дальние первыми, врезание со стороны цели)", "default": "Как есть: сначала отверстия, затем контуры сверху вниз",
          "bt": "Снизу вверх", "tb": "Сверху вниз", "lr": "Слева направо", "rl": "Справа налево",
          "opt": "Оптимально (короче холостой ход)", "small": "От малого к большему (по габариту)",
          "large": "От большого к малому (по габариту)"}

_KIND_RANK = {"drill": 0, "pocket": 1, "inner": 2, "outer": 3}      # внутри детали: сначала сверловка, выборка, отверстия, контур — последним


def _bbox(loops):
    xs = np.concatenate([l.pts[:, 0] for l in loops])
    ys = np.concatenate([l.pts[:, 1] for l in loops])
    return float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())


def _lines(items, key_main, key_cross, tol):
    """Строки/столбцы: элементы группируются по близости key_main (в пределах tol), внутри — по key_cross."""
    items = sorted(items, key=key_main)
    rows, cur, ref = [], [], None
    for it in items:
        v = key_main(it)
        if ref is None or abs(v - ref) <= tol:
            cur.append(it)
            ref = v if ref is None else ref
        else:
            rows.append(cur)
            cur, ref = [it], v
    if cur:
        rows.append(cur)
    out = []
    for r in rows:
        out += sorted(r, key=key_cross)
    return out


def _nn_order(centers: np.ndarray, start) -> list:
    """Жадный ближайший сосед от точки start + улучшение 2-opt (открытый маршрут)."""
    n = len(centers)
    if n <= 2:
        return list(range(n))
    left = set(range(n))
    cur = np.asarray(start, float)
    route = []
    while left:
        j = min(left, key=lambda i: float(np.hypot(*(centers[i] - cur))))
        route.append(j)
        left.discard(j)
        cur = centers[j]
    if n <= 400:
        pts = np.vstack([np.asarray(start, float)[None, :], centers[route]])
        d = lambda a, b: float(np.hypot(*(pts[a] - pts[b])))
        improved, guard = True, 0
        while improved and guard < 30:
            improved = False
            guard += 1
            for i in range(0, n - 1):
                for k in range(i + 1, n):
                    a, b = i, i + 1
                    c, e = k + 1, k + 2 if k + 2 <= n else None
                    old = d(a, b) + (d(c, e) if e is not None else 0.0)
                    new = d(a, c) + (d(b, e) if e is not None else 0.0)
                    if new + 1e-9 < old:
                        pts[b:c + 1] = pts[b:c + 1][::-1].copy()
                        route[i:k + 1] = route[i:k + 1][::-1]
                        improved = True
    return route


def order_loops(loops: list, mode: str = "default", start=(0.0, 0.0)) -> list:
    """Порядок обработки выбранных контуров. Единица порядка — деталь (все выбранные её контуры вместе):
    внутри детали сначала сверловка/выборка/отверстия, контур — последним."""
    if len(loops) < 2:
        return list(loops)
    if mode == "default":
        return sorted(loops, key=lambda l: (_KIND_RANK.get(l.kind, 3) if l.kind != "outer" else 3, -l.bbox[3], l.bbox[0]))
    units: dict = {}
    for l in loops:
        units.setdefault(l.part if l.part >= 0 else -1 - l.id, []).append(l)
    U = list(units.values())
    info = []
    for u in U:
        x0, y0, x1, y1 = _bbox(u)
        info.append({"u": u, "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2, "size": min(x1 - x0, y1 - y0),
                     "area": (x1 - x0) * (y1 - y0)})
    med = float(np.median([i["size"] for i in info])) or 1.0
    tol = 0.5 * med
    if mode == "bt":
        info = _lines(info, lambda i: i["cy"], lambda i: i["cx"], tol)
    elif mode == "tb":
        info = _lines(info, lambda i: -i["cy"], lambda i: i["cx"], tol)
    elif mode == "lr":
        info = _lines(info, lambda i: i["cx"], lambda i: i["cy"], tol)
    elif mode == "rl":
        info = _lines(info, lambda i: -i["cx"], lambda i: i["cy"], tol)
    elif mode == "small":
        info = sorted(info, key=lambda i: (round(i["size"], 1), i["area"]))
    elif mode == "large":
        info = sorted(info, key=lambda i: (-round(i["size"], 1), -i["area"]))
    elif mode == "opt":
        c = np.array([[i["cx"], i["cy"]] for i in info])
        info = [info[j] for j in _nn_order(c, start)]
    res = []
    for i in info:
        u = i["u"]
        ctr = np.array([[float(l.pts[:, 0].mean()), float(l.pts[:, 1].mean())] for l in u])
        if mode == "opt" and len(u) > 2:
            last = res[-1].pts.mean(axis=0) if res else np.asarray(start, float)
            order = _nn_order(ctr, last)
            u = [u[j] for j in order]
            u.sort(key=lambda l: 1 if l.kind == "outer" else 0)       # контур детали — последним
        else:
            u = sorted(u, key=lambda l: (_KIND_RANK.get(l.kind, 3), -l.bbox[3], l.bbox[0]))
            if mode in ("bt", "tb", "lr", "rl"):
                kk = {"bt": lambda l: l.pts[:, 1].mean(), "tb": lambda l: -l.pts[:, 1].mean(),
                      "lr": lambda l: l.pts[:, 0].mean(), "rl": lambda l: -l.pts[:, 0].mean()}[mode]
                u = sorted(u, key=lambda l: (1 if l.kind == "outer" else 0, kk(l)))
        res += u
    return res


def detach_part(loops: list, paths: list, part: int, sheet_key: int, margin: float = 10.0):
    """Деталь №part с листа → отдельный лист: деталь сдвинута к нулю (отступ margin), траектории скопированы со сдвигом.
    -> (новые контуры, новые траектории, ширина, высота, имя детали)."""
    import dataclasses
    pl = [l for l in loops if l.part == part]
    if not pl:
        raise ValueError("нет такой детали")
    xs = np.concatenate([l.pts[:, 0] for l in pl])
    ys = np.concatenate([l.pts[:, 1] for l in pl])
    x0, y0, x1, y1 = float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())
    dx, dy = margin - x0, margin - y0
    mp, nl = {}, []
    for n, l in enumerate(pl):
        m = dataclasses.replace(l, id=n, sheet=sheet_key, pts=l.pts + np.array([dx, dy]), part=0)
        mp[l.id] = m
        nl.append(m)
    npaths = []
    for p in paths:
        if p.loop.id in mp:
            q = dataclasses.replace(p, loop=mp[p.loop.id])
            if p.start_xy is not None:
                q.start_xy = (p.start_xy[0] + dx, p.start_xy[1] + dy)
            npaths.append(q)
    outer = next((l for l in pl if l.kind == "outer"), pl[0])
    return nl, npaths, x1 - x0 + 2 * margin, y1 - y0 + 2 * margin, outer.name or "деталь"


def sheet_signature(sheet) -> str:
    """Короткий отпечаток раскладки листа: если раскладку пересчитали, траектории устарели."""
    parts = [f"{len(sheet.placed)}"]
    for p in sheet.placed[:50]:
        m = p.matrix
        parts.append(f"{m[0][2]:.1f},{m[1][2]:.1f},{m[0][0]:.2f}")
    return "|".join(parts)


OPS = {"cut": "Вдоль линии", "pocket": "Выборка (площадь)", "drill": "Сверление", "engrave": "Гравировка (V-фреза)", "relief": "Гравировка рельефа"}


def _insert_start(q: np.ndarray, pt) -> np.ndarray:
    """Добавляет в замкнутую ломаную q точку, ближайшую к pt (проекция на отрезок), и начинает обход с неё."""
    n = len(q)
    best = (1e18, 0, 0.0)
    for i in range(n):
        a, b = q[i], q[(i + 1) % n]
        d = b - a
        L2 = float(d @ d)
        t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, float((np.asarray(pt) - a) @ d) / L2))
        c = a + d * t
        dist = float(np.hypot(*(c - np.asarray(pt))))
        if dist < best[0]:
            best = (dist, i, t)
    _, i, t = best
    if t < 1e-6:
        return np.roll(q, -i, axis=0)
    if t > 1 - 1e-6:
        return np.roll(q, -((i + 1) % n), axis=0)
    c = q[i] + (q[(i + 1) % n] - q[i]) * t
    return np.vstack([c, np.roll(q, -(i + 1), axis=0)])


@dataclass
class CamPath:
    loop: Loop
    tool: Tool
    name: str = ""
    op: str = "cut"                  # cut — вдоль линии; pocket — выборка; drill — сверление
    thickness: float = 16.0
    side: str = "auto"
    climb: bool = False
    start: int = 0                   # вершина контура детали, с которой начинается врезание (если start_xy не задана)
    plunge: str = "ramp"
    last_pass: float = -1.0          # толщина последнего прохода: -1 — как во фрезе, 0 — выкл.
    first_pass: float = -1.0         # глубина первого прохода: -1 — как во фрезе, 0 — выкл.
    feed: float = 0.0                # мм/мин; 0 — как у фрезы
    plunge_feed: float = 0.0
    depth_extra: float = -1.0        # доп. глубина; -1 — как у фрезы
    depth_value: float = 0.0         # заданная глубина обработки, мм (0 — насквозь: толщина + доп. глубина)
    start_xy: tuple | None = None    # точка врезания, поставленная вручную на линии контура (координаты листа)
    enabled: bool = True             # выключенная траектория остаётся в списке, но не попадает в программу
    single_pass: bool = False        # резать в 1 проход на всю глубину (шаг по Z фрезы и чистовой проход не используются)
    tabs: int = 0                    # перемычки на внешнем контуре: сколько штук (0 — без перемычек)
    tab_w: float = 6.0               # длина перемычки, мм
    tab_h: float = 3.0               # высота перемычки над низом плиты, мм
    allowance: float = 0.0           # припуск, мм: + оставляет материал (фреза дальше от готового контура), − снимает больше; для «вдоль вектора» не действует

    def __post_init__(self):
        if not self.name:
            self.name = self.loop.name or f"Контур {self.loop.id + 1}"
        self.plunge = self.plunge or self.tool.plunge
        self.climb = bool(self.climb)

    # ---- производные значения
    @property
    def extra(self) -> float:
        return self.tool.extra_depth if self.depth_extra < 0 else self.depth_extra

    @property
    def eff_last(self) -> float:
        return self.tool.last_pass if self.last_pass < 0 else self.last_pass

    @property
    def eff_first(self) -> float:
        return self.tool.first_pass if self.first_pass < 0 else self.first_pass

    @property
    def depth(self) -> float:
        return self.depth_value if self.depth_value > 0 else self.thickness + self.extra

    @property
    def real_side(self) -> str:
        if self.op in ("pocket", "drill", "engrave", "relief"):
            return "in"
        if self.side != "auto":
            return self.side
        return "out" if self.loop.kind == "outer" else "in"

    @property
    def center_drill(self) -> bool:
        """Отверстие по диаметру фрезы сверлится одним врезанием в центре."""
        d = self.loop.size
        return self.op == "drill" and self.tool.diameter * 0.95 <= d <= self.tool.diameter * 1.05

    def cam_settings(self, arcs: bool = True, home_z: float = 50.0, clearance: float = 5.0) -> CamSettings:
        t = self.tool
        through = self.depth_value <= 0
        return CamSettings(tool_diameter=t.diameter, tool_number=t.number, tool_desc=t.name, rpm=t.rpm,
                           feed=self.feed or t.feed, plunge_feed=self.plunge_feed or t.plunge_feed,
                           thickness=self.thickness if through else self.depth_value, overcut=self.extra if through else 0.0,
                           max_step=(max(t.step_z, self.depth + 1.0) if self.single_pass else t.step_z),
                           last_pass=(0.0 if self.single_pass else (self.eff_last if self.op == "cut" else 0.0)),
                           first_pass=(0.0 if self.single_pass else self.eff_first),
                           clearance=clearance, home_z=home_z, arcs=arcs, climb=self.climb,
                           ramp=self.plunge in ("ramp", "helix"), ramp_angle=t.ramp_angle, ramp_len=t.ramp_len,
                           tab_n=(self.tabs if self.op == "cut" and self.depth_value <= 0 else 0), tab_w=self.tab_w, tab_h=self.tab_h)

    def _orient(self, q, transform, ref):
        s = self.real_side
        if transform is not None:
            q = np.array([transform(float(x), float(y)) for x, y in q], float)
        want_ccw = (s in ("out", "on")) == self.climb
        if (_area(q) > 0) != want_ccw:
            q = q[::-1]
        return q

    def _ckey(self):
        pts = self.loop.pts
        return (len(pts), float(pts[0][0]), float(pts[0][1]), float(pts[:, 0].sum()), float(pts[:, 1].sum()), self.op, self.side, self.climb,
                self.start, None if self.start_xy is None else (float(self.start_xy[0]), float(self.start_xy[1])), self.tool.diameter, self.tool.axis_r,
                self.tool.step_over, self.allowance, self.depth_value > 0, round(self.depth, 4), self.tool.kind, self.tool.angle, self.tool.edge_mode, self.tool.rel_offset,
                self.tool.tip_w, self.tool.cut_length)

    def _engrave_rings(self) -> list:
        """[(кольцо, глубина)] гравировки V-фрезой (кэшируется по тем же параметрам, что и контуры)."""
        from .engrave import engrave_rings
        key = self._ckey()
        c = self.__dict__.get("_er")
        if c is None or c[0] != key:
            t = self.tool
            zmax = min(t.cut_len_calc, self.depth_value if self.depth_value > 0 else 1e9, max(self.thickness - 0.1, 0.1))
            rings = engrave_rings(self.loop.pts, t.tip_w / 2.0, t._vt(), zmax, max(0.1, min(t.step_over, 1.0)))
            c = (key, rings)
            self.__dict__["_er"] = c
        return c[1]

    def ring_lifts(self) -> set:
        """Индексы колец выборки, перед которыми фрезу надо поднять (переход в другую ветку области)."""
        self.contours(None)
        return set(self.__dict__.get("_lifts", set())) if self.op in ("pocket", "drill") else set()

    def ring_depths(self) -> list:
        """Глубины колец гравировки в том же порядке, что и contours() (для остальных операций — пусто)."""
        return [float(z) for _q, z in self._engrave_rings()] if self.op == "engrave" else []

    def contours(self, transform=None) -> list:
        """Список замкнутых траекторий оси фрезы (результат запоминается: пересчёт только при смене параметров)."""
        if transform is not None:
            return self._contours(transform)
        key = self._ckey()
        c = self.__dict__.get("_cc")
        if c is None or c[0] != key:
            c = (key, self._contours(None))
            self.__dict__["_cc"] = c
        return [q.copy() for q in c[1]]

    def _contours(self, transform=None) -> list:
        """Список замкнутых траекторий оси фрезы. cut: одна; pocket: от края к центру; drill: кольцо или пусто (сверление по центру)."""
        pts = self.loop.pts
        s = self.real_side
        r = max(0.0, self.tool.axis_r_at(self.depth) + (self.allowance if s != "on" else 0.0))
        if self.op == "drill" and self.center_drill:
            return []
        if self.op == "engrave":
            outs = [q for q, _z in self._engrave_rings()]
            if not outs:
                return []
        elif self.op == "relief":
            outs = [pts]                                         # контур области рельефа (для показа и проверок)
        elif self.op == "pocket" or (self.op == "drill" and self.depth_value > 0):      # глухое отверстие больше фрезы — выбирается целиком, без «пробки»
            q = offset_loop(pts, -r)
            outs = []
            lifts = set()
            step = max(self.tool.step_over, 0.1)
            while q is not None and len(outs) < 400:
                outs.append(q)
                q = offset_loop(q, -step)
            base = outs[-1] if outs else pts
            ar = abs(_area(base))
            per = float(np.hypot(*(np.roll(base, -1, axis=0) - base).T).sum())
            if ar / max(per, 1e-9) > 1.0 * step and len(outs) < 400:
                # точное смещение схлопнулось из-за узкой детали (паз, перемычка), а область ещё большая — добираем растровыми кольцами
                from .rasterofs import level_rings
                lv = [step * (k + 1) for k in range(400)] if outs else [r + step * k for k in range(400)]
                for ring, _k, lift in level_rings(base, lv):
                    if lift or not outs:
                        lifts.add(len(outs))
                    outs.append(ring)
                lifts.discard(0)
            self.__dict__["_lifts"] = lifts
            if not outs:
                return []
            for _ in range(6):                  # «остров» в центре, оставшийся между последним кольцом и серединой — добираем
                last = outs[-1]
                if offset_loop(last, -r) is None:
                    break
                nxt = next((q2 for q2 in (offset_loop(last, -step * fr) for fr in (0.75, 0.5, 0.35, 0.2, 0.1)) if q2 is not None), None)
                if nxt is None:                 # совсем малый остров: короткий проход через его центр
                    c = last.mean(axis=0)
                    nxt = np.array([[c[0] - 0.1, c[1] - 0.1], [c[0] + 0.1, c[1] - 0.1], [c[0] + 0.1, c[1] + 0.1], [c[0] - 0.1, c[1] + 0.1]])
                    outs.append(nxt)
                    break
                outs.append(nxt)
        else:
            q = pts if s == "on" else offset_loop(pts, r if s == "out" else -r)
            if q is None:
                return []
            outs = [q]
        res = []
        tf_start = None
        sp = np.asarray(self.start_xy, float) if self.start_xy is not None else pts[self.start % len(pts)]
        auto_mid = False
        if self.start_xy is None and self.op == "cut" and self.start == 0 and len(pts) >= 3:
            e = np.roll(pts, -1, axis=0) - pts                 # точка врезания не задана — ставим в середину самой длинной стороны
            ln = np.hypot(e[:, 0], e[:, 1])
            if ln.max() > 2.0 * float(np.median(ln)):
                k = int(ln.argmax())
                sp = pts[k] + e[k] / 2.0
                auto_mid = True
        sp_t = np.array(transform(float(sp[0]), float(sp[1])), float) if transform is not None else sp
        ref = sp_t
        for i, q in enumerate(outs):
            q = self._orient(q, transform, ref)
            if i == 0 and (self.start_xy is not None or auto_mid):
                q = _insert_start(q, sp_t)
            else:
                q = _closest_rotate(q, ref)
            ref = q[0]
            res.append(q)
        return res

    def contour(self, transform=None):
        """Первая (внешняя) траектория для показа; None, если фреза не помещается."""
        c = self.contours(transform)
        if c:
            return c[0]
        if self.op == "drill" and self.center_drill:
            cx, cy = self.loop.center
            a = np.linspace(0, 2 * math.pi, 25)[:-1]
            q = np.column_stack([cx + self.tool.diameter / 2 * np.cos(a), cy + self.tool.diameter / 2 * np.sin(a)])
            return q if transform is None else np.array([transform(float(x), float(y)) for x, y in q], float)
        return None

    def start_point(self):
        if self.start_xy is not None:
            return np.asarray(self.start_xy, float)
        if self.op == "drill" and self.center_drill:
            return np.asarray(self.loop.center, float)
        return self.loop.pts[self.start % len(self.loop.pts)]


def engrave_moves(p, cl, cs) -> list:
    """Ходы гравировки: каждое кольцо — на своей глубине (от границы к середине)."""
    from dataclasses import replace as _rep
    mv = []
    for q, z in zip(cl, p.ring_depths()):
        if z < 0.02:
            continue
        mv += contour_moves([(q, True)], _rep(cs, thickness=float(z), overcut=0.0, last_pass=0.0, first_pass=0.0))
    return mv


def default_path(loop: Loop, tool: Tool, thickness: float, climb: bool = False, last_pass: float = -1.0,
                 op: str | None = None, side: str = "auto", depth: float = 0.0, allowance: float = 0.0, single_pass: bool = False) -> CamPath:
    """Траектория по умолчанию: сверловка → сверление, паз → выборка, остальное — рез вдоль линии. Глубина — из слоя, если она там задана."""
    if op is None:
        op = {"drill": "drill", "pocket": "pocket"}.get(loop.kind, "cut")
    dv = depth if depth > 0 else (loop.depth if 0 < loop.depth < thickness - 0.01 else 0.0)     # глубина берётся из слоя автоматически
    return CamPath(loop=loop, tool=tool, thickness=thickness, climb=climb, plunge=tool.plunge, last_pass=last_pass,
                   op=op, side=side, depth_value=dv, allowance=allowance, single_pass=single_pass)


def single_pass_warnings(tool, depth: float) -> list[str]:
    """Предупреждения для реза в 1 проход: глубина больше рабочей длины фрезы или слишком велика для её диаметра."""
    w = []
    if tool.cut_length and depth > tool.cut_length + 1e-6:
        w.append(f"Глубина {depth:g} мм больше рабочей длины фрезы {tool.cut_length:g} мм — фреза не дорежет.")
    if tool.diameter > 0 and depth > 3.0 * tool.diameter + 1e-6:
        w.append(f"Глубина {depth:g} мм больше 3 диаметров фрезы (Ø{tool.diameter:g}): за один проход на такую глубину фреза может сломаться или увести.")
    return w


def path_warnings(p: CamPath) -> list[str]:
    from .tools import tool_warnings
    w = tool_warnings(p.tool, p.tool.diameter, p.thickness)
    if p.op == "engrave" and p.tool.kind != "v_bit":
        w.append("Гравировка рассчитана на V-образную фрезу (создайте её кнопкой «V-фреза…»).")
    if p.single_pass:
        w += single_pass_warnings(p.tool, p.depth)
    if p.plunge == "helix":
        w.append("Врезание по спирали пока выполняется как наклон зигзагом.")
    if p.contour() is None:
        w.append(f"«{p.name}»: фреза Ø{p.tool.diameter:g} не помещается в контур — траектория не построена.")
    if (p.op == "pocket" or (p.op == "drill" and p.depth_value > 0)) and p.tool.step_over > p.tool.diameter * 1.001:
        w.append(f"«{p.name}»: шаг выборки {p.tool.step_over:g} мм больше диаметра фрезы Ø{p.tool.diameter:g} — между проходами останутся гребни.")
    return w


def project_to_loop(pts: np.ndarray, x: float, y: float):
    """Ближайшая к (x, y) точка на замкнутом контуре: (px, py, расстояние)."""
    a = pts
    b = np.roll(pts, -1, axis=0)
    d = b - a
    L2 = np.maximum((d ** 2).sum(axis=1), 1e-12)
    t = np.clip(((x - a[:, 0]) * d[:, 0] + (y - a[:, 1]) * d[:, 1]) / L2, 0.0, 1.0)
    c = a + d * t[:, None]
    dist = np.hypot(c[:, 0] - x, c[:, 1] - y)
    i = int(np.argmin(dist))
    return float(c[i][0]), float(c[i][1]), float(dist[i])


def segment_midpoint(pts: np.ndarray, x: float, y: float, tol_deg: float = 1.5):
    """Середина прямого участка контура, ближайшего к (x, y): подряд идущие рёбра почти на одной прямой считаются одним отрезком.
    Возвращает (mx, my, расстояние от (x, y) до отрезка)."""
    p = np.asarray(pts, float)
    n = len(p)
    a, b = p, np.roll(p, -1, axis=0)
    d = b - a
    L2 = np.maximum((d ** 2).sum(axis=1), 1e-12)
    t = np.clip(((x - a[:, 0]) * d[:, 0] + (y - a[:, 1]) * d[:, 1]) / L2, 0.0, 1.0)
    c = a + d * t[:, None]
    i = int(np.argmin(np.hypot(c[:, 0] - x, c[:, 1] - y)))
    ang = np.arctan2(d[:, 1], d[:, 0])

    def same(j, k):
        da = abs((ang[j] - ang[k] + math.pi) % (2 * math.pi) - math.pi)
        return math.degrees(da) <= tol_deg

    lo = hi = i
    for _ in range(n):
        j = (lo - 1) % n
        if j == hi or not same(j, lo):
            break
        lo = j
    for _ in range(n):
        j = (hi + 1) % n
        if j == lo or not same(j, hi):
            break
        hi = j
    s0, s1 = p[lo], p[(hi + 1) % n]
    m = (s0 + s1) / 2.0
    q = np.array([x, y])
    dd = s1 - s0
    tt = float(np.clip(np.dot(q - s0, dd) / max(float(np.dot(dd, dd)), 1e-12), 0, 1))
    return float(m[0]), float(m[1]), float(np.hypot(*(q - (s0 + dd * tt))))


def _straight_runs(p: np.ndarray, tol_deg: float = 1.5) -> list:
    """Прямые участки замкнутого контура: [(начало, конец)], подряд идущие почти коллинеарные рёбра слиты."""
    n = len(p)
    d = np.roll(p, -1, axis=0) - p
    ang = np.arctan2(d[:, 1], d[:, 0])
    brk = [i for i in range(n) if abs((ang[i] - ang[i - 1] + math.pi) % (2 * math.pi) - math.pi) > math.radians(tol_deg)]
    if not brk:
        return []
    runs = []
    for k, b in enumerate(brk):
        e = brk[(k + 1) % len(brk)]
        runs.append((p[b], p[e]))                      # вершины b … e: от начала участка до начала следующего
    return runs


def snap_points(pts: np.ndarray) -> list:
    """Характерные точки контура для прилипания: углы, середины и четверти прямых сторон, крайние точки (четверти окружности)."""
    p = np.asarray(pts, float)
    out = []
    size = float(max(np.ptp(p[:, 0]), np.ptp(p[:, 1])))
    thr = max(3.0, 0.2 * size)
    for s0, s1 in _straight_runs(p):
        if float(np.hypot(*(s1 - s0))) < thr:
            continue                                   # короткие звенья — это дуга, не сторона
        for t in (0.0, 0.25, 0.5, 0.75):
            q = s0 + (s1 - s0) * t
            out.append((float(q[0]), float(q[1])))
    for arr in (p[:, 0], p[:, 1]):
        for k in (int(np.argmin(arr)), int(np.argmax(arr))):
            out.append((float(p[k][0]), float(p[k][1])))
    return out


def nearest_snap(pts: np.ndarray, x: float, y: float):
    """Ближайшая характерная точка контура: (px, py, расстояние)."""
    cand = snap_points(pts)
    best = min(cand, key=lambda c: math.hypot(c[0] - x, c[1] - y))
    return best[0], best[1], math.hypot(best[0] - x, best[1] - y)


def nearest_vertex(loop: Loop, x: float, y: float) -> int:
    d = np.hypot(loop.pts[:, 0] - x, loop.pts[:, 1] - y)
    return int(np.argmin(d))


def drill_moves(p: CamPath, cs: CamSettings, center) -> list[Move]:
    """Сверление по центру отверстия с выходом из заготовки на каждом шаге."""
    mv = [Move("rapid", z=cs.home_z), Move("rapid", x=float(center[0]), y=float(center[1])), Move("rapid", z=cs.clearance)]
    for z in passes(cs.thickness + cs.overcut, max(cs.max_step, 1.0), 0.0):
        mv.append(Move("feed", z=z, f=cs.plunge_feed))
        mv.append(Move("rapid", z=cs.clearance))
    mv.append(Move("rapid", z=cs.home_z))
    return mv


def relief_program_moves(p: CamPath, cs: CamSettings, tf, warns: list) -> list:
    """Гравировка рельефа: карта высот → растровые проходы; координаты — через матрицу детали на листе и станок."""
    import os
    from .heightmap import Heightmap, relief_path
    from .relief_path import relief_moves
    fp = relief_path(p.loop.relief)
    if not p.loop.relief or not os.path.isfile(fp):
        warns.append(f"«{p.name}»: карта высот рельефа «{p.loop.relief}» не найдена ({fp}) — траектория пропущена.")
        return []
    hm = Heightmap.load(fp)
    m = np.asarray(p.loop.mat if p.loop.mat else (1, 0, 0, 0, 1, 0), float).reshape(2, 3)

    def xf(x, y):
        X, Y = m[0, 0] * x + m[0, 1] * y + m[0, 2], m[1, 0] * x + m[1, 1] * y + m[1, 2]
        return tf(X, Y) if tf else (X, Y)
    if hm.max_depth + p.allowance > p.thickness - 0.05:
        warns.append(f"«{p.name}»: рельеф глубже толщины плиты ({hm.max_depth:g} мм при {p.thickness:g}) — проверьте глубину.")
    return relief_moves(hm, p.tool, cs, allowance=p.allowance, xf=xf)


def paths_program(paths: list[CamPath], post: Post, name: str, sheet_w: float, sheet_h: float, machine=None,
                  home_z: float = 50.0, clearance: float = 5.0):
    """Программа по списку траекторий в заданном порядке. Смена инструмента — при смене фрезы. -> (текст, предупреждения)."""
    warns: list[str] = []
    groups: list[tuple[ToolInfo, list]] = []
    box = [1e18, 1e18, -1e18, -1e18]

    def tf0(x, y):
        X, Y = machine.to_machine_xy(x, y, sheet_w, sheet_h)
        box[0], box[1], box[2], box[3] = min(box[0], X), min(box[1], Y), max(box[2], X), max(box[3], Y)
        return X, Y

    tf = tf0 if machine is not None else None
    last_key = None
    for p in paths:
        if not p.enabled:
            continue
        cs = p.cam_settings(arcs=post.has_arcs, home_z=home_z, clearance=clearance)
        if p.op == "drill" and p.center_drill:
            c = p.loop.center
            moves = drill_moves(p, cs, tf(*c) if tf else c)
        elif p.op == "relief":
            moves = relief_program_moves(p, cs, tf, warns)
            if not moves:
                continue
        else:
            cl = p.contours(tf)
            if not cl:
                warns.append(f"«{p.name}»: пропущена — фреза не помещается в контур")
                continue
            moves = []
            if p.op == "engrave":
                moves = engrave_moves(p, cl, cs)
            elif p.op == "pocket" or (p.op == "drill" and p.depth_value > 0):
                moves = pocket_moves(cl, cs, p.ring_lifts())            # кольца подряд, без подъёма фрезы между ними
            else:
                for q in cl:
                    moves += contour_moves([(q, True)], cs)
        if machine is not None and getattr(machine, "z_ref", "material") == "table":
            th_p = float(p.thickness)                 # Z=0 на столе: поверхность плиты на высоте толщины
            moves = [dc_replace(mv, z=mv.z + th_p) if (mv.z is not None and abs(mv.z - home_z) > 1e-9) else mv for mv in moves]
        key = (p.tool.number, p.tool.name, p.tool.diameter)
        if key != last_key:
            groups.append((ToolInfo(number=cs.tool_number, desc=f"{p.tool.name} D{p.tool.diameter:g}", rpm=cs.rpm, home_z=home_z), []))
            last_key = key
        groups[-1][1].extend(moves)
    if not groups:
        return "", warns + ["Нет траекторий для записи"]
    if machine is not None and box[0] < 1e17 and getattr(machine, "kind", "router") == "router":
        tx, ty = float(machine.table_x), float(machine.table_y)
        if machine.origin == "c":
            lx, hx, ly, hy = -tx / 2, tx / 2, -ty / 2, ty / 2
        else:
            lx, hx = 0.0, tx
            ly, hy = (-ty, 0.0) if machine.invert_y else (0.0, ty)
        eps = 0.5
        bad = []
        if box[0] < lx - eps or box[2] > hx + eps:
            bad.append(f"X {box[0]:.1f}…{box[2]:.1f} (поле станка {lx:g}…{hx:g})")
        if box[1] < ly - eps or box[3] > hy + eps:
            bad.append(f"Y {box[1]:.1f}…{box[3]:.1f} (поле станка {ly:g}…{hy:g})")
        if bad:
            warns.append("ВЫХОД ЗА РАБОЧЕЕ ПОЛЕ СТАНКА «" + machine.name + "»: " + "; ".join(bad)
                         + ". Станок остановится по мягкому лимиту — проверьте ориентацию и начало координат станка и лист.")
    if machine is not None and getattr(machine, "park", False) and groups:
        px, py = float(machine.park_x), float(machine.park_y)
        groups[-1][1].extend([Move("rapid", z=home_z), Move("rapid", x=px, y=py)])
        pz = float(getattr(machine, "park_z", home_z))
        if abs(pz - home_z) > 1e-6:
            groups[-1][1].append(Move("rapid", z=pz))
    th = max((p.thickness for p in paths if p.enabled), default=16.0)
    return post.generate(groups, name, (sheet_w, sheet_h, th)), warns


def reorder_paths(lst: list, ks: list, target: int, after: bool):
    """Переставить траектории с номерами ks так, чтобы они встали перед (или после) траектории target. Порядок выбранных сохраняется.
    -> (новый список, номера выбранных в нём)."""
    moved = [lst[k] for k in sorted(set(ks)) if 0 <= k < len(lst)]
    if not moved or not (0 <= target < len(lst)):
        return list(lst), sorted(set(ks))
    tgt = lst[target]
    if any(tgt is m for m in moved):
        return list(lst), sorted(set(ks))
    rest = [p for p in lst if not any(p is m for m in moved)]
    at = next(i for i, p in enumerate(rest) if p is tgt) + (1 if after else 0)
    new = rest[:at] + moved + rest[at:]
    return new, list(range(at, at + len(moved)))


SORTS = {
    "kind": "Сначала сверление, выборки и внутренние, потом внешние контуры",
    "tool": "По номеру фрезы (меньше смен инструмента)",
    "small": "Деталь за деталью: от малых к большим (внутри — внутренние, затем внешний)",
    "part": "Деталь за деталью в порядке, как сейчас (внутри — внутренние, затем внешний)",
}


def _rank(p) -> int:
    if p.op == "drill":
        return 0
    if p.op in ("pocket", "engrave", "relief"):
        return 1
    return 3 if p.real_side == "out" else 2


def sort_paths(lst: list, mode: str) -> list:
    """Быстрая сортировка списка траекторий (устойчивая: порядок внутри одинаковых сохраняется)."""
    if mode == "kind":
        return sorted(lst, key=_rank)
    if mode == "tool":
        return sorted(lst, key=lambda p: (p.tool.number, _rank(p)))
    first: dict = {}
    for p in lst:
        first.setdefault((p.loop.sheet, p.loop.part), len(first))
    if mode == "small":
        area: dict = {}
        for p in lst:
            k = (p.loop.sheet, p.loop.part)
            area[k] = max(area.get(k, 0.0), p.loop.area if p.loop.kind == "outer" else 0.0)
        return sorted(lst, key=lambda p: (area[(p.loop.sheet, p.loop.part)], first[(p.loop.sheet, p.loop.part)], _rank(p)))
    if mode == "part":
        return sorted(lst, key=lambda p: (first[(p.loop.sheet, p.loop.part)], _rank(p)))
    return list(lst)
