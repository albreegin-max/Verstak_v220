"""Редактор узлов (режим «Узлы»): как инструмент «Форма» в Corel, но проще.

Режим «Узлы» отдельный от обычного выбора. Узел — точка на кривой с ручками. Что делает мышь:
  • клик по узлу — выбрать (Shift — добавить/убрать), рамка по пустому месту — выбрать несколько узлов;
  • перетащить узел — он скользит СТРОГО по линии вектора, к которому привязан;
      Ctrl — свободно, Shift — строго по оси X или Y, Alt — свободно; тело кривой при перетаскивании изгибается (как в Corel), с Alt — сегмент сдвигается целиком (у прямой наоборот);
  • клик по сегменту — выбрать вектор (оба его конца), перетащить — сдвинуть вектор отдельно от остального объекта;
  • перетащить ручку — менять изгиб кривой (у гладкого узла вторая ручка поворачивается следом);
  • двойной клик по сегменту — добавить узел, по узлу — острый ⇄ гладкий; Delete — удалить выбранные узлы;
  • стрелки — сдвиг выбранных узлов на шаг сетки (Shift — ×10).
"""
from __future__ import annotations

import copy
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QCursor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QDoubleSpinBox, QFrame, QGraphicsEllipseItem, QGraphicsItem, QGraphicsRectItem, QHBoxLayout, QLabel,
                               QPushButton)

from ..sketch import path as bz


# ---------------------------------------------------------------------- значки курсоров
def _arrow_poly(tx: float, ty: float, k: float = 1.0) -> QPolygonF:
    pts = [(0, 0), (0, 16), (4, 12.5), (7, 19), (9.6, 18), (6.8, 11.6), (11.5, 11.2)]
    return QPolygonF([QPointF(tx + x * k, ty + y * k) for x, y in pts])


def cursor_pixmap(kind: str, size: int = 32) -> tuple[QPixmap, int, int]:
    """kind: 'select' — обычная стрелка; 'node' — стрелка на точке, лежащей на линии. Возвращает (pix, hotx, hoty)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    if kind == "node":
        pen = QPen(QColor(120, 180, 255), 1.6)
        p.setPen(pen)
        p.drawLine(QPointF(2, size - 3), QPointF(size - 3, size * 0.42))
        p.setPen(QPen(QColor(20, 20, 20), 1))
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.drawRect(QRectF(8, 14, 6, 6))
        hx, hy = 11, 17
        p.setPen(QPen(QColor(20, 20, 20), 1.2))
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.drawPolygon(_arrow_poly(hx, hy, 0.95))
    else:
        hx, hy = 4, 3
        p.setPen(QPen(QColor(20, 20, 20), 1.2))
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.drawPolygon(_arrow_poly(hx, hy, 1.05))
    p.end()
    return pm, hx, hy


def tool_icon(kind: str) -> QIcon:
    pm, _hx, _hy = cursor_pixmap(kind, 36)
    return QIcon(pm)


def tool_cursor(kind: str) -> QCursor:
    pm, hx, hy = cursor_pixmap(kind, 32)
    return QCursor(pm, hx, hy)


def _px(v, n: float = 1.0) -> float:
    return v.__class__ and n / max(getattr(v, "_scale", 1.0), 1e-9)


# ---------------------------------------------------------------------- редактор
class NodeEditor:
    NODE_PX, HANDLE_PX, SEG_PX = 9.0, 9.0, 7.0

    def __init__(self, view):
        self.v = view
        self.eid = None
        self.sel: set = set()
        self.seg = None
        self.drag = None
        self.band = None
        self.bar = None
        self._restore = None         # окружность/дуга, временно ставшая кривой (4 узла); без правок возвращается обратно

    # ------------------------------------------------------------ доступ
    def ent(self):
        return self.v.sk.get(self.eid) if self.eid is not None else None

    def is_path(self) -> bool:
        e = self.ent()
        return e is not None and e.kind == "path"

    def _revert_untouched(self):
        """Окружность/дугу, которую только «потрогали» узлами, возвращаем как была: сверловка и DXF остаются настоящими окружностями."""
        r, self._restore = self._restore, None
        e = self.ent()
        if r is None or e is None or e.kind != "path" or r["id"] != e.id:
            return
        same = len(e.bz) == len(r["bz"]) and all(
            a.p == b.p and a.a == b.a and a.b == b.b for a, b in zip(e.bz, r["bz"]))
        if same:
            o = r["ent"]
            e.kind, e.pts, e.r, e.a0, e.a1, e.bz, e.closed = o.kind, o.pts, o.r, o.a0, o.a1, [], o.closed

    def reset(self):
        self._revert_untouched()
        self.eid, self.sel, self.seg, self.drag, self.band = None, set(), None, None, None
        self._sync()

    def activate(self, e):
        """Сделать объект активным для правки узлов. Прямые и полилинии становятся кривыми (форма не меняется)."""
        if e is None:
            self.reset()
            return
        self._revert_untouched()
        if e.kind in ("circle", "arc"):                      # окружность = 4 узла, как в Corel; эллипс получается правкой узлов
            orig = copy.deepcopy(e)
            e.to_path()
            self._restore = {"id": e.id, "ent": orig, "bz": bz.clone(e.bz)}
        elif e.kind in ("line", "poly"):
            e.to_path()
        self.eid = e.id
        self.sel, self.seg = set(), None
        self._sync()

    def _tol(self, px: float) -> float:
        return px / max(self.v._scale, 1e-9)

    def _sync(self):
        if self.bar is not None:
            self.bar.sync(self)

    # ------------------------------------------------------------ отрисовка
    def draw(self):
        e = self.ent()
        if e is None:
            return
        sc = self.v.sc
        dark = QPen(QColor(20, 20, 20), 1)
        dark.setCosmetic(True)
        if e.kind != "path":                      # окружность / дуга: центр и узлы-ручки (радиус, концы)
            for i, (x, y) in enumerate(e.nodes()):
                self._marker(sc, x, y, i in self.sel, dark)
            return
        nodes = e.bz
        n = len(nodes)
        if self.seg is not None and self.seg < bz.seg_count(nodes, e.closed):
            o = bz.to_polyline_points([nodes[self.seg], nodes[(self.seg + 1) % n]], False)
            seg_nodes = [nodes[self.seg], nodes[(self.seg + 1) % n]]
            o = bz.to_polyline_points(seg_nodes, False, 0.05)
            if len(o) > 1:
                pa = QPainterPath(QPointF(float(o[0][0]), float(o[0][1])))
                for x, y in o[1:]:
                    pa.lineTo(float(x), float(y))
                it = sc.addPath(pa, QPen(QColor(255, 200, 80), 4))
                pen = it.pen()
                pen.setCosmetic(True)
                it.setPen(pen)
                it.setZValue(9)
        hl = QPen(QColor(110, 170, 255), 1)
        hl.setCosmetic(True)
        shown = set()
        for i in self.sel:
            for j, which in ((i, "a"), (i, "b"), ((i - 1) % n, "b"), ((i + 1) % n, "a")):
                if not e.closed and ((j == i - 1 and i == 0) or (j == i + 1 and i == n - 1)):
                    continue
                if (j, which) in shown or j >= n:
                    continue
                h = getattr(nodes[j], which)
                if h is None:
                    continue
                shown.add((j, which))
                ln = sc.addLine(nodes[j].p[0], nodes[j].p[1], h[0], h[1], hl)
                ln.setZValue(10)
                self._handle_marker(sc, h[0], h[1], dark)
        for i, nd in enumerate(nodes):
            self._marker(sc, nd.p[0], nd.p[1], i in self.sel, dark, start=(i == 0 and not e.closed), kind=nd.t)

    @staticmethod
    def _marker(sc, x, y, selected, pen, start=False, kind="cusp"):
        s = 10 if start else 8
        if kind == "cusp" or kind is None:
            it = QGraphicsRectItem(-s / 2, -s / 2, s, s)
        else:
            it = QGraphicsEllipseItem(-s / 2, -s / 2, s, s)
        it.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        it.setPos(x, y)
        it.setBrush(QBrush(QColor(255, 140, 0) if selected else QColor(255, 255, 255)))
        it.setPen(pen)
        it.setZValue(30)
        sc.addItem(it)

    @staticmethod
    def _handle_marker(sc, x, y, pen):
        it = QGraphicsEllipseItem(-3.5, -3.5, 7, 7)
        it.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        it.setPos(x, y)
        it.setBrush(QBrush(QColor(110, 170, 255)))
        it.setPen(pen)
        it.setZValue(31)
        sc.addItem(it)

    # ------------------------------------------------------------ поиск под курсором
    def _node_at(self, x, y):
        e = self.ent()
        if e is None:
            return None
        pts = [nd.p for nd in e.bz] if e.kind == "path" else e.nodes()
        tol = self._tol(self.NODE_PX)
        best, bd = None, tol
        for i, p in enumerate(pts):
            d = math.hypot(p[0] - x, p[1] - y)
            if d < bd:
                best, bd = i, d
        return best

    def _handle_at(self, x, y):
        e = self.ent()
        if e is None or e.kind != "path":
            return None
        tol = self._tol(self.HANDLE_PX)
        n = len(e.bz)
        cand = set()
        for i in self.sel:
            cand |= {(i, "a"), (i, "b"), ((i - 1) % n, "b"), ((i + 1) % n, "a")}
        for j, which in cand:
            h = getattr(e.bz[j], which)
            if h is not None and math.hypot(h[0] - x, h[1] - y) < tol:
                return (j, which)
        return None

    # ------------------------------------------------------------ мышь
    def press(self, sp, mods) -> None:
        x, y = sp.x(), sp.y()
        shift = bool(mods & Qt.ShiftModifier)
        alt = bool(mods & Qt.AltModifier)
        e = self.ent()
        if e is not None:
            h = self._handle_at(x, y)
            if h is not None and e.kind == "path":
                self.drag = {"k": "handle", "h": h, "orig": bz.clone(e.bz), "moved": False}
                return
            ni = self._node_at(x, y)
            if ni is not None:
                if shift or bool(mods & Qt.ControlModifier):
                    self.sel ^= {ni}
                elif ni not in self.sel:
                    self.sel = {ni}
                self.seg = None
                self.drag = {"k": "node", "i": ni, "p0": np.array([x, y]), "orig": self._snapshot(), "moved": False, "dir": None}
                self.v.rebuild()
                self._sync()
                return
            if e.kind == "path":
                si, t, d, _pt = bz.nearest(e.bz, e.closed, x, y)
                if si >= 0 and d < self._tol(self.SEG_PX):
                    n = len(e.bz)
                    self.seg = si
                    self.sel = {si, (si + 1) % n}
                    curve = bz.seg_ctrl(e.bz, e.closed, si)[4]
                    kind = "reshape" if (curve != alt) else "segment"        # кривую тянем — она изгибается (как в Corel); Alt — сдвинуть сегмент целиком; у прямой — наоборот
                    self.drag = {"k": kind, "i": si, "t": t, "p0": np.array([x, y]), "orig": bz.clone(e.bz), "moved": False}
                    self.v.rebuild()
                    self._sync()
                    return
        hit = self.v._hit(x, y)
        if hit is not None and (e is None or hit.id != self.eid):
            self.activate(hit)
            self.v.sel, self.v.order = {hit.id}, [hit.id]
            self.v.rebuild()
            return
        if not shift:
            self.sel, self.seg = set(), None
        self.band = (sp, sp)
        self.v._box = (sp, sp)
        self.v.rebuild()
        self._sync()

    def _snapshot(self):
        e = self.ent()
        return bz.clone(e.bz) if e is not None and e.kind == "path" else None

    def move(self, sp, mods) -> bool:
        d = self.drag
        if self.band is not None:
            self.band = (self.band[0], sp)
            self.v._box = self.band
            self.v._update_box()
            return True
        if d is None:
            return False
        e = self.ent()
        if e is None:
            return False
        if not d["moved"]:
            self.v.sk.snapshot()
            d["moved"] = True
        free = bool(mods & (Qt.ControlModifier | Qt.AltModifier))
        axis = bool(mods & Qt.ShiftModifier)
        cur = np.array([sp.x(), sp.y()])
        k = d["k"]
        if e.kind != "path":                                   # окружность / дуга
            e.set_node(d["i"] if k == "node" else 0, self.v._snap(sp, False, True))
            self.v.rebuild()
            return True
        nodes = bz.clone(d["orig"])
        if k == "node":
            delta = cur - d["p0"]
            if free:
                tgt = np.array(self.v._snap(sp, False, True)) - (np.array(nodes[d["i"]].p) - d["p0"]) * 0
                delta = tgt - np.array(nodes[d["i"]].p) + (d["p0"] - np.array(nodes[d["i"]].p)) * 0
                delta = np.array(self.v._snap(sp, False, True)) - np.array(nodes[d["i"]].p)
            elif axis:
                delta = np.array([delta[0], 0.0]) if abs(delta[0]) >= abs(delta[1]) else np.array([0.0, delta[1]])
            else:
                if d["dir"] is None and float(np.hypot(*delta)) * self.v._scale > 3:
                    d["dir"] = bz.constraint_dir(nodes, e.closed, d["i"], delta)
                if d["dir"] is None:
                    return True
                delta = d["dir"] * float(delta @ d["dir"])
            for j in self.sel:
                bz.move_node(nodes, j, delta)
        elif k == "handle":
            j, which = d["h"]
            tgt = np.array(self.v._snap(sp, False, True))
            if axis:
                base = np.array(nodes[j].p)
                dd = tgt - base
                tgt = base + (np.array([dd[0], 0.0]) if abs(dd[0]) >= abs(dd[1]) else np.array([0.0, dd[1]]))
            if free:
                setattr(nodes[j], which, (float(tgt[0]), float(tgt[1])))
            else:
                bz.set_handle(nodes, j, which, tgt)
        elif k == "segment":
            delta = cur - d["p0"]
            if axis:
                delta = np.array([delta[0], 0.0]) if abs(delta[0]) >= abs(delta[1]) else np.array([0.0, delta[1]])
            bz.move_segment(nodes, e.closed, d["i"], delta)
        elif k == "reshape":
            bz.reshape_segment(nodes, e.closed, d["i"], d["t"], cur)
        e.bz = nodes
        self.v.rebuild()
        self._sync()
        return True

    def nudge(self, ux: int, uy: int, dist: float) -> bool:
        """Сдвиг выбранных узлов стрелками на dist (поле «Шаг»)."""
        e = self.ent()
        if e is None or not self.sel or (ux == 0 and uy == 0):
            return False
        self.v.sk.snapshot()
        delta = np.array([ux * dist, uy * dist], float)
        if e.kind == "path":
            nodes = bz.clone(e.bz)
            for j in self.sel:
                bz.move_node(nodes, j, delta)
            e.bz = nodes
        else:
            pts = e.nodes()
            for j in sorted(self.sel):
                if 0 <= j < len(pts):
                    e.set_node(j, (float(pts[j][0] + delta[0]), float(pts[j][1] + delta[1])))
        self.v.rebuild()
        self._sync()
        return True

    def release(self, sp, mods) -> bool:
        if self.band is not None:
            a, b = self.band
            self.band = None
            self.v._box = None
            self.v._clear_ghost()
            e = self.ent()
            if e is not None and math.hypot(a.x() - b.x(), a.y() - b.y()) * self.v._scale >= 4:
                x0, x1 = sorted((a.x(), b.x()))
                y0, y1 = sorted((a.y(), b.y()))
                pts = [nd.p for nd in e.bz] if e.kind == "path" else e.nodes()
                got = {i for i, p in enumerate(pts) if x0 <= p[0] <= x1 and y0 <= p[1] <= y1}
                self.sel = (self.sel | got) if mods & Qt.ShiftModifier else got
            elif e is None:
                hit = self.v._hit(b.x(), b.y())
                if hit is not None:
                    self.activate(hit)
            self.v.rebuild()
            self._sync()
            return True
        if self.drag is not None:
            self.drag = None
            self.v.rebuild()
            self._sync()
            return True
        return False

    def double_click(self, sp) -> bool:
        e = self.ent()
        x, y = sp.x(), sp.y()
        if e is None or e.kind != "path":
            return False
        ni = self._node_at(x, y)
        if ni is not None:
            self.v.sk.snapshot()
            nd = e.bz[ni]
            if nd.t == bz.CUSP:
                bz.set_type(e.bz, ni, bz.SMOOTH, e.closed)
            else:
                nd.t = bz.CUSP
            self.sel = {ni}
            self.v.rebuild()
            self._sync()
            return True
        si, t, d, pt = bz.nearest(e.bz, e.closed, x, y)
        if si >= 0 and d < self._tol(self.SEG_PX * 1.5):
            self.v.sk.snapshot()
            k = bz.split_segment(e.bz, e.closed, si, t)
            self.sel, self.seg = {k}, None
            self.v.rebuild()
            self._sync()
            return True
        return False

    # ------------------------------------------------------------ клавиши
    def key(self, ev) -> bool:
        k = ev.key()
        e = self.ent()
        if k == Qt.Key_Escape:
            self.sel, self.seg = set(), None
            self.v.rebuild()
            self._sync()
            return True
        if e is None:
            return False
        if k == Qt.Key_Delete:
            self.delete()
            return True
        if k in (Qt.Key_Plus, Qt.Key_Insert, Qt.Key_Equal):
            self.add()
            return True
        if k == Qt.Key_A and ev.modifiers() & Qt.ControlModifier:
            self.select_all()
            return True
        step = (self.v.grid if self.v.grid > 0 else 1.0) * (10 if ev.modifiers() & Qt.ShiftModifier else 1)
        dv = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, step), Qt.Key_Down: (0, -step)}.get(k)
        if dv and self.sel and e.kind == "path":
            self.v.sk.snapshot()
            for j in self.sel:
                bz.move_node(e.bz, j, dv)
            self.v.rebuild()
            self._sync()
            return True
        return False

    # ------------------------------------------------------------ команды (меню узлов)
    def _need(self, msg="Выберите узел (инструмент «Узлы»)") -> bool:
        if not self.is_path():
            self.v.status.emit("Сначала сделайте объект кривой («В кривую») или выберите линию/полилинию." if self.ent() is not None
                               else "Кликните по объекту в режиме «Узлы».")
            return False
        if not self.sel:
            self.v.status.emit(msg)
            return False
        return True

    def to_curve(self):
        e = self.ent()
        if e is None:
            self.v.status.emit("Кликните по объекту в режиме «Узлы».")
            return
        self.v.sk.snapshot()
        self._restore = None
        if e.kind == "path":
            self.v.status.emit("Это уже кривая.")
        elif e.to_path():
            self.sel, self.seg = set(), None
            self.v.status.emit("Объект стал кривой: теперь доступны ручки и изгиб сегментов.")
        self.v.rebuild()
        self._sync()

    def join_nodes(self):
        """Объединить два выбранных узла: два конца разомкнутой кривой — замкнуть; два соседних узла — слить в один (по середине)."""
        if not self.is_path():
            return self._need()
        e = self.ent()
        n = len(e.bz)
        if len(self.sel) != 2:
            self.v.status.emit("Выберите ровно два узла: два конца кривой или два соседних узла.")
            return
        i, j = sorted(self.sel)
        if not e.closed and (i, j) == (0, n - 1):
            self.close_path()
            return
        adj = (j == i + 1) or (e.closed and i == 0 and j == n - 1)
        if not adj or n <= (3 if e.closed else 2):
            self.v.status.emit("Объединить можно два соседних узла или два конца разомкнутой кривой.")
            return
        lo, hi = (j, i) if (e.closed and i == 0 and j == n - 1) else (i, j)       # lo → hi по ходу кривой
        a, b = e.bz[lo], e.bz[hi]
        self.v.sk.snapshot()
        mid = ((a.p[0] + b.p[0]) / 2.0, (a.p[1] + b.p[1]) / 2.0)
        d = (mid[0] - a.p[0], mid[1] - a.p[1])
        d2 = (mid[0] - b.p[0], mid[1] - b.p[1])
        new = bz.BNode(mid, a=(a.a[0] + d[0], a.a[1] + d[1]) if a.a else None,
                       b=(b.b[0] + d2[0], b.b[1] + d2[1]) if b.b else None, t=a.t)
        e.bz[lo] = new
        del e.bz[hi]
        self.sel, self.seg = {min(lo, len(e.bz) - 1)}, None
        self.v.rebuild()
        self._sync()
        self.v.status.emit("Узлы объединены.")

    def context_menu(self, gpos, sp):
        """Правая кнопка в режиме «Узлы»: действия над узлом/сегментом под курсором."""
        from PySide6.QtWidgets import QMenu
        e = self.ent()
        if e is None:
            hit = self.v._hit(sp.x(), sp.y())
            if hit is None:
                self.v.cancel()
                return
            self.activate(hit)
            self.v.sel, self.v.order = {hit.id}, [hit.id]
            self.v.rebuild()
            e = self.ent()
        x, y = sp.x(), sp.y()
        ni = self._node_at(x, y)
        seg_t = None
        if ni is not None:
            if ni not in self.sel:
                self.sel, self.seg = {ni}, None
        elif e.kind == "path":
            si, t, d, _pt = bz.nearest(e.bz, e.closed, x, y)
            if si >= 0 and d < self._tol(self.SEG_PX * 1.6):
                n = len(e.bz)
                self.seg, self.sel, seg_t = si, {si, (si + 1) % n}, (si, t)
        self.v.rebuild()
        self._sync()
        m = QMenu(self.v)
        ns = len(self.sel)
        if seg_t is not None:
            m.addAction("Добавить узел здесь").triggered.connect(lambda: self._insert_at(*seg_t))
            m.addAction("Сегмент — прямой").triggered.connect(lambda: self.seg_kind("line"))
            m.addAction("Сегмент — кривая").triggered.connect(lambda: self.seg_kind("curve"))
            m.addAction("Удалить сегмент").triggered.connect(self.delete_segment)
        if ns and seg_t is None:
            m.addAction("Разбить кривую в узле").triggered.connect(self.break_path)
            m.addAction("Удалить узел" if ns == 1 else "Удалить узлы").triggered.connect(self.delete)
            a = m.addAction("Объединить узлы")
            a.setEnabled(ns == 2)
            a.triggered.connect(self.join_nodes)
            m.addSeparator()
            m.addAction("Острый").triggered.connect(lambda: self.node_type(bz.CUSP))
            m.addAction("Гладкий").triggered.connect(lambda: self.node_type(bz.SMOOTH))
            m.addAction("Симметричный").triggered.connect(lambda: self.node_type(bz.SYM))
        m.addSeparator()
        m.addAction("Выбрать все узлы").triggered.connect(self.select_all)
        m.addAction("Замкнуть / разомкнуть").triggered.connect(self.close_path)
        m.exec(gpos)

    def _insert_at(self, si, t):
        e = self.ent()
        if e is None or e.kind != "path":
            return
        self.v.sk.snapshot()
        k = bz.split_segment(e.bz, e.closed, si, t)
        self.sel, self.seg = {k}, None
        self.v.rebuild()
        self._sync()

    def select_all(self):
        e = self.ent()
        if e is not None:
            self.sel = set(range(len(e.bz) if e.kind == "path" else len(e.nodes())))
            self.v.rebuild()
            self._sync()

    def add(self):
        """Добавить узел: в середину выбранного сегмента; иначе — после каждого выбранного узла."""
        if not self.is_path():
            return self._need()
        e = self.ent()
        self.v.sk.snapshot()
        n = len(e.bz)
        targets = []
        if self.seg is not None:
            targets = [self.seg]
        else:
            for i in sorted(self.sel, reverse=True):
                if e.closed or i < n - 1:
                    targets.append(i)
        if not targets:
            self.v.status.emit("Выберите узел или сегмент, куда добавить узел (или двойной клик по линии).")
            return
        added = set()
        for si in sorted(targets, reverse=True):
            k = bz.split_segment(e.bz, e.closed, si, 0.5)
            added = {a + (1 if a >= k else 0) for a in added} | {k}
        self.sel, self.seg = added, None
        self.v.rebuild()
        self._sync()

    def delete_segment(self):
        """Удалить выбранный сегмент (вектор): замкнутый контур размыкается, разомкнутый делится на две кривые."""
        e = self.ent()
        if e is None or e.kind != "path" or self.seg is None:
            return
        sk = self.v.sk
        sk.snapshot()
        parts = bz.delete_segment(e.bz, e.closed, self.seg)
        if not parts:
            sk.delete({e.id})
            self.eid = None
            self.v.sel, self.v.order = set(), []
            self.v.status.emit("Сегмент был последним — объект удалён.")
        else:
            e.bz, e.closed = parts[0], False
            for extra in parts[1:]:
                ne = copy.deepcopy(e)
                ne.bz, ne.closed, ne.group = extra, False, 0
                sk.add(ne, snap=False)
            self.v.status.emit("Сегмент удалён." + (" Кривая разделилась на две." if len(parts) > 1 else ""))
        self.sel, self.seg = set(), None
        self.v.rebuild()
        self._sync()

    def delete(self):
        if self.seg is not None and self.is_path():
            self.delete_segment()
            return
        if not self._need("Выберите узлы для удаления"):
            return
        e = self.ent()
        self.v.sk.snapshot()
        if bz.delete_nodes(e.bz, e.closed, self.sel):
            self.sel, self.seg = set(), None
        else:
            self.v.status.emit("Нельзя удалить: у замкнутого контура должно остаться минимум 3 узла, у открытого — 2.")
        self.v.rebuild()
        self._sync()

    def close_path(self):
        e = self.ent()
        if not self.is_path():
            return self._need()
        self.v.sk.snapshot()
        if e.closed:
            e.closed = False
            self.v.status.emit("Контур разомкнут: добавлен разрыв между последним и первым узлом.")
        else:
            if len(e.bz) < 3:
                self.v.status.emit("Для замыкания нужно минимум 3 узла.")
            else:
                a, b = np.array(e.bz[0].p), np.array(e.bz[-1].p)
                if float(np.hypot(*(a - b))) < 1e-6:
                    e.bz[0].a = e.bz[-1].a
                    e.bz.pop()
                e.closed = True
                self.v.status.emit("Контур замкнут.")
        self.sel, self.seg = set(), None
        self.v.rebuild()
        self._sync()

    def break_path(self):
        if not self._need("Выберите узел, в котором разорвать кривую"):
            return
        e = self.ent()
        i = min(self.sel)
        parts = bz.break_at(e.bz, e.closed, i)
        self.v.sk.snapshot()
        e.bz, e.closed = parts[0], False
        for extra in parts[1:]:
            ne = type(e)("path", e.layer, [], [], False)
            ne.bz = extra
            self.v.sk.add(ne, snap=False)
        self.sel, self.seg = set(), None
        self.v.rebuild()
        self._sync()

    def reverse(self):
        if not self.is_path():
            return self._need()
        self.v.sk.snapshot()
        bz.reverse(self.ent().bz)
        self.sel, self.seg = set(), None
        self.v.rebuild()
        self._sync()

    def _segments_of_sel(self):
        e = self.ent()
        n = len(e.bz)
        if self.seg is not None:
            return [self.seg]
        out = []
        for i in sorted(self.sel):
            j = (i + 1) % n
            if (j in self.sel) and (e.closed or i < n - 1):
                out.append(i)
        if not out:                                           # один узел — сегмент после него
            out = [i for i in sorted(self.sel) if e.closed or i < n - 1]
        return out

    def seg_kind(self, kind: str):
        if not self._need("Выберите сегмент (клик по линии) или два соседних узла"):
            return
        e = self.ent()
        segs = self._segments_of_sel()
        if not segs:
            self.v.status.emit("У выбранного узла нет следующего сегмента.")
            return
        self.v.sk.snapshot()
        for si in segs:
            bz.set_segment_kind(e.bz, e.closed, si, kind)
        self.v.rebuild()
        self._sync()

    def node_type(self, t: str):
        if not self._need():
            return
        e = self.ent()
        self.v.sk.snapshot()
        for i in self.sel:
            bz.set_type(e.bz, i, t, e.closed)
        self.v.rebuild()
        self._sync()

    def set_pos(self, x=None, y=None):
        if not (self.is_path() and len(self.sel) == 1):
            return
        e = self.ent()
        i = next(iter(self.sel))
        p = e.bz[i].p
        self.v.sk.snapshot()
        bz.set_node_pos(e.bz, i, (p[0] if x is None else x, p[1] if y is None else y))
        self.v.rebuild()


# ---------------------------------------------------------------------- панель «Узлы»
class NodeBar(QFrame):
    """Контекстное меню режима «Узлы»: всё, что можно делать с узлами и сегментами, одним кликом."""

    def __init__(self, ed: NodeEditor, parent=None):
        super().__init__(parent)
        self.ed = ed
        ed.bar = self
        self.setObjectName("NodeBar")
        self.setFrameShape(QFrame.StyledPanel)                # цвета берутся из темы, а не зашиты тёмными
        self.setStyleSheet("#NodeBar QPushButton{padding:4px 9px;}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(5)
        self.btns: list[QPushButton] = []

        def add(text, tip, fn, group=None):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False: fn())
            lay.addWidget(b)
            self.btns.append(b)
            return b

        def sep():
            f = QFrame()
            f.setFrameShape(QFrame.VLine)
            f.setFrameShadow(QFrame.Sunken)
            lay.addWidget(f)

        lay.addWidget(QLabel("<b>Узлы</b>"))
        add("＋ Добавить", "Добавить узел в середину выбранного сегмента (двойной клик по линии — в точку клика) [+]", ed.add)
        add("－ Удалить", "Удалить выбранные узлы [Delete]", ed.delete)
        sep()
        add("╱ Прямой", "Сделать выбранный сегмент прямым", lambda: ed.seg_kind("line"))
        add("⌒ Кривая", "Сделать выбранный сегмент кривой (появятся ручки)", lambda: ed.seg_kind("curve"))
        sep()
        add("◆ Острый", "Острый узел: ручки двигаются независимо", lambda: ed.node_type(bz.CUSP))
        add("● Гладкий", "Гладкий узел: ручки на одной линии (двойной клик по узлу — острый ⇄ гладкий)", lambda: ed.node_type(bz.SMOOTH))
        add("◈ Симметричный", "Симметричный узел: ручки на одной линии и одной длины", lambda: ed.node_type(bz.SYM))
        sep()
        add("⊕ Объединить", "Объединить два выбранных узла: концы кривой — замкнуть, соседние — слить в один", ed.join_nodes)
        add("◯ Замкнуть / разомкнуть", "Замкнуть контур (или разомкнуть замкнутый)", ed.close_path)
        add("✂ Разорвать", "Разорвать кривую в выбранном узле", ed.break_path)
        add("⇄ Развернуть", "Изменить направление кривой", ed.reverse)
        sep()
        add("▣ Выбрать все", "Выбрать все узлы [Ctrl+A]", ed.select_all)
        add("↯ В кривую", "Преобразовать окружность/дугу в кривую с узлами", ed.to_curve)
        sep()
        lay.addWidget(QLabel("X"))
        self.sx = self._spin()
        lay.addWidget(self.sx)
        lay.addWidget(QLabel("Y"))
        self.sy = self._spin()
        lay.addWidget(self.sy)
        self.sx.editingFinished.connect(lambda: self._apply(x=self.sx.value()))
        self.sy.editingFinished.connect(lambda: self._apply(y=self.sy.value()))
        self.lb = QLabel("")
        lay.addWidget(self.lb)
        lay.addStretch(1)
        self._lock = False

    @staticmethod
    def _spin():
        s = QDoubleSpinBox()
        s.setRange(-100000, 100000)
        s.setDecimals(2)
        s.setSingleStep(1.0)
        s.setSuffix(" мм")
        s.setMinimumWidth(100)
        return s

    def _apply(self, x=None, y=None):
        if not self._lock:
            self.ed.set_pos(x, y)

    def sync(self, ed: NodeEditor):
        self._lock = True
        try:
            e = ed.ent()
            one = e is not None and e.kind == "path" and len(ed.sel) == 1
            self.sx.setEnabled(one)
            self.sy.setEnabled(one)
            if one:
                p = e.bz[next(iter(ed.sel))].p
                self.sx.setValue(float(p[0]))
                self.sy.setValue(float(p[1]))
            if e is None:
                self.lb.setText("Кликните по объекту")
            elif e.kind != "path":
                self.lb.setText("Окружность/дуга: «В кривую» даёт полные узлы")
            else:
                self.lb.setText(f"{e.title()}: узлов {len(e.bz)}, выбрано {len(ed.sel)}")
        finally:
            self._lock = False
