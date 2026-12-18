"""Панель свойств эскиза (как в CorelDRAW): положение по якорю, размер, масштаб, поворот, шаг стрелок.
Все поля понимают калькулятор: «50», «+10», «*2», «/4», «- 5», «100/3»."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QToolButton,
                               QWidget)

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
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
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
        for w in (self.fx, self.fy, self.fw, self.fh, self.fs, self.fa, self.bl, self.br, self.lock):
            w.setEnabled(on)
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
