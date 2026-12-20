"""3D-вид ЧПУ: стол станка, плита-тело (многоугольники: верхняя грань, стенки резов, дно выборок), оси X Y Z и шкалы.
Модель строится в cam/solid.py: объём плиты минус пятно контакта фрезы по траекториям.
Рисуется QPainter'ом (ортографическая аксонометрия), без OpenGL: работает везде. Вращение — как в 3ds Max."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QApplication, QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..cam import solid as solidmod
from ..cam import view3d_math as vm
from ..cam.measure import Snap3D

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


from ..cam.relief import quad_normals  # noqa: E402


class Canvas3D(QWidget):
    measure_off = Signal()                     # Esc в режиме рулетки

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.meas = False                 # режим «Рулетка»
        self.m_pts: list = []             # зафиксированные точки замера (x, y, z сцены)
        self.m_hover = None               # (xyz, вид привязки) под курсором
        self.snap3 = None                 # cam.measure.Snap3D
        self.machine = None
        self.sw = self.sh = 0.0
        self.thick = 16.0
        self.az, self.el = 35.0, 30.0
        self.zoom = 0.2
        self.pan = QPointF(0, 0)
        self.solid = None                 # cam.solid.Solid
        self.prep = {}                    # {"hi"/"lo": подготовленная геометрия в координатах сцены}
        self.tex = None                   # QImage текстуры верхней грани
        self.tex_s = 1.0                  # пикселей текстуры на мм листа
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

    def set_measure(self, on: bool):
        self.meas = bool(on)
        self.m_pts, self.m_hover = [], None
        self.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.setFocus()
        self.update()

    def _unproj(self, sx: float, sy: float, Z: float):
        a, e = math.radians(self.az), math.radians(self.el)
        se, ce = math.sin(e), math.cos(e)
        if se < 0.05:
            return None
        xr = (sx - self.width() / 2 - self.pan.x()) / self.zoom
        sv = -(sy - self.height() / 2 - self.pan.y()) / self.zoom
        yr = (sv - Z * ce) / se
        ca, sa = math.cos(a), math.sin(a)
        return xr * ca + yr * sa, -xr * sa + yr * ca, yr

    def _pick_at(self, pos):
        if self.snap3 is None:
            return None
        return self.snap3.pick(pos.x(), pos.y(), self._proj, self._unproj, 12.0)

    def keyPressEvent(self, e):
        if self.meas and e.key() == Qt.Key_Escape:
            self.m_pts, self.m_hover = [], None
            self.update()
            self.measure_off.emit()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if self.meas and e.button() == Qt.LeftButton and not (e.modifiers() & Qt.AltModifier):
            r = self._pick_at(e.position())
            if r is not None:
                if len(self.m_pts) >= 2:
                    self.m_pts = []
                self.m_pts.append(tuple(float(v) for v in r[0]))
            self.update()
            return
        self._drag = (e.button(), e.position())
        self._start_interact()

    def mouseMoveEvent(self, e):
        if not self._drag:
            if self.meas:
                self.m_hover = self._pick_at(e.position())
                self.update()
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
        # плита-тело
        if self.solid is not None and self.prep:
            self._paint_solid_cached(p, m)
            if self.show_paths and self.rings:
                p.setPen(QPen(QColor(40, 160, 220, 200), 1))
                for ring in self.rings:
                    q = [self._P(*vm.scene_xy(m, float(x), float(y), self.sw, self.sh), self.thick) for x, y in ring]
                    p.drawPolyline(QPolygonF(q))
        # шкалы вдоль граней стола
        self._rulers(p, m, x0, y0, x1, y1, txt, sub)
        if self.meas:
            self._paint_measure(p)
        # оси X Y Z в нуле станка
        self._axes(p, m, x0, y0, x1, y1)
        p.setPen(sub)
        self._text(p, QPointF(10, self.height() - 10), "ЛКМ — вращать · Shift+ЛКМ / СКМ / ПКМ — сдвиг · колесо — масштаб · двойной клик — сброс", sub, size=10)
        p.end()

    # ---------- тело плиты
    def _paint_measure(self, p):
        col = QColor(255, 220, 80)
        pts = list(self.m_pts)
        hov = self.m_hover
        end = None
        if len(pts) == 1 and hov is not None:
            end = tuple(float(v) for v in hov[0])
        elif len(pts) == 2:
            end = pts[1]
        if pts and end is not None:
            a, b = self._P(*pts[0]), self._P(*end)
            p.setPen(QPen(col, 1.6, Qt.DashLine))
            p.drawLine(a, b)
            d = [end[i] - pts[0][i] for i in range(3)]
            L = math.sqrt(sum(v * v for v in d))
            label = f"{L:.2f} мм    ΔX {abs(d[0]):.2f}   ΔY {abs(d[1]):.2f}   ΔZ {abs(d[2]):.2f}"
            mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2 - 12)
            f = p.font()
            f.setPointSize(10)
            f.setBold(True)
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(label) + 12
            r = QRectF(mid.x() - w / 2, mid.y() - 16, w, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 22, 28, 210))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(col)
            p.drawText(r, Qt.AlignCenter, label)
        for q in pts:
            c = self._P(*q)
            p.setPen(QPen(QColor(20, 22, 28), 1))
            p.setBrush(col)
            p.drawEllipse(c, 5, 5)
        if hov is not None:
            c = self._P(*hov[0])
            kind = hov[1]
            mc = {"вершина": QColor(90, 230, 110), "середина ребра": QColor(90, 200, 255), "ребро": QColor(255, 150, 60),
                  "поверхность": QColor(230, 230, 230)}.get(kind, col)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(mc, 2))
            if kind == "вершина":
                p.drawRect(QRectF(c.x() - 6, c.y() - 6, 12, 12))
            elif kind == "поверхность":
                p.drawLine(QPointF(c.x() - 7, c.y()), QPointF(c.x() + 7, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - 7), QPointF(c.x(), c.y() + 7))
            else:
                p.drawEllipse(c, 6, 6)
            f = p.font()
            f.setPointSize(9)
            f.setBold(False)
            p.setFont(f)
            p.setPen(mc)
            p.drawText(QPointF(c.x() + 10, c.y() - 8), kind)

    def set_solid(self, sol, tex: QImage, tex_s: float):
        """Готовит геометрию тела для рисования: два уровня детализации, всё в координатах сцены."""
        self.solid, self.tex, self.tex_s = sol, tex, tex_s
        m = self.machine
        a, b, c, d, e, f = vm.sheet_affine(m, sol.width, sol.height)
        M = np.array([[a, c], [b, d]], float)
        off = np.array([e, f], float)

        def to_scene(q):
            return q @ M.T + off

        def scene_walls(w):
            S0, S1, N, top = w
            if not len(S0):
                z = np.zeros((0, 2))
                return z, z, z, np.zeros(0)
            return to_scene(S0), to_scene(S1), N @ M.T, top

        rect = np.array([[0, 0], [0, sol.height], [sol.width, sol.height], [sol.width, 0]], float)   # по часовой: воздух снаружи слева
        self.prep = {}
        for name, tol in (("hi", 0.0), ("lo", 0.5)):
            lv, lvl = [], []
            for L in sol.levels:
                loops = [solidmod.simplify_loop(q, tol) if tol > 0 else q for q in L.loops]
                lvl.append((L.z, loops))
            floors = [L.floor for L in sol.levels]
            walls = solidmod.level_walls(lvl, sol.thickness)
            for (z, loops), w in zip(lvl, walls):
                lv.append({"z": z, "loops": [to_scene(q) for q in loops], "segs": scene_walls(w), "floor": floors[len(lv)]})
            rw = solidmod.level_walls([(0.0, [rect])], sol.thickness)[0]
            self.prep[name] = {"levels": lv, "rect": to_scene(rect), "rect_segs": scene_walls(rw)}
        self.rel = None
        self._cache = None
        lod = getattr(sol, "rlod", None)
        if lod:
            self.rel = {"g": getattr(getattr(sol, "relief", None), "g", 1.0)}
            for k, rq in lod.items():
                if rq is not None and len(rq):
                    Q = np.array(rq, float)
                    xy = to_scene(Q[:, :, :2].reshape(-1, 2)).reshape(-1, 4, 2)
                    Q = np.concatenate([xy, Q[:, :, 2:3]], axis=2)
                    self.rel[k] = {"Q": Q, "N": quad_normals(Q)}
        hi = self.prep["hi"]
        self.snap3 = Snap3D([(lv["z"], lv["loops"]) for lv in hi["levels"]], hi["rect"], sol.thickness)
        self.m_pts, self.m_hover = [], None
        self.update()

    def _proj(self, X, Y, Z):
        a, e = math.radians(self.az), math.radians(self.el)
        ca, sa, ce, se = math.cos(a), math.sin(a), math.cos(e), math.sin(e)
        xr = X * ca - Y * sa
        yr = X * sa + Y * ca
        sy = Z * ce + yr * se
        return self.width() / 2 + self.pan.x() + xr * self.zoom, self.height() / 2 + self.pan.y() - sy * self.zoom, yr

    def _tex_brush(self, z: float, dark: int = 0):
        """Текстура плиты, наложенная на горизонтальную плоскость высоты z (аффинно)."""
        m, s = self.machine, self.tex_s
        a, b, c, d, e, f = vm.sheet_affine(m, self.sw, self.sh)
        def S(u, v):
            xs, ys = u / s, v / s
            return self._P(a * xs + c * ys + e, b * xs + d * ys + f, z)
        p0, p1, p2 = S(0, 0), S(1, 0), S(0, 1)
        br = QBrush(self.tex)
        br.setTransform(QTransform(p1.x() - p0.x(), p1.y() - p0.y(), p2.x() - p0.x(), p2.y() - p0.y(), p0.x(), p0.y()))
        return br

    def _path(self, loops_scene, z):
        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)
        for q in loops_scene:
            if len(q) < 3:
                continue
            sx, sy, _ = self._proj(q[:, 0], q[:, 1], z)
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in zip(sx.tolist(), sy.tolist())]))
            path.closeSubpath()
        return path

    def _walls(self, p, seg, z0, z1, busy):
        S0, S1, N = seg[:3]
        Zt = seg[3] if len(seg) > 3 else None
        if len(S0) == 0 or (Zt is None and z1 - z0 < 1e-6):
            return
        a, e = math.radians(self.az), math.radians(self.el)
        ca, sa, ce = math.cos(a), math.sin(a), math.cos(e)
        nyr = N[:, 0] * sa + N[:, 1] * ca
        vis = (-nyr * ce) > 1e-3
        if Zt is not None:
            vis &= (Zt - z0) > 1e-6                                   # у стенки есть высота (отверстие в выборке — только до дна выборки)
        if not vis.any():
            return
        idx = np.nonzero(vis)[0]
        z1 = Zt[idx] if Zt is not None else z1
        x0, y0 = S0[idx, 0], S0[idx, 1]
        x1, y1 = S1[idx, 0], S1[idx, 1]
        ax, ay, yra = self._proj(x0, y0, z0)
        bx, by, yrb = self._proj(x1, y1, z0)
        cx, cy, _ = self._proj(x1, y1, z1)
        dx, dy, _ = self._proj(x0, y0, z1)
        W, H = self.width(), self.height()
        xs = np.stack([ax, bx, cx, dx])
        ys = np.stack([ay, by, cy, dy])
        on = (xs.max(0) > -20) & (xs.min(0) < W + 20) & (ys.max(0) > -20) & (ys.min(0) < H + 20)
        if not on.any():
            return
        k = np.nonzero(on)[0]
        order = k[np.argsort(-(yra[k] + yrb[k]))]                               # дальние — первыми
        light = np.clip(-nyr[idx], 0.0, 1.0)
        bins = np.minimum((light * 15.99).astype(int), 15)
        base = (176, 134, 82)
        cols = []
        for q in range(16):
            sh = 0.38 + 0.62 * (q + 0.5) / 16.0
            cols.append(QColor(int(base[0] * sh), int(base[1] * sh), int(base[2] * sh)))
        last = -1
        for j in order.tolist():
            q = int(bins[j])
            if q != last:
                p.setBrush(QBrush(cols[q]))
                p.setPen(QPen(cols[q], 0.8))
                last = q
            p.drawPolygon(QPolygonF([QPointF(ax[j], ay[j]), QPointF(bx[j], by[j]), QPointF(cx[j], cy[j]), QPointF(dx[j], dy[j])]))

    def _paint_solid_cached(self, p, m):
        """В покое тело рисуется в картинку один раз — наведение мыши, рулетка и т.п. не пересчитывают сотни тысяч граней."""
        if self._busy:
            self._paint_solid(p, m)
            return
        dpr = self.devicePixelRatioF()
        key = (round(self.az, 3), round(self.el, 3), round(self.zoom, 6), round(self.pan.x(), 2), round(self.pan.y(), 2),
               self.width(), self.height(), dpr, id(self.solid))
        c = getattr(self, "_cache", None)
        if c is None or c[0] != key:
            pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            pp = QPainter(pm)
            self._paint_solid(pp, m)
            pp.end()
            self._cache = c = (key, pm)
        p.drawPixmap(0, 0, c[1])

    def _paint_solid(self, p, m):
        sol = self.solid
        T = sol.thickness
        busy = self._busy
        pr = self.prep["lo" if busy else "hi"]
        p.setRenderHint(QPainter.Antialiasing, not busy)
        p.setRenderHint(QPainter.SmoothPixmapTransform, not busy)
        # боковые грани листа
        self._walls(p, pr["rect_segs"], 0.0, T, busy)
        self._paint_relief(p, busy)                                            # до стенок и верхней грани: они закрывают ступенчатый край сетки у борта
        prev = None
        for lv in pr["levels"]:
            z = lv["z"]
            if z > 0.01 and lv.get("floor", True):                            # дно выборки: область уровня минус более глубокие
                path = self._path(lv["loops"] + (prev["loops"] if prev else []), z)
                p.setPen(Qt.NoPen)
                p.setBrush(self._tex_brush(z))
                p.drawPath(path)
                step = abs(z - prev["z"]) if prev else 9.0
                p.setBrush(QColor(0, 0, 0, 70 if step >= 0.6 else 16))       # частые ступеньки профиля — почти без затемнения: выглядят гладким скосом
                p.drawPath(path)
            self._walls(p, lv["segs"], z, T, busy)
            prev = lv
        top_loops = [pr["rect"]] + (pr["levels"][-1]["loops"] if pr["levels"] else [])
        path = self._path(top_loops, T)
        p.setPen(Qt.NoPen)
        p.setBrush(self._tex_brush(T))
        p.drawPath(path)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(60, 42, 24, 150), 1))
        p.drawPath(path)

    def _paint_relief(self, p, busy):
        """Гладкий рельеф фасонных фрез: сетка граней, дальние — первыми, затенение по нормали."""
        R = getattr(self, "rel", None)
        if not R:
            return
        want = 16 if busy else 1
        for k in (1, 2, 4, 8, 16):                                    # самая подробная версия, у которой грань на экране ≥ ~1,5 px
            if k >= want and R["g"] * k * self.zoom >= 1.5:
                want = k
                break
        else:
            want = 16
        have = [k for k in (1, 2, 4, 8, 16) if k in R and k >= want] or [k for k in (16, 8, 4, 2, 1) if k in R]
        if not have:
            return
        R = R[have[0]]
        Q, N = R["Q"], R["N"]
        idx = np.arange(len(Q))
        X, Y, yr = self._proj(Q[idx, :, 0], Q[idx, :, 1], Q[idx, :, 2])
        W, H = self.width(), self.height()
        on = (X.max(1) > -20) & (X.min(1) < W + 20) & (Y.max(1) > -20) & (Y.min(1) < H + 20)
        idx, X, Y, yr = idx[on], X[on], Y[on], yr[on]
        if not len(idx):
            return
        order = np.argsort(-yr.mean(1))
        a, e = math.radians(self.az), math.radians(self.el)          # свет от камеры (как у стенок)
        V = np.array([-math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)])
        Ni = N[idx]
        d = np.clip(0.65 * np.abs(Ni @ V) + 0.35 * Ni[:, 2], 0.0, 1.0)
        bins = np.minimum((d * 23.99).astype(int), 23)
        base = (176, 134, 82)
        cols = []
        for q in range(24):
            sh = 0.42 + 0.62 * (q + 0.5) / 24.0
            cols.append(QColor(*[min(255, int(c * sh)) for c in base]))
        p.setRenderHint(QPainter.Antialiasing, False)
        last = -1
        for j in order.tolist():
            q = int(bins[j])
            if q != last:
                p.setBrush(QBrush(cols[q]))
                p.setPen(QPen(cols[q], 0.8))
                last = q
            p.drawPolygon(QPolygonF([QPointF(X[j, k], Y[j, k]) for k in range(4)]))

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
        if self.solid is not None:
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
        from .sketch_icons import iconize as _sk_icon
        self.btn_meas = QPushButton(" Рулетка")
        _sk_icon(self.btn_meas, "measure", 20)
        self.btn_meas.setCheckable(True)
        self.btn_meas.setToolTip("Рулетка: наведите курсор — точка липнет к вершине, середине ребра, ребру и поверхности (как в 3ds Max); "
                                 "кликните первую точку, ведите ко второй — между ними пунктир и размер; второй клик фиксирует.\n"
                                 "Alt+ЛКМ — вращать, пока включена рулетка. Esc — сбросить замер.")
        self.btn_meas.toggled.connect(lambda on: self.cv.set_measure(on))
        bar.addWidget(self.btn_meas)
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
        self.cv.measure_off.connect(lambda: self.btn_meas.setChecked(False))
        lay.addWidget(self.cv, 1)
        self._data = None
        self._sig = None
        self._built = None

    def set_data(self, machine, sw: float, sh: float, thick: float, paths: list):
        sw, sh, thick = float(sw), float(sh), float(thick)
        sig = (machine.to_dict().__repr__() if machine else "", round(sw, 2), round(sh, 2), round(thick, 2),
               tuple((p.loop.id, p.tool.number, p.tool.diameter, p.op, p.depth_value, p.side, p.climb, p.enabled, p.start_xy,
                      p.thickness, p.plunge, round(float(p.loop.pts[:, 0].sum()), 2), p.tool.kind, p.tool.axis_r, p.tool.angle, p.tool.arc_r, p.tool.inner_d,
                      p.allowance, p.single_pass) for p in paths))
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
            sol = solidmod.build_solid(sw, sh, max(thick, 1.0), paths)
            ts = min(1.0, 2400.0 / max(sw, sh))
            tex = _wood(max(1, int(sh * ts)), max(1, int(sw * ts)))
            timg = QImage(np.ascontiguousarray(tex).data, tex.shape[1], tex.shape[0], tex.shape[1] * 3, QImage.Format_RGB888).copy()
            self.cv.set_solid(sol, timg, ts)
            self.cv.rings = []
            for pth in paths:
                if pth.enabled:
                    self.cv.rings += [q for q in (pth.contours(None) or [])]
            self._built = self._sig
            self.lb.setText(f"Плита {sw:g}×{sh:g}×{thick:g} мм · траекторий {sum(1 for x in paths if x.enabled)} · модель {time.time() - t0:.1f} с · {sol.stats()}")
        finally:
            QApplication.restoreOverrideCursor()
        self.cv.update()
