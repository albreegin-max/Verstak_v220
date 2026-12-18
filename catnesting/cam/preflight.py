"""Предполётные проверки программы ЧПУ. Всё — предупреждения (ничего не блокирует): решает оператор."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .paths import path_warnings


@dataclass
class Issue:
    k: int            # индекс траектории в списке листа (-1 — относится ко всей программе)
    name: str
    text: str


def _field_box(machine, W, H):
    if machine is None or getattr(machine, "kind", "router") != "router":
        return None
    return machine.table_geometry(W, H)[0]


def check(paths: list, machine=None, W: float = 0.0, H: float = 0.0, outside_parts=()) -> list[Issue]:
    out: list[Issue] = []
    on = [(k, p) for k, p in enumerate(paths) if p.enabled]
    if not on:
        out.append(Issue(-1, "Программа", "Нет включённых траекторий."))
        return out
    box = _field_box(machine, W, H) if W > 0 and H > 0 else None
    seen: dict = {}
    nums: dict = {}
    for k, p in on:
        def add(t, k=k, p=p):
            out.append(Issue(k, p.name, t))
        if p.loop.part in outside_parts:
            add("Деталь выходит за границы листа — траектория в программу не попадёт.")
            continue
        for w in path_warnings(p):
            if p.name in w and w.startswith("«"):
                add(w.split("»:", 1)[-1].strip() if "»:" in w else w)
            else:
                add(w)
        d = p.depth
        if p.depth_value > 0 and p.depth_value > p.thickness + 1e-6:
            add(f"Глубина {p.depth_value:g} мм больше толщины плиты {p.thickness:g} мм — фреза уйдёт в стол.")
        if p.depth_value <= 0 and p.extra <= 0:
            add("Доп. глубина 0 — деталь может не прорезаться насквозь.")
        if p.depth_value <= 0 and p.extra > 2:
            add(f"Доп. глубина {p.extra:g} мм велика — риск порезать подложку.")
        cl = p.tool.cut_len_calc if p.tool.is_profile else p.tool.cut_length
        if cl + 1e-6 < d:
            add(f"Режущая часть фрезы {cl:g} мм короче глубины {d:g} мм.")
        if p.tool.is_profile and p.depth_value <= 0:
            add("Фасонная фреза режет на полную толщину плиты — задайте глубину траектории (фаска, профиль).")
        hz = float(getattr(machine, "home_z", 0) or 0) if machine is not None else 0.0
        if hz > 0 and p.thickness >= hz:
            add(f"Толщина {p.thickness:g} мм не меньше безопасной высоты Z {hz:g} мм — фреза будет ездить по материалу. Увеличьте безопасную высоту в «Станки…».")
        if (p.feed or p.tool.feed) <= 0 or (p.plunge_feed or p.tool.plunge_feed) <= 0:
            add("Подача равна нулю.")
        if p.tool.rpm <= 0:
            add("Обороты шпинделя равны нулю.")
        if p.op == "drill" and p.loop.size + 1e-6 < p.tool.diameter:
            add(f"Отверстие Ø{p.loop.size:g} меньше фрезы Ø{p.tool.diameter:g}.")
        if p.op == "cut" and p.real_side == "in" and p.loop.kind == "inner" and p.contour() is None:
            pass                                                     # «не помещается» уже сообщено выше
        key = (p.loop.sheet, p.loop.id, p.op)
        if key in seen:
            add(f"Дублирует траекторию «{paths[seen[key]].name}» — контур будет вырезан дважды.")
        else:
            seen[key] = k
        nums.setdefault(p.tool.number, {}).setdefault((p.tool.name, p.tool.diameter), []).append(k)
        if box is not None:
            try:
                rings = p.contours() or []
            except Exception:
                rings = []
            if rings:
                pts = np.vstack(rings)
                r = p.tool.diameter / 2
                x0, y0, x1, y1 = box
                if pts[:, 0].min() - r < x0 - 0.5 or pts[:, 1].min() - r < y0 - 0.5 or pts[:, 0].max() + r > x1 + 0.5 or pts[:, 1].max() + r > y1 + 0.5:
                    add("Траектория выходит за рабочее поле станка.")
    for num, variants in nums.items():
        if len(variants) > 1:
            names = "; ".join(f"{n} Ø{dd:g}" for (n, dd) in variants)
            out.append(Issue(-1, "Инструмент", f"Один номер T{num} у разных фрез ({names}) — станок возьмёт не ту."))
    return out


def problem_set(issues: list[Issue]) -> set[int]:
    return {i.k for i in issues if i.k >= 0}


def format_issues(issues: list[Issue], limit: int = 40) -> str:
    lines = [f"• «{i.name}»: {i.text}" if i.k >= 0 else f"• {i.text}" for i in issues[:limit]]
    if len(issues) > limit:
        lines.append(f"… и ещё {len(issues) - limit}")
    return "\n".join(lines)
