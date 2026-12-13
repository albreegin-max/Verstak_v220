"""Вкладка «ЧПУ»: станок, фрезы, режимы создания траекторий, список траекторий. Этап 1 (каркас)."""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QRadioButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ..cam.machine import ORIENT, ORIGINS, Z_REFS, load_machines
from ..cam.tools import KINDS, MAT_GROUPS, PLUNGE, READY_KINDS, Tool, load_groups, load_tools, save_groups, save_tools
from ..cam.paths import OPS, PLUNGE_NAME, PLUNGE_SYMBOL, SIDES, CamPath, default_path, extract_loops, path_warnings, paths_program, sheet_signature
from .path_view import PathView
from .widgets import Section


def kind_pixmap(kind: str, size: int = 56) -> QPixmap:
    """Схематичная картинка фрезы по типу — для понимания человеком (фасонные позже рисуются по контуру)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    k = size / 56.0
    steel, dark, acc = QColor(170, 176, 186), QColor(70, 76, 86), QColor(139, 224, 74)
    p.setPen(QPen(dark, 1.2 * k))
    p.setBrush(steel)
    p.drawRect(QRectF(21 * k, 2 * k, 14 * k, 18 * k))                    # хвостовик
    body = QRectF(18 * k, 20 * k, 20 * k, 32 * k)
    if kind in ("profile", "combo", "custom"):
        p.setBrush(QColor(110, 118, 130))
        if kind == "profile":
            p.drawPolygon(QPolygonF([QPointF(x * k, y * k) for x, y in
                                     [(20, 20), (36, 20), (40, 30), (34, 38), (40, 46), (30, 53), (22, 46), (28, 38), (16, 30)]]))
        elif kind == "combo":
            p.drawRect(QRectF(18 * k, 20 * k, 20 * k, 16 * k))
            p.setBrush(acc)
            p.drawPolygon(QPolygonF([QPointF(x * k, y * k) for x, y in [(18, 36), (38, 36), (34, 52), (22, 52)]]))
        else:
            p.setPen(QPen(acc, 2 * k, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(body, 4 * k, 4 * k)
            p.setPen(QPen(acc, 1))
            f = p.font()
            f.setPixelSize(int(20 * k))
            p.setFont(f)
            p.drawText(body, Qt.AlignCenter, "?")
        p.end()
        return pm
    p.setBrush(QColor(110, 118, 130) if kind != "diamond_corn" else QColor(95, 98, 104))
    p.drawRoundedRect(body, 3 * k, 3 * k)
    p.setPen(QPen(acc if kind != "diamond_corn" else QColor(235, 235, 235), 1.6 * k))
    if kind == "straight":
        for x in (24, 30, 36):
            p.drawLine(QPointF(x * k, 22 * k), QPointF(x * k, 50 * k))
    elif kind in ("spiral_up", "spiral_down"):
        d = 1 if kind == "spiral_up" else -1
        for y in range(24, 52, 7):
            p.drawLine(QPointF(19 * k, (y + 5 * d) * k), QPointF(37 * k, (y - 5 * d) * k))
    elif kind == "compression":
        for y in range(24, 38, 7):
            p.drawLine(QPointF(19 * k, (y + 5) * k), QPointF(37 * k, (y - 5) * k))
        for y in range(38, 52, 7):
            p.drawLine(QPointF(19 * k, (y - 5) * k), QPointF(37 * k, (y + 5) * k))
        p.setPen(QPen(acc, 1 * k, Qt.DotLine))
        p.drawLine(QPointF(18 * k, 36 * k), QPointF(38 * k, 36 * k))
    elif kind == "diamond_corn":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(225, 225, 225))
        for r in range(7):
            for c in range(4):
                p.drawEllipse(QPointF((22.5 + c * 4.3 + (2.1 if r % 2 else 0)) * k, (24 + r * 4) * k), 1.1 * k, 1.1 * k)
    p.end()
    return pm


def kind_icon(kind: str, size: int = 40) -> QIcon:
    return QIcon(kind_pixmap(kind, size))


class GroupsDialog(QDialog):
    """Редактор групп фрез: добавить, переименовать, удалить (фрезы удалённой группы переходят в «Концевые»)."""

    def __init__(self, groups: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Группы фрез")
        self.setMinimumWidth(320)
        self.groups = list(groups)
        lay = QVBoxLayout(self)
        self.lst = QListWidget()
        lay.addWidget(self.lst)
        row = QHBoxLayout()
        for text, fn in (("Добавить", self._add), ("Переименовать", self._ren), ("Удалить", self._del)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.renames: dict[str, str] = {}
        self._fill()

    def _fill(self):
        self.lst.clear()
        self.lst.addItems(self.groups)

    def _add(self):
        from PySide6.QtWidgets import QInputDialog
        n, ok = QInputDialog.getText(self, "Новая группа", "Название:")
        if ok and n.strip() and n.strip() not in self.groups:
            self.groups.append(n.strip())
            self._fill()

    def _ren(self):
        from PySide6.QtWidgets import QInputDialog
        i = self.lst.currentRow()
        if i < 0:
            return
        old = self.groups[i]
        n, ok = QInputDialog.getText(self, "Переименовать", "Название:", text=old)
        if ok and n.strip() and n.strip() != old and n.strip() not in self.groups:
            self.groups[i] = n.strip()
            self.renames[old] = n.strip()
            self._fill()

    def _del(self):
        i = self.lst.currentRow()
        if i >= 0 and len(self.groups) > 1:
            del self.groups[i]
            self._fill()


def _d(lo, hi, val, dec=1, suffix=" мм", step=1.0):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class ToolDialog(QDialog):
    """Создание / правка фрезы: все параметры из ТЗ. Подачи — в м/мин."""

    def __init__(self, tool: Tool, groups: list[str], machines: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Фреза")
        self.setMinimumWidth(440)
        t = tool
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(t.name)
        self.group = QComboBox()
        self.group.setEditable(True)
        self.group.addItems(groups)
        self.group.setCurrentText(t.group)
        self.kind = QComboBox()
        for k, v in KINDS.items():
            self.kind.addItem(v, k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(t.kind)))
        self.machine = QComboBox()
        self.machine.addItem("— любой станок —", "")
        for m in machines:
            self.machine.addItem(m, m)
        self.machine.setCurrentIndex(max(0, self.machine.findData(t.machine)))
        self.pic = QLabel()
        self.pic.setFixedSize(64, 64)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.dia = _d(0.1, 100, t.diameter, 2)
        self.cutlen = _d(1, 200, t.cut_length)
        self.stepz = _d(0.1, 100, t.step_z)
        self.stepover = _d(0.1, 100, t.step_over)
        self.extra = _d(0, 5, t.extra_depth, 2, " мм", 0.1)
        self.num = QSpinBox()
        self.num.setRange(1, 99)
        self.num.setValue(t.number)
        self.rpm = QSpinBox()
        self.rpm.setRange(0, 60000)
        self.rpm.setSingleStep(500)
        self.rpm.setSuffix(" об/мин")
        self.rpm.setValue(int(t.rpm))
        self.feed = _d(0, 60, t.feed / 1000.0, 2, " м/мин", 0.5)
        self.pfeed = _d(0, 60, t.plunge_feed / 1000.0, 2, " м/мин", 0.5)
        self.plunge = QComboBox()
        for k, v in PLUNGE.items():
            self.plunge.addItem(v, k)
        self.plunge.setCurrentIndex(max(0, self.plunge.findData(t.plunge)))
        self.angle = _d(1, 90, t.ramp_angle, 0, " °")
        self.cw = QComboBox()
        self.cw.addItems(["Против часовой (встречное)", "По часовой (попутное)"])
        self.cw.setCurrentIndex(1 if t.clockwise else 0)
        f.addRow("Станок", self.machine)
        f.addRow("Название", self.name)
        f.addRow("Тип фрез", self.group)
        f.addRow("Конструкция", self.kind)
        f.addRow("", self.pic)
        self.lb_ready = QLabel("Этот тип пока не рабочий: параметры сохраняются, траектории по нему не строятся.")
        self.lb_ready.setWordWrap(True)
        f.addRow(self.lb_ready)
        f.addRow("Диаметр", self.dia)
        f.addRow("Рабочая длина", self.cutlen)
        f.addRow("Глубина за проход", self.stepz)
        f.addRow("Шаг выборки (площадь)", self.stepover)
        f.addRow("Доп. глубина (16 → 16,2)", self.extra)
        f.addRow("Номер инструмента", self.num)
        f.addRow("Обороты шпинделя", self.rpm)
        f.addRow("Подача резания", self.feed)
        f.addRow("Подача врезания", self.pfeed)
        f.addRow("Метод врезания", self.plunge)
        f.addRow("Угол наклона врезания", self.angle)
        f.addRow("Направление", self.cw)
        lay.addLayout(f)
        lay.addWidget(QLabel("Группы материалов (для полуавтомата и автомата):"))
        row = QHBoxLayout()
        self.mats = {}
        for g in MAT_GROUPS:
            c = QCheckBox(g)
            c.setChecked(g in t.materials)
            self.mats[g] = c
            row.addWidget(c)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._kind_changed()

    def _kind_changed(self, *_):
        k = self.kind.currentData()
        self.pic.setPixmap(kind_pixmap(k, 64))
        self.lb_ready.setVisible(k not in READY_KINDS)

    def result_tool(self) -> Tool:
        return self._build()

    def _build(self) -> Tool:
        t = Tool(self.name.text().strip() or "Фреза", self.group.currentText().strip() or "Концевые", self.kind.currentData(),
                 self.dia.value(), self.cutlen.value(), self.stepz.value(), self.stepover.value(), self.extra.value(),
                 self.num.value(), float(self.rpm.value()), self.feed.value() * 1000.0, self.pfeed.value() * 1000.0,
                 self.plunge.currentData(), self.angle.value(), self.cw.currentIndex() == 1,
                 [g for g, c in self.mats.items() if c.isChecked()])
        t.machine = self.machine.currentData() or ""
        return t


class PathDialog(QDialog):
    """Правка траектории: фреза, сторона, направление, врезание, подачи, глубина."""

    def __init__(self, path: CamPath, tools: list[Tool], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Траектория")
        self.setMinimumWidth(420)
        self.p = path
        self.tools = tools
        f = QFormLayout()
        self.name = QLineEdit(path.name)
        self.tool = QComboBox()
        for i, t in enumerate(tools):
            self.tool.addItem(t.title, i)
            if t is path.tool or (t.name == path.tool.name and t.number == path.tool.number):
                self.tool.setCurrentIndex(i)
        self.op = QComboBox()
        for k, v in OPS.items():
            self.op.addItem(v, k)
        self.op.setCurrentIndex(max(0, self.op.findData(path.op)))
        self.depth = _d(0, 200, path.depth_value, 2, " мм", 0.5)
        self.depth.setToolTip("0 — насквозь (толщина + доп. глубина)")
        self.side = QComboBox()
        for k, v in SIDES.items():
            self.side.addItem(v, k)
        self.side.setCurrentIndex(max(0, self.side.findData(path.side)))
        self.climb = QComboBox()
        self.climb.addItems(["Встречное", "Попутное"])
        self.climb.setCurrentIndex(1 if path.climb else 0)
        self.plunge = QComboBox()
        for k, v in PLUNGE.items():
            self.plunge.addItem(PLUNGE_SYMBOL.get(k, "") + " " + v, k)
        self.plunge.setCurrentIndex(max(0, self.plunge.findData(path.plunge)))
        self.thick = _d(0.1, 200, path.thickness)
        self.extra = _d(0, 5, path.extra, 2, " мм", 0.1)
        self.last = _d(0, 20, path.last_pass, 2)
        self.feed = _d(0, 60, (path.feed or path.tool.feed) / 1000.0, 2, " м/мин", 0.5)
        self.pfeed = _d(0, 60, (path.plunge_feed or path.tool.plunge_feed) / 1000.0, 2, " м/мин", 0.5)
        f.addRow("Название", self.name)
        f.addRow("Фреза", self.tool)
        f.addRow("Тип обработки", self.op)
        f.addRow("Глубина (0 — насквозь)", self.depth)
        f.addRow("Сторона фрезы", self.side)
        f.addRow("Фрезерование", self.climb)
        f.addRow("Врезание", self.plunge)
        f.addRow("Толщина плиты", self.thick)
        f.addRow("Доп. глубина", self.extra)
        f.addRow("Толщина последнего прохода", self.last)
        f.addRow("Подача резания", self.feed)
        f.addRow("Подача врезания", self.pfeed)
        lay = QVBoxLayout(self)
        lay.addLayout(f)
        self.lb = QLabel()
        self.lb.setWordWrap(True)
        lay.addWidget(self.lb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def apply(self):
        p = self.p
        p.name = self.name.text().strip() or p.name
        p.tool = self.tools[self.tool.currentData()]
        p.op = self.op.currentData()
        p.depth_value = self.depth.value()
        p.side = self.side.currentData()
        p.climb = self.climb.currentIndex() == 1
        p.plunge = self.plunge.currentData()
        p.thickness = self.thick.value()
        p.depth_extra = self.extra.value()
        p.last_pass = self.last.value()
        p.feed = self.feed.value() * 1000.0
        p.plunge_feed = self.pfeed.value() * 1000.0


class MakeDialog(QDialog):
    """Окно «Создать траектории»: режим фрезерования (3 вида), сторона фрезы, глубина, направление."""
    CLIMB = {"tool": "Как в настройках фрезы", "conv": "Встречное", "climb": "Попутное"}

    def __init__(self, n: int, tool: Tool, last: dict, parent=None, default_op: str = "cut"):
        super().__init__(parent)
        self.setWindowTitle("Создать траектории")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Контуров: <b>{n}</b> · фреза: <b>{tool.title}</b>"))
        lay.addWidget(QLabel("<b>Режим фрезерования</b>"))
        self.bg = QButtonGroup(self)
        info = {"cut": "Вдоль вектора — резка/вырез по линии; сторона фрезы выбирается ниже",
                "pocket": "Выборка — снять материал по всей площади контура концентрическими проходами",
                "drill": "Сверление — отверстие: прямым врезанием, если Ø≈Ø фрезы, иначе фрезой по окружности"}
        self.rb = {}
        for k in ("cut", "pocket", "drill"):
            r = QRadioButton(info[k])
            r.toggled.connect(self._op_changed)
            self.bg.addButton(r)
            lay.addWidget(r)
            self.rb[k] = r
        op = last.get("op") or default_op
        self.rb.get(op, self.rb["cut"]).setChecked(True)
        f = QFormLayout()
        self.side = QComboBox()
        for k, v in SIDES.items():
            self.side.addItem({"auto": "Авто (снаружи детали / внутри отверстия)", "out": "Снаружи вектора",
                               "in": "Внутри вектора", "on": "Вдоль вектора (центр фрезы по линии)"}.get(k, v), k)
        self.side.setCurrentIndex(max(0, self.side.findData(last.get("side", "auto"))))
        self.depth = _d(0, 200, last.get("depth", 0.0), 2, " мм", 0.5)
        self.depth.setToolTip("0 — насквозь, либо глубина из слоя")
        self.climb = QComboBox()
        for k, v in self.CLIMB.items():
            self.climb.addItem(v, k)
        self.climb.setCurrentIndex(max(0, self.climb.findData(last.get("climb", "tool"))))
        f.addRow("Сторона фрезы", self.side)
        f.addRow("Глубина (0 — насквозь)", self.depth)
        f.addRow("Направление", self.climb)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._op_changed()

    def _op_changed(self, *_):
        if hasattr(self, "side"):
            self.side.setEnabled(self.rb["cut"].isChecked())

    def values(self) -> dict:
        op = next((k for k, r in self.rb.items() if r.isChecked()), "cut")
        return {"op": op, "side": self.side.currentData(), "depth": self.depth.value(), "climb": self.climb.currentData()}


class MachinePage(QWidget):
    """Страница одного станка. Левая колонка: красная кнопка, станок, фрезы, режим; в центре — лист; справа — список траекторий."""
    back_requested = Signal()
    machines_requested = Signal()

    MODES = [("manual", "Ручной"), ("semi", "Полуавтомат"), ("auto", "Автомат")]

    def __init__(self, get_context, machine_name: str = "", parent=None):
        """get_context() -> dict(thickness, diameter, material, sheet) — данные из раскладки."""
        super().__init__(parent)
        self.fixed_machine = machine_name
        self.get_context = get_context
        self.tools = load_tools()
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        # --- левая колонка
        left = QWidget()
        left.setFixedWidth(340)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.btn_make = QPushButton("▶  Создать траектории")
        self.btn_make.setObjectName("DangerBtn")
        self.btn_make.setMinimumHeight(48)
        self.btn_make.clicked.connect(self._make)
        ll.addWidget(self._section_machine())
        ll.addWidget(self._section_tools())
        ll.addWidget(self._section_mode())
        ll.addStretch(1)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFixedWidth(360)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setWidget(left)
        root.addWidget(sa)
        # --- центр
        mid = QVBoxLayout()
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.RichText)
        mid.addWidget(self.info)
        bar = QHBoxLayout()
        self.cb_sheet = QComboBox()
        self.cb_sheet.currentIndexChanged.connect(self._sheet_changed)
        bar.addWidget(QLabel("Лист:"))
        bar.addWidget(self.cb_sheet)
        for c, k in ((QCheckBox("Внешние"), "outer"), (QCheckBox("Отверстия"), "inner"),
                     (QCheckBox("Сверловка"), "drill"), (QCheckBox("Пазы/выборки"), "pocket")):
            c.setChecked(True)
            c.toggled.connect(lambda on, kk=k: self.view.set_kind_visible(kk, on))
            bar.addWidget(c)
        self.cb_selmode = QComboBox()
        self.cb_selmode.addItem("Выбор: один вектор", "one")
        self.cb_selmode.addItem("Выбор: вся деталь (внешний + внутренние)", "part")
        self.cb_selmode.setToolTip("Один вектор — выделяется только тот контур, по которому кликнули.\nВся деталь — выделяется внешний контур вместе со всеми отверстиями и пазами детали.")
        self.cb_selmode.currentIndexChanged.connect(lambda *_: self.view.set_select_mode(self.cb_selmode.currentData()))
        bar.addWidget(self.cb_selmode)
        b_all = QPushButton("Выбрать всё")
        b_all.clicked.connect(self._select_all)
        self.btn_start = QPushButton("Точка врезания (G)")
        self.btn_start.setCheckable(True)
        self.btn_start.setToolTip("Клавиша G: затем кликните на векторе траектории — врезание начнётся в этой точке (по умолчанию липнет только к внешним контурам; Shift — и к внутренним). Esc — выход.")
        b_fit = QPushButton("Показать всё")
        b_fit.clicked.connect(lambda: self.view.fit())
        for b in (b_all, self.btn_start, b_fit):
            bar.addWidget(b)
        bar.addStretch(1)
        mid.addLayout(bar)
        self.view = PathView()
        self.view.selection_changed.connect(self._selection)
        self.btn_start.toggled.connect(self._start_mode)
        self.view.toggle_start.connect(lambda: self.btn_start.setChecked(not self.btn_start.isChecked()))
        self.view.start_picked.connect(self._start_picked)
        mid.addWidget(self.view, 1)
        self.lb_sel = QLabel("Выделите контуры кликом или рамкой (слева направо — целиком внутри рамки), выберите фрезу и нажмите «Создать траектории».")
        self.lb_sel.setWordWrap(True)
        mid.addWidget(self.lb_sel)
        lg = QLabel("Штриховка ╱ — материал детали · без штриховки — сквозное (отверстие, вырез) · клетка — не сквозной паз/сверловка")
        lg.setStyleSheet("color:#9aa3b0;")
        lg.setWordWrap(True)
        mid.addWidget(lg)
        root.addLayout(mid, 1)
        # --- правая колонка: траектории
        right = QVBoxLayout()
        right.addWidget(self.btn_make)
        right.addWidget(QLabel("<b>Слои</b> (галочка — показать; клик — выделить всё на слое)"))
        self.lst_layers = QListWidget()
        self.lst_layers.setMinimumHeight(150)
        self.lst_layers.setMaximumHeight(230)
        self.lst_layers.itemChanged.connect(self._layer_toggled)
        self.lst_layers.itemClicked.connect(self._layer_clicked)
        right.addWidget(self.lst_layers)
        self._chk_changed = False
        right.addWidget(QLabel("<b>Траектории</b> (порядок реза: перетаскивайте)"))
        self.paths = QListWidget()
        self.paths.setDragDropMode(QAbstractItemView.InternalMove)
        self.paths.setMinimumWidth(260)
        self.paths.model().rowsMoved.connect(self._order_changed)
        self.paths.itemDoubleClicked.connect(lambda *_: self._edit_path())
        right.addWidget(self.paths, 1)
        row = QHBoxLayout()
        for text, fn in (("Изменить", self._edit_path), ("Удалить", self._del_path)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        right.addLayout(row)
        self.btn_save = QPushButton("Сохранить G-код…")
        self.btn_save.clicked.connect(self._save_program)
        right.addWidget(self.btn_save)
        w = QWidget()
        w.setFixedWidth(300)
        w.setLayout(right)
        root.addWidget(w)
        self.sheet_paths: dict[int, list[CamPath]] = {}
        self.sheet_loops: dict[int, list] = {}
        self._sig = ""
        self._ctx: dict = {}
        self.refresh()

    # ----- разделы
    def _section_machine(self) -> QWidget:
        s = Section("Станок", True)
        self.cb_machine = QComboBox()
        self.cb_machine.currentIndexChanged.connect(self._machine_changed)
        self.cb_machine.currentIndexChanged.connect(lambda *_: hasattr(self, "lst_tools") and self._fill_tools())
        b = QPushButton("Станки…")
        b.clicked.connect(self.machines_requested.emit)
        row = QHBoxLayout()
        self.lb_mname = QLabel()
        self.lb_mname.setStyleSheet("font-weight:bold; font-size:15px;")
        self.cb_machine.setVisible(False)
        row.addWidget(self.lb_mname, 1)
        row.addWidget(b)
        s.form.addRow(row)
        self.lb_machine = QLabel()
        self.lb_machine.setWordWrap(True)
        s.form.addRow(self.lb_machine)
        return s

    def _section_tools(self) -> QWidget:
        s = Section("Инструменты", True)
        self.cb_group = QComboBox()
        self.cb_group.currentIndexChanged.connect(self._fill_tools)
        grow = QHBoxLayout()
        grow.addWidget(self.cb_group, 1)
        bg = QPushButton("Типы…")
        bg.clicked.connect(self._edit_groups)
        grow.addWidget(bg)
        s.form.addRow("Тип фрез", grow)
        self.lst_tools = QListWidget()
        self.lst_tools.setMinimumHeight(380)
        from PySide6.QtCore import QSize
        self.lst_tools.setIconSize(QSize(36, 36))
        self.lst_tools.itemDoubleClicked.connect(lambda *_: self._edit_tool())
        s.form.addRow(self.lst_tools)
        row = QHBoxLayout()
        for text, fn in (("Создать", self._new_tool), ("Изменить", self._edit_tool), ("Удалить", self._del_tool),
                         ("Из ArtCAM…", self._import_tdb)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        s.form.addRow(row)
        self.cb_tool_sel = QComboBox()
        self.lb_tool_hint = QLabel()
        self.lb_tool_hint.setWordWrap(True)
        s.form.addRow(self.lb_tool_hint)
        return s

    def _section_mode(self) -> QWidget:
        s = Section("Режим создания траекторий", True)
        s.setObjectName("FeatureBox")
        s.setAttribute(Qt.WA_StyledBackground, True)
        s.setStyleSheet("#FeatureBox { border: 2px solid #8be04a; border-radius: 10px; background: rgba(139,224,74,0.07); }")
        self.mode = "manual"
        self.bg = QButtonGroup(self)
        for i, (k, t) in enumerate(self.MODES):
            r = QRadioButton(t)
            r.setChecked(i == 0)
            r.toggled.connect(lambda on, kk=k: on and self._set_mode(kk))
            self.bg.addButton(r)
            s.form.addRow(r)
        self.lb_mode = QLabel()
        self.lb_mode.setWordWrap(True)
        s.form.addRow(self.lb_mode)
        self._set_mode("manual")
        return s

    # ----- логика
    def refresh(self):
        """Вызывается при показе вкладки: подтягивает толщину/диаметр/материал из раскладки и станки."""
        cur = self.fixed_machine or self.cb_machine.currentText()
        self.cb_machine.blockSignals(True)
        self.cb_machine.clear()
        self.machines = load_machines()
        for m in self.machines:
            self.cb_machine.addItem(m.name)
        i = self.cb_machine.findText(cur)
        self.cb_machine.setCurrentIndex(max(0, i))
        self.cb_machine.blockSignals(False)
        self._machine_changed()
        groups = load_groups(self.tools)
        cg = self.cb_group.currentText()
        self.cb_group.blockSignals(True)
        self.cb_group.clear()
        self.cb_group.addItems(["Все"] + groups)
        self.cb_group.setCurrentIndex(max(0, self.cb_group.findText(cg)))
        self.cb_group.blockSignals(False)
        self._fill_tools()
        c = self.get_context() or {}
        th, dia = c.get("thickness", 0) or 0, c.get("diameter", 0) or 0
        self._load_sheets(c)
        # станок могли изменить в окне «Станки…» — перерисовать поле и повернуть лист вместе с ним
        import json
        msig = json.dumps(self._cur_machine().to_dict(), sort_keys=True, default=str) if self._cur_machine() else ""
        if msig != getattr(self, "_msig", None):
            self._msig = msig
            self.view._fitted = False
            self._sheet_changed()
        self._machine_changed()
        self.info.setText(f"Материал: <b>{c.get('material', '—')}</b> · толщина плиты: <b>{th:g} мм</b> · "
                          f"диаметр фрезы по раскладке: <b>{dia:g} мм</b>" + ("" if th else
                          " <span style='color:#e0a040'>— толщина не задана (Материалы → Толщина)</span>"))

    def _machine_changed(self, *_):
        m = self._cur_machine()
        if m is None:
            return
        c = getattr(self, "_ctx", None) or {}
        W, H = c.get("sheet_w") or 0, c.get("sheet_h") or 0
        txt = (f"{ORIENT[m.orientation]} · поле {m.table_x:g}×{m.table_y:g} мм<br>"
               f"Начало: {ORIGINS[m.origin]} · Z: {Z_REFS[m.z_ref]}<br><i>Вид повёрнут как у станка: X вправо, Y вверх.</i>")
        if W and H and not m.sheet_fits(W, H):
            txt += (f"<br><span style='color:#ff6b5a'><b>⚠ Лист {W:g}×{H:g} не помещается в поле станка</b> "
                    f"({'повёрнут на 90°' if m.orientation == 'v' else 'не повёрнут'}). Проверьте ориентацию и размеры в «Станки…».</span>")
        self.lb_machine.setText(txt)
        self.lb_mname.setText(m.name)

    def _fill_tools(self, *_):
        g = self.cb_group.currentText()
        mach = self.cb_machine.currentText()
        self.lst_tools.clear()
        c = self.get_context() or {}
        for t in self.tools:
            if t.machine and mach and t.machine != mach:          # у каждого станка свой набор и свои номера
                continue
            if g in ("", "Все") or t.group == g:
                self.lst_tools.addItem(t.title + f"\n{KINDS[t.kind]} · {t.feed / 1000:g} м/мин")
                it = self.lst_tools.item(self.lst_tools.count() - 1)
                it.setData(Qt.UserRole, self.tools.index(t))
                it.setIcon(kind_icon(t.kind, 36))
        from ..cam.tools import suggest_tools
        sug = suggest_tools(self.tools, c.get("diameter", 0) or 0, c.get("thickness", 0) or 0, machine=mach)
        self.lb_tool_hint.setText("Подходят под раскладку: " + (", ".join(f"№{t.number}" for t in sug) if sug else "нет подходящих"))

    def _selected(self) -> int:
        it = self.lst_tools.currentItem()
        return int(it.data(Qt.UserRole)) if it is not None else -1

    def _groups(self):
        return load_groups(self.tools)

    def _machines(self):
        return [m.name for m in getattr(self, "machines", [])]

    def _edit_groups(self):
        d = GroupsDialog(self._groups(), self)
        if d.exec() != QDialog.Accepted:
            return
        for t in self.tools:
            if t.group in d.renames:
                t.group = d.renames[t.group]
            if t.group not in d.groups:
                t.group = d.groups[0]
        save_groups(d.groups)
        save_tools(self.tools)
        self.refresh()

    def _new_tool(self):
        d = ToolDialog(Tool(machine=self.cb_machine.currentText()), self._groups(), self._machines(), self)
        if d.exec() == QDialog.Accepted:
            self.tools.append(d.result_tool())
            save_tools(self.tools)
            self.refresh()

    def _edit_tool(self):
        i = self._selected()
        if i < 0:
            return
        d = ToolDialog(self.tools[i], self._groups(), self._machines(), self)
        if d.exec() == QDialog.Accepted:
            self.tools[i] = d.result_tool()
            save_tools(self.tools)
            self.refresh()

    def _del_tool(self):
        i = self._selected()
        if i >= 0 and QMessageBox.question(self, "Удалить фрезу", f"Удалить «{self.tools[i].name}»?") == QMessageBox.Yes:
            del self.tools[i]
            save_tools(self.tools)
            self.refresh()

    def _import_tdb(self):
        from PySide6.QtWidgets import QFileDialog
        p, _ = QFileDialog.getOpenFileName(self, "База инструмента ArtCAM", "", "База ArtCAM (*.tdb)")
        if not p:
            return
        from ..cam.tooldb import parse_tdb
        n = 0
        have = {(t.name, t.diameter) for t in self.tools}
        for r in parse_tdb(p):
            if (r.name, r.diameter) in have:
                continue
            self.tools.append(Tool(r.name, r.group or "ArtCAM", "straight", r.diameter, max(25.0, 3 * r.diameter), r.step_z or 8,
                                   r.diameter * 0.75, 0.2, len(self.tools) + 1, r.rpm or 18000, r.feed or 6000, r.plunge or 3000))
            n += 1
        save_tools(self.tools)
        self.refresh()
        QMessageBox.information(self, "База ArtCAM", f"Добавлено фрез: {n}. Проверьте тип, рабочую длину и номера — их в файле нет.")

    def _set_mode(self, k: str):
        self.mode = k
        txt = {"manual": "Вы выбираете фрезу и векторы сами. Если фреза не подходит — программа предупредит.",
               "semi": "Кликайте детали в порядке обработки — программа подберёт фрезы и создаст траектории по слоям.",
               "auto": "Программа сама: сначала отверстия и пазы, затем малые детали, потом большие."}[k]
        if hasattr(self, "lb_mode"):
            self.lb_mode.setText(txt)

    # ----- листы, контуры, траектории
    def _load_sheets(self, c: dict):
        sheets = c.get("sheets") or []
        sig = "#".join(sheet_signature(x) for x in sheets) + f"@{c.get('material')}@{c.get('sheet_w')}x{c.get('sheet_h')}"
        self._ctx = c
        if sig != self._sig:
            if self._sig and any(self.sheet_paths.values()):
                self.lb_sel.setText("Раскладка изменилась — траектории сброшены.")
            self._sig = sig
            self.sheet_paths = {}
            self.sheet_loops = {i: extract_loops(x, i) for i, x in enumerate(sheets)}
            cur = self.cb_sheet.currentIndex()
            self.cb_sheet.blockSignals(True)
            self.cb_sheet.clear()
            for i in range(len(sheets)):
                self.cb_sheet.addItem(f"Лист {i + 1}", i)
            self.cb_sheet.setCurrentIndex(min(max(cur, 0), max(0, len(sheets) - 1)))
            self.cb_sheet.blockSignals(False)
            self._sheet_changed()
        elif not sheets:
            self.view.set_data(c.get("sheet_w") or 2800, c.get("sheet_h") or 2070, [], [], machine=self._cur_machine())

    LKIND = {"outer": "контур детали", "inner": "сквозные", "drill": "сверловка", "pocket": "паз / выборка"}

    def _fill_layers(self):
        """Слои текущего листа: по ним удобно выбрать все отверстия одной глубины, все пазы и т. п."""
        info: dict = {}
        for l in self.sheet_loops.get(self._cur_sheet(), []):
            d = info.setdefault(l.layer or "—", {"n": 0, "kind": l.kind, "depth": l.depth, "dia": l.diameter})
            d["n"] += 1
        order = {"outer": 0, "inner": 1, "drill": 2, "pocket": 3}
        self.lst_layers.blockSignals(True)
        self.lst_layers.clear()
        for name, d in sorted(info.items(), key=lambda kv: (order.get(kv[1]["kind"], 9), kv[1]["depth"], kv[0])):
            txt = f"{name} — {self.LKIND.get(d['kind'], d['kind'])}"
            if d["kind"] in ("drill", "pocket"):
                txt += f", гл. {d['depth']:g} мм" if d["depth"] else ""
                if d["kind"] == "drill" and d["dia"]:
                    txt += f", Ø{d['dia']:g}"
            txt += f" · {d['n']} шт"
            it = QListWidgetItem(txt)
            it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked if name in self.view.hidden_layers else Qt.Checked)
            self.lst_layers.addItem(it)
        self.lst_layers.blockSignals(False)

    def _layer_toggled(self, it):
        self._chk_changed = True
        self.view.set_layer_visible(it.data(Qt.UserRole), it.checkState() == Qt.Checked)

    def _layer_clicked(self, it):
        if self._chk_changed:
            self._chk_changed = False
            return
        name = it.data(Qt.UserRole)
        self.view.select_layer(name)
        self.lb_sel.setText(f"Выделен слой {name}. Нажмите «Создать траектории» и выберите режим.")

    def _cur_machine(self):
        i = self.cb_machine.currentIndex()
        ms = getattr(self, "machines", [])
        return ms[i] if 0 <= i < len(ms) else None

    def _cur_sheet(self) -> int:
        return max(0, self.cb_sheet.currentIndex())

    def _sheet_changed(self, *_):
        i = self._cur_sheet()
        c = self._ctx
        self.view.set_data(c.get("sheet_w") or 2800, c.get("sheet_h") or 2070, self.sheet_loops.get(i, []),
                           self.sheet_paths.get(i, []), machine=self._cur_machine())
        self._fill_layers()
        self._fill_paths()

    def _select_all(self):
        self.view.select_ids([i for i, it in self.view.items_by_id.items() if it.isVisible()])

    def _selection(self, ids: list):
        n_out = sum(1 for i in ids if self.view.loops[i].kind == "outer")
        self.lb_sel.setText(f"Выбрано контуров: {len(ids)} (внешних {n_out}, прочих {len(ids) - n_out}). "
                            "Выберите фрезу в списке и нажмите «Создать траектории».")

    def _fill_paths(self):
        self.paths.blockSignals(True)
        self.paths.clear()
        for k, p in enumerate(self.sheet_paths.get(self._cur_sheet(), [])):
            self.paths.addItem(f"{k + 1}. {p.name}  {PLUNGE_SYMBOL.get(p.plunge, '')}  Ø{p.tool.diameter:g} №{p.tool.number}")
            self.paths.item(k).setData(Qt.UserRole, k)
            self.paths.item(k).setIcon(kind_icon(p.tool.kind, 24))
        self.paths.blockSignals(False)

    def _refresh_view(self):
        i = self._cur_sheet()
        sel = self.view.selected_ids()
        self.view.set_data(self._ctx.get("sheet_w") or 2800, self._ctx.get("sheet_h") or 2070, self.sheet_loops.get(i, []),
                           self.sheet_paths.get(i, []), keep_view=True, machine=self._cur_machine())
        self.view.select_ids([x for x in sel])
        self._fill_paths()

    def _order_changed(self, *_):
        i = self._cur_sheet()
        old = self.sheet_paths.get(i, [])
        order = [int(self.paths.item(r).data(Qt.UserRole)) for r in range(self.paths.count())]
        if sorted(order) == list(range(len(old))):
            self.sheet_paths[i] = [old[k] for k in order]
        self._refresh_view()

    def _chosen_tool(self):
        it = self.lst_tools.currentItem()
        return self.tools[int(it.data(Qt.UserRole))] if it is not None else None

    def _make(self):
        if self.mode != "manual":
            QMessageBox.information(self, "Режим создания траекторий",
                                    "Полуавтомат и автомат — следующие этапы разработки. Пока работает ручной режим.")
            return
        ids = self.view.selected_ids()
        if not ids:
            QMessageBox.information(self, "Создание траекторий", "Выделите контуры на листе: кликом или рамкой.")
            return
        tool = self._chosen_tool()
        if tool is None:
            QMessageBox.information(self, "Создание траекторий", "Выберите фрезу в списке инструментов.")
            return
        c = self._ctx
        th = c.get("thickness") or 0.0
        if th <= 0:
            th = 16.0
            QMessageBox.information(self, "Толщина плиты", "Толщина материала не задана — принято 16 мм (Материалы → Толщина).")
        from ..cam.tools import tool_warnings
        w = tool_warnings(tool, c.get("diameter") or 0.0, th)
        if tool.kind not in READY_KINDS:
            w.append("Этот тип фрезы пока не рабочий: траектория строится как для прямой.")
        if w and QMessageBox.question(self, "Проверьте фрезу", "\n".join(w) + "\n\nВы уверены?") != QMessageBox.Yes:
            return
        kinds = {self.view.loops[k].kind for k in ids}
        dop = "drill" if kinds == {"drill"} else "pocket" if kinds == {"pocket"} else "cut"
        md = MakeDialog(len(ids), tool, {k: v for k, v in getattr(self, "_last_make", {}).items() if k != "op"}, self, dop)
        if md.exec() != QDialog.Accepted:
            return
        mk = md.values()
        self._last_make = mk
        cl = {"conv": False, "climb": True}.get(mk["climb"], tool.clockwise)
        i = self._cur_sheet()
        lst = self.sheet_paths.setdefault(i, [])
        have = {p.loop.id for p in lst}
        made = skipped = 0
        loops = {l.id: l for l in self.sheet_loops.get(i, [])}
        order = sorted(ids, key=lambda k: ({"drill": 0, "pocket": 1, "inner": 2}.get(loops[k].kind, 3), -loops[k].bbox[3], loops[k].bbox[0]))   # отверстия, затем контуры сверху вниз
        for k in order:
            if k in have:
                continue
            p = default_path(loops[k], tool, th, climb=cl, op=mk["op"], side=mk["side"], depth=mk["depth"])
            if p.contour() is None:
                skipped += 1
                continue
            lst.append(p)
            made += 1
        self._refresh_view()
        msg = f"Создано траекторий: {made}."
        if skipped:
            msg += f" Не создано {skipped}: фреза Ø{tool.diameter:g} не помещается в контур."
        n_open = getattr(self.sheet_loops.get(i), "skipped_open", 0)
        if n_open:
            msg += f" Незамкнутых линий (пазы) пропущено: {n_open}."
        self.lb_sel.setText(msg)

    def _edit_path(self):
        r = self.paths.currentRow()
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        if not (0 <= r < len(lst)):
            return
        d = PathDialog(lst[r], self.tools, self)
        if d.exec() == QDialog.Accepted:
            d.apply()
            self._refresh_view()

    def _del_path(self):
        r = self.paths.currentRow()
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        if 0 <= r < len(lst):
            del lst[r]
            self._refresh_view()

    def _start_mode(self, on: bool):
        self.view.set_mode("start" if on else "select")
        if on:
            self.view.setFocus()
            self.lb_sel.setText("Точка врезания: кликните у внешнего контура (Shift — разрешить и внутренние). G — выключить, Esc — выход.")

    def _start_picked(self, k: int, x: float, y: float):
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        if 0 <= k < len(lst):
            lst[k].start_xy = (x, y)
            self._refresh_view()
            self.lb_sel.setText(f"Точка врезания траектории {k + 1} задана вручную ({x:.1f}; {y:.1f}).")

    def _save_program(self):
        from PySide6.QtWidgets import QFileDialog
        from ..cam.post import Post
        from .cam_dialog import list_posts
        i = self._cur_sheet()
        lst = self.sheet_paths.get(i, [])
        if not lst:
            QMessageBox.information(self, "Программа", "Нет траекторий на этом листе.")
            return
        m = self.machines[self.cb_machine.currentIndex()] if self.machines else None
        posts = list_posts()
        pick = None
        if m is not None and m.post:
            pick = next((path for _t, path in posts if os.path.basename(path) == m.post), None)
        if pick is None and posts:
            from PySide6.QtWidgets import QInputDialog
            names = [t for t, _ in posts]
            n, ok = QInputDialog.getItem(self, "Пост-процессор", "Выберите пост (или задайте в «Станки…»):", names, 0, False)
            if not ok:
                return
            pick = posts[names.index(n)][1]
        if pick is None:
            QMessageBox.information(self, "Программа", "Не найден пост-процессор.")
            return
        post = Post.from_file(pick)
        c = self._ctx
        text, warns = paths_program(lst, post, f"{c.get('material', 'sheet')} лист {i + 1}", c.get("sheet_w") or 0, c.get("sheet_h") or 0,
                                    m, m.home_z if m else 50.0, m.clearance if m else 5.0)
        if not text:
            QMessageBox.warning(self, "Программа", "\n".join(warns) or "Пустая программа.")
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Сохранить программу", f"лист_{i + 1}.{post.extension}", f"*.{post.extension}")
        if not fn:
            return
        with open(fn, "w", encoding="ascii", newline="") as fh:
            fh.write(text)
        QMessageBox.information(self, "Программа", f"Сохранено: {fn}" + ("\n\n" + "\n".join(warns) if warns else ""))


class CamTab(QWidget):
    """Вкладка «ЧПУ»: по странице на каждый станок (своя ориентация, свой список фрез, все листы раскроя)."""
    back_requested = Signal()
    machines_requested = Signal()

    def __init__(self, get_context, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QTabWidget
        self.get_context = get_context
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._close_machine)
        self.btn_add = QPushButton("+")
        self.btn_add.setToolTip("Добавить станок")
        self.btn_add.setFixedWidth(34)
        self.btn_add.clicked.connect(self._add_machine)
        self.tabs.setCornerWidget(self.btn_add, Qt.TopLeftCorner)
        self.tabs.currentChanged.connect(self._tab_changed)
        lay.addWidget(self.tabs)
        self._names: list[str] = []

    def refresh(self):
        from PySide6.QtCore import QSettings
        ms = load_machines()
        names = [m.name for m in ms]
        if names != self._names:
            cur = self.tabs.tabText(self.tabs.currentIndex()) if self.tabs.count() else str(
                QSettings("CatNesting", "CatNesting").value("machine_current", "") or "")
            self.tabs.blockSignals(True)
            for k in reversed(range(self.tabs.count())):
                w = self.tabs.widget(k)
                self.tabs.removeTab(k)
                w.deleteLater()
            for m in ms:
                pg = MachinePage(self.get_context, m.name)
                pg.machines_requested.connect(self._machines_dialog)
                self.tabs.addTab(pg, m.name)
            self._names = names
            if cur in names:
                self.tabs.setCurrentIndex(names.index(cur))
            self.tabs.blockSignals(False)
        pg = self.tabs.currentWidget()
        if pg is not None:
            pg.refresh()

    def _tab_changed(self, i: int):
        from PySide6.QtCore import QSettings
        if i >= 0:
            QSettings("CatNesting", "CatNesting").setValue("machine_current", self.tabs.tabText(i))
            pg = self.tabs.widget(i)
            if pg is not None:
                pg.refresh()

    def _machines_dialog(self):
        self.machines_requested.emit()          # окно «Станки…» открывается синхронно
        self.refresh()                          # после закрытия — обновить вкладки

    def _add_machine(self):
        from PySide6.QtWidgets import QInputDialog
        from ..cam.machine import Machine, save_machine
        ms = load_machines()
        name, ok = QInputDialog.getText(self, "Новый станок", "Название станка:")
        name = name.strip()
        if not ok or not name:
            return
        if any(m.name.lower() == name.lower() for m in ms):
            QMessageBox.information(self, "Новый станок", "Станок с таким названием уже есть.")
            return
        cur = self.tabs.tabText(self.tabs.currentIndex()) if self.tabs.count() else ""
        base = next((m for m in ms if m.name == cur), None)
        d = base.to_dict() if base else {}
        d["name"] = name
        save_machine(Machine.from_dict(d))
        if base is not None and any(t.machine == cur for t in load_tools()) and QMessageBox.question(
                self, "Фрезы", f"Скопировать фрезы станка «{cur}» на «{name}»?") == QMessageBox.Yes:
            import dataclasses
            tools = load_tools()
            tools += [dataclasses.replace(t, machine=name) for t in tools if t.machine == cur]
            save_tools(tools)
        self.refresh()
        if name in self._names:
            self.tabs.setCurrentIndex(self._names.index(name))
        QMessageBox.information(self, "Новый станок", "Станок создан по образцу текущего. Ориентацию, размеры стола и пост настройте в «Станки…».")

    def _close_machine(self, i: int):
        from ..cam.machine import delete_machine
        if self.tabs.count() <= 1:
            QMessageBox.information(self, "Станки", "Нужен хотя бы один станок.")
            return
        name = self.tabs.tabText(i)
        if QMessageBox.question(self, "Удалить станок", f"Удалить станок «{name}»? Его фрезы останутся в базе, но показываться не будут.") != QMessageBox.Yes:
            return
        delete_machine(name)
        self.refresh()
