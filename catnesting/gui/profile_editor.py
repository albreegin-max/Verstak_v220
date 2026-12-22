"""Редактор профиля фасонной фрезы: рисуем сечение режущей части точками на сетке (ось фрезы — слева, кончик — внизу),
справа — силуэт фрезы, результат реза в материале и объёмный вид тела вращения."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout,
                               QInputDialog, QLabel, QMenu, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..cam import profile_edit as pe

ACC = QColor(255, 122, 26)
ORANGE = QColor(255, 140, 0)


def _spin(lo, hi, val, dec=2, suffix=" мм", step=0.5):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setSuffix(suffix)
    s.setValue(val)
    return s


class EditCanvas(QWidget):
    """Рабочее поле: ρ — вправо от оси, h — вверх от кончика. ЛКМ: потянуть точку / добавить точку (на линии — вставить);
    ПКМ по точке — меню; Delete — удалить выбранную."""
    changed = Signal()
    picked = Signal(int)

    L, B, T, R = 50, 36, 14, 16

    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.sel = -1
        self._drag = False
        self.setMinimumSize(300, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    # ---- преобразования
    def _ext(self):
        return self.ed.D / 2.0 * 1.12 + 0.3, self.ed.H * 1.12 + 0.3

    def _scale(self):
        xm, ym = self._ext()
        return max(min((self.width() - self.L - self.R) / xm, (self.height() - self.T - self.B) / ym), 1e-6)

    def to_px(self, rho, h):
        s = self._scale()
        return QPointF(self.L + rho * s, self.height() - self.B - h * s)

    def to_mm(self, pt):
        s = self._scale()
        return (pt.x() - self.L) / s, (self.height() - self.B - pt.y()) / s

    def _clamp(self, rho, h):
        if self.ed.snap and self.ed.grid > 0:
            rho, h = round(rho / self.ed.grid) * self.ed.grid, round(h / self.ed.grid) * self.ed.grid
        return min(max(rho, 0.0), self.ed.D / 2.0), min(max(h, 0.0), self.ed.H)

    # ---- рисование
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = self.palette()
        p.fillRect(self.rect(), pal.base())
        txt = pal.text().color()
        sub = QColor(txt.red(), txt.green(), txt.blue(), 120)
        s = self._scale()
        xm, ym = self._ext()
        g = self.ed.grid
        while g * s < 7:
            g *= 5
        p.setPen(QPen(QColor(txt.red(), txt.green(), txt.blue(), 28), 1))
        k = 0
        while k * g <= xm:
            x = self.to_px(k * g, 0).x()
            p.drawLine(QPointF(x, self.T), QPointF(x, self.height() - self.B))
            k += 1
        k = 0
        while k * g <= ym:
            y = self.to_px(0, k * g).y()
            p.drawLine(QPointF(self.L, y), QPointF(self.width() - self.R, y))
            k += 1
        # подписи шкалы
        lab = max(g, self._nice(60 / s))
        p.setPen(sub)
        k = 0
        while k * lab <= xm:
            pt = self.to_px(k * lab, 0)
            p.drawText(QRectF(pt.x() - 20, self.height() - self.B + 4, 40, 14), Qt.AlignCenter, f"{k * lab:g}")
            k += 1
        k = 0
        while k * lab <= ym:
            pt = self.to_px(0, k * lab)
            p.drawText(QRectF(2, pt.y() - 7, self.L - 8, 14), Qt.AlignRight | Qt.AlignVCenter, f"{k * lab:g}")
            k += 1
        p.drawText(QRectF(self.L, self.height() - 16, 200, 14), Qt.AlignLeft, "ρ — от оси, мм")
        # ось и рамка D/2 × H
        p.setPen(QPen(ACC, 1.6))
        p.drawLine(self.to_px(0, 0), self.to_px(0, ym))
        fr = QPen(QColor(120, 160, 230), 1.2, Qt.DashLine)
        p.setPen(fr)
        p.drawRect(QRectF(self.to_px(0, self.ed.H), self.to_px(self.ed.D / 2.0, 0)))
        # профиль
        nodes = self.ed.nodes
        pr = pe.flatten(nodes)
        if len(pr) >= 2:
            p.setPen(QPen(QColor(110, 180, 255), 2.4))
            p.drawPolyline(QPolygonF([self.to_px(a, b) for a, b in pr]))
            path = QPainterPath(self.to_px(pr[0][0], pr[0][1]))
            for a, b in pr[1:]:
                path.lineTo(self.to_px(a, b))
            path.lineTo(self.to_px(pr[-1][0], self.ed.H))
            path.lineTo(self.to_px(0, self.ed.H))
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(110, 180, 255, 36))
            p.drawPath(path)
        for i, n in enumerate(nodes):
            pt = self.to_px(n[0], n[1])
            on = i == self.sel
            p.setPen(QPen(QColor(20, 20, 20), 1.2))
            p.setBrush(QBrush(ORANGE if on else QColor(255, 255, 255)))
            p.drawRect(QRectF(pt.x() - 4.5, pt.y() - 4.5, 9, 9))
            p.setPen(txt)
            p.drawText(QRectF(pt.x() + 6, pt.y() - 16, 24, 14), Qt.AlignLeft, str(i + 1))
        if self.sel >= 0 and self.sel < len(nodes):
            n = nodes[self.sel]
            p.setPen(txt)
            p.drawText(QRectF(self.L + 6, self.T + 2, 260, 16), Qt.AlignLeft, f"№{self.sel + 1}:  ρ {n[0]:.2f}   h {n[1]:.2f}" + (f"   R {n[2]:g}" if abs(n[2]) > 1e-9 else ""))

    @staticmethod
    def _nice(x):
        e = 10 ** math.floor(math.log10(max(x, 1e-9)))
        for m in (1, 2, 5, 10):
            if m * e >= x:
                return m * e
        return 10 * e

    # ---- мышь
    def _hit_node(self, pt):
        best, bd = -1, 9.0
        for i, n in enumerate(self.ed.nodes):
            q = self.to_px(n[0], n[1])
            d = math.hypot(q.x() - pt.x(), q.y() - pt.y())
            if d < bd:
                best, bd = i, d
        return best

    def _hit_seg(self, pt):
        nodes = self.ed.nodes
        best, bd = -1, 8.0
        for i in range(len(nodes) - 1):
            a, b = self.to_px(nodes[i][0], nodes[i][1]), self.to_px(nodes[i + 1][0], nodes[i + 1][1])
            dx, dy = b.x() - a.x(), b.y() - a.y()
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((pt.x() - a.x()) * dx + (pt.y() - a.y()) * dy) / L2))
            d = math.hypot(a.x() + t * dx - pt.x(), a.y() + t * dy - pt.y())
            if d < bd:
                best, bd = i, d
        return best

    def mousePressEvent(self, ev):
        self.setFocus()
        pt = ev.position()
        i = self._hit_node(pt)
        if ev.button() == Qt.RightButton:
            if i >= 0:
                self.sel = i
                self.picked.emit(i)
                self._menu(ev.globalPosition().toPoint(), i)
            return
        if ev.button() != Qt.LeftButton:
            return
        if i >= 0:
            self.sel = i
            self._drag = True
            self.picked.emit(i)
            self.update()
            return
        rho, h = self._clamp(*self.to_mm(pt))
        k = self._hit_seg(pt)
        nodes = self.ed.nodes
        if k >= 0:                                              # щелчок по линии — вставить точку внутрь
            r = nodes[k + 1][2]
            nodes.insert(k + 1, [rho, h, r])
            self.sel = k + 1
        else:                                                   # в пустом месте — добавить в конец
            nodes.append([rho, h, 0.0])
            self.sel = len(nodes) - 1
        self._drag = True
        self.picked.emit(self.sel)
        self.changed.emit()
        self.update()

    def mouseMoveEvent(self, ev):
        if self._drag and 0 <= self.sel < len(self.ed.nodes):
            rho, h = self._clamp(*self.to_mm(ev.position()))
            n = self.ed.nodes[self.sel]
            n[0], n[1] = rho, h
            self.changed.emit()
            self.update()

    def mouseReleaseEvent(self, _ev):
        self._drag = False

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.sel >= 0:
            self.delete_selected()
            return
        super().keyPressEvent(ev)

    def delete_selected(self):
        if 0 <= self.sel < len(self.ed.nodes):
            del self.ed.nodes[self.sel]
            self.sel = min(self.sel, len(self.ed.nodes) - 1)
            self.changed.emit()
            self.update()

    def _menu(self, gpos, i):
        m = QMenu(self)
        a_arc = m.addAction("Сделать участок до этой точки дугой…" if i > 0 else "Дуга (у первой точки нет участка)")
        a_arc.setEnabled(i > 0)
        a_line = m.addAction("Сделать участок прямым")
        a_line.setEnabled(i > 0 and abs(self.ed.nodes[i][2]) > 1e-9)
        m.addSeparator()
        a_del = m.addAction("Удалить точку")
        act = m.exec(gpos)
        if act is a_del:
            self.delete_selected()
        elif act is a_line:
            self.ed.nodes[i][2] = 0.0
            self.changed.emit()
            self.update()
        elif act is a_arc:
            cur = abs(self.ed.nodes[i][2]) or 3.0
            r, ok = QInputDialog.getDouble(self, "Дуга", "Радиус, мм (плюс — выпуклая в одну сторону, минус — в другую):", cur, -500, 500, 2)
            if ok:
                self.ed.nodes[i][2] = r
                self.changed.emit()
                self.update()


class Preview(QWidget):
    """Правая колонка: 'sil' — силуэт, 'cut' — результат реза, 'body' — объём."""

    def __init__(self, mode: str, title: str):
        super().__init__()
        self.mode, self.title = mode, title
        self.data = None
        self.setMinimumSize(160, 110)

    def set_state(self, **kw):
        self.data = kw
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = self.palette()
        p.fillRect(self.rect(), pal.base())
        p.setPen(pal.text().color())
        p.drawText(QRectF(8, 4, self.width() - 16, 16), Qt.AlignLeft, self.title)
        d = self.data
        if not d or len(d["profile"]) < 2:
            return
        {"sil": self._sil, "cut": self._cut, "body": self._body}[self.mode](p, d)

    def _fit(self, x0, y0, x1, y1, top=24, m=10):
        w, h = self.width() - 2 * m, self.height() - top - m
        s = min(w / max(x1 - x0, 1e-6), h / max(y1 - y0, 1e-6))
        ox = m + (w - (x1 - x0) * s) / 2 - x0 * s
        oy = top + (h - (y1 - y0) * s) / 2 + y1 * s
        return s, ox, oy

    def _sil(self, p, d):
        sil = pe.silhouette(d["profile"], d["H"], d["shank"], d["total"])
        xs = [q[0] for q in sil]
        ys = [q[1] for q in sil]
        s, ox, oy = self._fit(min(xs), min(ys), max(xs), max(ys))
        poly = QPolygonF([QPointF(ox + x * s, oy - y * s) for x, y in sil])
        p.setPen(QPen(QColor(60, 70, 90), 1.4))
        p.setBrush(QColor(150, 170, 200, 150))
        p.drawPolygon(poly)
        p.setPen(QPen(ACC, 1, Qt.DashLine))
        p.drawLine(QPointF(ox, oy - min(ys) * s), QPointF(ox, oy - max(ys) * s))
        # размеры
        txt = self.palette().text().color()
        p.setPen(txt)
        p.drawText(QRectF(self.width() - 130, self.height() - 22, 124, 16), Qt.AlignRight, f"Ø{d['D']:g} · H {d['H']:g}")

    def _cut(self, p, d):
        T, depth = d["thick"], d["depth"]
        W = d["D"] * 2.6
        sil = pe.silhouette(d["profile"], d["H"], d["shank"], d["total"])
        tip = T - depth
        top = max(T, tip + max(q[1] for q in sil))
        s, ox, oy = self._fit(-W / 2, min(0.0, tip), W / 2, min(top, T + d["H"] * 0.6))
        p.save()
        p.translate(ox, oy)
        p.scale(s, -s)
        mat = QPainterPath()
        mat.addRect(QRectF(-W / 2, 0, W, T))
        cp = QPainterPath()
        cp.addPolygon(QPolygonF([QPointF(x, y + tip) for x, y in sil]))
        cp.closeSubpath()
        res = mat.subtracted(cp)
        pen = QPen(QColor(90, 60, 30), 0)
        p.setPen(pen)
        p.setBrush(QColor(205, 165, 110))
        p.drawPath(res)
        dash = QPen(QColor(90, 130, 200), 0, Qt.DashLine)
        p.setPen(dash)
        p.setBrush(Qt.NoBrush)
        p.drawPath(cp)
        p.restore()
        txt = self.palette().text().color()
        p.setPen(txt)
        note = "сквозной рез" if depth >= T - 1e-6 else f"глубина {depth:g} из {T:g} мм"
        p.drawText(QRectF(8, self.height() - 22, self.width() - 16, 16), Qt.AlignLeft, "Рез: " + note)

    def _body(self, p, d):
        right = pe.outline_right(d["profile"], d["H"], d["shank"], min(d["total"], d["H"] + d["D"] * 1.2))
        if len(right) < 2:
            return
        e = math.radians(-22.0)                                  # смотрим чуть снизу: виден профиль режущей части
        ce, se = math.cos(e), math.sin(e)
        N = 40
        light = (-0.45, -0.55, 0.7)
        ln = math.sqrt(sum(c * c for c in light))
        light = tuple(c / ln for c in light)
        quads = []
        for (r0, h0), (r1, h1) in zip(right[:-1], right[1:]):
            dr, dh = r1 - r0, h1 - h0
            L = math.hypot(dr, dh)
            if L < 1e-9:
                continue
            nr, nz = dh / L, -dr / L                              # внешняя нормаль профиля
            shank = h0 > d["H"] - 1e-9 and h1 > d["H"] - 1e-9
            for k in range(N):
                a0, a1 = 2 * math.pi * k / N, 2 * math.pi * (k + 1) / N
                am = (a0 + a1) / 2
                nx, ny = nr * math.cos(am), nr * math.sin(am)
                if ny * ce - nz * se >= 0:                        # обратная грань
                    continue
                pts = []
                dep = 0.0
                for rr, hh, aa in ((r0, h0, a0), (r0, h0, a1), (r1, h1, a1), (r1, h1, a0)):
                    x, y = rr * math.cos(aa), rr * math.sin(aa)
                    pts.append((x, y * se + hh * ce))
                    dep += (y * ce - hh * se) / 4.0
                k_ = max(0.0, nx * light[0] + ny * light[1] + nz * light[2]) * 0.7 + 0.3
                quads.append((dep, pts, k_, shank))
        if not quads:
            return
        xs = [q[0] for _d, pts, _k, _s in quads for q in pts]
        ys = [q[1] for _d, pts, _k, _s in quads for q in pts]
        s, ox, oy = self._fit(min(xs), min(ys), max(xs), max(ys))
        quads.sort(key=lambda q: -q[0])
        for _dep, pts, k_, shank in quads:
            base = (176, 182, 192) if not shank else (130, 134, 142)
            c = QColor(int(base[0] * k_), int(base[1] * k_), int(base[2] * k_))
            p.setPen(QPen(c, 0.6))
            p.setBrush(c)
            p.drawPolygon(QPolygonF([QPointF(ox + x * s, oy - y * s) for x, y in pts]))


class ProfileEditor(QDialog):
    def __init__(self, nodes, D, H, shank, total, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Профиль фрезы — редактор")
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1400, int(scr.width() * 0.85)), min(780, int(scr.height() * 0.80)))   # не вылезать за экран
        self.setMaximumSize(scr.width(), scr.height())
        self.setMinimumSize(480, 360)
        self.nodes = [list(map(float, n)) + [0.0] * (3 - len(n)) for n in nodes] or pe.default_nodes(D, H)
        self.D, self.H, self.grid, self.snap = D, H, 0.5, True
        self._sync = False
        from PySide6.QtWidgets import QScrollArea
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        scroll = QScrollArea()                           # содержимое прокручивается: окно никогда не больше экрана, кнопки ОК/Отмена всегда видны
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        f1, f2 = QFormLayout(), QFormLayout()
        self.sp_D = _spin(1, 200, D)
        self.sp_H = _spin(0.5, 200, H)
        self.sp_shank = _spin(0, 100, shank or min(D, 8.0))
        self.sp_total = _spin(1, 400, total or max(H + 20.0, 40.0), 1)
        self.sp_D.setToolTip("Диаметр режущей части (наибольший). Профиль не может быть шире D/2 от оси.")
        self.sp_H.setToolTip("Высота режущей части от кончика. Профиль не может быть выше.")
        f1.addRow("Диаметр D", self.sp_D)
        f1.addRow("Высота режущей части H", self.sp_H)
        f1.addRow("Диаметр хвостовика", self.sp_shank)
        f1.addRow("Общая длина", self.sp_total)
        self.cb_grid = QComboBox()
        for g in (0.05, 0.1, 0.25, 0.5, 1.0, 2.0):
            self.cb_grid.addItem(f"{g:g} мм", g)
        self.cb_grid.setCurrentIndex(self.cb_grid.findData(0.5))
        self.ck_snap = QCheckBox("Привязка к сетке")
        self.ck_snap.setChecked(True)
        self.sp_depth = _spin(0.1, 100, min(H, 6.0))
        self.sp_thick = _spin(1, 100, 16.0)
        f2.addRow("Шаг сетки", self.cb_grid)
        f2.addRow("", self.ck_snap)
        f2.addRow("Глубина реза (превью)", self.sp_depth)
        f2.addRow("Толщина материала", self.sp_thick)
        head.addLayout(f1)
        head.addSpacing(24)
        head.addLayout(f2)
        head.addStretch(1)
        root.addLayout(head)
        body = QHBoxLayout()
        self.tabs = QTabWidget()
        # --- вкладка «Рисование»: настоящий эскиз; рисуем ЛЕВУЮ половину слева от оси (вертикаль X=0), справа показан зеркальный призрак
        from .sketch_tab import SketchTab
        self.sk_tab = SketchTab()
        self.sk_tab.set_compact()
        self.sk_tab.view.guides.append(("v", 0.0))
        self.sk_tab.view.mirror_x = 0.0
        self.sk_tab.view.grid = 0.5
        self.sk_tab.view.gw, self.sk_tab.view.gh = 400.0, 300.0
        pg = QWidget()
        pl = QVBoxLayout(pg)
        pl.setContentsMargins(0, 0, 0, 0)
        hint0 = QLabel("Рисуйте ЛЕВУЮ половину сечения от оси (вертикаль X=0): низ — кончик фрезы, вверх — режущая часть. "
                       "Оранжевым справа — зеркало, т.е. получившийся паз. Линии, дуги, скругление углов, узлы, привязки, "
                       "импорт DXF и картинка-подложка (кнопка с картинкой) — как в эскизе.")
        hint0.setWordWrap(True)
        pl.addWidget(hint0)
        self.sk_tab.setMinimumSize(300, 200)
        pl.addWidget(self.sk_tab, 1)
        self.tabs.addTab(pg, "Рисование (как в эскизе)")
        pt = QWidget()
        left = QVBoxLayout(pt)
        left.setContentsMargins(0, 0, 0, 0)
        self.tabs.addTab(pt, "Точки и таблица")
        self.cv = EditCanvas(self)
        left.addWidget(self.cv, 1)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["№", "ρ, мм", "h, мм", "R дуги, мм"])
        self.table.verticalHeader().setVisible(False)
        self.table.setMaximumHeight(170)
        self.table.setColumnWidth(0, 40)
        self.table.horizontalHeader().setStretchLastSection(True)
        left.addWidget(self.table)
        row = QHBoxLayout()
        b_add = QPushButton("Добавить точку")
        b_del = QPushButton("Удалить точку")
        b_rst = QPushButton("Сбросить (обычная фреза)")
        b_imp = QPushButton("Импорт профиля из DXF…")
        b_imp.setToolTip("Чертёж сечения режущей части: ось фрезы — вертикаль X=0, кончик — Y=0.\nМожно одну сторону или обе, линией или замкнутым контуром "
                         "(из Corel, Базис, ArtCAM, рисовалки). Точки встанут в редактор — их можно править.")
        for b in (b_add, b_del, b_rst, b_imp):
            b.setFocusPolicy(Qt.NoFocus)
            row.addWidget(b)
        left.addLayout(row)
        body.addWidget(self.tabs, 3)
        right = QVBoxLayout()
        self.pv_sil = Preview("sil", "Фреза в сечении")
        self.pv_cut = Preview("cut", "Результат реза в материале")
        self.pv_body = Preview("body", "Вид тела вращения")
        for w in (self.pv_sil, self.pv_cut, self.pv_body):
            right.addWidget(w, 1)
        body.addLayout(right, 2)
        root.addLayout(body, 1)
        self.lb = QLabel()
        self.lb.setWordWrap(True)
        root.addWidget(self.lb)
        self.bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        outer.addWidget(self.bb)
        hint = QLabel("Рисуйте от кончика: клик в пустом месте — новая точка в конце, клик по линии — вставить точку, "
                      "перетаскивание — двигать, ПКМ по точке — дуга/удалить, Delete — удалить.")
        hint.setWordWrap(True)
        root.addWidget(hint)
        # связи
        self.cv.changed.connect(self._changed)
        self.cv.picked.connect(self._pick_row)
        self.table.cellChanged.connect(self._cell)
        self.table.itemSelectionChanged.connect(self._row_sel)
        b_add.clicked.connect(self._add)
        b_del.clicked.connect(self.cv.delete_selected)
        b_rst.clicked.connect(self._reset)
        b_imp.clicked.connect(self._import_dxf)
        for w in (self.sp_D, self.sp_H, self.sp_shank, self.sp_total, self.sp_depth, self.sp_thick):
            w.valueChanged.connect(self._params)
        self.cb_grid.currentIndexChanged.connect(self._params)
        self.ck_snap.toggled.connect(self._params)
        self._fill_table()
        self._refresh()
        self._sk_busy = False
        self._to_sketch()
        QTimer.singleShot(200, self.sk_tab.view.fit)
        self.sk_tab.view.changed.connect(self._from_sketch)
        self.tabs.currentChanged.connect(self._tab_changed)

    # ---- связь с эскизом
    def _to_sketch(self):
        """Текущие узлы → ломаная с дугами слева от оси в эскизе (старый рисунок заменяется)."""
        from ..cam.profile_dxf import nodes_to_left_poly
        from ..sketch.model import Entity
        self._sk_busy = True
        try:
            sk, v = self.sk_tab.sk, self.sk_tab.view
            sk.entities.clear()
            v.sel.clear()
            if len(self.nodes) >= 2:
                pts, bul = nodes_to_left_poly(self.nodes)
                sk.add(Entity(kind="poly", pts=pts, bulges=bul, closed=False), snap=False)
            v.rebuild()
        finally:
            self._sk_busy = False

    def _from_sketch(self):
        """Эскиз изменился → узлы профиля (живое обновление предпросмотров)."""
        if self._sk_busy or self.tabs.currentIndex() != 0:
            return
        from ..cam.profile_dxf import profile_nodes_from_segments
        segs = [s for e in self.sk_tab.sk.entities if not e.hidden for s in e.segments()]
        if not segs:
            return
        try:
            nodes, _how = profile_nodes_from_segments(segs, "zero")
        except Exception:  # noqa: BLE001
            return
        if len(nodes) < 2:
            return
        self.nodes[:] = nodes
        pr = pe.flatten(nodes)
        for sp, v in ((self.sp_D, 2.0 * max(p[0] for p in pr)), (self.sp_H, max(p[1] for p in pr))):
            if v > sp.value():
                sp.blockSignals(True)
                sp.setValue(v + 1e-6)
                sp.blockSignals(False)
        self.D, self.H = self.sp_D.value(), self.sp_H.value()
        self.cv.sel = -1
        self._fill_table()
        self._refresh()

    def _tab_changed(self, i: int):
        if i == 0:                                  # вернулись к рисованию — показать то, что правили точками
            self._to_sketch()
            self.sk_tab.view.fit()

    # ---- результат
    def get(self):
        D = max(self.D, 2.0 * max(p[0] for p in pe.flatten(self.nodes)))
        return {"nodes": [list(map(float, n)) for n in self.nodes], "profile": pe.flatten(self.nodes), "D": round(D, 4),
                "H": self.H, "shank": self.sp_shank.value(), "total": self.sp_total.value()}

    # ---- служебное
    def _params(self, *_):
        self.D, self.H = self.sp_D.value(), self.sp_H.value()
        self.grid, self.snap = self.cb_grid.currentData() or 0.5, self.ck_snap.isChecked()
        for n in self.nodes:                                     # уменьшили D/H — точки не должны торчать за рамку
            n[0], n[1] = min(n[0], self.D / 2.0), min(n[1], self.H)
        self._fill_table()
        self._refresh()

    def _add(self):
        last = self.nodes[-1] if self.nodes else [0.0, 0.0, 0.0]
        self.nodes.append([min(last[0] + self.grid, self.D / 2.0), min(last[1] + self.grid, self.H), 0.0])
        self.cv.sel = len(self.nodes) - 1
        self._changed()

    def _import_dxf(self):
        from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
        from ..cam.profile_dxf import profile_nodes_from_dxf
        path, _ = QFileDialog.getOpenFileName(self, "Профиль фрезы (DXF)", "", "Чертежи DXF (*.dxf);;Все файлы (*)")
        if not path:
            return
        opts = [("Определить автоматически", "auto"), ("Ось справа — нарисована левая половина", "right"),
                ("Ось слева — нарисована правая половина", "left"), ("Ось в X = 0 (линия может пересекать ось)", "zero")]
        names = [o[0] for o in opts]
        pick, ok = QInputDialog.getItem(self, "Профиль фрезы", "Где в чертеже ось вращения фрезы?", names, 0, False)
        if not ok:
            return
        try:
            nodes, how = profile_nodes_from_dxf(path, dict(opts)[pick])
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Профиль фрезы", f"Не удалось прочитать профиль: {exc}")
            return
        pr = pe.flatten(nodes)
        R = max(p[0] for p in pr)
        Hp = max(p[1] for p in pr)
        for sp, v in ((self.sp_D, max(2.0 * R, 1.0)), (self.sp_H, max(Hp, 0.5))):
            sp.blockSignals(True)
            sp.setValue(v)
            sp.blockSignals(False)
        self.D, self.H = self.sp_D.value(), self.sp_H.value()
        self.nodes[:] = nodes
        self.cv.sel = -1
        self._changed()

    def _reset(self):
        self.nodes[:] = pe.default_nodes(self.D, self.H)
        self.cv.sel = -1
        self._changed()

    def _changed(self):
        self._fill_table()
        self._refresh()

    def _fill_table(self):
        self._sync = True
        self.table.setRowCount(len(self.nodes))
        for i, n in enumerate(self.nodes):
            it = QTableWidgetItem(str(i + 1))
            it.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(i, 0, it)
            for j in range(3):
                self.table.setItem(i, j + 1, QTableWidgetItem(f"{n[j]:g}"))
        if 0 <= self.cv.sel < len(self.nodes):
            self.table.selectRow(self.cv.sel)
        self._sync = False

    def _cell(self, r, c):
        if self._sync or c == 0 or r >= len(self.nodes):
            return
        try:
            v = float(self.table.item(r, c).text().replace(",", "."))
        except ValueError:
            self._fill_table()
            return
        if c == 1:
            v = min(max(v, 0.0), self.D / 2.0)
        elif c == 2:
            v = min(max(v, 0.0), self.H)
        self.nodes[r][c - 1] = v
        self._fill_table()
        self._refresh()

    def _row_sel(self):
        if self._sync:
            return
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.cv.sel = rows[0].row()
            self.cv.update()

    def _pick_row(self, i):
        self._sync = True
        if 0 <= i < self.table.rowCount():
            self.table.selectRow(i)
        self._sync = False

    def _refresh(self):
        prof = pe.flatten(self.nodes)
        kw = dict(profile=prof, D=self.D, H=self.H, shank=self.sp_shank.value(), total=self.sp_total.value(),
                  depth=self.sp_depth.value(), thick=self.sp_thick.value())
        for w in (self.pv_sil, self.pv_cut, self.pv_body):
            w.set_state(**kw)
        self.cv.update()
        issues = pe.validate(self.nodes, self.D, self.H, self.sp_shank.value(), self.sp_total.value())
        errs = [t for lv, t in issues if lv == "err"]
        warns = [t for lv, t in issues if lv == "warn"]
        html = "".join(f"<span style='color:#e5534b'>✖ {t}</span><br>" for t in errs) + "".join(f"<span style='color:#e8a33d'>⚠ {t}</span><br>" for t in warns)
        if not errs and not warns:
            html = "<span style='color:#57ab5a'>✔ Профиль в порядке.</span>"
        self.lb.setText(html)
        self.bb.button(QDialogButtonBox.Ok).setEnabled(not errs)
