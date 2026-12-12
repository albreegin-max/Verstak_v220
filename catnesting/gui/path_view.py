"""Экран листа для траекторий: контуры деталей (выбор кликом и рамкой), траектории с пятном фрезы, стрелкой и значком врезания."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView)

from ..cam.paths import PLUNGE_SYMBOL, CamPath, Loop, nearest_vertex

COL_OUTER = QColor(120, 190, 255)
COL_INNER = QColor(255, 160, 90)
COL_SEL = QColor(139, 224, 74)
COL_DONE = QColor(110, 118, 130)


def _poly_path(pts) -> QPainterPath:
    p = QPainterPath()
    p.moveTo(float(pts[0][0]), float(pts[0][1]))
    for x, y in pts[1:]:
        p.lineTo(float(x), float(y))
    p.closeSubpath()
    return p


class LoopItem(QGraphicsPathItem):
    def __init__(self, loop: Loop):
        super().__init__(_poly_path(loop.pts))
        self.loop = loop
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self.done = False
        self.hover = False
        self.restyle()

    def restyle(self):
        base = COL_OUTER if self.loop.kind == "outer" else COL_INNER
        if self.isSelected():
            pen = QPen(COL_SEL, 0)
            pen.setCosmetic(True)
            pen.setWidthF(2.6)
            self.setBrush(QBrush(QColor(139, 224, 74, 70)))
        else:
            pen = QPen(COL_DONE if self.done else base, 0)
            pen.setCosmetic(True)
            pen.setWidthF(1.8 if self.hover else 1.2)
            self.setBrush(QBrush(QColor(255, 255, 255, 28 if self.hover else 0)))
        self.setPen(pen)

    def shape(self):
        # отверстия и контуры выбираются по всей площади, но тонкая линия тоже ловится
        s = QPainterPath(self.path())
        return s

    def hoverEnterEvent(self, e):
        self.hover = True
        self.restyle()

    def hoverLeaveEvent(self, e):
        self.hover = False
        self.restyle()


class PathView(QGraphicsView):
    selection_changed = Signal(list)           # id выбранных контуров
    start_picked = Signal(int, int)            # номер траектории (в списке), индекс вершины
    path_clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sc = QGraphicsScene(self)
        self.setScene(self.sc)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setRubberBandSelectionMode(Qt.ContainsItemShape)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor(24, 26, 32)))
        self.mode = "select"                   # select | start
        self.items_by_id: dict[int, LoopItem] = {}
        self.loops: dict[int, Loop] = {}
        self.paths: list[CamPath] = []
        self.sheet_w = 2800.0
        self.sheet_h = 2070.0
        self.show_kind = {"outer": True, "inner": True}
        self._pan = None
        self._fitted = False
        self.sc.selectionChanged.connect(self._sel)

    # ------------------------------------------------------------------ данные
    def set_data(self, w: float, h: float, loops: list[Loop], paths: list[CamPath], keep_view: bool = False):
        self.sc.blockSignals(True)
        self.sc.clear()
        self.sc.blockSignals(False)
        self.sheet_w, self.sheet_h = w, h
        self.items_by_id.clear()
        self.loops = {l.id: l for l in loops}
        self.paths = paths
        r = QGraphicsRectItem(0, 0, w, h)
        r.setBrush(QBrush(QColor(236, 231, 220)))
        r.setPen(QPen(QColor(90, 90, 90), 0))
        r.setZValue(-10)
        self.sc.addItem(r)
        used = {p.loop.id for p in paths}
        for l in loops:
            it = LoopItem(l)
            it.setZValue(5)
            it.done = l.id in used
            it.setVisible(self.show_kind.get(l.kind, True))
            it.restyle()
            self.sc.addItem(it)
            self.items_by_id[l.id] = it
        self._draw_paths()
        self.sc.setSceneRect(QRectF(-80, -80, w + 160, h + 160))
        if not keep_view or not self._fitted:
            self.fit()

    def fit(self):
        self.resetTransform()
        self.scale(1, -1)
        self.fitInView(QRectF(-20, -20, self.sheet_w + 40, self.sheet_h + 40), Qt.KeepAspectRatio)
        # fitInView сбрасывает знак Y — вернём переворот осей (Y вверх)
        if self.transform().m22() > 0:
            self.scale(1, -1)
        self._fitted = True

    def set_kind_visible(self, kind: str, on: bool):
        self.show_kind[kind] = on
        for it in self.items_by_id.values():
            if it.loop.kind == kind:
                it.setVisible(on)
                if not on:
                    it.setSelected(False)

    def selected_ids(self) -> list[int]:
        return [i for i, it in self.items_by_id.items() if it.isSelected()]

    def select_ids(self, ids):
        ids = set(ids)
        self.sc.blockSignals(True)
        for i, it in self.items_by_id.items():
            it.setSelected(i in ids)
            it.restyle()
        self.sc.blockSignals(False)
        self.selection_changed.emit(self.selected_ids())

    def _sel(self):
        for it in self.items_by_id.values():
            it.restyle()
        self.selection_changed.emit(self.selected_ids())

    # ------------------------------------------------------------------ траектории
    def _draw_paths(self):
        for k, p in enumerate(self.paths):
            q = p.contour()
            if q is None:
                continue
            col = QColor.fromHsv((k * 47) % 360, 170, 235)
            path = _poly_path(q)
            swath = QGraphicsPathItem(path)                       # пятно контакта фрезы: полоса шириной в диаметр
            pen = QPen(QColor(col.red(), col.green(), col.blue(), 70), p.tool.diameter)
            pen.setJoinStyle(Qt.RoundJoin)
            pen.setCapStyle(Qt.RoundCap)
            swath.setPen(pen)
            swath.setBrush(Qt.NoBrush)
            swath.setZValue(2)
            swath.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(swath)
            line = QGraphicsPathItem(path)                       # ось фрезы
            lp = QPen(col, 0)
            lp.setCosmetic(True)
            lp.setWidthF(1.4)
            line.setPen(lp)
            line.setZValue(3)
            line.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(line)
            # стрелка направления у точки врезания
            x0, y0 = float(q[0][0]), float(q[0][1])
            x1, y1 = float(q[1][0]), float(q[1][1])
            ang = math.atan2(y1 - y0, x1 - x0)
            sz = max(8.0, p.tool.diameter * 1.4)
            tri = QPolygonF([QPointF(x0 + sz * math.cos(ang), y0 + sz * math.sin(ang)),
                             QPointF(x0 + 0.5 * sz * math.cos(ang + 2.5), y0 + 0.5 * sz * math.sin(ang + 2.5)),
                             QPointF(x0 + 0.5 * sz * math.cos(ang - 2.5), y0 + 0.5 * sz * math.sin(ang - 2.5))])
            from PySide6.QtWidgets import QGraphicsPolygonItem
            arrow = QGraphicsPolygonItem(tri)
            arrow.setBrush(QBrush(col))
            arrow.setPen(QPen(Qt.NoPen))
            arrow.setZValue(4)
            arrow.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(arrow)
            dot = self.sc.addEllipse(x0 - sz * 0.3, y0 - sz * 0.3, sz * 0.6, sz * 0.6, QPen(Qt.NoPen), QBrush(QColor(255, 255, 255)))
            dot.setZValue(4)
            dot.setAcceptedMouseButtons(Qt.NoButton)
            # номер + значок врезания (не масштабируется вместе с видом)
            t = QGraphicsSimpleTextItem(f"{k + 1} {PLUNGE_SYMBOL.get(p.plunge, '')}")
            t.setBrush(QBrush(QColor(20, 20, 20)))
            t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            t.setPos(x0, y0)
            t.setZValue(6)
            t.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(t)

    # ------------------------------------------------------------------ мышь
    def wheelEvent(self, e):
        f = 1.18 if e.angleDelta().y() > 0 else 1 / 1.18
        self.scale(f, f)

    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton:
            self._pan = e.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if self.mode == "start" and e.button() == Qt.LeftButton:
            sp = self.mapToScene(e.position().toPoint())
            best = None
            for k, p in enumerate(self.paths):
                lp = p.loop
                i = nearest_vertex(lp, sp.x(), sp.y())
                d = math.hypot(float(lp.pts[i][0]) - sp.x(), float(lp.pts[i][1]) - sp.y())
                if best is None or d < best[0]:
                    best = (d, k, i)
            if best is not None:
                self.start_picked.emit(best[1], best[2])
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._pan is not None:
            d = e.position().toPoint() - self._pan
            self._pan = e.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._fitted:
            self.fit()
