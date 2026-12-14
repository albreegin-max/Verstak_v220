"""Модель данных: контуры, детали, группы, параметры и результат импорта."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .geometry import Segment, poly_area, poly_perimeter, union_bbox


@dataclass(eq=False)
class Path:
    """Последовательность стыкующихся сегментов (замкнутая или нет)."""

    segments: list[Segment]
    closed: bool = False
    layer: str = "0"
    order: int = 0  # порядок появления в файле

    def start(self) -> np.ndarray:
        return self.segments[0].start()

    def end(self) -> np.ndarray:
        return self.segments[-1].end()

    def reversed(self) -> "Path":
        return Path([s.reversed() for s in reversed(self.segments)], self.closed, self.layer, self.order)

    def transformed(self, m: np.ndarray) -> "Path":
        return Path([s.transformed(m) for s in self.segments], self.closed, self.layer, self.order)


class Loop:
    """Замкнутый контур: точные сегменты + полигон-аппроксимация."""

    def __init__(self, segments: list[Segment], layer: str = "0", tol: float = 0.02, order: int = 0):
        self.segments = segments
        self.layer = layer
        self.order = order
        self.tol = tol
        self.polygon = np.vstack([s.flatten(tol)[:-1] for s in segments])
        self.signed_area = poly_area(self.polygon)
        self.area = abs(self.signed_area)
        self.perimeter = poly_perimeter(self.polygon)
        self.bbox = union_bbox(s.bbox() for s in segments)


class Part:
    """Деталь: внешний контур и внутренние контуры (отверстия, вырезы)."""

    def __init__(self, pid: int, outer: Loop, holes: list[Loop], extras: list | None = None):
        self.id = pid
        self.outer = outer
        self.holes = holes
        self.layer = outer.layer
        # гравировка и линии внутри детали: [(сегменты, замкнут)] — не вырезаются, едут вместе с деталью
        self.extras = extras or []
        # сверловка и пазы неполной глубины (слои БАЗИС Z_<диаметр>_<глубина>): [(сегменты, замкнут, имя слоя)] —
        # не вырезаются, едут вместе с деталью и выгружаются в DXF/SVG на своих слоях
        self.drills: list = []

    @property
    def bbox(self):
        return self.outer.bbox

    @property
    def width(self) -> float:
        return self.outer.bbox[2] - self.outer.bbox[0]

    @property
    def height(self) -> float:
        return self.outer.bbox[3] - self.outer.bbox[1]

    @property
    def gross_area(self) -> float:
        return self.outer.area

    @property
    def area(self) -> float:
        """Чистая площадь детали (без отверстий)."""
        return self.outer.area - sum(h.area for h in self.holes)

    @property
    def perimeter(self) -> float:
        return self.outer.perimeter

    def signature(self) -> tuple:
        """Ключ для объединения одинаковых деталей (одинаковая форма и ориентация)."""
        return (
            round(self.outer.area, 1),
            round(self.outer.perimeter, 0),
            round(self.width, 1),
            round(self.height, 1),
            tuple(sorted(round(h.area, 1) for h in self.holes)),
            len(self.extras),
            self._drill_sig(),
            round(sum(b[2] - b[0] + b[3] - b[1] for b in (self._ebox(e) for e, _c in self.extras)), 0),
        )

    def _drill_sig(self) -> tuple:
        if not self.drills:
            return ()
        x0, y0 = self.outer.bbox[0], self.outer.bbox[1]
        out = []
        for segs, _c, layer in self.drills:
            b = union_bbox(s.bbox() for s in segs)
            out.append((layer, round((b[0] + b[2]) / 2 - x0), round((b[1] + b[3]) / 2 - y0)))
        return tuple(sorted(out))

    @staticmethod
    def _ebox(segs):
        return union_bbox(s.bbox() for s in segs)


def layer_thickness(layer: str) -> float:
    """Толщина из имени слоя БАЗИС-Мебельщик: FK_16 / IK_16 / S_16 → 16 мм; нет суффикса-числа — 0."""
    import re
    m = re.search(r"[_\-\s](\d+(?:[.,]\d+)?)$", layer or "")
    return float(m.group(1).replace(",", ".")) if m else 0.0


def blind_layers(layers) -> set:
    """Слои БАЗИС с глухим сверлением: Z_<диаметр>_<глубина>, где глубина меньше толщины детали (из слоёв FK_/IK_/S_<толщина>).
    Слои пазов NZ_<глубина> и выборок VO_<глубина> — всегда неполная обработка (паз). Сквозные отверстия (Z_10_16 при толщине 16) остаются: они меняют форму детали. Толщина не найдена — ничего не исключается."""
    import re
    names = list(layers)
    ts = [layer_thickness(n) for n in names if re.match(r"(?i)^(FK|IK|S)[_\-\s]\d", n)]
    t = max([x for x in ts if x > 0], default=0.0)
    out = {n for n in names if re.match(r"(?i)^(?:NZ|VO)[_\-\s]\d+(?:[.,]\d+)?$", n)}     # пазы и выборки: NZ_/VO_<глубина>
    if t <= 0:
        return out
    for n in names:
        m = re.match(r"(?i)^Z[_\-\s](\d+(?:[.,]\d+)?)[_\-\s](\d+(?:[.,]\d+)?)$", n)
        if m and float(m.group(2).replace(",", ".")) < t - 0.01:
            out.add(n)
    return out


class PartGroup:
    """Позиция списка деталей: одинаковые детали с количеством."""

    def __init__(self, name: str, parts: list[Part]):
        self.name = name
        self.parts = parts
        self.qty = len(parts)
        self.enabled = True
        self.rotation = 2      # 0 — запрещено, 1 — 0°/180°, 2 — через 90°, 3 — свободно (шаг 30°)
        self.grain = True      # у детали есть направление текстуры
        self.source = ""       # имя файла-источника
        self.number = 0        # номер детали (из названия или автоматически)
        self.material = ""     # название материала (из списка материалов)
        self.block = ""        # имя блока-комплекта (пусто — отдельная деталь)
        self.auto = False      # количество подбирается автоматически (заполнить свободное место листа)
        self.edges = (False, False, False, False)   # кромка: верх, низ, лево, право (по рамке детали в исходном чертеже)

    @property
    def thickness(self) -> float:
        return layer_thickness(getattr(self.sample.outer, "layer", ""))

    @property
    def sample(self) -> Part:
        return self.parts[0]

    @property
    def width(self) -> float:
        return self.sample.width

    @property
    def height(self) -> float:
        return self.sample.height

    @property
    def area(self) -> float:
        return self.sample.area


@dataclass
class RawDrawing:
    """Результат чтения файла: контуры в миллиметрах, Y вверх, ещё без вложенности."""

    path: str
    paths: list[Path]
    unit_note: str = ""
    skipped: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def layers(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for p in self.paths:
            out[p.layer] = out.get(p.layer, 0) + 1
        return out


@dataclass
class ImportOptions:
    flatten_tol: float = 0.02      # погрешность аппроксимации кривых, мм
    join_tol: float = 0.05         # допуск стыковки концов отрезков, мм
    layers: set | None = None      # None — все слои
    drop_container: bool = False   # игнорировать внешнюю рамку, содержащую детали
    min_area: float = 0.01         # контуры меньшей площади отбрасываются, мм²
    engrave: bool = True           # вырезы с «островками» внутри и открытые линии внутри детали — гравировка


@dataclass
class ImportResult:
    path: str
    parts: list[Part]
    groups: list[PartGroup]
    warnings: list[str]
    info: dict
