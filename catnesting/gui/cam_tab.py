"""Вкладка «ЧПУ»: станок, фрезы, режимы создания траекторий, список траекторий. Этап 1 (каркас)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton,
                               QRadioButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ..cam.machine import ORIENT, ORIGINS, Z_REFS, load_machines
from ..cam.tools import KINDS, MAT_GROUPS, PLUNGE, READY_KINDS, Tool, load_groups, load_tools, save_groups, save_tools
from .widgets import Section


def kind_pixmap(kind: str, size: int = 56) -> QPixmap:
    """Схематичная картинка фрезы по типу — для понимания человеком (фасонные позже рисуются по контуру)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    k = size / 56.0
    steel, dark, acc = QColor(170, 176, 186), QColor(70, 76, 86), QColor(139, 224, 74)
    p.setPen(QPen(dark, 1.2 * k))
    p.setBrush(steel)
    p.drawRect(QRectF(21 * k, 2 * k, 14 * k, 18 * k))                    # хвостовик
    body = QRectF(18 * k, 20 * k, 20 * k, 32 * k)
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


def kind_icon(kind: str, size: int = 40) -> QIcon:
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

    def __init__(self, tool: Tool, groups: list[str], machines: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Фреза")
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
        self.angle = _d(1, 90, t.ramp_angle, 0, " °")
        self.cw = QComboBox()
        self.cw.addItems(["Против часовой (встречное)", "По часовой (попутное)"])
        self.cw.setCurrentIndex(1 if t.clockwise else 0)
        f.addRow("Станок", self.machine)
        f.addRow("Название", self.name)
        f.addRow("Группа", self.group)
        f.addRow("Тип фрезы", self.kind)
        f.addRow("", self.pic)
        self.lb_ready = QLabel("Этот тип пока не рабочий: параметры сохраняются, траектории по нему не строятся.")
        self.lb_ready.setWordWrap(True)
        f.addRow(self.lb_ready)
        f.addRow("Диаметр", self.dia)
        f.addRow("Рабочая длина", self.cutlen)
        f.addRow("Глубина за проход", self.stepz)
        f.addRow("Шаг выборки (площадь)", self.stepover)
        f.addRow("Доп. глубина (16 → 16,2)", self.extra)
        f.addRow("Номер инструмента", self.num)
        f.addRow("Обороты шпинделя", self.rpm)
        f.addRow("Подача резания", self.feed)
        f.addRow("Подача врезания", self.pfeed)
        f.addRow("Метод врезания", self.plunge)
        f.addRow("Угол наклона врезания", self.angle)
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
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._kind_changed()

    def _kind_changed(self, *_):
        k = self.kind.currentData()
        self.pic.setPixmap(kind_pixmap(k, 64))
        self.lb_ready.setVisible(k not in READY_KINDS)

    def result_tool(self) -> Tool:
        return self._build()

    def _build(self) -> Tool:
        t = Tool(self.name.text().strip() or "Фреза", self.group.currentText().strip() or "Концевые", self.kind.currentData(),
                 self.dia.value(), self.cutlen.value(), self.stepz.value(), self.stepover.value(), self.extra.value(),
                 self.num.value(), float(self.rpm.value()), self.feed.value() * 1000.0, self.pfeed.value() * 1000.0,
                 self.plunge.currentData(), self.angle.value(), self.cw.currentIndex() == 1,
                 [g for g, c in self.mats.items() if c.isChecked()])
        t.machine = self.machine.currentData() or ""
        return t


class CamTab(QWidget):
    """Левая колонка: красная кнопка, станок, фрезы, режим; в центре — лист; справа — список траекторий."""
    back_requested = Signal()
    machines_requested = Signal()

    MODES = [("manual", "Ручной"), ("semi", "Полуавтомат"), ("auto", "Автомат")]

    def __init__(self, get_context, parent=None):
        """get_context() -> dict(thickness, diameter, material, sheet) — данные из раскладки."""
        super().__init__(parent)
        self.get_context = get_context
        self.tools = load_tools()
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        # --- левая колонка
        left = QWidget()
        left.setFixedWidth(340)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.btn_make = QPushButton("▶  Создать траектории")
        self.btn_make.setObjectName("DangerBtn")
        self.btn_make.setMinimumHeight(48)
        self.btn_make.clicked.connect(self._make)
        ll.addWidget(self.btn_make)
        ll.addWidget(self._section_machine())
        ll.addWidget(self._section_tools())
        ll.addWidget(self._section_mode())
        ll.addStretch(1)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFixedWidth(360)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setWidget(left)
        root.addWidget(sa)
        # --- центр
        mid = QVBoxLayout()
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.RichText)
        mid.addWidget(self.info)
        self.view_hint = QLabel("<h2>Лист с траекториями</h2><p>Здесь будет раскладка со слоями, траектории с пятном фрезы,<br>"
                                "стрелками направления и значками врезания.<br><br>"
                                "<i>Раздел в разработке: этап 1 — станок и база фрез; дальше — траектории.</i></p>")
        self.view_hint.setAlignment(Qt.AlignCenter)
        mid.addWidget(self.view_hint, 1)
        root.addLayout(mid, 1)
        # --- правая колонка: траектории
        right = QVBoxLayout()
        right.addWidget(QLabel("<b>Траектории</b> (порядок реза: перетаскивайте)"))
        self.paths = QListWidget()
        self.paths.setDragDropMode(QAbstractItemView.InternalMove)
        self.paths.setMinimumWidth(260)
        right.addWidget(self.paths, 1)
        w = QWidget()
        w.setFixedWidth(280)
        w.setLayout(right)
        root.addWidget(w)
        self.refresh()

    # ----- разделы
    def _section_machine(self) -> QWidget:
        s = Section("Станок", True)
        self.cb_machine = QComboBox()
        self.cb_machine.currentIndexChanged.connect(self._machine_changed)
        self.cb_machine.currentIndexChanged.connect(lambda *_: hasattr(self, "lst_tools") and self._fill_tools())
        b = QPushButton("Станки…")
        b.clicked.connect(self.machines_requested.emit)
        row = QHBoxLayout()
        row.addWidget(self.cb_machine, 1)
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
        bg = QPushButton("Группы…")
        bg.clicked.connect(self._edit_groups)
        grow.addWidget(bg)
        s.form.addRow("Группа", grow)
        self.lst_tools = QListWidget()
        self.lst_tools.setMinimumHeight(190)
        from PySide6.QtCore import QSize
        self.lst_tools.setIconSize(QSize(36, 36))
        self.lst_tools.itemDoubleClicked.connect(lambda *_: self._edit_tool())
        s.form.addRow(self.lst_tools)
        row = QHBoxLayout()
        for text, fn in (("Создать", self._new_tool), ("Изменить", self._edit_tool), ("Удалить", self._del_tool),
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

    def _section_mode(self) -> QWidget:
        s = Section("Режим создания траекторий", True)
        s.setObjectName("FeatureBox")
        s.setAttribute(Qt.WA_StyledBackground, True)
        s.setStyleSheet("#FeatureBox { border: 2px solid #8be04a; border-radius: 10px; background: rgba(139,224,74,0.07); }")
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
        self._set_mode("manual")
        return s

    # ----- логика
    def refresh(self):
        """Вызывается при показе вкладки: подтягивает толщину/диаметр/материал из раскладки и станки."""
        cur = self.cb_machine.currentText()
        self.cb_machine.blockSignals(True)
        self.cb_machine.clear()
        self.machines = load_machines()
        for m in self.machines:
            self.cb_machine.addItem(m.name)
        i = self.cb_machine.findText(cur)
        if i < 0:
            from PySide6.QtCore import QSettings
            i = self.cb_machine.findText(str(QSettings("CatNesting", "CatNesting").value("machine_current", "") or ""))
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
        self.info.setText(f"Материал: <b>{c.get('material', '—')}</b> · толщина плиты: <b>{th:g} мм</b> · "
                          f"диаметр фрезы по раскладке: <b>{dia:g} мм</b>" + ("" if th else
                          " <span style='color:#e0a040'>— толщина не задана (Материалы → Толщина)</span>"))

    def _machine_changed(self, *_):
        i = self.cb_machine.currentIndex()
        if 0 <= i < len(self.machines):
            m = self.machines[i]
            self.lb_machine.setText(f"{ORIENT[m.orientation]}<br>Начало: {ORIGINS[m.origin]} · Z: {Z_REFS[m.z_ref]}")
            from PySide6.QtCore import QSettings
            QSettings("CatNesting", "CatNesting").setValue("machine_current", m.name)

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
                it.setIcon(kind_icon(t.kind, 36))
        from ..cam.tools import suggest_tools
        sug = suggest_tools(self.tools, c.get("diameter", 0) or 0, c.get("thickness", 0) or 0, machine=mach)
        self.lb_tool_hint.setText("Подходят под раскладку: " + (", ".join(f"№{t.number}" for t in sug) if sug else "нет подходящих"))

    def _selected(self) -> int:
        it = self.lst_tools.currentItem()
        return int(it.data(Qt.UserRole)) if it is not None else -1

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

    def _edit_tool(self):
        i = self._selected()
        if i < 0:
            return
        d = ToolDialog(self.tools[i], self._groups(), self._machines(), self)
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
            self.tools.append(Tool(r.name, r.group or "ArtCAM", "straight", r.diameter, max(25.0, 3 * r.diameter), r.step_z or 8,
                                   r.diameter * 0.75, 0.2, len(self.tools) + 1, r.rpm or 18000, r.feed or 6000, r.plunge or 3000))
            n += 1
        save_tools(self.tools)
        self.refresh()
        QMessageBox.information(self, "База ArtCAM", f"Добавлено фрез: {n}. Проверьте тип, рабочую длину и номера — их в файле нет.")

    def _set_mode(self, k: str):
        self.mode = k
        txt = {"manual": "Вы выбираете фрезу и векторы сами. Если фреза не подходит — программа предупредит.",
               "semi": "Кликайте детали в порядке обработки — программа подберёт фрезы и создаст траектории по слоям.",
               "auto": "Программа сама: сначала отверстия и пазы, затем малые детали, потом большие."}[k]
        if hasattr(self, "lb_mode"):
            self.lb_mode.setText(txt)

    def _make(self):
        QMessageBox.information(self, "Создание траекторий", "Создание траекторий — следующий этап разработки (ТЗ записано в docs/CAM_SPEC.md).\n"
                                "Пока можно настроить станок и базу фрез; быстрый G-код — в «Раскладке» (Сохранить → G-код).")
