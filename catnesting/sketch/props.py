"""Свойства выделенного в эскизе (панель как в CorelDRAW): положение по якорю 3×3, размер, масштаб, поворот, сдвиг. Без Qt."""
from __future__ import annotations

import math

# якоря 3×3 по строкам сверху вниз; Y в эскизе направлен вверх
ANCHORS = ["tl", "tc", "tr", "ml", "c", "mr", "bl", "bc", "br"]
ANCHOR_NAMES = {"tl": "левый верхний", "tc": "верх по центру", "tr": "правый верхний", "ml": "левый по центру", "c": "центр",
                "mr": "правый по центру", "bl": "левый нижний", "bc": "низ по центру", "br": "правый нижний"}


def sel_box(sk, ids):
    bs = [e.bbox() for e in sk.entities if e.id in ids]
    if not bs:
        return None
    return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)


def anchor_point(box, a: str):
    x0, y0, x1, y1 = box
    xs = {"l": x0, "c": (x0 + x1) / 2, "r": x1}
    ys = {"t": y1, "m": (y0 + y1) / 2, "b": y0}
    col = {"tl": "l", "tc": "c", "tr": "r", "ml": "l", "c": "c", "mr": "r", "bl": "l", "bc": "c", "br": "r"}[a]
    row = {"tl": "t", "tc": "t", "tr": "t", "ml": "m", "c": "m", "mr": "m", "bl": "b", "bc": "b", "br": "b"}[a]
    return xs[col], ys[row]


def set_position(sk, ids, a: str, x=None, y=None):
    """Сдвинуть так, чтобы якорь оказался в (x, y); None — координата не меняется."""
    box = sel_box(sk, ids)
    if box is None:
        return None
    ax, ay = anchor_point(box, a)
    dx = 0.0 if x is None else x - ax
    dy = 0.0 if y is None else y - ay
    if abs(dx) > 1e-12 or abs(dy) > 1e-12:
        sk.move(ids, dx, dy)
    return sel_box(sk, ids)


def set_size(sk, ids, a: str, w=None, h=None, lock: bool = False):
    """Задать ширину/высоту; якорь остаётся на месте. lock — пропорционально (меняется одна сторона → вторая тянется следом)."""
    box = sel_box(sk, ids)
    if box is None:
        return None
    w0, h0 = box[2] - box[0], box[3] - box[1]
    sx = (w / w0) if (w is not None and w0 > 1e-9) else None
    sy = (h / h0) if (h is not None and h0 > 1e-9) else None
    if lock:
        sx = sy = sx if sx is not None else sy
    sx = 1.0 if sx is None else sx
    sy = 1.0 if sy is None else sy
    if sx <= 0 or sy <= 0 or (abs(sx - 1) < 1e-12 and abs(sy - 1) < 1e-12):
        return box
    cx, cy = anchor_point(box, a)
    sk.resize(ids, sx, sy, cx, cy)
    return sel_box(sk, ids)


def scale_percent(sk, ids, a: str, px: float, py: float | None = None, lock: bool = True):
    """Масштаб в процентах от текущего размера (100 — без изменений)."""
    box = sel_box(sk, ids)
    if box is None:
        return None
    py = px if (py is None or lock) else py
    return set_size(sk, ids, a, (box[2] - box[0]) * px / 100.0, (box[3] - box[1]) * py / 100.0, lock=False)


def snap_angle(deg: float, step: float) -> float:
    """Округлить угол до кратного шагу (step ≤ 0 — не округлять)."""
    return round(deg / step) * step if step > 1e-9 else deg


def rotate(sk, ids, a: str, deg: float, step: float = 0.0, multiple: bool = False):
    """Повернуть вокруг якоря на угол (против часовой). multiple — угол округляется до кратного шагу."""
    box = sel_box(sk, ids)
    if box is None:
        return None
    d = snap_angle(deg, step) if multiple else deg
    if abs(d) < 1e-9:
        return box
    cx, cy = anchor_point(box, a)
    sk.rotate(ids, cx, cy, d)
    return sel_box(sk, ids)


def nudge(sk, ids, ux: int, uy: int, step: float, factor: float = 1.0):
    """Сдвиг стрелкой: ux, uy ∈ {−1, 0, 1}; factor — 10 с Shift, 0,1 с Ctrl."""
    if not ids or (ux == 0 and uy == 0):
        return
    d = step * factor
    sk.move(ids, ux * d, uy * d)
