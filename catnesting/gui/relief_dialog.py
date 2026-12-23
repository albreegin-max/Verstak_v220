"""Окно «Рельеф»: STL (вид сверху → карта высот) или профиль сечения, выдавленный вдоль контура."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QCheckBox, QWidget)


class ReliefDialog(QDialog):
    def __init__(self, tools, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Гравировка рельефа")
        self.tools = [t for t in tools if t.kind in ("ball", "v_bit", "roundover", "custom")] or list(tools)
        f = QFormLayout(self)
        self.cb_src = QComboBox()
        self.cb_src.addItem("Профиль сечения вдоль контура", "profile")
        self.cb_src.addItem("Модель STL (вид сверху)", "stl")
        f.addRow("Источник", self.cb_src)
        self.ed_stl = QLineEdit()
        b = QPushButton("Файл…")
        b.clicked.connect(self._browse)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.ed_stl, 1)
        h.addWidget(b)
        self.row_stl = row
        f.addRow("STL", row)
        self.cb_prof = QComboBox()
        for k, v in (("bevel", "Скос"), ("round", "Радиус (галтель)"), ("step", "Ступень"), ("custom", "Свой: расстояние:глубина")):
            self.cb_prof.addItem(v, k)
        f.addRow("Профиль", self.cb_prof)
        self.ed_custom = QLineEdit("0:0; 5:2; 10:3")
        f.addRow("Точки профиля, мм", self.ed_custom)
        self.sp_w = self._spin(10, 0.5, 500)
        self.sp_d = self._spin(4, 0.2, 100)
        self.sp_allow = self._spin(0, -2, 5)
        self.sp_step = self._spin(0.5, 0.1, 2)
        self.sp_step.setDecimals(2)
        self.ck_inv = QCheckBox("инвертировать (выступы углубить)")
        self.cb_tool = QComboBox()
        for t in self.tools:
            self.cb_tool.addItem(f"{t.name}  Ø{t.diameter:g}", t)
        f.addRow("Ширина профиля", self.sp_w)
        f.addRow("Глубина рельефа", self.sp_d)
        f.addRow("Припуск (+ оставить)", self.sp_allow)
        f.addRow("Шаг карты высот", self.sp_step)
        f.addRow("", self.ck_inv)
        f.addRow("Фреза", self.cb_tool)
        self.lb = QLabel("Фреза идёт как по выборке, но с учётом высот: чернов с припуском, затем чистовой растровый проход. "
                         "Карта высот сохраняется в Документы\\CatNesting\\relief.")
        self.lb.setWordWrap(True)
        f.addRow(self.lb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.cb_src.currentIndexChanged.connect(self._upd)
        self.cb_prof.currentIndexChanged.connect(self._upd)
        self._upd()

    @staticmethod
    def _spin(v, lo, hi):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setSuffix(" мм")
        s.setValue(v)
        return s

    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Модель рельефа", "", "STL (*.stl);;Все файлы (*)")
        if p:
            self.ed_stl.setText(p)

    def _upd(self, *_):
        stl = self.cb_src.currentData() == "stl"
        self.row_stl.setEnabled(stl)
        self.cb_prof.setEnabled(not stl)
        self.sp_w.setEnabled(not stl and self.cb_prof.currentData() != "custom")
        self.ed_custom.setEnabled(not stl and self.cb_prof.currentData() == "custom")
        self.ck_inv.setEnabled(stl)

    def tool(self):
        return self.cb_tool.currentData()

    def custom_points(self):
        out = []
        for part in self.ed_custom.text().replace(",", ".").split(";"):
            if ":" in part:
                a, b = part.split(":", 1)
                try:
                    out.append((float(a), float(b)))
                except ValueError:
                    pass
        return out
