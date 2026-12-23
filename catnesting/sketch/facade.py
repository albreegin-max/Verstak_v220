"""Фасады: «рецепт» (отступы, окно, фрезеровки), который строит векторы для детали любого размера. Без Qt.

Результат — обычные объекты эскиза: контур детали, сквозные вырезы (CUT_INNER) и обработки фрезой из библиотеки (слои OP_…,
для обратной стороны B_OP_…). Дальше они идут в раскрой и ЧПУ как любые другие векторы."""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, fields

from .model import Entity, slot_entity, tool_layer_name

KINDS = {"panel": "Глухой: рамка и филёнка", "glass": "Рамка под стекло", "louvers": "Жалюзи (сквозные прорези)", "strips": "Полоски (канавки)"}
EDGES = {"none": "без профиля", "chamfer": "фаска (V-фреза)", "fillet": "радиус (галтельная)"}


@dataclass
class FacadeRecipe:
    name: str = "Фасад"
    kind: str = "panel"
    frame: float = 70.0            # ширина рамки по периметру, мм
    corner_r: float = 0.0          # скругление наружных углов
    inner_r: float = 0.0           # скругление углов окна
    rise: float = 0.0              # стрела арки сверху (0 — прямой верх)
    # филёнка / профиль кромки окна
    panel_depth: float = 6.0       # глубина выборки филёнки
    panel_tool: str = ""           # фреза выборки (имя из библиотеки); пусто — слой NZ_ по глубине
    edge: str = "chamfer"          # none | chamfer | fillet — профиль по контуру окна
    edge_size: float = 3.0         # размер фаски по поверхности
    edge_tool: str = ""
    # стекло
    rebate: float = 8.0            # ширина четверти под стекло (от окна наружу, с обратной стороны)
    rebate_depth: float = 8.0
    rebate_tool: str = ""
    # жалюзи / полоски
    pitch: float = 24.0            # шаг
    slat: float = 8.0              # ширина прорези / канавки
    margin: float = 15.0           # отступ первой/последней от края окна
    vertical: bool = False         # вдоль высоты (иначе поперёк)
    strip_depth: float = 3.0
    strip_tool: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "FacadeRecipe":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


@dataclass
class Shape:
    """Окно/контур: прямоугольник с радиусом углов внизу и, возможно, аркой сверху. y1 — верх (вершина арки)."""
    x0: float
    y0: float
    x1: float
    y1: float
    r: float = 0.0
    rise: float = 0.0

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    def inset(self, d: float) -> "Shape":
        """Равноудалённый внутрь (d<0 — наружу) контур; арка остаётся концентрической."""
        w2 = self.w - 2 * d
        rise = 0.0
        if self.rise > 1e-6 and w2 > 1e-6:
            c, s = self.w, self.rise
            R = (c * c / 4 + s * s) / (2 * s)
            R2 = R - d
            if R2 > w2 / 2:
                rise = R2 - math.sqrt(R2 * R2 - w2 * w2 / 4)
            else:
                rise = w2 / 2
        return Shape(self.x0 + d, self.y0 + d, self.x1 - d, self.y1 - d, max(self.r - d, 0.0), rise)

    def valid(self) -> bool:
        return self.w > 0.5 and self.h > 0.5 and self.h > self.rise

    def entity(self, layer: str) -> Entity:
        x0, y0, x1, y1 = self.x0, self.y0, self.x1, self.y1
        r = min(self.r, self.w / 2, (self.h - self.rise) / 2) if self.r > 1e-6 else 0.0
        k = math.tan(math.pi / 8)                       # bulge четверти окружности
        ys = y1 - self.rise                              # линия пяты арки / верх боковых сторон
        ab = 2 * self.rise / self.w if self.rise > 1e-6 else 0.0
        if r > 0 and self.rise > 1e-6:
            seq = [(x0 + r, y0, 0), (x1 - r, y0, k), (x1, y0 + r, 0), (x1, ys, ab), (x0, ys, 0), (x0, y0 + r, k)]
        elif r > 0:
            seq = [(x0 + r, y0, 0), (x1 - r, y0, k), (x1, y0 + r, 0), (x1, ys - r, k), (x1 - r, ys, 0),
                   (x0 + r, ys, k), (x0, ys - r, 0), (x0, y0 + r, k)]
        elif self.rise > 1e-6:
            seq = [(x0, y0, 0), (x1, y0, 0), (x1, ys, ab), (x0, ys, 0)]
        else:
            seq = [(x0, y0, 0), (x1, y0, 0), (x1, ys, 0), (x0, ys, 0)]
        pts = [(a, b_) for a, b_, _ in seq]
        bl = [c for _, _, c in seq]
        e = Entity("poly", layer, pts, bl, True)
        return e


def _g(v: float) -> str:
    return f"{v:g}"


def edge_depth(tool, edge: str, size: float) -> float:
    """Глубина реза для профиля кромки: фаска — по углу V-фрезы, радиус — радиус галтели."""
    if tool is None:
        return max(size, 0.1)
    if edge == "chamfer":
        tn = math.tan(math.radians(min(max(getattr(tool, "angle", 90.0), 1.0), 179.0)) / 2.0)
        return max(0.1, (size - getattr(tool, "tip_w", 0.0) / 2.0) / tn)
    return max(0.1, getattr(tool, "arc_r", size))


def _pocket_layer(tool: str, depth: float, back: bool = False) -> str:
    n = tool_layer_name("pocket", depth, 0.0, tool) if tool else f"NZ_{_g(depth)}"
    return ("B_" + n) if back else n


def build(rc: FacadeRecipe, W: float, H: float, thickness: float = 16.0, x: float = 0.0, y: float = 0.0,
          tools: dict | None = None, outer: bool = True) -> list[Entity]:
    """Векторы фасада W×H с левым нижним углом (x, y). tools — {имя: Tool} для расчёта глубины профиля."""
    tools = tools or {}
    out: list[Entity] = []
    body = Shape(x, y, x + W, y + H, rc.corner_r, rc.rise)
    if outer:
        out.append(body.entity(f"FK_{_g(thickness)}"))
    win = body.inset(max(rc.frame, 0.0))
    if not win.valid():
        return out
    win.r = max(win.r, rc.inner_r) if rc.inner_r > 0 else win.r
    k = rc.kind
    if k in ("panel", "glass") and rc.edge != "none":
        et = tools.get(rc.edge_tool)
        d = edge_depth(et, rc.edge, rc.edge_size)
        out.append(win.entity(tool_layer_name(rc.edge, d, 0.0, rc.edge_tool or ("V-фреза" if rc.edge == "chamfer" else "Галтельная"))))
    if k == "panel":
        out.append(win.entity(_pocket_layer(rc.panel_tool, rc.panel_depth)))
    elif k == "glass":
        out.append(win.entity("CUT_INNER"))
        reb = win.inset(-max(rc.rebate, 0.0))
        out.append(reb.entity(_pocket_layer(rc.rebate_tool, rc.rebate_depth, back=True)))
    elif k in ("louvers", "strips"):
        layer = "CUT_INNER" if k == "louvers" else _pocket_layer(rc.strip_tool, rc.strip_depth)
        slat = max(rc.slat, 0.5)
        pitch = max(rc.pitch, slat + 0.5)
        if rc.vertical:
            lo, hi, a0, a1 = win.x0 + rc.margin, win.x1 - rc.margin, win.y0 + rc.margin, win.y1 - rc.margin - win.rise
        else:
            lo, hi, a0, a1 = win.y0 + rc.margin, win.y1 - rc.margin - win.rise, win.x0 + rc.margin, win.x1 - rc.margin
        n = int((hi - lo - slat) // pitch) + 1 if hi - lo >= slat else 0
        if n > 0 and a1 - a0 > slat:
            span = (n - 1) * pitch + slat                  # прорези распределены симметрично
            start = lo + (hi - lo - span) / 2 + slat / 2
            for i in range(n):
                c = start + i * pitch
                p0, p1 = ((c, a0 + slat / 2), (c, a1 - slat / 2)) if rc.vertical else ((a0 + slat / 2, c), (a1 - slat / 2, c))
                out.append(slot_entity(p0, p1, slat, layer))
    return out


# ---------------------------------------------------------------- пресеты
def presets_path() -> str:
    return os.path.join(os.path.expanduser("~"), "Documents", "CatNesting", "facades.json")


def load_presets(path: str | None = None) -> list[FacadeRecipe]:
    try:
        with open(path or presets_path(), encoding="utf-8") as f:
            return [FacadeRecipe.from_dict(d) for d in json.load(f)]
    except (OSError, ValueError, TypeError):
        return default_presets()


def save_presets(items: list[FacadeRecipe], path: str | None = None):
    path = path or presets_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump([r.to_dict() for r in items], f, ensure_ascii=False, indent=2)


def default_presets() -> list[FacadeRecipe]:
    return [FacadeRecipe("Рамка и филёнка"),
            FacadeRecipe("Рамка под стекло", kind="glass", frame=60),
            FacadeRecipe("Жалюзи", kind="louvers", frame=50, edge="none"),
            FacadeRecipe("Полоски", kind="strips", frame=40, edge="none", pitch=30, slat=6)]
