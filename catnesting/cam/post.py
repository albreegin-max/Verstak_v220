"""Пост-процессор в формате ArtCAM/Delcam (.con): читает шаблон и превращает траекторию в текст управляющей программы.

Поддержано: DESCRIPTION, FILE_EXTENSION, END_OF_LINE, FORMAT = [имя|#или@|буква|целая.дробная],
START / TOOLCHANGE / END (списки строк), RAPID_RATE_MOVE, FIRST_RAPID_RATE_MOVE, FIRST_FEED_RATE_MOVE, FEED_RATE_MOVE,
дуги (FIRST_)CW/CCW_ARC_MOVE с [I][J] или [Radius].
'#' — значение выводится, только если изменилось; '@' — выводится всегда.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

_FMT = re.compile(r"\[\s*(\w+)\s*\|\s*([#@])\s*\|\s*([^|\]]*)\|\s*(\d+)\.(\d+)\s*\]")
_TOKEN = re.compile(r"\[(\w+)\]")


def _strip_comment(line: str) -> str:
    out, q = [], False
    for ch in line:
        if ch == '"':
            q = not q
        if ch == ";" and not q:
            break
        out.append(ch)
    return "".join(out).strip()


def _ascii(text: str) -> str:
    tr = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ",
                  ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
                   "u", "f", "h", "c", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"] +
                  ["A", "B", "V", "G", "D", "E", "E", "Zh", "Z", "I", "Y", "K", "L", "M", "N", "O", "P", "R", "S", "T",
                   "U", "F", "H", "C", "Ch", "Sh", "Sch", "", "Y", "", "E", "Yu", "Ya"]))
    return "".join(tr.get(c, c) for c in text).encode("ascii", "replace").decode("ascii")


@dataclass
class Move:
    kind: str                  # rapid | feed | cw | ccw
    x: float | None = None
    y: float | None = None
    z: float | None = None
    f: float | None = None
    i: float | None = None     # центр дуги относительно начала
    j: float | None = None
    r: float | None = None


@dataclass
class ToolInfo:
    number: int = 1
    desc: str = "Frez"
    rpm: float = 18000
    home_z: float = 30.0       # безопасная высота (ZH)
    home_x: float = 0.0
    home_y: float = 0.0


@dataclass
class Post:
    description: str = ""
    extension: str = "nc"
    eol: str = "\r\n"
    formats: dict = field(default_factory=dict)     # имя -> (тип, буква, дробных знаков)
    lists: dict = field(default_factory=dict)       # START / TOOLCHANGE / END / ... -> [строки]
    single: dict = field(default_factory=dict)      # шаблоны движений
    path: str = ""

    @property
    def has_arcs(self) -> bool:
        return any(k in self.single for k in ("CW_ARC_MOVE", "FIRST_CW_ARC_MOVE")) and \
            any(k in self.single for k in ("CCW_ARC_MOVE", "FIRST_CCW_ARC_MOVE"))

    # ------------------------------------------------------------ чтение
    @classmethod
    def from_text(cls, text: str) -> "Post":
        p = cls()
        for raw in text.splitlines():
            line = _strip_comment(raw)
            if not line:
                continue
            m = _FMT.match(line[line.find("=") + 1:].strip()) if line.upper().startswith("FORMAT") else None
            if m:
                p.formats[m.group(1)] = (m.group(2), m.group(3).strip(), int(m.group(5)))
                continue
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key, val = key.strip().upper(), val.strip()
            if val.startswith('"') and val.endswith('"') and len(val) >= 2:
                val = val[1:-1]
            if key == "DESCRIPTION":
                p.description = val
            elif key == "FILE_EXTENSION":
                p.extension = val.lstrip(".") or "nc"
            elif key == "END_OF_LINE":
                p.eol = re.sub(r"\[(\d+)\]", lambda g: chr(int(g.group(1))), val)
            elif key in ("START", "TOOLCHANGE", "END", "NEW_SEGMENT_POST_TOOLCHANGE", "NEW_SEGMENT"):
                p.lists.setdefault(key, []).append(val)
            elif key.endswith("_MOVE"):
                p.single[key] = val
        return p

    @classmethod
    def from_file(cls, path: str) -> "Post":
        raw = open(path, "rb").read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1251", errors="replace")
        p = cls.from_text(text)
        p.path = path
        if not p.description:
            p.description = os.path.splitext(os.path.basename(path))[0]
        return p

    # ------------------------------------------------------------ вывод
    def _fmt_value(self, name: str, value, force: bool = True) -> str:
        typ, letter, dec = self.formats.get(name, ("#", name if name in ("X", "Y", "Z", "F", "S", "I", "J") else "", 3))
        if name in ("T", "N") and name not in self.formats:
            return f"{int(value)}" if name == "T" else f"N{int(value)}"
        v = float(value)
        s = f"{v:.{dec}f}"
        if float(s) == 0:
            s = f"{0:.{dec}f}"
        return f"{letter}{s}"

    def generate(self, programs: list, name: str = "program", size: tuple = (0, 0, 0)) -> str:
        """programs: [(ToolInfo, [Move, ...]), ...] — по инструментам. Возвращает текст программы."""
        g = _Gen(self, name, size)
        for k, (tool, moves) in enumerate(programs):
            g.section("START" if k == 0 else "TOOLCHANGE", tool)
            g.reset_modal()
            for mv in moves:
                g.move(mv, tool)
        g.section("END", programs[-1][0] if programs else ToolInfo())
        return self.eol.join(g.lines) + self.eol


class _Gen:
    def __init__(self, post: Post, name: str, size):
        self.p, self.name, self.size = post, name, size
        self.lines: list[str] = []
        self.last: dict = {}
        self.prev_kind = None
        self.last_f = None
        self.cur = [0.0, 0.0, 0.0]
        self.n = 0

    def reset_modal(self):
        self.last.clear()
        self.prev_kind = None
        self.last_f = None

    def _emit(self, text: str):
        text = re.sub(r"\s{2,}", " ", text).strip()
        if not text:
            return
        if self.lines and self.lines[-1] == text and text.startswith("G0"):
            return                                   # повтор быстрого хода на ту же высоту
        if "[N]" in text:
            self.n += 10
            text = text.replace("[N]", f"N{self.n}")
        self.lines.append(text)

    def _resolve(self, tpl: str, values: dict, always: bool = False) -> str | None:
        """Подставляет значения. Строку с координатами, где ничего не изменилось, пропускает (None)."""
        coord_tokens = [t for t in _TOKEN.findall(tpl) if t in ("X", "Y", "Z", "I", "J", "Radius")]
        printed = 0

        def sub(m):
            nonlocal printed
            name = m.group(1)
            if name == "N":
                return "[N]"                         # номер кадра проставит _emit
            if name in values:
                val = values[name]
                typ = self.p.formats.get(name, ("#",))[0]
                if val is None:
                    return ""
                if typ == "#" and not always and name in ("X", "Y", "Z"):
                    if self.last.get(name) == round(float(val), 4):
                        return ""
                s = self.p._fmt_value("Radius" if name == "Radius" else name, val) if name != "Radius" else f"{float(val):.3f}"
                if name in ("X", "Y", "Z", "F"):
                    self.last[name] = round(float(val), 4)
                if name in ("X", "Y", "Z", "I", "J", "Radius"):
                    printed += 1
                return s
            return ""

        out = _TOKEN.sub(sub, tpl)
        if coord_tokens and not printed:
            return None
        return out

    def _base(self, tool: ToolInfo) -> dict:
        sx, sy, sz = self.size
        return {"T": tool.number, "S": tool.rpm, "ZH": tool.home_z, "XH": tool.home_x, "YH": tool.home_y,
                "FILENAME": _ascii(self.name), "XSIZE": f"{sx:g}", "YSIZE": f"{sy:g}", "ZMATERIAL": f"{sz:g}",
                "TOOLDESC": _ascii(tool.desc)}

    def section(self, key: str, tool: ToolInfo):
        vals = self._base(tool)
        for tpl in self.p.lists.get(key, []):
            def sub(m):
                n = m.group(1)
                if n == "N":
                    return "[N]"
                v = vals.get(n)
                if v is None:
                    return ""
                if n in ("FILENAME", "XSIZE", "YSIZE", "ZMATERIAL", "TOOLDESC"):
                    return str(v)
                return self.p._fmt_value(n, v)
            self._emit(_TOKEN.sub(sub, tpl))
        if key in ("START", "TOOLCHANGE"):
            self.cur = [tool.home_x, tool.home_y, tool.home_z]
            self.last["Z"] = round(tool.home_z, 4) if "ZH" in " ".join(self.p.lists.get(key, [])) else self.last.get("Z")

    def _pick(self, kind: str, first: bool) -> str | None:
        names = {"rapid": "RAPID_RATE_MOVE", "feed": "FEED_RATE_MOVE", "cw": "CW_ARC_MOVE", "ccw": "CCW_ARC_MOVE"}
        base = names[kind]
        order = (["FIRST_" + base, base] if first else [base, "FIRST_" + base])
        for k in order:
            if k in self.p.single:
                return self.p.single[k]
        return None

    def move(self, mv: Move, tool: ToolInfo):
        first = mv.kind != self.prev_kind
        if mv.kind == "feed" and mv.f is not None and mv.f != self.last_f:
            first = True                              # смена подачи — только шаблон с [F]
        tpl = self._pick(mv.kind, first)
        if tpl is None:
            tpl = self._pick("feed" if mv.kind != "rapid" else "rapid", True) or ""
        vals = {"X": mv.x, "Y": mv.y, "Z": mv.z, "F": mv.f if mv.kind != "rapid" else None,
                "I": mv.i, "J": mv.j, "Radius": mv.r}
        if mv.kind in ("cw", "ccw") and "[Radius]" not in tpl:
            vals["Radius"] = None
        line = self._resolve(tpl, vals)
        if line is not None:
            self._emit(line)
        if mv.kind != "rapid" and mv.f is not None and "[F]" in tpl:
            self.last_f = mv.f
        self.prev_kind = mv.kind
        for k, v in zip(("x", "y", "z"), range(3)):
            val = getattr(mv, k)
            if val is not None:
                self.cur[v] = val
