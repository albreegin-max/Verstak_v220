"""Готовая карта раскроя (DXF, сохранённый самой программой или Базисом) → отдельный лист для вкладки ЧПУ без раскладки.

Слои: SHEET — рамка листа (размер берётся из неё), CUT_OUTER — внешние контуры деталей, CUT_INNER — внутренние,
Z_/NZ_/VO_ — сверловка и пазы с глубиной; ENGRAVE и NUMBERS игнорируются.
"""
from __future__ import annotations

import numpy as np

from ..core.layers import parse_layer
from ..core.geometry import point_in_poly
from .paths import Loop


def _flat(p, tol=0.02):
    return np.vstack([s.flatten(tol) for s in p.segments])


def load_cut_map(path: str):
    """-> (ширина, высота, [Loop], имя) — координаты сдвинуты так, чтобы рамка листа начиналась в (0, 0)."""
    from ..importer import read_drawing
    raw = read_drawing(path)
    sheet_box = None
    items = []
    for p in raw.paths:
        lay = (getattr(p, "layer", "") or "").strip()
        up = lay.upper()
        if up in ("ENGRAVE", "NUMBERS"):
            continue
        try:
            pts = _flat(p)
        except Exception:  # noqa: BLE001
            continue
        if len(pts) < 2:
            continue
        if up == "SHEET":
            lo, hi = pts.min(axis=0), pts.max(axis=0)
            if sheet_box is None or (hi - lo).prod() > (sheet_box[1] - sheet_box[0]).prod():
                sheet_box = (lo, hi)
            continue
        if len(pts) >= 3 and bool(getattr(p, "closed", True)):
            items.append((up, lay, pts))
    if not items:
        raise ValueError("В файле нет замкнутых контуров")
    if sheet_box is None:
        allp = np.vstack([it[2] for it in items])
        sheet_box = (allp.min(axis=0) - 10.0, allp.max(axis=0) + 10.0)
    org = sheet_box[0]
    W, H = (float(v) for v in (sheet_box[1] - sheet_box[0]))
    loops: list[Loop] = []
    outers = []
    for up, lay, pts in items:
        q = pts - org
        info = parse_layer(lay)
        kind = "outer" if up in ("CUT_OUTER",) else "inner" if up == "CUT_INNER" else None
        depth, diam = 0.0, 0.0
        if kind is None:
            k = getattr(info, "kind", "")
            depth = float(getattr(info, "depth", 0.0) or 0.0)
            diam = float(getattr(info, "diameter", 0.0) or 0.0)
            kind = "drill" if k == "drill" else "pocket" if k == "pocket" else "inner" if k == "cut_inner" else "outer"
        loops.append(Loop(id=len(loops), sheet=0, kind=kind, pts=q, layer=lay, depth=depth, diameter=diam, sub=getattr(info, "sub", ""),
                          op_tool=getattr(info, "tool", ""), relief=getattr(info, "relief", ""), allowance=float(getattr(info, "allowance", 0.0) or 0.0), back=bool(getattr(info, "back", False))))
    # номера деталей: внутренние контуры и глухие — к наименьшему внешнему, который их содержит
    outs = [l for l in loops if l.kind == "outer"]
    for n, l in enumerate(outs):
        l.part = n
        l.name = f"Деталь {n + 1}"
    for l in loops:
        if l.kind == "outer":
            continue
        c = l.pts.mean(axis=0)
        best = None
        for o in outs:
            if point_in_poly(c, o.pts) and (best is None or abs(_area(o.pts)) < abs(_area(best.pts))):
                best = o
        if best is not None:
            l.part = best.part
            l.name = best.name
    import os
    return W, H, loops, os.path.splitext(os.path.basename(path))[0]


def _area(p):
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
