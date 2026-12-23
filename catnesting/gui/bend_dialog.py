"""Окно «Гнутая деталь»: радиус, угол, остаток → плоская заготовка с канавками под изгиб (и вторая, наружная, для двойного слоя)."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)

from ..sketch.bend import BendRecipe, build_bend
from .facade_dialog import _Preview


class BendDialog(QDialog):
    def __init__(self, tools, thickness: float = 16.0, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Гнутая деталь")
        self.tools = [t for t in tools if t.kind in ("straight", "spiral_up", "spiral_down", "compression")] or list(tools)
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left)
        self.preview = _Preview()
        root.addWidget(self.preview, 1)
        f = QFormLayout()
        left.addLayout(f)
        self.sp = {}
        for key, label, v, lo, hi in (("width", "Ширина (вдоль оси изгиба)", 300, 10, 5000), ("thickness", "Толщина материала", thickness, 2, 60),
                                      ("radius", "Радиус изгиба (внутренний)", 150, 5, 5000), ("angle", "Угол изгиба, °", 90, 5, 180),
                                      ("residual", "Остаток под канавкой", 1.5, 0.3, 20), ("flat_a", "Плоский участок до", 50, 0, 2000),
                                      ("flat_b", "Плоский участок после", 50, 0, 2000)):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(1)
            s.setSingleStep(1.0)
            s.setValue(v)
            s.valueChanged.connect(self._upd)
            self.sp[key] = s
            f.addRow(label, s)
        self.cb_tool = QComboBox()
        for t in self.tools:
            self.cb_tool.addItem(f"{t.name}  Ø{t.diameter:g}", t)
        self.cb_tool.currentIndexChanged.connect(self._upd)
        f.addRow("Фреза канавок (прямая)", self.cb_tool)
        self.ck2 = QCheckBox("Двойной слой: добавить наружную деталь (радиус + толщина)")
        self.ck2.toggled.connect(self._upd)
        left.addWidget(self.ck2)
        self.lb = QLabel()
        self.lb.setWordWrap(True)
        left.addWidget(self.lb)
        note = QLabel("Деталь кладётся на станок канавками вверх. Канавки выходят за кромки на радиус фрезы + 1 мм.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #8a90a0;")
        left.addWidget(note)
        left.addStretch(1)
        row = QHBoxLayout()
        ok, no = QPushButton("Добавить в эскиз"), QPushButton("Отмена")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(ok)
        row.addWidget(no)
        left.addLayout(row)
        self._upd()

    def recipe(self) -> BendRecipe:
        t = self.cb_tool.currentData()
        v = {k: s.value() for k, s in self.sp.items()}
        return BendRecipe(tool=t.name if t else "", tool_d=t.diameter if t else 3.0, two_layers=self.ck2.isChecked(), **v)

    def entities(self, x=0.0, y=0.0):
        return build_bend(self.recipe(), x, y)

    def _upd(self, *_):
        ents, info = self.entities()
        self.preview.set_entities(ents)
        txt = (f"Канавок: {info['n']} на каждую деталь, шаг {info['pitch']:.1f} мм, глубина {info['depth']:.1f} мм.\n"
               f"Угол на канавку {info['each_deg']:.1f}° (канавка смыкается при {info['phi_deg']:.1f}°). "
               f"Длина заготовки {info['total_len']:.1f} мм" + (f" и {info['layers'][1]['total_len']:.1f} мм (наружная)." if self.ck2.isChecked() else "."))
        if info["warn"]:
            txt += "\n⚠ " + "\n⚠ ".join(info["warn"])
        self.lb.setText(txt)
