"""Боковые панели рисовалки в духе CorelDRAW: «Углы» и «Выровнять и распределить»."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton,
                               QToolButton, QVBoxLayout, QWidget)

from ..sketch import arrange as A
from ..sketch import corners as C
from .sketch_icons import bind


def _spin(v: float, lo: float = 0.0, hi: float = 5000.0, suffix: str = " мм", dec: int = 2) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSuffix(suffix)
    s.setValue(v)
    s.setKeyboardTracking(False)
    return s


class CornersPanel(QWidget):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        self.rb = {}
        for key, text, tip in ((C.ROUND, "Скругление", "Дуга, касательная к обеим сторонам угла"),
                               (C.SCALLOP, "Выемка", "Дуга внутрь контура с центром в вершине угла (радиус = отступ по сторонам)"),
                               (C.CHAMFER, "Фаска", "Прямой срез угла; длины по сторонам A и B")):
            r = QRadioButton(text)
            r.setToolTip(tip)
            r.toggled.connect(self._mode)
            lay.addWidget(r)
            self.rb[key] = r
        self.rb[C.ROUND].setChecked(True)
        f = QFormLayout()
        self.r = _spin(5.0, 0.01)
        self.r.setToolTip("Радиус скругления или выемки, мм")
        f.addRow("Радиус:", self.r)
        lay.addLayout(f)
        lay.addWidget(QLabel("<b>Длина фаски</b>"))
        fa = QGridLayout()
        self.a = _spin(5.0, 0.01)
        self.b = _spin(5.0, 0.01)
        self.lock = QToolButton()
        self.lock.setText("🔗")
        self.lock.setCheckable(True)
        self.lock.setChecked(True)
        self.lock.setToolTip("Одинаковая длина по обеим сторонам")
        self.lock.setFocusPolicy(Qt.NoFocus)
        self.a.valueChanged.connect(lambda v: self.lock.isChecked() and self.b.setValue(v))
        fa.addWidget(QLabel("A:"), 0, 0)
        fa.addWidget(self.a, 0, 1)
        fa.addWidget(QLabel("B:"), 1, 0)
        fa.addWidget(self.b, 1, 1)
        fa.addWidget(self.lock, 0, 2, 2, 1)
        lay.addLayout(fa)
        self.btn = QPushButton("Применить")
        self.btn.setObjectName("Primary")
        self.btn.setToolTip("Применить ко всем углам выбранных объектов.\nВ режиме «Узлы» — только к выбранным узлам.")
        self.btn.clicked.connect(self.apply)
        lay.addWidget(self.btn)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        lay.addStretch(1)
        self._mode()

    def mode(self) -> str:
        return next(k for k, r in self.rb.items() if r.isChecked())

    def _mode(self, *_):
        ch = self.rb[C.CHAMFER].isChecked() if hasattr(self, "rb") and C.CHAMFER in self.rb else False
        for w in (getattr(self, "a", None), getattr(self, "b", None), getattr(self, "lock", None)):
            if w is not None:
                w.setEnabled(ch)
        if hasattr(self, "r"):
            self.r.setEnabled(not ch)

    def apply(self):
        v = self.tab.view
        ents = [e for e in self.tab.sk.entities if e.id in v.sel]
        if not ents:
            self.note.setText("Выберите объекты (инструмент «Выбор»).")
            return
        only = None
        if v.tool == "node" and v.ne.sel and v.ne.is_path():
            only = set(v.ne.sel)
            ents = [v.ne.ent()]
        joined = 0
        if len(ents) >= 2 and not (v.tool == "node" and only is not None):       # отдельные линии, сходящиеся концами, сначала склеиваем в одну ломаную
            ids = {e.id for e in ents}
            joined = self.tab.sk.join_open(0.05, ids)
            if joined:
                v.sel = (v.sel - ids) | set(self.tab.sk.joined_ids) | {i for i in ids if self.tab.sk.get(i) is not None}
                v.order = [i for i in v.order if i in v.sel]
                ents = [e for e in self.tab.sk.entities if e.id in v.sel]
        self.tab.sk.snapshot()
        n = 0
        for e in ents:
            n += C.apply(e, self.mode(), self.r.value(), self.a.value(), self.b.value(), only)
        if v.tool == "node":
            v.ne.sel, v.ne.seg = set(), None
        v.rebuild()
        self.note.setText((f"Склеено линий в ломаную: {joined}. " if joined else "") + (f"Обработано углов: {n}." if n else "Подходящих углов нет: углы берутся между двумя прямыми сегментами "
                          "(окружности, дуги и места рядом с дугами пропускаются; слишком большой радиус урезается)."))
        self.tab.lb_status.setText(self.note.text())


class AlignPanel(QWidget):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Выровнять</b>"))
        row = QHBoxLayout()
        for mode, text, tip in (("left", "⇤", "По левому краю"), ("hcenter", "↔", "По центру по горизонтали"), ("right", "⇥", "По правому краю"),
                                ("top", "⤒", "По верхнему краю"), ("vcenter", "↕", "По центру по вертикали"), ("bottom", "⤓", "По нижнему краю")):
            b = QToolButton()
            bind(b.setIcon, "al_" + mode, 26)
            b.setIconSize(QSize(26, 26))
            b.setToolTip(tip)
            b.setMinimumSize(40, 36)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, m=mode: self._align(m))
            row.addWidget(b)
        lay.addLayout(row)
        f = QFormLayout()
        self.ref = QComboBox()
        for key, text in (("sel", "Выбранных (общая рамка)"), ("active", "Активного (последний выбранный)"), ("origin", "Начала координат"),
                          ("point", "Точки X / Y")):
            self.ref.addItem(text, key)
        self.ref.currentIndexChanged.connect(self._ref)
        f.addRow("Относительно:", self.ref)
        self.px, self.py = _spin(0.0, -100000, 100000), _spin(0.0, -100000, 100000)
        f.addRow("X:", self.px)
        f.addRow("Y:", self.py)
        lay.addLayout(f)
        lay.addSpacing(6)
        lay.addWidget(QLabel("<b>Распределить</b>"))
        for axis, title in (("x", "по горизонтали"), ("y", "по вертикали")):
            lay.addWidget(QLabel(title))
            r = QHBoxLayout()
            for how, text, tip in (("min", "▏", "Равные шаги по левым/нижним краям"), ("center", "┃", "Равные шаги по центрам"),
                                   ("max", "▕", "Равные шаги по правым/верхним краям"), ("gap", "↔", "Равные промежутки между объектами")):
                b = QToolButton()
                bind(b.setIcon, f"di_{how}_{axis}", 26)
                b.setIconSize(QSize(26, 26))
                b.setToolTip(tip)
                b.setMinimumSize(40, 36)
                b.setFocusPolicy(Qt.NoFocus)
                b.clicked.connect(lambda _=False, a=axis, h=how: self._dist(a, h))
                r.addWidget(b)
            lay.addLayout(r)
        lay.addSpacing(6)
        lay.addWidget(QLabel("<b>Интервал и зона</b>"))
        g = QFormLayout()
        self.gap = _spin(10.0, -10000, 10000)
        self.gap.setToolTip("Промежуток между соседними объектами")
        g.addRow("Интервал:", self.gap)
        lay.addLayout(g)
        r = QHBoxLayout()
        for axis, text in (("x", "Расставить по X"), ("y", "Расставить по Y")):
            b = QPushButton(text)
            b.setToolTip("Поставить выбранные подряд с заданным интервалом, начиная с первого")
            b.clicked.connect(lambda _=False, a=axis: self._dist(a, "fixed"))
            r.addWidget(b)
        lay.addLayout(r)
        r = QHBoxLayout()
        for axis, text in (("x", "В зону по X"), ("y", "В зону по Y")):
            b = QPushButton(text)
            b.setToolTip("Зона — последний выбранный объект (например, нарисованный прямоугольник): остальные выбранные\n"
                         "расставляются внутри него с равными промежутками.")
            b.clicked.connect(lambda _=False, a=axis: self._dist(a, "zone"))
            r.addWidget(b)
        lay.addLayout(r)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        lay.addStretch(1)
        self._ref()

    def _ref(self, *_):
        on = self.ref.currentData() == "point"
        self.px.setEnabled(on)
        self.py.setEnabled(on)

    def _ids(self):
        v = self.tab.view
        return set(v.sel), (v.order[-1] if v.order else None)

    def _done(self, n: int, what: str):
        self.tab.view.rebuild()
        msg = f"{what}: объектов сдвинуто {n}." if n else f"{what}: двигать нечего (уже на месте или выбрано меньше двух объектов)."
        self.note.setText(msg)
        self.tab.lb_status.setText(msg)

    def _align(self, mode: str):
        ids, act = self._ids()
        if not ids:
            self.note.setText("Выберите объекты.")
            return
        n = A.align(self.tab.sk, ids, mode, self.ref.currentData(), act, (self.px.value(), self.py.value()))
        self._done(n, "Выровнено")

    def _dist(self, axis: str, how: str):
        ids, act = self._ids()
        if len(self.tab.sk.group_ids(ids)) < 2:
            self.note.setText("Для распределения выберите минимум два объекта.")
            return
        zone = None
        if how == "zone":
            if act is None:
                return
            us = A.units(self.tab.sk, {act})
            zone = us[0][1]
            ids = set(self.tab.sk.group_ids(ids)) - set(us[0][0])
        n = A.distribute(self.tab.sk, ids, axis, how, self.gap.value(), zone)
        self._done(n, "Распределено")
