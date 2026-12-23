"""Автоматический режим траекторий: по контурам листа и правилам станка составляет список операций.

Порядок: сверление → пазы и выборки → внутренние контуры → внешние (с перемычками). Фрезы берутся по правилам станка
(для каждой операции — своя), а если заданная не помещается в контур, подбирается меньшая из фрез станка. Глубина — из слоя
эскиза (Z_D_H, NZ_H) или насквозь по толщине материала. Без Qt."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields

from .paths import CamPath, Loop, default_path, order_loops
from .tools import READY_KINDS, Tool

STAGES = ("drill", "pocket", "inner", "outer")
STAGE_NAME = {"drill": "Сверление", "pocket": "Пазы и выборки", "inner": "Внутренние контуры", "outer": "Внешние контуры"}


@dataclass
class AutoRules:
    drill_tool: int = 0          # номер фрезы (в станке) для сверления; 0 — подобрать по диаметру отверстия
    pocket_tool: int = 0         # для пазов и выборок; 0 — самая крупная подходящая
    inner_tool: int = 0          # для внутренних контуров
    outer_tool: int = 0          # для внешних контуров
    do_drill: bool = True
    do_pocket: bool = True
    do_inner: bool = True
    do_outer: bool = True
    outer_order: str = "anchor"  # anchor — «к самой большой детали» (дальние первыми, врезание со стороны цели); small — от малых к большим
    tabs: int = 4                # перемычек на внешний контур (0 — без перемычек)
    tab_w: float = 6.0
    tab_h: float = 3.0
    climb: bool = True           # попутное фрезерование
    replace: bool = False        # заменить траектории, которые уже есть у контуров
    all_sheets: bool = False     # применить ко всем листам раскладки, а не только к текущему

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "AutoRules":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


@dataclass
class Step:
    loop: Loop
    tool: Tool
    op: str                      # cut | pocket | drill
    stage: str
    side: str = "auto"
    tabs: int = 0
    note: str = ""
    start_xy: tuple | None = None  # точка врезания (порядок «к самой большой»)
    depth: float = 0.0           # заданная глубина (обработки из эскиза)
    allow: float = 0.0           # припуск


def _work_tools(tools: list[Tool], machine: str = "") -> list[Tool]:
    """Обычные (не фасонные) фрезы станка, по убыванию диаметра."""
    ok = [t for t in tools if t.kind in READY_KINDS and not t.is_profile and (not t.machine or not machine or t.machine == machine)]
    return sorted(ok, key=lambda t: (-t.diameter, t.number))


def _by_number(tools: list[Tool], n: int) -> Tool | None:
    return next((t for t in tools if n and t.number == n), None)


def _named_tool(tools: list[Tool], name: str, machine: str = "") -> Tool | None:
    """Фреза из библиотеки по имени (для обработок, назначенных в эскизе): сначала своего станка, потом любая."""
    c = [t for t in tools if t.name == name]
    return next((t for t in c if t.machine == machine), None) or next((t for t in c if not t.machine), None) or (c[0] if c else None)


def _edge_side(l: Loop, loops: list[Loop]) -> str:
    """Для фаски/радиуса профильной фрезой: контур, ограничивающий деталь, — снаружи; контур внутри детали (отверстие) — изнутри."""
    outers = [o for o in loops if o.part == l.part and o.kind == "outer"]
    if not outers or l.kind == "outer":
        return "out"
    big = max(o.area for o in outers)
    return "out" if l.area >= 0.97 * big else "in"


def _circularity(l: Loop) -> float:
    """1 — окружность. Площадь к площади круга с тем же периметром."""
    pts = l.pts
    per = float(sum(math.hypot(pts[(i + 1) % len(pts)][0] - pts[i][0], pts[(i + 1) % len(pts)][1] - pts[i][1]) for i in range(len(pts))))
    if per < 1e-9:
        return 0.0
    return 4.0 * math.pi * l.area / (per * per)


def stage_of(l: Loop) -> str:
    return {"drill": "drill", "pocket": "pocket", "inner": "inner", "outer": "outer"}.get(l.kind, "inner")


def _fits(l: Loop, t: Tool, op: str, th: float, side: str = "auto") -> bool:
    p = default_path(l, t, th, op=op, side=side)
    try:
        return p.contour() is not None
    except Exception:  # noqa: BLE001
        return False


def _pick_fitting(l: Loop, preferred: Tool | None, work: list[Tool], op: str, th: float) -> Tool | None:
    """Заданная фреза, если помещается в контур; иначе самая крупная из меньших фрез станка, которая помещается."""
    cands = []
    if preferred is not None:
        cands.append(preferred)
        cands += [t for t in work if t.diameter < preferred.diameter - 1e-6]
    else:
        cands = list(work)
    for t in cands:
        if t.cut_length + 1e-6 < th + t.extra_depth and l.kind != "pocket" and l.depth <= 0:
            continue                                         # режущая часть короче плиты — для сквозного реза не годится
        if _fits(l, t, op, th):
            return t
    return None


def plan(loops: list[Loop], rules: AutoRules, tools: list[Tool], thickness: float, machine: str = "",
         have: set | None = None, start=(0.0, 0.0), sheet=None) -> tuple[list[Step], list[tuple[Loop, str]]]:
    """-> (шаги в порядке обработки, пропущенные контуры с причиной)."""
    have = have or set()
    work = _work_tools(tools, machine)
    t_pocket = _by_number(work, rules.pocket_tool)
    t_inner = _by_number(work, rules.inner_tool)
    t_outer = _by_number(work, rules.outer_tool)
    t_drill = _by_number(work, rules.drill_tool)
    steps: list[Step] = []
    skipped: list[tuple[Loop, str]] = []
    for l in loops:
        if l.id in have and not rules.replace:
            continue
        if getattr(l, "back", False):
            skipped.append((l, "обратная сторона — считается вручную"))
            continue
        if l.op_tool:                                            # обработка назначена в эскизе конкретной фрезой
            t = _named_tool(tools, l.op_tool, machine)
            if t is None:
                skipped.append((l, f"фреза «{l.op_tool}» не найдена в библиотеке"))
                continue
            if l.sub == "chamfer":
                steps.append(Step(l, t, "cut", "pocket", side="on", depth=l.depth, note=f"фаска, {t.name}"))
            elif l.sub == "fillet":
                steps.append(Step(l, t, "cut", "pocket", side=_edge_side(l, loops), depth=l.depth, note=f"радиус, {t.name}"))
            elif l.sub == "relief":
                steps.append(Step(l, t, "relief", "pocket", depth=l.depth, allow=l.allowance, note=f"рельеф, {t.name}"))
            elif l.kind == "drill":
                steps.append(Step(l, t, "drill", "drill", depth=l.depth, note=f"{t.name}"))
            else:
                steps.append(Step(l, t, "pocket", "pocket", depth=l.depth, allow=l.allowance, note=f"{t.name}"))
            continue
        st = stage_of(l)
        if st == "outer":
            if not rules.do_outer:
                continue
            t = t_outer or (work[0] if work else None)
            if t is None:
                skipped.append((l, "нет фрез на станке"))
                continue
            steps.append(Step(l, t, "cut", "outer", side="out", tabs=max(0, rules.tabs)))
            continue
        if st == "pocket":
            if not rules.do_pocket:
                continue
            t = _pick_fitting(l, t_pocket, work, "pocket", thickness)
            if t is None:
                skipped.append((l, "ни одна фреза станка не помещается в паз/выборку"))
                continue
            steps.append(Step(l, t, "pocket", "pocket", note=f"Ø{t.diameter:g}"))
            continue
        # отверстия: drill (слой Z_D_H) и inner (сквозные вырезы детали)
        round_small = _circularity(l) >= 0.85 and l.size <= 40.0
        if round_small and rules.do_drill:
            pool = ([t_drill] if t_drill else []) + work
            m = next((t for t in pool if t.diameter * 0.95 <= l.size <= t.diameter * 1.05
                      and (l.depth > 0 or t.cut_length + 1e-6 >= thickness + t.extra_depth)), None)
            if m is not None:
                steps.append(Step(l, m, "drill", "drill", note=f"сверло Ø{m.diameter:g}"))
                continue
        if st == "drill":
            if not rules.do_drill:
                continue
            t = _pick_fitting(l, t_inner or t_pocket, work, "drill", thickness)
            if t is None:
                skipped.append((l, f"отверстие Ø{l.size:.1f} — нет подходящей фрезы"))
                continue
            steps.append(Step(l, t, "drill", "drill", note=f"фрезой Ø{t.diameter:g}"))
            continue
        if not rules.do_inner:
            continue
        t = _pick_fitting(l, t_inner, work, "cut", thickness)
        if t is None:
            skipped.append((l, f"внутренний контур (≈{l.size:.1f} мм): фреза не помещается"))
            continue
        steps.append(Step(l, t, "cut", "inner", side="in", note=f"Ø{t.diameter:g}"))
    return _ordered(steps, start, loops if rules.outer_order == "anchor" else None, sheet), skipped


def _ordered(steps: list[Step], start, anchor_loops=None, sheet=None) -> list[Step]:
    out: list[Step] = []
    cut_order, entries = None, {}
    if anchor_loops is not None:
        from .cutorder import plan_for_loops
        cut_order, entries, _m = plan_for_loops(anchor_loops, sheet)
    for st in STAGES:
        grp = [s for s in steps if s.stage == st]
        if not grp:
            continue
        by_loop = {s.loop.id: s for s in grp}
        if st == "outer" and cut_order:
            pos = {k: n for n, k in enumerate(cut_order)}
            for s in sorted(grp, key=lambda s: pos.get(s.loop.id, len(pos))):
                s.start_xy = entries.get(s.loop.id)
                out.append(s)
            continue
        mode = "small" if st == "outer" else "opt"
        for l in order_loops([s.loop for s in grp], mode, start):
            out.append(by_loop[l.id])
    # внутри этапа — подряд одной фрезой (меньше смен инструмента)
    res: list[Step] = []
    for st in STAGES:
        grp = [s for s in out if s.stage == st]
        seen: list = []
        for s in grp:
            if s.tool.number not in seen:
                seen.append(s.tool.number)
        for n in seen:
            res += [s for s in grp if s.tool.number == n]
    return res


def build_paths(steps: list[Step], rules: AutoRules, thickness: float) -> list[CamPath]:
    out = []
    for s in steps:
        p = default_path(s.loop, s.tool, thickness, climb=rules.climb, op=s.op, side=s.side, depth=s.depth, allowance=s.allow)
        if s.start_xy is not None:
            p.start_xy = (float(s.start_xy[0]), float(s.start_xy[1]))
        if s.stage == "outer" and s.tabs > 0:
            p.tabs, p.tab_w, p.tab_h = s.tabs, rules.tab_w, rules.tab_h
        out.append(p)
    return out


def summary(steps: list[Step], skipped: list) -> str:
    by = {}
    for s in steps:
        by.setdefault(s.stage, []).append(s)
    parts = []
    for st in STAGES:
        if st in by:
            tools = sorted({f"№{s.tool.number} Ø{s.tool.diameter:g}" for s in by[st]})
            parts.append(f"{STAGE_NAME[st]}: {len(by[st])} ({', '.join(tools)})")
    txt = "\n".join(parts) if parts else "Нечего создавать."
    if skipped:
        txt += f"\nПропущено: {len(skipped)}"
    return txt
