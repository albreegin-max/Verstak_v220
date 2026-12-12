"""Спецификация «Детали для раскроя» из БАЗИС-Мебельщик (.xls / .xlsx / .csv): материал, толщина, размеры, количество,
ориентация текстуры, паз и кромка по сторонам (L1, L2 — по длине; W1, W2 — по ширине)."""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, field


@dataclass
class SpecRow:
    cut: bool = True
    material_type: str = ""
    material: str = ""
    article: str = ""
    thickness: float = 0.0
    position: str = ""
    name: str = ""
    length: float = 0.0          # длина готовая, мм
    width: float = 0.0           # ширина готовая, мм
    qty: int = 1
    orient: str = ""
    groove: str = ""
    edges: dict = field(default_factory=dict)    # {"L1": (название, обозначение, толщина), "L2": ..., "W1": ..., "W2": ...}
    comment: str = ""

    @property
    def title(self) -> str:
        return f"{self.name or ('поз. ' + self.position)} {self.length:g}×{self.width:g}"

    def has_edge(self, key: str) -> bool:
        e = self.edges.get(key)
        return bool(e and (e[0] or e[2] > 0))


def _num(v) -> float:
    try:
        return float(str(v).replace(",", ".").replace("\xa0", "").strip() or 0)
    except ValueError:
        return 0.0


def _read_table(path: str) -> list[list]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xls":
        import xlrd
        wb = xlrd.open_workbook(path, logfile=open(os.devnull, "w"))
        sh = wb.sheet_by_index(0)
        return [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
        return [["" if v is None else v for v in row] for row in ws.iter_rows(values_only=True)]
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    dialect = csv.Sniffer().sniff(text[:2000], delimiters=";,\t")
    return [row for row in csv.reader(text.splitlines(), dialect)]


def read_spec(path: str) -> list[SpecRow]:
    table = _read_table(path)
    head_i = next((i for i, r in enumerate(table) if any(str(c).strip() == "Длина готовая" for c in r)), None)
    if head_i is None:
        raise ValueError("Не нашёл заголовок «Длина готовая»: это не таблица «Детали для раскроя» из БАЗИС.")
    head = [str(c).strip() for c in table[head_i]]

    def col(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return -1

    c = {k: col(*v) for k, v in {
        "cut": ("Кроить",), "mtype": ("Тип материала",), "mat": ("Материал",), "art": ("Артикул материала",),
        "th": ("Толщина",), "pos": ("Позиция",), "name": ("Наименования", "Наименование"), "len": ("Длина готовая",),
        "wid": ("Ширина готовая",), "qty": ("Кол-во", "Количество"), "ori": ("Ориентация",), "groove": ("Паз",),
        "cm": ("Комментарий",)}.items()}
    rows = []
    for r in table[head_i + 1:]:
        def get(k):
            i = c[k]
            return r[i] if 0 <= i < len(r) else ""
        if not str(get("len")).strip():
            continue
        row = SpecRow(cut=str(get("cut")).strip().lower() in ("да", "yes", "1", "true", ""),
                      material_type=str(get("mtype")).strip(), material=str(get("mat")).strip(),
                      article=str(get("art")).strip().rstrip(".0") if isinstance(get("art"), float) else str(get("art")).strip(),
                      thickness=_num(get("th")), position=str(get("pos")).strip().rstrip(".0") if isinstance(get("pos"), float)
                      else str(get("pos")).strip(),
                      name=str(get("name")).strip(), length=_num(get("len")), width=_num(get("wid")),
                      qty=max(0, int(_num(get("qty")) or 1)), orient=str(get("ori")).strip(),
                      groove=str(get("groove")).strip(), comment=str(get("cm")).strip())
        for key in ("L1", "L2", "W1", "W2"):
            ni, mi, ti = (head.index(f"{key} - {s}") if f"{key} - {s}" in head else -1 for s in ("Наим.", "Обозн.", "Толщина"))
            row.edges[key] = (str(r[ni]).strip() if 0 <= ni < len(r) else "", str(r[mi]).strip() if 0 <= mi < len(r) else "",
                              _num(r[ti]) if 0 <= ti < len(r) else 0.0)
        rows.append(row)
    return rows


def edges_for(width: float, height: float, row: SpecRow) -> tuple:
    """Кромка (сверху, снизу, слева, справа) по рамке детали в чертеже (width — по X, height — по Y).

    Принято: длина детали — вдоль большей стороны чертежа (у квадрата — вдоль X); L1 — нижняя/левая сторона, L2 — верхняя/правая
    (по длине), W1 — левая/нижняя, W2 — правая/верхняя (по ширине)."""
    h = row.has_edge
    if width >= height:
        return (h("L2"), h("L1"), h("W1"), h("W2"))
    return (h("W2"), h("W1"), h("L1"), h("L2"))


def match_rows(groups, rows):
    """Сопоставляет строки спецификации позициям чертежей по размеру (и толщине слоя, если она известна).
    -> ([(строка, позиция)], [строки без пары])"""
    free = list(groups)
    pairs, lost = [], []
    for row in rows:
        want = sorted((row.length, row.width))
        cand = [g for g in free if abs(sorted((g.width, g.height))[0] - want[0]) <= 1.0
                and abs(sorted((g.width, g.height))[1] - want[1]) <= 1.0]
        if len(cand) > 1 and row.thickness > 0:
            by_t = [g for g in cand if g.thickness and abs(g.thickness - row.thickness) < 0.01]
            cand = by_t or cand
        if cand:
            pairs.append((row, cand[0]))
            free.remove(cand[0])
        else:
            lost.append(row)
    return pairs, lost
