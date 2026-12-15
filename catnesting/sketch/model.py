"""Эскиз: сущности, слои с операциями, преобразования, undo/redo, мост к раскладке и DXF."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

import numpy as np

from ..core.geometry import EllipseSeg, LineSeg, arc_seg, bulge_seg, circle_seg, mat_rotate, mat_translate, apply_mat
from ..core.layers import parse_layer
from ..core.model import Path, RawDrawing

KINDS = ("line", "poly", "circle", "arc")


@dataclass
class Entity:
    kind: str                      # line | poly | circle | arc
    layer: str = "0"
    pts: list = field(default_factory=list)      # line: 2 точки; poly: вершины; circle/arc: [центр]
    bulges: list = field(default_factory=list)   # poly: выпуклость на каждую вершину
    closed: bool = False           # poly
    r: float = 0.0                 # circle/arc
    a0: float = 0.0                # arc: углы, градусы, против часовой
    a1: float = 0.0
    id: int = 0

    # ------------------------------------------------------------ геометрия
    def segments(self) -> list:
        P = [np.asarray(p, float) for p in self.pts]
        if self.kind == "line":
            return [LineSeg(P[0], P[1])]
        if self.kind == "circle":
            return [circle_seg(P[0], self.r)]
        if self.kind == "arc":
            return [arc_seg(P[0], self.r, self.a0, self.a1)]
        segs = []
        n = len(P)
        bl = list(self.bulges) + [0.0] * (n - len(self.bulges))
        for i in range(n if self.closed else n - 1):
            a, b = P[i], P[(i + 1) % n]
            if float(np.hypot(*(b - a))) > 1e-9:
                segs.append(bulge_seg(a, b, bl[i]))
        return segs

    def outline(self, tol: float = 0.05) -> np.ndarray:
        segs = self.segments()
        if not segs:
            return np.zeros((0, 2))
        return np.vstack([segs[0].flatten(tol)] + [s.flatten(tol)[1:] for s in segs[1:]])

    def is_closed(self) -> bool:
        return self.kind == "circle" or (self.kind == "poly" and self.closed)

    def bbox(self):
        o = self.outline()
        if not len(o):
            return (0, 0, 0, 0)
        return float(o[:, 0].min()), float(o[:, 1].min()), float(o[:, 0].max()), float(o[:, 1].max())

    def snap_points(self) -> list:
        """Характерные точки: концы, середины, центры, квадранты."""
        out = []
        if self.kind == "line":
            a, b = (np.asarray(p, float) for p in self.pts)
            out += [tuple(a), tuple(b), tuple((a + b) / 2)]
        elif self.kind == "poly":
            for s in self.segments():
                out += [tuple(s.start()), tuple(s.end())]
        elif self.kind == "circle":
            c = np.asarray(self.pts[0], float)
            out += [tuple(c)] + [tuple(c + self.r * np.array(d)) for d in ((1, 0), (0, 1), (-1, 0), (0, -1))]
        elif self.kind == "arc":
            c = np.asarray(self.pts[0], float)
            s = self.segments()[0]
            out += [tuple(c), tuple(s.start()), tuple(s.end())]
        return out

    def distance(self, x: float, y: float) -> float:
        o = self.outline(0.2)
        if len(o) == 0:
            return 1e18
        if len(o) == 1:
            return float(np.hypot(o[0][0] - x, o[0][1] - y))
        a, b = o[:-1], o[1:]
        ab = b - a
        L2 = np.maximum((ab ** 2).sum(1), 1e-12)
        t = np.clip(((np.array([x, y]) - a) * ab).sum(1) / L2, 0, 1)
        proj = a + t[:, None] * ab
        return float(np.hypot(proj[:, 0] - x, proj[:, 1] - y).min())

    # ------------------------------------------------------------ преобразования
    def transformed(self, m: np.ndarray) -> "Entity":
        """Аффинное преобразование без перекоса: перенос, поворот, зеркало (det<0), равномерный масштаб."""
        e = copy.deepcopy(self)
        e.pts = [tuple(apply_mat(m, np.asarray(p, float))) for p in self.pts]
        det = float(m[0, 0] * m[1, 1] - m[0, 1] * m[1, 0])
        sc = math.sqrt(abs(det))
        if self.kind in ("circle", "arc"):
            e.r = self.r * sc
        if self.kind == "arc":
            sg = self.segments()[0].transformed(m)
            p0, p1 = (sg.end(), sg.start()) if det < 0 else (sg.start(), sg.end())   # зеркало меняет направление обхода
            c = np.asarray(e.pts[0], float)
            e.a0 = math.degrees(math.atan2(p0[1] - c[1], p0[0] - c[0])) % 360.0
            e.a1 = math.degrees(math.atan2(p1[1] - c[1], p1[0] - c[0])) % 360.0
        if self.kind == "poly" and det < 0:
            e.bulges = [-b for b in (list(self.bulges) + [0.0] * (len(self.pts) - len(self.bulges)))]
        return e


def rect_entity(x0, y0, x1, y1, layer="0") -> Entity:
    xa, xb, ya, yb = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    return Entity("poly", layer, [(xa, ya), (xb, ya), (xb, yb), (xa, yb)], [0.0] * 4, True)


def slot_entity(p0, p1, width, layer="0") -> Entity:
    """Паз (скруглённый прямоугольник) вдоль отрезка p0–p1, ширина width."""
    a, b = np.asarray(p0, float), np.asarray(p1, float)
    d = b - a
    L = float(np.hypot(*d))
    if L < 1e-9:
        return Entity("circle", layer, [tuple(a)], r=width / 2)
    u = d / L
    n = np.array([-u[1], u[0]]) * width / 2
    pts = [a - n, b - n, b + n, a + n]
    return Entity("poly", layer, [tuple(p) for p in pts], [0.0, 1.0, 0.0, 1.0], True)


def arc_three_points(p0, p1, p2, layer="0"):
    """Дуга через три точки (начало, любая точка на дуге, конец) -> Entity или None, если точки на одной прямой."""
    a, b, c = (np.asarray(p, float) for p in (p0, p1, p2))
    d = 2 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1]) + c[0] * (a[1] - b[1]))
    if abs(d) < 1e-9:
        return None
    ux = ((a @ a) * (b[1] - c[1]) + (b @ b) * (c[1] - a[1]) + (c @ c) * (a[1] - b[1])) / d
    uy = ((a @ a) * (c[0] - b[0]) + (b @ b) * (a[0] - c[0]) + (c @ c) * (b[0] - a[0])) / d
    ctr = np.array([ux, uy])
    r = float(np.hypot(*(a - ctr)))
    ang = lambda p: math.degrees(math.atan2(p[1] - uy, p[0] - ux)) % 360.0
    ccw = ((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) > 0
    s, e = (ang(a), ang(c)) if ccw else (ang(c), ang(a))
    return Entity("arc", layer, [tuple(ctr)], r=r, a0=s, a1=e)


@dataclass
class Layer:
    name: str
    color: str = "#d0d0d0"
    visible: bool = True
    locked: bool = False


def op_layer_name(op: str, thickness: float = 16.0, diameter: float = 0.0, depth: float = 0.0, side: str = "FK") -> str:
    """Имя слоя по операции — та же грамматика, что у Базис (`core/layers.py`)."""
    g = lambda v: f"{v:g}"
    if op == "panel":
        return f"{side}_{g(thickness)}"
    if op == "drill":
        return f"Z_{g(diameter)}_{g(depth)}"
    if op == "pocket":
        return f"NZ_{g(depth)}"
    return {"cut_outer": "CUT_OUTER", "cut_inner": "CUT_INNER", "engrave": "ENGRAVE", "sheet": "SHEET"}.get(op, "0")


def layer_title(name: str) -> str:
    """Понятное описание слоя для списка."""
    op = parse_layer(name)
    if op.kind == "panel":
        return f"контур детали, толщина {op.thickness:g}"
    if op.kind == "drill":
        return f"сверловка Ø{op.diameter:g}, глубина {op.depth:g}"
    if op.kind == "pocket":
        return f"паз/выборка, глубина {op.depth:g}"
    return {"cut_outer": "внешний рез", "cut_inner": "внутренний рез", "engrave": "гравировка", "sheet": "лист"}.get(op.kind, "прочее")


LAYER_COLORS = {"panel": "#4fa3ff", "drill": "#e060e0", "pocket": "#ffb030", "cut_outer": "#4fa3ff", "cut_inner": "#60d080",
                "engrave": "#c0c0c0", "sheet": "#808080", "other": "#d0d0d0"}


def layer_color(name: str) -> str:
    return LAYER_COLORS.get(parse_layer(name).kind, "#d0d0d0")


class Sketch:
    """Набор сущностей + слои + история (снимки)."""

    def __init__(self, name: str = "Эскиз"):
        self.name = name
        self.entities: list[Entity] = []
        self.layers: dict[str, Layer] = {"FK_16": Layer("FK_16", layer_color("FK_16"))}
        self.current_layer = "FK_16"
        self._next = 1
        self._undo: list = []
        self._redo: list = []
        self.path = ""

    # ------------------------------------------------------------ слои
    def ensure_layer(self, name: str) -> Layer:
        if name not in self.layers:
            self.layers[name] = Layer(name, layer_color(name))
        return self.layers[name]

    def used_layers(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self.entities:
            out[e.layer] = out.get(e.layer, 0) + 1
        return out

    # ------------------------------------------------------------ история
    def snapshot(self):
        self._undo.append((copy.deepcopy(self.entities), copy.deepcopy(self.layers), self._next))
        if len(self._undo) > 200:
            self._undo.pop(0)
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append((copy.deepcopy(self.entities), copy.deepcopy(self.layers), self._next))
        self.entities, self.layers, self._next = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append((copy.deepcopy(self.entities), copy.deepcopy(self.layers), self._next))
        self.entities, self.layers, self._next = self._redo.pop()
        return True

    # ------------------------------------------------------------ правка
    def add(self, e: Entity, snap: bool = True) -> Entity:
        if snap:
            self.snapshot()
        e.id = self._next
        self._next += 1
        if not e.layer or e.layer == "0":
            e.layer = self.current_layer
        self.ensure_layer(e.layer)
        self.entities.append(e)
        return e

    def get(self, eid: int) -> Entity | None:
        return next((e for e in self.entities if e.id == eid), None)

    def delete(self, ids) -> int:
        ids = set(ids)
        n = sum(1 for e in self.entities if e.id in ids)
        if n:
            self.snapshot()
            self.entities = [e for e in self.entities if e.id not in ids]
        return n

    def move_to_layer(self, ids, layer: str) -> int:
        ids = set(ids)
        hit = [e for e in self.entities if e.id in ids]
        if hit:
            self.snapshot()
            self.ensure_layer(layer)
            for e in hit:
                e.layer = layer
        return len(hit)

    def transform(self, ids, m: np.ndarray, copy_: bool = False) -> list[Entity]:
        ids = set(ids)
        src = [e for e in self.entities if e.id in ids]
        if not src:
            return []
        self.snapshot()
        out = []
        for e in src:
            ne = e.transformed(m)
            if copy_:
                ne.id = self._next
                self._next += 1
                self.entities.append(ne)
            else:
                ne.id = e.id
                self.entities[self.entities.index(e)] = ne
            out.append(ne)
        return out

    def move(self, ids, dx, dy, copy_: bool = False):
        return self.transform(ids, mat_translate(dx, dy), copy_)

    def rotate(self, ids, cx, cy, deg, copy_: bool = False):
        m = mat_translate(cx, cy) @ mat_rotate(math.radians(deg)) @ mat_translate(-cx, -cy)
        return self.transform(ids, m, copy_)

    def mirror(self, ids, p0, p1, copy_: bool = True):
        """Зеркало относительно прямой p0–p1."""
        a = np.asarray(p0, float)
        d = np.asarray(p1, float) - a
        L = float(np.hypot(*d))
        if L < 1e-9:
            return []
        u = d / L
        R = np.array([[2 * u[0] ** 2 - 1, 2 * u[0] * u[1]], [2 * u[0] * u[1], 2 * u[1] ** 2 - 1]])
        m = np.eye(3)
        m[:2, :2] = R
        m[:2, 2] = a - R @ a
        return self.transform(ids, m, copy_)

    def array_linear(self, ids, dx, dy, count: int):
        out = []
        for k in range(1, max(1, int(count))):
            out += self.move(ids, dx * k, dy * k, copy_=True)
        return out

    def bounds(self):
        if not self.entities:
            return None
        bs = [e.bbox() for e in self.entities]
        return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)

    # ------------------------------------------------------------ проверки
    def problems(self) -> list[str]:
        """Что мешает превратить эскиз в деталь: разомкнутые контуры, дубли, нулевые элементы."""
        out = []
        seen = set()
        for e in self.entities:
            if e.kind == "line" and float(np.hypot(*(np.asarray(e.pts[0]) - np.asarray(e.pts[1])))) < 1e-6:
                out.append(f"#{e.id}: линия нулевой длины")
            if e.kind in ("circle", "arc") and e.r < 1e-6:
                out.append(f"#{e.id}: нулевой радиус")
            key = (e.kind, e.layer, tuple(round(v, 3) for p in e.pts for v in p), round(e.r, 3), e.closed)
            if key in seen:
                out.append(f"#{e.id}: дубликат")
            seen.add(key)
        open_ = [e for e in self.entities if not e.is_closed() and self.layers.get(e.layer, Layer(e.layer)).visible
                 and parse_layer(e.layer).kind not in ("engrave", "other", "sheet")]
        loose = _open_chain_ends(open_)
        if loose:
            out.append(f"Разомкнутые контуры на рабочих слоях: {loose} шт. — замкните их (команда «Склеить»)")
        return out

    def join_open(self, tol: float = 0.05) -> int:
        """Склеить цепочки отрезков/дуг/полилиний с совпадающими концами (по слою) в замкнутые полилинии."""
        chains = _chains([e for e in self.entities if e.kind in ("line", "poly", "arc") and not e.is_closed()], tol)
        made = 0
        keep = [e for e in self.entities]
        for ch in chains:
            if len(ch) < 2:
                continue
            pts, bulges, ok = _chain_to_poly(ch, tol)
            if pts is None:
                continue
            if made == 0:
                self.snapshot()
            ids = {e.id for e in ch}
            keep = [e for e in keep if e.id not in ids]
            ne = Entity("poly", ch[0].layer, pts, bulges, ok, id=self._next)
            self._next += 1
            keep.append(ne)
            made += 1
        self.entities = keep
        return made

    # ------------------------------------------------------------ вывод
    def paths(self, visible_only: bool = True) -> list[Path]:
        out = []
        for i, e in enumerate(self.entities):
            if visible_only and not self.layers.get(e.layer, Layer(e.layer)).visible:
                continue
            segs = e.segments()
            if segs:
                out.append(Path(segs, e.is_closed(), e.layer, i))
        return out

    def to_raw(self, name: str | None = None) -> RawDrawing:
        return RawDrawing(path=(name or self.name or "sketch") + ".dxf", paths=self.paths(), unit_note="эскиз, мм")

    @staticmethod
    def from_raw(raw: RawDrawing, name: str = "Эскиз") -> "Sketch":
        sk = Sketch(name)
        sk.layers.clear()
        for p in raw.paths:
            segs = p.segments
            if len(segs) == 1 and isinstance(segs[0], EllipseSeg):
                s = segs[0]
                r = float(np.hypot(*s.u))
                if abs(float(np.hypot(*s.u)) - float(np.hypot(*s.v))) < 1e-6:
                    if s.is_full():
                        sk.add(Entity("circle", p.layer, [tuple(s.c)], r=r), snap=False)
                        continue
                    a0 = math.degrees(s.t0) % 360.0
                    a1 = math.degrees(s.t1) % 360.0
                    if s.t1 < s.t0:
                        a0, a1 = a1, a0
                    sk.add(Entity("arc", p.layer, [tuple(s.c)], r=r, a0=a0, a1=a1), snap=False)
                    continue
            if len(segs) == 1 and isinstance(segs[0], LineSeg) and not p.closed:
                sk.add(Entity("line", p.layer, [tuple(segs[0].p0), tuple(segs[0].p1)]), snap=False)
                continue
            if not all(isinstance(s, (LineSeg, EllipseSeg)) for s in segs):
                continue
            pts = [tuple(s.start()) for s in segs]
            bl = [_seg_bulge(s) for s in segs]
            if not p.closed:
                pts.append(tuple(segs[-1].end()))
                bl.append(0.0)
            sk.add(Entity("poly", p.layer, pts, bl, p.closed), snap=False)
        if sk.layers:
            sk.current_layer = next(iter(sk.layers))
        else:
            sk.layers["FK_16"] = Layer("FK_16", layer_color("FK_16"))
        sk._undo.clear()
        return sk


def _seg_bulge(s) -> float:
    if isinstance(s, EllipseSeg):
        return math.tan((s.t1 - s.t0) / 4.0)
    return 0.0


def _ends(e: Entity):
    s = e.segments()
    return np.asarray(s[0].start(), float), np.asarray(s[-1].end(), float)


def _open_chain_ends(ents) -> int:
    return len(_chains(ents, 0.05)) if ents else 0


def _chains(ents, tol):
    """Группы объектов, связанных концами (по слою)."""
    n = len(ents)
    parent = list(range(n))

    def f(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    ends = [_ends(e) for e in ents]
    for i in range(n):
        for j in range(i + 1, n):
            if ents[i].layer != ents[j].layer:
                continue
            if any(float(np.hypot(*(a - b))) <= tol for a in ends[i] for b in ends[j]):
                parent[f(i)] = f(j)
    groups: dict[int, list] = {}
    for i in range(n):
        groups.setdefault(f(i), []).append(ents[i])
    return list(groups.values())


def _chain_to_poly(ch, tol):
    """Упорядочить цепочку: -> (вершины, bulges, замкнута) либо (None, None, False)."""
    segs = []
    for e in ch:
        segs += e.segments()
    order = [segs.pop(0)]
    while segs:
        tail = order[-1].end()
        for k, s in enumerate(segs):
            if float(np.hypot(*(s.start() - tail))) <= tol:
                order.append(segs.pop(k))
                break
            if float(np.hypot(*(s.end() - tail))) <= tol:
                order.append(segs.pop(k).reversed())
                break
        else:
            return None, None, False
    closed = float(np.hypot(*(order[-1].end() - order[0].start()))) <= tol
    pts = [tuple(s.start()) for s in order]
    bl = [_seg_bulge(s) for s in order]
    if not closed:
        pts.append(tuple(order[-1].end()))
        bl.append(0.0)
    return pts, bl, closed
