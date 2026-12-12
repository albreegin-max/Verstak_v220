"""Чтение базы инструмента ArtCAM (.tdb): группы, фрезы, диаметр, шаг по Z, обороты, подачи.

Формат — сериализация MFC; читаем по признакам (строка Unicode, затем число-диаметр, шаг по Z, строка-примечание,
шаг, обороты, подачи). Что не распознано — пропускается. Подачи в файле хранятся в м/мин (малые значения)
или мм/с (большие) — приводятся к мм/мин по эвристике."""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass


@dataclass
class ToolRec:
    group: str
    name: str
    diameter: float
    step_z: float
    rpm: float
    feed: float        # мм/мин
    plunge: float      # мм/мин

    @property
    def title(self) -> str:
        return f"{self.name}  Ø{self.diameter:g}"


def _cstr(d: bytes, i: int):
    if d[i:i + 3] != b"\xff\xfe\xff":
        return None
    n = d[i + 3]
    if n == 0xFF:
        return None
    try:
        return d[i + 4:i + 4 + 2 * n].decode("utf-16le"), i + 4 + 2 * n
    except UnicodeDecodeError:
        return None


def _mm_min(v: float) -> float:
    if v <= 60:
        return v * 1000.0            # м/мин
    return v * 60.0 if v <= 1000 else v      # мм/с или уже мм/мин


def parse_tdb(path: str) -> list[ToolRec]:
    d = open(path, "rb").read()
    out: list[ToolRec] = []
    group = ""
    seen = set()
    for m in re.finditer(rb"\xff\xfe\xff", d):
        r = _cstr(d, m.start())
        if not r or not r[0]:
            continue
        name, e = r
        try:
            dia, sz = struct.unpack("<dd", d[e + 4:e + 20])
            r2 = _cstr(d, e + 20)
            if r2 is None:
                raise ValueError
            e2 = r2[1]
            rpm, feed, plunge = struct.unpack("<ddd", d[e2 + 8:e2 + 32])
        except (struct.error, ValueError):
            continue
        if name == "Нет информации":
            continue
        if 0.05 < dia < 200 and 500 <= rpm <= 80000 and 0 < feed < 100000:
            key = (group, name, dia, rpm)
            if key in seen:
                continue
            seen.add(key)
            out.append(ToolRec(group, name.strip(), dia, sz, rpm, _mm_min(feed), _mm_min(plunge)))
        else:
            tail = d[e:e + 14]
            k = tail.find(b"\xff\xfe\xff")
            if k >= 0:
                nx = _cstr(d, e + k)
                if nx and nx[0] == "Нет информации":
                    group = name
    return out
