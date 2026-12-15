"""Вкладка «Эскизы»: чертёжный редактор для деталей (линия, полилиния, прямоугольник, окружность, дуга, паз),
слои-операции (контур, сверловка, паз/выборка), привязки, ввод размеров цифрами, undo/redo, DXF, «В раскладку»."""
from __future__ import annotations

import math
import os

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QFrame, QGraphicsPathItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSizePolicy, QToolButton, QVBoxLayout,
                               QWidget)

from ..sketch.dxf import write_dxf
from ..sketch.model import (Entity, Sketch, arc_three_points, layer_color, layer_title, op_layer_name, rect_entity,
                            slot_entity)

TOOLS = [("select", "Выбор", "V", "Выбор: клик по линии, рамка (слева направо — целиком внутри). Shift — добавить."),
         ("line", "Линия", "L", "Линия: клики; цифра + Enter — длина в сторону курсора; «dx,dy» — по осям. ПКМ/Esc — конец."),
         ("poly", "Полилиния", "P", "Полилиния: клики по вершинам; Enter или ПКМ — закончить; замкнуть — кликнуть в первую точку."),
         ("rect", "Прямоугольник", "R", "Прямоугольник: два угла; после первого угла можно ввести «ширина,высота» и Enter."),
         ("circle", "Окружность", "C", "Окружность: центр, затем радиус кликом или цифрой (радиус)."),
         ("arc", "Дуга", "A", "Дуга по трём точкам: начало, точка на дуге, конец."),
         ("slot", "Паз", "S", "Паз (скруглённый): два центра торцов; ширина — в поле «Ширина паза». Цифра — длина."),
         ("move", "Сдвиг", "M", "Сдвиг выбранного: базовая точка → точка назначения; цифры «dx,dy»."),
         ("copy", "Копия", "K", "Копия выбранного: базовая точка → точка назначения; цифры «dx,dy».")]
OPS = [("panel", "Контур детали (FK)"), ("drill", "Сверловка Ø/глубина (Z)"), ("pocket", "Паз / выборка (NZ)"),
       ("cut_inner", "Внутренний рез"), ("engrave", "Гравировка")]


def _parse_nums(text: str, comma_sep: bool = True):
    """«200 100», «200;100», «200x100»; запятая — разделитель («200,100»), если нет других разделителей и она одна;
    «12,5» для одного числа (радиус) — десятичная."""
    t = text.strip().replace("х", " ").replace("x", " ").replace("X", " ").replace(";", " ")
    if " " not in t and comma_sep and t.count(",") == 1:
        t = t.replace(",", " ")
    try:
        return [float(v.replace(",", ".")) for v in t.split() if v]
    except ValueError:
        return None


class SketchView(QGraphicsView):
    changed = Signal()            # геометрия или выделение изменились
    status = Signal(str)

    def __init__(self, sk: Sketch):
        super().__init__()
        self.sk = sk
        self.sc = QGraphicsScene(self)
        self.setScene(self.sc)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setMouseTracking(True)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setResizeAnchor(QGraphicsView.NoAnchor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QBrush(QColor(22, 24, 29)))
        self.setFrameShape(QFrame.NoFrame)
        self.setFocusPolicy(Qt.StrongFocus)
        self.tool = "select"
        self.pts: list = []            # опорные точки текущей команды
        self.sel: set = set()
        self.grid = 1.0
        self.slot_w = 8.0
        self.cursor = (0.0, 0.0)
        self._snaps: list = []
        self._pan = None
        self._box = None
        self._ghost: QGraphicsPathItem | None = None
        self._mark: QGraphicsPathItem | None = None
        self._scale = 1.0
        self.setTransform(QTransform(1, 0, 0, -1, 0, 0))
        self.scale(1.0, 1.0)
        self._base = QTransform(1, 0, 0, -1, 0, 0)
        self.rebuild()
        self.fit()

    # ------------------------------------------------------------------ отрисовка
    def rebuild(self):
        self.sc.clear()
        self._ghost = None
        self._mark = None
        self._snaps = []
        for e in self.sk.entities:
            lay = self.sk.layers.get(e.layer)
            if lay is not None and not lay.visible:
                continue
            o = e.outline(max(0.02, 0.6 / max(self._scale, 1e-6)))
            if len(o) < 2:
                continue
            path = QPainterPath(QPointF(float(o[0][0]), float(o[0][1])))
            for x, y in o[1:]:
                path.lineTo(float(x), float(y))
            if e.is_closed():
                path.closeSubpath()
            it = QGraphicsPathItem(path)
            col = QColor(layer_color(e.layer))
            pen = QPen(QColor(255, 140, 0) if e.id in self.sel else col, 0)
            pen.setCosmetic(True)
            pen.setWidthF(2.6 if e.id in self.sel else 1.4)
            it.setPen(pen)
            it.setZValue(5 if e.id in self.sel else 1)
            self.sc.addItem(it)
            if lay is None or not lay.locked:
                self._snaps += e.snap_points()
        self._draw_axes()
        self.sc.setSceneRect(self.sc.itemsBoundingRect().adjusted(-5000, -5000, 5000, 5000))
        self.changed.emit()

    def _draw_axes(self):
        for (x0, y0, x1, y1), col in (((0, 0, 60, 0), QColor(235, 90, 80)), ((0, 0, 0, 60), QColor(90, 210, 110))):
            ln = self.sc.addLine(x0, y0, x1, y1, QPen(col, 0))
            pen = ln.pen()
            pen.setCosmetic(True)
            pen.setWidthF(2)
            ln.setPen(pen)
            ln.setZValue(0)

    def drawBackground(self, p, rect):
        super().drawBackground(p, rect)
        if self.grid <= 0:
            return
        step = self.grid
        while step * self._scale < 8:          # слишком мелкая сетка не рисуется
            step *= 5
        x0, x1 = math.floor(rect.left() / step) * step, rect.right()
        y0, y1 = math.floor(rect.top() / step) * step, rect.bottom()
        if (x1 - x0) / step > 400 or (y1 - y0) / step > 400:
            return
        pen = QPen(QColor(52, 56, 66), 0)
        pen.setCosmetic(True)
        p.setPen(pen)
        x = x0
        while x <= x1:
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += step
        y = y0
        while y <= y1:
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += step

    def fit(self):
        b = self.sk.bounds()
        if b is None:
            r = QRectF(-50, -50, 900, 600)
        else:
            w, h = max(b[2] - b[0], 20), max(b[3] - b[1], 20)
            r = QRectF(b[0] - w * 0.1, b[1] - h * 0.1, w * 1.2, h * 1.2)
        vw, vh = max(1, self.viewport().width()), max(1, self.viewport().height())
        f = min(vw / r.width(), vh / r.height())
        self.setTransform(QTransform(f, 0, 0, -f, 0, 0))
        self._scale = f
        self.centerOn(r.center())
        self.viewport().update()

    def wheelEvent(self, ev):
        k = 1.25 if ev.angleDelta().y() > 0 else 0.8
        pos = self.mapToScene(ev.position().toPoint())
        self.scale(k, k)
        self._scale *= k
        after = self.mapToScene(ev.position().toPoint())
        d = after - pos
        self.translate(d.x(), d.y())

    # ------------------------------------------------------------------ точки и привязки
    def _snap(self, sp: QPointF, ortho: bool = False):
        x, y = sp.x(), sp.y()
        tol = 10.0 / max(self._scale, 1e-9)
        best, bd = None, tol
        for sx, sy in self._snaps:
            d = math.hypot(sx - x, sy - y)
            if d < bd:
                best, bd = (sx, sy), d
        if best is None and self.grid > 0:
            best = (round(x / self.grid) * self.grid, round(y / self.grid) * self.grid)
        pt = best or (x, y)
        if ortho and self.pts:
            ax, ay = self.pts[-1]
            pt = (pt[0], ay) if abs(pt[0] - ax) >= abs(pt[1] - ay) else (ax, pt[1])
        return pt

    def _hit(self, x, y):
        tol = 6.0 / max(self._scale, 1e-9)
        best, bd = None, tol
        for e in self.sk.entities:
            lay = self.sk.layers.get(e.layer)
            if lay is not None and (not lay.visible or lay.locked):
                continue
            d = e.distance(x, y)
            if d < bd:
                best, bd = e, d
        return best

    # ------------------------------------------------------------------ команды
    def set_tool(self, t: str):
        self.tool = t
        self.pts = []
        self._clear_ghost()
        if t in ("move", "copy") and not self.sel:
            self.status.emit("Сначала выберите объекты (инструмент «Выбор»), потом «Сдвиг/Копия».")
        self.status.emit(dict((k, h) for k, _n, _s, h in TOOLS).get(t, ""))

    def cancel(self):
        self.pts = []
        self._clear_ghost()

    def _clear_ghost(self):
        if self._ghost is not None:
            self.sc.removeItem(self._ghost)
            self._ghost = None

    def _set_sel(self, ids):
        self.sel = set(ids)
        self.rebuild()

    def commit_point(self, pt):
        """Точка для текущего инструмента (клик или результат ввода цифрами)."""
        sk, t = self.sk, self.tool
        if t == "line":
            if self.pts:
                sk.add(Entity("line", sk.current_layer, [self.pts[-1], pt]))
                self.pts = [pt]
                self.rebuild()
            else:
                self.pts = [pt]
        elif t == "poly":
            if len(self.pts) >= 3 and math.hypot(pt[0] - self.pts[0][0], pt[1] - self.pts[0][1]) < 1e-6:
                self.finish_poly(True)
                return
            self.pts.append(pt)
        elif t == "rect":
            if self.pts:
                sk.add(rect_entity(*self.pts[0], *pt, layer=sk.current_layer))
                self.pts = []
                self.rebuild()
            else:
                self.pts = [pt]
        elif t == "circle":
            if self.pts:
                r = math.hypot(pt[0] - self.pts[0][0], pt[1] - self.pts[0][1])
                if r > 1e-6:
                    sk.add(Entity("circle", sk.current_layer, [self.pts[0]], r=r))
                self.pts = []
                self.rebuild()
            else:
                self.pts = [pt]
        elif t == "arc":
            self.pts.append(pt)
            if len(self.pts) == 3:
                e = arc_three_points(*self.pts, layer=sk.current_layer)
                if e is not None:
                    sk.add(e)
                else:
                    self.status.emit("Три точки лежат на одной прямой — дугу построить нельзя.")
                self.pts = []
                self.rebuild()
        elif t == "slot":
            if self.pts:
                sk.add(slot_entity(self.pts[0], pt, self.slot_w, sk.current_layer))
                self.pts = []
                self.rebuild()
            else:
                self.pts = [pt]
        elif t in ("move", "copy"):
            if not self.sel:
                self.status.emit("Нет выбранных объектов.")
                return
            if self.pts:
                dx, dy = pt[0] - self.pts[0][0], pt[1] - self.pts[0][1]
                sk.move(self.sel, dx, dy, copy_=(t == "copy"))
                self.pts = []
                self.rebuild()
            else:
                self.pts = [pt]

    def finish_poly(self, closed: bool = False):
        if self.tool == "poly" and len(self.pts) >= 2:
            self.sk.add(Entity("poly", self.sk.current_layer, list(self.pts), [0.0] * len(self.pts), closed))
        self.pts = []
        self.rebuild()

    def numeric(self, text: str):
        """Ввод цифрами: зависит от инструмента и последней опорной точки."""
        nums = _parse_nums(text, comma_sep=self.tool != "circle")
        if not nums:
            self.status.emit("Не понял число. Примеры: 200 · 200,100")
            return
        if not self.pts:
            if len(nums) == 2 and self.tool in ("line", "poly", "rect", "circle", "slot", "arc", "move", "copy"):
                self.commit_point((nums[0], nums[1]))          # координаты первой точки
            else:
                self.status.emit("Сначала поставьте первую точку (клик) или введите её координаты «x,y».")
            return
        ax, ay = self.pts[-1]
        t = self.tool
        if t == "circle":
            self.commit_point((ax + nums[0], ay))
        elif t in ("line", "slot", "poly"):
            if len(nums) >= 2:
                self.commit_point((ax + nums[0], ay + nums[1]))
            else:
                cx, cy = self.cursor
                d = math.hypot(cx - ax, cy - ay)
                ux, uy = ((cx - ax) / d, (cy - ay) / d) if d > 1e-9 else (1.0, 0.0)
                self.commit_point((ax + ux * nums[0], ay + uy * nums[0]))
        elif t == "rect":
            w = nums[0]
            h = nums[1] if len(nums) > 1 else nums[0]
            sx = 1 if self.cursor[0] >= ax else -1
            sy = 1 if self.cursor[1] >= ay else -1
            self.commit_point((ax + sx * abs(w), ay + sy * abs(h)))
        elif t in ("move", "copy"):
            self.commit_point((ax + nums[0], ay + (nums[1] if len(nums) > 1 else 0.0)))
        elif t == "arc":
            self.status.emit("Дугу задавайте кликами по трём точкам.")

    # ------------------------------------------------------------------ мышь
    def mousePressEvent(self, ev):
        if ev.button() in (Qt.MiddleButton,) or (ev.button() == Qt.LeftButton and ev.modifiers() & Qt.AltModifier):
            self._pan = ev.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            return
        sp = self.mapToScene(ev.position().toPoint())
        if ev.button() == Qt.RightButton:
            if self.tool == "poly" and len(self.pts) >= 2:
                self.finish_poly(False)
            else:
                self.cancel()
            return
        if ev.button() != Qt.LeftButton:
            return
        self.setFocus()
        if self.tool == "select":
            self._box = (sp, sp)
            return
        self.commit_point(self._snap(sp, bool(ev.modifiers() & Qt.ShiftModifier)))
        self._update_ghost()

    def mouseMoveEvent(self, ev):
        if self._pan is not None:
            d = ev.position().toPoint() - self._pan
            self._pan = ev.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        sp = self.mapToScene(ev.position().toPoint())
        pt = self._snap(sp, bool(ev.modifiers() & Qt.ShiftModifier))
        self.cursor = pt
        if self._box is not None:
            self._box = (self._box[0], sp)
            self._update_box()
        self._update_ghost()
        self.status.emit(f"X {pt[0]:.2f}   Y {pt[1]:.2f}" + (
            f"   ·   длина {math.hypot(pt[0] - self.pts[-1][0], pt[1] - self.pts[-1][1]):.2f}" if self.pts else ""))

    def mouseReleaseEvent(self, ev):
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.ArrowCursor)
            return
        if ev.button() == Qt.LeftButton and self._box is not None:
            a, b = self._box
            self._box = None
            self._clear_ghost()
            add = bool(ev.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier))
            tiny = math.hypot(a.x() - b.x(), a.y() - b.y()) * self._scale < 4
            if tiny:
                e = self._hit(b.x(), b.y())
                ids = {e.id} if e else set()
                self._set_sel((self.sel | ids) if add else ids)
            else:
                x0, x1 = sorted((a.x(), b.x()))
                y0, y1 = sorted((a.y(), b.y()))
                ltr = a.x() <= b.x()
                ids = set()
                for e in self.sk.entities:
                    lay = self.sk.layers.get(e.layer)
                    if lay is not None and (not lay.visible or lay.locked):
                        continue
                    bx0, by0, bx1, by1 = e.bbox()
                    inside = bx0 >= x0 and bx1 <= x1 and by0 >= y0 and by1 <= y1
                    touch = not (bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1)
                    if inside or (not ltr and touch):
                        ids.add(e.id)
                self._set_sel((self.sel | ids) if add else ids)

    def mouseDoubleClickEvent(self, ev):
        if self.tool == "poly" and len(self.pts) >= 2:
            self.finish_poly(False)
        else:
            super().mouseDoubleClickEvent(ev)

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key_Escape:
            self.cancel()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            if self.tool == "poly":
                self.finish_poly(False)
        elif k == Qt.Key_Delete and self.sel:
            self.sk.delete(self.sel)
            self.sel = set()
            self.rebuild()
        else:
            for key, name, sc, _h in TOOLS:
                if ev.text().upper() == sc and not ev.modifiers():
                    self.set_tool(key)
                    self.changed.emit()
                    return
            super().keyPressEvent(ev)

    # ------------------------------------------------------------------ резинка и призрак
    def _ghost_path(self) -> QPainterPath | None:
        t, c = self.tool, self.cursor
        P = QPainterPath()
        if t == "select" or not self.pts:
            return None
        a = self.pts[-1]
        if t in ("line", "poly"):
            P.moveTo(*self.pts[0]) if t == "poly" else P.moveTo(*a)
            for p in (self.pts[1:] if t == "poly" else []):
                P.lineTo(*p)
            P.lineTo(*c)
        elif t == "rect":
            x0, y0 = self.pts[0]
            P.addRect(QRectF(QPointF(min(x0, c[0]), min(y0, c[1])), QPointF(max(x0, c[0]), max(y0, c[1]))))
        elif t == "circle":
            r = math.hypot(c[0] - a[0], c[1] - a[1])
            P.addEllipse(QPointF(*a), r, r)
        elif t == "arc":
            if len(self.pts) == 1:
                P.moveTo(*self.pts[0])
                P.lineTo(*c)
            else:
                e = arc_three_points(self.pts[0], self.pts[1], c)
                if e is not None:
                    o = e.outline(0.2)
                    P.moveTo(float(o[0][0]), float(o[0][1]))
                    for x, y in o[1:]:
                        P.lineTo(float(x), float(y))
        elif t == "slot":
            e = slot_entity(self.pts[0], c, self.slot_w)
            o = e.outline(0.2)
            P.moveTo(float(o[0][0]), float(o[0][1]))
            for x, y in o[1:]:
                P.lineTo(float(x), float(y))
            P.closeSubpath()
        elif t in ("move", "copy"):
            P.moveTo(*a)
            P.lineTo(*c)
        return P

    def _update_ghost(self):
        P = self._ghost_path()
        if P is None:
            self._clear_ghost()
            return
        if self._ghost is None:
            self._ghost = QGraphicsPathItem()
            pen = QPen(QColor(255, 255, 255, 190), 0, Qt.DashLine)
            pen.setCosmetic(True)
            self._ghost.setPen(pen)
            self._ghost.setZValue(20)
            self.sc.addItem(self._ghost)
        self._ghost.setPath(P)

    def _update_box(self):
        a, b = self._box
        P = QPainterPath()
        P.addRect(QRectF(QPointF(min(a.x(), b.x()), min(a.y(), b.y())), QPointF(max(a.x(), b.x()), max(a.y(), b.y()))))
        if self._ghost is None:
            self._ghost = QGraphicsPathItem()
            self._ghost.setZValue(20)
            self.sc.addItem(self._ghost)
        left_to_right = a.x() <= b.x()
        col = QColor(80, 160, 255) if left_to_right else QColor(90, 210, 110)
        pen = QPen(col, 0, Qt.SolidLine if left_to_right else Qt.DashLine)
        pen.setCosmetic(True)
        self._ghost.setPen(pen)
        self._ghost.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 40)))
        self._ghost.setPath(P)


class LayerDialog(QDialog):
    """Новый слой по операции: имя собирается по грамматике Базис."""

    def __init__(self, parent=None, thickness: float = 16.0):
        super().__init__(parent)
        self.setWindowTitle("Новый слой")
        lay = QFormLayout(self)
        self.op = QComboBox()
        for k, v in OPS:
            self.op.addItem(v, k)
        self.th = self._spin(thickness, "мм")
        self.dia = self._spin(8, "мм")
        self.depth = self._spin(8, "мм")
        lay.addRow("Операция", self.op)
        lay.addRow("Толщина детали", self.th)
        lay.addRow("Диаметр отверстия", self.dia)
        lay.addRow("Глубина", self.depth)
        self.preview = QLabel()
        lay.addRow("Имя слоя", self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)
        for w in (self.th, self.dia, self.depth):
            w.valueChanged.connect(self._upd)
        self.op.currentIndexChanged.connect(self._upd)
        self._upd()

    @staticmethod
    def _spin(v, suf):
        s = QDoubleSpinBox()
        s.setRange(0, 500)
        s.setDecimals(2)
        s.setSingleStep(0.5)
        s.setSuffix(" " + suf)
        s.setValue(v)
        return s

    def name(self) -> str:
        return op_layer_name(self.op.currentData(), thickness=self.th.value(), diameter=self.dia.value(), depth=self.depth.value())

    def _upd(self, *_):
        k = self.op.currentData()
        self.th.setEnabled(k == "panel")
        self.dia.setEnabled(k == "drill")
        self.depth.setEnabled(k in ("drill", "pocket"))
        self.preview.setText(f"<b>{self.name()}</b>")


class SketchTab(QWidget):
    def __init__(self, to_layout=None, parent=None):
        super().__init__(parent)
        self.to_layout = to_layout          # callable(RawDrawing, имя) -> None
        self.sk = Sketch()
        self.view = SketchView(self.sk)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        # --- панель инструментов
        bar = QHBoxLayout()
        self.tool_btns: dict[str, QToolButton] = {}
        for key, name, sc, hint in TOOLS:
            b = QToolButton()
            b.setText(name)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setToolTip(f"{hint}  [{sc}]")
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=key: self._tool(k))
            bar.addWidget(b)
            self.tool_btns[key] = b
        self.tool_btns["select"].setChecked(True)
        bar.addSpacing(10)
        self.sp_slot = QDoubleSpinBox()
        self.sp_slot.setRange(1, 200)
        self.sp_slot.setValue(8)
        self.sp_slot.setSuffix(" мм")
        self.sp_slot.setToolTip("Ширина паза для инструмента «Паз»")
        self.sp_slot.valueChanged.connect(lambda v: setattr(self.view, "slot_w", float(v)))
        bar.addWidget(QLabel("Ширина паза"))
        bar.addWidget(self.sp_slot)
        self.sp_grid = QDoubleSpinBox()
        self.sp_grid.setRange(0, 100)
        self.sp_grid.setValue(1)
        self.sp_grid.setSuffix(" мм")
        self.sp_grid.setToolTip("Шаг привязки к сетке (0 — выключено)")
        self.sp_grid.valueChanged.connect(self._grid)
        bar.addWidget(QLabel("Сетка"))
        bar.addWidget(self.sp_grid)
        bar.addStretch(1)
        root.addLayout(bar)
        bar2 = QHBoxLayout()
        for text, fn, tip in (("Отменить", self._undo, "Ctrl+Z"), ("Вернуть", self._redo, "Ctrl+Y"),
                              ("Удалить", self._delete, "Del"), ("Склеить концы", self._join, "Склеить отрезки с совпадающими концами в замкнутый контур"),
                              ("Проверить", self._check, "Найти разомкнутые контуры, дубли, нулевые элементы"),
                              ("Показать всё", self._fit, ""), ("Открыть DXF…", self._open, ""), ("Сохранить DXF…", self._save, ""),
                              ("В раскладку →", self._send, "Добавить эскиз как деталь в список раскладки")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(fn)
            bar2.addWidget(b)
            if text == "В раскладку →":
                b.setObjectName("Primary")
        bar2.addStretch(1)
        root.addLayout(bar2)
        # --- холст + слои
        mid = QHBoxLayout()
        mid.addWidget(self.view, 1)
        side = QVBoxLayout()
        side.addWidget(QLabel("<b>Слои</b> (галочка — показать; клик — рабочий слой)"))
        self.lst = QListWidget()
        self.lst.setSelectionMode(QAbstractItemView.SingleSelection)
        self.lst.setMinimumWidth(280)
        self.lst.itemChanged.connect(self._layer_vis)
        self.lst.currentRowChanged.connect(self._layer_pick)
        side.addWidget(self.lst, 1)
        row = QHBoxLayout()
        b_new = QPushButton("Новый слой…")
        b_new.clicked.connect(self._new_layer)
        b_mv = QPushButton("Выбранное → на слой")
        b_mv.setToolTip("Перенести выбранные объекты на рабочий слой (выделенный в списке)")
        b_mv.clicked.connect(self._to_layer)
        row.addWidget(b_new)
        row.addWidget(b_mv)
        side.addLayout(row)
        self.lb_info = QLabel("")
        self.lb_info.setWordWrap(True)
        side.addWidget(self.lb_info)
        mid.addLayout(side)
        root.addLayout(mid, 1)
        # --- ввод цифрами и строка состояния
        low = QHBoxLayout()
        low.addWidget(QLabel("Ввод:"))
        self.ed = QLineEdit()
        self.ed.setPlaceholderText("цифры + Enter: длина · «ширина высота» · радиус · «dx dy» (разделитель — пробел, ; или запятая; дробные — точка)")
        self.ed.returnPressed.connect(self._enter)
        low.addWidget(self.ed, 1)
        root.addLayout(low)
        self.lb_status = QLabel("Пустой эскиз. Выберите инструмент и рисуйте. Колесо — масштаб, Alt+ЛКМ или СКМ — сдвиг.")
        root.addWidget(self.lb_status)
        self.view.changed.connect(self._refresh_ui)
        self.view.status.connect(self.lb_status.setText)
        for seq, fn in (("Ctrl+Z", self._undo), ("Ctrl+Y", self._redo), ("Ctrl+Shift+Z", self._redo)):
            QShortcut(QKeySequence(seq), self, activated=fn)
        self._refresh_ui()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not getattr(self, "_fitted", False):
            self._fitted = True
            self.view.fit()

    # ------------------------------------------------------------------ действия
    def _tool(self, k: str):
        self.view.set_tool(k)
        self.tool_btns[k].setChecked(True)
        self.view.setFocus()

    def _grid(self, v):
        self.view.grid = float(v)
        self.view.viewport().update()

    def _enter(self):
        t = self.ed.text().strip()
        self.ed.clear()
        if t:
            self.view.numeric(t)
            self.view._update_ghost()
        elif self.view.tool == "poly":
            self.view.finish_poly(False)
        self.view.setFocus()

    def _undo(self):
        if self.sk.undo():
            self.view.sel = set()
            self.view.cancel()
            self.view.rebuild()

    def _redo(self):
        if self.sk.redo():
            self.view.sel = set()
            self.view.rebuild()

    def _delete(self):
        if self.view.sel:
            self.sk.delete(self.view.sel)
            self.view.sel = set()
            self.view.rebuild()

    def _fit(self):
        self.view.fit()

    def _join(self):
        n = self.sk.join_open()
        self.view.rebuild()
        self.lb_status.setText(f"Склеено контуров: {n}." if n else "Нечего склеивать: нет цепочек с совпадающими концами.")

    def _check(self):
        pr = self.sk.problems()
        QMessageBox.information(self, "Проверка эскиза", "Замечаний нет — эскиз готов к раскладке." if not pr else "\n".join(pr[:25]))

    def _open(self):
        p, _ = QFileDialog.getOpenFileName(self, "Открыть DXF в эскиз", "", "Чертежи (*.dxf *.svg);;Все файлы (*)")
        if not p:
            return
        try:
            from ..importer import read_drawing
            raw = read_drawing(p)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Не открылось", str(exc))
            return
        self.sk.snapshot()
        new = Sketch.from_raw(raw, os.path.splitext(os.path.basename(p))[0])
        self.sk.entities = new.entities
        self.sk.layers = new.layers
        self.sk.current_layer = new.current_layer
        self.sk._next = new._next
        self.sk.name = new.name
        self.view.sel = set()
        self.view.rebuild()
        self.view.fit()

    def _save(self):
        p, _ = QFileDialog.getSaveFileName(self, "Сохранить эскиз", (self.sk.name or "эскиз") + ".dxf", "DXF (*.dxf)")
        if p:
            try:
                write_dxf(self.sk, p)
                self.lb_status.setText(f"Сохранено: {p}")
            except OSError as exc:
                QMessageBox.warning(self, "Не сохранилось", str(exc))

    def _send(self):
        if not self.sk.entities:
            QMessageBox.information(self, "В раскладку", "Эскиз пуст.")
            return
        bad = [p for p in self.sk.problems() if "Разомкнутые" in p]
        if bad and QMessageBox.question(self, "В раскладку", "\n".join(bad) + "\n\nВсё равно отправить? Разомкнутые контуры в деталь не попадут.") != QMessageBox.Yes:
            return
        if self.to_layout:
            self.to_layout(self.sk.to_raw(self.sk.name or "Эскиз"), self.sk.name or "Эскиз")

    # ------------------------------------------------------------------ слои
    def _refresh_ui(self):
        cur = self.sk.current_layer
        used = self.sk.used_layers()
        self.lst.blockSignals(True)
        self.lst.clear()
        for name, lay in self.sk.layers.items():
            it = QListWidgetItem(f"{name} — {layer_title(name)} · {used.get(name, 0)} шт")
            it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if lay.visible else Qt.Unchecked)
            it.setForeground(QBrush(QColor(layer_color(name))))
            self.lst.addItem(it)
            if name == cur:
                self.lst.setCurrentItem(it)
        self.lst.blockSignals(False)
        n = len(self.view.sel)
        if n:
            sel = [e for e in self.sk.entities if e.id in self.view.sel]
            bs = [e.bbox() for e in sel]
            w = max(b[2] for b in bs) - min(b[0] for b in bs)
            h = max(b[3] for b in bs) - min(b[1] for b in bs)
            self.lb_info.setText(f"Выбрано: {n} · габарит {w:.1f} × {h:.1f} мм · слой: {', '.join(sorted({e.layer for e in sel}))}")
        else:
            self.lb_info.setText(f"Рабочий слой: <b>{cur}</b>. Объектов: {len(self.sk.entities)}.")

    def _layer_vis(self, it):
        name = it.data(Qt.UserRole)
        if name in self.sk.layers:
            self.sk.layers[name].visible = it.checkState() == Qt.Checked
            self.view.rebuild()

    def _layer_pick(self, row):
        it = self.lst.item(row)
        if it is not None:
            self.sk.current_layer = it.data(Qt.UserRole)
            self.lb_info.setText(f"Рабочий слой: <b>{self.sk.current_layer}</b>")

    def _new_layer(self):
        dlg = LayerDialog(self)
        if dlg.exec() == QDialog.Accepted:
            name = dlg.name()
            self.sk.ensure_layer(name)
            self.sk.current_layer = name
            self.view.rebuild()

    def _to_layer(self):
        if not self.view.sel:
            self.lb_status.setText("Сначала выберите объекты на холсте.")
            return
        n = self.sk.move_to_layer(self.view.sel, self.sk.current_layer)
        self.view.rebuild()
        self.lb_status.setText(f"На слой {self.sk.current_layer} перенесено: {n}.")
