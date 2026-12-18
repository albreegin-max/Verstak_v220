"""Вкладка «Эскизы»: чертёжный редактор для деталей и фурнитуры.

Слева — инструменты, сверху — действия, справа — слои и дерево объектов, снизу — материал и ввод размеров.
Как в Corel: узлы (инструмент «Узлы»), объединение/слияние/вычитание/пересечение контуров.
Вид 2D или 3D (вращение плоскости чертежа, выдавливание контура на толщину материала)."""
from __future__ import annotations

import math
import os

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QPainter, QPainterPath, QPen, QShortcut, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QDockWidget, QFrame, QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QGridLayout, QSpinBox, QTabWidget, QCheckBox, QRadioButton, QVBoxLayout, QWidget)

from ..core.layers import parse_layer
from .sketch_props import PropBar
from .sketch_ruler import Ruler
from .sketch_icons import icon
from .node_edit import NodeBar, NodeEditor, tool_cursor, tool_icon
from ..sketch.dxf import write_dxf
from ..sketch.model import (Entity, Sketch, arc_three_points, layer_color, layer_title, op_layer_name, rect_entity,
                            slot_entity)

TOOLS = [("select", "Выбор", "V", "Выбор: клик по линии, рамка (слева направо — целиком внутри). Shift — добавить."),
         ("node", "Узлы", "N", "Узлы (как «Форма» в Corel): клик по объекту — видны узлы и ручки. Узел скользит по своей линии; "
                               "Ctrl — свободно; Shift — по оси; Alt — как в Corel (тянуть кривую за тело). Двойной клик — добавить узел."),
         ("line", "Линия", "L", "Линия: клики; цифра + Enter — длина в сторону курсора; «dx dy» — по осям. ПКМ/Esc — конец."),
         ("poly", "Полилиния", "P", "Полилиния: клики по вершинам; Enter или ПКМ — закончить; замкнуть — кликнуть в первую точку."),
         ("rect", "Прямоугольник", "R", "Прямоугольник: два угла; после первого можно ввести «ширина высота» и Enter."),
         ("circle", "Окружность", "C", "Окружность: центр, затем радиус кликом или цифрой."),
         ("arc", "Дуга", "A", "Дуга по трём точкам: начало, точка на дуге, конец."),
         ("slot", "Паз", "S", "Паз (скруглённый): центры торцов; ширина — в поле «Ширина паза». Цифра — длина."),
         ("move", "Сдвиг", "M", "Сдвиг выбранного: базовая точка → точка назначения; цифры «dx dy»."),
         ("copy", "Копия", "K", "Копия выбранного: базовая точка → точка назначения; цифры «dx dy».")]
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
    viewChanged = Signal()        # сдвиг/масштаб — для линеек
    nudge = Signal(int, int, float)   # сдвиг стрелками: ux, uy, множитель шага (Shift ×10, Ctrl ÷10)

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
        self.order: list = []          # порядок выбора (для вычитания)
        self.ne = NodeEditor(self)     # редактор узлов (gui/node_edit.py)
        self.grid = 1.0                # шаг привязки/сетки, мм
        self.gw, self.gh = 3000.0, 2000.0      # размеры поля сетки, мм (центр — начало координат)
        self.axis_len = 100.0
        self.thickness = 16.0
        self.slot_w = 8.0
        self.cursor = (0.0, 0.0)
        self.yaw, self.pitch, self.mode3d = 0.0, 90.0, False
        self._snaps: list = []
        self._pan = None
        self._rot = None
        self._box = None
        self._drag = None
        self._drag_snap = False
        self._ghost: QGraphicsPathItem | None = None
        self._scale = 0.5
        self._apply_transform()
        self.viewport().setCursor(tool_cursor("select"))
        self.rebuild()

    # ------------------------------------------------------------------ вид 2D/3D
    def _matrix(self) -> QTransform:
        s = self._scale
        ph, th = math.radians(self.yaw), math.radians(self.pitch)
        st = math.sin(th)
        return QTransform(s * math.cos(ph), -s * math.sin(ph) * st, -s * math.sin(ph), -s * math.cos(ph) * st, 0, 0)

    def _apply_transform(self, center: QPointF | None = None):
        self.setTransform(self._matrix())
        if center is not None:
            self.centerOn(center)
        self.viewport().update()

    def set_mode3d(self, on: bool):
        c = self.mapToScene(self.viewport().rect().center())
        self.mode3d = bool(on)
        if on:
            self.yaw, self.pitch = -35.0, 38.0
        else:
            self.yaw, self.pitch = 0.0, 90.0
        self._apply_transform(c)
        self.rebuild()

    def _off_for_screen(self, dy_px: float) -> QPointF:
        """Сдвиг в координатах сцены, дающий смещение по экрану на dy_px пикселей вниз."""
        inv, ok = self.transform().inverted()
        if not ok:
            return QPointF(0, 0)
        a, b = inv.map(QPointF(0, 0)), inv.map(QPointF(0, dy_px))
        return QPointF(b.x() - a.x(), b.y() - a.y())

    # ------------------------------------------------------------------ отрисовка
    def rebuild(self):
        self.sc.clear()
        self._ghost = None
        self._snaps = []
        s = max(self._scale, 1e-6)
        depth_px = self.thickness * s * math.cos(math.radians(self.pitch)) if self.mode3d else 0.0
        off = self._off_for_screen(depth_px) if depth_px > 0.5 else None
        for e in self.sk.entities:
            lay = self.sk.layers.get(e.layer)
            if lay is not None and not lay.visible:
                continue
            o = e.outline(max(0.02, 0.6 / s))
            if len(o) < 2:
                continue
            path = QPainterPath(QPointF(float(o[0][0]), float(o[0][1])))
            for x, y in o[1:]:
                path.lineTo(float(x), float(y))
            if e.is_closed():
                path.closeSubpath()
            selected = e.id in self.sel
            col = QColor(255, 140, 0) if selected else QColor(layer_color(e.layer))
            kind = parse_layer(e.layer).kind
            if off is not None and e.is_closed() and kind == "panel":
                dim = QColor(col.red() // 2, col.green() // 2, col.blue() // 2)
                bottom = QGraphicsPathItem(path)
                bottom.setPos(off)
                pb = QPen(dim, 0)
                pb.setCosmetic(True)
                bottom.setPen(pb)
                bottom.setZValue(0.5)
                self.sc.addItem(bottom)
                step = max(1, len(o) // 48)
                for k in range(0, len(o), step):
                    ln = self.sc.addLine(float(o[k][0]), float(o[k][1]), float(o[k][0]) + off.x(), float(o[k][1]) + off.y(), pb)
                    ln.setZValue(0.6)
            it = QGraphicsPathItem(path)
            pen = QPen(col, 0)
            pen.setCosmetic(True)
            pen.setWidthF(2.6 if selected else 1.4)
            it.setPen(pen)
            if self.mode3d and e.is_closed() and kind == "panel":
                it.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 45)))
            it.setZValue(5 if selected else 1)
            self.sc.addItem(it)
            if lay is None or not lay.locked:
                self._snaps += e.snap_points()
        self._draw_axes()
        if self.tool == "node":
            self.ne.draw()
        self.sc.setSceneRect(QRectF(-self.gw, -self.gh, 2 * self.gw, 2 * self.gh))
        self.changed.emit()

    def _draw_axes(self):
        L = self.axis_len
        defs = [((0, 0, L, 0), QColor(235, 90, 80), "X"), ((0, 0, 0, L), QColor(90, 210, 110), "Y")]
        for (x0, y0, x1, y1), col, name in defs:
            pen = QPen(col, 0)
            pen.setCosmetic(True)
            pen.setWidthF(2)
            ln = self.sc.addLine(x0, y0, x1, y1, pen)
            ln.setZValue(0.2)
            t = QGraphicsSimpleTextItem(name)
            t.setBrush(QBrush(col))
            t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            t.setPos(x1, y1)
            t.setZValue(0.2)
            self.sc.addItem(t)
        # ось Z: вверх от начала координат (в виде сверху — точка)
        col = QColor(90, 150, 255)
        pen = QPen(col, 0)
        pen.setCosmetic(True)
        pen.setWidthF(2)
        zpx = L * self._scale * math.cos(math.radians(self.pitch))
        o = self._off_for_screen(-zpx) if zpx > 1 else QPointF(0, 0)
        if zpx > 1:
            ln = self.sc.addLine(0, 0, o.x(), o.y(), pen)
            ln.setZValue(0.2)
        t = QGraphicsSimpleTextItem("Z")
        t.setBrush(QBrush(col))
        t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        t.setPos(o.x(), o.y())
        t.setZValue(0.2)
        self.sc.addItem(t)
        if zpx <= 1:
            d = self.sc.addEllipse(-3, -3, 6, 6, pen)
            d.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)

    def drawBackground(self, p, rect):
        super().drawBackground(p, rect)
        W, H = self.gw / 2.0, self.gh / 2.0
        border = QPen(QColor(90, 96, 110), 0)
        border.setCosmetic(True)
        p.setPen(border)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(-W, -H, self.gw, self.gh))
        if self.grid <= 0:
            return
        step = self.grid
        while step * self._scale < 8:          # слишком мелкая сетка не рисуется
            step *= 5
        pen = QPen(QColor(46, 50, 60), 0)
        pen.setCosmetic(True)
        p.setPen(pen)
        n = int(W // step)
        if n > 600 or int(H // step) > 600:
            return
        for i in range(-n, n + 1):
            x = i * step
            p.drawLine(QPointF(x, -H), QPointF(x, H))
        m = int(H // step)
        for j in range(-m, m + 1):
            y = j * step
            p.drawLine(QPointF(-W, y), QPointF(W, y))
        axis = QPen(QColor(70, 76, 90), 0)
        axis.setCosmetic(True)
        p.setPen(axis)

    def fit(self):
        b = self.sk.bounds()
        if b is None:
            r = QRectF(-300, -200, 600, 400)
        else:
            w, h = max(b[2] - b[0], 20), max(b[3] - b[1], 20)
            r = QRectF(b[0] - w * 0.15, b[1] - h * 0.15, w * 1.3, h * 1.3)
        vw, vh = max(1, self.viewport().width()), max(1, self.viewport().height())
        self._scale = min(vw / r.width(), vh / r.height())
        self._apply_transform(r.center())
        self.rebuild()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        self.viewChanged.emit()

    def wheelEvent(self, ev):
        k = 1.25 if ev.angleDelta().y() > 0 else 0.8
        pos = self.mapToScene(ev.position().toPoint())
        self.scale(k, k)
        self._scale *= k
        after = self.mapToScene(ev.position().toPoint())
        d = after - pos
        self.translate(d.x(), d.y())
        self.viewport().update()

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

    # ------------------------------------------------------------------ выбор
    def set_sel(self, ids, add: bool = False):
        ids = self.sk.group_ids(ids) if ids else set()
        if add:
            ids = self.sel | ids
        self.order = [i for i in self.order if i in ids] + sorted(i for i in ids if i not in self.order)
        self.sel = set(ids)
        if self.tool == "node":
            if len(self.sel) == 1:
                self.ne.activate(self.sk.get(next(iter(self.sel))))
            else:
                self.ne.reset()
        self.rebuild()

    # ------------------------------------------------------------------ команды
    def set_tool(self, t: str):
        self.tool = t
        self.pts = []
        self._clear_ghost()
        self.ne.reset()
        if t == "node" and len(self.sel) == 1:
            self.ne.activate(self.sk.get(next(iter(self.sel))))
        self.viewport().setCursor(tool_cursor("node") if t == "node" else (tool_cursor("select") if t == "select" else Qt.CrossCursor))
        if t in ("move", "copy") and not self.sel:
            self.status.emit("Сначала выберите объекты (инструмент «Выбор»), потом «Сдвиг/Копия».")
        else:
            self.status.emit(dict((k, h) for k, _n, _s, h in TOOLS).get(t, ""))
        self.rebuild()

    def cancel(self):
        self.pts = []
        self._clear_ghost()

    def _clear_ghost(self):
        if self._ghost is not None:
            self.sc.removeItem(self._ghost)
            self._ghost = None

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
            self.status.emit("Не понял число. Примеры: 200 · 200 100")
            return
        if not self.pts:
            if len(nums) == 2 and self.tool in ("line", "poly", "rect", "circle", "slot", "arc", "move", "copy"):
                self.commit_point((nums[0], nums[1]))          # координаты первой точки
            else:
                self.status.emit("Сначала поставьте первую точку (клик) или введите её координаты «x y».")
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
        if ev.button() == Qt.MiddleButton or (ev.button() == Qt.LeftButton and ev.modifiers() & Qt.AltModifier and self.tool != "node"):
            self._pan = ev.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            return
        sp = self.mapToScene(ev.position().toPoint())
        if ev.button() == Qt.RightButton:
            self._rot = (ev.position().toPoint(), self.yaw, self.pitch, False)   # вращение в 3D / отмена команды в 2D
            return
        if ev.button() != Qt.LeftButton:
            return
        self.setFocus()
        if self.tool == "select":
            self._box = (sp, sp)
            return
        if self.tool == "node":
            self.ne.press(sp, ev.modifiers())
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
        if self._rot is not None and self.mode3d:
            p0, yaw0, pitch0, _moved = self._rot
            d = ev.position().toPoint() - p0
            if abs(d.x()) + abs(d.y()) > 3:
                c = self.mapToScene(self.viewport().rect().center())
                self.yaw = yaw0 + d.x() * 0.4
                self.pitch = max(10.0, min(90.0, pitch0 + d.y() * 0.4))
                self._rot = (p0, yaw0, pitch0, True)
                self._apply_transform(c)
                self.rebuild()
            return
        sp = self.mapToScene(ev.position().toPoint())
        pt = self._snap(sp, bool(ev.modifiers() & Qt.ShiftModifier))
        self.cursor = pt
        if self.tool == "node" and self.ne.move(sp, ev.modifiers()):
            self.status.emit(f"X {pt[0]:.2f}   Y {pt[1]:.2f}")
            return
        if self._drag is not None:
            eid, i = self._drag
            e = self.sk.get(eid)
            if e is not None:
                if not self._drag_snap:
                    self.sk.snapshot()
                    self._drag_snap = True
                e.set_node(i, pt)
                self.rebuild()
            return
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
        if ev.button() == Qt.RightButton and self._rot is not None:
            moved = self._rot[3]
            self._rot = None
            if not moved:                       # короткий правый клик: закончить/отменить команду
                if self.tool == "poly" and len(self.pts) >= 2:
                    self.finish_poly(False)
                else:
                    self.cancel()
            return
        if ev.button() == Qt.LeftButton and self.tool == "node" and self.ne.release(self.mapToScene(ev.position().toPoint()), ev.modifiers()):
            return
        if ev.button() == Qt.LeftButton and self._drag is not None:
            self._drag = None
            return
        if ev.button() == Qt.LeftButton and self._box is not None:
            a, b = self._box
            self._box = None
            self._clear_ghost()
            add = bool(ev.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier))
            tiny = math.hypot(a.x() - b.x(), a.y() - b.y()) * self._scale < 4
            if tiny:
                e = self._hit(b.x(), b.y())
                self.set_sel({e.id} if e else set(), add=add)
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
                self.set_sel(ids, add=add)

    def mouseDoubleClickEvent(self, ev):
        sp = self.mapToScene(ev.position().toPoint())
        if self.tool == "poly" and len(self.pts) >= 2:
            self.finish_poly(False)
        elif self.tool == "node" and ev.button() == Qt.LeftButton:
            self.ne.double_click(sp)
        else:
            super().mouseDoubleClickEvent(ev)

    def keyPressEvent(self, ev):
        k = ev.key()
        if self.tool == "node" and self.ne.key(ev):
            return
        if k == Qt.Key_Escape:
            self.cancel()
            self.rebuild()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            if self.tool == "poly":
                self.finish_poly(False)
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.sel and self.tool != "node":
            m = ev.modifiers()
            f = 10.0 if m & Qt.ShiftModifier else (0.1 if m & Qt.ControlModifier else 1.0)
            self.nudge.emit({Qt.Key_Left: -1, Qt.Key_Right: 1}.get(k, 0), {Qt.Key_Up: 1, Qt.Key_Down: -1}.get(k, 0), f)
        elif k == Qt.Key_Delete:
            if self.sel:
                self.sk.delete(self.sel)
                self.sel = set()
                self.order = []
                self.rebuild()
        else:
            for key, _name, sc, _h in TOOLS:
                if ev.text().upper() == sc and not ev.modifiers():
                    self.set_tool(key)
                    self.changed.emit()
                    return
            super().keyPressEvent(ev)

    # ------------------------------------------------------------------ резинка и призрак
    def _ghost_path(self) -> QPainterPath | None:
        t, c = self.tool, self.cursor
        P = QPainterPath()
        if t in ("select", "node") or not self.pts:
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
        ltr = a.x() <= b.x()
        col = QColor(80, 160, 255) if ltr else QColor(90, 210, 110)
        pen = QPen(col, 0, Qt.SolidLine if ltr else Qt.DashLine)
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


class GridDialog(QDialog):
    """Размер поля сетки (центр — начало координат), шаг привязки, длина осей."""

    def __init__(self, view: SketchView, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Сетка и оси")
        f = QFormLayout(self)
        self.w = LayerDialog._spin(view.gw, "мм")
        self.h = LayerDialog._spin(view.gh, "мм")
        self.w.setRange(100, 20000)
        self.h.setRange(100, 20000)
        self.step = LayerDialog._spin(view.grid, "мм")
        self.step.setRange(0, 1000)
        self.step.setDecimals(2)
        self.axis = LayerDialog._spin(view.axis_len, "мм")
        self.axis.setRange(10, 2000)
        f.addRow("Ширина поля (X)", self.w)
        f.addRow("Высота поля (Y)", self.h)
        f.addRow("Шаг сетки и привязки (0 — выкл.)", self.step)
        f.addRow("Длина осей X, Y, Z", self.axis)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


class XformDialog(QDialog):
    """Точные преобразования: сдвиг на длину, поворот на градусы вокруг точки, отражение, размер."""
    TITLES = {"move": "Сдвиг на размер", "rotate": "Поворот", "mirror": "Отражение", "size": "Размер"}

    def __init__(self, kind: str, box, parent=None):
        super().__init__(parent)
        self.kind, self.box = kind, box
        self.setWindowTitle(self.TITLES[kind])
        self.setMinimumWidth(360)
        w, h = box[2] - box[0], box[3] - box[1]
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Выбрано: габарит <b>{w:.2f} × {h:.2f}</b> мм · левый нижний угол ({box[0]:.2f}; {box[1]:.2f})"))
        f = QFormLayout()

        def spin(lo, hi, val, dec=2, suf=" мм", step=1.0):
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(step)
            sp.setValue(val)
            sp.setSuffix(suf)
            return sp
        self.copy = QCheckBox("Оставить оригинал (сделать копию)")
        if kind == "move":
            self.dx, self.dy = spin(-100000, 100000, 0.0), spin(-100000, 100000, 0.0)
            self.cnt = QSpinBox()
            self.cnt.setRange(1, 500)
            self.cnt.setValue(1)
            self.cnt.setToolTip("1 — просто сдвиг. Больше 1 — размножить рядом с шагом сдвига (всего экземпляров с оригиналом).")
            f.addRow("По X", self.dx)
            f.addRow("По Y", self.dy)
            f.addRow("Всего экземпляров", self.cnt)
        elif kind == "rotate":
            self.ang = spin(-360, 360, 90.0, 2, "°", 5.0)
            self.about = QComboBox()
            for k, t in (("center", "Центр выбранного"), ("origin", "Начало координат (0; 0)"), ("point", "Заданная точка")):
                self.about.addItem(t, k)
            self.px, self.py = spin(-100000, 100000, 0.0), spin(-100000, 100000, 0.0)
            f.addRow("Угол (+ против часовой)", self.ang)
            f.addRow("Вокруг", self.about)
            f.addRow("Точка X", self.px)
            f.addRow("Точка Y", self.py)
            self.about.currentIndexChanged.connect(lambda *_: (self.px.setEnabled(self.about.currentData() == "point"),
                                                              self.py.setEnabled(self.about.currentData() == "point")))
            self.px.setEnabled(False)
            self.py.setEnabled(False)
            lay.addLayout(f)
            lay.addWidget(self.copy)
        elif kind == "mirror":
            self.rx = QRadioButton("Относительно оси X (по вертикали вверх-вниз)")
            self.ry = QRadioButton("Относительно оси Y (слева-направо)")
            self.rl = QRadioButton("Относительно выбранной линии (выберите её последней)")
            self.rx.setChecked(True)
            for r in (self.rx, self.ry, self.rl):
                lay.addWidget(r)
            self.copy.setChecked(True)
            lay.addWidget(self.copy)
        elif kind == "size":
            self.pct = spin(0.1, 10000, 100.0, 2, " %", 5.0)
            self.nw = spin(0.01, 1000000, max(w, 0.01))
            self.nh = spin(0.01, 1000000, max(h, 0.01))
            f.addRow("Масштаб", self.pct)
            f.addRow("Ширина", self.nw)
            f.addRow("Высота", self.nh)
            self._lock = False
            self.pct.valueChanged.connect(lambda v: self._set_from(v / 100.0))
            self.nw.valueChanged.connect(lambda v: self._set_from(v / max(w, 1e-9)) if not self._lock and w > 1e-9 else None)
            self.nh.valueChanged.connect(lambda v: self._set_from(v / max(h, 1e-9)) if not self._lock and h > 1e-9 else None)
            lay.addLayout(f)
            lay.addWidget(QLabel("<i>Размер меняется пропорционально, от центра выбранного.</i>"))
        if kind == "move":
            lay.addLayout(f)
            lay.addWidget(self.copy)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _set_from(self, k: float):
        self._lock = True
        w, h = self.box[2] - self.box[0], self.box[3] - self.box[1]
        self.pct.setValue(k * 100.0)
        self.nw.setValue(w * k)
        self.nh.setValue(h * k)
        self._lock = False

    def values(self) -> dict:
        if self.kind == "move":
            return {"dx": self.dx.value(), "dy": self.dy.value(), "count": self.cnt.value(), "copy": self.copy.isChecked()}
        if self.kind == "rotate":
            return {"angle": self.ang.value(), "about": self.about.currentData(), "px": self.px.value(), "py": self.py.value(),
                    "copy": self.copy.isChecked()}
        if self.kind == "mirror":
            return {"axis": "x" if self.rx.isChecked() else "y" if self.ry.isChecked() else "line", "copy": self.copy.isChecked()}
        return {"scale": self.pct.value() / 100.0}


class SketchTab(QWidget):
    def __init__(self, to_layout=None, materials=None, parent=None):
        super().__init__(parent)
        self.to_layout = to_layout          # callable(RawDrawing, имя) -> None
        self.materials = materials or (lambda: [])      # callable() -> [(название, толщина)]
        self.sk = Sketch()
        self.view = SketchView(self.sk)
        self._sync = False
        self._cur_t = 16.0
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        # ---------------- верхняя панель
        top = QHBoxLayout()
        def ibtn(name, fn, tip, checkable=False, size=26):
            b = QToolButton()
            b.setIcon(icon(name, size))
            b.setIconSize(QSize(size, size))
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setAutoRaise(False)
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumSize(38, 36)
            b.clicked.connect(fn)
            return b
        self.btn3d = ibtn("3d", self._mode3d, "3D вид: вращение плоскости чертежа и толщина детали.\nВ 3D правая кнопка мыши + движение — повернуть.", True)
        for name, fn, tip in (("undo", self._undo, "Отменить [Ctrl+Z]"), ("redo", self._redo, "Вернуть [Ctrl+Y]"),
                              ("delete", self._delete, "Удалить выбранное [Delete]"),
                              ("join", self._join, "Склеить концы: отрезки с совпадающими концами → замкнутый контур"),
                              ("check", self._check, "Проверить эскиз: разомкнутые контуры, дубли, нулевые элементы"),
                              ("fit", self._fit, "Показать всё"), ("grid", self._grid_dialog, "Сетка: размер поля, шаг, длина осей"),
                              ("open", self._open, "Открыть чертёж DXF в эскиз…"), ("save", self._save, "Сохранить эскиз в DXF…")):
            top.addWidget(ibtn(name, fn, tip))
            if name == "fit":
                top.addWidget(self.btn3d)
        b_dk = QPushButton("Панели по умолчанию")
        b_dk.setToolTip("Вернуть панели «Свойства», «Инструменты», «Слои и объекты», «Ввод» на места.\nПанели можно тянуть за заголовок и отрывать от окна.")
        b_dk.setFocusPolicy(Qt.NoFocus)
        b_dk.clicked.connect(lambda: self.restore_docks(True))
        top.addSpacing(10)
        top.addWidget(b_dk)
        top.addStretch(1)
        b_con = QPushButton("В конструктор →")
        b_con.setToolTip("Отправить деталь в Конструктор (раздел в разработке)")
        b_con.setFocusPolicy(Qt.NoFocus)
        b_con.clicked.connect(self._send_constructor)
        b_lay = QPushButton("В раскрой →")
        b_lay.setObjectName("Primary")
        b_lay.setToolTip("Добавить эскиз как деталь в список раскладки")
        b_lay.setFocusPolicy(Qt.NoFocus)
        b_lay.clicked.connect(self._send)
        top.addWidget(b_con)
        top.addWidget(b_lay)
        root.addLayout(top)
        self.props = PropBar(self)
        # всё остальное — плавающие панели вокруг холста (как в CorelDRAW): тянутся за заголовок, можно оторвать
        self.mw = QMainWindow()
        self.mw.setWindowFlags(Qt.Widget)
        self.mw.setDockOptions(QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks | QMainWindow.AnimatedDocks)
        root.addWidget(self.mw, 1)
        # ---------------- центр: слева инструменты, холст, справа слои и дерево
        left = QVBoxLayout()
        left.setSpacing(3)
        self.tool_btns: dict[str, QToolButton] = {}
        left.addWidget(QLabel("<b>Рисование</b>"))
        two = QHBoxLayout()                     # два «курсора»: обычный выбор и работа с узлами
        for key, tip in (("select", "Выбор [V]: перетаскивать и выделять объекты целиком"),
                         ("node", "Узлы [N]: точки, ручки и сегменты отдельно от объекта (как «Форма» в Corel)")):
            b = QToolButton()
            b.setIcon(tool_icon(key))
            b.setIconSize(QSize(30, 30))
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumSize(58, 44)
            b.clicked.connect(lambda _=False, k=key: self._tool(k))
            two.addWidget(b)
            self.tool_btns[key] = b
        left.addLayout(two)
        grid = QGridLayout()
        n = 0
        for key, name, sc, hint in TOOLS:
            if key in ("select", "node"):
                continue
            b = QToolButton()
            b.setIcon(icon(key, 28))
            b.setIconSize(QSize(28, 28))
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setToolTip(f"<b>{name}</b> [{sc}]<br>{hint}")
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumSize(58, 44)
            b.clicked.connect(lambda _=False, k=key: self._tool(k))
            grid.addWidget(b, n // 2, n % 2)
            self.tool_btns[key] = b
            n += 1
        left.addLayout(grid)
        self.tool_btns["select"].setChecked(True)
        left.addSpacing(6)
        left.addWidget(QLabel("<b>Объекты</b>"))
        og = QGridLayout()
        for n, (name, fn, tip) in enumerate((
                ("combine", self._combine, "<b>Объединить</b><br>Собрать выбранное в один объект (выбирается и двигается целиком)"),
                ("ungroup", self._ungroup, "<b>Разъединить</b><br>Разбить объединённый объект"),
                ("union", lambda: self._bool("union"), "<b>Слияние</b><br>Слить пересекающиеся контуры в один (исходные заменяются)"),
                ("diff", lambda: self._bool("diff"), "<b>Вычитание</b><br>Из первого выбранного вычесть остальные (порядок выбора важен: Shift+клик)"),
                ("inter", lambda: self._bool("inter"), "<b>Пересечение</b><br>Создать контур на пересечении выбранных; исходные остаются"),
                ("move", self._xform_move, "<b>Сдвиг на размер…</b><br>Сдвинуть или размножить выбранное на заданную длину"),
                ("rotate", self._xform_rotate, "<b>Поворот…</b><br>Повернуть на заданный угол вокруг точки"),
                ("mirror", self._xform_mirror, "<b>Отражение…</b><br>Зеркало по оси X, оси Y или по выбранной линии"),
                ("size", self._xform_size, "<b>Размер…</b><br>Изменить размер выбранного (пропорционально)"))):
            b = QToolButton()
            b.setIcon(icon(name, 28))
            b.setIconSize(QSize(28, 28))
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumSize(58, 44)
            b.clicked.connect(lambda _=False, f=fn: f())
            og.addWidget(b, n // 2, n % 2)
        left.addLayout(og)
        left.addSpacing(6)
        left.addWidget(QLabel("Ширина паза"))
        self.sp_slot = QDoubleSpinBox()
        self.sp_slot.setRange(1, 200)
        self.sp_slot.setValue(8)
        self.sp_slot.setSuffix(" мм")
        self.sp_slot.setToolTip("Ширина паза для инструмента «Паз»")
        self.sp_slot.valueChanged.connect(lambda v: setattr(self.view, "slot_w", float(v)))
        left.addWidget(self.sp_slot)
        left.addStretch(1)
        centre = QGridLayout()
        centre.setSpacing(0)
        centre.setContentsMargins(0, 0, 0, 0)
        self.node_bar = NodeBar(self.view.ne)
        self.node_bar.setVisible(False)
        self.ruler_h = Ruler(self.view, True)
        self.ruler_v = Ruler(self.view, False)
        self.corner = QLabel("мм")
        self.corner.setAlignment(Qt.AlignCenter)
        self.corner.setFixedSize(Ruler.SIZE, Ruler.SIZE)
        self.corner.setStyleSheet("font-size:9px;color:#8a93a3;background:#1a1d24;")
        centre.addWidget(self.node_bar, 0, 0, 1, 2)
        centre.addWidget(self.corner, 1, 0)
        centre.addWidget(self.ruler_h, 1, 1)
        centre.addWidget(self.ruler_v, 2, 0)
        centre.addWidget(self.view, 2, 1)
        centre.setRowStretch(2, 1)
        centre.setColumnStretch(1, 1)
        cw = QWidget()
        cw.setLayout(centre)
        self.mw.setCentralWidget(cw)
        side = QVBoxLayout()
        side.addWidget(QLabel("<b>Слои</b> (галочка — показать; клик — рабочий слой)"))
        self.lst = QListWidget()
        self.lst.setSelectionMode(QAbstractItemView.SingleSelection)
        self.lst.setMinimumWidth(200)
        self.lst.setMaximumHeight(190)
        self.lst.itemChanged.connect(self._layer_vis)
        self.lst.currentRowChanged.connect(self._layer_pick)
        side.addWidget(self.lst)
        row = QHBoxLayout()
        b_new = QPushButton("Новый слой…")
        b_new.clicked.connect(self._new_layer)
        b_mv = QPushButton("Выбранное → на слой")
        b_mv.setToolTip("Перенести выбранные объекты на рабочий слой (выделенный в списке)")
        b_mv.clicked.connect(self._to_layer)
        row.addWidget(b_new)
        row.addWidget(b_mv)
        side.addLayout(row)
        side.addWidget(QLabel("<b>Объекты</b> (двойной клик или F2 — переименовать)"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.tree.itemSelectionChanged.connect(self._tree_select)
        self.tree.itemChanged.connect(self._tree_rename)
        side.addWidget(self.tree, 1)
        self.lb_info = QLabel("")
        self.lb_info.setWordWrap(True)
        side.addWidget(self.lb_info)
        # ---------------- низ: материал и ввод в одной строке, ниже статус
        low = QHBoxLayout()
        low.addWidget(QLabel("Материал:"))
        self.cb_mat = QComboBox()
        self.cb_mat.setMinimumWidth(240)
        self.cb_mat.setToolTip("При смене материала проверяются слои: глухие отверстия и пазы могут стать сквозными и наоборот")
        low.addWidget(self.cb_mat)
        self.lb_th = QLabel("")
        low.addWidget(self.lb_th)
        low.addSpacing(12)
        low.addWidget(QLabel("Ввод:"))
        self.ed = QLineEdit()
        self.ed.setPlaceholderText("цифры + Enter: длина · «ширина высота» · радиус · «dx dy» (разделитель — пробел, ; или запятая; дробные — точка)")
        self.ed.returnPressed.connect(self._enter)
        low.addWidget(self.ed, 1)
        self.lb_status = QLabel("Пустой эскиз. Колесо — масштаб, Alt+ЛКМ или СКМ — сдвиг. Начало координат — в центре поля.")
        bot = QWidget()
        bl = QVBoxLayout(bot)
        bl.setContentsMargins(4, 2, 4, 2)
        bl.addLayout(low)
        bl.addWidget(self.lb_status)
        # ---------------- док-панели
        def dock(title, name, widget, area, allowed=Qt.AllDockWidgetAreas):
            d = QDockWidget(title)
            d.setObjectName(name)
            d.setWidget(widget)
            d.setAllowedAreas(allowed)
            d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
            self.mw.addDockWidget(area, d)
            return d
        lw = QWidget()
        lw.setLayout(left)
        sw = QWidget()
        sw.setLayout(side)
        sw.setMinimumWidth(240)
        self.dk_props = dock("Свойства", "dk_props", self.props, Qt.TopDockWidgetArea)
        self.dk_tools = dock("Инструменты", "dk_tools", lw, Qt.LeftDockWidgetArea)
        self.dk_side = dock("Слои и объекты", "dk_side", sw, Qt.RightDockWidgetArea)
        self.dk_bot = dock("Ввод и статус", "dk_bot", bot, Qt.BottomDockWidgetArea)
        self._dock_default = self.mw.saveState()
        self._fill_materials()
        self.cb_mat.activated.connect(self._material_changed)
        self.view.changed.connect(self._refresh_ui)
        self.view.nudge.connect(self.props.nudge)
        self.view.status.connect(self.lb_status.setText)
        for seq, fn in (("Ctrl+Z", self._undo), ("Ctrl+Y", self._redo), ("Ctrl+Shift+Z", self._redo)):
            QShortcut(QKeySequence(seq), self, activated=fn)
        self.restore_docks()
        self._refresh_ui()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not getattr(self, "_fitted", False):
            self._fitted = True
            self.view.fit()
        self._fill_materials(keep=True)

    def _dock_settings(self):
        return QSettings("Verstak", "sketch_panels")

    def hideEvent(self, ev):
        try:
            self._dock_settings().setValue("state", self.mw.saveState())
        except Exception:
            pass
        super().hideEvent(ev)

    def restore_docks(self, default: bool = False):
        """Вернуть панели на места (default) или восстановить запомненные."""
        try:
            if default:
                self.mw.restoreState(self._dock_default)
                for d in (self.dk_props, self.dk_tools, self.dk_side, self.dk_bot):
                    d.setFloating(False)
                    d.show()
            else:
                st = self._dock_settings().value("state")
                if st:
                    self.mw.restoreState(st)
        except Exception:
            pass

    # ------------------------------------------------------------------ инструменты и действия
    def _tool(self, k: str):
        self.view.set_tool(k)
        self.tool_btns[k].setChecked(True)
        self.view.setFocus()

    def _mode3d(self):
        self.view.set_mode3d(self.btn3d.isChecked())
        self.lb_status.setText("3D: правая кнопка мыши + движение — вращение, колесо — масштаб." if self.btn3d.isChecked()
                               else "Вид сверху (2D).")

    def _grid_dialog(self):
        d = GridDialog(self.view, self)
        if d.exec() == QDialog.Accepted:
            v = self.view
            v.gw, v.gh, v.grid, v.axis_len = d.w.value(), d.h.value(), d.step.value(), d.axis.value()
            v.rebuild()
            v.viewport().update()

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
            self.view.sel, self.view.order = set(), []
            self.view.ne.reset()
            self.view.cancel()
            self.view.rebuild()

    def _redo(self):
        if self.sk.redo():
            self.view.sel, self.view.order = set(), []
            self.view.ne.reset()
            self.view.rebuild()

    def _delete(self):
        if self.view.sel:
            self.sk.delete(self.view.sel)
            self.view.sel, self.view.order = set(), []
            self.view.rebuild()

    def _fit(self):
        self.view.fit()

    def _join(self):
        n = self.sk.join_open()
        self.view.rebuild()
        self.lb_status.setText(f"Склеено контуров: {n}." if n else "Нечего склеивать: нет цепочек с совпадающими концами.")

    def _check(self):
        pr = self.sk.problems()
        QMessageBox.information(self, "Проверка эскиза", "Замечаний нет — эскиз готов к раскрою." if not pr else "\n".join(pr[:25]))

    def _combine(self):
        n = self.sk.combine_objects(self.view.sel)
        self.lb_status.setText(f"Объединено объектов: {n}." if n else "Выберите два и больше объектов.")
        self.view.set_sel(set(self.view.sel))

    def _ungroup(self):
        n = self.sk.ungroup(self.view.sel)
        self.lb_status.setText(f"Разъединено объектов: {n}." if n else "В выбранном нет объединённых объектов.")
        self.view.rebuild()

    def _bool(self, op: str):
        ids = [i for i in self.view.order if i in self.view.sel]
        n, msg = self.sk.boolean(op, ids, keep_sources=(op == "inter"))
        self.view.sel, self.view.order = set(), []
        self.view.ne.reset()
        self.view.rebuild()
        self.lb_status.setText(msg)

    # ---------------------------------------------------------------- преобразования с точными значениями
    def _sel_ids(self):
        ids = set(self.view.sel)
        if not ids:
            self.lb_status.setText("Сначала выберите объекты (инструмент «Выбор»).")
        return ids

    def _sel_box(self, ids):
        bs = [e.bbox() for e in self.sk.entities if e.id in ids]
        return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)

    def _after_xform(self, msg):
        self.view.rebuild()
        self.lb_status.setText(msg)

    def _xform_move(self):
        ids = self._sel_ids()
        if not ids:
            return
        d = XformDialog("move", self._sel_box(ids), self)
        if d.exec() != QDialog.Accepted:
            return
        v = d.values()
        n = max(1, v["count"])
        if n > 1:
            out = self.sk.array_linear(ids, v["dx"], v["dy"], n)
            self._after_xform(f"Размножено: ещё {len(out)} шт. с шагом {v['dx']:g} × {v['dy']:g} мм.")
        elif v["copy"]:
            self.sk.move(ids, v["dx"], v["dy"], copy_=True)
            self._after_xform(f"Копия со сдвигом {v['dx']:g} × {v['dy']:g} мм.")
        else:
            self.sk.move(ids, v["dx"], v["dy"])
            self._after_xform(f"Сдвиг на {v['dx']:g} × {v['dy']:g} мм.")

    def _xform_rotate(self):
        ids = self._sel_ids()
        if not ids:
            return
        box = self._sel_box(ids)
        d = XformDialog("rotate", box, self)
        if d.exec() != QDialog.Accepted:
            return
        v = d.values()
        cx, cy = {"center": ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), "origin": (0.0, 0.0), "point": (v["px"], v["py"])}[v["about"]]
        self.sk.rotate(ids, cx, cy, v["angle"], copy_=v["copy"])
        self._after_xform(f"Поворот на {v['angle']:g}° вокруг ({cx:.1f}; {cy:.1f}).")

    def _xform_mirror(self):
        ids = self._sel_ids()
        if not ids:
            return
        d = XformDialog("mirror", self._sel_box(ids), self)
        if d.exec() != QDialog.Accepted:
            return
        v = d.values()
        if v["axis"] == "x":
            p0, p1, rest = (0.0, 0.0), (1.0, 0.0), ids
        elif v["axis"] == "y":
            p0, p1, rest = (0.0, 0.0), (0.0, 1.0), ids
        else:                                               # по выбранной линии: последняя выбранная — ось, остальные отражаются
            order = [i for i in self.view.order if i in ids]
            axis = self.sk.get(order[-1]) if order else None
            if axis is None or axis.kind not in ("line", "poly", "path") or len(ids) < 2:
                self.lb_status.setText("Для отражения по линии выберите объект(ы) и линию-ось последней (Shift+клик).")
                return
            o = axis.outline(0.1)
            p0, p1 = tuple(o[0]), tuple(o[-1])
            rest = ids - {axis.id}
        out = self.sk.mirror(rest, p0, p1, copy_=v["copy"])
        self._after_xform(f"Отражено объектов: {len(out) or len(rest)}.")

    def _xform_size(self):
        ids = self._sel_ids()
        if not ids:
            return
        box = self._sel_box(ids)
        d = XformDialog("size", box, self)
        if d.exec() != QDialog.Accepted:
            return
        k = d.values()["scale"]
        if abs(k - 1.0) < 1e-9 or k <= 0:
            return
        import numpy as _np
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        m = _np.array([[k, 0, cx - k * cx], [0, k, cy - k * cy], [0, 0, 1.0]])
        self.sk.transform(ids, m)
        self._after_xform(f"Масштаб {k * 100:g}%: {(box[2] - box[0]) * k:.2f} × {(box[3] - box[1]) * k:.2f} мм.")

    def _open(self):
        p, _ = QFileDialog.getOpenFileName(self, "Открыть чертёж в эскиз", "", "Чертежи (*.dxf *.svg);;Все файлы (*)")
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
        self.view.sel, self.view.order = set(), []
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
            QMessageBox.information(self, "В раскрой", "Эскиз пуст.")
            return
        bad = [p for p in self.sk.problems() if "Разомкнутые" in p]
        if bad and QMessageBox.question(self, "В раскрой", "\n".join(bad) + "\n\nВсё равно отправить? Разомкнутые контуры в деталь не попадут.") != QMessageBox.Yes:
            return
        if self.to_layout:
            self.to_layout(self.sk.to_raw(self.sk.name or "Эскиз"), self.sk.name or "Эскиз", self.current_material())

    def _send_constructor(self):
        QMessageBox.information(self, "В конструктор", "Раздел «Конструктор» ещё в разработке. План: деталь из конструктора одним нажатием "
                                "открывается здесь, правится и возвращается обратно. Пока эскиз можно сохранить в DXF или отправить в раскрой.")

    # ------------------------------------------------------------------ материал
    def _fill_materials(self, keep: bool = False):
        cur = self.cb_mat.currentData() if keep else None
        items = []
        try:
            items = list(self.materials())
        except Exception:  # noqa: BLE001
            items = []
        self.cb_mat.blockSignals(True)
        self.cb_mat.clear()
        self.cb_mat.addItem("Без материала (толщина по слою)", None)
        for name, th in items:
            self.cb_mat.addItem(f"{name} · {th:g} мм" if th else name, (name, float(th or 0)))
        if cur is not None:
            for i in range(self.cb_mat.count()):
                if self.cb_mat.itemData(i) == cur:
                    self.cb_mat.setCurrentIndex(i)
        self.cb_mat.blockSignals(False)

    def current_material(self):
        d = self.cb_mat.currentData()
        return d[0] if d else ""

    def _material_changed(self, _i=None):
        d = self.cb_mat.currentData()
        new_t = float(d[1]) if d and d[1] > 0 else None
        if new_t is None:
            self.lb_th.setText("")
            return
        old_t = self._cur_t
        if self.sk.entities and abs(new_t - old_t) > 1e-6:
            rep = self.sk.blind_report(old_t, new_t)
            if rep:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Warning)
                box.setWindowTitle("Смена материала: проверьте глубины")
                box.setText(f"Толщина изменится с {old_t:g} на {new_t:g} мм. Что поменяется:")
                box.setInformativeText("\n".join(rep[:20]))
                fix = box.addButton("Привести слои контура к толщине", QMessageBox.AcceptRole)
                box.addButton("Оставить как есть", QMessageBox.RejectRole)
                box.exec()
                if box.clickedButton() is fix:
                    n = self.sk.retarget_thickness(new_t)
                    self.lb_status.setText(f"Слоёв контура переименовано: {n}. Глубины сверловки и пазов проверьте вручную.")
        self._cur_t = new_t
        self.view.thickness = new_t
        self.lb_th.setText(f"Толщина {new_t:g} мм")
        self.view.rebuild()

    # ------------------------------------------------------------------ слои и дерево
    def _refresh_ui(self):
        if self._sync:
            return
        self._sync = True
        try:
            self._fill_layers()
            self._fill_tree()
            self._info()
            self.node_bar.setVisible(self.view.tool == "node")
            self.props.refresh()
            b = self.tool_btns.get(self.view.tool)
            if b is not None and not b.isChecked():
                b.setChecked(True)
        finally:
            self._sync = False

    def _fill_layers(self):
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

    def _fill_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        by: dict[str, list] = {}
        for e in self.sk.entities:
            by.setdefault(e.layer, []).append(e)
        for name in self.sk.layers:
            if name not in by:
                continue
            top = QTreeWidgetItem([f"{name} ({len(by[name])})"])
            top.setForeground(0, QBrush(QColor(layer_color(name))))
            top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            for e in by[name]:
                ch = QTreeWidgetItem([("⛓ " if e.group else "") + e.title()])
                ch.setData(0, Qt.UserRole, e.id)
                ch.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
                top.addChild(ch)
                if e.id in self.view.sel:
                    ch.setSelected(True)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self.tree.blockSignals(False)

    def _info(self):
        n = len(self.view.sel)
        if n:
            sel = [e for e in self.sk.entities if e.id in self.view.sel]
            bs = [e.bbox() for e in sel]
            w = max(b[2] for b in bs) - min(b[0] for b in bs)
            h = max(b[3] for b in bs) - min(b[1] for b in bs)
            self.lb_info.setText(f"Выбрано: {n} · габарит {w:.1f} × {h:.1f} мм · слой: {', '.join(sorted({e.layer for e in sel}))}")
        else:
            self.lb_info.setText(f"Рабочий слой: <b>{self.sk.current_layer}</b>. Объектов: {len(self.sk.entities)}.")

    def _tree_select(self):
        if self._sync:
            return
        ids = set()
        for it in self.tree.selectedItems():
            if it.parent() is None:
                for k in range(it.childCount()):
                    ids.add(it.child(k).data(0, Qt.UserRole))
            else:
                ids.add(it.data(0, Qt.UserRole))
        self._sync = True
        try:
            self.view.set_sel(ids)
        finally:
            self._sync = False
        self._info()

    def _tree_rename(self, item, _col=0):
        if self._sync or item.parent() is None:
            return
        e = self.sk.get(item.data(0, Qt.UserRole))
        if e is None:
            return
        name = item.text(0).replace("⛓", "").strip()
        self.sk.snapshot()
        e.name = "" if name == e.title() else name

    def _layer_vis(self, it):
        if self._sync:
            return
        name = it.data(Qt.UserRole)
        if name in self.sk.layers:
            self.sk.layers[name].visible = it.checkState() == Qt.Checked
            self.view.rebuild()

    def _layer_pick(self, row):
        it = self.lst.item(row)
        if it is not None and not self._sync:
            self.sk.current_layer = it.data(Qt.UserRole)
            self.lb_info.setText(f"Рабочий слой: <b>{self.sk.current_layer}</b>")

    def _new_layer(self):
        dlg = LayerDialog(self, self._cur_t)
        if dlg.exec() == QDialog.Accepted:
            name = dlg.name()
            self.sk.ensure_layer(name)
            self.sk.current_layer = name
            self.view.rebuild()

    def _to_layer(self):
        if not self.view.sel:
            self.lb_status.setText("Сначала выберите объекты на холсте или в дереве.")
            return
        n = self.sk.move_to_layer(self.view.sel, self.sk.current_layer)
        self.view.rebuild()
        self.lb_status.setText(f"На слой {self.sk.current_layer} перенесено: {n}.")
