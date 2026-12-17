"""Сохранение и открытие проекта CatNesting (.catn).

Файл — JSON (UTF-8). В него вложены исходные чертежи (DXF/SVG) целиком, поэтому проект можно открыть на
другом компьютере и после перемещения исходных файлов. Сохраняются: файлы и слои, количество/вращение/текстура
каждой позиции, удалённые позиции, настройки листа и импорта, все варианты раскладки с положением каждой
детали (включая ручные правки) — раскладку можно открыть, исправить и сохранить снова."""
from __future__ import annotations

import base64
import dataclasses
import gzip
import hashlib
import json
import os
import re
import tempfile

import numpy as np

from .core.geometry import apply_mat
from .core.materials import Material
from .core.model import ImportOptions
from .core.project import Project, SheetSettings
from .importer import read_drawing
from .nesting.engine import NestResult, NestSheet, PlacedPart, compute_stats

FORMAT = "CatNesting-project"
VERSION = 2
EXT = ".catn"


class ProjectError(Exception):
    pass


def sig_key(sig) -> str:
    """Устойчивый ключ позиции (подпись детали -> короткая строка)."""
    return hashlib.md5(json.dumps(sig, default=float, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _blob(sf) -> bytes:
    b = getattr(sf, "blob", None)
    if b:
        return b
    if os.path.isfile(sf.raw.path):
        with open(sf.raw.path, "rb") as f:
            return f.read()
    # у эскиза нет файла на диске (деталь пришла из вкладки «Эскиз»): собираем DXF из его контуров и запоминаем
    from .sketch.dxf import write_dxf
    from .sketch.model import Sketch
    sk = Sketch.from_raw(sf.raw, os.path.splitext(os.path.basename(sf.raw.path))[0] or "Эскиз")
    tmp = os.path.join(tempfile.mkdtemp(prefix="CatNesting_sk_"), "sketch.dxf")
    write_dxf(sk, tmp)
    with open(tmp, "rb") as f:
        sf.blob = f.read()
    return sf.blob


def _layout_of(results, index_of) -> list:
    layout = []
    for r in results:
        sheets = []
        for sh in r.sheets:
            sheets.append({
                "index": sh.index, "width": sh.width, "height": sh.height, "margin": sh.margin,
                "guides": [[g[0]] + [float(x) for x in g[1:]] for g in getattr(sh, "guides", [])],
                "placed": [{"e": index_of[id(p.group)], "a": p.angle,
                            "m": [float(x) for x in p.matrix[:2].ravel()],
                            "f": int(p.flip), "z": int(p.frozen), "l": int(p.lock_rot), "g": int(p.gid)}
                           for p in sh.placed if id(p.group) in index_of],
            })
        layout.append({
            "strategy": r.strategy, "requested": r.requested,
            "settings": dataclasses.asdict(r.settings), "sheets": sheets,
            "unplaced": [[index_of[id(g)], n, why] for g, n, why in r.unplaced if id(g) in index_of],
            "manual_note": r.manual_note,
        })
    return layout


def save_project(path: str, project: Project, settings: SheetSettings, results=None,
                 variant=0, ui: dict | None = None, app_version: str = "", materials: list | None = None) -> None:
    """results: список вариантов (один материал) или {материал: [варианты]}; variant: число или {материал: номер}."""
    files = []
    for sf in project.files:
        sf.capture()
        files.append({
            "name": sf.name,
            "layers": sorted(sf.layers) if sf.layers is not None else None,
            "removed": sorted(sig_key(s) for s in sf.removed),
            "state": {sig_key(s): list(v) for s, v in sf.state.items()},
            "mats": {sig_key(s): n for s, n in sf.mats.items()},
            "data": base64.b64encode(gzip.compress(_blob(sf))).decode("ascii"),
        })
    entries = project.entries()
    index_of = {id(g): k for k, (_sf, g) in enumerate(entries)}
    if isinstance(results, list):
        results = {project.default_material or "": results}
    if not isinstance(variant, dict):
        variant = {name: variant for name in (results or {})}
    layouts = {name: {"variant": int(variant.get(name, 0)), "layout": _layout_of(rs, index_of)}
               for name, rs in (results or {}).items() if rs}
    opts = dataclasses.asdict(project.options)
    opts["layers"] = None
    doc = {"format": FORMAT, "version": VERSION, "app_version": app_version,
           "settings": dataclasses.asdict(settings), "options": opts, "files": files,
           "materials": [dataclasses.asdict(m) for m in (materials or [])],
           "default_material": project.default_material, "blocks": project.blocks, "parts_share": project.parts_share, "cut_mode": project.cut_mode, "saw_kerf": project.saw_kerf, "saw_depth": project.saw_depth, "bbox_check": project.bbox_check, "layouts": layouts, "ui": ui or {}}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    os.replace(tmp, path)


def _safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name) or "file.dxf"


def load_project(path: str) -> dict:
    """-> {"project", "settings", "results", "variant", "ui", "warnings"}"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise ProjectError(f"Не удалось прочитать файл проекта: {e}") from e
    if doc.get("format") != FORMAT:
        raise ProjectError("Это не файл проекта CatNesting.")
    if int(doc.get("version", 0)) > VERSION:
        raise ProjectError("Проект создан более новой версией CatNesting. Обновите программу.")

    warnings: list[str] = []
    known = {f.name for f in dataclasses.fields(SheetSettings)}
    settings = SheetSettings(**{k: v for k, v in doc.get("settings", {}).items() if k in known})
    okeys = {f.name for f in dataclasses.fields(ImportOptions)} - {"layers"}
    options = ImportOptions(**{k: v for k, v in doc.get("options", {}).items() if k in okeys})

    mnames = {f.name for f in dataclasses.fields(Material)}
    materials = [Material(**{k: v for k, v in d.items() if k in mnames}) for d in doc.get("materials", [])]
    legacy = int(doc.get("version", 1)) < 2
    if legacy:                      # проект без материалов: один материал «Основной» с размерами листа из настроек
        materials = [Material("Основной", "Без группы", settings.width, settings.height, settings.margin, settings.gap,
                              settings.tool_diameter, settings.count, settings.texture_vertical)]
    project = Project()
    project.blocks = {str(k): {"kits": int(v.get("kits", 1)), "auto": bool(v.get("auto"))}
                      for k, v in (doc.get("blocks") or {}).items()}
    project.parts_share = int(doc.get("parts_share", 0) or 0)
    project.cut_mode = "saw" if doc.get("cut_mode") == "saw" else "mill"
    project.saw_kerf = float(doc.get("saw_kerf", 4.0) or 4.0)
    project.bbox_check = bool(doc.get("bbox_check", True))
    project.saw_depth = int(min(5, max(1, int(doc.get("saw_depth", 3) or 3))))
    project.default_material = doc.get("default_material") or (materials[0].name if materials else "")
    project.settings = settings
    project.options = options
    tmpdir = tempfile.mkdtemp(prefix="CatNesting_proj_")
    for i, fd in enumerate(doc.get("files", [])):
        data = gzip.decompress(base64.b64decode(fd["data"]))
        d = os.path.join(tmpdir, str(i))
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, _safe_name(fd["name"]))
        with open(p, "wb") as f:
            f.write(data)
        try:
            raw = read_drawing(p)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Файл «{fd['name']}» не прочитан: {e}")
            continue
        layers = set(fd["layers"]) if fd.get("layers") is not None else None
        sf = project.add_raw(raw, layers)
        sf.blob = data
        # переводим сохранённые ключи позиций обратно в подписи деталей
        by_key = {sig_key(g.sample.signature()): g.sample.signature() for g in sf.result.groups}
        for k, v in fd.get("state", {}).items():
            if k in by_key:
                sf.state[by_key[k]] = tuple(v)
        for k, v in fd.get("mats", {}).items():
            if k in by_key:
                sf.mats[by_key[k]] = v
        for k in fd.get("removed", []):
            if k in by_key:
                sf.removed.add(by_key[k])
    for sf in project.files:
        project._build(sf)          # применить сохранённые количество, вращение, удалённые позиции

    entries = project.entries()
    layouts = doc.get("layouts")
    if layouts is None:             # проект версии 1: одна раскладка на все позиции
        layouts = {materials[0].name: {"variant": int(doc.get("variant", 0)), "layout": doc.get("layout")}}
    mresults, mvariants = {}, {}
    for name, ld in layouts.items():
        members = [i for i, (_sf, g) in enumerate(entries) if (g.material or project.default_material) == name]
        mresults[name] = _restore_layout(ld.get("layout"), entries, warnings, members)
        mvariants[name] = int(ld.get("variant", 0))
    first = next(iter(mresults.values()), [])
    return {"project": project, "settings": settings, "results": first,
            "variant": next(iter(mvariants.values()), 0), "mresults": mresults, "mvariants": mvariants,
            "materials": materials, "ui": doc.get("ui", {}), "warnings": warnings}


def _restore_layout(layout, entries, warnings, members=None) -> list:
    """members — номера позиций (в списке entries), участвовавших в раскладке материала; group_index в результате —
    номер внутри этого подсписка."""
    if not layout:
        return []
    allg = [g for _sf, g in entries]
    members = list(range(len(allg))) if members is None else members
    loc = {gi: k for k, gi in enumerate(members)}
    groups = [allg[i] for i in members]
    known = {f.name for f in dataclasses.fields(SheetSettings)}
    out = []
    for lr in layout:
        s = SheetSettings(**{k: v for k, v in lr["settings"].items() if k in known})
        sheets, bad = [], 0
        for sd in lr["sheets"]:
            sh = NestSheet(sd["index"], sd["width"], sd["height"], sd["margin"])
            sh.guides = [[str(g[0])] + [float(x) for x in g[1:]] for g in sd.get("guides", [])]
            for pd_ in sd["placed"]:
                if pd_["e"] not in loc:
                    bad += 1
                    continue
                g = allg[pd_["e"]]
                m = np.vstack([np.array(pd_["m"], float).reshape(2, 3), [0.0, 0.0, 1.0]])
                poly = apply_mat(m, g.sample.outer.polygon)
                mn, mx = poly.min(axis=0), poly.max(axis=0)
                sh.placed.append(PlacedPart(loc[pd_["e"]], g, g.sample, float(pd_["a"]), m,
                                            (float(mn[0]), float(mn[1]), float(mx[0]), float(mx[1])),
                                            bool(pd_.get("f")), bool(pd_.get("z")), bool(pd_.get("l")),
                                            int(pd_.get("g", 0))))
            sheets.append(sh)
        if bad:
            warnings.append("Часть деталей раскладки не найдена в чертежах (проект изменён).")
        unplaced = [(allg[e], n, why) for e, n, why in lr.get("unplaced", []) if e < len(allg)]
        res = NestResult(lr["strategy"], sheets, unplaced, s, lr["requested"],
                         compute_stats(sheets, s, lr["requested"]))
        res.manual_note = lr.get("manual_note")
        out.append(res)
    return out
