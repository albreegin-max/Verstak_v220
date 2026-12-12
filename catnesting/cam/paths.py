"""Модель траекторий: контур детали + фреза + параметры → траектория → программа ЧПУ.

Ручной режим: пользователь выбирает контуры (Loop) и фрезу, программа создаёт CamPath с разумными значениями,
которые затем правятся. Одна траектория = один замкнутый контур, один инструмент.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..export.writers import sheet_loops
from .post import Post, ToolInfo
from .toolpath import CamSettings, _area, _closest_rotate, contour_moves, loop_points, offset_loop
from .tools import Tool

PLUNGE_SYMBOL = {"direct": "↓", "ramp": "⟋", "helix": "◎"}
PLUNGE_NAME = {"direct": "прямое", "ramp": "зигзаг", "helix": "спираль"}
SIDES = {"auto": "Авто (снаружи детали / внутри отверстия)", "out": "Снаружи контура", "in": "Внутри контура", "on": "По линии (ось фрезы на контуре)"}


@dataclass
class Loop:
    id: int
    sheet: int
    kind: str                 # outer | inner
    pts: np.ndarray           # (N, 2) замкнутый контур в координатах листа
    name: str = ""

    @property
    def area(self) -> float:
        return abs(_area(self.pts))

    @property
    def bbox(self):
        return (float(self.pts[:, 0].min()), float(self.pts[:, 1].min()), float(self.pts[:, 0].max()), float(self.pts[:, 1].max()))


def extract_loops(sheet, sheet_index: int, flat_tol: float = 0.02) -> list[Loop]:
    """Все контуры деталей листа: внешние и отверстия. Имена — по детали (как в раскладке)."""
    out: list[Loop] = []
    items = sheet_loops(sheet)
    names = []
    for k, p in enumerate(sheet.placed):
        nm = getattr(getattr(p, "group", None), "name", "") or f"Деталь {k + 1}"
        names.append(nm)
        names += [nm] * len(p.part.holes)
    # sheet_loops отдаёт для каждой детали сначала внешний контур, затем отверстия — имена идут в том же порядке
    for i, (layer, segs) in enumerate(items):
        pts = loop_points(segs, flat_tol)
        if len(pts) < 3:
            continue
        out.append(Loop(len(out), sheet_index, "outer" if layer == "CUT_OUTER" else "inner", pts, names[i] if i < len(names) else ""))
    return out


def sheet_signature(sheet) -> str:
    """Короткий отпечаток раскладки листа: если раскладку пересчитали, траектории устарели."""
    parts = [f"{len(sheet.placed)}"]
    for p in sheet.placed[:50]:
        m = p.matrix
        parts.append(f"{m[0][2]:.1f},{m[1][2]:.1f},{m[0][0]:.2f}")
    return "|".join(parts)


@dataclass
class CamPath:
    loop: Loop
    tool: Tool
    name: str = ""
    op: str = "cut"                  # cut — рез; (drill, pocket — следующие этапы)
    thickness: float = 16.0
    side: str = "auto"
    climb: bool = False
    start: int = 0                   # индекс вершины контура детали, с которой начинается врезание
    plunge: str = "ramp"
    last_pass: float = 1.0
    feed: float = 0.0                # мм/мин; 0 — как у фрезы
    plunge_feed: float = 0.0
    depth_extra: float = -1.0        # доп. глубина; -1 — как у фрезы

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
    def depth(self) -> float:
        return self.thickness + self.extra

    @property
    def real_side(self) -> str:
        if self.side != "auto":
            return self.side
        return "out" if self.loop.kind == "outer" else "in"

    def cam_settings(self, arcs: bool = True, home_z: float = 50.0, clearance: float = 5.0) -> CamSettings:
        t = self.tool
        return CamSettings(tool_diameter=t.diameter, tool_number=t.number, tool_desc=t.name, rpm=t.rpm,
                           feed=self.feed or t.feed, plunge_feed=self.plunge_feed or t.plunge_feed,
                           thickness=self.thickness, overcut=self.extra, max_step=t.step_z, last_pass=self.last_pass,
                           clearance=clearance, home_z=home_z, arcs=arcs, climb=self.climb,
                           ramp=self.plunge in ("ramp", "helix"), ramp_angle=t.ramp_angle)

    def contour(self, transform=None):
        """Траектория оси фрезы (замкнутая ломаная) или None, если фреза не помещается. transform(x, y) -> (x, y) — в координаты станка."""
        pts = self.loop.pts
        r = self.tool.diameter / 2.0
        s = self.real_side
        q = pts if s == "on" else offset_loop(pts, r if s == "out" else -r)
        if q is None:
            return None
        start_pt = pts[self.start % len(pts)]
        if transform is not None:
            q = np.array([transform(float(x), float(y)) for x, y in q], float)
            start_pt = np.array(transform(float(start_pt[0]), float(start_pt[1])), float)
        want_ccw = (s in ("out", "on")) == self.climb
        if (_area(q) > 0) != want_ccw:
            q = q[::-1]
        return _closest_rotate(q, start_pt)

    def start_point(self):
        return self.loop.pts[self.start % len(self.loop.pts)]


def default_path(loop: Loop, tool: Tool, thickness: float, climb: bool = False, last_pass: float = 1.0) -> CamPath:
    return CamPath(loop=loop, tool=tool, thickness=thickness, climb=climb, plunge=tool.plunge, last_pass=last_pass)


def path_warnings(p: CamPath) -> list[str]:
    from .tools import tool_warnings
    w = tool_warnings(p.tool, p.tool.diameter, p.thickness)
    if p.plunge == "helix":
        w.append("Врезание по спирали пока выполняется как наклон зигзагом.")
    if p.contour() is None:
        w.append(f"«{p.name}»: фреза Ø{p.tool.diameter:g} не помещается в контур — траектория не построена.")
    return w


def nearest_vertex(loop: Loop, x: float, y: float) -> int:
    d = np.hypot(loop.pts[:, 0] - x, loop.pts[:, 1] - y)
    return int(np.argmin(d))


def paths_program(paths: list[CamPath], post: Post, name: str, sheet_w: float, sheet_h: float, machine=None,
                  home_z: float = 50.0, clearance: float = 5.0):
    """Программа по списку траекторий в заданном порядке. Смена инструмента — при смене фрезы. -> (текст, предупреждения)."""
    warns: list[str] = []
    groups: list[tuple[ToolInfo, list]] = []
    tf = (lambda x, y: machine.to_machine_xy(x, y, sheet_w, sheet_h)) if machine is not None else None
    last_key = None
    for p in paths:
        q = p.contour(tf)
        if q is None:
            warns.append(f"«{p.name}»: пропущена — фреза не помещается в контур")
            continue
        cs = p.cam_settings(arcs=post.has_arcs, home_z=home_z, clearance=clearance)
        key = (p.tool.number, p.tool.name, p.tool.diameter)
        if key != last_key:
            groups.append((ToolInfo(number=cs.tool_number, desc=f"{p.tool.name} D{p.tool.diameter:g}", rpm=cs.rpm, home_z=home_z), []))
            last_key = key
        groups[-1][1].extend(contour_moves([(q, True)], cs))
        warns += [f"«{p.name}»: {w}" for w in path_warnings(p)[:0]]
    if not groups:
        return "", warns + ["Нет траекторий для записи"]
    th = max((p.thickness for p in paths), default=16.0)
    return post.generate(groups, name, (sheet_w, sheet_h, th)), warns
