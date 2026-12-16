"""Единая грамматика имён слоёв: чертежи, раскладка и программа ЧПУ читают глубину и тип обработки из имени слоя.

Слои БАЗИС-Мебельщик (основа, ничего переименовывать не нужно):
  FK_16 / IK_16 / S_16     лицевая/изнаночная/торцевая сторона панели, число — толщина, мм
  Z_<диаметр>_<глубина>    отверстие: Z_8_12 — Ø8, глубина 12 (глубина = толщине — сквозное)
  NZ_<глубина>             паз / выборка неполной глубины: NZ_8 — глубина 8; NZ_4_4 — глубина 4,4 (точка записана «_»)
  VO_<глубина>             выборка по области (прямоугольник и т.п.): то же, что NZ_<глубина>
Наши дополнения (синонимы и расширения):
  DRILL_<d>_D<глубина>     то же, что Z_<d>_<глубина>
  POCKET_D<глубина>        то же, что NZ_<глубина> (выборка площади)
  CUT_OUTER / CUT_INNER    внешний / внутренний контур, рез насквозь
  ENGRAVE                  гравировка, SHEET — контур листа
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_N = r"(\d+(?:[.,]\d+)?)"


def _f(s: str) -> float:
    return float(s.replace(",", "."))


@dataclass
class LayerOp:
    kind: str            # panel | cut_outer | cut_inner | drill | pocket | engrave | sheet | other
    diameter: float = 0.0   # для drill (0 — по размеру контура)
    depth: float = 0.0      # 0 — насквозь / по толщине
    thickness: float = 0.0  # для panel

    @property
    def through(self) -> bool:
        return self.depth <= 0


def parse_layer(name: str) -> LayerOp:
    n = (name or "").strip()
    u = n.upper()
    m = re.match(rf"^(?:FK|IK|S)[_\-\s]{_N}$", u)
    if m:
        return LayerOp("panel", thickness=_f(m.group(1)))
    # БАЗИС пишет десятичную точку подчёркиванием: Z_4_2_2 = Ø4,2 глубина 2; NZ_4_4 = глубина 4,4
    m = re.match(r"^Z[_\-\s](\d+)[_\-\s](\d)[_\-\s](\d+(?:[.,]\d+)?)$", u)
    if m:
        return LayerOp("drill", diameter=_f(f"{m.group(1)}.{m.group(2)}"), depth=_f(m.group(3)))
    m = re.match(r"^Z[_\-\s](\d+(?:[.,]\d+)?)[_\-\s](\d+)[_\-\s](\d)$", u)
    if m:
        return LayerOp("drill", diameter=_f(m.group(1)), depth=_f(f"{m.group(2)}.{m.group(3)}"))
    m = re.match(r"^(?:NZ|VO)[_\-\s](\d+)[_\-\s](\d)$", u)
    if m:
        return LayerOp("pocket", depth=_f(f"{m.group(1)}.{m.group(2)}"))
    m = re.match(rf"^Z[_\-\s]{_N}[_\-\s]{_N}$", u) or re.match(rf"^DRILL[_\-\s]{_N}[_\-\s]D{_N}$", u)
    if m:
        return LayerOp("drill", diameter=_f(m.group(1)), depth=_f(m.group(2)))
    m = re.match(rf"^DRILL[_\-\s]{_N}$", u)
    if m:
        return LayerOp("drill", diameter=_f(m.group(1)))
    m = re.match(rf"^(?:NZ|VO)[_\-\s]{_N}$", u) or re.match(rf"^POCKET[_\-\s]D{_N}$", u)
    if m:
        return LayerOp("pocket", depth=_f(m.group(1)))
    if u == "POCKET":
        return LayerOp("pocket")
    return LayerOp({"CUT_OUTER": "cut_outer", "CUT_INNER": "cut_inner", "ENGRAVE": "engrave", "SHEET": "sheet"}.get(u, "other"))
