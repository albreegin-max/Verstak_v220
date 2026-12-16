"""Геометрия 3D-вида (без Qt): камера, стол станка в «физических» координатах оператора, аффинное отображение листа."""
from __future__ import annotations

import math


def project(x: float, y: float, z: float, az_deg: float, el_deg: float) -> tuple[float, float, float]:
    """Ортографическая проекция. Сцена: X вправо, Y вглубь, Z вверх. Возвращает (sx, sy_up, глубина); глубина больше — дальше."""
    a, e = math.radians(az_deg), math.radians(el_deg)
    xr = x * math.cos(a) - y * math.sin(a)
    yr = x * math.sin(a) + y * math.cos(a)
    return xr, z * math.cos(e) + yr * math.sin(e), yr * math.cos(e) - z * math.sin(e)


def flips(machine) -> tuple[int, int]:
    """Знаки осей сцены: если ноль станка справа/сверху — ось X/Y станка направлена влево/назад (физически, как у оператора)."""
    o = machine.origin
    inv = bool(getattr(machine, "invert_y", False))     # Y уже отрицательный — лист и так уходит от нуля в минус
    return (-1 if o in ("br", "tr") else 1), (-1 if (o in ("tl", "tr") and not inv) else 1)


def table_rect(machine) -> tuple[float, float, float, float]:
    """Стол в координатах сцены (x0, y0, x1, y1)."""
    fx, fy = flips(machine)
    TX, TY = machine.table_x, machine.table_y
    if machine.origin == "c":
        return -TX / 2, -TY / 2, TX / 2, TY / 2
    xs = sorted((0.0, fx * TX))
    ys = sorted((0.0, -TY if getattr(machine, "invert_y", False) else fy * TY))
    return xs[0], ys[0], xs[1], ys[1]


def scene_xy(machine, x: float, y: float, sw: float, sh: float) -> tuple[float, float]:
    """Точка листа → координаты сцены (с учётом ориентации стола, начала координат и знаков осей)."""
    mx, my = machine.to_machine_xy(x, y, sw, sh)
    fx, fy = flips(machine)
    return fx * mx, fy * my


def sheet_affine(machine, sw: float, sh: float) -> tuple[float, float, float, float, float, float]:
    """Аффинная матрица лист → сцена: X = a·x + c·y + e, Y = b·x + d·y + f."""
    p0 = scene_xy(machine, 0, 0, sw, sh)
    p1 = scene_xy(machine, 1, 0, sw, sh)
    p2 = scene_xy(machine, 0, 1, sw, sh)
    return p1[0] - p0[0], p1[1] - p0[1], p2[0] - p0[0], p2[1] - p0[1], p0[0], p0[1]


def nice_step(span: float, target: int = 12) -> float:
    """Шаг делений шкалы: 1·2·5 × 10ⁿ, чтобы на длине span было около target делений."""
    raw = span / max(target, 1)
    p = 10 ** math.floor(math.log10(max(raw, 1e-9)))
    for k in (1, 2, 5, 10):
        if raw <= k * p:
            return k * p
    return 10 * p
