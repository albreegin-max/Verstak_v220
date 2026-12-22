"""Раздел «Производство»: раскрой и ЧПУ в одном месте. Сверху шаги «Раскрой → Траектории → Программа» и выбор станка.

Внутри — прежние рабочие виджеты: раскладка листа (шаг 1) и страница станка (шаги 2 и 3: на втором — фрезы, слои,
создание и правка траекторий; на третьем — проверка, 3D-симуляция и сохранение G-кода). Ничего не пересоздаётся:
лист и траектории остаются на месте при переключении шагов."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QToolButton, QVBoxLayout, QWidget

STEPS = ("Раскрой", "Траектории", "Программа")


class ProductionTab(QWidget):
    step_changed = Signal(int)

    def __init__(self, layout_widget: QWidget, cam_tab, parent=None):
        super().__init__(parent)
        self.cam_tab = cam_tab
        self._step = 0
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        bar = QWidget()
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(12, 6, 12, 4)
        hl.setSpacing(6)
        self.btn_steps: list[QToolButton] = []
        for i, name in enumerate(STEPS):
            b = QToolButton()
            b.setObjectName("ModeBtn")
            b.setText(f"{i + 1}  {name}")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=i: self.set_step(k))
            hl.addWidget(b)
            self.btn_steps.append(b)
            if i < len(STEPS) - 1:
                sep = QLabel("›")
                sep.setStyleSheet("color:#8d94a0;")
                hl.addWidget(sep)
        self.btn_steps[0].setChecked(True)
        hl.addStretch(1)
        self.lb_machine = QLabel("Станок:")
        self.cb_machine = QComboBox()
        self.cb_machine.setMinimumWidth(170)
        self.cb_machine.setToolTip("Станок, под который делаются траектории и программа")
        self.btn_add = QPushButton("+")
        self.btn_add.setFixedWidth(30)
        self.btn_add.setToolTip("Добавить станок")
        self.btn_del = QPushButton("×")
        self.btn_del.setFixedWidth(30)
        self.btn_del.setToolTip("Удалить выбранный станок")
        for w in (self.lb_machine, self.cb_machine, self.btn_add, self.btn_del):
            hl.addWidget(w)
        root.addWidget(bar)
        self.stack = QStackedWidget()
        self.stack.addWidget(layout_widget)
        self.stack.addWidget(cam_tab)
        root.addWidget(self.stack, 1)

        cam_tab.tabs.tabBar().setVisible(False)             # станки выбираются списком в шапке
        cam_tab.btn_add.setVisible(False)
        cam_tab.names_changed.connect(self._sync_machines)
        self.cb_machine.currentIndexChanged.connect(self._machine_picked)
        self.btn_add.clicked.connect(cam_tab._add_machine)
        self.btn_del.clicked.connect(lambda: cam_tab._close_machine(cam_tab.tabs.currentIndex()))
        self._set_machine_bar(False)

    # ---- шаги
    def step(self) -> int:
        return self._step

    def set_step(self, k: int):
        k = max(0, min(len(STEPS) - 1, int(k)))
        self._step = k
        for i, b in enumerate(self.btn_steps):
            b.setChecked(i == k)
        self.stack.setCurrentIndex(0 if k == 0 else 1)
        self._set_machine_bar(k > 0)
        if k > 0:
            self.cam_tab.refresh()
            self.cam_tab.set_phase("program" if k == 2 else "paths")
        self.step_changed.emit(k)

    def activated(self):
        """Раздел открыт: на ЧПУ-шагах подтянуть листы и станки."""
        if self._step > 0:
            self.cam_tab.refresh()

    # ---- станки
    def _set_machine_bar(self, on: bool):
        for w in (self.lb_machine, self.cb_machine, self.btn_add, self.btn_del):
            w.setVisible(on)

    def _sync_machines(self):
        names = list(self.cam_tab._names)
        cur = self.cam_tab.tabs.currentIndex()
        self.cb_machine.blockSignals(True)
        self.cb_machine.clear()
        for n in names:
            self.cb_machine.addItem(n)
        if 0 <= cur < len(names):
            self.cb_machine.setCurrentIndex(cur)
        self.cb_machine.blockSignals(False)

    def _machine_picked(self, i: int):
        if i >= 0 and i != self.cam_tab.tabs.currentIndex():
            self.cam_tab.tabs.setCurrentIndex(i)
