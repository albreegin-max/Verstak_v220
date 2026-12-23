"""Эскиз: сущности, слои с операциями, преобразования, undo/redo, мост к раскладке и DXF."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

import numpy as np

from . import path as bzpath
from ..core.geometry import CubicSeg, EllipseSeg, LineSeg, arc_seg, bulge_seg, circle_seg, mat_rotate, mat_translate, apply_mat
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
    name: str = ""                 # пользовательское имя объекта
    group: int = 0                 # «объединённый» объект (Corel: Combine) — выбирается целиком
    bz: list = field(default_factory=list)       # kind == "path": узлы с ручками (sketch/path.py)
    tool: str = ""                 # инструмент паза: "" — обычный, "ball" — шаровая, "v90" — V-фреза с углом
    lw: float = 0.0                # толщина линии, мм (0 — по умолчанию); только вид и DXF-чертёж, на ЧПУ не влияет
    color: str = ""                # цвет линии "#rrggbb" ("" — цвет слоя)
    hidden: bool = False           # скрыт в списке объектов: не рисуется, не выбирается, не уходит в раскрой
    fill: str = ""                 # заливка замкнутого контура: "" — нет, "#rrggbb" — цвет, "mat:Название" — материал; только вид

    def title(self) -> str:
        if self.name:
            return self.name
        base = {"line": "Линия", "circle": "Окружность", "arc": "Дуга", "path": "Кривая"}.get(self.kind)
        if base is None:
            base = "Контур" if self.closed else "Полилиния"
        return f"{base} {self.id}"

    # ------------------------------------------------------------ узлы (как «Форма» в Corel)
    def nodes(self) -> list:
        if self.kind in ("line", "poly"):
            return [tuple(p) for p in self.pts]
        if self.kind == "circle":
            c = self.pts[0]
            return [tuple(c), (c[0] + self.r, c[1])]
        s = self.segments()[0]
        return [tuple(s.start()), tuple(s.end()), tuple(self.pts[0])]

    def set_node(self, i: int, pt) -> None:
        x, y = float(pt[0]), float(pt[1])
        if self.kind in ("line", "poly"):
            self.pts[i] = (x, y)
        elif self.kind == "circle":
            c = self.pts[0]
            if i == 0:
                self.pts[0] = (x, y)
            else:
                self.r = max(1e-6, math.hypot(x - c[0], y - c[1]))
        else:
            c = self.pts[0]
            if i == 2:
                self.pts[0] = (x, y)
            else:
                a = math.degrees(math.atan2(y - c[1], x - c[0])) % 360.0
                if i == 0:
                    self.a0 = a
                else:
                    self.a1 = a

    def insert_node(self, x: float, y: float) -> int:
        """Вставить узел на ближайшем сегменте. Линия становится полилинией. Возвращает индекс нового узла или -1."""
        if self.kind == "line":
            self.kind, self.closed = "poly", False
            self.bulges = [0.0, 0.0]
        if self.kind != "poly":
            return -1
        n = len(self.pts)
        bl = list(self.bulges) + [0.0] * (n - len(self.bulges))
        P = [np.asarray(p, float) for p in self.pts]
        best, bi, bpt, bt = 1e18, -1, None, 0.0
        for i in range(n if self.closed else n - 1):
            sg = bulge_seg(P[i], P[(i + 1) % n], bl[i])
            o = sg.flatten(0.05)
            a, b = o[:-1], o[1:]
            ab = b - a
            L2 = np.maximum((ab ** 2).sum(1), 1e-12)
            t = np.clip(((np.array([x, y]) - a) * ab).sum(1) / L2, 0, 1)
            proj = a + t[:, None] * ab
            d = np.hypot(proj[:, 0] - x, proj[:, 1] - y)
            k = int(d.argmin())
            if d[k] < best:
                best, bi, bpt = float(d[k]), i, proj[k]
                bt = (k + t[k]) / len(ab)                     # доля вдоль сегмента (по числу звеньев)
        if bi < 0:
            return -1
        b0 = bl[bi]
        if abs(b0) > 1e-12:
            th = 4 * math.atan(b0)
            b1, b2 = math.tan(th * bt / 4), math.tan(th * (1 - bt) / 4)
        else:
            b1 = b2 = 0.0
        self.pts.insert(bi + 1, (float(bpt[0]), float(bpt[1])))
        bl[bi] = b1
        bl.insert(bi + 1, b2)
        self.bulges = bl
        return bi + 1

    def delete_node(self, i: int) -> bool:
        if self.kind != "poly":
            return False
        if len(self.pts) <= (3 if self.closed else 2):
            return False
        bl = list(self.bulges) + [0.0] * (len(self.pts) - len(self.bulges))
        del self.pts[i]
        prev = (i - 1) % len(bl)
        del bl[i]
        bl[prev % len(bl)] = 0.0 if prev < len(bl) else 0.0
        self.bulges = bl
        return True

    def cycle_bulge(self, i: int) -> bool:
        """Сегмент, начинающийся в узле i: прямой → дуга → дуга в другую сторону → прямой."""
        if self.kind == "line":
            self.kind, self.closed, self.bulges = "poly", False, [0.0, 0.0]
        if self.kind != "poly":
            return False
        bl = list(self.bulges) + [0.0] * (len(self.pts) - len(self.bulges))
        if i >= len(self.pts) - (0 if self.closed else 1):
            return False
        bl[i] = {0: 0.4142, 1: -0.4142}.get(0 if abs(bl[i]) < 1e-9 else (1 if bl[i] > 0 else 2), 0.0)
        self.bulges = bl
        return True

    # ------------------------------------------------------------ геометрия
    def to_path(self) -> bool:
        """Превратить в кривую с узлами (геометрия сохраняется). Нужна для правки узлов и ручек."""
        if self.kind == "path":
            return False
        self.bz = bzpath.from_segments(self.segments(), self.is_closed())
        self.closed = self.is_closed()
        self.kind, self.pts, self.bulges, self.r = "path", [], [], 0.0
        return True

    def segments(self) -> list:
        if self.kind == "path":
            return bzpath.segments(self.bz, self.closed)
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
        return self.kind == "circle" or (self.kind in ("poly", "path") and self.closed)

    def bbox(self):
        o = self.outline()
        if not len(o):
            return (0, 0, 0, 0)
        return float(o[:, 0].min()), float(o[:, 1].min()), float(o[:, 0].max()), float(o[:, 1].max())

    def snap_points(self) -> list:
        """Характерные точки: концы, середины, центры, квадранты."""
        out = []
        if self.kind == "path":
            return [tuple(nd.p) for nd in self.bz]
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
        if self.kind == "path":
            bzpath.transform(e.bz, m)
            return e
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
    if op.tool:
        kind = op.sub or op.kind
        return f"{OP_NAMES.get(kind, kind)}: {op.tool}, глубина {op.depth:g}" + (f", припуск {op.allowance:g}" if op.allowance else "")
    if op.kind == "panel":
        return f"контур детали, толщина {op.thickness:g}"
    if op.kind == "drill":
        return f"сверловка Ø{op.diameter:g}, глубина {op.depth:g}"
    if op.kind == "pocket":
        return f"паз/выборка, глубина {op.depth:g}"
    return {"cut_outer": "внешний рез", "cut_inner": "внутренний рез", "engrave": "гравировка", "sheet": "лист"}.get(op.kind, "прочее")


def tool_layer_name(kind: str, depth: float, allow: float, tool: str) -> str:
    """Слой обработки, назначенной вектору фрезой: OP_CHAMFER_3_0_V-фреза 90. kind: pocket | chamfer | fillet | drill."""
    g = lambda v: f"{v:g}"
    t = "".join(ch for ch in tool if ch not in '<>/\\":;?*|,=`').strip() or "фреза"
    return f"OP_{kind.upper()}_{g(round(depth, 3))}_{g(round(allow, 3))}_{t}"


OP_COLORS = {"chamfer": "#5ade8c", "fillet": "#5ac8ff", "relief": "#ffd24a"}
OP_NAMES = {"pocket": "паз / выборка", "chamfer": "фаска", "fillet": "радиус кромки", "drill": "отверстие", "relief": "рельеф"}


LAYER_COLORS = {"panel": "#4fa3ff", "drill": "#e060e0", "pocket": "#ffb030", "cut_outer": "#4fa3ff", "cut_inner": "#60d080",
                "engrave": "#c0c0c0", "sheet": "#808080", "other": "#d0d0d0"}


def layer_color(name: str) -> str:
    op = parse_layer(name)
    if op.sub in OP_COLORS:
        return OP_COLORS[op.sub]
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

    def apply_op(self, ids, kind: str, depth: float, allow: float, tool: str) -> int:
        """Назначить выбранным замкнутым векторам обработку фрезой: вектор переносится на слой OP_… (сам вектор остаётся, его можно скрыть)."""
        name = tool_layer_name(kind, depth, allow, tool)
        sel = [e for e in self.entities if e.id in set(ids)]
        if not sel:
            return 0
        self.snapshot()
        self.ensure_layer(name)
        for e in sel:
            e.layer = name
        return len(sel)

    def region_loops(self, ids) -> list:
        """Контуры выбранных замкнутых объектов как область (внешние + дыры) для карты высот."""
        ents = [e for e in self.entities if e.id in set(ids) and e.is_closed()]
        return self._group_region(ents) if ents else []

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

    def resize(self, ids, sx: float, sy: float, cx: float, cy: float, snap: bool = True) -> int:
        """Масштаб по осям (sx, sy) вокруг точки (cx, cy). Равный масштаб — обычное преобразование; разный — окружности,
        дуги и кривые превращаются в ломаные (допуск 0.02 мм), потому что иначе форма не сохранится."""
        ids = set(ids)
        if not any(e.id in ids for e in self.entities):
            return 0
        if snap:
            self.snapshot()
        n = 0
        for i, e in enumerate(self.entities):
            if e.id not in ids:
                continue
            if abs(sx - sy) < 1e-12:
                m = mat_translate(cx, cy) @ np.diag([sx, sx, 1.0]) @ mat_translate(-cx, -cy)
                ne = e.transformed(m)
            else:
                ne = copy.deepcopy(e)
                if e.kind in ("circle", "arc", "path"):
                    # кривая Безье растягивается по осям точно: окружность → эллипс с 4 узлами, без россыпи точек
                    ne.to_path()
                    bzpath.transform(ne.bz, mat_translate(cx, cy) @ np.diag([sx, sy, 1.0]) @ mat_translate(-cx, -cy))
                    ne.id = e.id
                    self.entities[i] = ne
                    n += 1
                    continue
                ne.pts = [(cx + (p[0] - cx) * sx, cy + (p[1] - cy) * sy) for p in ne.pts]
                if ne.kind == "poly" and any(abs(b) > 1e-12 for b in ne.bulges):
                    o = e.outline(0.02)                                  # дуги внутри ломаной — тоже в точки
                    closed = e.closed
                    if closed and len(o) > 1 and np.allclose(o[0], o[-1]):
                        o = o[:-1]
                    ne.pts = [(cx + (float(q[0]) - cx) * sx, cy + (float(q[1]) - cy) * sy) for q in o]
                    ne.bulges = [0.0] * len(o)
            ne.id = e.id
            self.entities[i] = ne
            n += 1
        return n

    def add_region(self, loops, layer: str, tool: str = "", group: bool = True) -> list[int]:
        """Область (контуры; дыры — по часовой) → объекты эскиза, при нескольких контурах — одним объектом."""
        self.snapshot()
        ids = []
        for lp in loops:
            ne = loop_entity(lp, layer, tool=tool)
            self.add(ne, snap=False)
            ids.append(ne.id)
        if group and len(ids) > 1:
            g = max([e.group for e in self.entities] + [0]) + 1
            for e in self.entities:
                if e.id in ids:
                    e.group = g
        return ids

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

    # ------------------------------------------------------------ как в Corel: Объединить / Слияние / Вычитание / Пересечение
    def group_ids(self, ids) -> set:
        """Расширить выбор до целых объединённых объектов."""
        ids = set(ids)
        gs = {e.group for e in self.entities if e.id in ids and e.group}
        return ids | {e.id for e in self.entities if e.group and e.group in gs}

    def combine_objects(self, ids) -> int:
        """Объединить выбранное в один объект (группа): выбирается и двигается целиком, вложенные контуры — дыры."""
        sel = [e for e in self.entities if e.id in set(ids)]
        if len(sel) < 2:
            return 0
        self.snapshot()
        g = max([e.group for e in self.entities] + [0]) + 1
        for e in sel:
            e.group = g
        return len(sel)

    def ungroup(self, ids) -> int:
        sel = [e for e in self.entities if e.id in self.group_ids(ids)]
        if sel:
            self.snapshot()
            for e in sel:
                e.group = 0
        return len(sel)

    def _region(self, e: Entity):
        from .boolean import ccw
        o = e.outline(0.02)
        if len(o) > 1 and float(np.hypot(*(o[0] - o[-1]))) < 1e-9:
            o = o[:-1]
        return [ccw(o)] if len(o) >= 3 else []

    def _group_region(self, ents):
        """Область группы замкнутых контуров: внешние против часовой, вложенные (нечётная глубина) — дыры по часовой."""
        from .boolean import ccw, points_in_region
        loops = []
        for e in ents:
            if not e.is_closed():
                continue
            o = e.outline(0.02)
            if len(o) > 1 and float(np.hypot(*(o[0] - o[-1]))) < 1e-9:
                o = o[:-1]
            if len(o) >= 3:
                loops.append(ccw(o))
        res = []
        for i, lp in enumerate(loops):
            depth = sum(1 for j, o in enumerate(loops) if j != i and bool(points_in_region(lp[:1], [o])[0]))
            res.append(lp if depth % 2 == 0 else lp[::-1].copy())
        return res

    def boundary_at(self, x: float, y: float, layer: str = "") -> tuple[int, str, set]:
        """«Создать контур» как в CorelDRAW: по точке внутри пересечения замкнутых объектов строит новый контур этой области
        (пересечение всех, внутри которых точка, минус все, где её нет). Исходные объекты не меняются."""
        from .boolean import combine, drop_slivers, points_in_region
        regs, seen = [], set()
        for e in self.entities:
            if e.id in seen or not e.is_closed() or e.hidden:
                continue
            grp = [g for g in self.entities if g.id in self.group_ids({e.id})]
            seen |= {g.id for g in grp}
            r = self._group_region(grp)
            if r:
                regs.append((r, grp[0].layer))
        pt = np.array([[x, y]], float)
        ins = [(r, l) for r, l in regs if bool(points_in_region(pt, r)[0])]
        if not ins:
            return 0, "В этой точке нет замкнутой области. Кликните внутри пересечения замкнутых контуров.", set()
        face = ins[0][0]
        for r, _l in ins[1:]:
            face = combine("inter", face, r)
        for r, _l in regs:
            if all(r is not q for q, _ in ins) and face:
                face = combine("diff", face, r)
        face = drop_slivers(face)
        if not face:
            return 0, "Область получилась пустой.", set()
        self.snapshot()
        ids = set(self._place_region(face, layer or ins[0][1]))
        return len(ids), "Контур области создан (исходные объекты остались).", ids

    def boolean_pair(self, op: str, first_ids, second_ids):
        """Первый («инструмент») остаётся на месте, второй заменяется результатом:
        diff — из второго вычесть первый; union — второй становится суммой; inter — общей частью.
        Возвращает (сколько контуров, сообщение, id новых объектов)."""
        from .boolean import combine
        fe = [e for e in (self.get(i) for i in first_ids) if e is not None]
        se = [e for e in (self.get(i) for i in second_ids) if e is not None]
        A, B = self._group_region(fe), self._group_region(se)
        if not A or not B:
            return 0, "Нужны два замкнутых контура (разомкнутые — «Склеить концы»).", set()
        from .boolean import drop_slivers, snap_to
        B = snap_to(B, A)                                            # почти совпадающие края «прилипают» — без остатков
        if op == "union":
            from .boolean import union_hollow
            acc = union_hollow(B, A)
        else:
            acc = combine(op, B, A)
        acc = drop_slivers(acc)
        if not acc:
            return 0, {"diff": "Результат пуст: второй объект целиком внутри первого — вырезать нечего.",
                       "inter": "Объекты не пересекаются."}.get(op, "Результат пуст."), set()
        self.snapshot()
        layer = se[0].layer
        kill = {e.id for e in se}
        self.entities = [e for e in self.entities if e.id not in kill]
        ids = set(self._place_region(acc, layer))
        return len(ids), f"Готово: объектов {len(ids)}" + (" (контур с дырами — один объект)." if len(ids) > 1 else "."), ids

    def boolean(self, op: str, ids_ordered, keep_sources: bool = False) -> tuple[int, str]:
        """op: union | diff | inter. ids_ordered — в порядке выбора: при вычитании из первого вычитаются остальные.
        Возвращает (сколько контуров создано, сообщение)."""
        from .boolean import combine
        ents = [self.get(i) for i in ids_ordered]
        ents = [e for e in ents if e is not None]
        shut = [e for e in ents if e.is_closed()]
        if len(shut) < 2:
            return 0, "Нужно минимум два замкнутых контура (разомкнутые — «Склеить концы»)."
        regs = [self._region(e) for e in shut]
        acc = regs[0]
        from .boolean import drop_slivers, snap_to
        for r in regs[1:]:
            r = snap_to(r, acc)
            if op == "union":
                from .boolean import union_hollow
                acc = union_hollow(acc, r)
            else:
                acc = combine(op, acc, r)
            acc = drop_slivers(acc)
            if not acc and op != "inter":
                break
        if not acc:                                                    # ничего не получилось — исходные контуры НЕ трогаем
            if op == "inter":
                return 0, "Результат пуст: контуры не пересекаются."
            return 0, ("Результат пуст: первый контур целиком внутри вычитаемых. Порядок выбора важен — сначала тот, "
                       "из которого вычитаем (Shift+клик).") if op == "diff" else "Результат пуст."
        self.snapshot()
        layer = shut[0].layer
        if not keep_sources:
            kill = {e.id for e in shut}
            self.entities = [e for e in self.entities if e.id not in kill]
        made = len(self._place_region(acc, layer))
        return made, f"Создано контуров: {made}" + (" (один объект с дырами)." if made > 1 else ".")

    def _place_region(self, acc, layer: str, tool: str = "") -> list:
        """Область (внешние против часовой, дыры по часовой) → объекты. Каждая связная часть с дырами — один объект
        (группа), отдельные острова — отдельные объекты."""
        from .boolean import points_in_region
        outers = [lp for lp in acc if _signed(lp) > 0]
        holes = [lp for lp in acc if _signed(lp) <= 0]
        comp = [[o] for o in outers]
        for h in holes:
            best, ba = None, None
            for k, o in enumerate(outers):
                if bool(points_in_region(h[:1], [o])[0]):
                    a = abs(_signed(o))
                    if ba is None or a < ba:
                        best, ba = k, a
            if best is None:
                comp.append([h[::-1].copy()])                    # потерянная дыра — самостоятельный контур
            else:
                comp[best].append(h)
        ids = []
        g = max([e.group for e in self.entities] + [0])
        for loops in comp:
            grp = 0
            if len(loops) > 1:
                g += 1
                grp = g
            for lp in loops:
                ne = loop_entity(lp, layer, tool=tool)
                ne.id = self._next
                ne.group = grp
                self._next += 1
                self.entities.append(ne)
                ids.append(ne.id)
        return ids

    def weld(self, ids) -> tuple[int, str, set]:
        """Слияние (Weld в Corel): выбранные объекты сливаются по пересечению в один контур. У каждого объекта (в том числе
        «деталь с дырами») свои дыры сохраняются; пропадают только контуры, перекрытые другим объектом. Отдельная фигура
        внутри другой просто растворяется в ней. Исходные объекты заменяются результатом."""
        from .boolean import combine
        ents = [e for e in (self.get(i) for i in self.group_ids(set(ids))) if e is not None and e.is_closed()]
        if not ents:
            return 0, "Выберите замкнутые контуры.", set()
        objs: dict = {}
        for e in ents:
            objs.setdefault(e.group if e.group else ("s", e.id), []).append(e)
        acc = None
        for lst in objs.values():
            r = self._group_region(lst)
            if not r:
                continue
            acc = r if acc is None else combine("union", acc, r)
        if not acc:
            return 0, "Результат пуст.", set()
        self.snapshot()
        layer = ents[0].layer
        kill = {e.id for e in ents}
        self.entities = [e for e in self.entities if e.id not in kill]
        new = set(self._place_region(acc, layer))
        return len(new), f"Слияние: контуров {len(new)}.", new

    # ------------------------------------------------------------ толщина материала и «глухое/сквозное»
    def blind_report(self, old_t: float, new_t: float) -> list[str]:
        """Что изменится при смене толщины: сверловка/выборки, ставшие сквозными или глухими, и слои контура FK/IK/S."""
        out = []
        for name, n in self.used_layers().items():
            op = parse_layer(name)
            if op.kind in ("drill", "pocket"):
                d = op.depth
                was = d >= old_t - 1e-6
                now = d >= new_t - 1e-6
                if now and not was:
                    out.append(f"{name} ({n} шт): была глухая, при толщине {new_t:g} станет СКВОЗНОЙ")
                elif was and not now:
                    out.append(f"{name} ({n} шт): была сквозная, при толщине {new_t:g} станет ГЛУХОЙ (останется {new_t - d:g} мм)")
            elif op.kind == "panel" and abs(op.thickness - new_t) > 1e-6:
                out.append(f"{name} ({n} шт): слой контура для толщины {op.thickness:g}, материал — {new_t:g}")
        return out

    def retarget_thickness(self, new_t: float) -> int:
        """Переименовать слои контура FK_/IK_/S_<t> под новую толщину."""
        import re
        n = 0
        self.snapshot()
        for e in self.entities:
            m = re.fullmatch(r"(FK|IK|S)_([0-9.,]+)", e.layer)
            if m and abs(float(m.group(2).replace(",", ".")) - new_t) > 1e-6:
                nm = f"{m.group(1)}_{new_t:g}"
                self.ensure_layer(nm)
                e.layer = nm
                n += 1
        if self.current_layer.startswith(("FK_", "IK_", "S_")):
            self.current_layer = re.sub(r"_[0-9.,]+$", f"_{new_t:g}", self.current_layer)
            self.ensure_layer(self.current_layer)
        return n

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

    # ------------------------------------------------------------ порядок, замыкание
    def set_hidden(self, ids, hidden: bool) -> int:
        ids = set(ids)
        n = [e for e in self.entities if e.id in ids and e.hidden != hidden]
        if n:
            self.snapshot()
            for e in n:
                e.hidden = hidden
        return len(n)

    def move_to_layer(self, ids, layer: str) -> int:
        ids = set(ids)
        n = [e for e in self.entities if e.id in ids and e.layer != layer]
        if n and layer in self.layers:
            self.snapshot()
            for e in n:
                e.layer = layer
        return len(n)

    def reorder(self, ids, mode: str) -> int:
        """Порядок отрисовки (сверху — последние): front / back — в край, forward / backward — на один шаг."""
        ids = set(ids)
        sel = [e for e in self.entities if e.id in ids]
        if not sel or len(sel) == len(self.entities):
            return 0
        self.snapshot()
        rest = [e for e in self.entities if e.id not in ids]
        if mode == "front":
            self.entities = rest + sel
        elif mode == "back":
            self.entities = sel + rest
        else:
            lst = list(self.entities)
            rng = range(len(lst) - 2, -1, -1) if mode == "forward" else range(1, len(lst))
            for i in rng:
                a, b = (i, i + 1) if mode == "forward" else (i, i - 1)
                if lst[a].id in ids and lst[b].id not in ids:
                    lst[a], lst[b] = lst[b], lst[a]
            self.entities = lst
        return len(sel)

    def close_selected(self, ids, tol: float = 0.5):
        """Замкнуть выбранные векторы: цепочки отрезков/дуг/полилиний с близкими концами склеиваются в один контур,
        оставшиеся разомкнутые кривые замыкаются прямым сегментом. -> (склеено цепочек, замкнуто, не удалось, id результата)."""
        ids = set(ids)
        sel = [e for e in self.entities if e.id in ids]
        cand = [e for e in sel if not e.is_closed() and e.kind in ("line", "poly", "arc", "path")]
        if not cand:
            return 0, 0, 0, set()
        self.snapshot()
        joined = closed = bad = 0
        out_ids = {e.id for e in sel if e.is_closed()}
        keep = list(self.entities)
        flat = [e for e in cand if e.kind != "path"]
        res: list[Entity] = [e for e in cand if e.kind == "path"]
        for ch in _chains(flat, tol):
            if len(ch) >= 2:
                pts, bulges, ok = _chain_to_poly(ch, tol)
                if pts is not None:
                    gone = {e.id for e in ch}
                    keep = [e for e in keep if e.id not in gone]
                    ne = Entity("poly", ch[0].layer, pts, bulges, ok, id=self._next, lw=ch[0].lw, color=ch[0].color)
                    self._next += 1
                    keep.append(ne)
                    joined += 1
                    res.append(ne)
                    continue
            res += ch
        for e in res:
            if e.is_closed():
                out_ids.add(e.id)
                continue
            if e.kind == "line":
                bad += 1
                out_ids.add(e.id)
                continue
            if e.kind == "arc":
                e.to_path()
            if e.kind == "path":
                if len(e.bz) < 2:
                    bad += 1
                    continue
                a, b = np.array(e.bz[0].p), np.array(e.bz[-1].p)
                if len(e.bz) > 2 and float(np.hypot(*(a - b))) < 1e-6:
                    e.bz[0].a = e.bz[-1].a
                    e.bz.pop()
                e.closed = True
            else:
                bl = list(e.bulges) + [0.0] * (len(e.pts) - len(e.bulges))
                if len(e.pts) > 2 and float(np.hypot(e.pts[0][0] - e.pts[-1][0], e.pts[0][1] - e.pts[-1][1])) < 1e-6:
                    e.pts, bl = e.pts[:-1], bl[:-1]
                e.bulges, e.closed = bl, True
            closed += 1
            out_ids.add(e.id)
        self.entities = keep
        return joined, closed, bad, out_ids

    def join_open(self, tol: float = 0.05, ids=None) -> int:
        """Склеить цепочки отрезков/дуг/полилиний с совпадающими концами (по слою) в полилинии (замкнутые, если концы сошлись).
        ids — только среди этих объектов. Прямые «кривые» без ручек считаются полилиниями. Новые id — в self.joined_ids."""
        self.joined_ids = set()
        for e in self.entities:
            if e.kind == "path" and not e.closed and (ids is None or e.id in ids) and e.bz and all(nd.a is None and nd.b is None for nd in e.bz):
                e.kind, e.pts, e.bulges = "poly", [tuple(nd.p) for nd in e.bz], [0.0] * len(e.bz)
        chains = _chains([e for e in self.entities if e.kind in ("line", "poly", "arc") and not e.is_closed()
                          and (ids is None or e.id in ids)], tol)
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
            self.joined_ids.add(ne.id)
            made += 1
        self.entities = keep
        return made

    # ------------------------------------------------------------ вывод
    def paths(self, visible_only: bool = True) -> list[Path]:
        out = []
        for i, e in enumerate(self.entities):
            if visible_only and (e.hidden or not self.layers.get(e.layer, Layer(e.layer)).visible):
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
            segs = bzpath.cubic_pieces(p.segments)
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
            if any(isinstance(s, CubicSeg) for s in segs):
                ne = Entity("path", p.layer, [], [], p.closed)
                ne.bz = bzpath.from_segments(segs, p.closed)
                sk.add(ne, snap=False)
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


def _signed(lp) -> float:
    a = np.asarray(lp, float)
    x, y = a[:, 0], a[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def loop_entity(lp, layer: str, **kw) -> "Entity":
    """Замкнутый контур из точек → объект. Если в контуре есть гладкие участки — настоящая кривая Безье (как в Corel),
    иначе обычный многоугольник."""
    from .fitcurve import fit_polygon
    pts = [tuple(map(float, p)) for p in lp]
    nodes = fit_polygon(pts, True)
    if nodes:
        e = Entity("path", layer, [], [], True, **kw)
        e.bz = nodes
        return e
    return Entity("poly", layer, pts, [0.0] * len(pts), True, **kw)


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
