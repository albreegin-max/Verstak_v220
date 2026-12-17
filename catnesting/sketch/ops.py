"""Операции эскиза без Qt: калькулятор полей, ширина паза по типу фрезы, паз по траектории, смещение контура, масштаб."""
from __future__ import annotations

import ast
import math
import operator

import numpy as np

from .boolean import combine, signed_area

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def _ev(n):
    if isinstance(n, ast.Expression):
        return _ev(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
        return float(n.value)
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_ev(n.left), _ev(n.right))
    if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_ev(n.operand))
    raise ValueError("bad expression")


def calc(text: str, cur: float):
    """Поле как в Corel: «50» — записать; «+10», «*2», «/2» — изменить текущее; «- 10» или «-=10» — вычесть (а «-10» — это число −10);
    «100/3+2» — любое выражение. None — не понял."""
    t = (text or "").strip().replace(",", ".").replace("х", "*").replace("x", "*").replace("×", "*").replace(":", "/")
    if not t:
        return None
    try:
        if t[0] in "+*/":
            return float(_ev(ast.parse(f"({cur!r}){t}", mode="eval")))
        if t.startswith("-=") or (t[0] == "-" and len(t) > 1 and t[1] == " "):
            rest = t[2:] if t.startswith("-=") else t[1:]
            return float(_ev(ast.parse(f"({cur!r})-({rest})", mode="eval")))
        v = _ev(ast.parse(t, mode="eval"))
        return float(v) if math.isfinite(v) else None
    except (ValueError, SyntaxError, ZeroDivisionError, TypeError):
        return None


def slot_width(kind: str, width: float, depth: float, angle: float = 90.0) -> float:
    """Ширина паза на поверхности. flat — ширина фрезы; ball — диаметр шара (при малой глубине уже);
    v — по глубине и углу заточки (при глубине 0 — задана ширина)."""
    if kind == "v":
        return 2.0 * depth * math.tan(math.radians(angle) / 2.0) if depth > 0 else width
    if kind == "ball" and depth > 0:
        r = width / 2.0
        if depth < r:
            return 2.0 * math.sqrt(max(r * r - (r - depth) ** 2, 0.0))
    return width


def _capsule(a, b, w, n=24):
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    L = float(np.hypot(*d))
    r = w / 2.0
    if L < 1e-9:
        t = np.linspace(0, 2 * math.pi, n, endpoint=False)
        return np.column_stack([a[0] + r * np.cos(t), a[1] + r * np.sin(t)])
    u = d / L
    ang = math.atan2(u[1], u[0])
    th1 = ang - math.pi / 2 + np.linspace(0, math.pi, n // 2 + 1)          # дуга у конца b
    th2 = ang + math.pi / 2 + np.linspace(0, math.pi, n // 2 + 1)          # дуга у начала a
    p1 = np.column_stack([b[0] + r * np.cos(th1), b[1] + r * np.sin(th1)])
    p2 = np.column_stack([a[0] + r * np.cos(th2), a[1] + r * np.sin(th2)])
    return np.vstack([p1, p2])


def slot_along(path, width: float, closed: bool = False) -> list:
    """Паз вдоль любой ломаной: область (список контуров) — объединение «капсул» по звеньям."""
    P = [np.asarray(p, float) for p in path]
    if closed and len(P) > 2:
        P = P + [P[0]]
    caps = [_capsule(P[i], P[i + 1], width) for i in range(len(P) - 1)]
    if not caps:
        return []
    reg = [caps[0] if signed_area(caps[0]) >= 0 else caps[0][::-1]]
    for c in caps[1:]:
        c = c if signed_area(c) >= 0 else c[::-1]
        try:
            nxt = combine("union", reg, [c])
        except Exception:  # noqa: BLE001
            nxt = None
        reg = nxt if nxt else reg + [c]
    return reg


def offset_poly(pts, d: float, round_corners: bool = True):
    """Смещение замкнутого контура на d (d>0 — наружу). round_corners=False — острые углы (митра, ограничение 4·d)."""
    p = np.asarray(pts, float)
    if len(p) < 3:
        return None
    if signed_area(p) < 0:
        p = p[::-1]
    if round_corners:
        from ..cam.toolpath import offset_loop
        return offset_loop(p, d)
    from ..cam.toolpath import clean_polygon
    p = clean_polygon(p)
    n = len(p)
    if n < 3:
        return None
    e = np.roll(p, -1, axis=0) - p
    ln = np.hypot(e[:, 0], e[:, 1])
    e = e / ln[:, None]
    nor = np.stack([e[:, 1], -e[:, 0]], axis=1)
    out = []
    for i in range(n):
        n1, n2 = nor[i - 1], nor[i]
        k = 1.0 + float(n1 @ n2)
        m = (n1 + n2) / max(k, 0.25)                        # длина биссектрисы ограничена (острый угол не улетает)
        out.append(p[i] + m * d)
    q = np.array(out)
    if d < 0:                                                # внутрь: если хоть одно ребро развернулось — контур схлопнулся
        eq = np.roll(q, -1, axis=0) - q
        if float(np.min(np.einsum("ij,ij->i", eq, e))) <= 0:
            return None
    return q


def scale_about(pts, k: float, cx: float, cy: float):
    p = np.asarray(pts, float)
    return (p - [cx, cy]) * k + [cx, cy]


def scale_xy_points(pts, sx: float, sy: float, cx: float, cy: float):
    p = np.asarray(pts, float)
    return (p - [cx, cy]) * [sx, sy] + [cx, cy]
