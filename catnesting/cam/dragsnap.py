"""Перетаскивание деталей на вкладке ЧПУ: «мягкая» привязка, проверка выхода за лист, поиск свободного места. Без Qt."""
from __future__ import annotations

import numpy as np

EPS = 1e-3


def part_boxes(loops) -> dict:
    """номер детали -> габарит (x0, y0, x1, y1) по её внешним контурам (нет внешнего — по всем)."""
    acc: dict = {}
    for l in loops:
        if l.part < 0:
            continue
        acc.setdefault(l.part, []).append(l)
    out = {}
    for part, ls in acc.items():
        outer = [l for l in ls if l.kind == "outer"] or ls
        pts = np.vstack([np.asarray(l.pts, float) for l in outer])
        out[part] = (float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max()))
    return out


def union_box(boxes):
    b = list(boxes)
    return (min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b))


def is_outside(box, W: float, H: float) -> bool:
    """Хоть часть детали за границей листа."""
    return box[0] < -EPS or box[1] < -EPS or box[2] > W + EPS or box[3] > H + EPS


def _axis_snap(lo, hi, o_lo_hi, W, gap, tol, others_lo_hi, along_ok):
    """Лучшая поправка по одной оси. lo, hi — края двигаемого габарита; возвращает (поправка, координата подсказки) или None."""
    cands = []
    cands.append((gap - lo, gap))                       # у левого/нижнего края листа — с отступом
    cands.append(((W - gap) - hi, W - gap))             # у правого/верхнего
    for (olo, ohi), ok in zip(others_lo_hi, along_ok):
        if not ok:
            continue
        cands.append((ohi + gap - lo, ohi))             # встать вплотную справа/сверху от соседа с зазором
        cands.append((olo - gap - hi, olo))             # слева/снизу
        cands.append((olo - lo, olo))                   # выровнять по краю
        cands.append((ohi - hi, ohi))
    best = None
    for adj, g in cands:
        if abs(adj) <= tol and (best is None or abs(adj) < abs(best[0])):
            best = (adj, g)
    return best


def snap_move(box, others, W: float, H: float, gap: float, dx: float, dy: float, tol: float):
    """box — габарит двигаемой группы до сдвига; others — габариты остальных деталей; (dx, dy) — сдвиг курсора.
    -> (dx, dy, подсказки [('v', x) | ('h', y)]). Привязка срабатывает только вблизи (tol), дальше деталь свободна."""
    x0, y0, x1, y1 = box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy
    xs = [(o[0], o[2]) for o in others]
    ys = [(o[1], o[3]) for o in others]
    y_ok = [(o[1] - gap - tol) <= y1 and (o[3] + gap + tol) >= y0 for o in others]     # соседи рядом по вертикали
    x_ok = [(o[0] - gap - tol) <= x1 and (o[2] + gap + tol) >= x0 for o in others]
    guides = []
    bx = _axis_snap(x0, x1, None, W, gap, tol, xs, y_ok)
    if bx:
        dx += bx[0]
        guides.append(("v", bx[1]))
    by = _axis_snap(y0, y1, None, H, gap, tol, ys, x_ok)
    if by:
        dy += by[0]
        guides.append(("h", by[1]))
    return dx, dy, guides


def find_place(box, others, W: float, H: float, gap: float, step: float = 5.0):
    """Ближайшее к текущему положению свободное место внутри листа (с отступом gap от краёв и соседей).
    -> (dx, dy) или None, если места нет."""
    w, h = box[2] - box[0], box[3] - box[1]
    if w > W - 2 * gap + EPS or h > H - 2 * gap + EPS:
        return None
    xs = np.arange(gap, W - gap - w + EPS, step)
    ys = np.arange(gap, H - gap - h + EPS, step)
    if len(xs) == 0 or len(ys) == 0:
        return None
    xs = np.append(xs, W - gap - w) if xs[-1] < W - gap - w - EPS else xs
    ys = np.append(ys, H - gap - h) if ys[-1] < H - gap - h - EPS else ys
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    free = np.ones(X.shape, bool)
    for o in others:
        hit = (X < o[2] + gap) & (X + w > o[0] - gap) & (Y < o[3] + gap) & (Y + h > o[1] - gap)
        free &= ~hit
    if not free.any():
        return None
    d2 = (X - box[0]) ** 2 + (Y - box[1]) ** 2
    d2 = np.where(free, d2, np.inf)
    i, j = np.unravel_index(int(np.argmin(d2)), d2.shape)
    return float(X[i, j] - box[0]), float(Y[i, j] - box[1])
