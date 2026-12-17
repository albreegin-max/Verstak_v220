"""Материалы: списки (группы) плитных материалов; у каждого свой размер листа, отступы и текстура."""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field

from .project import SheetSettings


@dataclass
class Material:
    name: str
    group: str = "ЛДСП"
    width: float = 2800.0        # длина листа, мм
    height: float = 2070.0       # ширина листа, мм
    margin: float = 10.0         # отступ от края, мм
    gap: float = 5.0             # расстояние между деталями, мм
    tool_diameter: float = 0.0   # диаметр фрезы, мм
    count: int = 0               # лимит листов (0 — сколько потребуется; для комплектов — 10 по умолчанию)
    texture_vertical: bool = False   # текстура вдоль ширины листа
    origin: str = "bl"              # угол листа, от которого укладываются детали (bl/br/tl/tr)
    color: str = "#f2f2ee"
    texture: str = "plain"       # plain / wood / plywood / mdf / hdf / image
    image_b64: str = ""          # своя картинка (уменьшенная), если texture == "image"
    thickness: float = 0.0       # толщина, мм (0 — не задана); по ней материал подбирается из слоя БАЗИС (FK_16 → 16)

    def settings(self, base: SheetSettings) -> SheetSettings:
        """Настройки раскладки: общие (алгоритм, текстура, комплекты) из base, лист и отступы — этого материала."""
        return dataclasses.replace(base, width=self.width, height=self.height, margin=self.margin, gap=self.gap,
                                   tool_diameter=self.tool_diameter, count=self.count,
                                   texture_vertical=self.texture_vertical, origin=self.origin)

    @property
    def eff_thickness(self) -> float:
        """Заданная толщина, а если не задана — число в конце названия («ЛДСП Белый 16» → 16)."""
        if self.thickness > 0:
            return self.thickness
        import re
        mm = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:мм)?$", self.name.strip())
        return float(mm.group(1).replace(",", ".")) if mm else 0.0

    @property
    def title(self) -> str:
        return f"{self.name} · {self.width:.0f}×{self.height:.0f}"


class Library:
    """Группы материалов: {имя группы: [материалы]}; имена материалов уникальны во всей библиотеке."""

    def __init__(self, groups: dict | None = None):
        self.groups: dict[str, list[Material]] = groups if groups is not None else {}

    def all(self) -> list[Material]:
        return [m for ms in self.groups.values() for m in ms]

    def find(self, name: str) -> Material | None:
        for m in self.all():
            if m.name == name:
                return m
        return None

    def first(self) -> Material | None:
        a = self.all()
        return a[0] if a else None

    def unique_name(self, base: str) -> str:
        names = {m.name for m in self.all()}
        if base not in names:
            return base
        n = 2
        while f"{base} ({n})" in names:
            n += 1
        return f"{base} ({n})"

    def add(self, m: Material):
        self.groups.setdefault(m.group, []).append(m)

    def remove(self, name: str):
        for g, ms in list(self.groups.items()):
            self.groups[g] = [m for m in ms if m.name != name]

    def merge(self, mats: list[Material]):
        """Добавляет материалы из проекта, которых нет в библиотеке (существующие не трогаем)."""
        for m in mats:
            if self.find(m.name) is None:
                self.add(dataclasses.replace(m))

    def to_json(self) -> str:
        return json.dumps({"v": 3, "groups": {g: [dataclasses.asdict(m) for m in ms] for g, ms in self.groups.items()}},
                          ensure_ascii=False)

    @staticmethod
    def from_json(text: str) -> "Library":
        lib = Library()
        names = {f.name for f in dataclasses.fields(Material)}
        data = json.loads(text)
        old = int(data.get("v", 1)) < 3          # старые библиотеки хранили угол «bl» по умолчанию: раскладка всегда вертикальная, старт слева-снизу
        for g, ms in data.get("groups", {}).items():
            lib.groups[g] = []
            for d in ms:
                m = Material(**{k: v for k, v in d.items() if k in names})
                if old:
                    m.origin = "bl"
                lib.groups[g].append(m)
        return lib


def default_library() -> Library:
    """Заготовки: размеры листов типовые — подставьте свои в «Материалы → Списки материалов»."""
    L = Library()
    for name, color, tex in (("ЛДСП Белый 16", "#f4f4f0", "plain"), ("ЛДСП Серый 16", "#9a9da1", "plain"),
                             ("ЛДСП Графит 16", "#3b3d40", "plain"), ("ЛДСП Дуб светлый 16", "#d8b98a", "wood"),
                             ("ЛДСП Венге 16", "#4a3226", "wood")):
        L.add(Material(name, "ЛДСП", 2800, 2070, 10, 5, 0, 0, False, color, tex))
    for name, color, w, h in (("МДФ 10", "#b79468", 2800, 2070), ("МДФ 16", "#b08d5f", 2800, 2070),
                              ("МДФ 19", "#ab885a", 2800, 2070)):
        L.add(Material(name, "МДФ", w, h, 10, 6, 0, 0, False, color, "mdf"))
    for name, color, w, h in (("Фанера берёза 6", "#e1c391", 1525, 1525), ("Фанера берёза 12", "#dcbb86", 1525, 1525),
                              ("Фанера берёза 18", "#d8b57f", 2440, 1220)):
        L.add(Material(name, "Фанера", w, h, 10, 6, 0, 0, False, color, "plywood"))
    for name, color in (("ХДФ белый 3", "#ece9e2"), ("ХДФ 3", "#6b4a30")):
        L.add(Material(name, "ХДФ", 2800, 2070, 5, 4, 0, 0, False, color, "plain" if "белый" in name else "hdf"))
    for m in L.all():
        m.thickness = m.eff_thickness
    return L
