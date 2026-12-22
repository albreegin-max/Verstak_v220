"""Линейки в мм по краям холста эскиза (как в CorelDRAW). Только в 2D виде."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


def _nice(step_min: float) -> float:
    """Ближайший «красивый» шаг (1, 2, 5 × 10^n) не меньше step_min."""
    e = 10 ** math.floor(math.log10(max(step_min, 1e-9)))
    for m in (1, 2, 5, 10):
        if m * e >= step_min:
            return m * e
    return 10 * e


from .sketch_icons import canvas_colors, on_theme


class Ruler(QWidget):
    SIZE = 20

    def __init__(self, view, horizontal: bool):
        super().__init__()
        self.view = view
        self.h = horizontal
        if horizontal:
            self.setFixedHeight(self.SIZE)
        else:
            self.setFixedWidth(self.SIZE)
        self.cursor_mm = None
        self._gd = False
        self.setCursor(Qt.SplitVCursor if horizontal else Qt.SplitHCursor)
        self.setToolTip("Потяните на холст — появится вспомогательная линия (направляющая). Привязка к ней работает как к узлу.")
        view.viewChanged.connect(self.update)
        on_theme(self.update)

    def paintEvent(self, _ev):
        p = QPainter(self)
        cc = canvas_colors()
        p.fillRect(self.rect(), QColor(*cc["ruler_bg"]))
        if self.view.mode3d:
            return
        v = self.view
        vp = v.viewport()
        n = vp.width() if self.h else vp.height()
        a = v.mapToScene(0, 0)
        b = v.mapToScene(vp.width(), vp.height())
        if self.h:
            lo, hi = sorted((a.x(), b.x()))
        else:
            lo, hi = sorted((a.y(), b.y()))
        px_per_mm = n / max(hi - lo, 1e-9)
        step = _nice(60 / px_per_mm / 5)          # подписи примерно через 60 px
        font = p.font()
        font.setPixelSize(9)
        p.setFont(font)
        txt, line = QColor(*cc["ruler_tx"]), QPen(QColor(*cc["ruler_ln"]))
        p.setPen(line)
        k = math.floor(lo / step)
        while k * step <= hi:
            mm = k * step
            pt = v.mapFromScene(QPointF(mm, 0) if self.h else QPointF(0, mm))
            pos = pt.x() if self.h else pt.y()
            major = k % 5 == 0
            ln = self.SIZE if major else self.SIZE * 0.45
            p.setPen(line)
            if self.h:
                p.drawLine(int(pos), int(self.SIZE - ln), int(pos), self.SIZE)
            else:
                p.drawLine(int(self.SIZE - ln), int(pos), self.SIZE, int(pos))
            if major:
                p.setPen(txt)
                label = f"{mm:g}"
                if self.h:
                    p.drawText(int(pos) + 3, 9, label)
                else:
                    p.save()
                    p.translate(9, int(pos) - 3)
                    p.rotate(-90)
                    p.drawText(0, 0, label)
                    p.restore()
            k += 1

    # ---- вытягивание вспомогательной линии из линейки
    def _drag_value(self, ev):
        vp = self.view.viewport().mapFromGlobal(ev.globalPosition().toPoint())
        sp = self.view.mapToScene(vp)
        v = sp.y() if self.h else sp.x()
        inside = self.view.viewport().rect().contains(vp)
        if inside and ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):       # Ctrl/Shift: прилипание к узлам, серединам, линиям, пересечениям
            pt = self.view._snap(sp, False, True)
            return (pt[1] if self.h else pt[0]), inside
        self.view._set_snap(0, 0, None)
        if self.view.grid > 0:
            v = round(v / self.view.grid) * self.view.grid
        return v, inside

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and not self.view.mode3d:
            self._gd = True
            self.mouseMoveEvent(ev)

    def mouseMoveEvent(self, ev):
        if not self._gd:
            return
        v, inside = self._drag_value(ev)
        self.view.guide_preview = (("h" if self.h else "v"), v) if inside else None
        self.view.viewport().update()

    def mouseReleaseEvent(self, ev):
        if not self._gd:
            return
        self._gd = False
        v, inside = self._drag_value(ev)
        self.view._set_snap(0, 0, None)
        self.view.guide_preview = None
        if inside:
            self.view.add_guide((("h" if self.h else "v"), v))
        else:
            self.view.viewport().update()
