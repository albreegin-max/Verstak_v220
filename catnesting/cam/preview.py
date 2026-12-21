"""Геометрия учебных картинок режимов фрезерования (без Qt): деталь, траектория, скобки направления."""
from __future__ import annotations

import math

import numpy as np

W, H = 230, 180          # размер картинки, px
CX, CY = W / 2, H / 2


def rounded_rect(cx: float, cy: float, hw: float, hh: float, rad: float = 0.0, n: int = 6) -> np.ndarray:
    """Замкнутая ломаная прямоугольника (против часовой, y вниз не учитывается) со скруглёнными углами."""
    rad = max(0.0, min(rad, hw, hh))
    if rad < 1e-6:
        return np.array([[cx - hw, cy - hh], [cx + hw, cy - hh], [cx + hw, cy + hh], [cx - hw, cy + hh]], float)
    pts = []
    for (ox, oy, a0) in ((cx + hw - rad, cy - hh + rad, -90), (cx + hw - rad, cy + hh - rad, 0),
                         (cx - hw + rad, cy + hh - rad, 90), (cx - hw + rad, cy - hh + rad, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90.0 * k / n)
            pts.append((ox + rad * math.cos(a), oy + rad * math.sin(a)))
    return np.array(pts, float)


def circle(cx: float, cy: float, r: float, n: int = 56) -> np.ndarray:
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return np.column_stack([cx + r * np.cos(a), cy + r * np.sin(a)])


def scene(op: str, side: str = "out") -> dict:
    """Описание картинки: область обработки (rect/circle), что считать материалом, путь оси фрезы и радиус фрезы (px)."""
    a, b, r = 62.0, 38.0, 9.0
    if op in ("pocket", "engrave"):
        rings = []
        k = 0
        step = r * 1.5
        while a - r - k * step > 1.0 and b - r - k * step > 1.0:
            rings.append(rounded_rect(CX, CY, a - r - k * step, b - r - k * step, 0.0))
            k += 1
        path = np.vstack(rings)
        return {"rect": (CX, CY, a, b), "circle": None, "kept_inside": False, "path": path, "r": r, "closed": False,
                "rings": rings, "title": "Выборка" if op == "pocket" else "Гравировка V-фрезой",
                "text": "Фреза снимает материал по всей площади контура, идя кольцами от края к центру." if op == "pocket" else
                "V-фреза идёт кольцами от границы к середине, углубляясь по ширине области: острые углы, глубина — не больше заданной и возможной для фрезы."}
    if op == "drill":
        R = 27.0
        return {"rect": None, "circle": (CX, CY, R), "kept_inside": False, "path": circle(CX, CY, R - r), "r": r, "closed": True,
                "rings": [], "title": "Сверление", "text": "Отверстие: фреза врезается по оси; если отверстие больше фрезы — идёт по окружности."}
    if side == "in":
        path, kept, tt = rounded_rect(CX, CY, a - r, b - r, 0.0), False, "Вдоль вектора — внутри"
        txt = "Фреза идёт внутри вектора: внутри остаётся отход, вне контура — деталь (вырез, окно)."
    elif side == "on":
        path, kept, tt = rounded_rect(CX, CY, a, b, 0.0), False, "Вдоль вектора — по центру"
        txt = "Центр фрезы идёт точно по линии (гравировка, паз по линии). Поправки на диаметр нет."
    else:
        path, kept, tt = rounded_rect(CX, CY, a + r, b + r, r), True, "Вдоль вектора — снаружи"
        txt = "Фреза идёт снаружи вектора: деталь внутри контура остаётся целой (вырезание детали)."
    return {"rect": (CX, CY, a, b), "circle": None, "kept_inside": kept, "path": path, "r": r, "closed": True,
            "rings": [], "title": tt, "text": txt}


def cumulative(path: np.ndarray, closed: bool = True) -> tuple[np.ndarray, float]:
    q = np.vstack([path, path[:1]]) if closed else path
    seg = np.hypot(*(q[1:] - q[:-1]).T)
    return np.concatenate([[0.0], np.cumsum(seg)]), float(seg.sum())


def point_at(path: np.ndarray, t: float, closed: bool = True) -> tuple[float, float, float]:
    """Точка пути на доле t∈[0,1) и направление движения (радианы)."""
    q = np.vstack([path, path[:1]]) if closed else path
    cum, total = cumulative(path, closed)
    s = (t % 1.0) * total
    i = int(np.searchsorted(cum, s, side="right") - 1)
    i = min(max(i, 0), len(q) - 2)
    d = q[i + 1] - q[i]
    L = float(np.hypot(*d)) or 1e-9
    f = (s - cum[i]) / L
    p = q[i] + d * f
    return float(p[0]), float(p[1]), math.atan2(float(d[1]), float(d[0]))


def chevrons(path: np.ndarray, step: float = 22.0, hl: float = 3.5, closed: bool = True) -> list:
    """Скобки «›» вдоль пути с шагом step: список по 3 точки (крыло, остриё, крыло)."""
    _, total = cumulative(path, closed)
    if total < 1e-6:
        return []
    cnt = max(1, int(total // step))
    out = []
    for k in range(cnt):
        x, y, ang = point_at(path, (k + 0.5) / cnt, closed)
        ux, uy = math.cos(ang), math.sin(ang)
        out.append([(x - ux * hl - uy * hl, y - uy * hl + ux * hl), (x, y), (x - ux * hl + uy * hl, y - uy * hl - ux * hl)])
    return out
