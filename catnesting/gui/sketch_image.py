"""Растровая подложка эскиза: картинка кладётся на холст в миллиметрах — рисовать или обводить по ней контур.
Картинка не входит в эскиз (в DXF/ЧПУ не уходит), её можно обрезать по рамке или по выбранному замкнутому контуру."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QVBoxLayout)


class ImageLayer:
    def __init__(self, path: str, pm: QPixmap, x: float, y: float, w: float):
        self.path = path
        self.pm = pm
        self.x, self.y = float(x), float(y)            # левый нижний угол, мм
        self.w = float(w)
        self.h = float(w) * pm.height() / max(1, pm.width())
        self.opacity = 0.6
        self.visible = True
        self.clip: QPainterPath | None = None           # в мм (сцена); None — без обрезки
        self.clip_note = ""

    @property
    def aspect(self) -> float:
        return self.pm.height() / max(1, self.pm.width())

    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.w, self.h)

    def set_clip_rect(self, x0, y0, x1, y1):
        r = QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))
        self.clip = QPainterPath()
        self.clip.addRect(r)
        self.clip_note = f"рамка {r.width():g}×{r.height():g} мм"

    def set_clip_outlines(self, outlines, note="контур"):
        """outlines: список замкнутых ломаных [(x, y), …]; внутри них картинка видна (чётно-нечётно, дырки работают)."""
        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)
        n = 0
        for pts in outlines:
            if len(pts) >= 3:
                path.addPolygon(QPolygonF([QPointF(float(a), float(b)) for a, b in pts]))
                path.closeSubpath()
                n += 1
        self.clip = path if n else None
        self.clip_note = f"{note}: {n}" if n else ""

    def paint(self, p):
        if not self.visible:
            return
        p.save()
        if self.clip is not None:
            p.setClipPath(self.clip, Qt.IntersectClip)
        p.setOpacity(self.opacity)
        p.translate(self.x, self.y + self.h)            # сцена: Y вверх, картинка — вниз головой, переворачиваем
        p.scale(self.w / max(1, self.pm.width()), -self.h / max(1, self.pm.height()))
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(0, 0, self.pm)
        p.restore()


class ImageDialog(QDialog):
    """Положение, размер, прозрачность и обрезка картинки-подложки."""

    def __init__(self, layer: ImageLayer, sel_outlines=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Картинка-подложка")
        self.layer = layer
        self._sel = sel_outlines or []
        self._clip_req = None
        lay = QVBoxLayout(self)
        f = QFormLayout()

        def sp(lo, hi, v, dec=2):
            w = QDoubleSpinBox()
            w.setRange(lo, hi)
            w.setDecimals(dec)
            w.setValue(v)
            w.setSuffix(" мм")
            w.setSingleStep(1.0)
            return w
        self.x = sp(-1e5, 1e5, layer.x)
        self.y = sp(-1e5, 1e5, layer.y)
        self.w = sp(0.1, 1e5, layer.w)
        self.h = sp(0.1, 1e5, layer.h)
        self.keep = QCheckBox("сохранять пропорции")
        self.keep.setChecked(True)
        self.w.valueChanged.connect(lambda v: self.keep.isChecked() and self._set(self.h, v * layer.aspect))
        self.h.valueChanged.connect(lambda v: self.keep.isChecked() and self._set(self.w, v / max(layer.aspect, 1e-9)))
        self.op = QSlider(Qt.Horizontal)
        self.op.setRange(5, 100)
        self.op.setValue(int(layer.opacity * 100))
        self.vis = QCheckBox("показывать")
        self.vis.setChecked(layer.visible)
        f.addRow("X (левый край)", self.x)
        f.addRow("Y (нижний край)", self.y)
        f.addRow("Ширина", self.w)
        f.addRow("Высота", self.h)
        f.addRow("", self.keep)
        f.addRow("Непрозрачность", self.op)
        f.addRow("", self.vis)
        lay.addLayout(f)
        lay.addWidget(QLabel("<b>Обрезка</b> — вне границ картинка не рисуется"))
        self.lb_clip = QLabel(layer.clip_note and f"Сейчас: {layer.clip_note}" or "Сейчас: без обрезки")
        lay.addWidget(self.lb_clip)
        row = QHBoxLayout()
        self.b_sel = QPushButton("По выбранным контурам")
        self.b_sel.setToolTip("Выберите в эскизе замкнутые контуры (деталь, плиту) и нажмите — картинка останется только внутри них.")
        self.b_sel.setEnabled(bool(self._sel))
        self.b_sel.clicked.connect(self._clip_sel)
        self.b_rect = QPushButton("По рамке…")
        self.b_rect.setToolTip("Обрезать по прямоугольнику: введите углы в мм.")
        self.b_rect.clicked.connect(self._clip_rect)
        self.b_no = QPushButton("Сбросить обрезку")
        self.b_no.clicked.connect(self._clip_off)
        for b in (self.b_sel, self.b_rect, self.b_no):
            row.addWidget(b)
        lay.addLayout(row)
        self.b_del = QPushButton("Удалить картинку")
        self.deleted = False
        self.b_del.clicked.connect(self._delete)
        lay.addWidget(self.b_del)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @staticmethod
    def _set(w, v):
        w.blockSignals(True)
        w.setValue(v)
        w.blockSignals(False)

    def _clip_sel(self):
        self._clip_req = ("outlines", self._sel)
        self.lb_clip.setText(f"Будет: по выбранным контурам ({len(self._sel)})")

    def _clip_rect(self):
        d = QDialog(self)
        d.setWindowTitle("Рамка обрезки")
        f = QFormLayout(d)
        r = self.layer.rect()
        v = []
        for lbl, val in (("X от", r.left()), ("Y от", r.top()), ("X до", r.right()), ("Y до", r.bottom())):
            w = QDoubleSpinBox()
            w.setRange(-1e5, 1e5)
            w.setDecimals(2)
            w.setValue(val)
            w.setSuffix(" мм")
            f.addRow(lbl, w)
            v.append(w)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec():
            self._clip_req = ("rect", tuple(w.value() for w in v))
            self.lb_clip.setText("Будет: по рамке")

    def _clip_off(self):
        self._clip_req = ("off", None)
        self.lb_clip.setText("Будет: без обрезки")

    def _delete(self):
        self.deleted = True
        self.accept()

    def apply(self):
        L = self.layer
        L.x, L.y, L.w, L.h = self.x.value(), self.y.value(), self.w.value(), self.h.value()
        L.opacity = self.op.value() / 100.0
        L.visible = self.vis.isChecked()
        if self._clip_req:
            kind, val = self._clip_req
            if kind == "outlines":
                L.set_clip_outlines(val)
            elif kind == "rect":
                L.set_clip_rect(val[0], val[1], val[2], val[3])
            else:
                L.clip, L.clip_note = None, ""
