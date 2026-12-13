"""3D-вид ЧПУ: стол станка, плита с текстурой и толщиной, из неё вычитается след фрезы (симуляция), оси X Y Z и шкалы.
Рисуется QPainter'ом (ортографическая аксонометрия), без OpenGL: работает везде. Вращение — как в 3ds Max."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QApplication, QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..cam import sim as simmod
from ..cam import view3d_math as vm

COL_X, COL_Y, COL_Z = QColor(226, 84, 72), QColor(104, 200, 92), QColor(78, 140, 232)


def _wood(h: int, w: int) -> np.ndarray:
    """Процедурная текстура шпона/фанеры (H,W,3) uint8: волокна вдоль длинной стороны + мягкий шум."""
    rng = np.random.default_rng(7)
    low = rng.random((h // 20 + 3, w // 20 + 3)).astype(np.float32)
    low = np.kron(low, np.ones((20, 20), np.float32))[:h, :w]
    try:
        from scipy.ndimage import gaussian_filter
        low = gaussian_filter(low, 6)
    except Exception:  # noqa: BLE001
        pass
    y = np.arange(h, dtype=np.float32)[:, None]
    x = np.arange(w, dtype=np.float32)[None, :]
    grain = 0.5 + 0.5 * np.sin(y * 0.55 + low * 9.0 + x * 0.004)
    fine = rng.random((h, w)).astype(np.float32) * 0.12
    v = np.clip(0.80 + 0.14 * grain + fine - 0.08 * low, 0.55, 1.1)
    base = np.array([214, 178, 124], np.float32)
    return np.clip(v[..., None] * base, 0, 255).astype(np.uint8)


def _layer_image(h: np.ndarray, tex: np.ndarray, z: float, thick: float, first: bool) -> QImage:
    """Срез плиты на высоте z: где материал есть (h ≥ z) — текстура, чем глубже, тем темнее; края слегка затемнены."""
    mask = (h > 0.01) if first else (h >= z - 1e-3)
    shade = 0.58 + 0.42 * (z / max(thick, 1e-6))
    rgb = tex.astype(np.float32) * shade
    inner = mask.copy()
    inner[1:-1, 1:-1] = mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:]
    edge = mask & ~inner
    rgb[edge] *= 0.62
    out = np.zeros(h.shape + (4,), np.uint8)
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    out[..., 3] = np.where(mask, 255, 0).astype(np.uint8)
    out = np.ascontiguousarray(out)
    return QImage(out.data, out.shape[1], out.shape[0], out.shape[1] * 4, QImage.Format_RGBA8888).copy()


class Canvas3D(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(260)
        self.setMouseTracking(False)
        self.machine = None
        self.sw = self.sh = 0.0
        self.thick = 16.0
        self.az, self.el = 35.0, 30.0
        self.zoom = 0.2
        self.pan = QPointF(0, 0)
        self.layers: list = []            # [(z, QImage)] полное разрешение
        self.layers_lo: list = []         # половинное — для вращения
        self.sim = None
        self.show_paths = False
        self.rings: list = []             # траектории для показа: список ломаных в координатах листа
        self._drag = None
        self._busy = False
        self._fitted = False
        self._lo_timer = QTimer(self)
        self._lo_timer.setSingleShot(True)
        self._lo_timer.timeout.connect(self._end_interact)

    # ---------- камера
    def _P(self, x, y, z):
        sx, sy, _ = vm.project(x, y, z, self.az, self.el)
        return QPointF(self.width() / 2 + self.pan.x() + sx * self.zoom, self.height() / 2 + self.pan.y() - sy * self.zoom)

    def preset(self, name: str):
        self.az, self.el = {"iso": (35.0, 30.0), "top": (0.0, 90.0), "front": (0.0, 3.0), "side": (90.0, 3.0)}[name]
        self.fit()

    def fit(self):
        if self.machine is None:
            return
        x0, y0, x1, y1 = vm.table_rect(self.machine)
        arrow = 0.14 * max(x1 - x0, y1 - y0)
        pts = [(x, y, z) for x in (x0 - arrow, x1) for y in (y0 - arrow, y1) for z in (0.0, max(self.thick, 1.0) + arrow)]
        pr = [vm.project(x, y, z, self.az, self.el) for x, y, z in pts]
        xs, ys = [p[0] for p in pr], [p[1] for p in pr]
        ex, ey = max(xs) - min(xs), max(ys) - min(ys)
        self.zoom = 0.86 * min(max(self.width(), 50) / max(ex, 1.0), max(self.height(), 50) / max(ey, 1.0))
        self.pan = QPointF(-(max(xs) + min(xs)) / 2 * self.zoom, (max(ys) + min(ys)) / 2 * self.zoom)
        self._fitted = True
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self._fitted:
            self.fit()

    # ---------- мышь
    def _start_interact(self):
        self._busy = True

    def _end_interact(self):
        self._busy = False
        self.update()

    def mousePressEvent(self, e):
        self._drag = (e.button(), e.position())
        self._start_interact()

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        b, p0 = self._drag
        d = e.position() - p0
        self._drag = (b, e.position())
        if b == Qt.LeftButton and not (e.modifiers() & Qt.ShiftModifier):
            self.az -= d.x() * 0.4
            self.el = min(90.0, max(1.0, self.el + d.y() * 0.4))
        else:
            self.pan = QPointF(self.pan.x() + d.x(), self.pan.y() + d.y())
        self.update()

    def mouseReleaseEvent(self, e):
        self._drag = None
        self._end_interact()

    def mouseDoubleClickEvent(self, e):
        self.preset("iso")

    def wheelEvent(self, e):
        k = 1.12 ** (e.angleDelta().y() / 120.0)
        c = e.position() - QPointF(self.width() / 2, self.height() / 2)
        self.pan = QPointF(c.x() - (c.x() - self.pan.x()) * k, c.y() - (c.y() - self.pan.y()) * k)
        self.zoom *= k
        self._start_interact()
        self._lo_timer.start(180)
        self.update()

    # ---------- рисование
    def _poly(self, pts3):
        return QPolygonF([self._P(*p) for p in pts3])

    def _text(self, p, pt, s, color, dx=0, dy=0, bold=False, size=10):
        f = QFont(p.font())
        f.setPixelSize(size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(color)
        p.drawText(QPointF(pt.x() + dx, pt.y() + dy), s)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        p.fillRect(self.rect(), pal.window().color())
        txt = pal.windowText().color()
        sub = QColor(txt)
        sub.setAlpha(150)
        if self.machine is None:
            p.setPen(sub)
            p.drawText(self.rect(), Qt.AlignCenter, "Нет данных для 3D-вида")
            p.end()
            return
        m = self.machine
        x0, y0, x1, y1 = vm.table_rect(m)
        # стол
        tbl = self._poly([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)])
        p.setPen(QPen(QColor(120, 128, 140, 170), 1))
        p.setBrush(QBrush(QColor(52, 56, 66) if pal.window().color().lightness() < 128 else QColor(196, 202, 212)))
        p.drawPolygon(tbl)
        # сетка стола
        step = vm.nice_step(max(x1 - x0, y1 - y0), 14)
        gp = QPen(QColor(150, 158, 172, 60), 1)
        p.setPen(gp)
        gx = math.ceil(x0 / step) * step
        while gx <= x1 + 1e-6:
            p.drawLine(self._P(gx, y0, 0), self._P(gx, y1, 0))
            gx += step
        gy = math.ceil(y0 / step) * step
        while gy <= y1 + 1e-6:
            p.drawLine(self._P(x0, gy, 0), self._P(x1, gy, 0))
            gy += step
        # плита: срезы снизу вверх (аффинное отображение изображения на плоскость z)
        layers = self.layers_lo if (self._busy and self.layers_lo) else self.layers
        if layers and self.sim is not None:
            s = self.sim.s * (0.5 if layers is self.layers_lo else 1.0)
            a, b, c, d, e, f = vm.sheet_affine(m, self.sw, self.sh)
            p.setRenderHint(QPainter.SmoothPixmapTransform, not self._busy)
            for z, img in layers:
                def S(u, v):
                    xs, ys = u / s, v / s
                    return self._P(a * xs + c * ys + e, b * xs + d * ys + f, z)
                p0, p1, p2 = S(0, 0), S(1, 0), S(0, 1)
                t = QTransform(p1.x() - p0.x(), p1.y() - p0.y(), p2.x() - p0.x(), p2.y() - p0.y(), p0.x(), p0.y())
                p.save()
                p.setTransform(t, False)
                p.drawImage(0, 0, img)
                p.restore()
            if self.show_paths and self.rings:
                p.setPen(QPen(QColor(40, 160, 220, 200), 1))
                for ring in self.rings:
                    q = [self._P(*vm.scene_xy(m, float(x), float(y), self.sw, self.sh), self.thick) for x, y in ring]
                    p.drawPolyline(QPolygonF(q))
        # шкалы вдоль граней стола
        self._rulers(p, m, x0, y0, x1, y1, txt, sub)
        # оси X Y Z в нуле станка
        self._axes(p, m, x0, y0, x1, y1)
        p.setPen(sub)
        self._text(p, QPointF(10, self.height() - 10), "ЛКМ — вращать · Shift+ЛКМ / СКМ / ПКМ — сдвиг · колесо — масштаб · двойной клик — сброс", sub, size=10)
        p.end()

    def _rulers(self, p, m, x0, y0, x1, y1, txt, sub):
        fx, fy = vm.flips(m)
        step = vm.nice_step(max(x1 - x0, y1 - y0), 14)
        big = step * 5 if step * 5 <= max(x1 - x0, y1 - y0) else step * 2
        tick = 0.012 * max(x1 - x0, y1 - y0)
        pen = QPen(QColor(txt.red(), txt.green(), txt.blue(), 150), 1)
        # у кромки, ближней к оператору (min Y) и левой (min X); подписи — координаты станка
        def val(v, axis):
            return v * (fx if axis == 0 else fy) if m.origin != "c" else v
        for axis in (0, 1):
            lo, hi = (x0, x1) if axis == 0 else (y0, y1)
            v = math.ceil(lo / step) * step
            while v <= hi + 1e-6:
                major = abs((v / big) - round(v / big)) < 1e-6
                L = tick * (2.0 if major else 1.0)
                if axis == 0:
                    a_, b_ = self._P(v, y0, 0), self._P(v, y0 - L, 0)
                else:
                    a_, b_ = self._P(x0, v, 0), self._P(x0 - L, v, 0)
                p.setPen(pen)
                p.drawLine(a_, b_)
                if major:
                    self._text(p, b_, f"{val(v, axis):g}", sub, dx=-12 if axis == 1 else -8, dy=14 if axis == 0 else 4, size=10)
                v += step
        # подписи размеров стола
        mid_x = self._P((x0 + x1) / 2, y1, 0)
        self._text(p, mid_x, f"X {m.table_x:g} мм", sub, dx=-30, dy=-8, size=11)
        mid_y = self._P(x1, (y0 + y1) / 2, 0)
        self._text(p, mid_y, f"Y {m.table_y:g} мм", sub, dx=10, dy=4, size=11)
        # толщина плиты — шкала по вертикали у ближнего угла листа
        if self.sim is not None:
            self._text(p, self._P(x1, y0, self.thick), f"{self.thick:g} мм", sub, dx=8, dy=0, size=10)

    def _axes(self, p, m, x0, y0, x1, y1):
        fx, fy = vm.flips(m)
        L = 0.14 * max(x1 - x0, y1 - y0)
        o = (0.0, 0.0, 0.0) if m.origin == "c" else (0.0, 0.0, 0.0)
        for (dx, dy, dz), col, name in (((fx, 0, 0), COL_X, "X"), ((0, fy, 0), COL_Y, "Y"), ((0, 0, 1), COL_Z, "Z")):
            a_ = self._P(*o)
            b_ = self._P(o[0] + dx * L, o[1] + dy * L, o[2] + dz * L)
            p.setPen(QPen(col, 2))
            p.drawLine(a_, b_)
            v = b_ - a_
            n = math.hypot(v.x(), v.y()) or 1.0
            ux, uy = v.x() / n, v.y() / n
            head = QPolygonF([b_, QPointF(b_.x() - ux * 11 - uy * 4, b_.y() - uy * 11 + ux * 4),
                              QPointF(b_.x() - ux * 11 + uy * 4, b_.y() - uy * 11 - ux * 4)])
            p.setBrush(QBrush(col))
            p.setPen(QPen(col, 1))
            p.drawPolygon(head)
            self._text(p, b_, name, col, dx=ux * 8 - 4, dy=uy * 8 + 5, bold=True, size=13)
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.setPen(QPen(QColor(60, 64, 72), 1))
        p.drawEllipse(self._P(*o), 4, 4)


class View3D(QWidget):
    """Вкладка «3D вид»: панель вида + холст; симуляция считается при показе и при изменении траекторий."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        for text, key in (("Изометрия", "iso"), ("Сверху", "top"), ("Спереди", "front"), ("Сбоку", "side")):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, k=key: self.cv.preset(k))
            bar.addWidget(b)
        self.chk_paths = QCheckBox("Траектории")
        self.chk_paths.toggled.connect(self._toggle_paths)
        bar.addWidget(self.chk_paths)
        b_re = QPushButton("Пересчитать")
        b_re.clicked.connect(lambda: self.rebuild(force=True))
        bar.addWidget(b_re)
        bar.addStretch(1)
        self.lb = QLabel("")
        bar.addWidget(self.lb)
        lay.addLayout(bar)
        self.cv = Canvas3D()
        lay.addWidget(self.cv, 1)
        self._data = None
        self._sig = None
        self._built = None

    def set_data(self, machine, sw: float, sh: float, thick: float, paths: list):
        sw, sh, thick = float(sw), float(sh), float(thick)
        sig = (machine.to_dict().__repr__() if machine else "", round(sw, 2), round(sh, 2), round(thick, 2),
               tuple((p.loop.id, p.tool.number, p.tool.diameter, p.op, p.depth_value, p.side, p.climb, p.enabled, p.start_xy,
                      p.thickness, p.plunge, round(float(p.loop.pts[:, 0].sum()), 2)) for p in paths))
        self._data = (machine, sw, sh, thick, list(paths))
        self._sig = sig
        self.cv.machine, self.cv.sw, self.cv.sh, self.cv.thick = machine, sw, sh, thick
        if self.isVisible():
            self.rebuild()
        else:
            self.cv.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.rebuild()
        self.cv.fit()

    def _toggle_paths(self, on: bool):
        self.cv.show_paths = on
        self.cv.update()

    def rebuild(self, force: bool = False):
        if self._data is None or (not force and self._built == self._sig):
            return
        machine, sw, sh, thick, paths = self._data
        if machine is None or sw <= 0 or sh <= 0:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            t0 = time.time()
            r = simmod.simulate(sw, sh, max(thick, 1.0), paths)
            tex = _wood(*r.h.shape)
            levels = simmod.slice_levels(r, step_mm=max(1.0, thick / 14.0))
            layers = [(z, _layer_image(r.h, tex, z, r.thickness, i == 0)) for i, z in enumerate(levels)]
            lo_h, lo_tex = r.h[::2, ::2], tex[::2, ::2]
            lo = [(z, _layer_image(lo_h, lo_tex, z, r.thickness, i == 0)) for i, z in enumerate(levels)]
            self.cv.sim, self.cv.layers, self.cv.layers_lo = r, layers, lo
            self.cv.rings = []
            for pth in paths:
                if pth.enabled:
                    self.cv.rings += [q for q in (pth.contours(None) or [])]
            self._built = self._sig
            self.lb.setText(f"Плита {sw:g}×{sh:g}×{thick:g} мм · траекторий {sum(1 for x in paths if x.enabled)} · расчёт {time.time() - t0:.1f} с")
        finally:
            QApplication.restoreOverrideCursor()
        self.cv.update()
