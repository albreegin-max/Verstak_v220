"""База фрез «Верстака»: создание, правка, удаление, группы (как в ArtCAM). Хранится в JSON. Подачи — в мм/мин внутри, в интерфейсе — м/мин."""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field, fields

KINDS = {"straight": "Прямая", "spiral_up": "Спиральная позитивная", "spiral_down": "Спиральная негативная",
         "compression": "Компрессионная", "diamond_corn": "Алмазная «кукуруза»",
         "v_bit": "V-образная", "roundover": "Радиусная кромочная (устар.)", "ball": "Сферическая",
         "profile": "Фасонная (в разработке)", "combo": "Комбинированная (в разработке)", "custom": "Фасонная (профиль из DXF)"}
PROFILE_KINDS = ("v_bit", "roundover", "ball", "custom")                                           # фасонные: профиль режущей части не прямоугольный
READY_KINDS = ("straight", "spiral_up", "spiral_down", "compression", "diamond_corn") + PROFILE_KINDS   # остальные — задел на будущее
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
    angle: float = 90.0                     # V-образная: полный угол при вершине, °
    arc_r: float = 6.0                      # фасонная: радиус дуги, мм
    inner_d: float = 4.0                    # фасонная: внутренний диаметр (направляющая), мм
    rel_offset: float = 0.0                 # относительное смещение оси от кромки (по горизонтали): ось = D/2 (или d/2) + смещение + припуск
    profile_src: list = field(default_factory=list)   # узлы редактора профиля [[ρ, h, R], …] — чтобы профиль можно было править
    shank_d: float = 0.0                    # диаметр хвостовика, мм (для рисунка/проверки; 0 — не задан)
    total_len: float = 0.0                  # общая длина фрезы, мм
    profile: list = field(default_factory=list)   # свой профиль: [[ρ, h], ...] вдоль сечения режущей части (из DXF)
    tip_w: float = 0.0                      # V-образная: ширина плоского кончика, мм
    edge_ref: str = ""                      # отсчёт отступа от вектора: "surface" — от края реза на поверхности (зависит от глубины), "max" — от наибольшего диаметра; пусто — V: surface, прочие: max
    rel_inner: bool = False                 # смещение считать от внутреннего диаметра, а не от наружного
    image: str = ""                        # картинка фрезы (PNG, base64, до 256 px) — для списка и окна фрезы
    clockwise: bool = False                 # направление вращения/обхода: False — против часовой (встречное)
    materials: list = field(default_factory=lambda: ["ЛДСП", "МДФ", "Фанера"])   # группы материалов для авто/полуавто

    @property
    def is_profile(self) -> bool:
        return self.kind in PROFILE_KINDS

    @property
    def axis_r(self) -> float:
        """Расстояние от оси фрезы до кромки детали при нулевом припуске. Обычная фреза — радиус; фасонная — база + смещение."""
        if not self.is_profile:
            return self.diameter / 2.0
        base = self.inner_d / 2.0 if (self.kind == "roundover" and self.rel_inner) else self.diameter / 2.0
        return max(0.0, base + self.rel_offset)

    @property
    def edge_mode(self) -> str:
        return self.edge_ref or ("surface" if self.kind == "v_bit" else "max")

    def _vt(self) -> float:
        return math.tan(math.radians(min(max(self.angle, 1.0), 179.0)) / 2.0)

    def v_rho_max(self) -> float:
        """V-образная: наибольший радиус режущей части (с учётом высоты и плоского кончика)."""
        return min(self.diameter / 2.0, self.tip_w / 2.0 + self.cut_len_calc * self._vt())

    def axis_r_at(self, depth: float) -> float:
        """Расстояние от оси до «края фрезы» при заданной глубине реза.
        surface — край реза на поверхности материала (для V: depth·tg(α/2), не больше D/2): чем глубже, тем дальше ось от вектора,
        отступ от вектора до края реза не зависит от глубины. max — от наибольшего диаметра (axis_r), как у остальных фасонных."""
        if not self.is_profile or self.edge_mode != "surface":
            return self.axis_r
        R = self.diameter / 2.0
        if self.kind == "v_bit":
            w = min(self.tip_w / 2.0 + max(float(depth), 0.0) * self._vt(), self.v_rho_max())
        else:
            import numpy as np
            rho = np.linspace(0.0, R, 1201)
            ok = self.profile_h(rho) <= max(float(depth), 0.0) + 1e-9
            w = float(rho[ok].max()) if ok.any() else 0.0
        return max(0.0, w + self.rel_offset)

    @property
    def cut_len_calc(self) -> float:
        """Рабочая высота профиля (V: от вершины до D; фасонная: R; шар: D/2)."""
        if self.kind == "v_bit":
            hg = max((self.diameter / 2.0 - self.tip_w / 2.0), 0.0) / self._vt()
            return min(hg, self.cut_length) if self.cut_length > 0 else hg
        if self.kind == "roundover":
            return self.arc_r
        if self.kind == "ball":
            return self.diameter / 2.0
        if self.kind == "custom" and self.profile:
            return max(float(p[1]) for p in self.profile)
        return self.cut_length

    def profile_h(self, rho):
        """Высота поверхности фрезы над кончиком на расстоянии ρ от оси (numpy, вне радиуса — inf)."""
        import numpy as np
        rho = np.asarray(rho, float)
        R = self.diameter / 2.0
        if self.kind == "v_bit":
            h = np.maximum(rho - self.tip_w / 2.0, 0.0) / self._vt()
            R = self.v_rho_max()
        elif self.kind == "ball":
            h = R - np.sqrt(np.maximum(R * R - rho * rho, 0.0))
        elif self.kind == "roundover":
            r = max(self.arc_r, 0.1)
            d2 = min(self.inner_d / 2.0, R)
            h = np.where(rho <= max(R - r, d2), 0.0, np.sqrt(np.maximum(r * r - (R - np.minimum(rho, R)) ** 2, 0.0)))
        elif self.kind == "custom" and len(self.profile) >= 2:
            from .profile_dxf import envelope
            key = tuple(map(tuple, self.profile))
            c = self.__dict__.get("_envc")
            if c is None or c[0] != key:
                c = (key, *envelope(self.profile))
                self.__dict__["_envc"] = c
            g, hh = c[1], c[2]
            ok = np.isfinite(hh)
            h = np.interp(rho, g[ok], hh[ok], right=np.inf) if ok.any() else np.zeros_like(rho)
            R = float(g[-1])
        else:
            h = np.zeros_like(rho)
        return np.where(rho <= R + 1e-9, h, np.inf)

    def profile_steps(self, n: int = 10) -> list:
        """Профиль режущей части для симуляции: [(h, ρ)] — «внутри радиуса ρ материал срезан не выше h над кончиком»;
        h по возрастанию. Обычная фреза — один шаг (0, D/2)."""
        R = self.diameter / 2.0
        if not self.is_profile:
            return [(0.0, R)]
        if self.kind == "custom":
            if len(self.profile) < 2:
                return [(0.0, R)]
            from .profile_dxf import envelope
            g, hh = envelope(self.profile)
            hmax = self.cut_len_calc
            res, prev = [], 0.0
            for k in range(1, n + 1):
                h1 = hmax * k / n
                ok = hh <= h1 + 1e-9
                rho = float(g[ok].max()) if ok.any() else 0.0
                if rho > 1e-6:
                    res.append((hmax * (k - 1) / n, rho))
            return res or [(0.0, R)]
        out = [(0.0, 0.0)]
        if self.kind == "ball":
            for k in range(1, n + 1):
                th = math.radians(90.0 * k / n)
                out.append((R * (1 - math.cos(math.radians(90.0 * (k - 1) / n))), R * math.sin(th)))
            out = out[1:]
        elif self.kind == "v_bit":
            t = self._vt()
            hc, r0 = self.cut_len_calc, self.tip_w / 2.0
            for k in range(1, n + 1):
                out.append((hc * (k - 1) / n, r0 + hc * t * k / n))
            out = out[1:]
        else:                                                       # roundover: ρ = D/2 − r·cosθ, h = r·sinθ, не уже направляющей
            r = max(self.arc_r, 0.1)
            d2 = min(self.inner_d / 2.0, R)
            pts = [(r * math.sin(math.radians(90.0 * k / n)), R - r * math.cos(math.radians(90.0 * k / n))) for k in range(n + 1)]
            pts = [(h, max(rho, d2)) for h, rho in pts]
            out = [(0.0, d2)]
            for k in range(1, len(pts)):
                if pts[k][1] > out[-1][1] + 1e-6 or k == len(pts) - 1:
                    out.append((pts[k - 1][0], pts[k][1]))
        res, prev = [], None
        for h, rho in out:
            if rho > 1e-6:
                res.append((h, rho))
        return res or [(0.0, R)]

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
    g = g or ["Концевые"]
    if "Фасонные" not in g:
        g.append("Фасонные")
    return g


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
        if t.kind not in READY_KINDS or t.is_profile:         # фасонные ставятся вручную и в подбор под раскладку не входят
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
    if t.is_profile:                                    # у фасонной глубину и смещение задаёт оператор — проверяется в траектории
        return w
    if t.cut_length + 1e-6 < thickness + t.extra_depth:
        w.append(f"Режущая часть {t.cut_length:g} мм короче толщины плиты {thickness:g} мм (+{t.extra_depth:g}).")
    if diameter > 0 and t.diameter > diameter + 1e-6:
        w.append(f"Диаметр фрезы {t.diameter:g} мм больше заданного в раскладке ({diameter:g} мм): детали могут быть повреждены.")
    return w
