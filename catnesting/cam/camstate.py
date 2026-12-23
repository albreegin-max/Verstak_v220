"""Сохранение состояния вкладки ЧПУ в проект: контуры (со сдвигами и удалениями), траектории с фрезами, отдельные листы.
Без Qt. Состояние — обычные словари/списки (JSON)."""
from __future__ import annotations

import dataclasses

import numpy as np

from .paths import CamPath, Loop
from .tools import Tool

_SKIP = ("loop", "tool")


def loops_to_list(loops) -> list:
    return [{"id": l.id, "sheet": l.sheet, "kind": l.kind, "pts": np.round(np.asarray(l.pts, float), 4).tolist(), "name": l.name,
             "layer": l.layer, "depth": l.depth, "diameter": l.diameter, "part": l.part,
             "sub": l.sub, "relief": l.relief, "mat": None if l.mat is None else list(l.mat), "op_tool": l.op_tool, "allowance": l.allowance, "back": l.back} for l in loops]


def loops_from_list(rows) -> list:
    return [Loop(id=int(d["id"]), sheet=int(d["sheet"]), kind=d["kind"], pts=np.array(d["pts"], float), name=d.get("name", ""),
                 layer=d.get("layer", ""), depth=float(d.get("depth", 0.0)), diameter=float(d.get("diameter", 0.0)),
                 part=int(d.get("part", -1)), sub=d.get("sub", ""), relief=d.get("relief", ""), mat=(tuple(d["mat"]) if d.get("mat") else None), op_tool=d.get("op_tool", ""),
                 allowance=float(d.get("allowance", 0.0)), back=bool(d.get("back", False))) for d in rows]


def paths_to_list(paths) -> list:
    out = []
    for p in paths:
        d = {f.name: getattr(p, f.name) for f in dataclasses.fields(p) if f.name not in _SKIP}
        d["start_xy"] = None if p.start_xy is None else [float(p.start_xy[0]), float(p.start_xy[1])]
        d["loop"] = p.loop.id
        d["tool"] = dataclasses.asdict(p.tool)
        out.append(d)
    return out


def paths_from_list(rows, loops_by_id: dict) -> list:
    names = {f.name for f in dataclasses.fields(CamPath)} - set(_SKIP)
    out = []
    for d in rows:
        lp = loops_by_id.get(int(d["loop"]))
        if lp is None:
            continue
        kw = {k: v for k, v in d.items() if k in names}
        if kw.get("start_xy") is not None:
            kw["start_xy"] = (float(kw["start_xy"][0]), float(kw["start_xy"][1]))
        out.append(CamPath(loop=lp, tool=Tool.from_dict(d["tool"]), **kw))
    return out


def loop_key(l, with_sheet: bool = True):
    """Отпечаток контура: вид, слой и форма с положением (до 0.01 мм)."""
    k = (l.kind, l.layer, np.round(np.asarray(l.pts, float), 2).tobytes())
    return (l.sheet,) + k if with_sheet else k


def rebind_paths(old_loops: dict, old_paths: dict, new_loops: dict):
    """Раскладку пересчитали: траектории остаются у тех контуров, что встали на то же место с той же формой.
    old_*/new_loops — {номер листа: [...]}. -> ({лист: [CamPath]}, сохранено, потеряно)."""
    by_sheet, by_any = {}, {}
    for k, ls in new_loops.items():
        for l in ls:
            by_sheet.setdefault(loop_key(l), l)
            by_any.setdefault(loop_key(l, False), l)
    out: dict = {}
    kept = lost = 0
    for k, ps in old_paths.items():
        old_by_id = {l.id: l for l in old_loops.get(k, [])}
        for p in ps:
            ol = old_by_id.get(p.loop.id, p.loop)
            nl = by_sheet.get(loop_key(ol)) or by_any.get(loop_key(ol, False))
            if nl is None:
                lost += 1
                continue
            out.setdefault(nl.sheet, []).append(dataclasses.replace(p, loop=nl))
            kept += 1
    return out, kept, lost
