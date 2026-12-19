"""Панель свойств эскиза (как в CorelDRAW): положение по якорю, размер, масштаб, поворот, шаг стрелок.
Все поля понимают калькулятор: «50», «+10», «*2», «/4», «- 5», «100/3»."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QToolButton, QVBoxLayout, QWidget)

from ..sketch import props as P
from ..sketch.ops import calc


class _Field(QLineEdit):
    """Числовое поле с калькулятором. Enter или уход фокуса — применить."""
    applied = Signal(float)

    def __init__(self, tip: str, width: int = 82):
        super().__init__()
        self.setFixedWidth(width)
        self.setToolTip(tip + "\n\nКалькулятор: «50» — задать; «+10», «*2», «/4» — изменить текущее; «- 5» — вычесть; «100/3+2» — выражение.")
        self.cur = 0.0
        self.editingFinished.connect(self._done)

    def set_value(self, v: float, text: str | None = None):
        self.cur = float(v)
        if not self.hasFocus():
            self.setText(text if text is not None else f"{v:.3f}".rstrip("0").rstrip("."))

    def _done(self):
        t = self.text().strip()
        if not t:
            return
        v = calc(t, self.cur)
        if v is not None and abs(v - self.cur) > 1e-9:
            self.applied.emit(v)
        else:
            self.set_value(self.cur)


class PropBar(QWidget):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab                                   # SketchTab: sk, view, lb_status
        self.anchor = "bl"
        self._busy = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(3)
        lay = QHBoxLayout()
        lay.setSpacing(6)
        outer.addLayout(lay)
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        outer.addLayout(row2)
        self.fx = _Field("X — положение выбранной точки (якоря) объекта, мм")
        self.fy = _Field("Y — положение выбранной точки (якоря) объекта, мм")
        self.fw = _Field("Ширина, мм")
        self.fh = _Field("Высота, мм")
        self.fs = _Field("Масштаб в % от текущего размера (100 — без изменений). Применяется Enter, затем поле возвращается к 100.", 64)
        self.fa = _Field("Угол поворота, ° (против часовой): применяется вокруг якоря и сбрасывается в 0.\n«Кратно» — округлить до шага; удерживайте Alt — свободно.", 64)
        for w, name in ((self.fx, "X"), (self.fy, "Y")):
            lay.addWidget(QLabel(name))
            lay.addWidget(w)
        grid = QGridLayout()                             # якорь 3×3
        grid.setSpacing(1)
        self.abtn: dict[str, QToolButton] = {}
        for i, a in enumerate(P.ANCHORS):
            b = QToolButton()
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFixedSize(14, 14)
            b.setFocusPolicy(Qt.NoFocus)
            b.setToolTip(f"Якорь: {P.ANCHOR_NAMES[a]}.\nОт него читаются X/Y и вокруг него делается поворот и изменение размера.")
            b.clicked.connect(lambda _=False, k=a: self._set_anchor(k))
            grid.addWidget(b, i // 3, i % 3)
            self.abtn[a] = b
        self.abtn[self.anchor].setChecked(True)
        lay.addLayout(grid)
        lay.addSpacing(8)
        for w, name in ((self.fw, "Ш"), (self.fh, "В")):
            lay.addWidget(QLabel(name))
            lay.addWidget(w)
        self.lock = QToolButton()
        self.lock.setText("🔗")
        self.lock.setCheckable(True)
        self.lock.setChecked(True)
        self.lock.setFocusPolicy(Qt.NoFocus)
        self.lock.setToolTip("Сохранять пропорции: изменили ширину или высоту — вторая сторона меняется пропорционально.")
        lay.addWidget(self.lock)
        lay.addWidget(QLabel("%"))
        lay.addWidget(self.fs)
        lay.addSpacing(8)
        lay.addWidget(QLabel("Угол"))
        lay.addWidget(self.fa)
        self.bl = QToolButton()
        self.br = QToolButton()
        for b, txt, sgn, tip in ((self.bl, "⟲", 1, "Повернуть против часовой на шаг"), (self.br, "⟳", -1, "Повернуть по часовой на шаг")):
            b.setText(txt)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, s=sgn: self._rot_step(s))
            lay.addWidget(b)
        self.rstep = QDoubleSpinBox()
        self.rstep.setRange(0.1, 180)
        self.rstep.setValue(15)
        self.rstep.setSuffix(" °")
        self.rstep.setToolTip("Шаг поворота")
        self.rstep.setFixedWidth(70)
        lay.addWidget(self.rstep)
        self.mult = QCheckBox("кратно")
        self.mult.setChecked(True)
        self.mult.setToolTip("Угол в поле округляется до кратного шагу. Alt при вводе — свободный угол.")
        lay.addWidget(self.mult)
        lay.addSpacing(8)
        lay.addWidget(QLabel("Шаг ←↑↓→"))
        self.step = QDoubleSpinBox()
        self.step.setRange(0.01, 1000)
        self.step.setDecimals(2)
        self.step.setValue(1.0)
        self.step.setSuffix(" мм")
        self.step.setFixedWidth(80)
        self.step.setToolTip("Шаг сдвига выбранного стрелками. Shift — ×10, Ctrl — ÷10.")
        lay.addWidget(self.step)
        lay.addStretch(1)
        # ---- вторая строка: линия и заливка (только вид и чертёж, на ЧПУ не влияют)
        row2.addWidget(QLabel("Линия"))
        self.bcol = QToolButton()
        self.bcol.setFixedSize(40, 24)
        self.bcol.setFocusPolicy(Qt.NoFocus)
        self.bcol.setToolTip("Цвет линии выбранных объектов (по умолчанию — цвет слоя).\nНа ЧПУ и раскрой не влияет — операция определяется слоем.")
        m = QMenu(self.bcol)
        m.addAction("Цвет…").triggered.connect(self._pick_line_color)
        m.addAction("Как у слоя").triggered.connect(lambda: self._style(color=""))
        self.bcol.setMenu(m)
        self.bcol.setPopupMode(QToolButton.MenuButtonPopup)
        self.bcol.clicked.connect(self._pick_line_color)
        row2.addWidget(self.bcol)
        self.cw = QComboBox()
        self.cw.setFixedWidth(120)
        self.cw.setFocusPolicy(Qt.NoFocus)
        self.cw.setToolTip("Толщина линии, мм. «Обычная» — тонкая линия по умолчанию.")
        self.cw.addItem("Обычная", 0.0)
        for v in (0.1, 0.2, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 10.0):
            self.cw.addItem(f"{v:g} мм", v)
        self.cw.activated.connect(lambda _i: self._style(lw=float(self.cw.currentData() or 0.0)))
        row2.addWidget(self.cw)
        row2.addSpacing(10)
        row2.addWidget(QLabel("Заливка"))
        self.bfill = QToolButton()
        self.bfill.setFixedSize(56, 24)
        self.bfill.setFocusPolicy(Qt.NoFocus)
        self.bfill.setPopupMode(QToolButton.InstantPopup)
        self.bfill.setToolTip("Заливка замкнутых контуров цветом или материалом (только вид на экране).\nВ раскрой и на ЧПУ не попадает.")
        self.bfill.setText("нет")
        self.fill_menu = QMenu(self.bfill)
        self.fill_menu.aboutToShow.connect(self._fill_menu_fill)
        self.bfill.setMenu(self.fill_menu)
        row2.addWidget(self.bfill)
        row2.addStretch(1)
        self.fx.applied.connect(lambda v: self._apply(lambda ids: P.set_position(self.sk, ids, self.anchor, x=v)))
        self.fy.applied.connect(lambda v: self._apply(lambda ids: P.set_position(self.sk, ids, self.anchor, y=v)))
        self.fw.applied.connect(lambda v: self._apply(lambda ids: P.set_size(self.sk, ids, self.anchor, w=v, lock=self.lock.isChecked())))
        self.fh.applied.connect(lambda v: self._apply(lambda ids: P.set_size(self.sk, ids, self.anchor, h=v, lock=self.lock.isChecked())))
        self.fs.applied.connect(lambda v: self._apply(lambda ids: P.scale_percent(self.sk, ids, self.anchor, v)))
        self.fa.applied.connect(self._angle)
        self.refresh()

    @property
    def sk(self):
        return self.tab.sk

    def _ids(self):
        return set(self.tab.view.sel)

    def _set_anchor(self, a: str):
        self.anchor = a
        self.refresh()

    def _apply(self, fn):
        ids = self._ids()
        if not ids or self._busy:
            return
        self._busy = True
        try:
            fn(ids)
            self.tab.view.rebuild()
        finally:
            self._busy = False
        self.refresh()

    def _angle(self, v: float):
        free = bool(QApplication.keyboardModifiers() & Qt.AltModifier)
        self._apply(lambda ids: P.rotate(self.sk, ids, self.anchor, v, self.rstep.value(), self.mult.isChecked() and not free))

    def _rot_step(self, sgn: int):
        self._apply(lambda ids: P.rotate(self.sk, ids, self.anchor, sgn * self.rstep.value()))

    def nudge(self, ux: int, uy: int, factor: float):
        self._apply(lambda ids: P.nudge(self.sk, ids, ux, uy, self.step.value(), factor))

    def refresh(self):
        ids = self._ids()
        box = P.sel_box(self.sk, ids) if ids else None
        on = box is not None
        for w in (self.fx, self.fy, self.fw, self.fh, self.fs, self.fa, self.bl, self.br, self.lock, self.bcol, self.cw, self.bfill):
            w.setEnabled(on)
        first = next((e for e in self.sk.entities if e.id in ids), None) if on else None
        col = first.color if first is not None and first.color else ""
        self.bcol.setStyleSheet(f"background:{col};" if col else "")
        self.bcol.setText("" if col else "слой")
        if first is not None:
            self.cw.blockSignals(True)
            i = min(range(self.cw.count()), key=lambda k: abs(float(self.cw.itemData(k)) - first.lw))
            self.cw.setCurrentIndex(i)
            self.cw.blockSignals(False)
            f = first.fill
            self.bfill.setText("нет" if not f else ("цвет" if f.startswith("#") else "матер."))
            self.bfill.setStyleSheet(f"background:{f};" if f.startswith("#") else "")
        if not on:
            for w in (self.fx, self.fy, self.fw, self.fh):
                w.cur = 0.0
                w.setText("")
            self.fs.cur, self.fa.cur = 100.0, 0.0
            self.fs.setText("100")
            self.fa.setText("0")
            return
        x, y = P.anchor_point(box, self.anchor)
        self.fx.set_value(x)
        self.fy.set_value(y)
        self.fw.set_value(box[2] - box[0])
        self.fh.set_value(box[3] - box[1])
        self.fs.cur, self.fa.cur = 100.0, 0.0
        if not self.fs.hasFocus():
            self.fs.setText("100")
        if not self.fa.hasFocus():
            self.fa.setText("0")

    # ------------------------------------------------------------------ линия и заливка
    def _style(self, **kw):
        ids = self._ids()
        if not ids:
            return
        self.sk.snapshot()
        for e in self.sk.entities:
            if e.id in ids:
                for k, v in kw.items():
                    setattr(e, k, v)
        self.tab.view.rebuild()

    def _pick_line_color(self):
        first = next((e for e in self.sk.entities if e.id in self._ids()), None)
        c = QColorDialog.getColor(QColor(first.color) if first is not None and first.color else QColor("#4fa3ff"), self, "Цвет линии")
        if c.isValid():
            self._style(color=c.name())

    def _pick_fill_color(self):
        first = next((e for e in self.sk.entities if e.id in self._ids()), None)
        init = QColor(first.fill) if first is not None and first.fill.startswith("#") else QColor("#c8b48c")
        c = QColorDialog.getColor(init, self, "Цвет заливки")
        if c.isValid():
            self._style(fill=c.name())

    def _fill_menu_fill(self):
        m = self.fill_menu
        m.clear()
        m.addAction("Без заливки").triggered.connect(lambda: self._style(fill=""))
        m.addAction("Цвет…").triggered.connect(self._pick_fill_color)
        m.addSeparator()
        try:
            mats = list(self.tab.materials())
        except Exception:  # noqa: BLE001
            mats = []
        sub = m.addMenu("Материал")
        if not mats:
            sub.setEnabled(False)
        for name, _t in mats:
            sub.addAction(name).triggered.connect(lambda _=False, n=name: self._style(fill="mat:" + n))
