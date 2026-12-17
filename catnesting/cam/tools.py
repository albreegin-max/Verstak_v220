"""База фрез «Верстака»: создание, правка, удаление, группы (как в ArtCAM). Хранится в JSON. Подачи — в мм/мин внутри, в интерфейсе — м/мин."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

KINDS = {"straight": "Прямая", "spiral_up": "Спиральная позитивная", "spiral_down": "Спиральная негативная",
         "compression": "Компрессионная", "diamond_corn": "Алмазная «кукуруза»",
         "profile": "Фасонная (в разработке)", "combo": "Комбинированная (в разработке)", "custom": "Своя (в разработке)"}
READY_KINDS = ("straight", "spiral_up", "spiral_down", "compression", "diamond_corn")   # остальные — задел на будущее
PLUNGE = {"direct": "Прямое врезание", "ramp": "Наклоном зигзагом", "helix": "По спирали (для отверстий)"}
MAT_GROUPS = ["ЛДСП", "МДФ", "Фанера", "ХДФ", "Массив", "Пластик"]


@dataclass
class Tool:
    name: str = "Фреза 8 мм"
    group: str = "Концевые"                 # группа в базе (как в ArtCAM)
    kind: str = "straight"                  # KINDS
    diameter: float = 8.0
    cut_length: float = 25.0                # рабочая длина, мм
    first_pass: float = 0.0                 # глубина первого прохода, мм (0 — выкл.); в траектории можно переопределить
    last_pass: float = 1.0                  # толщина последнего (чистового) прохода, мм (0 — выкл.)
    step_z: float = 10.0                    # глубина за один проход
    step_over: float = 6.0                  # шаг при выборке площади, мм
    extra_depth: float = 0.2                # заглубление ниже материала (16 → 16.2)
    machine: str = ""                       # станок, которому принадлежит фреза (у каждого свой набор и номера); пусто — любой
    number: int = 1                         # номер инструмента в станке
    rpm: float = 18000
    feed: float = 12000.0                   # мм/мин (в интерфейсе — м/мин)
    plunge_feed: float = 12000.0            # мм/мин
    plunge: str = "ramp"                    # PLUNGE
    ramp_angle: float = 60.0
    ramp_len: float = 10.0                  # длина наклонного входа вдоль контура, мм (малые контуры — спираль)
    clockwise: bool = False                 # направление вращения/обхода: False — против часовой (встречное)
    materials: list = field(default_factory=lambda: ["ЛДСП", "МДФ", "Фанера"])   # группы материалов для авто/полуавто

    @property
    def title(self) -> str:
        return f"№{self.number}  {self.name}  Ø{self.diameter:g}"

    @staticmethod
    def from_dict(d: dict) -> "Tool":
        names = {f.name for f in fields(Tool)}
        if isinstance(d.get("plunge_feed"), str):                 # фреза, сохранённая версиями 0.2x–0.42 со сдвигом полей: чиним
            d = dict(d)
            d.update(number=1, rpm=d.get("number", 18000), feed=d.get("rpm", 12000), plunge_feed=d.get("feed", 12000),
                     plunge=d["plunge_feed"], ramp_angle=d.get("plunge", 60.0), clockwise=d.get("ramp_angle", False),
                     materials=d.get("clockwise") if isinstance(d.get("clockwise"), list) else ["ЛДСП", "МДФ", "Фанера"])
        t = Tool(**{k: v for k, v in d.items() if k in names})
        if t.kind not in KINDS:
            t.kind = "straight"
        if t.plunge not in PLUNGE:
            t.plunge = "ramp"
        return t


def tools_path() -> str:
    return os.path.join(os.path.expanduser("~"), "Documents", "CatNesting", "tools", "tools.json")


def groups_path() -> str:
    return os.path.join(os.path.dirname(tools_path()), "groups.json")


def load_groups(tools: list[Tool] | None = None) -> list[str]:
    """Группы фрез: сохранённый список + группы, которые уже есть у фрез."""
    g: list[str] = []
    try:
        with open(groups_path(), encoding="utf-8") as f:
            g = [str(x) for x in json.load(f)]
    except (OSError, ValueError, TypeError):
        pass
    for t in tools or []:
        if t.group and t.group not in g:
            g.append(t.group)
    return g or ["Концевые"]


def save_groups(groups: list[str]):
    os.makedirs(os.path.dirname(groups_path()), exist_ok=True)
    with open(groups_path(), "w", encoding="utf-8") as f:
        json.dump(groups, f, ensure_ascii=False, indent=2)


def default_tools() -> list[Tool]:
    return [Tool("8мм АКУЛА (прямая)", "Концевые", "straight", 8, 32, 10, 6, 0.2, number=1, rpm=18000, feed=12000, plunge_feed=12000),
            Tool("4мм компрессионная", "Концевые", "compression", 4, 22, 8, 3, 0.2, number=2, rpm=18000, feed=6000, plunge_feed=3000),
            Tool("6мм прямая", "Концевые", "straight", 6, 25, 8, 4.5, 0.2, number=3, rpm=18000, feed=9000, plunge_feed=4000)]


def load_tools(path: str | None = None) -> list[Tool]:
    path = path or tools_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        out = [Tool.from_dict(d) for d in data]
        if out:
            return out
    except (OSError, ValueError, TypeError):
        pass
    out = default_tools()
    try:
        save_tools(out, path)
    except OSError:
        pass
    return out


def save_tools(tools: list[Tool], path: str | None = None):
    path = path or tools_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump([asdict(t) for t in tools], f, ensure_ascii=False, indent=2)


def suggest_tools(tools: list[Tool], diameter: float, thickness: float, material_group: str = "", machine: str = "") -> list[Tool]:
    """Фрезы, которые подходят: диаметр не больше заданного и режущая часть не короче толщины плиты (с запасом на заглубление);
    сначала самые подходящие — крупнее диаметром (быстрее и жёстче)."""
    ok = []
    for t in tools:
        if machine and t.machine and t.machine != machine:
            continue
        if t.kind not in READY_KINDS:
            continue
        if diameter > 0 and t.diameter > diameter + 1e-6:
            continue
        if t.cut_length + 1e-6 < thickness + t.extra_depth:
            continue
        if material_group and t.materials and material_group not in t.materials:
            continue
        ok.append(t)
    return sorted(ok, key=lambda t: (-t.diameter, t.number))


def tool_warnings(t: Tool, diameter: float, thickness: float) -> list[str]:
    """Предупреждения для ручного режима («не тот тип, режущая часть короче — вы уверены?»)."""
    w = []
    if t.cut_length + 1e-6 < thickness + t.extra_depth:
        w.append(f"Режущая часть {t.cut_length:g} мм короче толщины плиты {thickness:g} мм (+{t.extra_depth:g}).")
    if diameter > 0 and t.diameter > diameter + 1e-6:
        w.append(f"Диаметр фрезы {t.diameter:g} мм больше заданного в раскладке ({diameter:g} мм): детали могут быть повреждены.")
    return w
