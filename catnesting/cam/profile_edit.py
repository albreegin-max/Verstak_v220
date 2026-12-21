"""Редактор профиля фрезы: узлы [ρ, h, R] → ломаная профиля, проверка, силуэт. Без Qt.

Узел — [ρ, h, R]: ρ — расстояние от оси фрезы, h — высота над кончиком, R — радиус дуги на участке от ПРЕДЫДУЩЕГО узла к этому
(0 — прямая; R>0 — центр слева по ходу, R<0 — справа). Дуга всегда короткая (меньше полуокружности)."""
from __future__ import annotations

import math


def _arc_pts(p0, p1, r: float, tol: float) -> list:
    """Точки дуги радиуса |r| от p0 к p1 без самой p0 (с p1)."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    c = math.hypot(dx, dy)
    if c < 1e-9:
        return [tuple(p1)]
    R = max(abs(r), c / 2.0)
    d = math.sqrt(max(R * R - (c / 2.0) ** 2, 0.0))
    nx, ny = -dy / c, dx / c                                   # левая нормаль
    s = 1.0 if r > 0 else -1.0
    cx, cy = (p0[0] + p1[0]) / 2 + s * nx * d, (p0[1] + p1[1]) / 2 + s * ny * d
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    a1 = math.atan2(p1[1] - cy, p1[0] - cx)
    da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi         # короткая дуга
    step = 2.0 * math.acos(max(1.0 - tol / R, 0.0)) if R > tol else math.pi / 4
    n = max(2, int(math.ceil(abs(da) / max(step, 1e-3))))
    return [(cx + R * math.cos(a0 + da * k / n), cy + R * math.sin(a0 + da * k / n)) for k in range(1, n + 1)]


def flatten(nodes, tol: float = 0.004) -> list:
    """Узлы → профиль [[ρ, h], …] для фрезы: дуги разбиты на отрезки, кончик (минимальная высота) сдвинут на h=0,
    в начале всегда есть точка на оси (ρ=0)."""
    pts: list = []
    for i, n in enumerate(nodes):
        p = (float(n[0]), float(n[1]))
        r = float(n[2]) if len(n) > 2 else 0.0
        if i == 0:
            pts.append(p)
        elif abs(r) > 1e-9:
            pts += _arc_pts(pts[-1], p, r, tol)
        else:
            pts.append(p)
    if not pts:
        return []
    if pts[0][0] > 1e-9:
        pts.insert(0, (0.0, pts[0][1]))
    h0 = min(q[1] for q in pts)
    out: list = []
    for rho, h in pts:
        q = [round(max(rho, 0.0), 4), round(h - h0, 4)]
        if not out or math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) > 1e-6:
            out.append(q)
    return out


def default_nodes(D: float, H: float) -> list:
    return [[0.0, 0.0, 0.0], [D / 2.0, 0.0, 0.0], [D / 2.0, H, 0.0]]


def nodes_from_profile(profile) -> list:
    """Готовый профиль (например, из DXF) → узлы для редактирования (прямые участки)."""
    return [[float(p[0]), float(p[1]), 0.0] for p in profile]


def _seg_cross(a, b, c, d) -> bool:
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2, d3, d4 = o(a, b, c), o(a, b, d), o(c, d, a), o(c, d, b)
    return d1 * d2 < -1e-12 and d3 * d4 < -1e-12


def validate(nodes, D: float, H: float, shank_d: float = 0.0, total: float = 0.0) -> list:
    """[(уровень, текст)]: 'err' — сохранить нельзя, 'warn' — предупреждение."""
    out = []
    if len(nodes) < 2:
        return [("err", "Нужно минимум две точки.")]
    prof = flatten(nodes, 0.02)                                 # для проверки хватает грубее (быстро при живой правке)
    if len(prof) < 2:
        return [("err", "Точки совпадают.")]
    R = max(p[0] for p in prof)
    Hp = max(p[1] for p in prof)
    if R < 0.05:
        out.append(("err", "Профиль лежит на оси: нужна ширина (ρ > 0)."))
    if R > D / 2.0 + 1e-6:
        out.append(("err", f"Профиль шире диаметра: ρmax = {R:g} > D/2 = {D / 2.0:g}."))
    if Hp > H + 1e-6:
        out.append(("err", f"Профиль выше режущей части: h = {Hp:g} > H = {H:g}."))
    for i in range(len(prof) - 1):                              # самопересечения
        for j in range(i + 2, len(prof) - 1):
            if _seg_cross(prof[i], prof[i + 1], prof[j], prof[j + 1]):
                out.append(("err", "Линия профиля пересекает сама себя."))
                break
        else:
            continue
        break
    if abs(2 * R - D) > 1e-3:
        out.append(("warn", f"Максимальный радиус профиля {R:g} мм даёт Ø{2 * R:g}, в шапке D = {D:g} — диаметр фрезы возьмётся по профилю."))
    if any(prof[i + 1][0] < prof[i][0] - 1e-6 for i in range(len(prof) - 1)):
        out.append(("warn", "Есть участок, где профиль идёт назад к оси (подрез): симуляция берёт нижнюю огибающую — приблизительно."))
    if shank_d and shank_d > D + 1e-6:
        out.append(("warn", f"Хвостовик Ø{shank_d:g} шире режущей части Ø{D:g}."))
    if total and total < H:
        out.append(("warn", "Общая длина меньше высоты режущей части."))
    return out


def outline_right(profile, H: float, shank_d: float, total: float) -> list:
    """Правая половина контура фрезы: профиль, подъём до H, переход на хвостовик, хвостовик до общей длины, ось."""
    P = [(float(r), float(h)) for r, h in profile]
    if not P:
        return []
    right = list(P)
    last = right[-1]
    top = max(H, last[1])
    if last[1] < top - 1e-9:
        right.append((last[0], top))
    sr = shank_d / 2.0 if shank_d > 0 else last[0]
    total = max(total, top + 1.0)
    if abs(sr - right[-1][0]) > 1e-9:
        right.append((sr, top))
    right.append((sr, total))
    right.append((0.0, total))
    return right


def silhouette(profile, H: float, shank_d: float, total: float) -> list:
    """Полный контур фрезы в сечении (обе стороны оси) для рисунка: [(x, y)], кончик внизу, хвостовик сверху."""
    right = outline_right(profile, H, shank_d, total)
    if not right:
        return []
    left = [(-x, y) for x, y in reversed(right[1:])]
    return left + right
