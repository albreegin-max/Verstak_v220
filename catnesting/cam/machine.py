"""Станок: ориентация стола, начало координат, привязка Z, пост-процессор. Хранится как пресет (JSON) — настроил один раз."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

ORIGINS = {"bl": "Левый нижний угол", "br": "Правый нижний угол", "tl": "Левый верхний угол",
           "tr": "Правый верхний угол", "c": "Центр стола"}
Z_REFS = {"material": "От поверхности материала", "table": "От стола"}
ORIENT = {"h": "Горизонтальная (длинная сторона по X)", "v": "Вертикальная (длинная сторона по Y)"}


@dataclass
class Machine:
    name: str = "Новый станок"
    orientation: str = "h"        # h | v
    origin: str = "bl"            # bl | br | tl | tr | c
    z_ref: str = "material"       # material | table
    table_x: float = 2800.0       # размер рабочего поля по X, мм
    table_y: float = 2100.0       # по Y, мм
    post: str = ""                # имя файла пост-процессора (.con); пусто — спросить при экспорте
    home_z: float = 50.0
    clearance: float = 5.0
    notes: str = ""
    kind: str = "router"          # router — фрезерный станок с ЧПУ; saw_center — пильный центр
    invert_y: bool = False        # Y отрицательный от начала (Delta/Базис: начало слева-сверху, Y уходит в минус)
    park: bool = False            # после программы ехать в заданную позицию (иначе стоит там, где закончил)
    park_x: float = 0.0           # координаты этой позиции в системе станка, мм
    park_y: float = 0.0
    park_z: float = 50.0          # высота шпинделя в этой позиции (ось Z), мм

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Machine":
        names = {f.name for f in fields(Machine)}
        m = Machine(**{k: v for k, v in d.items() if k in names})
        if m.orientation not in ORIENT:
            m.orientation = "h"
        if m.origin not in ORIGINS:
            m.origin = "bl"
        if m.z_ref not in Z_REFS:
            m.z_ref = "material"
        return m

    def rotated(self, sheet_w: float, sheet_h: float) -> bool:
        """Надо ли повернуть лист на 90°: длинная сторона листа ложится вдоль длинной оси стола
        (горизонтальный стол — вдоль X, вертикальный — вдоль Y). Лист можно задать любой стороной — подстроимся."""
        if self.orientation == "v":
            return sheet_w > sheet_h
        return sheet_h > sheet_w

    def rot_cw(self) -> bool:
        """Направление поворота листа: горизонтальный стол — по часовой (вертикальный лист ложится набок, старт слева-сверху),
        вертикальный — против часовой (для листов, заданных горизонтально)."""
        return self.orientation == "h"

    def sheet_fits(self, sheet_w: float, sheet_h: float) -> bool:
        """Помещается ли лист в рабочее поле станка (в вертикальной ориентации лист повёрнут на 90°)."""
        wr, hr = (sheet_h, sheet_w) if self.rotated(sheet_w, sheet_h) else (sheet_w, sheet_h)
        return self.table_x >= wr - 0.5 and self.table_y >= hr - 0.5

    def table_geometry(self, sheet_w: float, sheet_h: float):
        return _table_geometry(self, sheet_w, sheet_h)

    def to_machine_xy(self, x: float, y: float, sheet_w: float, sheet_h: float) -> tuple[float, float]:
        """Координаты точки листа (начало слева-внизу, X вдоль длины листа) → координаты станка с учётом ориентации стола и начала отсчёта.
        Лист кладётся по горизонтальному столу длинной стороной вдоль X; при вертикальной ориентации оси меняются местами
        (поворот на 90° против часовой, как лист лежит на столе Filato)."""
        if self.rotated(sheet_w, sheet_h):
            if self.rot_cw():
                x, y, sheet_w, sheet_h = y, sheet_w - x, sheet_h, sheet_w
            else:
                x, y, sheet_w, sheet_h = sheet_h - y, x, sheet_h, sheet_w
        if self.origin in ("br", "tr"):
            x = sheet_w - x
        if self.origin in ("tl", "tr"):
            y = sheet_h - y
        if self.origin == "c":
            x, y = x - sheet_w / 2, y - sheet_h / 2
        if self.invert_y:
            y = -y
        return x, y


def _table_geometry(m: "Machine", W: float, H: float):
    """Рабочее поле станка и его начало координат в координатах листа (начало слева-внизу, X вдоль длины листа).
    -> (x0, y0, x1, y1), (ox, oy), (ex, ey) — единичные направления осей станка X и Y."""
    v = m.rotated(W, H)
    Wr, Hr = (H, W) if v else (W, H)
    TX, TY = m.table_x, m.table_y
    o = m.origin
    if o == "c":
        rx0, rx1, ry0, ry1 = Wr / 2 - TX / 2, Wr / 2 + TX / 2, Hr / 2 - TY / 2, Hr / 2 + TY / 2
        org, dx, dy = (Wr / 2, Hr / 2), 1, 1
    else:
        right, top = o in ("br", "tr"), o in ("tl", "tr")
        rx0, rx1 = (Wr - TX, Wr) if right else (0, TX)
        ry0, ry1 = (Hr - TY, Hr) if top else (0, TY)
        org = (Wr if right else 0, Hr if top else 0)
        dx, dy = (-1 if right else 1), (-1 if top else 1)

    cw = v and m.rot_cw()

    def back(x, y):
        if not v:
            return (x, y)
        return (W - y, x) if cw else (y, H - x)

    pts = [back(rx0, ry0), back(rx1, ry0), back(rx1, ry1), back(rx0, ry1)]
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    ox, oy = back(*org)
    ex = tuple(a - b for a, b in zip(back(org[0] + dx, org[1]), (ox, oy)))
    ey = tuple(a - b for a, b in zip(back(org[0], org[1] + dy), (ox, oy)))
    if m.invert_y:
        ey = (-ey[0], -ey[1])
    return (min(xs), min(ys), max(xs), max(ys)), (ox, oy), (ex, ey)


def presets_dir() -> str:
    d = os.path.join(os.path.expanduser("~"), "Documents", "CatNesting", "machines")
    return d


def default_machines() -> list[Machine]:
    return [Machine("KDT 2710", "h", "tl", "material", 2800, 2100, post="KDT-Delta-MM-Arcs-ATC.con", invert_y=True,
                    notes="Delta/WoodSystem: начало слева-сверху, Y в минус (как в Базис)."),
            Machine("Filato Optima", "v", "bl", "table", 2100, 2800, post="vanguard.con",
                    notes="Syntec: Z=0 на столе, поверхность плиты = толщина."),
            Machine("Пильный центр", "h", "bl", "material", 3800, 2200, kind="saw_center",
                    notes="Заготовка под пильный центр: параметры и формат программы пока не заданы (см. ТЗ).")]


def save_machine(m: Machine, folder: str | None = None) -> str:
    folder = folder or presets_dir()
    os.makedirs(folder, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in " ._-" else "_" for c in m.name).strip() or "machine"
    path = os.path.join(folder, safe + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(m.to_dict(), f, ensure_ascii=False, indent=2)
    return path


def delete_machine(name: str, folder: str | None = None) -> bool:
    found = [p for p, m in _scan(folder or presets_dir()) if m.name == name]
    for p in found:
        os.remove(p)
    return bool(found)


def _scan(folder: str):
    if not os.path.isdir(folder):
        return
    for fn in sorted(os.listdir(folder)):
        if fn.lower().endswith(".json"):
            p = os.path.join(folder, fn)
            try:
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
                m = Machine.from_dict(data)
            except Exception:  # noqa: BLE001
                continue
            yield p, m          # файл уже закрыт: на Windows открытый файл нельзя удалить


def load_machines(folder: str | None = None) -> list[Machine]:
    """Сохранённые пользователем станки; если папка пуста — два стартовых пресета (создаются на диске)."""
    folder = folder or presets_dir()
    out = [m for _, m in _scan(folder)]
    marker = os.path.join(folder, ".saw_center_seeded")
    if out and not os.path.exists(marker) and not any(m.kind == "saw_center" for m in out):
        sc = [m for m in default_machines() if m.kind == "saw_center"][0]      # один раз добавляем пильный центр
        try:
            save_machine(sc, folder)
            open(marker, "w").close()
        except OSError:
            pass
        out.append(sc)
    if not out:
        out = default_machines()
        for m in out:
            try:
                save_machine(m, folder)
            except OSError:
                pass
    return out
