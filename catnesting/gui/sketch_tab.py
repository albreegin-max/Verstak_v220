"""Вкладка «Эскизы»: чертёжный редактор для деталей и фурнитуры.

Слева — инструменты, сверху — действия, справа — слои и дерево объектов, снизу — материал и ввод размеров.
Как в Corel: узлы (инструмент «Узлы»), объединение/слияние/вычитание/пересечение контуров.
Вид 2D или 3D (вращение плоскости чертежа, выдавливание контура на толщину материала)."""
from __future__ import annotations

import copy
import math
import os

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QDockWidget, QFrame, QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QColorDialog, QGridLayout, QMenu, QSpinBox, QTabWidget, QCheckBox, QRadioButton, QVBoxLayout, QWidget)

from ..core.geometry import mat_translate
from ..core.layers import parse_layer
from .sketch_panels import AlignPanel, CornersPanel
from .sketch_props import PropBar
from .sketch_ruler import Ruler
from .sketch_icons import bind, canvas_colors, icon, iconize, is_light, on_theme
from .node_edit import NodeBar, NodeEditor, tool_cursor, tool_icon
from ..sketch.dxf import write_dxf
from ..sketch.props import anchor_point
from ..sketch.svg import write_svg
from ..sketch.model import (Entity, Sketch, arc_three_points, layer_color, layer_title, op_layer_name, rect_entity,
                            slot_entity)

TOOLS = [("select", "Выбор", "V", "Выбор: клик по линии или внутри контура — выделить, потянуть — переместить (привязка к узлам, Shift — по оси). Рамка: слева направо — целиком внутри. Shift — добавить/убрать, Alt+клик — объект под выбранным. ПКМ — меню."),
         ("node", "Узлы", "N", "Узлы (как «Форма» в Corel): клик по объекту — видны узлы и ручки. Узел скользит по своей линии; "
                               "Ctrl — свободно; Shift — по оси; Alt — свободно. Тело кривой тянется с изгибом (как в Corel), Alt — сдвинуть сегмент целиком. Двойной клик — добавить узел."),
         ("line", "Линия", "L", "Линия: клики; цифра + Enter — длина в сторону курсора; «dx dy» — по осям. ПКМ/Esc — конец."),
         ("poly", "Полилиния", "P", "Полилиния: клики по вершинам; Enter или ПКМ — закончить; замкнуть — кликнуть в первую точку."),
         ("rect", "Прямоугольник", "R", "Прямоугольник: два угла; после первого можно ввести «ширина высота» и Enter."),
         ("circle", "Окружность", "C", "Окружность: центр, затем радиус кликом или цифрой."),
         ("arc", "Дуга", "A", "Дуга по трём точкам: начало, точка на дуге, конец."),
         ("slot", "Паз", "S", "Паз (скруглённый): центры торцов; ширина — в поле «Ширина паза». Цифра — длина."),
         ("measure", "Рулетка", "U", "Рулетка: два клика — расстояние между точками (длина, ΔX, ΔY, угол). Ctrl — привязка к серединам, пересечениям и линиям. Esc — убрать замер."),
         ("move", "Сдвиг", "M", "Сдвиг выбранного: базовая точка → точка назначения; цифры «dx dy»."),
         ("copy", "Копия", "K", "Копия выбранного: базовая точка → точка назначения; цифры «dx dy».")]
OPS = [("panel", "Контур детали (FK)"), ("drill", "Сверловка Ø/глубина (Z)"), ("pocket", "Паз / выборка (NZ)"),
       ("cut_inner", "Внутренний рез"), ("engrave", "Гравировка")]


def _inside(poly, x: float, y: float) -> bool:
    """Точка внутри многоугольника (чётность пересечений луча)."""
    if len(poly) < 3:
        return False
    px, py = poly[:, 0], poly[:, 1]
    qx, qy = np.roll(px, -1), np.roll(py, -1)
    cond = (py > y) != (qy > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = px + (y - py) * (qx - px) / (qy - py)
    return bool(np.count_nonzero(cond & (x < xi)) % 2)


def _intersections(a, b, cap: int = 400):
    """Точки пересечения двух ломаных (по первым cap сегментам — защита от тяжёлых кривых)."""
    if len(a) < 2 or len(b) < 2:
        return []
    a, b = a[:cap + 1], b[:cap + 1]
    p, r = a[:-1][:, None, :], (a[1:] - a[:-1])[:, None, :]
    q, sv = b[:-1][None, :, :], (b[1:] - b[:-1])[None, :, :]
    den = r[..., 0] * sv[..., 1] - r[..., 1] * sv[..., 0]
    qp = q - p
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (qp[..., 0] * sv[..., 1] - qp[..., 1] * sv[..., 0]) / den
        u = (qp[..., 0] * r[..., 1] - qp[..., 1] * r[..., 0]) / den
    ok = (np.abs(den) > 1e-12) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
    ii, jj = np.nonzero(ok)
    out = []
    for i, j in zip(ii[:20], jj[:20]):
        pt = a[i] + t[i, j] * (a[i + 1] - a[i])
        out.append((float(pt[0]), float(pt[1])))
    return out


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


def _seg_mids(e) -> list:
    """Середины (по длине) всех сегментов объекта."""
    out = []
    for sg in e.segments():
        f = sg.flatten(0.05)
        if len(f) < 2:
            continue
        seg = np.hypot(*np.diff(f, axis=0).T)
        tot = float(seg.sum())
        if tot < 1e-9:
            continue
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        h = tot / 2.0
        k = min(max(int(np.searchsorted(cum, h)), 1), len(f) - 1)
        t = (h - cum[k - 1]) / max(seg[k - 1], 1e-12)
        m = f[k - 1] + (f[k] - f[k - 1]) * t
        out.append((float(m[0]), float(m[1])))
    return out


class SketchView(QGraphicsView):
    changed = Signal()            # геометрия или выделение изменились
    status = Signal(str)
    viewChanged = Signal()        # сдвиг/масштаб — для линеек
    close_requested = Signal()
    combine_requested = Signal()
    weld_requested = Signal()
    export_requested = Signal()
    import_requested = Signal()
    ungroup_requested = Signal()
    request_tool = Signal(str)    # вернуть вкладку к инструменту (например, «select» после операции)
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
        self.setBackgroundBrush(QBrush(QColor(*canvas_colors()["bg"])))
        on_theme(self._retheme)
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
        self._mv = None                # перенос выбранного мышью в режиме «Выбор»
        self._sc = None                # растягивание за маркер габаритной рамки
        self._hcur = None              # маркер рамки под курсором (для смены курсора)
        self.clip: list = []           # буфер обмена эскиза (копии объектов)
        self.guides: list = []         # вспомогательные линии (только для работы, в DXF/ЧПУ не идут): ("h", y) | ("v", x) | ("l", p0, p1)
        self.guide_sel = -1
        self.mirror_x = None           # не None — рисовать зеркальный «призрак» эскиза относительно X=mirror_x (редактор профиля фрезы)
        self.images: list = []         # растровые подложки (gui/sketch_image.py): для рисования/обводки, в DXF/ЧПУ не идут
        self.guide_preview = None      # тянется из линейки: ("h"|"v", значение)
        self._gdrag = None             # индекс перетаскиваемой вспомогательной линии
        self.bool_op = None            # режим «объект с объектом»: union | diff | inter
        self.bool_first = None         # id первого объекта (инструмент)
        self.axis_cb = None            # колбэк режима «отразить от линии»
        self.pick_exclude: set = set()
        self.snap_note = ""
        self.snap_hit = None           # (x, y, вид) — куда сейчас «прилипли»: вид node | mid | line | cross | guide
        self.mat_lookup = None         # callable(имя) -> Material | None (для заливки материалом)
        self._tex_cache: dict = {}
        self.measure = None            # последний замер рулеткой: (a, b)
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
        zi = 0
        gfirst: dict = {}                                                 # группы (внешний контур + дыры): заливка одним путём, дыры пустые
        for e in self.sk.entities:
            lay = self.sk.layers.get(e.layer)
            if e.group and e.is_closed() and not e.hidden and (lay is None or lay.visible):
                gfirst.setdefault(e.group, e.id)
        for e in self.sk.entities:
            lay = self.sk.layers.get(e.layer)
            if e.hidden or (lay is not None and not lay.visible):
                continue
            o = e.outline(max(0.005, 0.25 / s))
            if len(o) < 2:
                continue
            path = QPainterPath(QPointF(float(o[0][0]), float(o[0][1])))
            for x, y in o[1:]:
                path.lineTo(float(x), float(y))
            if e.is_closed():
                path.closeSubpath()
            nofill = bool(e.group and e.is_closed() and gfirst.get(e.group) != e.id)
            if e.group and e.is_closed() and gfirst.get(e.group) == e.id:
                path.setFillRule(Qt.OddEvenFill)
                for e2 in self.sk.entities:
                    if e2.group == e.group and e2.id != e.id and e2.is_closed() and not e2.hidden:
                        o2 = e2.outline(max(0.005, 0.25 / s))
                        if len(o2) >= 3:
                            sub = QPainterPath(QPointF(float(o2[0][0]), float(o2[0][1])))
                            for x, y in o2[1:]:
                                sub.lineTo(float(x), float(y))
                            sub.closeSubpath()
                            path.addPath(sub)
            selected = e.id in self.sel
            col = QColor(255, 140, 0) if selected else QColor(e.color if e.color else layer_color(e.layer))
            if is_light() and not selected and col.lightness() > 120:          # на светлом поле светлые линии темнеем
                col = col.darker(190)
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
            if e.lw > 0:                       # заданная толщина — в мм чертежа, но не тоньше 1.4 px на экране
                pen.setCosmetic(False)
                pen.setWidthF(max(e.lw, (1.9 if selected else 1.0) / s))
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
            else:
                pen.setCosmetic(True)
                pen.setWidthF(1.9 if selected else 1.0)
            it.setPen(pen)
            if self.mode3d and e.is_closed() and kind == "panel" and not nofill:
                it.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 45)))
            br = self._fill_brush(e)
            if br is not None and e.is_closed() and not nofill:
                it.setBrush(br)
            it.setZValue(1 + zi * 1e-3 + (4 if selected and not e.fill else 0))
            zi += 1
            self.sc.addItem(it)
            if lay is None or not lay.locked:
                self._snaps += e.snap_points()
                if e.is_closed():
                    self._snaps += self._box9(e.bbox())            # габаритные точки: углы, середины сторон, центр
        self._draw_measure()
        self._draw_axes()
        self._draw_handles()
        if self.tool == "node":
            self.ne.draw()
        self.sc.setSceneRect(QRectF(-self.gw, -self.gh, 2 * self.gw, 2 * self.gh))
        self.changed.emit()

    def _fill_brush(self, e):
        f = e.fill
        if not f:
            return None
        if f.startswith("#"):
            c = QColor(f)
            c.setAlpha(170)
            return QBrush(c)
        if f.startswith("mat:"):
            name = f[4:]
            br = self._tex_cache.get(name)
            if br is None:
                br = QBrush(QColor(200, 180, 140, 170))
                m = self.mat_lookup(name) if self.mat_lookup else None
                if m is not None:
                    try:
                        from PIL.ImageQt import ImageQt
                        from PySide6.QtGui import QPixmap
                        from ..core.textures import material_tile
                        im = material_tile(m.texture, m.color, m.image_b64, m.texture_vertical).convert("RGBA")
                        br = QBrush(QPixmap.fromImage(ImageQt(im)))
                        br.setTransform(QTransform().scale(1.0, -1.0))          # вид перевёрнут по Y — картинка остаётся «стоя»
                    except Exception:  # noqa: BLE001
                        br = QBrush(QColor(m.color))
                self._tex_cache[name] = br
            return br
        return None

    def _draw_measure(self):
        if not self.measure:
            return
        (ax, ay), (bx, by) = self.measure
        ink = QColor(200, 110, 0) if is_light() else QColor(255, 220, 80)
        pen = QPen(ink, 0, Qt.DashLine)
        pen.setCosmetic(True)
        pen.setWidthF(1.6)
        ln = self.sc.addLine(ax, ay, bx, by, pen)
        ln.setZValue(30)
        solid = QPen(ink, 0)
        solid.setCosmetic(True)
        solid.setWidthF(1.2)
        for x, y in ((ax, ay), (bx, by)):
            d = self.sc.addEllipse(-3, -3, 6, 6, solid, QBrush(ink))
            d.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            d.setPos(x, y)
            d.setZValue(31)
        dx, dy = bx - ax, by - ay
        t = QGraphicsSimpleTextItem(f"{math.hypot(dx, dy):.2f} мм   ΔX {dx:.2f}   ΔY {dy:.2f}   {math.degrees(math.atan2(dy, dx)):.1f}°")
        t.setBrush(QBrush(ink))
        t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        t.setPos((ax + bx) / 2, (ay + by) / 2)
        t.setZValue(32)
        self.sc.addItem(t)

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

    # ------------------------------------------------------------------ вспомогательные линии
    @staticmethod
    def _gline(g):
        """(точка, единичное направление) вспомогательной линии."""
        if g[0] == "h":
            return (0.0, g[1]), (1.0, 0.0)
        if g[0] == "v":
            return (g[1], 0.0), (0.0, 1.0)
        (x0, y0), (x1, y1) = g[1], g[2]
        L = math.hypot(x1 - x0, y1 - y0) or 1.0
        return (x0, y0), ((x1 - x0) / L, (y1 - y0) / L)

    def _gdist(self, g, x, y) -> float:
        (px, py), (ux, uy) = self._gline(g)
        return abs((x - px) * uy - (y - py) * ux)

    def _guide_at(self, x, y, tol=None) -> int:
        tol = tol if tol is not None else 6.0 / max(self._scale, 1e-9)
        best, bd = -1, tol
        for i, g in enumerate(self.guides):
            d = self._gdist(g, x, y)
            if d < bd:
                best, bd = i, d
        return best

    def _guide_nodes(self) -> list:
        """Пересечения вспомогательных линий между собой + середины отрезков-направляющих — точки привязки."""
        out = []
        for g in self.guides:
            if g[0] == "l":
                out.append(((g[1][0] + g[2][0]) / 2.0, (g[1][1] + g[2][1]) / 2.0))
        for i in range(len(self.guides)):
            (p, u) = self._gline(self.guides[i])
            for j in range(i + 1, len(self.guides)):
                (q, v) = self._gline(self.guides[j])
                den = u[0] * v[1] - u[1] * v[0]
                if abs(den) < 1e-9:
                    continue
                t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / den
                out.append((p[0] + u[0] * t, p[1] + u[1] * t))
        return out

    def add_guide(self, g):
        self.guides.append(g)
        self.guide_sel = len(self.guides) - 1
        self.viewport().update()

    def drawForeground(self, p, rect):
        super().drawForeground(p, rect)
        if self.mirror_x is not None and not self.mode3d:
            gp = QPen(QColor(255, 170, 60), 0, Qt.DashLine)
            gp.setCosmetic(True)
            p.setPen(gp)
            p.setBrush(Qt.NoBrush)
            ax2 = 2.0 * self.mirror_x
            for e in self.sk.entities:
                if e.hidden:
                    continue
                o = e.outline(0.01)
                if len(o) >= 2:
                    p.drawPolyline(QPolygonF([QPointF(ax2 - float(a), float(b)) for a, b in o]))
        if self.mode3d or (not self.guides and self.guide_preview is None):
            self._draw_snap_glyph(p)
            return
        cx, cy = rect.center().x(), rect.center().y()
        big = (rect.width() + rect.height()) * 2.0 + 1e4
        items = [(g, i == self.guide_sel) for i, g in enumerate(self.guides)]
        if self.guide_preview is not None:
            items.append((self.guide_preview, False))
        for g, sel in items:
            (px, py), (ux, uy) = self._gline(g)
            t0 = (cx - px) * ux + (cy - py) * uy                   # ближайшая к центру вида точка линии
            mx, my = px + ux * t0, py + uy * t0
            col = QColor(255, 140, 0) if sel else (QColor(0, 120, 190) if is_light() else QColor(70, 200, 240))
            pen = QPen(col, 0, Qt.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawLine(QPointF(mx - ux * big, my - uy * big), QPointF(mx + ux * big, my + uy * big))
        self._draw_snap_glyph(p)

    _SNAP_TITLE = {"node": "узел", "mid": "середина", "line": "на линии", "cross": "пересечение", "guide": "вспомогательная"}

    def _set_snap(self, x, y, kind):
        old = self.snap_hit
        self.snap_hit = None if kind is None else (float(x), float(y), kind)
        if old != self.snap_hit:
            self.viewport().update()

    def _draw_snap_glyph(self, p):
        """Значок привязки у курсора, как в CorelDRAW: квадрат — узел, треугольник — середина, крест — пересечение,
        кружок с чертой — точка на линии, ромб — вспомогательная линия."""
        h = self.snap_hit
        if h is None or self.mode3d:
            return
        x, y, kind = h
        c = self.mapFromScene(QPointF(x, y))
        p.save()
        p.resetTransform()
        p.setRenderHint(QPainter.Antialiasing, True)
        col = QColor(255, 122, 26)
        halo = QPen(QColor(0, 0, 0, 150), 3.4)
        main = QPen(col, 1.6)
        cx, cy, r = float(c.x()), float(c.y()), 6.0
        shapes = []
        if kind == "node":
            shapes.append(QPolygonF([QPointF(cx - r, cy - r), QPointF(cx + r, cy - r), QPointF(cx + r, cy + r), QPointF(cx - r, cy + r), QPointF(cx - r, cy - r)]))
        elif kind == "mid":
            shapes.append(QPolygonF([QPointF(cx - r, cy + r * 0.8), QPointF(cx + r, cy + r * 0.8), QPointF(cx, cy - r), QPointF(cx - r, cy + r * 0.8)]))
        elif kind == "cross":
            shapes.append(QPolygonF([QPointF(cx - r, cy - r), QPointF(cx + r, cy + r)]))
            shapes.append(QPolygonF([QPointF(cx - r, cy + r), QPointF(cx + r, cy - r)]))
        elif kind == "guide":
            shapes.append(QPolygonF([QPointF(cx - r, cy), QPointF(cx, cy - r), QPointF(cx + r, cy), QPointF(cx, cy + r), QPointF(cx - r, cy)]))
        if kind == "line":
            for pen in (halo, main):
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(cx, cy), r * 0.75, r * 0.75)
                p.drawLine(QPointF(cx - r * 1.3, cy), QPointF(cx + r * 1.3, cy))
        else:
            for pen in (halo, main):
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                for sh in shapes:
                    p.drawPolyline(sh)
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        txt = self._SNAP_TITLE.get(kind, "")
        p.setPen(QColor(0, 0, 0, 170))
        p.drawText(QPointF(cx + 11, cy - 9), txt)
        p.setPen(col)
        p.drawText(QPointF(cx + 10, cy - 10), txt)
        p.restore()

    def _nearest_seg(self, ents, x, y):
        """Ближайший к точке отрезок контуров ents: (расстояние, p0, p1)."""
        best = (1e18, None, None)
        c = np.array([x, y])
        for e in ents:
            o = e.outline(0.1)
            if len(o) < 2:
                continue
            a, b = o[:-1], o[1:]
            ab = b - a
            L2 = np.maximum((ab ** 2).sum(1), 1e-12)
            t = np.clip(((c - a) * ab).sum(1) / L2, 0, 1)
            d = np.hypot(*(a + t[:, None] * ab - c).T)
            i = int(d.argmin())
            if d[i] < best[0] and L2[i] > 1e-10:
                best = (float(d[i]), (float(a[i][0]), float(a[i][1])), (float(b[i][0]), float(b[i][1])))
        return best

    def _pick_line(self, sp):
        """Режим «отразить от линии»: клик по линии, кромке контура или вспомогательной линии."""
        x, y = sp.x(), sp.y()
        tol = 12.0 / max(self._scale, 1e-9)
        cand = None
        gi = self._guide_at(x, y, tol)
        if gi >= 0:
            (p, u) = self._gline(self.guides[gi])
            cand = (self._gdist(self.guides[gi], x, y), p, (p[0] + u[0], p[1] + u[1]))
        d, a, b = self._nearest_seg([e for e in self._visible_ents() if e.id not in self.pick_exclude], x, y)
        if a is not None and d < tol and (cand is None or d < cand[0]):
            cand = (d, a, b)
        if cand is None:
            self.status.emit("Рядом нет линии. Кликните по линии, кромке контура или вспомогательной линии (Esc / правая кнопка — отмена).")
            return
        cb, self.axis_cb = self.axis_cb, None
        self.request_tool.emit("select")
        if cb:
            cb(cand[1], cand[2])

    def _del_guide(self, i):
        if 0 <= i < len(self.guides):
            del self.guides[i]
        self.guide_sel = -1
        self.viewport().update()

    def _clear_guides(self):
        self.guides, self.guide_sel = [], -1
        self.viewport().update()

    def _leave_pick(self):
        self.axis_cb, self.bool_first = None, None
        self.status.emit("Отменено.")
        self.request_tool.emit("select")

    def start_bool(self, op: str):
        self.bool_op, self.bool_first = op, None
        self.set_sel(set())
        self.set_tool("bool_" + op)
        name = {"union": "объединить", "diff": "вырезать", "inter": "оставить общую часть"}[op]
        self.status.emit(f"Кликните ПЕРВЫЙ объект (инструмент: он остаётся), затем ВТОРОЙ — он изменится ({name}). Esc — отмена.")

    def start_boundary(self):
        self.set_sel(set())
        self.set_tool("boundary")
        self.status.emit("Создать контур: кликните внутрь области, образованной пересечением замкнутых контуров. Esc — выход.")

    def _boundary_click(self, sp):
        n, msg, new = self.sk.boundary_at(sp.x(), sp.y(), "")
        self.status.emit(msg)
        if n:
            self.rebuild()
            self.set_sel(new)

    def _bool_click(self, sp):
        e = self._hit(sp.x(), sp.y())
        if e is None:
            self.status.emit("Кликните по замкнутому контуру.")
            return
        ids = self.sk.group_ids({e.id})
        if self.bool_first is None:
            self.bool_first = ids
            self.set_sel(ids)
            self.status.emit("Первый выбран. Теперь кликните ВТОРОЙ объект — он будет изменён.")
            return
        if ids & self.bool_first:
            return
        n, msg, new = self.sk.boolean_pair(self.bool_op, self.bool_first, ids)
        self.bool_first = None
        self.status.emit(msg)
        if n:
            self.set_sel(new)
            self.request_tool.emit("select")
        else:
            self.set_sel(set())
            self.status.emit(msg + " Выберите первый объект заново или Esc.")

    def _retheme(self):
        self.setBackgroundBrush(QBrush(QColor(*canvas_colors()["bg"])))
        try:
            self.rebuild()
        except Exception:  # noqa: BLE001
            self.viewport().update()

    def drawBackground(self, p, rect):
        super().drawBackground(p, rect)
        for L in self.images:
            L.paint(p)
        W, H = self.gw / 2.0, self.gh / 2.0
        border = QPen(QColor(*canvas_colors()["border"]), 0)
        border.setCosmetic(True)
        p.setPen(border)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(-W, -H, self.gw, self.gh))
        if self.grid <= 0:
            return
        step = self.grid
        while step * self._scale < 8:          # слишком мелкая сетка не рисуется
            step *= 5
        pen = QPen(QColor(*canvas_colors()["grid"]), 0)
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
    SNAP_PX = 22.0            # радиус привязки в пикселях экрана (в мм он растёт при отдалении)

    def _snap(self, sp: QPointF, ortho: bool = False, ctrl: bool = False):
        """Привязка: обычно к узлам/центрам и сетке; с Ctrl — ещё к серединам сегментов, пересечениям и точкам на самих линиях."""
        x, y = sp.x(), sp.y()
        tol = self.SNAP_PX / max(self._scale, 1e-9)
        best, bd = None, tol
        note = ""
        for sx, sy in self._snaps:
            d = math.hypot(sx - x, sy - y)
            if d < bd:
                best, bd, note = (sx, sy), d, "узел"
        for sx, sy in self._guide_nodes():
            d = math.hypot(sx - x, sy - y)
            if d < bd:
                best, bd, note = (sx, sy), d, "пересечение вспомогательных"
        if ctrl:
            for kind, (sx, sy) in self._ctrl_points(x, y, tol):
                d = math.hypot(sx - x, sy - y)
                if kind == "на линии":
                    d += tol * 0.5               # точки на линии — последний приоритет
                if d < bd:
                    best, bd, note = (sx, sy), d, kind
        if best is None and self.grid > 0:
            best = (round(x / self.grid) * self.grid, round(y / self.grid) * self.grid)
        pt = best or (x, y)
        if note == "":                                                    # не привязались к узлу — пробуем вспомогательные линии
            gx, gy = pt
            gtol = self.SNAP_PX * 0.7 / max(self._scale, 1e-9)
            for g in self.guides:                                         # к вспомогательным линиям: по координате или вдоль наклонной
                if g[0] == "v" and abs(x - g[1]) < gtol:
                    gx, note = g[1], "вспомогательная"
                elif g[0] == "h" and abs(y - g[1]) < gtol:
                    gy, note = g[1], "вспомогательная"
                elif g[0] == "l" and self._gdist(g, x, y) < gtol:
                    (p, u) = self._gline(g)
                    t = (x - p[0]) * u[0] + (y - p[1]) * u[1]
                    gx, gy, note = p[0] + u[0] * t, p[1] + u[1] * t, "вспомогательная"
            pt = (gx, gy)
        self.snap_note = note
        kind = {"узел": "node", "середина": "mid", "на линии": "line", "пересечение": "cross",
                "пересечение вспомогательных": "guide", "вспомогательная": "guide"}.get(note)
        self._set_snap(pt[0], pt[1], kind)
        if ortho and self.pts and not note:
            ax, ay = self.pts[-1]
            pt = (pt[0], ay) if abs(pt[0] - ax) >= abs(pt[1] - ay) else (ax, pt[1])
        return pt

    def _visible_ents(self):
        for e in self.sk.entities:
            lay = self.sk.layers.get(e.layer)
            if e.hidden or (lay is not None and (not lay.visible or lay.locked)):
                continue
            yield e

    def _ctrl_points(self, x: float, y: float, tol: float):
        """Дополнительные привязки у курсора: середины сегментов, пересечения, ближайшая точка линии."""
        out = []
        near = []
        for e in self._visible_ents():
            if e.distance(x, y) > tol * 3:
                continue
            near.append(e)
            for sg in e.segments():
                f = sg.flatten(0.05)
                if len(f) < 2:
                    continue
                seg = np.hypot(*np.diff(f, axis=0).T)
                tot = float(seg.sum())
                if tot < 1e-9:
                    continue
                cum = np.concatenate([[0.0], np.cumsum(seg)])
                h = tot / 2.0
                k = int(np.searchsorted(cum, h))
                k = min(max(k, 1), len(f) - 1)
                t = (h - cum[k - 1]) / max(seg[k - 1], 1e-12)
                m = f[k - 1] + (f[k] - f[k - 1]) * t
                out.append(("середина", (float(m[0]), float(m[1]))))
            o = e.outline(0.1)
            if len(o) >= 2:
                a, b = o[:-1], o[1:]
                ab = b - a
                L2 = np.maximum((ab ** 2).sum(1), 1e-12)
                t = np.clip(((np.array([x, y]) - a) * ab).sum(1) / L2, 0, 1)
                proj = a + t[:, None] * ab
                d = np.hypot(proj[:, 0] - x, proj[:, 1] - y)
                i = int(d.argmin())
                out.append(("на линии", (float(proj[i, 0]), float(proj[i, 1]))))
        near = near[:6]
        for i in range(len(near)):
            oi = near[i].outline(0.1)
            for j in range(i + 1, len(near)):
                oj = near[j].outline(0.1)
                for q in _intersections(oi, oj):
                    out.append(("пересечение", q))
        return out

    def _hit_stack(self, x, y):
        """Объекты под курсором сверху вниз: у замкнутых — клик внутри контура, у остальных — по линии."""
        tol = 6.0 / max(self._scale, 1e-9)
        res = []
        for e in reversed(list(self._visible_ents())):
            if e.distance(x, y) < tol:
                res.append(e)
            elif e.is_closed() and _inside(e.outline(0.3), x, y):
                res.append(e)
        return res

    def _hit(self, x, y):
        st = self._hit_stack(x, y)
        return st[0] if st else None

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
    def leaveEvent(self, ev):
        self._set_snap(0, 0, None)
        super().leaveEvent(ev)

    def set_tool(self, t: str):
        self.tool = t
        self._set_snap(0, 0, None)
        self.pts = []
        self._clear_ghost()
        self.ne.reset()
        if t == "node" and len(self.sel) == 1:
            self.ne.activate(self.sk.get(next(iter(self.sel))))
        self._hcur = None
        self.viewport().setCursor(tool_cursor("node") if t == "node" else (tool_cursor("select") if t == "select" else Qt.CrossCursor))
        if t in ("move", "copy") and not self.sel:
            self.status.emit("Сначала выберите объекты (инструмент «Выбор»), потом «Сдвиг/Копия».")
        else:
            self.status.emit(dict((k, h) for k, _n, _s, h in TOOLS).get(t, ""))
        self.rebuild()

    def cancel(self):
        self.pts = []
        self.measure = None
        self._clear_ghost()

    def _clear_ghost(self):
        if self._ghost is not None:
            self.sc.removeItem(self._ghost)
            self._ghost = None

    def _new(self, e):
        """Только что созданный объект сразу выделен — можно тут же вводить размеры на панели свойств."""
        if e is not None:
            self.sel, self.order = {e.id}, [e.id]
        return e

    def commit_point(self, pt):
        """Точка для текущего инструмента (клик или результат ввода цифрами)."""
        sk, t = self.sk, self.tool
        if t == "measure":
            if self.pts:
                self.measure = (self.pts[0], pt)
                self.pts = []
                self._clear_ghost()
                dx, dy = pt[0] - self.measure[0][0], pt[1] - self.measure[0][1]
                self.status.emit(f"Замер: {math.hypot(dx, dy):.3f} мм  ·  ΔX {dx:.3f}  ΔY {dy:.3f}  ·  угол {math.degrees(math.atan2(dy, dx)):.2f}°")
                self.rebuild()
            else:
                self.measure = None
                self.pts = [pt]
                self.rebuild()
            return
        if t == "line":
            if self.pts:
                self._new(sk.add(Entity("line", sk.current_layer, [self.pts[-1], pt])))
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
                self._new(sk.add(rect_entity(*self.pts[0], *pt, layer=sk.current_layer)))
                self.pts = []
                self.rebuild()
            else:
                self.pts = [pt]
        elif t == "circle":
            if self.pts:
                r = math.hypot(pt[0] - self.pts[0][0], pt[1] - self.pts[0][1])
                if r > 1e-6:
                    self._new(sk.add(Entity("circle", sk.current_layer, [self.pts[0]], r=r)))
                self.pts = []
                self.rebuild()
            else:
                self.pts = [pt]
        elif t == "arc":
            self.pts.append(pt)
            if len(self.pts) == 3:
                e = arc_three_points(*self.pts, layer=sk.current_layer)
                if e is not None:
                    self._new(sk.add(e))
                else:
                    self.status.emit("Три точки лежат на одной прямой — дугу построить нельзя.")
                self.pts = []
                self.rebuild()
        elif t == "slot":
            if self.pts:
                self._new(sk.add(slot_entity(self.pts[0], pt, self.slot_w, sk.current_layer)))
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
            self._new(self.sk.add(Entity("poly", self.sk.current_layer, list(self.pts), [0.0] * len(self.pts), closed)))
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
        if ev.button() == Qt.MiddleButton or (ev.button() == Qt.LeftButton and ev.modifiers() & Qt.AltModifier and self.tool not in ("node", "select")):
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
            self._select_press(sp, ev.modifiers())
            return
        if self.tool == "node":
            self.ne.press(sp, ev.modifiers())
            return
        if self.tool == "pickline":
            self._pick_line(sp)
            return
        if self.tool.startswith("bool_"):
            self._bool_click(sp)
            return
        if self.tool == "boundary":
            self._boundary_click(sp)
            return
        self.commit_point(self._snap(sp, bool(ev.modifiers() & Qt.ShiftModifier), bool(ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))))
        self._update_ghost()

    def _select_press(self, sp, mods):
        """Выбор: клик по линии или внутри замкнутого контура; потянуть — переместить; Alt+клик — следующий объект под курсором;
        Shift — добавить/убрать; в пустом месте — рамка."""
        x, y = sp.x(), sp.y()
        shift = bool(mods & Qt.ShiftModifier)
        hn = self._handle_at(sp)
        if hn is not None:
            if hn == "c":                                          # центр: взяться за него и переносить (с привязкой к чужим маркерам)
                self._start_move(sp, grab=self._handle_pts()["c"])
            else:
                self._start_scale(hn, sp)
            return
        gi = self._guide_at(x, y, 5.0 / max(self._scale, 1e-9))
        if gi >= 0:                                                  # клик по вспомогательной линии: выбрать, потянуть — переместить
            self.guide_sel, self._gdrag = gi, gi
            if self.sel:
                self.set_sel(set())
            self.viewport().update()
            return
        if self.guide_sel >= 0:
            self.guide_sel = -1
            self.viewport().update()
        stack = self._hit_stack(x, y)
        if not stack:
            self._box = (sp, sp)
            return
        hit = stack[0]
        if mods & Qt.AltModifier and len(self.sel) >= 1:
            ids = [e.id for e in stack]
            cur = next((i for i, e in enumerate(stack) if e.id in self.sel), -1)
            hit = stack[(cur + 1) % len(stack)] if cur >= 0 else stack[0]
            self.set_sel({hit.id})
            return
        gid = self.sk.group_ids({hit.id})
        if shift:
            if gid <= self.sel:
                self.set_sel(self.sel - gid)
            else:
                self.set_sel({hit.id}, add=True)
            return
        if not (gid <= self.sel):
            self.set_sel({hit.id})
        self._start_move(sp)

    @staticmethod
    def _box9(b):
        """9 точек габаритной рамки: углы, середины сторон, центр."""
        x0, y0, x1, y1 = b
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return [(x0, y0), (cx, y0), (x1, y0), (x0, cy), (cx, cy), (x1, cy), (x0, y1), (cx, y1), (x1, y1)]

    def _start_move(self, sp, grab=None):
        """Подготовка переноса: исходные копии выбранных + неподвижные точки привязки (узлы и 9 точек рамки каждого объекта)."""
        orig = {e.id: copy.deepcopy(e) for e in self.sk.entities if e.id in self.sel}
        static, kinds = [], []

        def add(pts, kind):
            pts = list(pts)
            static.extend(pts)
            kinds.extend([kind] * len(pts))
        others = []
        for e in self._visible_ents():
            if e.id not in self.sel:
                add(e.snap_points(), "node")
                add(self._box9(e.bbox()), "node")
                add(_seg_mids(e), "mid")                                  # середины линий
                others.append(e)
        add(self._guide_nodes(), "guide")
        if len(others) <= 30:                                             # пересечения чужих объектов между собой
            outs = [e.outline(0.2) for e in others]
            for i in range(len(outs)):
                for j in range(i + 1, len(outs)):
                    if len(outs[i]) > 1 and len(outs[j]) > 1:
                        add([tuple(q) for q in _intersections(outs[i], outs[j])], "cross")
        p0 = grab if grab is not None else (sp.x(), sp.y())
        self._mv = {"p0": p0, "orig": orig, "moved": False, "static": static, "kinds": kinds, "px0": self.mapFromScene(sp), "p00": (sp.x(), sp.y())}

    # ---- маркеры габаритной рамки (как в CorelDRAW): 8 точек растягивания + центр
    _OPP = {"tl": "br", "tc": "bc", "tr": "bl", "ml": "mr", "mr": "ml", "bl": "tr", "bc": "tc", "br": "tl"}
    _HCUR = {"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
             "tc": Qt.SizeVerCursor, "bc": Qt.SizeVerCursor, "ml": Qt.SizeHorCursor, "mr": Qt.SizeHorCursor, "c": Qt.SizeAllCursor}

    def _sel_box(self):
        bs = [e.bbox() for e in self.sk.entities if e.id in self.sel]
        if not bs:
            return None
        return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)

    def _handle_pts(self):
        from ..sketch.props import ANCHORS, anchor_point
        b = self._sel_box()
        if b is None:
            return {}
        return {a: anchor_point(b, a) for a in ANCHORS}

    def _handle_at(self, sp):
        if self.tool != "select" or self.mode3d or not self.sel:
            return None
        tol = 7.0 / max(self._scale, 1e-9)
        best, bd = None, tol
        for a, (hx, hy) in self._handle_pts().items():
            d = math.hypot(hx - sp.x(), hy - sp.y())
            if a == "c":
                d *= 1.3                                           # центр — чуть менее «липкий», чтобы не мешал угловым на мелких деталях
            if d < bd:
                best, bd = a, d
        return best

    def _draw_handles(self):
        if self.tool != "select" or self.mode3d or not self.sel:
            return
        for a, (x, y) in self._handle_pts().items():
            if a == "c":
                pen = QPen(QColor(120, 128, 142), 1.4)
                pen.setCosmetic(True)
                for (x0, y0, x1, y1) in ((-4, -4, 4, 4), (-4, 4, 4, -4)):
                    ln = self.sc.addLine(x0, y0, x1, y1, pen)
                    ln.setPos(x, y)
                    ln.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
                    ln.setZValue(60)
                continue
            pen = QPen(QColor(20, 20, 20), 1.2)
            pen.setCosmetic(True)
            it = QGraphicsRectItem(-4, -4, 8, 8)
            it.setPen(pen)
            it.setBrush(QBrush(QColor(255, 255, 255)))
            it.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            it.setPos(x, y)
            it.setZValue(60)
            self.sc.addItem(it)

    def _start_scale(self, name, sp):
        pts = self._handle_pts()
        b = self._sel_box()
        orig = {e.id: copy.deepcopy(e) for e in self.sk.entities if e.id in self.sel}
        self._sc = {"name": name, "orig": orig, "box": b, "h": pts[name], "a": pts[self._OPP[name]], "c": pts["c"],
                    "moved": False, "px0": self.mapFromScene(sp)}

    def _sc_update(self, sp, mods):
        sc = self._sc
        if not sc["moved"]:
            d = self.mapFromScene(sp) - sc["px0"]
            if abs(d.x()) + abs(d.y()) < 4:
                return
            sc["moved"] = True
            self.sk.snapshot()
        pt = self._snap(sp, False, False)
        name = sc["name"]
        ax, ay = sc["c"] if mods & Qt.ShiftModifier else sc["a"]         # Shift — масштаб от центра
        hx, hy = sc["h"]
        sx = (pt[0] - ax) / (hx - ax) if abs(hx - ax) > 1e-9 and name not in ("tc", "bc") else 1.0
        sy = (pt[1] - ay) / (hy - ay) if abs(hy - ay) > 1e-9 and name not in ("ml", "mr") else 1.0
        if name in ("tl", "tr", "bl", "br") and not (mods & Qt.AltModifier):   # угол — пропорционально, Alt — свободно
            s = sx if abs(sx - 1) >= abs(sy - 1) else sy
            sx = sy = s
        sx, sy = max(sx, 0.001), max(sy, 0.001)
        for i, e in enumerate(self.sk.entities):
            o = sc["orig"].get(e.id)
            if o is not None:
                self.sk.entities[i] = copy.deepcopy(o)
        self.sk.resize(set(sc["orig"]), sx, sy, ax, ay, snap=False)
        self.rebuild()
        b = self._sel_box()
        self.status.emit(f"Растягивание: {sx * 100:.1f}% × {sy * 100:.1f}%   Ш {b[2] - b[0]:.2f}  В {b[3] - b[1]:.2f}   (угол — пропорционально, Alt — свободно, Shift — от центра)")

    def _mv_update(self, sp, mods):
        mv = self._mv
        if not mv["moved"]:
            d = self.mapFromScene(sp) - mv["px0"]
            if abs(d.x()) + abs(d.y()) < 4:
                return
            mv["moved"] = True
            self.sk.snapshot()
        dx, dy = sp.x() - mv["p00"][0], sp.y() - mv["p00"][1]
        if mods & Qt.ShiftModifier:                              # по оси
            if abs(dx) >= abs(dy):
                dy = 0.0
            else:
                dx = 0.0
        tol = self.SNAP_PX / max(self._scale, 1e-9)
        moving = []
        for e in mv["orig"].values():
            moving += e.snap_points()
            moving += self._box9(e.bbox())
            moving += _seg_mids(e)
        bs = [e.bbox() for e in mv["orig"].values()]
        if len(bs) > 1:                                                   # общая рамка выделения: её углы/середины/центр тоже липнут
            moving += self._box9((min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)))
        if mv.get("p00") != mv["p0"]:                                     # взялись за центр: он и есть ведущая точка
            moving = [mv["p0"]]
        best, bd, hit = None, tol, None
        kinds = mv.get("kinds") or []
        for mx, my in moving:
            for k, (sx, sy) in enumerate(mv["static"]):
                ddx, ddy = sx - (mx + dx), sy - (my + dy)
                d = math.hypot(ddx, ddy)
                if d < bd:
                    best, bd, hit = (ddx, ddy), d, (sx, sy, kinds[k] if k < len(kinds) else "node")
        if hit is not None:
            self._set_snap(*hit)
        else:
            self._set_snap(0, 0, None)
        if best is not None:
            dx, dy = dx + best[0], dy + best[1]
        elif self.grid > 0:
            dx, dy = round(dx / self.grid) * self.grid, round(dy / self.grid) * self.grid
        m = mat_translate(dx, dy)
        for i, e in enumerate(self.sk.entities):
            o = mv["orig"].get(e.id)
            if o is not None:
                ne = o.transformed(m)
                ne.id = e.id
                self.sk.entities[i] = ne
        self.rebuild()
        self.status.emit(f"Сдвиг на ΔX {dx:.2f}  ΔY {dy:.2f}" + ("  (привязка к точке)" if best is not None else ""))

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
        if self._sc is not None:
            self._sc_update(sp, ev.modifiers())
            return
        if self._mv is not None:
            self._mv_update(sp, ev.modifiers())
            return
        if self._gdrag is not None and 0 <= self._gdrag < len(self.guides):
            pt = self._snap(sp, False, bool(ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)))
            g = self.guides[self._gdrag]
            if g[0] == "h":
                self.guides[self._gdrag] = ("h", pt[1])
            elif g[0] == "v":
                self.guides[self._gdrag] = ("v", pt[0])
            else:                                                    # наклонная: параллельный перенос так, чтобы линия прошла через курсор
                (p, u) = self._gline(g)
                nx, ny = -u[1], u[0]
                k = (pt[0] - p[0]) * nx + (pt[1] - p[1]) * ny
                self.guides[self._gdrag] = ("l", (g[1][0] + nx * k, g[1][1] + ny * k), (g[2][0] + nx * k, g[2][1] + ny * k))
            self.viewport().update()
            return
        if self.tool == "select" and self._box is None:
            hn = self._handle_at(sp)
            if hn != self._hcur:                                   # курсор-стрелки над маркерами рамки: по диагонали, горизонтали, вертикали
                self._hcur = hn
                self.viewport().setCursor(self._HCUR[hn] if hn else tool_cursor("select"))
        mods = ev.modifiers()
        pt = self._snap(sp, bool(mods & Qt.ShiftModifier), bool(mods & (Qt.ControlModifier | Qt.ShiftModifier)))
        if self.tool == "select" and not (mods & (Qt.ControlModifier | Qt.ShiftModifier)) and self._drag is None:
            self._set_snap(0, 0, None)                              # в «Выборе» без Ctrl/Shift значок не нужен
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
        self.status.emit(f"X {pt[0]:.2f}   Y {pt[1]:.2f}" + (f"   ·   ΔX {pt[0] - self.pts[0][0]:.2f}  ΔY {pt[1] - self.pts[0][1]:.2f}" if self.tool == "measure" and self.pts else "") + (f"   ·   привязка: {self.snap_note}" if self.snap_note and ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier) else "") + (
            f"   ·   длина {math.hypot(pt[0] - self.pts[-1][0], pt[1] - self.pts[-1][1]):.2f}" if self.pts else ""))

    def mouseReleaseEvent(self, ev):
        self._set_snap(0, 0, None)
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.ArrowCursor)
            return
        if ev.button() == Qt.LeftButton and self._sc is not None:
            self._sc = None
            self.rebuild()
            return
        if ev.button() == Qt.LeftButton and self._gdrag is not None:
            self._gdrag = None
            return
        if ev.button() == Qt.LeftButton and self._mv is not None:
            mv, self._mv = self._mv, None
            if mv["moved"]:
                self.rebuild()
            return
        if ev.button() == Qt.RightButton and self._rot is not None:
            moved = self._rot[3]
            self._rot = None
            if not moved:                       # короткий правый клик: закончить/отменить команду
                if self.tool == "select":
                    self._context_menu(ev)
                elif self.tool == "node":
                    self.ne.context_menu(ev.globalPosition().toPoint(), self.mapToScene(ev.position().toPoint()))
                elif self.tool == "poly" and len(self.pts) >= 2:
                    self.finish_poly(False)
                elif self.tool == "pickline" or self.tool.startswith("bool_") or self.tool == "boundary":
                    self._leave_pick()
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
                for e in self._visible_ents():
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

    # ------------------------------------------------------------------ буфер, порядок, контекстное меню
    def copy_sel(self) -> int:
        self.clip = [copy.deepcopy(e) for e in self.sk.entities if e.id in self.sel]
        if self.clip:
            self.status.emit(f"Скопировано объектов: {len(self.clip)}. Ctrl+V — вставить.")
        return len(self.clip)

    def paste(self):
        if not self.clip:
            self.status.emit("Буфер пуст: выберите объекты и нажмите Ctrl+C.")
            return
        self.sk.snapshot()
        ids = set()
        for e in self.clip:
            ne = copy.deepcopy(e)
            ne.group = 0
            ids.add(self.sk.add(ne, snap=False).id)
        self.set_sel(ids)
        self.status.emit(f"Вставлено объектов: {len(ids)} (на то же место — сдвиньте стрелками или мышью).")

    def duplicate(self):
        if self.copy_sel():
            self.paste()

    def delete_sel(self):
        if self.sel:
            self.sk.delete(self.sel)
            self.sel, self.order = set(), []
            self.ne.reset()
            self.rebuild()

    def to_front_back(self, mode: str):
        n = self.sk.reorder(self.sel, mode)
        if n:
            self.rebuild()
            self.status.emit({"front": "На передний план слоя.", "back": "На задний план слоя.",
                              "forward": "На уровень вперёд.", "backward": "На уровень назад."}[mode])

    def to_curve_sel(self):
        n = 0
        self.sk.snapshot()
        for e in self.sk.entities:
            if e.id in self.sel and e.to_path():
                n += 1
        self.rebuild()
        self.status.emit(f"Преобразовано в кривые: {n}." if n else "Уже кривые.")

    def _context_menu(self, ev):
        sp = self.mapToScene(ev.position().toPoint())
        gi = self._guide_at(sp.x(), sp.y(), 6.0 / max(self._scale, 1e-9))
        if gi >= 0:
            self.guide_sel = gi
            self.viewport().update()
            gm = QMenu(self)
            gm.addAction("Удалить вспомогательную линию").triggered.connect(lambda: self._del_guide(gi))
            gm.addAction("Удалить все вспомогательные линии").triggered.connect(self._clear_guides)
            gm.exec(ev.globalPosition().toPoint())
            return
        stack = self._hit_stack(sp.x(), sp.y())
        if stack and not (self.sk.group_ids({stack[0].id}) <= self.sel):
            self.set_sel({stack[0].id})
        m = QMenu(self)
        has = bool(self.sel)
        if stack:
            d, a, b = self._nearest_seg([stack[0]], sp.x(), sp.y())
            if a is not None:
                def _mk(a=a, b=b):
                    if abs(a[1] - b[1]) < 1e-6:
                        self.add_guide(("h", a[1]))
                    elif abs(a[0] - b[0]) < 1e-6:
                        self.add_guide(("v", a[0]))
                    else:
                        self.add_guide(("l", a, b))
                m.addAction("Вспомогательная линия по этому отрезку").triggered.connect(_mk)
                m.addSeparator()
        if self.guides:
            m.addAction("Удалить все вспомогательные линии").triggered.connect(self._clear_guides)
            m.addSeparator()
        if has:
            sub = m.addMenu("Порядок")
            for text, mode, key in (("На передний план слоя", "front", "Shift+PgUp"), ("На задний план слоя", "back", "Shift+PgDown"),
                                    ("На уровень вперёд", "forward", "Ctrl+PgUp"), ("На уровень назад", "backward", "Ctrl+PgDown")):
                sub.addAction(f"{text}\t{key}").triggered.connect(lambda _=False, md=mode: self.to_front_back(md))
            m.addSeparator()
            m.addAction("Копировать\tCtrl+C").triggered.connect(self.copy_sel)
        if self.clip:
            m.addAction("Вставить\tCtrl+V").triggered.connect(self.paste)
        if has:
            m.addAction("Дублировать\tCtrl+D").triggered.connect(self.duplicate)
            m.addAction("Удалить\tDelete").triggered.connect(self.delete_sel)
            m.addSeparator()
            m.addAction("Замкнуть выбранные векторы").triggered.connect(self.close_requested.emit)
            m.addAction("Преобразовать в кривую\tCtrl+Q").triggered.connect(self.to_curve_sel)
            m.addSeparator()
            m.addAction("Объединить").triggered.connect(self.combine_requested.emit)
            m.addAction("Слияние (только внешний контур)").triggered.connect(self.weld_requested.emit)
            m.addAction("Разъединить").triggered.connect(self.ungroup_requested.emit)
        if m.actions():
            m.addSeparator()
        if has:
            m.addAction("Экспорт выбранного…\tCtrl+E").triggered.connect(self.export_requested.emit)
        m.addAction("Импорт…\tCtrl+I").triggered.connect(self.import_requested.emit)
        m.exec(ev.globalPosition().toPoint())

    def keyPressEvent(self, ev):
        k = ev.key()
        mods = ev.modifiers()
        if mods & Qt.ControlModifier and self.tool != "node":
            if k == Qt.Key_C:
                self.copy_sel()
                return
            if k == Qt.Key_V:
                self.paste()
                return
            if k == Qt.Key_D:
                self.duplicate()
                return
            if k == Qt.Key_Q:
                self.to_curve_sel()
                return
            if k == Qt.Key_A:
                self.set_sel({e.id for e in self._visible_ents()})
                return
            if k in (Qt.Key_PageUp, Qt.Key_PageDown) and self.sel:
                self.to_front_back("forward" if k == Qt.Key_PageUp else "backward")
                return
        if mods & Qt.ShiftModifier and k in (Qt.Key_PageUp, Qt.Key_PageDown) and self.sel:
            self.to_front_back("front" if k == Qt.Key_PageUp else "back")
            return
        if self.tool == "node" and self.ne.key(ev):
            return
        if k == Qt.Key_Escape:
            if self.tool == "pickline" or self.tool.startswith("bool_") or self.tool == "boundary":
                self._leave_pick()
                return
            self.guide_sel = -1
            self.cancel()
            self.rebuild()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            if self.tool == "poly":
                self.finish_poly(False)
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.sel:
            m = ev.modifiers()
            f = 10.0 if m & Qt.ShiftModifier else (0.1 if m & Qt.ControlModifier else 1.0)
            self.nudge.emit({Qt.Key_Left: -1, Qt.Key_Right: 1}.get(k, 0), {Qt.Key_Up: 1, Qt.Key_Down: -1}.get(k, 0), f)
        elif k == Qt.Key_Delete and not self.sel and 0 <= self.guide_sel < len(self.guides):
            del self.guides[self.guide_sel]
            self.guide_sel = -1
            self.viewport().update()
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
        if t in ("line", "poly", "measure"):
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
            pen = QPen(QColor(40, 48, 64, 220) if is_light() else QColor(255, 255, 255, 190), 0, Qt.DashLine)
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


class ToolOpDialog(QDialog):
    """Обработка фрезой из библиотеки: паз/выборка, фаска (V-фреза), радиус кромки (галтельная), отверстие.
    Выбранным векторам назначается слой OP_… — он доходит до раскроя и ЧПУ; сам вектор остаётся, его можно скрыть."""

    KINDS = (("pocket", "Паз / выборка"), ("chamfer", "Фаска (V-фреза)"), ("fillet", "Радиус кромки (галтельная)"), ("drill", "Отверстие / сверление"))

    def __init__(self, parent=None):
        super().__init__(parent)
        from ..cam.tools import load_tools
        self.setWindowTitle("Обработка фрезой")
        self.tools = load_tools()
        lay = QFormLayout(self)
        self.cb_tool = QComboBox()
        for t in self.tools:
            self.cb_tool.addItem(f"{t.name}  Ø{t.diameter:g}", t)
        self.cb_kind = QComboBox()
        for k, v in self.KINDS:
            self.cb_kind.addItem(v, k)
        self.sp_size = self._spin(3.0, "мм")
        self.sp_depth = self._spin(8.0, "мм")
        self.sp_allow = self._spin(0.0, "мм")
        self.lb_info = QLabel()
        self.lb_info.setWordWrap(True)
        lay.addRow("Фреза", self.cb_tool)
        lay.addRow("Что делаем", self.cb_kind)
        self.row_size = ("Размер фаски по поверхности", self.sp_size)
        lay.addRow(*self.row_size)
        lay.addRow("Глубина", self.sp_depth)
        lay.addRow("Припуск (+ оставить)", self.sp_allow)
        lay.addRow(self.lb_info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)
        self.lay = lay
        self.cb_tool.currentIndexChanged.connect(self._auto_kind)
        self.cb_kind.currentIndexChanged.connect(self._upd)
        self.sp_size.valueChanged.connect(self._upd)
        self._auto_kind()
        if not self.tools:
            self.lb_info.setText("В библиотеке нет фрез: добавьте их в «Производство → Траектории».")

    @staticmethod
    def _spin(v, suf):
        s = QDoubleSpinBox()
        s.setRange(0, 500)
        s.setDecimals(2)
        s.setSingleStep(0.5)
        s.setSuffix(" " + suf)
        s.setValue(v)
        return s

    def tool(self):
        return self.cb_tool.currentData()

    def kind(self) -> str:
        return self.cb_kind.currentData()

    def _auto_kind(self, *_):
        t = self.tool()
        k = {"v_bit": "chamfer", "roundover": "fillet"}.get(getattr(t, "kind", ""), "pocket")
        self.cb_kind.setCurrentIndex(next(i for i, (kk, _n) in enumerate(self.KINDS) if kk == k))
        self._upd()

    def depth(self) -> float:
        """Глубина реза: фаска — из размера по поверхности и угла фрезы; радиус — радиус фрезы; остальное — введённая."""
        t, k = self.tool(), self.kind()
        if t is None:
            return self.sp_depth.value()
        if k == "chamfer":
            import math
            tn = math.tan(math.radians(min(max(t.angle, 1.0), 179.0)) / 2.0)
            return max(0.1, (self.sp_size.value() - t.tip_w / 2.0) / tn)
        if k == "fillet":
            return max(0.1, t.arc_r)
        return self.sp_depth.value()

    def _upd(self, *_):
        k, t = self.kind(), self.tool()
        self.sp_size.setEnabled(k == "chamfer")
        self.sp_depth.setEnabled(k in ("pocket", "drill"))
        self.sp_allow.setEnabled(k == "pocket")
        msg = ""
        if t is not None:
            if k == "chamfer":
                msg = f"Глубина реза: {self.depth():.2f} мм (угол фрезы {t.angle:g}°)."
                if t.kind != "v_bit":
                    msg += " ⚠ Для фаски нужна V-образная фреза."
            elif k == "fillet":
                msg = f"Глубина реза = радиус фрезы: {self.depth():.2f} мм."
                if t.kind not in ("roundover", "ball", "custom"):
                    msg += " ⚠ Для радиуса нужна галтельная или шаровая фреза."
            elif k == "pocket" and t.is_profile:
                msg = "⚠ Выборка профильной фрезой — убедитесь, что это нужно."
        self.lb_info.setText(msg)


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
            self.rx = QRadioButton("Влево-вправо: вертикальная ось через якорь")
            self.ry = QRadioButton("Вверх-вниз: горизонтальная ось через якорь")
            self.rl = QRadioButton("От линии: после «OK» кликнуть линию на холсте")
            lay.addWidget(QLabel("<i>Якорь — выбранная точка габаритной рамки на панели «Свойства» (не нулевая точка чертежа).</i>"))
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
            return {"axis": "lr" if self.rx.isChecked() else "ud" if self.ry.isChecked() else "line", "copy": self.copy.isChecked()}
        return {"scale": self.pct.value() / 100.0}


class SketchTab(QWidget):
    def __init__(self, to_layout=None, materials=None, parent=None, material_of=None):
        super().__init__(parent)
        self.compact = False                # встроенный в другое окно (редактор фрезы): без лишних панелей, раскладку панелей не запоминаем
        self.to_layout = to_layout          # callable(RawDrawing, имя) -> None
        self.materials = materials or (lambda: [])      # callable() -> [(название, толщина)]
        self.sk = Sketch()
        self.view = SketchView(self.sk)
        self.view.mat_lookup = material_of
        self._sync = False
        self._cur_t = 16.0
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        # ---------------- верхняя панель
        top = QHBoxLayout()
        def ibtn(name, fn, tip, checkable=False, size=26):
            b = QToolButton()
            bind(b.setIcon, name, size)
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
                              ("join", self._join, "Склеить концы во всём эскизе: цепочки отрезков с совпадающими концами → замкнутый контур.\nДля выбранных объектов — «Замкнуть выбранные векторы» слева."),
                              ("check", self._check, "Проверить эскиз: разомкнутые контуры, дубли, нулевые элементы"),
                              ("fit", self._fit, "Показать всё"), ("grid", self._grid_dialog, "Сетка: размер поля, шаг, длина осей"),
                              ("open", self._open, "Открыть чертёж DXF в эскиз…"), ("save", self._save, "Сохранить эскиз в DXF…"),
                              ("export", self._export, "Экспорт выбранных объектов в DXF или SVG… [Ctrl+E]"),
                              ("import", self._import, "Импорт DXF или SVG: добавить к эскизу… [Ctrl+I]"),
                              ("image", self._image_menu, "Картинка-подложка: загрузить растр (png/jpg), положить на холст в мм,\nобвести контур или нарисовать по ней; можно обрезать по контуру или рамке.")):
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
        left.addWidget(QLabel("<b>Выделение</b>"))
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
        meas = QHBoxLayout()
        grid = QGridLayout()
        eg = QGridLayout()                      # инструменты правки: сдвиг и копия
        n = 0
        ne_ = 0
        for key, name, sc, hint in TOOLS:
            if key in ("select", "node"):
                continue
            b = QToolButton()
            bind(b.setIcon, key, 28)
            b.setIconSize(QSize(28, 28))
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setToolTip(f"<b>{name}</b> [{sc}]<br>{hint}")
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumSize(58, 44)
            b.clicked.connect(lambda _=False, k=key: self._tool(k))
            if key == "measure":
                meas.addWidget(b)
                meas.addStretch(1)
                self.tool_btns[key] = b
                continue
            if key in ("move", "copy"):
                eg.addWidget(b, ne_ // 2, ne_ % 2)
                ne_ += 1
            else:
                grid.addWidget(b, n // 2, n % 2)
                n += 1
            self.tool_btns[key] = b
        self.tool_btns["select"].setChecked(True)
        og = QGridLayout()
        for n, (name, fn, tip) in enumerate((
                ("bend", self._bend, "<b>Гнутая деталь…</b><br>Радиус, угол и остаток → плоская заготовка с канавками под изгиб; можно добавить вторую (наружную) деталь для двойного слоя"),
                ("facade", self._facade, "<b>Фасады…</b><br>Рецепт фасада для любого размера: рамка и филёнка, рамка под стекло, жалюзи, полоски; профиль кромки фрезой из библиотеки. Пресеты можно сохранять"),
                ("relief", self._relief, "<b>Гравировка рельефа…</b><br>Выбранной области задать рельеф: модель STL (вид сверху) или профиль сечения вдоль контура. Фреза идёт как по выборке, но с учётом высот"),
                ("toolop", self._tool_op, "<b>Обработка фрезой…</b><br>Выбранным векторам назначить фрезу из библиотеки: паз/выборка, фаска V-фрезой, радиус кромки, отверстие. Передаётся на раскрой и ЧПУ; в авто-режиме траектория строится этой фрезой"),
                ("boundary", lambda: self.view.start_boundary(), "<b>Создать контур</b><br>Кликните внутрь области, образованной пересечением замкнутых контуров — получится новый контур этой области (как в CorelDRAW). Исходные объекты остаются"),
                ("close", self._close_sel, "<b>Замкнуть выбранные векторы</b><br>Несколько линий с близкими концами склеиваются в один контур, одиночная разомкнутая кривая замыкается прямым сегментом"),
                ("combine", self._combine, "<b>Объединить</b><br>Собрать выбранное в один объект (выбирается и двигается целиком)"),
                ("weld", self._weld, "<b>Слияние</b><br>Выбранные фигуры сливаются по пересечению в одну: остаётся только внешний контур, все внутренние (дыры, вложенные фигуры) удаляются. Не путать с «Объединить» (собрать в один объект с дырами)"),
                ("ungroup", self._ungroup, "<b>Разъединить</b><br>Разбить объединённый объект"),
                ("union", lambda: self._bool("union"), "<b>Объединение</b><br>Кликните первый объект, затем второй: второй станет суммой обоих (первый остаётся)"),
                ("diff", lambda: self._bool("diff"), "<b>Вырез</b><br>Кликните первый объект, затем второй: первый вырежет свой контур из второго (первый остаётся)"),
                ("inter", lambda: self._bool("inter"), "<b>Общая часть</b><br>Кликните первый объект, затем второй: второй станет общей частью обоих (первый остаётся)"),
                ("move", self._xform_move, "<b>Сдвиг на размер…</b><br>Сдвинуть или размножить выбранное на заданную длину"),
                ("rotate", self._xform_rotate, "<b>Поворот…</b><br>Повернуть на заданный угол вокруг точки"),
                ("mirror", self._xform_mirror, "<b>Отражение…</b><br>Зеркало по оси X, оси Y или по выбранной линии"),
                ("size", self._xform_size, "<b>Размер…</b><br>Изменить размер выбранного (пропорционально)"))):
            b = QToolButton()
            bind(b.setIcon, name, 28)
            b.setIconSize(QSize(28, 28))
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumSize(58, 44)
            b.clicked.connect(lambda _=False, f=fn: f())
            og.addWidget(b, n // 2, n % 2)
        left.addLayout(meas)
        left.addSpacing(6)
        left.addWidget(QLabel("<b>Редактирование</b>"))
        left.addLayout(eg)
        left.addLayout(og)
        left.addSpacing(6)
        left.addWidget(QLabel("<b>Рисование</b>"))
        left.addLayout(grid)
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
        sp = self.node_bar.sizePolicy()
        sp.setRetainSizeWhenHidden(True)                  # панель узлов не сдвигает холст при включении/выключении
        self.node_bar.setSizePolicy(sp)
        self.ruler_h = Ruler(self.view, True)
        self.ruler_v = Ruler(self.view, False)
        self.corner = QLabel("мм")
        self.corner.setAlignment(Qt.AlignCenter)
        self.corner.setFixedSize(Ruler.SIZE, Ruler.SIZE)
        self._corner_style()
        on_theme(self._corner_style)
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
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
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
        self.lb_status = QLabel("Пустой эскиз. Колесо — масштаб, СКМ — сдвиг вида. Начало координат — в центре поля.")
        bot = QWidget()
        bl = QVBoxLayout(bot)
        bl.setContentsMargins(4, 2, 4, 2)
        bl.addLayout(low)
        stat = QHBoxLayout()
        stat.addWidget(self.lb_status, 1)
        b_con = QPushButton("В конструктор")
        b_con.setObjectName("SendBlue")
        b_con.setToolTip("Отправить деталь в Конструктор (раздел в разработке)")
        b_con.setFocusPolicy(Qt.NoFocus)
        b_con.setMinimumHeight(34)
        iconize(b_con, "to_constructor_white", 20)
        b_con.clicked.connect(self._send_constructor)
        b_lay = QPushButton("В раскрой")
        b_lay.setObjectName("SendGreen")
        b_lay.setToolTip("Добавить эскиз как деталь в список раскладки")
        b_lay.setFocusPolicy(Qt.NoFocus)
        b_lay.setMinimumHeight(34)
        iconize(b_lay, "layout_dark", 20)
        b_lay.clicked.connect(self._send)
        stat.addWidget(b_con)
        stat.addWidget(b_lay)
        bl.addLayout(stat)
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
        from PySide6.QtWidgets import QScrollArea
        tsc = QScrollArea()                                  # на низких окнах (редактор фрезы) панель инструментов прокручивается
        tsc.setWidgetResizable(True)
        tsc.setFrameShape(QFrame.NoFrame)
        tsc.setWidget(lw)
        tsc.setMinimumWidth(lw.sizeHint().width() + 22)
        tsc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.dk_tools = dock("Инструменты", "dk_tools", tsc, Qt.LeftDockWidgetArea)
        self.dk_side = dock("Слои и объекты", "dk_side", sw, Qt.RightDockWidgetArea)
        self.dk_bot = dock("Ввод и статус", "dk_bot", bot, Qt.BottomDockWidgetArea)
        self.corners = CornersPanel(self)
        self.aligner = AlignPanel(self)
        self.dk_corners = dock("Углы", "dk_corners", self.corners, Qt.RightDockWidgetArea)
        self.dk_align = dock("Выровнять и распределить", "dk_align", self.aligner, Qt.RightDockWidgetArea)
        self.mw.tabifyDockWidget(self.dk_side, self.dk_corners)
        self.mw.tabifyDockWidget(self.dk_corners, self.dk_align)
        self.dk_side.raise_()
        self._dock_default = self.mw.saveState()
        self._fill_materials()
        self.cb_mat.activated.connect(self._material_changed)
        self.view.changed.connect(self._refresh_ui)
        self.view.nudge.connect(self._nudge)
        self.view.close_requested.connect(self._close_sel)
        self.view.combine_requested.connect(self._combine)
        self.view.weld_requested.connect(self._weld)
        self.view.ungroup_requested.connect(self._ungroup)
        self.view.request_tool.connect(self._tool)
        self.view.export_requested.connect(self._export)
        self.view.import_requested.connect(self._import)
        for seq, fn in (("Ctrl+E", self._export), ("Ctrl+I", self._import)):
            QShortcut(QKeySequence(seq), self, activated=fn)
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

    def _corner_style(self):
        c = canvas_colors()
        self.corner.setStyleSheet(f"font-size:9px;color:{c['corner_tx']};background:{c['corner_bg']};")

    def _dock_settings(self):
        return QSettings("Verstak", "sketch_panels")

    def set_compact(self):
        """Компактный вид для встраивания: оставляем инструменты, «Свойства» и «Углы»; слои, выравнивание и ввод — прячем."""
        self.compact = True
        for d in (self.dk_side, self.dk_align, self.dk_bot):
            d.hide()
        self.dk_corners.show()
        self.dk_corners.raise_()
        self.mw.setMinimumSize(200, 150)

    def hideEvent(self, ev):
        if self.compact:
            super().hideEvent(ev)
            return
        try:
            self._dock_settings().setValue("state2", self.mw.saveState())
        except Exception:
            pass
        super().hideEvent(ev)

    def restore_docks(self, default: bool = False):
        """Вернуть панели на места (default) или восстановить запомненные."""
        try:
            if default:
                self.mw.restoreState(self._dock_default)
                for d in (self.dk_props, self.dk_tools, self.dk_side, self.dk_bot, self.dk_corners, self.dk_align):
                    d.setFloating(False)
                    d.show()
            else:
                st = self._dock_settings().value("state2")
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

    def _close_sel(self):
        ids = self._sel_ids()
        if not ids:
            self.lb_status.setText("Выберите векторы (клик или рамка; Shift — добавить), потом «Замкнуть».")
            return
        j, c, bad, out = self.sk.close_selected(ids, tol=self._join_tol())
        self.view.sel = set(out) if out else set(ids)
        self.view.order = sorted(self.view.sel)
        self.view.rebuild()
        parts = []
        if j:
            parts.append(f"склеено цепочек: {j}")
        if c:
            parts.append(f"замкнуто кривых: {c}")
        if bad:
            parts.append(f"не удалось замкнуть: {bad} (отрезок из двух точек — добавьте точку)")
        self.lb_status.setText(("Замкнуть выбранные: " + ", ".join(parts) + ".") if parts else "Среди выбранных нет разомкнутых векторов.")

    def _join_tol(self) -> float:
        return 0.5

    def _check(self):
        pr = self.sk.problems()
        QMessageBox.information(self, "Проверка эскиза", "Замечаний нет — эскиз готов к раскрою." if not pr else "\n".join(pr[:25]))

    def _combine(self):
        n = self.sk.combine_objects(self.view.sel)
        self.lb_status.setText(f"Объединено объектов: {n}." if n else "Выберите два и больше объектов.")
        self.view.set_sel(set(self.view.sel))

    def _weld(self):
        ids = self._sel_ids()
        if not ids:
            return
        n, msg, new = self.sk.weld(ids)
        self.lb_status.setText(msg)
        if n:
            self.view.rebuild()
            self.view.set_sel(new)

    def _ungroup(self):
        n = self.sk.ungroup(self.view.sel)
        self.lb_status.setText(f"Разъединено объектов: {n}." if n else "В выбранном нет объединённых объектов.")
        self.view.rebuild()

    def _bool(self, op: str):
        """Операция «объект с объектом»: клик по первому (он остаётся инструментом), затем по второму (он заменяется результатом)."""
        groups = []                                                     # уже выбранные объекты — по порядку выбора
        for i in self.view.order:
            if i in self.view.sel:
                g = self.sk.group_ids({i})
                if not any(g & x for x in groups):
                    groups.append(g)
        if len(groups) >= 2:                                            # последний выбранный — тот, что меняется; остальные — инструменты
            target, done = groups[-1], 0
            msg = ""
            for tool in groups[:-1]:
                n, msg, new = self.sk.boolean_pair(op, tool, target)
                if not n:
                    break
                target, done = new, done + 1
            self.view.rebuild()
            self.view.set_sel(target)
            self.lb_status.setText(f"Применено инструментов: {done} из {len(groups) - 1} (последний выбранный объект изменён). {msg}")
            return
        self.view.start_bool(op)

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
        box = self._sel_box(ids)
        d = XformDialog("mirror", box, self)
        if d.exec() != QDialog.Accepted:
            return
        v = d.values()
        if v["axis"] in ("lr", "ud"):                       # ось через якорь выделения, а не через ноль координат
            ax, ay = anchor_point(box, self.props.anchor)
            p0, p1 = ((ax, ay), (ax, ay + 1.0)) if v["axis"] == "lr" else ((ax, ay), (ax + 1.0, ay))
            out = self.sk.mirror(ids, p0, p1, copy_=v["copy"])
            self._after_xform(f"Отражено объектов: {len(out) or len(ids)} (ось через якорь {ax:.1f}; {ay:.1f}).")
            return

        def _do(p0, p1, ids=set(ids), cp=v["copy"]):
            out = self.sk.mirror(ids, p0, p1, copy_=cp)
            self._after_xform(f"Отражено объектов: {len(out) or len(ids)} относительно линии.")
        self.view.axis_cb = _do
        self.view.pick_exclude = set(ids)
        self.view.set_tool("pickline")
        self.lb_status.setText("Кликните линию, кромку контура или вспомогательную линию — относительно неё отразится выбранное. Esc — отмена.")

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

    def _export(self):
        """Ctrl+E: выбранные объекты (или весь эскиз, если ничего не выбрано) → DXF или SVG по расширению."""
        sel = [e for e in self.sk.entities if e.id in self.view.sel]
        if not sel:
            if not self.sk.entities:
                QMessageBox.information(self, "Экспорт", "Эскиз пуст.")
                return
            if QMessageBox.question(self, "Экспорт", "Ничего не выделено. Экспортировать весь эскиз?") != QMessageBox.Yes:
                return
            sel = list(self.sk.entities)
        base = (self.sk.name or "эскиз") + ("_выбранное" if len(sel) != len(self.sk.entities) else "")
        p, flt = QFileDialog.getSaveFileName(self, "Экспорт объектов", base + ".dxf", "DXF (*.dxf);;SVG (*.svg)")
        if not p:
            return
        if not os.path.splitext(p)[1]:
            p += ".svg" if "svg" in flt.lower() else ".dxf"
        sub = Sketch(self.sk.name or "эскиз")
        sub.layers.clear()
        for e in sel:
            ne = copy.deepcopy(e)
            ne.group = 0
            if ne.layer in self.sk.layers:
                sub.layers[ne.layer] = copy.deepcopy(self.sk.layers[ne.layer])
            sub.add(ne, snap=False)
        try:
            if p.lower().endswith(".svg"):
                write_svg(sub, p)
            else:
                write_dxf(sub, p)
            self.lb_status.setText(f"Экспортировано объектов: {len(sel)} → {p}")
        except OSError as exc:
            QMessageBox.warning(self, "Не сохранилось", str(exc))

    def _import(self):
        """Ctrl+I: DXF/SVG добавляется к эскизу (позиция как в файле), вставленное выделяется."""
        p, _ = QFileDialog.getOpenFileName(self, "Импорт в эскиз", "", "Чертежи (*.dxf *.svg);;Все файлы (*)")
        if not p:
            return
        try:
            from ..importer import read_drawing
            raw = read_drawing(p)
            new = Sketch.from_raw(raw, os.path.splitext(os.path.basename(p))[0])
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Не открылось", str(exc))
            return
        if not new.entities:
            QMessageBox.information(self, "Импорт", "В файле нет объектов, которые можно добавить в эскиз.")
            return
        self.sk.snapshot()
        ids = set()
        for e in new.entities:
            e.group = 0
            ids.add(self.sk.add(e, snap=False).id)
        self.view.set_sel(ids)
        self.view.rebuild()
        self.lb_status.setText(f"Импортировано объектов: {len(ids)} из {os.path.basename(p)}")

    def _nudge(self, ux: int, uy: int, f: float):
        """Стрелки: в режиме «Узлы» двигают выбранные узлы на «Шаг», иначе — выбранные объекты."""
        v = self.view
        if v.tool == "node" and v.ne.sel and v.ne.nudge(ux, uy, self.props.step.value() * f):
            return
        self.props.nudge(ux, uy, f)

    def _image_menu(self):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        m.addAction("Добавить картинку…", self._image_add)
        for i, L in enumerate(self.view.images):
            m.addAction(f"Настроить: {os.path.basename(L.path)}…", lambda _=False, k=i: self._image_edit(k))
        m.exec(QCursor.pos())

    def _image_add(self):
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QInputDialog
        from .sketch_image import ImageLayer
        p, _ = QFileDialog.getOpenFileName(self, "Картинка-подложка", "", "Картинки (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff);;Все файлы (*)")
        if not p:
            return
        pm = QPixmap(p)
        if pm.isNull():
            QMessageBox.warning(self, "Картинка", "Не удалось открыть картинку.")
            return
        b = self.sk.bounds()
        w0 = max(b[2] - b[0], 50.0) if b else 200.0
        w, ok = QInputDialog.getDouble(self, "Картинка-подложка", "Ширина картинки на холсте, мм:", round(w0, 1), 1, 100000, 1)
        if not ok:
            return
        c = self.view.mapToScene(self.view.viewport().rect().center())
        L = ImageLayer(p, pm, c.x() - w / 2, c.y() - w * pm.height() / max(1, pm.width()) / 2, w)
        self.view.images.append(L)
        self.view.viewport().update()
        self.lb_status.setText(f"Картинка добавлена: {os.path.basename(p)}. Настройки — кнопка «Картинка» → «Настроить…».")

    def _image_edit(self, k: int):
        from .sketch_image import ImageDialog
        L = self.view.images[k]
        outs = [self.sk.get(i).outline(0.05) for i in self.view.sel if self.sk.get(i) is not None and self.sk.get(i).is_closed()]
        d = ImageDialog(L, [[tuple(q) for q in o] for o in outs], self)
        if d.exec():
            if d.deleted:
                self.view.images.pop(k)
            else:
                d.apply()
            self.view.viewport().update()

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
            for e in reversed(by[name]):                         # сверху списка — верхний объект (как в Corel)
                ch = QTreeWidgetItem([("⛓ " if e.group else "") + ("⊘ " if e.hidden else "") + e.title()])
                if e.hidden:
                    ch.setForeground(0, QBrush(QColor(150, 150, 150)))
                ch.setData(0, Qt.UserRole, e.id)
                ch.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
                top.addChild(ch)
                if e.id in self.view.sel:
                    ch.setSelected(True)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self.tree.blockSignals(False)

    def _info(self):
        sel = [e for e in self.sk.entities if e.id in self.view.sel]
        n = len(sel)
        if n:
            bs = [e.bbox() for e in sel]
            w = max(b[2] for b in bs) - min(b[0] for b in bs)
            h = max(b[3] for b in bs) - min(b[1] for b in bs)
            self.lb_info.setText(f"Выбрано: {n} · габарит {w:.1f} × {h:.1f} мм · слой: {', '.join(sorted({e.layer for e in sel}))}")
        else:
            self.lb_info.setText(f"Рабочий слой: <b>{self.sk.current_layer}</b>. Объектов: {len(self.sk.entities)}.")

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None or it.parent() is None:
            return
        if not it.isSelected():
            self.tree.clearSelection()
            it.setSelected(True)
        ids = {i.data(0, Qt.UserRole) for i in self.tree.selectedItems() if i.parent() is not None}
        ents = [e for e in self.sk.entities if e.id in ids]
        if not ents:
            return
        view = self.view
        m = QMenu(self)
        sub = m.addMenu("Порядок")
        for text, mode in (("На шаг выше", "forward"), ("На шаг ниже", "backward"), ("В самый верх", "front"), ("В самый низ", "back")):
            sub.addAction(text).triggered.connect(lambda _=False, md=mode: self._tree_order(ids, md))
        lay = m.addMenu("Переместить на слой")
        names = list(self.sk.layers)
        for nm in names:
            a = lay.addAction(nm)
            a.setEnabled(any(e.layer != nm for e in ents))
            a.triggered.connect(lambda _=False, n=nm: self._tree_layer(ids, n))
        cur = names.index(ents[0].layer) if ents[0].layer in names else -1
        if cur > 0:
            m.addAction(f"На слой выше ({names[cur - 1]})").triggered.connect(lambda _=False, n=names[cur - 1]: self._tree_layer(ids, n))
        if 0 <= cur < len(names) - 1:
            m.addAction(f"На слой ниже ({names[cur + 1]})").triggered.connect(lambda _=False, n=names[cur + 1]: self._tree_layer(ids, n))
        m.addSeparator()
        if any(e.hidden for e in ents):
            m.addAction("Сделать видимым").triggered.connect(lambda: self._tree_hide(ids, False))
        if any(not e.hidden for e in ents):
            m.addAction("Скрыть").triggered.connect(lambda: self._tree_hide(ids, True))
        m.addSeparator()
        m.addAction("Копировать").triggered.connect(lambda: (view.set_sel(ids), view.copy_sel()))
        m.addAction("Дублировать").triggered.connect(lambda: (view.set_sel(ids), view.duplicate()))
        m.addAction("Удалить").triggered.connect(lambda: (view.set_sel(ids), view.delete_sel()))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _tree_order(self, ids, mode):
        self.sk.reorder(ids, mode)
        self.view.rebuild()

    def _tree_layer(self, ids, layer):
        self.sk.move_to_layer(ids, layer)
        self.view.rebuild()

    def _tree_hide(self, ids, hidden):
        self.sk.set_hidden(ids, hidden)
        if hidden:
            self.view.set_sel(self.view.sel - set(ids))
        self.view.rebuild()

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

    def _tool_op(self):
        """Назначить выбранным замкнутым векторам обработку фрезой из библиотеки."""
        ids = {e.id for e in self.sk.entities if e.id in self.view.sel and e.is_closed()}
        if not ids:
            self.lb_status.setText("Выберите замкнутые векторы (контуры, окружности), которым назначить обработку.")
            return
        d = ToolOpDialog(self)
        if d.exec() != QDialog.Accepted or d.tool() is None:
            return
        t, k = d.tool(), d.kind()
        n = self.sk.apply_op(ids, k, d.depth(), d.sp_allow.value() if k == "pocket" else 0.0, t.name)
        self.view.rebuild()
        self._fill_layers()
        self.lb_status.setText(f"Обработка «{t.name}» назначена: {n} шт. (слой OP_…). Вектор можно скрыть — обработка останется.")

    def _facade(self):
        """Окно «Фасады»: рецепт строит рамку, окно и обработки для детали любого размера."""
        from ..cam.tools import load_tools
        from .facade_dialog import FacadeDialog
        sel = [e for e in self.sk.entities if e.id in self.view.sel and e.is_closed()]
        box = None
        if sel:
            bs = [e.bbox() for e in sel]
            box = (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))
        th = 16.0
        op = parse_layer(self.sk.current_layer)
        if op.kind == "panel" and op.thickness > 0:
            th = op.thickness
        d = FacadeDialog(load_tools(), (box[2] - box[0]) if box else 400.0, (box[3] - box[1]) if box else 700.0, th, box is not None, self)
        if d.exec() != QDialog.Accepted:
            return
        use_sel = box is not None and d.ck_sel.isChecked()
        ents = d.entities(box[0], box[1], outer=False) if use_sel else d.entities(*self._free_spot(d.sp_w.value()))
        self.sk.snapshot()
        ids = set()
        for e in ents:
            ids.add(self.sk.add(e, snap=False).id)
        self.view.rebuild()
        self._fill_layers()
        self.view.set_sel(ids)
        self.lb_status.setText(f"Фасад «{d.recipe().name}»: добавлено объектов {len(ids)}. Слои обработок созданы автоматически.")

    def _free_spot(self, w: float):
        """Свободное место справа от всего нарисованного."""
        if not self.sk.entities:
            return 0.0, 0.0
        bs = [e.bbox() for e in self.sk.entities]
        return max(b[2] for b in bs) + 50.0, min(b[1] for b in bs)

    def _relief(self):
        """Рельеф на выбранную область: карта высот из STL или из профиля сечения; слой OP_RELIEF_…@id."""
        from PySide6.QtWidgets import QApplication
        from ..cam import heightmap as H
        from ..cam.tools import load_tools
        from ..sketch.model import tool_layer_name
        from .relief_dialog import ReliefDialog
        ids = {e.id for e in self.sk.entities if e.id in self.view.sel and e.is_closed()}
        loops = self.sk.region_loops(ids)
        if not loops:
            self.lb_status.setText("Выберите замкнутый контур (область рельефа).")
            return
        d = ReliefDialog(load_tools(), self)
        if d.exec() != QDialog.Accepted or d.tool() is None:
            return
        depth, step = d.sp_d.value(), d.sp_step.value()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if d.cb_src.currentData() == "stl":
                if not d.ed_stl.text().strip():
                    self.lb_status.setText("Не выбран файл STL.")
                    return
                hm = H.from_stl(H.load_stl(d.ed_stl.text().strip()), loops, depth, step, invert=d.ck_inv.isChecked())
            else:
                prof = H.profile_points(d.cb_prof.currentData(), d.sp_w.value(), depth, d.custom_points())
                hm = H.from_profile(loops, prof, step)
            rid = H.new_id()
            hm.save(H.relief_path(rid))
        except Exception as ex:  # noqa: BLE001
            self.lb_status.setText(f"Рельеф не создан: {ex}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        t = d.tool()
        n = self.sk.apply_op(ids, "relief", hm.max_depth, d.sp_allow.value(), f"{t.name}@{rid}")
        self.view.rebuild()
        self._fill_layers()
        self.lb_status.setText(f"Рельеф назначен: глубина до {hm.max_depth:g} мм, фреза «{t.name}», карта {rid}. Траектории — в авто-режиме Производства.")

    def _bend(self):
        """Гнутая деталь: заготовка с поперечными канавками под изгиб заданного радиуса и угла."""
        from ..cam.tools import load_tools
        from .bend_dialog import BendDialog
        th = 16.0
        op = parse_layer(self.sk.current_layer)
        if op.kind == "panel" and op.thickness > 0:
            th = op.thickness
        d = BendDialog(load_tools(), th, self)
        if d.exec() != QDialog.Accepted:
            return
        ents, info = d.entities(*self._free_spot(0.0))
        self.sk.snapshot()
        ids = {self.sk.add(e, snap=False).id for e in ents}
        self.view.rebuild()
        self._fill_layers()
        self.view.set_sel(ids)
        self.lb_status.setText(f"Гнутая деталь: канавок {info['n']}, шаг {info['pitch']:.1f} мм, развёртка {info['total_len']:.1f} мм." + (" ⚠ " + "; ".join(info["warn"]) if info["warn"] else ""))

    def _to_layer(self):
        if not self.view.sel:
            self.lb_status.setText("Сначала выберите объекты на холсте или в дереве.")
            return
        n = self.sk.move_to_layer(self.view.sel, self.sk.current_layer)
        self.view.rebuild()
        self.lb_status.setText(f"На слой {self.sk.current_layer} перенесено: {n}.")
