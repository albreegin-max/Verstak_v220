"""Станки: создать / изменить / удалить пресет (ориентация стола, начало координат, привязка Z, пост)."""
from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QInputDialog,
                               QLineEdit, QMessageBox, QPushButton, QVBoxLayout)

from ..cam.machine import ORIENT, ORIGINS, Z_REFS, Machine, delete_machine, load_machines, save_machine
from .cam_dialog import list_posts


def _d(lo, hi, val):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setValue(val)
    s.setDecimals(1)
    s.setSuffix(" мм")
    return s


class MachineDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Станки")
        self.setMinimumWidth(460)
        self.st = QSettings("CatNesting", "CatNesting")
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.cb = QComboBox()
        self.cb.currentIndexChanged.connect(self._load)
        b_new = QPushButton("Новый")
        b_new.clicked.connect(self._new)
        b_del = QPushButton("Удалить")
        b_del.clicked.connect(self._delete)
        top.addWidget(self.cb, 1)
        top.addWidget(b_new)
        top.addWidget(b_del)
        lay.addLayout(top)
        form = QFormLayout()
        self.name = QLineEdit()
        self.orient = QComboBox()
        for k, v in ORIENT.items():
            self.orient.addItem(v, k)
        self.origin = QComboBox()
        for k, v in ORIGINS.items():
            self.origin.addItem(v, k)
        self.zref = QComboBox()
        for k, v in Z_REFS.items():
            self.zref.addItem(v, k)
        self.tx = _d(100, 20000, 2800)
        self.ty = _d(100, 20000, 2100)
        self.post = QComboBox()
        self.post.addItem("— спросить при экспорте —", "")
        for title, path in list_posts():
            import os
            self.post.addItem(title, os.path.basename(path))
        self.home = _d(0, 500, 50)
        self.clear = _d(0, 100, 5)
        self.notes = QLineEdit()
        self.inv_y = QCheckBox("Y отрицательный (Delta/Базис: вниз от начала — минус)")
        form.addRow("Название", self.name)
        form.addRow("Ориентация стола", self.orient)
        form.addRow("Начало координат", self.origin)
        form.addRow("Привязка по Z", self.zref)
        form.addRow("", self.inv_y)
        self.park = QCheckBox("После программы ехать в начальную позицию")
        self.park.setToolTip("В конце программы шпиндель поднимется на безопасную высоту и уедет в точку ниже (координаты станка).")
        self.px = _d(-20000, 20000, 0)
        self.py = _d(-20000, 20000, 0)
        self.pz = _d(-1000, 1000, 50)
        form.addRow("", self.park)
        form.addRow("Начальная позиция X", self.px)
        form.addRow("Начальная позиция Y", self.py)
        form.addRow("Начальная позиция Z", self.pz)
        form.addRow("Поле по X", self.tx)
        form.addRow("Поле по Y", self.ty)
        form.addRow("Пост-процессор", self.post)
        form.addRow("Безопасная высота", self.home)
        form.addRow("Высота быстрых ходов", self.clear)
        form.addRow("Заметка", self.notes)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Save).setText("Сохранить станок")
        bb.button(QDialogButtonBox.Save).clicked.connect(self._save)
        bb.rejected.connect(self.accept)
        lay.addWidget(bb)
        self._fill(self.st.value("machine_current", "") or "")

    def _fill(self, select: str = ""):
        self.machines = load_machines()
        self.cb.blockSignals(True)
        self.cb.clear()
        for m in self.machines:
            self.cb.addItem(m.name)
        i = self.cb.findText(select)
        self.cb.setCurrentIndex(max(0, i))
        self.cb.blockSignals(False)
        self._load()

    def _load(self, *_):
        i = self.cb.currentIndex()
        if i < 0 or i >= len(self.machines):
            return
        m = self.machines[i]
        self.name.setText(m.name)
        for cb, v in ((self.orient, m.orientation), (self.origin, m.origin), (self.zref, m.z_ref), (self.post, m.post)):
            j = cb.findData(v)
            cb.setCurrentIndex(max(0, j))
        self.tx.setValue(m.table_x)
        self.ty.setValue(m.table_y)
        self.home.setValue(m.home_z)
        self.clear.setValue(m.clearance)
        self.notes.setText(m.notes)
        self.inv_y.setChecked(bool(m.invert_y))
        self.park.setChecked(bool(m.park))
        self.px.setValue(m.park_x)
        self.py.setValue(m.park_y)
        self.pz.setValue(getattr(m, 'park_z', 50.0))
        self.st.setValue("machine_current", m.name)

    def _collect(self) -> Machine:
        return Machine(self.name.text().strip() or "Станок", self.orient.currentData(), self.origin.currentData(),
                       self.zref.currentData(), self.tx.value(), self.ty.value(), self.post.currentData() or "",
                       self.home.value(), self.clear.value(), self.notes.text(), invert_y=self.inv_y.isChecked(),
                       park=self.park.isChecked(), park_x=self.px.value(), park_y=self.py.value(), park_z=self.pz.value())

    def _save(self):
        old = self.cb.currentText()
        m = self._collect()
        if old and old != m.name:
            delete_machine(old)
        save_machine(m)
        self._fill(m.name)

    def _new(self):
        name, ok = QInputDialog.getText(self, "Новый станок", "Название:")
        if ok and name.strip():
            save_machine(Machine(name.strip()))
            self._fill(name.strip())

    def _delete(self):
        n = self.cb.currentText()
        if n and QMessageBox.question(self, "Удалить", f"Удалить станок «{n}»?") == QMessageBox.Yes:
            delete_machine(n)
            self._fill()
