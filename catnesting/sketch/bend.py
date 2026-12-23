"""Гнутая деталь: плоская заготовка с поперечными канавками с одной стороны (kerf-bending) под изгиб радиусом R на угол θ. Без Qt.

Модель: канавка шириной w (диаметр прямой фрезы) и глубиной d = t − остаток. При изгибе стенки канавки смыкаются, каждая канавка
гнёт на φ = 2·atan(w / 2d). Нужное число канавок N = ⌈θ / φ⌉, шаг — по нейтральному слою (середина остатка): R_h = R + d + остаток/2.
R — внутренний радиус, на стороне канавок. Длина изогнутой зоны в развёртке L = R_h·θ."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields

from .model import Entity, rect_entity, tool_layer_name


@dataclass
class BendRecipe:
    name: str = "Гнутая деталь"
    width: float = 300.0        # размер вдоль оси изгиба, мм
    thickness: float = 16.0
    radius: float = 150.0       # внутренний радиус изгиба (со стороны канавок)
    angle: float = 90.0         # угол изгиба, °
    residual: float = 1.5       # толщина остатка под канавкой, мм
    tool: str = ""              # прямая фреза из библиотеки (имя); пусто — слой NZ_ по глубине
    tool_d: float = 3.0         # диаметр фрезы (из библиотеки подставляется диалогом)
    flat_a: float = 50.0        # плоский участок до изгиба
    flat_b: float = 50.0        # плоский участок после изгиба
    two_layers: bool = False    # вторая (наружная) деталь: радиус + толщина, канавки зеркально
    layer_gap: float = 20.0     # зазор между заготовками при выкладке

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "BendRecipe":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


def bend_plan(rc: BendRecipe, radius: float | None = None) -> dict:
    """Расчёт: число канавок, шаг, длина развёртки. Предупреждения — в ключе 'warn'."""
    R = rc.radius if radius is None else radius
    t, w = rc.thickness, max(rc.tool_d, 0.1)
    d = t - rc.residual
    warn = []
    if d <= 0.2 or rc.residual < 0.3:
        warn.append("остаток должен быть меньше толщины и не меньше 0,3 мм")
        d = max(d, 0.2)
    th = math.radians(max(min(rc.angle, 359.0), 1.0))
    phi = 2.0 * math.atan(w / (2.0 * d))
    n = max(1, math.ceil(th / phi - 1e-9))
    rh = R + d + rc.residual / 2.0
    L = rh * th
    pitch = L / n
    if pitch < w + 1.0:
        warn.append(f"шаг канавок {pitch:.1f} мм почти равен ширине фрезы {w:g} мм — радиус слишком мал, возьмите фрезу тоньше или больше остаток")
    if rc.residual > t * 0.35:
        warn.append("остаток больше трети толщины — гнуться будет плохо")
    return {"n": n, "pitch": pitch, "bend_len": L, "total_len": rc.flat_a + L + rc.flat_b, "depth": d, "phi_deg": math.degrees(phi),
            "each_deg": rc.angle / n, "hinge_r": rh, "warn": warn}


def _groove_layer(rc: BendRecipe, depth: float) -> str:
    return tool_layer_name("pocket", depth, 0.0, rc.tool) if rc.tool else f"NZ_{depth:g}"


def build_bend(rc: BendRecipe, x: float = 0.0, y: float = 0.0) -> tuple[list[Entity], dict]:
    """Заготовка(и): контур FK_t и канавки. Канавки — слой выборки с глубиной: деталь на станке кладётся канавками вверх."""
    out: list[Entity] = []
    infos = []
    layers = [(rc.radius, 0.0)] + ([(rc.radius + rc.thickness, rc.width + rc.layer_gap)] if rc.two_layers else [])
    for k, (R, dx) in enumerate(layers):
        pl = bend_plan(rc, R)
        infos.append(pl)
        L = pl["total_len"]
        x0 = x + dx
        out.append(rect_entity(x0, y, x0 + rc.width, y + L, f"FK_{rc.thickness:g}"))
        ext = rc.tool_d / 2.0 + 1.0                               # канавка выходит за кромку — фреза не оставляет «хвост»
        for i in range(pl["n"]):
            yc = y + rc.flat_a + (i + 0.5) * pl["pitch"]
            out.append(rect_entity(x0 - ext, yc - rc.tool_d / 2.0, x0 + rc.width + ext, yc + rc.tool_d / 2.0, _groove_layer(rc, round(pl["depth"], 2))))
    info = dict(infos[0])
    info["layers"] = infos
    info["warn"] = sorted({w for p in infos for w in p["warn"]})
    return out, info
