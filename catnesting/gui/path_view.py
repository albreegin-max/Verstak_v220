"""Экран листа для траекторий: контуры деталей (выбор кликом и рамкой), траектории с пятном фрезы, стрелкой и значком врезания."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QApplication, QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView)

from ..cam.measure import snap2d
from ..cam.paths import PLUNGE_SYMBOL, CamPath, Loop, nearest_snap, project_to_loop, segment_midpoint

COL_OUTER = QColor(120, 190, 255)
COL_INNER = QColor(255, 160, 90)
COL_SEL = QColor(255, 122, 26)
COL_DONE = QColor(110, 118, 130)
COL_DRILL = QColor(230, 110, 230)
COL_POCKET = QColor(240, 215, 80)
COL_CHAMFER = QColor(90, 220, 140)
COL_FILLET = QColor(90, 200, 255)
SUB_COLOR = {"chamfer": COL_CHAMFER, "fillet": COL_FILLET, "relief": QColor(255, 210, 74)}
KIND_COLOR = {"outer": COL_OUTER, "inner": COL_INNER, "drill": COL_DRILL, "pocket": COL_POCKET}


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
        self.outside = False                 # деталь выходит за лист: красный пунктир, траектории на неё не создаются
        self.restyle()

    def restyle(self):
        base = SUB_COLOR.get(getattr(self.loop, "sub", "")) or KIND_COLOR.get(self.loop.kind, COL_OUTER)
        if self.isSelected():
            pen = QPen(COL_SEL, 0)
            pen.setCosmetic(True)
            pen.setWidthF(2.6)
            self.setBrush(QBrush(QColor(255, 122, 26, 70)))
        else:
            pen = QPen(COL_DONE if self.done else base, 0)
            pen.setCosmetic(True)
            pen.setWidthF(1.8 if self.hover else 1.2)
            self.setBrush(QBrush(QColor(255, 255, 255, 28 if self.hover else 0)))
            if getattr(self.loop, "back", False):          # обратная сторона: пурпурный пунктир и штриховка
                pen = QPen(QColor(220, 90, 255), 0)
                pen.setCosmetic(True)
                pen.setWidthF(1.8 if self.hover else 1.4)
                pen.setStyle(Qt.DashLine)
                self.setBrush(QBrush(QColor(220, 90, 255, 60), Qt.BDiagPattern))
        if self.outside and not self.isSelected():
            pen = QPen(QColor(255, 70, 70), 0)
            pen.setCosmetic(True)
            pen.setWidthF(1.8)
            pen.setStyle(Qt.DashLine)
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
    start_picked = Signal(int, float, float)   # номер траектории (в списке), точка на линии контура
    toggle_start = Signal()                    # горячая клавиша G
    measure_off = Signal()                     # Esc в режиме рулетки — выйти из режима
    path_clicked = Signal(int)
    parts_moved = Signal(list, float, float)   # номера деталей, сдвиг (мм) в координатах листа
    nudge = Signal(float, float)               # стрелки: сдвиг выделенных деталей
    undo_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sc = QGraphicsScene(self)
        self.hidden_layers: set = set()
        self.select_mode = "one"
        self._expanding = False
        self.setScene(self.sc)
        self.setRenderHint(QPainter.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.MinimalViewportUpdate)
        self.setOptimizationFlags(QGraphicsView.DontSavePainterState | QGraphicsView.DontAdjustForAntialiasing)
        self.setCacheMode(QGraphicsView.CacheBackground)
        self._aa_timer = QTimer(self)                 # на время зума/сдвига сглаживание выключается — картинка не дёргается
        self._aa_timer.setSingleShot(True)
        self._aa_timer.timeout.connect(lambda: self.setRenderHint(QPainter.Antialiasing, True))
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
        self.show_kind = {"outer": True, "inner": True, "drill": True, "pocket": True}
        self.machine = None
        self.ghost = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self._pan = None
        self._fitted = False
        self.snap_gap = 6.0                    # отступ при привязке: диаметр фрезы
        self.gap_fn = None                     # функция «текущий отступ» (диаметр выбранной фрезы)
        self._drag = None
        self._pitems: dict = {}
        self.problems: set = set()
        self._drag_guides = []
        self._hidden = []
        self._mpts: list = []                  # рулетка: точки замера
        self._mitems: list = []
        self._mhover = None
        self.sc.selectionChanged.connect(self._sel)

    # ------------------------------------------------------------------ данные
    def set_data(self, w: float, h: float, loops: list[Loop], paths: list[CamPath], keep_view: bool = False, machine=None):
        self.sc.blockSignals(True)
        self.sc.clear()
        self.sc.blockSignals(False)
        self.sheet_w, self.sheet_h = w, h
        self.machine = machine
        self.ghost = None
        self._mitems = []
        self._mhover = None
        if self.mode == "measure" and not keep_view:
            self._mpts = []
        self.items_by_id.clear()
        self.loops = {l.id: l for l in loops}
        self.paths = paths
        self.fit_rect = QRectF(-20, -20, w + 40, h + 40)
        if machine is not None:
            self._draw_table(machine, w, h)
        r = QGraphicsRectItem(0, 0, w, h)
        r.setBrush(QBrush(QColor(236, 231, 220)))
        r.setPen(QPen(QColor(90, 90, 90), 0))
        r.setZValue(-10)
        self.sc.addItem(r)
        self._draw_bodies(loops)
        used = {p.loop.id for p in paths}
        from ..cam.dragsnap import is_outside, part_boxes
        out_parts = {k for k, b in part_boxes(loops).items() if is_outside(b, w, h)}
        for l in loops:
            it = LoopItem(l)
            it.outside = l.part in out_parts
            it.setZValue(5)
            it.done = l.id in used
            it.setVisible(self._vis(l))
            it.restyle()
            self.sc.addItem(it)
            self.items_by_id[l.id] = it
        self._draw_paths()
        self._hl_items = []
        self.set_highlight(getattr(self, "hl_ks", []), scroll=False)
        self.sc.setSceneRect(self.fit_rect.adjusted(-200, -200, 200, 200))
        orient = self._rot(machine)
        if not keep_view or not self._fitted or orient != getattr(self, "_fit_orient", orient):
            self.fit()

    def _draw_table(self, m, w: float, h: float):
        """Всё рабочее поле станка (не только лист) и начало координат с осями X и Y."""
        (x0, y0, x1, y1), (ox, oy), (ex, ey) = m.table_geometry(w, h)
        t = QGraphicsRectItem(x0, y0, x1 - x0, y1 - y0)
        t.setBrush(QBrush(QColor(42, 46, 56)))
        pen = QPen(QColor(120, 130, 150), 0, Qt.DashLine)
        pen.setCosmetic(True)
        pen.setWidthF(1.4)
        t.setPen(pen)
        t.setZValue(-20)
        t.setAcceptedMouseButtons(Qt.NoButton)
        self.sc.addItem(t)
        L = max(120.0, min(x1 - x0, y1 - y0) * 0.08)
        for (dx, dy), col, name in ((ex, QColor(235, 90, 80), "X"), (ey, QColor(90, 210, 110), "Y")):
            ln = self.sc.addLine(ox, oy, ox + dx * L, oy + dy * L, QPen(col, 0))
            pen = ln.pen()
            pen.setCosmetic(True)
            pen.setWidthF(3)
            ln.setPen(pen)
            ln.setZValue(8)
            lb = QGraphicsSimpleTextItem(name)
            lb.setBrush(QBrush(col))
            lb.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            lb.setPos(ox + dx * L * 1.05, oy + dy * L * 1.05)
            lb.setZValue(8)
            self.sc.addItem(lb)
        o = self.sc.addEllipse(ox - 9, oy - 9, 18, 18, QPen(QColor(255, 255, 255), 0), QBrush(QColor(255, 255, 255, 60)))
        o.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        o.setPos(0, 0)
        o.setPos(ox, oy)
        o.setRect(-9, -9, 18, 18)
        o.setZValue(8)
        tx = QGraphicsSimpleTextItem(f"{m.name}: ноль станка")
        tx.setBrush(QBrush(QColor(200, 205, 215)))
        tx.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        tx.setPos(x0 + 6, y1 - 4)
        tx.setZValue(8)
        self.sc.addItem(tx)
        self.fit_rect = QRectF(min(x0, 0) - 40, min(y0, 0) - 40, max(x1, w) - min(x0, 0) + 80, max(y1, h) - min(y0, 0) + 80)

    def _marker(self, x: float, y: float, ghost: bool = False, label: str = ""):
        """Точка врезания: крупное кольцо с крестом, не зависит от масштаба."""
        col = QColor(255, 70, 70) if not ghost else QColor(255, 220, 60)
        ring = self.sc.addEllipse(-11, -11, 22, 22, QPen(col, 3), QBrush(QColor(255, 255, 255, 200 if not ghost else 90)))
        ring.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        ring.setPos(x, y)
        ring.setZValue(20)
        ring.setAcceptedMouseButtons(Qt.NoButton)
        cross = QPainterPath()
        cross.moveTo(-16, 0)
        cross.lineTo(16, 0)
        cross.moveTo(0, -16)
        cross.lineTo(0, 16)
        ci = QGraphicsPathItem(cross, ring)
        ci.setPen(QPen(col, 2))
        if label:
            t = QGraphicsSimpleTextItem(label, ring)
            t.setBrush(QBrush(QColor(255, 255, 255)))
            t.setPos(14, -26)
        return ring

    def _draw_bodies(self, loops):
        """Штриховка «тела» детали: внешний контур минус сквозные отверстия; не сквозные пазы/сверловки — точечная заливка поверх."""
        body = QPainterPath()
        body.setFillRule(Qt.OddEvenFill)
        blind = QPainterPath()
        blind.setFillRule(Qt.WindingFill)
        for l in loops:
            if l.kind in ("outer", "inner"):
                body.addPath(_poly_path(l.pts))
            else:
                blind.addPath(_poly_path(l.pts))
        it = QGraphicsPathItem(body)
        it.setBrush(QBrush(QColor(196, 120, 70, 70)))             # плоская заливка: штриховка тормозила зум
        it.setPen(QPen(Qt.NoPen))
        it.setZValue(-5)
        self.sc.addItem(it)
        if not blind.isEmpty():
            b = QGraphicsPathItem(blind)
            b.setBrush(QBrush(QColor(60, 110, 200, 200), Qt.CrossPattern))
            b.setPen(QPen(Qt.NoPen))
            b.setZValue(-4)
            self.sc.addItem(b)

    def _rot(self, m) -> bool:
        return bool(m is not None and m.rotated(self.sheet_w, self.sheet_h))

    def _base_transform(self):
        """Вид «как у станка»: горизонтальный — X вправо, Y вверх; вертикальный — лист повёрнут так, что X станка вправо, Y станка вверх."""
        from PySide6.QtGui import QTransform
        if self._rot(getattr(self, "machine", None)):
            if self.machine is not None and self.machine.rot_cw():
                return QTransform(0, 1, 1, 0, 0, 0)     # по часовой: ось X листа — вниз, ось Y листа — вправо
            return QTransform(0, -1, -1, 0, 0, 0)       # ось X листа — вверх, ось Y листа — влево
        return QTransform(1, 0, 0, -1, 0, 0)

    def fit(self):
        base = self._base_transform()
        self.setTransform(base)
        r = getattr(self, "fit_rect", QRectF(-20, -20, self.sheet_w + 40, self.sheet_h + 40))
        rr = base.mapRect(r)
        vw, vh = max(1, int(self.viewport().width()) - 8), max(1, int(self.viewport().height()) - 8)
        f = min(vw / max(float(rr.width()), 1e-6), vh / max(float(rr.height()), 1e-6))
        self.scale(f, f)
        self.centerOn(r.center())
        self._fitted = True
        self._fit_orient = self._rot(getattr(self, "machine", None))

    def _vis(self, l) -> bool:
        return self.show_kind.get(l.kind, True) and l.layer not in self.hidden_layers

    def _apply_visibility(self):
        for it in self.items_by_id.values():
            on = self._vis(it.loop)
            it.setVisible(on)
            if not on:
                it.setSelected(False)

    def set_kind_visible(self, kind: str, on: bool):
        self.show_kind[kind] = on
        self._apply_visibility()

    def set_layer_visible(self, layer: str, on: bool):
        (self.hidden_layers.discard if on else self.hidden_layers.add)(layer)
        self._apply_visibility()

    def set_select_mode(self, mode: str):
        """'one' — один вектор; 'part' — вся деталь (внешний контур со всеми внутренними)."""
        self.select_mode = mode

    def select_layer(self, layer: str):
        self.select_ids([i for i, it in self.items_by_id.items() if it.loop.layer == layer and it.isVisible()])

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
        if self.select_mode == "part" and not self._expanding:
            parts = {it.loop.part for it in self.items_by_id.values() if it.isSelected() and it.loop.part >= 0}
            if parts:
                self._expanding = True
                self.sc.blockSignals(True)
                for it in self.items_by_id.values():
                    if it.loop.part in parts and it.isVisible():
                        it.setSelected(True)
                self.sc.blockSignals(False)
                self._expanding = False
        for it in self.items_by_id.values():
            it.restyle()
        self.selection_changed.emit(self.selected_ids())

    # ------------------------------------------------------------------ траектории
    @staticmethod
    def _chevrons(out: QPainterPath, ring, step: float, hl: float):
        """Скобки «›» вдоль замкнутой ломаной через каждые step мм; остриё смотрит по ходу реза."""
        n = len(ring)
        if n < 2:
            return
        pts = [(float(x), float(y)) for x, y in ring] + [(float(ring[0][0]), float(ring[0][1]))]
        total = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(n))
        if total < 1e-6:
            return
        cnt = max(1, int(total // step))
        gap = total / cnt
        nxt = gap / 2.0
        run = 0.0
        for i in range(n):
            (ax, ay), (bx, by) = pts[i], pts[i + 1]
            L = math.hypot(bx - ax, by - ay)
            if L < 1e-9:
                continue
            ux, uy = (bx - ax) / L, (by - ay) / L
            while nxt <= run + L + 1e-9:
                t = nxt - run
                px, py = ax + ux * t, ay + uy * t
                # остриё впереди, «крылья» назад и в стороны (угол ≈ 45°)
                for sg in (1, -1):
                    wx = px - ux * hl + (-uy) * sg * hl
                    wy = py - uy * hl + ux * sg * hl
                    if sg == 1:
                        out.moveTo(wx, wy)
                        out.lineTo(px, py)
                    else:
                        out.lineTo(wx, wy)
                nxt += gap
            run += L

    def set_problems(self, ks):
        """Траектории с предупреждениями рисуются красным (перерисовываются только изменившиеся)."""
        new = set(ks)
        old, self.problems = self.problems, new
        for k in sorted(old ^ new):
            if k in self._pitems:
                self.redraw_path(k)

    def set_highlight(self, ks, scroll: bool = True):
        """Подсветка выбранных в списке траекторий на листе."""
        self.hl_ks = list(ks)
        for it in getattr(self, "_hl_items", []):
            try:
                self.sc.removeItem(it)
            except Exception:
                pass
        self._hl_items = []
        rect = None
        for k in self.hl_ks:
            if not (0 <= k < len(self.paths)):
                continue
            p = self.paths[k]
            rings = p.contours() or ([p.contour()] if p.contour() is not None else [])
            if not rings:
                continue
            path = QPainterPath()
            for r in rings:
                path.addPath(_poly_path(r))
            glow = QGraphicsPathItem(path)
            gp = QPen(QColor(255, 214, 64, 120), p.tool.diameter + 6)
            gp.setJoinStyle(Qt.RoundJoin)
            gp.setCapStyle(Qt.RoundCap)
            glow.setPen(gp)
            glow.setZValue(7)
            glow.setAcceptedMouseButtons(Qt.NoButton)
            line = QGraphicsPathItem(path)
            lp = QPen(QColor(255, 140, 0), 0)
            lp.setCosmetic(True)
            lp.setWidthF(2.6)
            line.setPen(lp)
            line.setZValue(8)
            line.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(glow)
            self.sc.addItem(line)
            self._hl_items += [glow, line]
            br = path.boundingRect()
            rect = br if rect is None else rect.united(br)
        if scroll and rect is not None and len(self.hl_ks) == 1:
            vis = self.mapToScene(self.viewport().rect()).boundingRect()
            if not vis.contains(rect):
                self.centerOn(rect.center())

    def _draw_paths(self):
        self._pitems = {}
        for k, p in enumerate(self.paths):
            self._draw_one(k, p)

    def redraw_path(self, k: int):
        """Перерисовать только одну траекторию (например, после установки точки врезания) — без перестройки всего листа."""
        for it in self._pitems.get(k, []):
            if it.scene() is self.sc:
                self.sc.removeItem(it)
        if 0 <= k < len(self.paths):
            self._draw_one(k, self.paths[k])
        self.set_highlight(getattr(self, "hl_ks", []), scroll=False)

    def _draw_one(self, k: int, p):
        col = QColor(95, 140, 170)                                # все траектории — один спокойный серо-голубой
        if k in self.problems:
            col = QColor(220, 60, 50)                             # траектория с предупреждением предполётной проверки
        ink = QColor(28, 30, 36)                                  # стрелки направления — почти чёрные
        mine = self._pitems[k] = []
        for _once in (0,):
            rings = p.contours()
            q = rings[0] if rings else p.contour()
            if q is None:
                continue
            rings = rings or [q]
            path = QPainterPath()
            for r in rings:
                path.addPath(_poly_path(r))
            if not p.enabled:                                         # выключенная: только бледная пунктирная линия
                off = QGraphicsPathItem(path)
                op_ = QPen(QColor(150, 156, 168, 110), 0)
                op_.setCosmetic(True)
                op_.setStyle(Qt.DashLine)
                off.setPen(op_)
                off.setZValue(2)
                off.setAcceptedMouseButtons(Qt.NoButton)
                self.sc.addItem(off)
                mine.append(off)
                continue
            line = QGraphicsPathItem(path)                       # ось фрезы
            lp = QPen(col, 0)
            lp.setCosmetic(True)
            lp.setWidthF(1.4)
            line.setPen(lp)
            line.setZValue(3)
            line.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(line)
            mine.append(line)
            # направление реза: треугольные скобки «›» вдоль всей траектории с шагом ~15 мм
            ch = QPainterPath()
            hl = min(4.0, max(2.0, p.tool.diameter * 0.4))
            for r in rings:
                self._chevrons(ch, r, 15.0, hl)
            arrows = QGraphicsPathItem(ch)
            ap = QPen(ink, 0)
            ap.setCosmetic(True)
            ap.setWidthF(1.3)
            ap.setJoinStyle(Qt.MiterJoin)
            arrows.setPen(ap)
            arrows.setBrush(Qt.NoBrush)
            arrows.setZValue(4)
            arrows.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(arrows)
            mine.append(arrows)
            x0, y0 = float(q[0][0]), float(q[0][1])
            rd = max(1.2, p.tool.diameter * 0.2)
            dot = self.sc.addEllipse(x0 - rd, y0 - rd, 2 * rd, 2 * rd, QPen(ink, 0), QBrush(QColor(255, 255, 255)))
            dot.setZValue(4)
            dot.setAcceptedMouseButtons(Qt.NoButton)
            mine.append(dot)
            if p.start_xy is not None:
                mine.append(self._marker(float(p.start_xy[0]), float(p.start_xy[1]), label=f"старт {k + 1}"))
            # номер + значок врезания (не масштабируется вместе с видом)
            t = QGraphicsSimpleTextItem(f"{k + 1} {PLUNGE_SYMBOL.get(p.plunge, '')}")
            t.setBrush(QBrush(QColor(20, 20, 20)))
            t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            t.setPos(x0, y0)
            t.setZValue(6)
            t.setAcceptedMouseButtons(Qt.NoButton)
            self.sc.addItem(t)
            mine.append(t)

    # ------------------------------------------------------------------ мышь
    def _fast_draw(self):
        self.setRenderHint(QPainter.Antialiasing, False)
        self._aa_timer.start(180)

    def wheelEvent(self, e):
        f = 1.18 if e.angleDelta().y() > 0 else 1 / 1.18
        self._fast_draw()
        self.scale(f, f)

    # ------------------------------------------------------------------ рулетка
    def _meas_pick(self, sp):
        tol = 10.0 / max(self._scale_px(), 1e-9)
        polys = [l.pts for l in self.loops.values() if l.pts is not None and len(l.pts) >= 2 and self._vis(l)]
        w, h = self.sheet_w, self.sheet_h
        corners = [(0, 0), (w, 0), (w, h), (0, h)]
        r = snap2d(polys, sp.x(), sp.y(), tol, extra=corners)
        if r is None:
            r = snap2d([np.array(corners, float)], sp.x(), sp.y(), tol)
        return r if r is not None else ((sp.x(), sp.y()), "точка")

    def _meas_draw(self):
        for it in self._mitems:
            try:
                self.sc.removeItem(it)
            except RuntimeError:
                pass
        self._mitems = []
        col = QColor(255, 220, 80)
        pts = list(self._mpts)
        hov = self._mhover
        end = pts[1] if len(pts) == 2 else (hov[0] if (len(pts) == 1 and hov) else None)
        if pts and end is not None:
            pen = QPen(col, 0, Qt.DashLine)
            pen.setCosmetic(True)
            pen.setWidthF(1.6)
            ln = self.sc.addLine(pts[0][0], pts[0][1], end[0], end[1], pen)
            ln.setZValue(40)
            self._mitems.append(ln)
            dx, dy = end[0] - pts[0][0], end[1] - pts[0][1]
            t = QGraphicsSimpleTextItem(f"{math.hypot(dx, dy):.2f} мм   ΔX {abs(dx):.2f}   ΔY {abs(dy):.2f}")
            t.setBrush(QBrush(col))
            f = t.font()
            f.setBold(True)
            t.setFont(f)
            t.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            t.setZValue(43)
            mx, my = (pts[0][0] + end[0]) / 2, (pts[0][1] + end[1]) / 2
            t.setPos(mx, my)
            bg = self.sc.addRect(0, 0, 1, 1, QPen(Qt.NoPen), QBrush(QColor(24, 26, 32, 230)))     # тёмная плашка — читается на любом фоне
            br = t.boundingRect()
            bg.setRect(-3, -2, br.width() + 6, br.height() + 4)
            bg.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            bg.setPos(mx, my)
            bg.setZValue(42)
            self.sc.addItem(t)
            self._mitems.append(bg)
            self._mitems.append(t)
        for q in pts:
            d = self.sc.addEllipse(-4, -4, 8, 8, QPen(QColor(20, 22, 28), 1), QBrush(col))
            d.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            d.setPos(q[0], q[1])
            d.setZValue(41)
            self._mitems.append(d)
        if hov is not None:
            mc = {"вершина": QColor(90, 230, 110), "середина": QColor(90, 200, 255), "ребро": QColor(255, 150, 60)}.get(hov[1], QColor(230, 230, 230))
            m = self.sc.addEllipse(-7, -7, 14, 14, QPen(mc, 2))
            m.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            m.setPos(hov[0][0], hov[0][1])
            m.setZValue(41)
            self._mitems.append(m)
            lb = QGraphicsSimpleTextItem(hov[1])
            lb.setBrush(QBrush(mc))
            lb.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            lb.setPos(hov[0][0], hov[0][1])
            lb.setZValue(41)
            self.sc.addItem(lb)
            self._mitems.append(lb)

    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton:
            self._pan = e.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if self.mode == "measure" and e.button() == Qt.LeftButton:
            pt, kind = self._meas_pick(self.mapToScene(e.position().toPoint()))
            if len(self._mpts) >= 2:
                self._mpts = []
            self._mpts.append(pt)
            self._mhover = (pt, kind)
            self._meas_draw()
            return
        if self.mode == "start" and e.button() == Qt.LeftButton:
            sp = self.mapToScene(e.position().toPoint())
            b = self._nearest_path_point(sp.x(), sp.y())
            if b is not None:
                self.start_picked.emit(b[1], b[2], b[3])
            return
        if self.mode == "select" and e.button() == Qt.LeftButton and not (e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)):
            sp = self.mapToScene(e.position().toPoint())
            part = self._part_at(sp.x(), sp.y())
            if part is not None:
                sel_parts = {it.loop.part for it in self.items_by_id.values() if it.isSelected() and it.loop.part >= 0}
                if part in sel_parts:
                    parts = sel_parts                       # тянем всё выделенное; выделение не трогаем
                    keep = True
                else:
                    parts = {part}
                    keep = False
                    super().mousePressEvent(e)              # обычный клик: выделить то, что под курсором
                self._drag = {"start": sp, "px": e.position().toPoint(), "parts": parts, "moved": False, "keep": keep}
                return
        super().mousePressEvent(e)

    def _part_at(self, x: float, y: float):
        """Деталь под точкой: самый маленький внешний контур, который её содержит."""
        from ..core.geometry import point_in_poly
        best = None
        for l in self.loops.values():
            if l.kind != "outer" or l.part < 0:
                continue
            it = self.items_by_id.get(l.id)
            if it is not None and not it.isVisible():
                continue
            pts = l.pts
            if x < pts[:, 0].min() or x > pts[:, 0].max() or y < pts[:, 1].min() or y > pts[:, 1].max():
                continue
            if point_in_poly((x, y), pts):
                a = abs(float(np.dot(pts[:, 0], np.roll(pts[:, 1], -1)) - np.dot(pts[:, 1], np.roll(pts[:, 0], -1)))) / 2
                if best is None or a < best[0]:
                    best = (a, l.part)
        return None if best is None else best[1]

    def _scale_px(self) -> float:
        t = self.transform()
        return max(1e-9, abs(t.determinant()) ** 0.5)

    def _drag_begin(self):
        from ..cam.dragsnap import part_boxes, union_box
        d = self._drag
        boxes = part_boxes(self.loops.values())
        d["boxes"] = boxes
        d["box"] = union_box([boxes[k] for k in d["parts"] if k in boxes]) if any(k in boxes for k in d["parts"]) else None
        d["others"] = [b for k, b in boxes.items() if k not in d["parts"]]
        d["items"] = [it for it in self.items_by_id.values() if it.loop.part in d["parts"]]
        for it in d["items"]:
            it.setZValue(12)
        self._hidden = [x for x in self.sc.items() if not isinstance(x, LoopItem) and x.zValue() in (-5, -4, 2, 3, 4, 6, 7)]
        for x in self._hidden:
            x.setVisible(False)                              # на время движения — только контуры

    def _clear_guides(self):
        for g in self._drag_guides:
            self.sc.removeItem(g)
        self._drag_guides = []

    def _drag_move(self, sp):
        from ..cam.dragsnap import snap_move
        d = self._drag
        dx, dy = sp.x() - d["start"].x(), sp.y() - d["start"].y()
        guides = []
        if d["box"] is not None and not (QApplication.keyboardModifiers() & Qt.AltModifier):     # Alt — без привязки
            tol = 8.0 / self._scale_px()
            gap = self.gap_fn() if self.gap_fn else self.snap_gap
            dx, dy, guides = snap_move(d["box"], d["others"], self.sheet_w, self.sheet_h, gap, dx, dy, tol)
        d["delta"] = (dx, dy)
        for it in d["items"]:
            it.setPos(dx, dy)
        self._clear_guides()
        pen = QPen(QColor(255, 170, 40), 0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for kind, v in guides:
            ln = self.sc.addLine(v, -50, v, self.sheet_h + 50, pen) if kind == "v" else self.sc.addLine(-50, v, self.sheet_w + 50, v, pen)
            ln.setZValue(30)
            ln.setAcceptedMouseButtons(Qt.NoButton)
            self._drag_guides.append(ln)

    def _drag_cancel(self):
        d = self._drag
        self._drag = None
        self._clear_guides()
        if d and d.get("moved"):
            for it in d.get("items", []):
                it.setPos(0, 0)
                it.setZValue(5)
            for x in self._hidden:
                x.setVisible(True)
        self._hidden = []

    def _nearest_path_point(self, x: float, y: float):
        best = None
        try:
            from PySide6.QtWidgets import QApplication
            mods = int(QApplication.keyboardModifiers().value)
            every = bool(mods & int(Qt.ControlModifier.value))       # Ctrl — и внутренние контуры
            middle = bool(mods & int(Qt.ShiftModifier.value))        # Shift — прилипание к середине отрезка
            key = bool(mods & int(Qt.AltModifier.value))             # Alt — углы, четверти сторон и окружностей
        except Exception:
            every = middle = key = False
        has_outer = any(p.loop.kind == "outer" for p in self.paths)
        for k, p in enumerate(self.paths):
            if p.op == "drill" and p.center_drill:
                continue
            if has_outer and not every and p.loop.kind != "outer":
                continue                                       # точка врезания обычно нужна только на внешнем контуре
            px, py, d = project_to_loop(p.loop.pts, x, y)
            if key:
                px, py, d = nearest_snap(p.loop.pts, x, y)
            elif middle:
                px, py, d = segment_midpoint(p.loop.pts, x, y)
            if best is None or d < best[0]:
                best = (d, k, px, py)
        return best

    def set_mode(self, mode: str):
        self.mode = mode
        self.setDragMode(QGraphicsView.NoDrag if mode in ("start", "measure") else QGraphicsView.RubberBandDrag)
        self.setCursor(Qt.CrossCursor if mode in ("start", "measure") else Qt.ArrowCursor)
        if mode != "measure":
            self._mpts, self._mhover = [], None
            self._meas_draw()
        if mode != "start" and self.ghost is not None:
            self.sc.removeItem(self.ghost)
            self.ghost = None

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_G:                       # горячая клавиша: ставить точку врезания
            self.toggle_start.emit()
            return
        if e.key() == Qt.Key_Escape and self.mode == "measure":
            self._mpts, self._mhover = [], None
            self._meas_draw()
            self.measure_off.emit()
            return
        if e.key() == Qt.Key_Escape and self._drag is not None:
            self._drag_cancel()
            return
        if e.key() == Qt.Key_Z and (e.modifiers() & Qt.ControlModifier):
            self.undo_requested.emit()
            return
        if e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.mode == "select" and self.selected_ids():
            st = 10.0 if (e.modifiers() & Qt.ShiftModifier) else 1.0
            ax = {Qt.Key_Left: (-st, 0.0), Qt.Key_Right: (st, 0.0), Qt.Key_Up: (0.0, st), Qt.Key_Down: (0.0, -st)}[e.key()]
            sx, sy = ax
            if self._rot(getattr(self, "machine", None)):          # стрелки — по экрану, лист повёрнут
                cw = getattr(self.machine, "rot_cw", lambda: False)()
                sx, sy = (ax[1], ax[0]) if cw else (-ax[1], -ax[0])
            self.nudge.emit(sx, sy)
            return
        if e.key() == Qt.Key_Escape and self.mode == "start":
            self.toggle_start.emit()
            return
        super().keyPressEvent(e)

    def mouseMoveEvent(self, e):
        if self.mode == "measure" and self._pan is None:
            self._mhover = self._meas_pick(self.mapToScene(e.position().toPoint()))
            self._meas_draw()
            return
        if self.mode == "start" and self._pan is None:
            sp = self.mapToScene(e.position().toPoint())
            b = self._nearest_path_point(sp.x(), sp.y())
            if b is not None:
                if self.ghost is None:
                    self.ghost = self._marker(b[2], b[3], ghost=True)
                else:
                    self.ghost.setPos(b[2], b[3])
        if self._drag is not None:
            dg = self._drag
            if not dg["moved"]:
                if (e.position().toPoint() - dg["px"]).manhattanLength() < 5:
                    return
                dg["moved"] = True
                self._drag_begin()
                self.setCursor(Qt.ClosedHandCursor)
            self._drag_move(self.mapToScene(e.position().toPoint()))
            return
        if self._pan is not None:
            d = e.position().toPoint() - self._pan
            self._pan = e.position().toPoint()
            self._fast_draw()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag is not None and e.button() == Qt.LeftButton:
            d = self._drag
            self._drag = None
            self.unsetCursor()
            if not d["keep"]:
                super().mouseReleaseEvent(e)                 # сцена отпускает «захваченный» элемент (до перестройки сцены!)
            if d["moved"]:
                dx, dy = d.get("delta", (0.0, 0.0))
                self._drag_cancel_visuals(d)
                if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                    self.parts_moved.emit(sorted(d["parts"]), float(dx), float(dy))
            elif d["keep"]:
                its = [x for x in self.sc.items(d["start"]) if isinstance(x, LoopItem) and x.isVisible()]
                its.sort(key=lambda x: x.loop.kind == "outer")           # клик без движения по выделенной детали: выделить то, что под курсором
                if its:
                    ids = [its[0].loop.id]
                    if self.select_mode == "part" and its[0].loop.part >= 0:
                        ids = [k for k, it in self.items_by_id.items() if it.loop.part == its[0].loop.part]
                    self.select_ids(ids)
            return
        if e.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
            return
        super().mouseReleaseEvent(e)

    def _drag_cancel_visuals(self, d):
        self._clear_guides()
        for it in d.get("items", []):
            it.setPos(0, 0)
            it.setZValue(5)
        for x in self._hidden:
            x.setVisible(True)
        self._hidden = []

    def mouseDoubleClickEvent(self, e):
        self.fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._fitted:
            self.fit()
