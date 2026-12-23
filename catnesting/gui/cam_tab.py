"""Вкладка «ЧПУ»: станок, фрезы, режимы создания траекторий, список траекторий. Этап 1 (каркас)."""
from __future__ import annotations

import os

import numpy as np

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QTreeWidget, QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QRadioButton, QScrollArea, QHeaderView, QSpinBox, QTabBar, QVBoxLayout, QWidget)

from ..cam.machine import ORIENT, ORIGINS, Z_REFS, load_machines
from ..cam.tools import KINDS, MAT_GROUPS, PLUNGE, PROFILE_KINDS, READY_KINDS, Tool, load_groups, load_tools, save_groups, save_tools
from ..cam.preflight import check as preflight_check, format_issues, problem_set
from ..cam.paths import ORDERS, detach_part, OPS, order_loops, PLUNGE_NAME, PLUNGE_SYMBOL, SIDES, CamPath, default_path, extract_loops, path_warnings, paths_program, sheet_signature
from .path_view import PathView
from .widgets import Section
from .sketch_icons import iconize as _iconize


def kind_pixmap(kind: str, size: int = 56) -> QPixmap:
    """Схематичная картинка фрезы по типу — для понимания человеком (фасонные позже рисуются по контуру)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    k = size / 56.0
    steel, dark, acc = QColor(170, 176, 186), QColor(70, 76, 86), QColor(255, 122, 26)
    p.setPen(QPen(dark, 1.2 * k))
    p.setBrush(steel)
    p.drawRect(QRectF(21 * k, 2 * k, 14 * k, 18 * k))                    # хвостовик
    body = QRectF(18 * k, 20 * k, 20 * k, 32 * k)
    if kind in PROFILE_KINDS:
        gold = QColor(214, 170, 60)
        p.setBrush(gold)
        if kind == "v_bit":
            pts = [(14, 20), (42, 20), (28, 52)]
        elif kind == "ball":
            pts = [(18, 20), (38, 20), (38, 36), (35, 45), (28, 50), (21, 45), (18, 36)]
        else:                                                           # фасонная с дугой: пояс и вогнутая «юбка» над направляющей
            pts = [(14, 20), (42, 20), (42, 30), (38, 38), (33, 41), (31, 52), (25, 52), (23, 41), (18, 38), (14, 30)]
        p.drawPolygon(QPolygonF([QPointF(x * k, y * k) for x, y in pts]))
        p.end()
        return pm
    if kind in ("profile", "combo", "custom"):
        p.setBrush(QColor(110, 118, 130))
        if kind == "profile":
            p.drawPolygon(QPolygonF([QPointF(x * k, y * k) for x, y in
                                     [(20, 20), (36, 20), (40, 30), (34, 38), (40, 46), (30, 53), (22, 46), (28, 38), (16, 30)]]))
        elif kind == "combo":
            p.drawRect(QRectF(18 * k, 20 * k, 20 * k, 16 * k))
            p.setBrush(acc)
            p.drawPolygon(QPolygonF([QPointF(x * k, y * k) for x, y in [(18, 36), (38, 36), (34, 52), (22, 52)]]))
        else:
            p.setPen(QPen(acc, 2 * k, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(body, 4 * k, 4 * k)
            p.setPen(QPen(acc, 1))
            f = p.font()
            f.setPixelSize(int(20 * k))
            p.setFont(f)
            p.drawText(body, Qt.AlignCenter, "?")
        p.end()
        return pm
    p.setBrush(QColor(110, 118, 130) if kind != "diamond_corn" else QColor(95, 98, 104))
    p.drawRoundedRect(body, 3 * k, 3 * k)
    p.setPen(QPen(acc if kind != "diamond_corn" else QColor(235, 235, 235), 1.6 * k))
    if kind == "straight":
        for x in (24, 30, 36):
            p.drawLine(QPointF(x * k, 22 * k), QPointF(x * k, 50 * k))
    elif kind in ("spiral_up", "spiral_down"):
        d = 1 if kind == "spiral_up" else -1
        for y in range(24, 52, 7):
            p.drawLine(QPointF(19 * k, (y + 5 * d) * k), QPointF(37 * k, (y - 5 * d) * k))
    elif kind == "compression":
        for y in range(24, 38, 7):
            p.drawLine(QPointF(19 * k, (y + 5) * k), QPointF(37 * k, (y - 5) * k))
        for y in range(38, 52, 7):
            p.drawLine(QPointF(19 * k, (y - 5) * k), QPointF(37 * k, (y + 5) * k))
        p.setPen(QPen(acc, 1 * k, Qt.DotLine))
        p.drawLine(QPointF(18 * k, 36 * k), QPointF(38 * k, 36 * k))
    elif kind == "diamond_corn":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(225, 225, 225))
        for r in range(7):
            for c in range(4):
                p.drawEllipse(QPointF((22.5 + c * 4.3 + (2.1 if r % 2 else 0)) * k, (24 + r * 4) * k), 1.1 * k, 1.1 * k)
    p.end()
    return pm


def profile_pixmap(profile, size: int = 56) -> QPixmap:
    """Сечение своей фрезы: профиль (ρ, h) зеркально по оси, кончик внизу."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if len(profile) >= 2:
        R = max(float(r) for r, _h in profile) or 1.0
        H = max(float(h) for _r, h in profile) or 1.0
        k = 0.8 * size / max(2 * R, H)
        cx, base = size / 2.0, size * 0.92
        right = [QPointF(cx + r * k, base - h * k) for r, h in profile]
        left = [QPointF(cx - r * k, base - h * k) for r, h in reversed(profile)]
        p.setPen(QPen(QColor(70, 76, 86), 1.2))
        p.setBrush(QColor(214, 170, 60))
        p.drawPolygon(QPolygonF(left + right))
    p.end()
    return pm


def image_pixmap(b64: str, size: int):
    """Картинка фрезы из base64 PNG → QPixmap size×size (по центру, с сохранением пропорций); None если нет/битая."""
    if not b64:
        return None
    import base64
    pm = QPixmap()
    try:
        ok = pm.loadFromData(base64.b64decode(b64))
    except Exception:  # noqa: BLE001
        return None
    if not ok or pm.isNull():
        return None
    return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def encode_image(path: str, side: int = 256) -> str:
    """Файл картинки → base64 PNG, уменьшенный до side px по длинной стороне."""
    import base64
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    pm = QPixmap(path)
    if pm.isNull():
        raise ValueError("Не удалось открыть картинку.")
    if max(pm.width(), pm.height()) > side:
        pm = pm.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    pm.save(buf, "PNG")
    return base64.b64encode(bytes(ba)).decode("ascii")


def kind_icon(kind: str, size: int = 40, profile=None, image: str = "") -> QIcon:
    pm = image_pixmap(image, size)
    if pm is not None:
        return QIcon(pm)
    if kind == "custom" and profile:
        return QIcon(profile_pixmap(profile, size))
    return QIcon(kind_pixmap(kind, size))


class GroupsDialog(QDialog):
    """Редактор групп фрез: добавить, переименовать, удалить (фрезы удалённой группы переходят в «Концевые»)."""

    def __init__(self, groups: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Группы фрез")
        self.setMinimumWidth(320)
        self.groups = list(groups)
        lay = QVBoxLayout(self)
        self.lst = QListWidget()
        lay.addWidget(self.lst)
        row = QHBoxLayout()
        for text, fn in (("Добавить", self._add), ("Переименовать", self._ren), ("Удалить", self._del)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.renames: dict[str, str] = {}
        self._fill()

    def _fill(self):
        self.lst.clear()
        self.lst.addItems(self.groups)

    def _add(self):
        from PySide6.QtWidgets import QInputDialog
        n, ok = QInputDialog.getText(self, "Новая группа", "Название:")
        if ok and n.strip() and n.strip() not in self.groups:
            self.groups.append(n.strip())
            self._fill()

    def _ren(self):
        from PySide6.QtWidgets import QInputDialog
        i = self.lst.currentRow()
        if i < 0:
            return
        old = self.groups[i]
        n, ok = QInputDialog.getText(self, "Переименовать", "Название:", text=old)
        if ok and n.strip() and n.strip() != old and n.strip() not in self.groups:
            self.groups[i] = n.strip()
            self.renames[old] = n.strip()
            self._fill()

    def _del(self):
        i = self.lst.currentRow()
        if i >= 0 and len(self.groups) > 1:
            del self.groups[i]
            self._fill()


def _d(lo, hi, val, dec=1, suffix=" мм", step=1.0):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class ToolDialog(QDialog):
    """Создание / правка фрезы: все параметры из ТЗ. Подачи — в м/мин."""

    def __init__(self, tool: Tool, groups: list[str], machines: list[str], parent=None, v_only: bool = False):
        super().__init__(parent)
        self.v_only = v_only
        self.setWindowTitle("V-образная фреза" if v_only else "Фреза")
        self.setMinimumWidth(440)
        t = tool
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(t.name)
        self.group = QComboBox()
        self.group.setEditable(True)
        self.group.addItems(groups)
        self.group.setCurrentText(t.group)
        self.kind = QComboBox()
        for k, v in KINDS.items():
            if k in ("roundover", "profile", "combo") and k != t.kind:      # устаревшие/недоделанные типы не предлагаем: фасонные — только из DXF
                continue
            self.kind.addItem(v, k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(t.kind)))
        self.machine = QComboBox()
        self.machine.addItem("— любой станок —", "")
        for m in machines:
            self.machine.addItem(m, m)
        self.machine.setCurrentIndex(max(0, self.machine.findData(t.machine)))
        self.pic = QLabel()
        self.pic.setFixedSize(64, 64)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.dia = _d(0.1, 100, t.diameter, 2)
        self.cutlen = _d(1, 200, t.cut_length)
        self.stepz = _d(0.1, 100, t.step_z)
        self.stepover = _d(0.1, 100, t.step_over)
        self.extra = _d(0, 5, t.extra_depth, 2, " мм", 0.1)
        self.num = QSpinBox()
        self.num.setRange(1, 99)
        self.num.setValue(t.number)
        self.rpm = QSpinBox()
        self.rpm.setRange(0, 60000)
        self.rpm.setSingleStep(500)
        self.rpm.setSuffix(" об/мин")
        self.rpm.setValue(int(t.rpm))
        self.feed = _d(0, 60, t.feed / 1000.0, 2, " м/мин", 0.5)
        self.pfeed = _d(0, 60, t.plunge_feed / 1000.0, 2, " м/мин", 0.5)
        self.plunge = QComboBox()
        for k, v in PLUNGE.items():
            self.plunge.addItem(v, k)
        self.plunge.setCurrentIndex(max(0, self.plunge.findData(t.plunge)))
        self.first = PassRow(t.first_pass, False, "Глубина первого прохода: аккуратный заход на малую глубину. В траектории можно переопределить.")
        self.last_t = PassRow(t.last_pass, False, "Толщина последнего (чистового) прохода. В траектории можно переопределить.")
        self.angle = _d(1, 90, t.ramp_angle, 0, " °")
        self.angle.setToolTip("Угол входа в материал. 90° — прямой вход вертикально, без зигзага. Меньше — наклонный вход вдоль контура:\n"
                              "чем меньше угол, тем длиннее путь на каждую глубину. На малых контурах (отверстия) вход идёт спиралью.")
        self.ramp_len = _d(1, 500, getattr(t, "ramp_len", 10.0), 0, " мм")
        self.ramp_len.setToolTip("Длина участка контура, вдоль которого фреза входит зигзагом (вперёд-назад).")
        self.angle_v = _d(1, 179, t.angle, 1, " °")
        self.angle_v.setToolTip("Полный угол при вершине V-образной фрезы (90° — классическая фаска 45° с каждой стороны).")
        self.tip_w = _d(0, 200, getattr(t, "tip_w", 0.0), 2, " мм", 0.1)
        self.tip_w.setToolTip("Ширина плоского кончика V-фрезы (0 — острый). Влияет на ширину дна и на предельную глубину гравировки.")
        self.arc_r = _d(0.1, 100, t.arc_r, 2)
        self.inner_d = _d(0.1, 100, t.inner_d, 2)
        self.inner_d.setToolTip("Диаметр направляющей части у кончика фасонной фрезы.")
        self.rel = _d(-100, 100, t.rel_offset, 2, " мм", 0.1)
        self.rel.setToolTip("Относительное смещение оси фрезы от кромки детали по горизонтали. Ось = радиус (D/2) + смещение + припуск траектории.\n"
                            "Например, у фрезы D22 с концевиком 7,8 мм смещение −7,8 ставит концевик ровно на кромку — припуск каждый раз вводить не нужно.")
        self._profile = [list(map(float, q)) for q in (t.profile or [])]
        self._src = [list(map(float, q)) for q in (getattr(t, "profile_src", None) or [])]
        self._shank = float(getattr(t, "shank_d", 0.0) or 0.0)
        self._total = float(getattr(t, "total_len", 0.0) or 0.0)
        self.btn_draw = QPushButton("Редактор профиля… (рисование и импорт DXF)")
        self.btn_draw.setToolTip("Редактор сечения режущей части: точки на сетке, дуги, предпросмотр силуэта, результата реза и объёма.")
        self.btn_draw.clicked.connect(self._draw_profile)
        self.lb_prof = QLabel()
        self.edge_ref = QComboBox()
        self.edge_ref.addItem("авто (V — по поверхности, остальные — от макс. диаметра)", "")
        self.edge_ref.addItem("от края реза на поверхности (зависит от глубины)", "surface")
        self.edge_ref.addItem("от наибольшего диаметра фрезы", "max")
        self.edge_ref.setCurrentIndex(max(0, self.edge_ref.findData(getattr(t, "edge_ref", ""))))
        self.edge_ref.setToolTip("От чего считается отступ (припуск) от вектора.\nПо поверхности: припуск 60 мм = ровно 60 мм от вектора до края реза на поверхности при любой глубине "
                                 "(глубже — ось дальше от вектора). Нужно для V-образных, в т.ч. V-профиля из DXF.\nОт наибольшего диаметра: ось = D/2 + смещение + припуск.")
        self.edge_ref.currentIndexChanged.connect(self._calc_labels)
        self.rel_inner = QCheckBox("считать от внутреннего диаметра")
        self.rel_inner.setChecked(bool(t.rel_inner))
        self.lb_fin = QLabel()
        self.lb_calc = QLabel()
        for w in (self.dia, self.angle_v, self.tip_w, self.cutlen, self.arc_r, self.inner_d, self.rel):
            w.valueChanged.connect(self._calc_labels)
        self.rel_inner.toggled.connect(self._calc_labels)
        self.cw = QComboBox()
        self.cw.addItems(["Встречное", "Попутное"])
        self.cw.setToolTip("Встречное / попутное фрезерование. Это же значение берётся при создании траекторий, если там выбрано «Как в настройках фрезы».\n"
                           "Попутное: внешний контур идёт против часовой стрелки, отверстие — по часовой (при шпинделе по часовой). Встречное — наоборот.")
        self.cw.setCurrentIndex(1 if t.clockwise else 0)
        f.addRow("Станок", self.machine)
        f.addRow("Название", self.name)
        f.addRow("Тип фрез", self.group)
        f.addRow("Конструкция", self.kind)
        self._image = str(getattr(t, "image", "") or "")
        self.btn_img = QPushButton("Картинка фрезы…")
        self.btn_img.setToolTip("Фото или рисунок фрезы (png/jpg): показывается в окне фрезы и в списке фрез.")
        self.btn_img.clicked.connect(self._pick_image)
        self.btn_img_clear = QPushButton("Убрать")
        self.btn_img_clear.clicked.connect(self._clear_image)
        rowp = QHBoxLayout()
        rowp.addWidget(self.pic)
        colp = QVBoxLayout()
        colp.addWidget(self.btn_img)
        colp.addWidget(self.btn_img_clear)
        rowp.addLayout(colp)
        rowp.addStretch(1)
        f.addRow("", rowp)
        self.lb_ready = QLabel("Этот тип пока не рабочий: параметры сохраняются, траектории по нему не строятся.")
        self.lb_ready.setWordWrap(True)
        f.addRow(self.lb_ready)
        f.addRow("Профиль", self.btn_draw)
        f.addRow("", self.lb_prof)
        f.addRow("Диаметр", self.dia)
        f.addRow("Рабочая длина", self.cutlen)
        f.addRow("Угол при вершине (A)", self.angle_v)
        f.addRow("Ширина плоского кончика", self.tip_w)
        f.addRow("Радиус дуги (R)", self.arc_r)
        f.addRow("Внутренний диаметр (d)", self.inner_d)
        f.addRow("Относительное смещение", self.rel)
        f.addRow("", self.rel_inner)
        f.addRow("Отсчёт отступа", self.edge_ref)
        f.addRow("Финишное смещение оси", self.lb_fin)
        f.addRow("Высота профиля", self.lb_calc)
        f.addRow("Глубина за проход", self.stepz)
        f.addRow("Шаг выборки (площадь)", self.stepover)
        f.addRow("Доп. глубина (16 → 16,2)", self.extra)
        f.addRow("Номер инструмента", self.num)
        f.addRow("Обороты шпинделя", self.rpm)
        f.addRow("Подача резания", self.feed)
        f.addRow("Подача врезания", self.pfeed)
        f.addRow("Метод врезания", self.plunge)
        f.addRow("Первый проход", self.first)
        f.addRow("Последний проход", self.last_t)
        f.addRow("Угол входа (90° — прямой)", self.angle)
        f.addRow("Длина входа вдоль контура", self.ramp_len)
        f.addRow("Направление", self.cw)
        lay.addLayout(f)
        lay.addWidget(QLabel("Группы материалов (для полуавтомата и автомата):"))
        row = QHBoxLayout()
        self.mats = {}
        for g in MAT_GROUPS:
            c = QCheckBox(g)
            c.setChecked(g in t.materials)
            self.mats[g] = c
            row.addWidget(c)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._kind_changed()

    def _row_vis(self, w, on: bool):
        w.setVisible(on)
        lab = self.layout().itemAt(0).layout().labelForField(w)
        if lab is not None:
            lab.setVisible(on)

    def _calc_labels(self, *_):
        t = self._build_geom()
        if t.is_profile and t.edge_mode == "surface":
            self.lb_fin.setText("зависит от глубины: радиус реза на поверхности + смещение (отступ — от края реза)")
        else:
            self.lb_fin.setText(f"{t.axis_r:g} мм  (ось от кромки при нулевом припуске)")
        self.lb_calc.setText(f"{t.cut_len_calc:g} мм")

    def _build_geom(self) -> Tool:
        return Tool(kind=self.kind.currentData(), diameter=self.dia.value(), angle=self.angle_v.value(), arc_r=self.arc_r.value(),
                    inner_d=self.inner_d.value(), rel_offset=self.rel.value(), tip_w=self.tip_w.value(), edge_ref=self.edge_ref.currentData() or "", rel_inner=self.rel_inner.isChecked(), cut_length=self.cutlen.value(),
                    profile=self._profile)

    def _draw_profile(self):
        from ..cam import profile_edit as pe
        from .profile_editor import ProfileEditor
        D = self.dia.value() if len(self._profile) < 2 else 2 * max(r for r, _h in self._profile)
        H = max([self.cutlen.value()] + [h for _r, h in self._profile] + [1.0])
        nodes = self._src or (pe.nodes_from_profile(self._profile) if len(self._profile) >= 2 else pe.default_nodes(D, H))
        dlg = ProfileEditor(nodes, D, H, self._shank, self._total, self)
        if dlg.exec() != QDialog.Accepted:
            return
        r = dlg.get()
        self._src, self._profile = r["nodes"], r["profile"]
        self._shank, self._total = r["shank"], r["total"]
        self.dia.setValue(r["D"])
        self.cutlen.setValue(max(r["H"], 1.0))
        if self.name.text().strip() in ("", "Фреза 8 мм", "Свой профиль"):
            self.name.setText(f"Фасонная Ø{r['D']:g}")
        self._kind_changed()

    def _prof_info(self):
        if len(self._profile) < 2:
            self.lb_prof.setText("<span style='color:#e8a33d'>Профиль не задан — откройте редактор: профиль рисуется там или загружается из DXF.</span>")
            return
        R = max(r for r, _h in self._profile)
        H = max(h for _r, h in self._profile)
        self.lb_prof.setText(f"Точек: {len(self._profile)} · Ø{2 * R:g} мм · высота профиля {H:g} мм")

    def _show_pic(self):
        k = self.kind.currentData()
        pm = image_pixmap(self._image, 64)
        if pm is None:
            pm = profile_pixmap(self._profile, 64) if (k == "custom" and len(self._profile) >= 2) else kind_pixmap(k, 64)
        self.pic.setPixmap(pm)
        self.btn_img_clear.setEnabled(bool(self._image))

    def _pick_image(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Картинка фрезы", "", "Картинки (*.png *.jpg *.jpeg *.bmp *.webp);;Все файлы (*)")
        if not path:
            return
        try:
            self._image = encode_image(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Фреза", str(exc))
            return
        self._show_pic()

    def _clear_image(self):
        self._image = ""
        self._show_pic()

    def _kind_changed(self, *_):
        k = self.kind.currentData()
        self._show_pic()
        self.lb_ready.setVisible(k not in READY_KINDS)
        prof = k in PROFILE_KINDS
        self._row_vis(self.cutlen, (not prof) or k == "v_bit")
        self._row_vis(self.tip_w, k == "v_bit")
        lab = self.layout().itemAt(0).layout().labelForField(self.cutlen)
        if lab is not None:
            lab.setText("Высота режущей части" if k == "v_bit" else "Рабочая длина")
        self._row_vis(self.btn_draw, k == "custom")
        self._row_vis(self.lb_prof, k == "custom")
        self.dia.setEnabled(k != "custom" or len(self._profile) < 2)
        if k == "custom":
            self._prof_info()
        self._row_vis(self.angle_v, k == "v_bit")
        self._row_vis(self.arc_r, k == "roundover")
        self._row_vis(self.inner_d, k == "roundover")
        self._row_vis(self.rel, prof)
        self._row_vis(self.rel_inner, k == "roundover")
        self._row_vis(self.edge_ref, prof)
        self._row_vis(self.lb_fin, prof)
        self._row_vis(self.lb_calc, prof)
        if prof and self.group.currentText().strip() in ("", "Концевые"):
            self.group.setCurrentText("Фасонные")
        if getattr(self, "v_only", False):                        # окно V-фрезы: лишнее скрыто
            for w in (self.kind, self.arc_r, self.inner_d, self.rel, self.rel_inner, self.edge_ref, self.lb_fin, self.btn_draw, self.lb_prof):
                self._row_vis(w, False)
        self._calc_labels()

    def result_tool(self) -> Tool:
        return self._build()

    def _ok(self):
        if self.kind.currentData() == "custom" and len(self._profile) < 2:
            QMessageBox.warning(self, "Фреза", "Для фасонной фрезы нарисуйте профиль в редакторе или загрузите его из DXF.")
            return
        self.accept()

    def _build(self) -> Tool:
        t = Tool(name=self.name.text().strip() or "Фреза", group=self.group.currentText().strip() or "Концевые",
                 kind=self.kind.currentData(), diameter=self.dia.value(), cut_length=self.cutlen.value(),
                 step_z=self.stepz.value(), step_over=self.stepover.value(), extra_depth=self.extra.value(),
                 number=self.num.value(), rpm=float(self.rpm.value()), feed=self.feed.value() * 1000.0,
                 plunge_feed=self.pfeed.value() * 1000.0, plunge=self.plunge.currentData(), ramp_angle=self.angle.value(), ramp_len=self.ramp_len.value(), first_pass=self.first.value(), last_pass=self.last_t.value(),
                 clockwise=self.cw.currentIndex() == 1, materials=[g for g, c in self.mats.items() if c.isChecked()])
        t.angle, t.arc_r, t.inner_d = self.angle_v.value(), self.arc_r.value(), self.inner_d.value()
        t.rel_offset, t.rel_inner = self.rel.value(), self.rel_inner.isChecked()
        t.edge_ref = self.edge_ref.currentData() or ""
        t.tip_w = self.tip_w.value() if t.kind == "v_bit" else 0.0
        if self.v_only:                                                   # V: отступ всегда от края реза на поверхности, без смещений
            t.kind, t.edge_ref, t.rel_offset, t.profile, t.profile_src = "v_bit", "", 0.0, [], []
        t.profile = [list(q) for q in self._profile] if t.kind == "custom" else []
        t.profile_src = [list(q) for q in self._src] if t.kind == "custom" else []
        t.shank_d, t.total_len = (self._shank, self._total) if t.kind == "custom" else (0.0, 0.0)
        if t.is_profile:
            t.cut_length = max(t.cut_len_calc, t.cut_length)
        t.machine = self.machine.currentData() or ""
        t.image = self._image
        return t


class PassRow(QWidget):
    """Настройка прохода: «Как во фрезе / Выкл / Вкл» + значение, мм. value() -> -1 (как во фрезе), 0 (выкл.) или мм."""

    def __init__(self, value: float, inherit: bool, tip: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.mode = QComboBox()
        self.inherit = inherit
        if inherit:
            self.mode.addItem("Как во фрезе", -1)
        self.mode.addItem("Выкл", 0)
        self.mode.addItem("Вкл", 1)
        self.val = QDoubleSpinBox()
        self.val.setRange(0.1, 200)
        self.val.setDecimals(2)
        self.val.setSingleStep(0.5)
        self.val.setSuffix(" мм")
        self.val.setValue(value if value > 0 else 1.0)
        lay.addWidget(self.mode, 1)
        lay.addWidget(self.val)
        self.mode.setCurrentIndex(self.mode.findData(-1 if (inherit and value < 0) else (1 if value > 0 else 0)))
        self.mode.currentIndexChanged.connect(self._sync)
        self.setToolTip(tip)
        self._sync()

    def _sync(self, *_):
        self.val.setEnabled(self.mode.currentData() == 1)

    def value(self) -> float:
        m = self.mode.currentData()
        return -1.0 if m == -1 else (self.val.value() if m == 1 else 0.0)


class PathDialog(QDialog):
    """Правка траектории: фреза, сторона, направление, врезание, подачи, глубина."""

    def __init__(self, path: CamPath, tools: list[Tool], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Траектория")
        self.setMinimumWidth(420)
        self.p = path
        self.tools = tools
        f = QFormLayout()
        self.name = QLineEdit(path.name)
        self.tool = QComboBox()
        for i, t in enumerate(tools):
            self.tool.addItem(t.title, i)
            if t is path.tool or (t.name == path.tool.name and t.number == path.tool.number):
                self.tool.setCurrentIndex(i)
        self.op = QComboBox()
        for k, v in OPS.items():
            self.op.addItem(v, k)
        self.op.setCurrentIndex(max(0, self.op.findData(path.op)))
        self.depth = _d(0, 200, path.depth_value, 2, " мм", 0.5)
        self.depth.setToolTip("«как в слое» — глубина из слоя (Z_…, NZ_…, VO_…), а если её там нет — насквозь")
        self.depth.setSpecialValueText("как в слое")
        self.allow = _d(-200, 200, getattr(path, "allowance", 0.0), 2, " мм", 0.01)
        self.allow.setToolTip("Припуск: + оставляет материал, − снимает с запасом. Для реза «вдоль вектора» не действует.")
        self.side = QComboBox()
        for k, v in SIDES.items():
            self.side.addItem(v, k)
        self.side.setCurrentIndex(max(0, self.side.findData(path.side)))
        self.climb = QComboBox()
        self.climb.addItems(["Встречное", "Попутное"])
        self.climb.setCurrentIndex(1 if path.climb else 0)
        self.plunge = QComboBox()
        for k, v in PLUNGE.items():
            self.plunge.addItem(PLUNGE_SYMBOL.get(k, "") + " " + v, k)
        self.plunge.setCurrentIndex(max(0, self.plunge.findData(path.plunge)))
        self.thick = _d(0.1, 200, path.thickness)
        self.extra = _d(0, 5, path.extra, 2, " мм", 0.1)
        self.last = PassRow(path.last_pass, True, "Толщина последнего прохода. «Как во фрезе» — значение из настроек фрезы; это поле важнее.")
        self.first = PassRow(path.first_pass, True, "Глубина первого прохода. «Как во фрезе» — значение из настроек фрезы; это поле важнее.")
        self.single = QCheckBox("Резать в 1 проход (на всю глубину)")
        self.single.setChecked(bool(path.single_pass))
        self.single.setToolTip("Без разбиения по шагу фрезы и без чистового прохода. Для тонкого материала или мелких деталей.")
        self.feed = _d(0, 60, (path.feed or path.tool.feed) / 1000.0, 2, " м/мин", 0.5)
        self.pfeed = _d(0, 60, (path.plunge_feed or path.tool.plunge_feed) / 1000.0, 2, " м/мин", 0.5)
        self.tabs = QSpinBox()
        self.tabs.setRange(0, 40)
        self.tabs.setValue(int(getattr(path, "tabs", 0)))
        self.tabs.setSpecialValueText("нет")
        self.tabs.setToolTip("Перемычки удерживают деталь на последних проходах: фреза поднимается над ними и не дорезает плиту.\nТолько для реза насквозь.")
        self.tab_w = _d(1, 100, getattr(path, "tab_w", 6.0), 1, " мм", 0.5)
        self.tab_h = _d(0.5, 50, getattr(path, "tab_h", 3.0), 1, " мм", 0.5)
        f.addRow("Название", self.name)
        f.addRow("Фреза", self.tool)
        f.addRow("Тип обработки", self.op)
        f.addRow("Глубина", self.depth)
        f.addRow("", self.single)
        f.addRow("Сторона фрезы", self.side)
        f.addRow("Припуск ±", self.allow)
        f.addRow("Фрезерование", self.climb)
        f.addRow("Врезание", self.plunge)
        f.addRow("Толщина плиты", self.thick)
        f.addRow("Доп. глубина", self.extra)
        f.addRow("Первый проход", self.first)
        f.addRow("Последний проход", self.last)
        f.addRow("Подача резания", self.feed)
        f.addRow("Подача врезания", self.pfeed)
        f.addRow("Перемычки, шт.", self.tabs)
        f.addRow("Длина перемычки", self.tab_w)
        f.addRow("Высота перемычки", self.tab_h)
        lay = QVBoxLayout(self)
        lay.addLayout(f)
        self.lb = QLabel()
        self.lb.setWordWrap(True)
        lay.addWidget(self.lb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def apply(self):
        p = self.p
        p.name = self.name.text().strip() or p.name
        p.tool = self.tools[self.tool.currentData()]
        p.op = self.op.currentData()
        p.depth_value = self.depth.value()
        p.allowance = self.allow.value()
        p.side = self.side.currentData()
        p.climb = self.climb.currentIndex() == 1
        p.plunge = self.plunge.currentData()
        p.thickness = self.thick.value()
        p.depth_extra = self.extra.value()
        p.last_pass = self.last.value()
        p.first_pass = self.first.value()
        p.single_pass = self.single.isChecked()
        p.feed = self.feed.value() * 1000.0
        p.plunge_feed = self.pfeed.value() * 1000.0
        p.tabs = self.tabs.value()
        p.tab_w = self.tab_w.value()
        p.tab_h = self.tab_h.value()


class OpPreview(QWidget):
    """Живая картинка-подсказка: кусочек обработки (деталь, траектория, скобки направления, движущаяся фреза)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QTimer
        from ..cam import preview as pv
        self._pv = pv
        self.setFixedSize(pv.W, pv.H)
        self.sc = pv.scene("cut", "out")
        self.t = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)

    def set_scene(self, op: str, side: str = "out"):
        self.sc = self._pv.scene(op, side)
        self.update()

    def showEvent(self, e):
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def _tick(self):
        self.t = (self.t + 0.004) % 1.0
        self.update()

    def paintEvent(self, e):
        pv, sc = self._pv, self.sc
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QPainterPath()
        box.addRect(0, 0, pv.W, pv.H)
        region = QPainterPath()
        region.setFillRule(Qt.OddEvenFill)
        if sc["rect"]:
            cx, cy, hw, hh = sc["rect"]
            region.addRect(cx - hw, cy - hh, 2 * hw, 2 * hh)
        else:
            cx, cy, R = sc["circle"]
            region.addEllipse(cx - R, cy - R, 2 * R, 2 * R)
        kept = region if sc["kept_inside"] else box.subtracted(region)
        waste = box.subtracted(region) if sc["kept_inside"] else region
        p.fillPath(box, QColor(46, 50, 60))
        p.fillPath(waste, QColor(206, 212, 222))
        p.fillPath(kept, QColor(236, 231, 220))
        p.fillPath(kept, QBrush(QColor(196, 120, 70, 150), Qt.BDiagPattern))
        p.setPen(QPen(QColor(70, 76, 86), 1.2))
        p.drawPath(region)
        path = sc["path"]
        poly = QPolygonF([QPointF(float(x), float(y)) for x, y in path])
        if sc["closed"]:
            poly.append(poly.first())
        sw = QPen(QColor(95, 140, 170, 80), 2 * sc["r"])
        sw.setJoinStyle(Qt.RoundJoin)
        sw.setCapStyle(Qt.RoundCap)
        p.setPen(sw)
        p.drawPolyline(poly)
        p.setPen(QPen(QColor(95, 140, 170), 1.4))
        p.drawPolyline(poly)
        p.setPen(QPen(QColor(28, 30, 36), 1.3))
        for tri in pv.chevrons(path, closed=sc["closed"]):
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in tri]))
        x, y, _ang = pv.point_at(path, self.t, sc["closed"])
        p.setBrush(QBrush(QColor(120, 128, 140, 170)))
        p.setPen(QPen(QColor(40, 44, 52), 1.5))
        r = sc["r"]
        p.drawEllipse(QPointF(x, y), r, r)
        p.setPen(QPen(QColor(40, 44, 52), 1))
        p.drawLine(QPointF(x - 3, y), QPointF(x + 3, y))
        p.drawLine(QPointF(x, y - 3), QPointF(x, y + 3))
        p.end()


class MakeDialog(QDialog):
    """Окно «Создать траектории»: режим фрезерования (3 вида), сторона фрезы, глубина, направление."""
    CLIMB = {"tool": "Как в настройках фрезы", "conv": "Встречное", "climb": "Попутное"}

    def __init__(self, n: int, tool: Tool, last: dict, parent=None, default_op: str = "cut"):
        super().__init__(parent)
        self.setWindowTitle("Создать траектории")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Контуров: <b>{n}</b> · фреза: <b>{tool.title}</b>"))
        lay.addWidget(QLabel("<b>Режим фрезерования</b> (наведите курсор — покажу пример)"))
        top = QHBoxLayout()
        col = QVBoxLayout()
        self.bg = QButtonGroup(self)
        self.rb = {}
        for k, t in (("cut", "Вдоль вектора"), ("pocket", "Выборка"), ("drill", "Сверление"), ("engrave", "Гравировка (V-фреза)")):
            r = QRadioButton(t)
            r.toggled.connect(self._op_changed)
            r.installEventFilter(self)
            self.bg.addButton(r)
            col.addWidget(r)
            self.rb[k] = r
        col.addStretch(1)
        self.lb_hint = QLabel()
        self.lb_hint.setWordWrap(True)
        self.lb_hint.setMinimumWidth(190)
        col.addWidget(self.lb_hint)
        top.addLayout(col, 1)
        self.preview = OpPreview()
        top.addWidget(self.preview)
        lay.addLayout(top)
        op = last.get("op") or default_op
        self.rb.get(op, self.rb["cut"]).setChecked(True)
        f = QFormLayout()
        self.side = QComboBox()
        for k, v in SIDES.items():
            self.side.addItem({"auto": "Авто (снаружи детали / внутри отверстия)", "out": "Снаружи вектора",
                               "in": "Внутри вектора", "on": "Вдоль вектора (центр фрезы по линии)"}.get(k, v), k)
        self.side.setCurrentIndex(max(0, self.side.findData(last.get("side", "auto"))))
        self.side.currentIndexChanged.connect(lambda *_: self._op_changed())
        self.side.installEventFilter(self)
        self.depth = _d(0, 200, last.get("depth", 0.0), 2, " мм", 0.5)
        self.depth.setToolTip("«как в слое» — глубина из слоя (Z_…, NZ_…, VO_…), а если её там нет — насквозь")
        self.depth.setSpecialValueText("как в слое")
        self.allow = _d(-200, 200, last.get("allowance", 0.0), 2, " мм", 0.01)
        self.allow.setToolTip("Припуск: + оставляет материал на стенке (фреза дальше от готового контура), − снимает с запасом.\n"
                              "Для реза «вдоль вектора» не действует.")
        self.climb = QComboBox()
        for k, v in self.CLIMB.items():
            self.climb.addItem(v, k)
        self.climb.setCurrentIndex(max(0, self.climb.findData(last.get("climb", "tool"))))
        f.addRow("Сторона фрезы", self.side)
        f.addRow("Глубина", self.depth)
        f.addRow("Припуск ±", self.allow)
        f.addRow("Направление", self.climb)
        self.first = PassRow(last.get("first", -1.0), True, "Глубина первого прохода. «Как во фрезе» — из настроек фрезы; это поле важнее.")
        self.lastp = PassRow(last.get("last", -1.0), True, "Толщина последнего прохода. «Как во фрезе» — из настроек фрезы; это поле важнее.")
        f.addRow("Первый проход", self.first)
        f.addRow("Последний проход", self.lastp)
        self.single = QCheckBox("Резать в 1 проход (на всю глубину)")
        self.single.setChecked(bool(last.get("single", False)))
        self.single.setToolTip("Без разбиения по шагу фрезы и без чистового прохода. Если глубина больше рабочей длины фрезы или больше 3 её диаметров — будет предупреждение.")
        f.addRow("", self.single)
        self.order = QComboBox()
        for k, v in ORDERS.items():
            self.order.addItem(v, k)
        self.order.setCurrentIndex(max(0, self.order.findData(last.get("order", "default"))))
        self.order.setToolTip("Порядок реза выбранных контуров. Единица порядка — деталь: внутри детали сначала сверловка, выборка и отверстия, контур — последним.\n"
                              "Габарит — меньшая из сторон рамки детали.")
        self.order.setEnabled(n > 1)
        f.addRow("Порядок реза", self.order)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._op_changed()

    def _show(self, op: str):
        sd = self.side.currentData() if hasattr(self, "side") else "auto"
        self.preview.set_scene(op, "in" if sd == "in" else "on" if sd == "on" else "out")
        self.lb_hint.setText(f"<b>{self.preview.sc['title']}</b><br>{self.preview.sc['text']}")

    def _cur_op(self) -> str:
        return next((k for k, r in self.rb.items() if r.isChecked()), "cut")

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.Enter:
            k = next((k for k, r in self.rb.items() if r is obj), None)
            if k is not None:
                self._show(k)
        elif ev.type() == QEvent.Leave:
            self._show(self._cur_op())
        return super().eventFilter(obj, ev)

    def _op_changed(self, *_):
        if hasattr(self, "side"):
            self.side.setEnabled(self.rb["cut"].isChecked())
            self._show(self._cur_op())

    def values(self) -> dict:
        op = next((k for k, r in self.rb.items() if r.isChecked()), "cut")
        return {"op": op, "side": self.side.currentData(), "depth": self.depth.value(), "climb": self.climb.currentData(),
                "order": self.order.currentData(), "allowance": self.allow.value(), "single": self.single.isChecked(),
                "first": self.first.value(), "last": self.lastp.value()}


class PathTree(QTreeWidget):
    """Список траекторий: порядок меняется перетаскиванием мышью (с Shift/Ctrl — сразу несколько)."""
    reorder = Signal(list, int, bool)          # номера переносимых, номер траектории-цели, «после неё»

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)

    def dropEvent(self, e):
        ks = sorted(int(it.data(0, Qt.UserRole)) for it in self.selectedItems() if it.parent() is not None)
        it = self.itemAt(e.position().toPoint())
        e.ignore()                                         # сами элементы не двигаем: список перестраивается из порядка траекторий
        if not ks or it is None:
            return
        pos = self.dropIndicatorPosition()
        if it.parent() is None:                            # бросили на заголовок фрезы — в конец её группы
            if it.childCount() == 0:
                return
            tgt, after = int(it.child(it.childCount() - 1).data(0, Qt.UserRole)), True
        else:
            tgt, after = int(it.data(0, Qt.UserRole)), pos == QAbstractItemView.BelowItem
        self.reorder.emit(ks, tgt, after)


class AutoRulesDialog(QDialog):
    """Правила автоматического режима для станка: фреза на каждую операцию, перемычки, что создавать."""

    def __init__(self, tools: list, rules, machine: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Правила автомата — {machine}" if machine else "Правила автомата")
        self.setMinimumWidth(520)
        self.tools = tools
        self.rules = rules
        lay = QVBoxLayout(self)
        intro = QLabel("Для каждой операции — своя фреза. «Подобрать сам» — программа возьмёт подходящую из фрез станка. "
                       "Если заданная фреза не помещается в контур, берётся меньшая из фрез станка.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.rows = {}
        for key, title, tip in (("drill", "Сверление отверстий", "Отверстие с диаметром фрезы (±5%) сверлится по центру. Здесь — предпочтительная фреза; остальные подбираются по диаметру отверстия."),
                                ("pocket", "Пазы и выборки", "Несквозные пазы и выборки (слои NZ_…)"),
                                ("inner", "Внутренние контуры", "Вырезы и большие отверстия насквозь; фреза идёт внутри контура"),
                                ("outer", "Внешние контуры", "Контур детали; фреза идёт снаружи")):
            row = QHBoxLayout()
            on = QCheckBox()
            on.setChecked(bool(getattr(rules, "do_" + key)))
            cb = QComboBox()
            cb.addItem("Подобрать сам", 0)
            for t in tools:
                cb.addItem(f"№{t.number}  Ø{t.diameter:g}  {t.name}", t.number)
            cb.setCurrentIndex(max(0, cb.findData(int(getattr(rules, key + "_tool", 0)))))
            cb.setToolTip(tip)
            on.toggled.connect(cb.setEnabled)
            cb.setEnabled(on.isChecked())
            row.addWidget(on)
            row.addWidget(cb, 1)
            w = QWidget()
            w.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            form.addRow(title, w)
            self.rows[key] = (on, cb)
        lay.addLayout(form)
        tabs = QFormLayout()
        self.tabs = QSpinBox()
        self.tabs.setRange(0, 40)
        self.tabs.setValue(int(rules.tabs))
        self.tabs.setSpecialValueText("без перемычек")
        self.tab_w = _d(1, 100, rules.tab_w, 1, " мм", 0.5)
        self.tab_h = _d(0.5, 50, rules.tab_h, 1, " мм", 0.5)
        tabs.addRow("Перемычки на внешнем контуре", self.tabs)
        tabs.addRow("Длина перемычки", self.tab_w)
        tabs.addRow("Высота перемычки", self.tab_h)
        lay.addLayout(tabs)
        self.cb_order = QComboBox()
        self.cb_order.addItem("К самой большой детали: дальние первыми, врезание со стороны цели", "anchor")
        self.cb_order.addItem("От малых деталей к большим", "small")
        self.cb_order.setCurrentIndex(max(self.cb_order.findData(getattr(rules, "outer_order", "anchor")), 0))
        self.cb_order.setToolTip("Крупная деталь режется последней: отрезанные детали не сползают, пока их держит остальной лист. "
                                 "Если детали примерно одинаковые — всё режется в сторону самой большой пустой области листа.")
        orow = QFormLayout()
        orow.addRow("Порядок внешних контуров", self.cb_order)
        lay.addLayout(orow)
        self.climb = QCheckBox("Попутное фрезерование")
        self.climb.setChecked(rules.climb)
        self.replace = QCheckBox("Заменять траектории, которые уже есть у контуров")
        self.replace.setChecked(rules.replace)
        self.all_sheets = QCheckBox("Создать на всех листах раскладки, а не только на текущем")
        self.all_sheets.setChecked(rules.all_sheets)
        for c in (self.climb, self.replace, self.all_sheets):
            lay.addWidget(c)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        from ..cam.autoplan import AutoRules
        d = {}
        for key, (on, cb) in self.rows.items():
            d["do_" + key] = on.isChecked()
            d[key + "_tool"] = int(cb.currentData() or 0)
        d.update(tabs=self.tabs.value(), tab_w=self.tab_w.value(), tab_h=self.tab_h.value(), climb=self.climb.isChecked(),
                 replace=self.replace.isChecked(), all_sheets=self.all_sheets.isChecked(), outer_order=self.cb_order.currentData() or "anchor")
        return AutoRules.from_dict(d)


class MachinePage(QWidget):
    """Страница одного станка. Левая колонка: красная кнопка, станок, фрезы, режим; в центре — лист; справа — список траекторий."""
    back_requested = Signal()
    machines_requested = Signal()

    MODES = [("manual", "Ручной"), ("auto", "Автомат")]

    def __init__(self, get_context, machine_name: str = "", parent=None):
        """get_context() -> dict(thickness, diameter, material, sheet) — данные из раскладки."""
        super().__init__(parent)
        self.fixed_machine = machine_name
        self.get_context = get_context
        self.tools = load_tools()
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        # --- левая колонка
        left = QWidget()
        left.setFixedWidth(340)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.btn_make = QPushButton("Создать траектории")
        _iconize(self.btn_make, "make_paths", 18)
        self.btn_make.setObjectName("DangerBtn")
        self.btn_make.setMinimumHeight(48)
        self.btn_make.clicked.connect(self._make)
        ll.addWidget(self._section_machine())
        ll.addWidget(self._section_tools())
        ll.addWidget(self._section_layers())
        ll.addWidget(self._section_mode())
        ll.addStretch(1)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFixedWidth(360)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setWidget(left)
        self.left_sa = sa
        root.addWidget(sa)
        # --- центр
        mid = QVBoxLayout()
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.RichText)
        mid.addWidget(self.info)
        bar = QHBoxLayout()
        self.cb_sheet = QComboBox()
        self.cb_sheet.currentIndexChanged.connect(self._sheet_changed)
        bar.addWidget(QLabel("Лист:"))
        bar.addWidget(self.cb_sheet)
        for c, k in ((QCheckBox("Внешние"), "outer"), (QCheckBox("Отверстия"), "inner"),
                     (QCheckBox("Сверловка"), "drill"), (QCheckBox("Пазы/выборки"), "pocket")):
            c.setChecked(True)
            c.toggled.connect(lambda on, kk=k: self.view.set_kind_visible(kk, on))
            bar.addWidget(c)
        self.cb_selmode = QComboBox()
        self.cb_selmode.addItem("Выбор: один вектор", "one")
        self.cb_selmode.addItem("Выбор: вся деталь (внешний + внутренние)", "part")
        self.cb_selmode.setToolTip("Один вектор — выделяется только тот контур, по которому кликнули.\nВся деталь — выделяется внешний контур вместе со всеми отверстиями и пазами детали.")
        self.cb_selmode.currentIndexChanged.connect(lambda *_: self.view.set_select_mode(self.cb_selmode.currentData()))
        bar.addWidget(self.cb_selmode)
        b_all = QPushButton("Выбрать всё")
        _iconize(b_all, "select_all", 18)
        b_all.clicked.connect(self._select_all)
        self.btn_start = QPushButton("Точка врезания (G)")
        _iconize(self.btn_start, "start_pt", 18)
        self.btn_start.setCheckable(True)
        self.btn_start.setToolTip("Клавиша G: затем кликните на векторе траектории — врезание начнётся в этой точке (по умолчанию липнет только к внешним контурам; Ctrl — и к внутренним; Shift — к середине прямого отрезка; Alt — к углам, четвертям сторон и окружностей). Esc — выход.")
        b_fit = QPushButton("Показать всё")
        _iconize(b_fit, "fit", 18)
        b_fit.clicked.connect(lambda: self.view.fit())
        self.btn_meas = QPushButton("Рулетка")
        _iconize(self.btn_meas, "measure", 20)
        self.btn_meas.setCheckable(True)
        self.btn_meas.setToolTip("Рулетка: наведите курсор — точка липнет к вершинам, серединам и рёбрам контуров и углам листа;\n"
                                 "клик — первая точка, ведите ко второй (пунктир и размер), второй клик фиксирует. Esc — сбросить.")
        self.btn_meas.toggled.connect(self._meas_mode)
        for b in (b_all, self.btn_start, self.btn_meas, b_fit):
            bar.addWidget(b)
        bar.addStretch(1)
        self.view = PathView()
        self.view.selection_changed.connect(self._selection)
        self.view.parts_moved.connect(self._on_parts_moved)
        self.view.nudge.connect(self._nudge)
        self.view.undo_requested.connect(self._undo_move)
        self.view.gap_fn = self._snap_gap
        self._undo: list = []
        self.btn_start.toggled.connect(self._start_mode)
        self.view.toggle_start.connect(lambda: self.btn_start.setChecked(not self.btn_start.isChecked()))
        self.view.measure_off.connect(lambda: self.btn_meas.setChecked(False))
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self._esc_tools, context=Qt.WidgetWithChildrenShortcut)
        self.view.start_picked.connect(self._start_picked)
        from PySide6.QtWidgets import QTabWidget
        from .view3d import View3D
        self.view_tabs = QTabWidget()
        self.view_tabs.setDocumentMode(True)
        p2d = QWidget()
        l2 = QVBoxLayout(p2d)
        l2.setContentsMargins(0, 4, 0, 0)
        l2.addLayout(bar)
        l2.addWidget(self.view, 1)
        self.view3d = View3D()
        self.view_tabs.addTab(p2d, "2D вид")
        self.view_tabs.addTab(self.view3d, "3D вид · симуляция")
        self.view_tabs.currentChanged.connect(lambda i: i == 1 and self._update_3d())
        mid.addWidget(self.view_tabs, 1)
        self.lb_sel = QLabel("Выделите контуры кликом или рамкой (слева направо — целиком внутри рамки), выберите фрезу и нажмите «Создать траектории».")
        self.lb_sel.setWordWrap(True)
        mid.addWidget(self.lb_sel)
        lg = QLabel("Заливка — материал детали · без заливки — сквозное (отверстие, вырез) · клетка — не сквозной паз/сверловка")
        lg.setStyleSheet("color:#9aa3b0;")
        lg.setWordWrap(True)
        mid.addWidget(lg)
        root.addLayout(mid, 1)
        # --- правая колонка: траектории
        right = QVBoxLayout()
        right.addWidget(QLabel("<b>Траектории</b> по фрезам (Shift/Ctrl — несколько; порядок — перетащите мышью или ▲ ▼; номер — очерёдность в программе)"))
        self.paths = PathTree()
        self.paths.reorder.connect(self._reorder_paths)
        self.paths.setHeaderHidden(True)
        self.paths.setColumnCount(2)
        self.paths.header().setStretchLastSection(False)
        self.paths.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.paths.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.paths.setColumnWidth(1, 34)
        self.paths.itemClicked.connect(self._path_clicked)
        self.paths.itemSelectionChanged.connect(lambda: self.view.set_highlight(self._selected_ks()))
        self.paths.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.paths.setIconSize(QSize(24, 24))
        self.paths.setMinimumWidth(260)
        self.paths.itemDoubleClicked.connect(lambda it, *_: it.parent() is not None and QTimer.singleShot(0, self._edit_path))
        self.paths.itemExpanded.connect(lambda it: self._grp_open.__setitem__(it.data(0, Qt.UserRole + 1), True))
        self.paths.itemCollapsed.connect(lambda it: self._grp_open.__setitem__(it.data(0, Qt.UserRole + 1), False))
        self._grp_open: dict = {}
        right.addWidget(self.paths, 1)
        row = QHBoxLayout()
        for text, fn in (("Изменить", self._edit_path), ("Удалить", self._del_path), ("▲", lambda: self._move_paths(-1)),
                         ("▼", lambda: self._move_paths(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        right.addLayout(row)
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QMenu, QSizePolicy, QToolButton
        more = QToolButton()
        more.setText("Ещё…")
        more.setPopupMode(QToolButton.InstantPopup)
        more.setCursor(Qt.PointingHandCursor)
        more.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        more.setMinimumHeight(30)
        menu = QMenu(more)
        for text, tip, fn in (("Сортировать…", "Быстро упорядочить список: сначала сверление и внутренние, потом внешние; по фрезам; деталь за деталью.", self._sort_menu),
                              ("Очистить список траекторий", "", self._clear_paths),
                              ("Вырезать отдельно", "Выделите деталь на листе: появится отдельный лист этого станка с одной деталью у нуля стола и её траекториями.", self._cut_apart),
                              ("Сдвинуть деталь…", "Выделите деталь (или её контур) и задайте сдвиг по осям станка X и Y, мм. Траектории и точки врезания переедут вместе с ней.\nВ раскладке деталь не меняется — только в программе станка.", self._move_part),
                              ("Загрузить DXF-карту раскроя…", "Готовый DXF (сохранённый «Верстаком»: слои SHEET, CUT_OUTER, CUT_INNER…) сразу попадает на вкладку ЧПУ отдельным листом — без раскладки.\nРазмер листа берётся из рамки SHEET.", self._load_cut_map)):
            a = QAction(text, menu)
            if tip:
                a.setToolTip(tip)
                a.setStatusTip(tip)
            a.triggered.connect(lambda _=False, f=fn: f())
            menu.addAction(a)
        menu.addSeparator()
        self.btn_unextra = QAction("Убрать отдельный лист", menu)         # доступно, только если выбран отдельный лист
        self.btn_unextra.setEnabled(False)
        self.btn_unextra.triggered.connect(lambda *_: self._remove_extra())
        menu.addAction(self.btn_unextra)
        more.setMenu(menu)
        right.addWidget(more)
        self.btn_check = QPushButton("Проверить перед G-кодом")
        _iconize(self.btn_check, "check_ok", 18)
        self.btn_check.setToolTip("Предупреждения: выход за поле, глубина, фреза не помещается, дубли и т. п. Ничего не блокирует.")
        self.btn_check.clicked.connect(self._show_checks)
        right.addWidget(self.btn_check)
        self.btn_save = QPushButton("Сохранить G-код…")
        _iconize(self.btn_save, "save", 18)
        self.btn_save.clicked.connect(self._save_program)
        right.addWidget(self.btn_save)
        w = QWidget()
        w.setFixedWidth(300)
        w.setLayout(right)
        root.addWidget(w)
        self.sheet_paths: dict[int, list[CamPath]] = {}
        self.sheet_loops: dict[int, list] = {}
        self._sig = ""
        self._sig_mat = ""
        self._store: dict = {}                  # материал -> {"sig", "loops", "paths"}: траектории не теряются при смене материала
        self._pending_ui = None
        self._ctx: dict = {}
        self.extra: dict = {}
        self._extra_n = 0
        self._phase = "paths"
        self.set_phase("paths")
        self.refresh()

    def set_phase(self, phase: str):
        """Шаг раздела «Производство»: paths — фрезы, слои, создание и правка траекторий; program — проверка, 3D-симуляция, G-код."""
        self._phase = phase
        prog = phase == "program"
        self.left_sa.setVisible(not prog)
        self.btn_check.setVisible(prog)
        self.btn_save.setVisible(prog)
        self.view_tabs.setCurrentIndex(1 if prog else 0)

    # ----- разделы
    def _section_machine(self) -> QWidget:
        s = Section("Станок", False)
        self.cb_machine = QComboBox()
        self.cb_machine.currentIndexChanged.connect(self._machine_changed)
        self.cb_machine.currentIndexChanged.connect(lambda *_: hasattr(self, "lst_tools") and self._fill_tools())
        b = QPushButton("Станки…")
        b.clicked.connect(self.machines_requested.emit)
        row = QHBoxLayout()
        self.lb_mname = QLabel()
        self.lb_mname.setStyleSheet("font-weight:500; font-size:14px;")
        self.cb_machine.setVisible(False)
        row.addWidget(self.lb_mname, 1)
        row.addWidget(b)
        s.form.addRow(row)
        self.lb_machine = QLabel()
        self.lb_machine.setWordWrap(True)
        s.form.addRow(self.lb_machine)
        return s

    def _section_tools(self) -> QWidget:
        s = Section("Инструменты", True)
        self.cb_group = QComboBox()
        self.cb_group.currentIndexChanged.connect(self._fill_tools)
        grow = QHBoxLayout()
        grow.addWidget(self.cb_group, 1)
        bg = QPushButton("Типы…")
        bg.clicked.connect(self._edit_groups)
        grow.addWidget(bg)
        s.form.addRow("Тип фрез", grow)
        self.lst_tools = QListWidget()
        self.lst_tools.setMinimumHeight(260)
        from PySide6.QtCore import QSize
        self.lst_tools.setIconSize(QSize(36, 36))
        self.lst_tools.itemDoubleClicked.connect(lambda *_: self._edit_tool())
        self.lst_tools.itemClicked.connect(lambda it: it.data(Qt.UserRole) == -2 and QTimer.singleShot(0, self._new_custom_tool))
        s.form.addRow(self.lst_tools)
        row = QHBoxLayout()
        for text, fn in (("Создать", self._new_tool), ("V-фреза…", self._new_v_tool), ("Изменить", self._edit_tool), ("Удалить", self._del_tool),
                         ("Из ArtCAM…", self._import_tdb)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        s.form.addRow(row)
        self.cb_tool_sel = QComboBox()
        self.lb_tool_hint = QLabel()
        self.lb_tool_hint.setWordWrap(True)
        s.form.addRow(self.lb_tool_hint)
        return s

    def _section_layers(self) -> QWidget:
        """Кнопка «Создать траектории» и слои листа — сразу под списком фрез."""
        s = Section("Слои и создание траекторий", True)
        s.form.addRow(self.btn_make)
        self.lst_layers = QListWidget()
        self.lst_layers.setMinimumHeight(150)
        self.lst_layers.setMaximumHeight(230)
        self.lst_layers.itemChanged.connect(self._layer_toggled)
        self.lst_layers.itemClicked.connect(self._layer_clicked)
        lb = QLabel("Слои (галочка — показать; клик — выделить всё на слое)")
        lb.setWordWrap(True)
        s.form.addRow(lb)
        s.form.addRow(self.lst_layers)
        self._chk_changed = False
        return s

    def _section_mode(self) -> QWidget:
        s = Section("Режим создания траекторий", True)
        s.setObjectName("FeatureBox")
        s.setAttribute(Qt.WA_StyledBackground, True)
        s.setStyleSheet("#FeatureBox { border: 1px solid #ff7a1a; border-radius: 10px; background: rgba(255,122,26,0.05); }")
        self.mode = "manual"
        self.bg = QButtonGroup(self)
        for i, (k, t) in enumerate(self.MODES):
            r = QRadioButton(t)
            r.setChecked(i == 0)
            r.toggled.connect(lambda on, kk=k: on and self._set_mode(kk))
            self.bg.addButton(r)
            s.form.addRow(r)
        self.lb_mode = QLabel()
        self.lb_mode.setWordWrap(True)
        s.form.addRow(self.lb_mode)
        self.btn_rules = QPushButton("Правила автомата…")
        self.btn_rules.setToolTip("Какая фреза на какую операцию, перемычки, что создавать")
        self.btn_rules.clicked.connect(self._edit_rules)
        s.form.addRow(self.btn_rules)
        self._set_mode("manual")
        return s

    # ----- логика
    def refresh(self):
        """Вызывается при показе вкладки: подтягивает толщину/диаметр/материал из раскладки и станки."""
        cur = self.fixed_machine or self.cb_machine.currentText()
        self.cb_machine.blockSignals(True)
        self.cb_machine.clear()
        self.machines = load_machines()
        for m in self.machines:
            self.cb_machine.addItem(m.name)
        i = self.cb_machine.findText(cur)
        self.cb_machine.setCurrentIndex(max(0, i))
        self.cb_machine.blockSignals(False)
        self._machine_changed()
        groups = load_groups(self.tools)
        cg = self.cb_group.currentText()
        self.cb_group.blockSignals(True)
        self.cb_group.clear()
        self.cb_group.addItems(["Все"] + groups)
        self.cb_group.setCurrentIndex(max(0, self.cb_group.findText(cg)))
        self.cb_group.blockSignals(False)
        self._fill_tools()
        c = self.get_context() or {}
        th, dia = c.get("thickness", 0) or 0, c.get("diameter", 0) or 0
        self._load_sheets(c)
        # станок могли изменить в окне «Станки…» — перерисовать поле и повернуть лист вместе с ним
        import json
        msig = json.dumps(self._cur_machine().to_dict(), sort_keys=True, default=str) if self._cur_machine() else ""
        if msig != getattr(self, "_msig", None):
            self._msig = msig
            self.view._fitted = False
            self._sheet_changed()
        self._machine_changed()
        self.info.setText(f"Материал: <b>{c.get('material', '—')}</b> · толщина плиты: <b>{th:g} мм</b> · "
                          f"диаметр фрезы по раскладке: <b>{dia:g} мм</b>" + ("" if th else
                          " <span style='color:#e0a040'>— толщина не задана (Материалы → Толщина)</span>"))

    def _machine_changed(self, *_):
        m = self._cur_machine()
        if m is None:
            return
        c = getattr(self, "_ctx", None) or {}
        W, H = self._dims() if hasattr(self, "cb_sheet") and hasattr(self, "extra") else (c.get("sheet_w") or 0, c.get("sheet_h") or 0)
        txt = (f"{ORIENT[m.orientation]} · поле {m.table_x:g}×{m.table_y:g} мм<br>"
               f"Начало: {ORIGINS[m.origin]} · Z: {Z_REFS[m.z_ref]}<br><i>Вид повёрнут как у станка: X вправо, Y вверх.</i>")
        if W and H and not m.sheet_fits(W, H):
            txt += (f"<br><span style='color:#ff6b5a'><b>⚠ Лист {W:g}×{H:g} не помещается в поле станка</b> "
                    f"({'повёрнут на 90°' if m.rotated(W, H) else 'не повёрнут'}). Проверьте ориентацию и размеры в «Станки…».</span>")
        self.lb_machine.setText(txt)
        self.lb_mname.setText(m.name)

    def _fill_tools(self, *_):
        g = self.cb_group.currentText()
        mach = self.cb_machine.currentText()
        self.lst_tools.clear()
        c = self.get_context() or {}
        for t in self.tools:
            if t.machine and mach and t.machine != mach:          # у каждого станка свой набор и свои номера
                continue
            if g in ("", "Все") or t.group == g:
                self.lst_tools.addItem(t.title + f"\n{KINDS[t.kind]} · {t.feed / 1000:g} м/мин")
                it = self.lst_tools.item(self.lst_tools.count() - 1)
                it.setData(Qt.UserRole, self.tools.index(t))
                it.setIcon(kind_icon(t.kind, 36, t.profile, getattr(t, "image", "")))
        if g == "Фасонные":                                       # своя фасонная фреза рисуется во вкладке «Эскиз» — позже
            it = QListWidgetItem("＋ Создать фасонную фрезу… (редактор профиля)")
            it.setData(Qt.UserRole, -2)
            self.lst_tools.addItem(it)
        from ..cam.tools import suggest_tools
        sug = suggest_tools(self.tools, c.get("diameter", 0) or 0, c.get("thickness", 0) or 0, machine=mach)
        self.lb_tool_hint.setText("Подходят под раскладку: " + (", ".join(f"№{t.number}" for t in sug) if sug else "нет подходящих"))

    def _selected(self) -> int:
        it = self.lst_tools.currentItem()
        return int(it.data(Qt.UserRole)) if it is not None and it.data(Qt.UserRole) is not None else -1

    def _groups(self):
        return load_groups(self.tools)

    def _machines(self):
        return [m.name for m in getattr(self, "machines", [])]

    def _edit_groups(self):
        d = GroupsDialog(self._groups(), self)
        if d.exec() != QDialog.Accepted:
            return
        for t in self.tools:
            if t.group in d.renames:
                t.group = d.renames[t.group]
            if t.group not in d.groups:
                t.group = d.groups[0]
        save_groups(d.groups)
        save_tools(self.tools)
        self.refresh()

    def _new_tool(self):
        d = ToolDialog(Tool(machine=self.cb_machine.currentText()), self._groups(), self._machines(), self)
        if d.exec() == QDialog.Accepted:
            self.tools.append(d.result_tool())
            save_tools(self.tools)
            self.refresh()

    def _new_v_tool(self):
        t = Tool(name="V90 Ø32", group="Фасонные", kind="v_bit", diameter=32.0, angle=90.0, cut_length=16.0, machine=self.cb_machine.currentText())
        d = ToolDialog(t, self._groups(), self._machines(), self, v_only=True)
        if d.exec() == QDialog.Accepted:
            self.tools.append(d.result_tool())
            save_tools(self.tools)
            self.refresh()

    def _v_view(self, t: Tool):
        """Если фреза — V (штатная или клин из DXF), вернуть её как V-образную для окна V; иначе None."""
        if t.kind == "v_bit":
            return t
        if t.kind == "custom" and len(t.profile) >= 2:
            from ..cam.profile_dxf import v_params_from_profile
            r = v_params_from_profile(t.profile)
            if r is not None:
                import dataclasses
                D, ang, tip, H = r
                return dataclasses.replace(t, kind="v_bit", diameter=D, angle=ang, tip_w=tip, cut_length=H, profile=[], profile_src=[],
                                           rel_offset=0.0, edge_ref="")
        return None

    def _new_custom_tool(self):
        t = Tool(name="Свой профиль", group="Фасонные", kind="custom", machine=self.cb_machine.currentText())
        d = ToolDialog(t, self._groups(), self._machines(), self)
        if d.exec() == QDialog.Accepted:
            self.tools.append(d.result_tool())
            save_tools(self.tools)
            self.refresh()

    def _edit_tool(self):
        i = self._selected()
        if i < 0:
            return
        vt = self._v_view(self.tools[i])
        d = ToolDialog(vt, self._groups(), self._machines(), self, v_only=True) if vt is not None else ToolDialog(self.tools[i], self._groups(), self._machines(), self)
        if d.exec() == QDialog.Accepted:
            self.tools[i] = d.result_tool()
            save_tools(self.tools)
            self.refresh()

    def _del_tool(self):
        i = self._selected()
        if i >= 0 and QMessageBox.question(self, "Удалить фрезу", f"Удалить «{self.tools[i].name}»?") == QMessageBox.Yes:
            del self.tools[i]
            save_tools(self.tools)
            self.refresh()

    def _import_tdb(self):
        from PySide6.QtWidgets import QFileDialog
        p, _ = QFileDialog.getOpenFileName(self, "База инструмента ArtCAM", "", "База ArtCAM (*.tdb)")
        if not p:
            return
        from ..cam.tooldb import parse_tdb
        n = 0
        have = {(t.name, t.diameter) for t in self.tools}
        for r in parse_tdb(p):
            if (r.name, r.diameter) in have:
                continue
            self.tools.append(Tool(name=r.name, group=r.group or "ArtCAM", kind="straight", diameter=r.diameter,
                                   cut_length=max(25.0, 3 * r.diameter), step_z=r.step_z or 8, step_over=r.diameter * 0.75,
                                   extra_depth=0.2, machine=self.cb_machine.currentText(), number=len(self.tools) + 1,
                                   rpm=r.rpm or 18000, feed=r.feed or 6000, plunge_feed=r.plunge or 3000))
            n += 1
        save_tools(self.tools)
        self.refresh()
        QMessageBox.information(self, "База ArtCAM", f"Добавлено фрез: {n}. Проверьте тип, рабочую длину и номера — их в файле нет. Фасонные (V, с дугой, сферические) пока создавайте вручную: угол, R и d из .tdb не читаются.")

    def _set_mode(self, k: str):
        self.mode = k
        txt = {"manual": "Вы выбираете фрезу и векторы сами. Если фреза не подходит — программа предупредит.",
               "semi": "Кликайте детали в порядке обработки — программа подберёт фрезы и создаст траектории по слоям.",
               "auto": "Одна кнопка: сверление → пазы и выборки → внутренние → внешние контуры (с перемычками). Фрезы — по правилам станка; "
                       "глубина — по слоям эскиза и толщине плиты. Результат можно править в списке траекторий."}[k]
        if hasattr(self, "lb_mode"):
            self.lb_mode.setText(txt)
        if hasattr(self, "btn_rules"):
            self.btn_rules.setVisible(k == "auto")
        if hasattr(self, "btn_make"):
            self.btn_make.setText("Создать траектории автоматически" if k == "auto" else "Создать траектории")

    # ----- листы, контуры, траектории
    def _load_sheets(self, c: dict):
        sheets = c.get("sheets") or []
        sig = "#".join(sheet_signature(x) for x in sheets) + f"@{c.get('material')}@{c.get('sheet_w')}x{c.get('sheet_h')}"
        self._ctx = c
        if sig != self._sig:
            from ..cam.camstate import rebind_paths
            if self._sig:
                self._stash_current()                       # траектории материала запоминаем: вернётесь на вкладку — они на месте
            mat = c.get("material") or ""
            self._sig, self._sig_mat = sig, mat
            keep_p = {k: v for k, v in self.sheet_paths.items() if k >= 1000}          # отдельные листы от раскладки не зависят
            keep_l = {k: v for k, v in self.sheet_loops.items() if k >= 1000}
            new_loops = {i: extract_loops(x, i) for i, x in enumerate(sheets)}
            saved = self._store.get(mat)
            real_loops, real_paths = new_loops, {}
            if saved and saved["sig"] == sig:               # та же раскладка: возвращаем всё как было (сдвиги, удаления, траектории)
                real_loops, real_paths = saved["loops"], saved["paths"]
                self.lb_sel.setText("Траектории и правки восстановлены.")
            elif saved and any(saved["paths"].values()):    # раскладку пересчитали: траектории остаются у деталей, что встали на то же место
                real_paths, kept, lost = rebind_paths(saved["loops"], saved["paths"], new_loops)
                self.lb_sel.setText(f"Раскладка изменилась: траекторий сохранено {kept}" + (f", сброшено {lost} (деталь сдвинулась или удалена)." if lost else "."))
            self.sheet_paths = {**real_paths, **keep_p}
            self.sheet_loops = {**real_loops, **keep_l}
            self._rebuild_sheet_combo(n_real=len(sheets))
            self._apply_pending_ui()
            self._sheet_changed()
        elif not sheets:
            self.view.set_data(c.get("sheet_w") or 2800, c.get("sheet_h") or 2070, [], [], machine=self._cur_machine())

    # ----- сохранение состояния ЧПУ в проект
    def _stash_current(self):
        mat = getattr(self, "_sig_mat", "")
        self._store[mat] = {"sig": self._sig,
                            "loops": {k: v for k, v in self.sheet_loops.items() if k < 1000},
                            "paths": {k: v for k, v in self.sheet_paths.items() if k < 1000}}

    def _apply_pending_ui(self):
        ui = self._pending_ui
        if not ui:
            return
        self._pending_ui = None
        self.view.hidden_layers = set(ui.get("hidden_layers", []))
        if ui.get("sheet") is not None:
            self._rebuild_sheet_combo(select=int(ui["sheet"]))
        tl = ui.get("tool")
        if tl:
            for r in range(self.lst_tools.count()):
                t = self.tools[int(self.lst_tools.item(r).data(Qt.UserRole))]
                if (t.name, t.number) == tuple(tl):
                    self.lst_tools.setCurrentRow(r)
                    break

    def export_state(self) -> dict:
        from ..cam.camstate import loops_to_list, paths_to_list
        if self._sig:
            self._stash_current()
        mats = {m: {"sig": v["sig"], "sheets": {str(k): {"loops": loops_to_list(v["loops"].get(k, [])),
                                                            "paths": paths_to_list(v["paths"].get(k, []))} for k in v["loops"]}}
                for m, v in self._store.items()}
        extra = {str(k): {"meta": e, "loops": loops_to_list(self.sheet_loops.get(k, [])),
                          "paths": paths_to_list(self.sheet_paths.get(k, []))} for k, e in self.extra.items()}
        t = self._chosen_tool()
        return {"v": 1, "materials": mats, "extra": extra, "extra_n": self._extra_n,
                "ui": {"sheet": self._cur_sheet(), "hidden_layers": sorted(self.view.hidden_layers),
                       "tool": [t.name, t.number] if t is not None else None}}

    def import_state(self, st: dict):
        from ..cam.camstate import loops_from_list, paths_from_list
        self._store = {}
        for m, v in (st.get("materials") or {}).items():
            loops, paths = {}, {}
            for k, sh in v.get("sheets", {}).items():
                ls = loops_from_list(sh.get("loops", []))
                loops[int(k)] = ls
                paths[int(k)] = paths_from_list(sh.get("paths", []), {l.id: l for l in ls})
            self._store[m] = {"sig": v.get("sig", ""), "loops": loops, "paths": paths}
        self.extra, self.sheet_loops, self.sheet_paths = {}, {}, {}
        for k, e in (st.get("extra") or {}).items():
            ls = loops_from_list(e.get("loops", []))
            self.extra[int(k)] = e["meta"]
            self.sheet_loops[int(k)] = ls
            self.sheet_paths[int(k)] = paths_from_list(e.get("paths", []), {l.id: l for l in ls})
        self._extra_n = int(st.get("extra_n", len(self.extra)))
        self._pending_ui = st.get("ui")
        self._sig = ""                                      # следующий показ страницы подтянет сохранённое состояние
        self._sig_mat = ""

    LKIND = {"outer": "контур детали", "inner": "сквозные", "drill": "сверловка", "pocket": "паз / выборка"}

    def _fill_layers(self):
        """Слои текущего листа: по ним удобно выбрать все отверстия одной глубины, все пазы и т. п."""
        info: dict = {}
        for l in self.sheet_loops.get(self._cur_sheet(), []):
            d = info.setdefault(l.layer or "—", {"n": 0, "kind": l.kind, "depth": l.depth, "dia": l.diameter})
            d["n"] += 1
        order = {"outer": 0, "inner": 1, "drill": 2, "pocket": 3}
        self.lst_layers.blockSignals(True)
        self.lst_layers.clear()
        for name, d in sorted(info.items(), key=lambda kv: (order.get(kv[1]["kind"], 9), kv[1]["depth"], kv[0])):
            txt = f"{name} — {self.LKIND.get(d['kind'], d['kind'])}"
            if d["kind"] in ("drill", "pocket"):
                txt += f", гл. {d['depth']:g} мм" if d["depth"] else ""
                if d["kind"] == "drill" and d["dia"]:
                    txt += f", Ø{d['dia']:g}"
            txt += f" · {d['n']} шт"
            it = QListWidgetItem(txt)
            it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked if name in self.view.hidden_layers else Qt.Checked)
            self.lst_layers.addItem(it)
        self.lst_layers.blockSignals(False)

    def _layer_toggled(self, it):
        self._chk_changed = True
        self.view.set_layer_visible(it.data(Qt.UserRole), it.checkState() == Qt.Checked)

    def _layer_clicked(self, it):
        if self._chk_changed:
            self._chk_changed = False
            return
        name = it.data(Qt.UserRole)
        self.view.select_layer(name)
        self.lb_sel.setText(f"Выделен слой {name}. Нажмите «Создать траектории» и выберите режим.")

    def _cur_machine(self):
        i = self.cb_machine.currentIndex()
        ms = getattr(self, "machines", [])
        return ms[i] if 0 <= i < len(ms) else None

    def _cur_sheet(self) -> int:
        d = self.cb_sheet.currentData()
        return int(d) if d is not None else 0

    def _dims(self, i: int | None = None):
        """Размер листа (W, H): у отдельного листа — по детали, иначе из раскладки."""
        i = self._cur_sheet() if i is None else i
        if i in self.extra:
            return self.extra[i]["w"], self.extra[i]["h"]
        c = getattr(self, "_ctx", None) or {}
        return c.get("sheet_w") or 2800, c.get("sheet_h") or 2070

    def _rebuild_sheet_combo(self, select=None, n_real: int | None = None):
        cur = self.cb_sheet.currentData() if select is None else select
        n_real = n_real if n_real is not None else len(self._ctx.get("sheets") or [])
        self.cb_sheet.blockSignals(True)
        self.cb_sheet.clear()
        for i in range(n_real):
            self.cb_sheet.addItem(f"Лист {i + 1}", i)
        for key, e in sorted(self.extra.items()):
            self.cb_sheet.addItem(e["name"], key)
        j = self.cb_sheet.findData(cur) if cur is not None else -1
        self.cb_sheet.setCurrentIndex(j if j >= 0 else 0)
        self.cb_sheet.blockSignals(False)
        self.btn_unextra.setEnabled(self._cur_sheet() in self.extra)

    def _cut_apart(self):
        """Вырезать деталь отдельно: новый лист этого станка с одной деталью у нуля и её траекториями."""
        i = self._cur_sheet()
        loops = {l.id: l for l in self.sheet_loops.get(i, [])}
        ids = self.view.selected_ids()
        parts = sorted({loops[k].part for k in ids if k in loops and loops[k].part >= 0})
        if not parts:
            QMessageBox.information(self, "Вырезать отдельно", "Выделите деталь на листе (клик по контуру; удобно режим «Выбор: вся деталь»).")
            return
        if len(parts) > 6 and QMessageBox.question(self, "Вырезать отдельно", f"Создать {len(parts)} отдельных листов?") != QMessageBox.Yes:
            return
        margin = 10.0                                   # отступ детали от нуля стола, мм (поле для выхода фрезы)
        src_paths = self.sheet_paths.get(i, [])
        key = None
        moved = 0
        for part in parts:
            key = 1000 + self._extra_n
            self._extra_n += 1
            nl, np_, w, h, nm = detach_part(self.sheet_loops.get(i, []), src_paths, part, key, margin)
            self.extra[key] = {"name": f"Отдельно: {nm} ({self._extra_n})", "w": w, "h": h}
            self.sheet_loops[key] = nl
            self.sheet_paths[key] = np_
            moved += len(np_)
        self._rebuild_sheet_combo(select=key)
        self._sheet_changed()
        self.lb_sel.setText(f"Создан отдельный лист: деталей {len(parts)}, траекторий перенесено {moved}. " +
                            ("Нажмите «Сохранить G-код…»." if moved else "У детали не было траекторий — создайте их на этом листе."))

    # ----- перетаскивание деталей мышью
    def _snap_gap(self) -> float:
        """Отступ при привязке: диаметр выбранной фрезы (не меньше 1 мм), без фрезы — 6 мм."""
        try:
            t = self._chosen_tool()
            return max(1.0, float(t.diameter)) if t is not None else 6.0
        except Exception:  # noqa: BLE001
            return 6.0

    def _outside_parts(self, i: int) -> set:
        from ..cam.dragsnap import is_outside, part_boxes
        W, H = self._dims(i)
        return {k for k, b in part_boxes(self.sheet_loops.get(i, [])).items() if is_outside(b, W, H)}

    def _push_undo(self, i: int):
        loops = self.sheet_loops.get(i, [])
        paths = self.sheet_paths.get(i, [])
        self._undo.append((i, list(loops), [(l, l.pts.copy()) for l in loops], list(paths), [(p, p.start_xy) for p in paths]))
        del self._undo[:-30]

    def _undo_move(self):
        if not self._undo:
            self.lb_sel.setText("Отменять нечего.")
            return
        i, loops, pts, paths, starts = self._undo.pop()
        for l, p in pts:
            l.pts = p
        for p, s in starts:
            p.start_xy = s
        self.sheet_loops[i] = loops
        self.sheet_paths[i] = paths
        if self._cur_sheet() == i:
            self._sheet_changed()
        self.lb_sel.setText("Перенос отменён.")

    def _shift_parts(self, i: int, parts, dx: float, dy: float):
        loops = self.sheet_loops.get(i, [])
        moved = {l.id for l in loops if l.part in parts}
        for l in loops:
            if l.id in moved:
                l.pts = l.pts + np.array([dx, dy])
        for p_ in self.sheet_paths.get(i, []):
            if p_.loop.id in moved and p_.start_xy is not None:
                p_.start_xy = (p_.start_xy[0] + dx, p_.start_xy[1] + dy)

    def _nudge(self, dx: float, dy: float):
        i = self._cur_sheet()
        by_id = {l.id: l for l in self.sheet_loops.get(i, [])}
        parts = {by_id[k].part for k in self.view.selected_ids() if k in by_id and by_id[k].part >= 0}
        if parts:
            self._on_parts_moved(sorted(parts), dx, dy)

    def _on_parts_moved(self, parts: list, dx: float, dy: float):
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        from ..cam.dragsnap import find_place, is_outside, part_boxes
        i = self._cur_sheet()
        self._push_undo(i)
        self._shift_parts(i, set(parts), dx, dy)
        W, H = self._dims(i)
        outs = sorted(set(parts) & self._outside_parts(i))
        if outs:
            drop = {p_.loop.id for p_ in self.sheet_paths.get(i, []) if p_.loop.part in outs}
            self.sheet_paths[i] = [p_ for p_ in self.sheet_paths.get(i, []) if p_.loop.id not in drop]   # траектории на такую деталь не нужны
            self._sheet_changed()
            menu = QMenu(self)
            head = menu.addAction(f"⚠ Деталь вышла за границы листа (деталей: {len(outs)})")
            head.setEnabled(False)
            menu.addSeparator()
            a_del = menu.addAction("Удалить из программы станка (контуры, слои, траектории)")
            a_ign = menu.addAction("Игнорировать — оставить за листом, траектории не создаются")
            a_back = menu.addAction("Вернуть в лист (на ближайшее свободное место)")
            act = menu.exec(QCursor.pos())
            if act is a_del:
                loops = self.sheet_loops.get(i, [])
                self.sheet_loops[i] = [l for l in loops if l.part not in outs]
                self._sheet_changed()
                self.lb_sel.setText(f"Удалено деталей из программы станка: {len(outs)}. Ctrl+Z — вернуть.")
            elif act is a_back:
                gap = self._snap_gap()
                fail = 0
                for part in outs:
                    boxes = part_boxes(self.sheet_loops.get(i, []))
                    others = [b for k, b in boxes.items() if k != part and not is_outside(b, W, H)]
                    r = find_place(boxes[part], others, W, H, gap)
                    if r is None:
                        fail += 1
                    else:
                        self._shift_parts(i, {part}, r[0], r[1])
                self._sheet_changed()
                if fail:
                    QMessageBox.warning(self, "Вернуть в лист",
                                        f"⚠ Для деталей без места: {fail}. Подходящей свободной области на листе нет — "
                                        "верните деталь вручную, удалите её или оставьте за листом (траектории на неё не создаются).")
                else:
                    self.lb_sel.setText("Деталь возвращена на свободное место листа.")
            else:
                self.lb_sel.setText("Деталь за листом: траектории на неё не создаются. Ctrl+Z — отменить перенос.")
            return
        self._sheet_changed()
        self.lb_sel.setText(f"Перенесено деталей: {len(parts)}; траектории пересчитаны. Ctrl+Z — отменить.")

    def _move_part(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout
        i = self._cur_sheet()
        loops = self.sheet_loops.get(i, [])
        by_id = {l.id: l for l in loops}
        ids = self.view.selected_ids()
        parts = {by_id[k].part for k in ids if k in by_id and by_id[k].part >= 0}
        if not parts:
            QMessageBox.information(self, "Сдвинуть деталь", "Выделите деталь на листе (клик по контуру; удобно режим «Выбор: вся деталь»).")
            return
        m = self._cur_machine()
        W, H = self._dims(i)
        ex, ey = ((1.0, 0.0), (0.0, 1.0))
        if m is not None:
            _, _, (ex, ey) = m.table_geometry(W, H)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Сдвинуть деталей: {len(parts)}")
        f = QFormLayout(dlg)
        sx, sy = QDoubleSpinBox(), QDoubleSpinBox()
        for w_ in (sx, sy):
            w_.setRange(-5000, 5000)
            w_.setDecimals(2)
            w_.setSuffix(" мм")
        f.addRow("По X станка", sx)
        f.addRow("По Y станка", sy)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        dx = sx.value() * ex[0] + sy.value() * ey[0]
        dy = sx.value() * ex[1] + sy.value() * ey[1]
        moved = {l.id for l in loops if l.part in parts}
        for l in loops:
            if l.id in moved:
                l.pts = l.pts + np.array([dx, dy])
        for p_ in self.sheet_paths.get(i, []):
            if p_.loop.id in moved and p_.start_xy is not None:
                p_.start_xy = (p_.start_xy[0] + dx, p_.start_xy[1] + dy)
        self._sheet_changed()
        self.lb_sel.setText(f"Деталей сдвинуто: {len(parts)} (X {sx.value():g}, Y {sy.value():g} мм).")

    def _load_cut_map(self):
        from PySide6.QtWidgets import QFileDialog
        from ..cam.dxf_map import load_cut_map
        fn, _ = QFileDialog.getOpenFileName(self, "DXF-карта раскроя", "", "DXF (*.dxf *.DXF)")
        if not fn:
            return
        try:
            w, h, loops, nm = load_cut_map(fn)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "DXF-карта", f"Не удалось прочитать файл: {e}")
            return
        key = 1000 + self._extra_n
        self._extra_n += 1
        for l in loops:
            l.sheet = key
        self.extra[key] = {"name": f"Карта: {nm} ({self._extra_n})", "w": w, "h": h}
        self.sheet_loops[key] = loops
        self.sheet_paths[key] = []
        self._rebuild_sheet_combo(select=key)
        self._sheet_changed()
        self.lb_sel.setText(f"Загружена карта «{nm}»: лист {w:g}×{h:g} мм, контуров {len(loops)}. Выберите фрезу и создайте траектории.")

    def _remove_extra(self):
        i = self._cur_sheet()
        if i not in self.extra:
            return
        if QMessageBox.question(self, "Отдельный лист", f"Убрать «{self.extra[i]['name']}» вместе с траекториями?") != QMessageBox.Yes:
            return
        self.extra.pop(i, None)
        self.sheet_loops.pop(i, None)
        self.sheet_paths.pop(i, None)
        self._rebuild_sheet_combo(select=0)
        self._sheet_changed()

    def _sheet_changed(self, *_):
        i = self._cur_sheet()
        self.view.set_data(*self._dims(i), self.sheet_loops.get(i, []),
                           self.sheet_paths.get(i, []), machine=self._cur_machine())
        self.btn_unextra.setEnabled(i in self.extra)
        self._machine_changed()
        self._fill_layers()
        self._fill_paths()

    def _select_all(self):
        self.view.select_ids([i for i, it in self.view.items_by_id.items() if it.isVisible()])

    def _selection(self, ids: list):
        n_out = sum(1 for i in ids if self.view.loops[i].kind == "outer")
        self._sync_tree_to_loops(ids)
        n_back = sum(1 for i in ids if getattr(self.view.loops[i], "back", False))
        self.lb_sel.setText(f"Выбрано контуров: {len(ids)} (внешних {n_out}, прочих {len(ids) - n_out}). "
                            "Выберите фрезу в списке и нажмите «Создать траектории»."
                            + (f"\n⚠ С обратной стороны: {n_back} (пурпурный пунктир) — режется на перевёрнутой детали." if n_back else ""))

    OPNAME = {"cut": "Рез", "pocket": "Выборка", "drill": "Сверление", "engrave": "Гравировка", "relief": "Рельеф"}

    @classmethod
    def path_label(cls, k: int, p) -> str:
        """«12. Рез · снаружи», «7. Сверление Ø5 гл.6», «3. Выборка гл.8»."""
        t = cls.OPNAME.get(p.op, p.op)
        if p.op == "cut":
            t += " · " + {"out": "снаружи", "in": "внутри", "on": "по линии"}.get(p.real_side, "")
        elif p.op == "drill":
            t += f" Ø{p.loop.size:g}"
        if p.depth_value > 0:
            t += f" гл.{p.depth_value:g}"
        return f"{k + 1}. {t} {PLUNGE_SYMBOL.get(p.plunge, '')}"

    def _sync_tree_to_loops(self, ids: list):
        """Контуры, выбранные на листе → подсветить их траектории в списке (и на листе)."""
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        idset = set(ids)
        ks = [k for k, p in enumerate(lst) if p.loop.id in idset]
        if not ks:
            return
        want = set(ks)
        first = None
        self.paths.blockSignals(True)
        self.paths.clearSelection()
        for g in range(self.paths.topLevelItemCount()):
            grp = self.paths.topLevelItem(g)
            for j in range(grp.childCount()):
                ch = grp.child(j)
                if int(ch.data(0, Qt.UserRole)) in want:
                    ch.setSelected(True)
                    grp.setExpanded(True)
                    first = first or ch
        self.paths.blockSignals(False)
        if first is not None:
            self.paths.scrollToItem(first)
        self.view.set_highlight(ks, scroll=False)

    def _update_3d(self):
        """Передать 3D-виду станок, размеры листа, толщину и включённые траектории (пересчёт — только если вкладка открыта)."""
        i = self._cur_sheet()
        lst = [p for p in self.sheet_paths.get(i, []) if p.enabled]
        th = max([p.thickness for p in lst] + [float((self._ctx or {}).get("thickness") or 0.0)] + [0.0]) or 16.0
        self.view3d.set_data(self._cur_machine(), *self._dims(i), th, lst)

    def _fill_paths(self, select: list | None = None):
        from PySide6.QtWidgets import QTreeWidgetItem
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        keep = set(select) if select is not None else set(self._selected_ks())
        issues = self._issues()
        bad_tips: dict = {}
        for i_ in issues:
            if i_.k >= 0:
                bad_tips.setdefault(i_.k, []).append(i_.text)
        self.view.set_problems(set(bad_tips))
        self.paths.blockSignals(True)
        self.paths.clear()
        groups: dict = {}
        for k, p in enumerate(lst):
            key = f"{p.tool.number}|{p.tool.name}|{p.tool.diameter:g}"
            g = groups.get(key)
            if g is None:
                g = QTreeWidgetItem([f"№{p.tool.number} {p.tool.name} Ø{p.tool.diameter:g}"])
                g.setData(0, Qt.UserRole + 1, key)
                g.setIcon(0, kind_icon(p.tool.kind, 24))
                self.paths.addTopLevelItem(g)
                groups[key] = g
            it = QTreeWidgetItem([self.path_label(k, p), ""])
            it.setData(0, Qt.UserRole, k)
            if k in bad_tips:
                it.setText(0, "⚠ " + it.text(0))
                it.setForeground(0, QBrush(QColor(230, 80, 70)))
                it.setToolTip(0, "\n".join(bad_tips[k]))
            self._style_state(it, p.enabled)
            g.addChild(it)
            if k in keep:
                it.setSelected(True)
        for key, g in groups.items():
            g.setText(0, g.text(0) + f"  · {g.childCount()} шт")
            self._style_state(g, any(lst[int(g.child(j).data(0, Qt.UserRole))].enabled for j in range(g.childCount())))
            g.setExpanded(self._grp_open.get(key, True))
        self.paths.blockSignals(False)
        self.view.set_highlight(sorted(keep), scroll=False)
        self._update_3d()

    @staticmethod
    def _style_state(it, on: bool):
        """Правая колонка: ● включена (зелёная), ○ выключена (серая); клик переключает."""
        it.setText(1, "●" if on else "○")
        it.setForeground(1, QBrush(QColor(255, 122, 26) if on else QColor(120, 126, 138)))
        it.setTextAlignment(1, Qt.AlignCenter)
        it.setToolTip(1, "Включена — клик отключит" if on else "Выключена — клик включит")
        f = it.font(0)
        f.setStrikeOut(not on)
        it.setFont(0, f)

    def _path_clicked(self, it, col: int):
        if col != 1:
            return
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        if it.parent() is None:                                 # группа: переключает все свои траектории
            ks = [int(it.child(j).data(0, Qt.UserRole)) for j in range(it.childCount())]
            on = not any(lst[k].enabled for k in ks)
        else:
            ks = [int(it.data(0, Qt.UserRole))]
            on = not lst[ks[0]].enabled
        for k in ks:
            lst[k].enabled = on
        QTimer.singleShot(0, lambda: self._refresh_view(select=self._selected_ks()))

    def _selected_ks(self) -> list:
        ks = set()
        for it in self.paths.selectedItems():
            if it.parent() is None:
                ks.update(int(it.child(j).data(0, Qt.UserRole)) for j in range(it.childCount()))
            else:
                ks.add(int(it.data(0, Qt.UserRole)))
        return sorted(ks)

    def _refresh_view(self, select: list | None = None):
        i = self._cur_sheet()
        sel = self.view.selected_ids()
        self.view.set_data(*self._dims(i), self.sheet_loops.get(i, []),
                           self.sheet_paths.get(i, []), keep_view=True, machine=self._cur_machine())
        self.view.select_ids([x for x in sel])
        self._fill_paths(select)

    def _reorder_paths(self, ks: list, target: int, after: bool):
        from ..cam.paths import reorder_paths
        i = self._cur_sheet()
        new, sel = reorder_paths(self.sheet_paths.get(i, []), ks, target, after)
        self.sheet_paths[i] = new
        self._refresh_view(select=sel)

    def _sort_menu(self):
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        from ..cam.paths import SORTS, sort_paths
        i = self._cur_sheet()
        if not self.sheet_paths.get(i):
            return
        menu = QMenu(self)
        acts = {menu.addAction(t): k for k, t in SORTS.items()}
        a = menu.exec(QCursor.pos())
        if a is not None:
            self.sheet_paths[i] = sort_paths(self.sheet_paths[i], acts[a])
            self._refresh_view()
            self.lb_sel.setText("Порядок обработки изменён: " + SORTS[acts[a]] + ".")

    def _move_paths(self, delta: int):
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        ks = self._selected_ks()
        if not ks:
            return
        sel = set(ks)
        order = ks if delta < 0 else ks[::-1]
        for k in order:
            j = k + delta
            if 0 <= j < len(lst) and j not in sel:
                lst[k], lst[j] = lst[j], lst[k]
                sel.discard(k)
                sel.add(j)
        self._refresh_view(select=sorted(sel))

    def _clear_paths(self):
        i = self._cur_sheet()
        n = len(self.sheet_paths.get(i, []))
        if n and QMessageBox.question(self, "Очистить список", f"Удалить все траектории листа ({n})?") == QMessageBox.Yes:
            self.sheet_paths[i] = []
            self._refresh_view()

    def _chosen_tool(self):
        it = self.lst_tools.currentItem()
        return self.tools[int(it.data(Qt.UserRole))] if it is not None else None

    def _rules_key(self) -> str:
        return "auto_rules/" + (self.cb_machine.currentText() or "default")

    def _load_rules(self):
        import json
        from PySide6.QtCore import QSettings
        from ..cam.autoplan import AutoRules
        try:
            return AutoRules.from_dict(json.loads(str(QSettings("CatNesting", "CatNesting").value(self._rules_key(), "") or "{}")))
        except Exception:  # noqa: BLE001
            return AutoRules()

    def _machine_tools(self) -> list:
        mach = self.cb_machine.currentText()
        return [t for t in self.tools if (not t.machine or not mach or t.machine == mach) and t.kind in READY_KINDS and not t.is_profile]

    def _edit_rules(self) -> bool:
        import json
        from PySide6.QtCore import QSettings
        d = AutoRulesDialog(sorted(self._machine_tools(), key=lambda t: t.number), self._load_rules(), self.cb_machine.currentText(), self)
        if d.exec() != QDialog.Accepted:
            return False
        QSettings("CatNesting", "CatNesting").setValue(self._rules_key(), json.dumps(d.values().to_dict()))
        return True

    def _make_auto(self):
        from PySide6.QtCore import QSettings
        from ..cam.autoplan import build_paths, plan, summary
        if not QSettings("CatNesting", "CatNesting").contains(self._rules_key()) and not self._edit_rules():
            return                                                    # первый запуск на станке: сначала правила
        rules = self._load_rules()
        c = self._ctx
        th = c.get("thickness") or 0.0
        if th <= 0:
            th = 16.0
            QMessageBox.information(self, "Толщина плиты", "Толщина материала не задана — принято 16 мм (Материалы → Толщина).")
        mach = self.cb_machine.currentText()
        cur = self._cur_sheet()
        sheets = sorted(k for k in self.sheet_loops if k < 1000) if rules.all_sheets else [cur]
        m = self._cur_machine()
        total = 0
        skipped_all: list = []
        lines = []
        last_summary = ""
        for i in sheets:
            loops = list(self.sheet_loops.get(i, []))
            bad = self._outside_parts(i)
            if bad:
                loops = [l for l in loops if l.part not in bad]
            lst = self.sheet_paths.setdefault(i, [])
            have = {p.loop.id for p in lst}
            try:
                o = m.table_geometry(*self._dims(i))[1] if m else (0.0, 0.0)
            except Exception:  # noqa: BLE001
                o = (0.0, 0.0)
            steps, skipped = plan(loops, rules, self.tools, th, mach, have, o, self._dims(i))
            new = build_paths(steps, rules, th)
            if rules.replace and new:
                ids = {p.loop.id for p in new}
                keep = {p.loop.id: p.start_xy for p in lst if p.loop.id in ids}
                lst[:] = [p for p in lst if p.loop.id not in ids]
                for p in new:
                    if keep.get(p.loop.id) is not None:
                        p.start_xy = keep[p.loop.id]
            lst.extend(new)
            total += len(new)
            skipped_all += skipped
            if len(sheets) > 1 and new:
                lines.append(f"Лист {i + 1}: {len(new)}")
            if i == cur:
                last_summary = summary(steps, skipped)
        self._refresh_view()
        msg = f"Автоматически создано траекторий: {total}."
        n_back = sum(1 for l, why in skipped_all if getattr(l, "back", False))
        if n_back:
            msg += f"\n⚠ Пропущено обработок с обратной стороны: {n_back} (подсвечены на листе пурпурным)."
            skipped_all = [(l, w) for l, w in skipped_all if not getattr(l, "back", False)]
        if len(sheets) == 1:
            msg += "\n" + last_summary
        elif lines:
            msg += " " + "; ".join(lines)
        self.lb_sel.setText(msg)
        if skipped_all:
            det = "\n".join(f"• {l.name or 'контур'} ({l.layer}): {why}" for l, why in skipped_all[:12])
            QMessageBox.warning(self, "Автоматический режим", f"{msg}\n\nНе создано для {len(skipped_all)} контуров:\n{det}" + ("\n…" if len(skipped_all) > 12 else ""))
        elif n_back:
            QMessageBox.warning(self, "Автоматический режим", msg)
        elif total == 0:
            QMessageBox.information(self, "Автоматический режим", "Новых траекторий нет: у всех контуров они уже созданы (включите «Заменять…» в правилах) или операции выключены.")

    def _make(self):
        if self.mode == "auto":
            self._make_auto()
            return
        ids = self.view.selected_ids()
        if not ids:
            QMessageBox.information(self, "Создание траекторий", "Выделите контуры на листе: кликом или рамкой.")
            return
        bad = self._outside_parts(self._cur_sheet())
        if bad:
            n0 = len(ids)
            ids = [k for k in ids if self.view.loops[k].part not in bad]
            if not ids:
                QMessageBox.warning(self, "Создание траекторий", "⚠ Выделенные детали выходят за границы листа — траектории на них не создаются. Верните деталь в лист или удалите её.")
                return
            if len(ids) < n0:
                self.lb_sel.setText(f"⚠ Пропущено контуров деталей за границей листа: {n0 - len(ids)}.")
        tool = self._chosen_tool()
        if tool is None:
            QMessageBox.information(self, "Создание траекторий", "Выберите фрезу в списке инструментов.")
            return
        c = self._ctx
        th = c.get("thickness") or 0.0
        if th <= 0:
            th = 16.0
            QMessageBox.information(self, "Толщина плиты", "Толщина материала не задана — принято 16 мм (Материалы → Толщина).")
        from ..cam.tools import tool_warnings
        w = tool_warnings(tool, c.get("diameter") or 0.0, th)
        if tool.kind not in READY_KINDS:
            w.append("Этот тип фрезы пока не рабочий: траектория строится как для прямой.")
        if w and QMessageBox.question(self, "Проверьте фрезу", "\n".join(w) + "\n\nВы уверены?") != QMessageBox.Yes:
            return
        kinds = {self.view.loops[k].kind for k in ids}
        dop = "drill" if kinds == {"drill"} else "pocket" if kinds == {"pocket"} else "cut"
        md = MakeDialog(len(ids), tool, {k: v for k, v in getattr(self, "_last_make", {}).items() if k != "op"}, self, dop)
        if md.exec() != QDialog.Accepted:
            return
        mk = md.values()
        self._last_make = mk
        cl = {"conv": False, "climb": True}.get(mk["climb"], tool.clockwise)
        if mk.get("single"):
            from ..cam.paths import single_pass_warnings
            dep = mk["depth"] if mk["depth"] > 0 else th + tool.extra_depth
            sw = single_pass_warnings(tool, dep)
            if sw and QMessageBox.question(self, "Рез в 1 проход", "\n".join(sw) + "\n\nВсё равно создать?") != QMessageBox.Yes:
                return
        i = self._cur_sheet()
        lst = self.sheet_paths.setdefault(i, [])
        have = {p.loop.id for p in lst}
        made = skipped = 0
        narrow: list = []
        loops = {l.id: l for l in self.sheet_loops.get(i, [])}
        m = self._cur_machine()
        try:
            o = m.table_geometry(*self._dims(i))[1] if m else (0.0, 0.0)
        except Exception:
            o = (0.0, 0.0)
        entries: dict = {}
        if mk.get("order") == "anchor":                               # «к самой большой»: порядок и точки врезания по всему листу
            from ..cam.cutorder import plan_for_loops
            _po, entries, _pm = plan_for_loops(list(loops.values()), self._dims(i))
            pos = {k: n for n, k in enumerate(_po)}
            ppos = {loops[k].part: n for k, n in pos.items() if k in loops}           # место детали в порядке реза
            rank = {"drill": 0, "pocket": 1, "inner": 2, "outer": 3}
            order = [l.id for l in sorted((loops[k] for k in ids), key=lambda l: (ppos.get(l.part, 1e9), rank.get(l.kind, 3), l.id))]
        else:
            order = [l.id for l in order_loops([loops[k] for k in ids], mk.get("order", "default"), o)]
        backs = [k for k in order if getattr(loops[k], "back", False)]
        if backs:                                                  # пазы с обратной стороны: предупредить, дать выбор
            bx = QMessageBox(self)
            bx.setIcon(QMessageBox.Warning)
            bx.setWindowTitle("Обратная сторона")
            bx.setText(f"Среди выбранных контуров обработок с ОБРАТНОЙ стороны: {len(backs)} (слой B_…).\n"
                       "Их надо резать на перевёрнутой детали. Создать траектории для них?")
            b_all = bx.addButton("Создать для всех", QMessageBox.AcceptRole)
            b_skip = bx.addButton("Только лицевая сторона", QMessageBox.ActionRole)
            bx.addButton("Отмена", QMessageBox.RejectRole)
            bx.exec()
            if bx.clickedButton() is b_skip:
                order = [k for k in order if k not in backs]
                if not order:
                    return
            elif bx.clickedButton() is not b_all:
                return
        dup = 0
        replaced = 0
        replace = False
        add_more = False
        n_have = sum(1 for k in order if k in have)
        if n_have:                                                 # у части контуров траектории уже есть — спросить, что делать
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle("Траектории уже есть")
            box.setText(f"У контуров, у которых уже есть траектории: {n_have}.\nЧто сделать с новой траекторией (фреза, направление, глубина — как в этом окне)?")
            b_rep = box.addButton("Заменить старые", QMessageBox.AcceptRole)
            b_add = box.addButton("Добавить ещё одну", QMessageBox.ActionRole)
            box.addButton("Пропустить", QMessageBox.RejectRole)
            b_cancel = box.addButton("Отмена", QMessageBox.DestructiveRole)
            box.exec()
            if box.clickedButton() is b_cancel:
                return
            replace = box.clickedButton() is b_rep
            add_more = box.clickedButton() is b_add
        for k in order:
            if k in have and not replace and not add_more:
                dup += 1
                continue
            p = default_path(loops[k], tool, th, climb=cl, op=mk["op"], side=mk["side"], depth=mk["depth"], allowance=mk.get("allowance", 0.0), single_pass=bool(mk.get("single")),
                             last_pass=mk.get("last", -1.0))
            p.first_pass = mk.get("first", -1.0)
            if loops[k].id in entries and loops[k].kind == "outer":
                p.start_xy = (float(entries[loops[k].id][0]), float(entries[loops[k].id][1]))
            if p.contour() is None:
                skipped += 1
                _pp = np.vstack([loops[k].pts, loops[k].pts[:1]])
                _per = float(np.hypot(*np.diff(_pp, axis=0).T).sum())
                narrow.append(2 * loops[k].area / max(_per, 1e-9))
                continue
            if k in have and replace:
                j = next(n for n, q in enumerate(lst) if q.loop.id == k)
                p.start_xy = lst[j].start_xy                      # точка врезания остаётся
                lst[j] = p
                replaced += 1
            else:
                lst.append(p)
            made += 1
        self._refresh_view()
        msg = f"Создано траекторий: {made}" + (f" (из них заменено: {replaced})." if replaced else ".")
        if skipped:
            msg += f" Не создано {skipped}: фреза Ø{tool.diameter:g} не помещается в контур"
            if narrow:
                msg += f" (ширина самого узкого ≈ {min(narrow):.1f} мм; шире ≈ {max(narrow):.1f} мм)"
            msg += "."
            if narrow and max(narrow) > tool.diameter * 1.1:
                msg += (f"\n⚠ Часть контуров по размеру шире фрезы, но смещение построить не удалось — вероятно, дефект контура в DXF "
                        f"(повторяющиеся вершины, самопересечение). Контуры не потеряны: они остались на листе без траектории. Пришлите файл — разберём.")
        n_open = getattr(self.sheet_loops.get(i), "skipped_open", 0)
        if n_open:
            msg += f" Незамкнутых линий (пазы) пропущено: {n_open}."
        if dup:
            msg += f" Уже были траектории у контуров: {dup} (повторно не создаются — удалите старую в списке)."
        self.lb_sel.setText(msg)
        if made == 0 or skipped or dup:                       # молча пропускать нельзя: объясняем причину всплывающим окном
            QMessageBox.warning(self, "Создание траекторий", msg if made or skipped or dup else "Траектории не созданы.")

    def _edit_path(self):
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        ks = [k for k in self._selected_ks() if 0 <= k < len(lst)]
        if not ks:
            return
        d = PathDialog(lst[ks[0]], self.tools, self)
        if d.exec() != QDialog.Accepted:
            return
        d.apply()
        src = lst[ks[0]]
        for k in ks[1:]:                       # несколько траекторий: параметры первой переносятся на остальные (кроме названия и точки врезания)
            p = lst[k]
            for fld in ("tool", "op", "depth_value", "side", "climb", "plunge", "thickness", "depth_extra", "last_pass", "first_pass", "feed", "plunge_feed", "allowance", "single_pass", "tabs", "tab_w", "tab_h"):
                setattr(p, fld, getattr(src, fld))
        self._refresh_view(select=ks)

    def _del_path(self):
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        ks = [k for k in self._selected_ks() if 0 <= k < len(lst)]
        if not ks:
            return
        if len(ks) > 1 and QMessageBox.question(self, "Удалить", f"Удалить траекторий: {len(ks)}?") != QMessageBox.Yes:
            return
        for k in sorted(ks, reverse=True):
            del lst[k]
        self._refresh_view(select=[])

    def _esc_tools(self):
        """Esc из любого места вкладки: выйти из рулетки / режима точки врезания."""
        if self.btn_meas.isChecked():
            self.btn_meas.setChecked(False)
        elif self.btn_start.isChecked():
            self.btn_start.setChecked(False)

    def _meas_mode(self, on: bool):
        if on and self.btn_start.isChecked():
            self.btn_start.setChecked(False)
        self.view.set_mode("measure" if on else "select")
        if on:
            self.view.setFocus()
            self.lb_sel.setText("Рулетка: кликните первую точку, ведите ко второй — пунктир и размер; второй клик фиксирует, Esc — сбросить.")

    def _start_mode(self, on: bool):
        if on and getattr(self, "btn_meas", None) is not None and self.btn_meas.isChecked():
            self.btn_meas.setChecked(False)
        self.view.set_mode("start" if on else "select")
        if on:
            self.view.setFocus()
            self.lb_sel.setText("Точка врезания: кликните у внешнего контура (Ctrl — разрешить и внутренние; Shift — к середине отрезка; Alt — к углам/четвертям). G — выключить, Esc — выход.")

    def _start_picked(self, k: int, x: float, y: float):
        lst = self.sheet_paths.get(self._cur_sheet(), [])
        if 0 <= k < len(lst):
            lst[k].start_xy = (x, y)
            self.view.redraw_path(k)                      # только эта траектория, без перерисовки всего листа
            self._update_3d()
            self.lb_sel.setText(f"Точка врезания траектории {k + 1} задана вручную ({x:.1f}; {y:.1f}).")

    def _issues(self):
        i = self._cur_sheet()
        lst = self.sheet_paths.get(i, [])
        if not lst:
            return []
        try:
            m = self.machines[self.cb_machine.currentIndex()] if self.machines else None
            W, H = self._dims(i)
            return preflight_check(lst, m, W, H, self._outside_parts(i))
        except Exception:
            return []

    def _show_checks(self):
        iss = self._issues()
        if not self.sheet_paths.get(self._cur_sheet()):
            QMessageBox.information(self, "Проверка", "Нет траекторий на этом листе.")
        elif iss:
            QMessageBox.warning(self, "Проверка перед G-кодом", f"Найдено предупреждений: {len(iss)}\n\n{format_issues(iss)}\n\nТраектории с предупреждениями отмечены красным ⚠ в списке и на листе.")
        else:
            QMessageBox.information(self, "Проверка перед G-кодом", "✔ Замечаний нет.")

    def _save_program(self):
        from PySide6.QtWidgets import QFileDialog
        from ..cam.post import Post
        from .cam_dialog import list_posts
        i = self._cur_sheet()
        bad = self._outside_parts(i)
        lst = [p_ for p_ in self.sheet_paths.get(i, []) if p_.loop.part not in bad]
        if not lst:
            QMessageBox.information(self, "Программа", "Нет траекторий на этом листе.")
            return
        if len(lst) < len(self.sheet_paths.get(i, [])):
            QMessageBox.warning(self, "Программа", "⚠ Траектории деталей за границей листа в программу не попадут.")
        iss = self._issues()
        if iss:
            r = QMessageBox.warning(self, "Проверка перед G-кодом", f"Найдено предупреждений: {len(iss)}\n\n{format_issues(iss)}\n\nВсё равно сохранить программу?",
                                    QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if r != QMessageBox.Yes:
                return
        m = self.machines[self.cb_machine.currentIndex()] if self.machines else None
        posts = list_posts()
        pick = None
        if m is not None and m.post:
            pick = next((path for _t, path in posts if os.path.basename(path) == m.post), None)
        if pick is None and posts:
            from PySide6.QtWidgets import QInputDialog
            names = [t for t, _ in posts]
            n, ok = QInputDialog.getItem(self, "Пост-процессор", "Выберите пост (или задайте в «Станки…»):", names, 0, False)
            if not ok:
                return
            pick = posts[names.index(n)][1]
        if pick is None:
            QMessageBox.information(self, "Программа", "Не найден пост-процессор.")
            return
        post = Post.from_file(pick)
        c = self._ctx
        text, warns = paths_program(lst, post, f"{c.get('material', 'sheet')} {self.extra[i]['name'] if i in self.extra else f'лист {i + 1}'}", *self._dims(i),
                                    m, m.home_z if m else 50.0, m.clearance if m else 5.0)
        if not text:
            QMessageBox.warning(self, "Программа", "\n".join(warns) or "Пустая программа.")
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Сохранить программу", (f"деталь_{i - 999}" if i in self.extra else f"лист_{i + 1}") + f".{post.extension}", f"*.{post.extension}")
        if not fn:
            return
        with open(fn, "w", encoding="ascii", newline="") as fh:
            fh.write(text)
        QMessageBox.information(self, "Программа", f"Сохранено: {fn}" + ("\n\n" + "\n".join(warns) if warns else ""))


class CamTab(QWidget):
    """Вкладка «ЧПУ»: по странице на каждый станок (своя ориентация, свой список фрез, все листы раскроя)."""
    back_requested = Signal()
    machines_requested = Signal()
    names_changed = Signal()

    def __init__(self, get_context, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QTabWidget
        self._phase = "paths"
        self.get_context = get_context
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.btn_add = QPushButton("+")
        self.btn_add.setToolTip("Добавить станок")
        self.btn_add.setFixedWidth(34)
        self.btn_add.clicked.connect(self._add_machine)
        self.tabs.setCornerWidget(self.btn_add, Qt.TopLeftCorner)
        self.tabs.currentChanged.connect(self._tab_changed)
        lay.addWidget(self.tabs)
        self._names: list[str] = []

    def refresh(self):
        from PySide6.QtCore import QSettings
        ms = load_machines()
        names = [m.name for m in ms]
        if names != self._names:
            cur = self.tabs.tabText(self.tabs.currentIndex()) if self.tabs.count() else str(
                QSettings("CatNesting", "CatNesting").value("machine_current", "") or "")
            self.tabs.blockSignals(True)
            for k in reversed(range(self.tabs.count())):
                w = self.tabs.widget(k)
                self.tabs.removeTab(k)
                w.deleteLater()
            for m in ms:
                pg = MachinePage(self.get_context, m.name)
                pg.set_phase(self._phase)
                pg.machines_requested.connect(self._machines_dialog)
                k = self.tabs.addTab(pg, m.name)
                self.tabs.tabBar().setTabButton(k, QTabBar.RightSide, self._close_button(m.name))
            self._names = names
            if cur in names:
                self.tabs.setCurrentIndex(names.index(cur))
            self.tabs.blockSignals(False)
        pg = self.tabs.currentWidget()
        if pg is not None:
            pg.refresh()
        self.names_changed.emit()

    def set_phase(self, phase: str):
        self._phase = phase
        for k in range(self.tabs.count()):
            pg = self.tabs.widget(k)
            if pg is not None and hasattr(pg, "set_phase"):
                pg.set_phase(phase)

    def export_state(self) -> dict:
        """Всё, что сделано на вкладке ЧПУ: траектории, фрезы, отдельные листы и карты раскроя — по станкам."""
        import dataclasses
        pages = {}
        for k in range(self.tabs.count()):
            pg = self.tabs.widget(k)
            if pg is not None and hasattr(pg, "export_state"):
                pages[self.tabs.tabText(k)] = pg.export_state()
        return {"v": 1, "tools": [dataclasses.asdict(t) for t in load_tools()], "machines": pages,
                "machine": self.tabs.tabText(self.tabs.currentIndex()) if self.tabs.count() else ""}

    def import_state(self, st: dict):
        from ..cam.tools import Tool
        have = {(t.name, t.diameter, t.number, t.machine) for t in load_tools()}
        tools = load_tools()
        for d in st.get("tools", []):                       # фрезы проекта, которых нет в базе, добавляются
            t = Tool.from_dict(d)
            if (t.name, t.diameter, t.number, t.machine) not in have:
                tools.append(t)
        save_tools(tools)
        self.refresh()
        for k in range(self.tabs.count()):
            pg = self.tabs.widget(k)
            data = (st.get("machines") or {}).get(self.tabs.tabText(k))
            if pg is not None and hasattr(pg, "import_state"):
                pg.tools = load_tools()
                if data:
                    pg.import_state(data)
        names = [self.tabs.tabText(k) for k in range(self.tabs.count())]
        if st.get("machine") in names:
            self.tabs.setCurrentIndex(names.index(st["machine"]))
        pg = self.tabs.currentWidget()
        if pg is not None:
            pg.refresh()

    def _tab_changed(self, i: int):
        from PySide6.QtCore import QSettings
        if i >= 0:
            QSettings("CatNesting", "CatNesting").setValue("machine_current", self.tabs.tabText(i))
            pg = self.tabs.widget(i)
            if pg is not None:
                pg.refresh()

    def _close_button(self, name: str) -> QWidget:
        """Маленький тихий крестик в стиле интерфейса (вместо стандартной красной кнопки Qt)."""
        b = QPushButton("×")
        b.setFixedSize(18, 18)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(f"Удалить станок «{name}»")
        b.setStyleSheet("QPushButton{background:transparent;border:none;border-radius:9px;color:#8a93a3;font-size:14px;padding:0;}"
                        "QPushButton:hover{background:rgba(255,122,26,0.25);color:#ffffff;}")
        b.clicked.connect(lambda *_: self._close_machine(self._names.index(name)) if name in self._names else None)
        return b

    def _machines_dialog(self):
        self.machines_requested.emit()          # окно «Станки…» открывается синхронно
        self.refresh()                          # после закрытия — обновить вкладки

    def _add_machine(self):
        from PySide6.QtWidgets import QInputDialog
        from ..cam.machine import Machine, save_machine
        ms = load_machines()
        name, ok = QInputDialog.getText(self, "Новый станок", "Название станка:")
        name = name.strip()
        if not ok or not name:
            return
        if any(m.name.lower() == name.lower() for m in ms):
            QMessageBox.information(self, "Новый станок", "Станок с таким названием уже есть.")
            return
        cur = self.tabs.tabText(self.tabs.currentIndex()) if self.tabs.count() else ""
        base = next((m for m in ms if m.name == cur), None)
        d = base.to_dict() if base else {}
        d["name"] = name
        save_machine(Machine.from_dict(d))
        if base is not None and any(t.machine == cur for t in load_tools()) and QMessageBox.question(
                self, "Фрезы", f"Скопировать фрезы станка «{cur}» на «{name}»?") == QMessageBox.Yes:
            import dataclasses
            tools = load_tools()
            tools += [dataclasses.replace(t, machine=name) for t in tools if t.machine == cur]
            save_tools(tools)
        self.refresh()
        if name in self._names:
            self.tabs.setCurrentIndex(self._names.index(name))
        QMessageBox.information(self, "Новый станок", "Станок создан по образцу текущего. Ориентацию, размеры стола и пост настройте в «Станки…».")

    def _close_machine(self, i: int):
        from ..cam.machine import delete_machine
        if self.tabs.count() <= 1:
            QMessageBox.information(self, "Станки", "Нужен хотя бы один станок.")
            return
        name = self.tabs.tabText(i)
        if QMessageBox.question(self, "Удалить станок", f"Удалить станок «{name}»? Его фрезы останутся в базе, но показываться не будут.") != QMessageBox.Yes:
            return
        delete_machine(name)
        self.refresh()
