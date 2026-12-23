"""Окно «Фасады»: рецепт фасада (рамка, окно, профиль, филёнка/стекло/жалюзи/полоски) с предпросмотром и пресетами."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from ..sketch.facade import EDGES, KINDS, FacadeRecipe, build, load_presets, save_presets
from ..sketch.model import layer_color


class _Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 360)
        self.ents = []

    def set_entities(self, ents):
        self.ents = ents
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(24, 26, 32))
        if not self.ents:
            return
        bs = [e.bbox() for e in self.ents]
        x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
        x1, y1 = max(b[2] for b in bs), max(b[3] for b in bs)
        w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
        k = min((self.width() - 24) / w, (self.height() - 24) / h)
        ox = (self.width() - w * k) / 2
        oy = (self.height() + h * k) / 2
        for e in self.ents:
            o = e.outline(0.3)
            if len(o) < 2:
                continue
            path = QPainterPath()
            path.moveTo(ox + (o[0][0] - x0) * k, oy - (o[0][1] - y0) * k)
            for q in o[1:]:
                path.lineTo(ox + (q[0] - x0) * k, oy - (q[1] - y0) * k)
            col = QColor(layer_color(e.layer))
            if e.layer.startswith("B_"):
                pen = QPen(QColor(220, 90, 255), 1.4, Qt.DashLine)
            else:
                pen = QPen(col, 1.6)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)


class FacadeDialog(QDialog):
    def __init__(self, tools, W: float = 400.0, H: float = 700.0, thickness: float = 16.0, have_sel: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Фасады")
        self.tools = {t.name: t for t in tools}
        self.presets = load_presets()
        self.thickness = thickness
        self._busy = False
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left, 0)
        self.preview = _Preview()
        root.addWidget(self.preview, 1)

        row = QHBoxLayout()
        self.cb_preset = QComboBox()
        b_save = QPushButton("Сохранить как…")
        b_del = QPushButton("Удалить")
        b_save.clicked.connect(self._save_preset)
        b_del.clicked.connect(self._del_preset)
        row.addWidget(self.cb_preset, 1)
        row.addWidget(b_save)
        row.addWidget(b_del)
        left.addLayout(row)

        f = QFormLayout()
        left.addLayout(f)
        self.cb_kind = QComboBox()
        for k, v in KINDS.items():
            self.cb_kind.addItem(v, k)
        f.addRow("Тип", self.cb_kind)
        self.sp_w, self.sp_h = self._spin(W, 20, 5000), self._spin(H, 20, 5000)
        f.addRow("Ширина × высота", self._pair(self.sp_w, self.sp_h))
        self.sp_frame = self._spin(70, 5, 1000)
        self.sp_cr = self._spin(0, 0, 500)
        self.sp_ir = self._spin(0, 0, 500)
        self.sp_rise = self._spin(0, 0, 1000)
        f.addRow("Ширина рамки", self.sp_frame)
        f.addRow("Скругление углов детали", self.sp_cr)
        f.addRow("Скругление углов окна", self.sp_ir)
        f.addRow("Арка сверху (стрела)", self.sp_rise)
        self.cb_edge = QComboBox()
        for k, v in EDGES.items():
            self.cb_edge.addItem(v, k)
        self.cb_edge_tool = self._tool_combo()
        self.sp_edge = self._spin(3, 0.2, 50)
        f.addRow("Профиль кромки окна", self.cb_edge)
        f.addRow("Фреза профиля", self.cb_edge_tool)
        f.addRow("Размер профиля", self.sp_edge)
        self.sp_pd, self.cb_pt = self._spin(6, 0.5, 100), self._tool_combo()
        f.addRow("Филёнка: глубина", self.sp_pd)
        f.addRow("Филёнка: фреза", self.cb_pt)
        self.sp_reb, self.sp_rebd, self.cb_rebt = self._spin(8, 1, 100), self._spin(8, 0.5, 100), self._tool_combo()
        f.addRow("Четверть под стекло: ширина", self.sp_reb)
        f.addRow("Четверть: глубина (с изнанки)", self.sp_rebd)
        f.addRow("Четверть: фреза", self.cb_rebt)
        self.sp_pitch, self.sp_slat, self.sp_mar = self._spin(24, 2, 500), self._spin(8, 0.5, 200), self._spin(15, 0, 500)
        self.ck_vert = QCheckBox("вдоль высоты")
        self.sp_sd, self.cb_st = self._spin(3, 0.2, 100), self._tool_combo()
        f.addRow("Жалюзи/полоски: шаг", self.sp_pitch)
        f.addRow("Ширина прорези/канавки", self.sp_slat)
        f.addRow("Отступ от края окна", self.sp_mar)
        f.addRow("", self.ck_vert)
        f.addRow("Канавки: глубина", self.sp_sd)
        f.addRow("Канавки: фреза", self.cb_st)
        self.ck_sel = QCheckBox("По выбранной детали (взять её габарит, контур оставить)")
        self.ck_sel.setEnabled(have_sel)
        self.ck_sel.setChecked(have_sel)
        left.addWidget(self.ck_sel)
        self.lb = QLabel("Рельеф из STL / по профилю сечения — в следующей версии.")
        self.lb.setWordWrap(True)
        self.lb.setStyleSheet("color: #8a90a0;")
        left.addWidget(self.lb)
        left.addStretch(1)
        row2 = QHBoxLayout()
        b_ok = QPushButton("Добавить в эскиз")
        b_ok.setDefault(True)
        b_ok.clicked.connect(self.accept)
        b_no = QPushButton("Отмена")
        b_no.clicked.connect(self.reject)
        row2.addStretch(1)
        row2.addWidget(b_ok)
        row2.addWidget(b_no)
        left.addLayout(row2)

        self._fill_presets()
        for w in (self.sp_w, self.sp_h, self.sp_frame, self.sp_cr, self.sp_ir, self.sp_rise, self.sp_edge, self.sp_pd, self.sp_reb,
                  self.sp_rebd, self.sp_pitch, self.sp_slat, self.sp_mar, self.sp_sd):
            w.valueChanged.connect(self._changed)
        for w in (self.cb_kind, self.cb_edge, self.cb_edge_tool, self.cb_pt, self.cb_rebt, self.cb_st):
            w.currentIndexChanged.connect(self._changed)
        self.ck_vert.toggled.connect(self._changed)
        self.cb_preset.currentIndexChanged.connect(self._load_preset)
        self._load_preset()

    # ---- виджеты
    @staticmethod
    def _spin(v, lo, hi):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setSingleStep(1.0)
        s.setSuffix(" мм")
        s.setValue(v)
        return s

    @staticmethod
    def _pair(a, b):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(a)
        h.addWidget(b)
        return w

    def _tool_combo(self):
        c = QComboBox()
        c.addItem("— по глубине (слой NZ_) —", "")
        for n, t in self.tools.items():
            c.addItem(f"{n}  Ø{t.diameter:g}", n)
        return c

    @staticmethod
    def _set(c: QComboBox, data):
        i = c.findData(data)
        c.setCurrentIndex(max(i, 0))

    # ---- рецепт <-> виджеты
    def recipe(self) -> FacadeRecipe:
        return FacadeRecipe(
            name=self.cb_preset.currentText() or "Фасад", kind=self.cb_kind.currentData(), frame=self.sp_frame.value(),
            corner_r=self.sp_cr.value(), inner_r=self.sp_ir.value(), rise=self.sp_rise.value(),
            panel_depth=self.sp_pd.value(), panel_tool=self.cb_pt.currentData() or "",
            edge=self.cb_edge.currentData(), edge_size=self.sp_edge.value(), edge_tool=self.cb_edge_tool.currentData() or "",
            rebate=self.sp_reb.value(), rebate_depth=self.sp_rebd.value(), rebate_tool=self.cb_rebt.currentData() or "",
            pitch=self.sp_pitch.value(), slat=self.sp_slat.value(), margin=self.sp_mar.value(), vertical=self.ck_vert.isChecked(),
            strip_depth=self.sp_sd.value(), strip_tool=self.cb_st.currentData() or "")

    def _apply(self, r: FacadeRecipe):
        self._busy = True
        try:
            self._set(self.cb_kind, r.kind)
            self.sp_frame.setValue(r.frame)
            self.sp_cr.setValue(r.corner_r)
            self.sp_ir.setValue(r.inner_r)
            self.sp_rise.setValue(r.rise)
            self.sp_pd.setValue(r.panel_depth)
            self._set(self.cb_pt, r.panel_tool)
            self._set(self.cb_edge, r.edge)
            self.sp_edge.setValue(r.edge_size)
            self._set(self.cb_edge_tool, r.edge_tool)
            self.sp_reb.setValue(r.rebate)
            self.sp_rebd.setValue(r.rebate_depth)
            self._set(self.cb_rebt, r.rebate_tool)
            self.sp_pitch.setValue(r.pitch)
            self.sp_slat.setValue(r.slat)
            self.sp_mar.setValue(r.margin)
            self.ck_vert.setChecked(r.vertical)
            self.sp_sd.setValue(r.strip_depth)
            self._set(self.cb_st, r.strip_tool)
        finally:
            self._busy = False
        self._changed()

    def entities(self, x: float = 0.0, y: float = 0.0, outer: bool = True):
        return build(self.recipe(), self.sp_w.value(), self.sp_h.value(), self.thickness, x, y, self.tools, outer)

    def _changed(self, *_):
        if not self._busy:
            self.preview.set_entities(self.entities())

    # ---- пресеты
    def _fill_presets(self):
        self.cb_preset.blockSignals(True)
        self.cb_preset.clear()
        for r in self.presets:
            self.cb_preset.addItem(r.name)
        self.cb_preset.blockSignals(False)

    def _load_preset(self, *_):
        i = self.cb_preset.currentIndex()
        if 0 <= i < len(self.presets):
            self._apply(self.presets[i])

    def _save_preset(self):
        name, ok = QInputDialog.getText(self, "Пресет фасада", "Название:", text=self.cb_preset.currentText())
        if not ok or not name.strip():
            return
        r = self.recipe()
        r.name = name.strip()
        for i, q in enumerate(self.presets):
            if q.name == r.name:
                self.presets[i] = r
                break
        else:
            self.presets.append(r)
        try:
            save_presets(self.presets)
        except OSError as ex:
            QMessageBox.warning(self, "Пресеты", f"Не удалось сохранить: {ex}")
        self._fill_presets()
        self.cb_preset.setCurrentIndex(next(i for i, q in enumerate(self.presets) if q.name == r.name))

    def _del_preset(self):
        i = self.cb_preset.currentIndex()
        if 0 <= i < len(self.presets) and len(self.presets) > 1:
            del self.presets[i]
            try:
                save_presets(self.presets)
            except OSError:
                pass
            self._fill_presets()
            self._load_preset()
