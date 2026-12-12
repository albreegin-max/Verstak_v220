"""Вкладка «ЧПУ»: станок, фрезы, режимы создания траекторий, список траекторий. Этап 1 (каркас)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton,
                               QRadioButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ..cam.machine import ORIENT, ORIGINS, Z_REFS, load_machines
from ..cam.tools import KINDS, MAT_GROUPS, PLUNGE, Tool, load_tools, save_tools
from .widgets import Section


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

    def __init__(self, tool: Tool, groups: list[str], parent=None):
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
        f.addRow("Название", self.name)
        f.addRow("Группа", self.group)
        f.addRow("Тип фрезы", self.kind)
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

    def result_tool(self) -> Tool:
        return Tool(self.name.text().strip() or "Фреза", self.group.currentText().strip() or "Концевые", self.kind.currentData(),
                    self.dia.value(), self.cutlen.value(), self.stepz.value(), self.stepover.value(), self.extra.value(),
                    self.num.value(), float(self.rpm.value()), self.feed.value() * 1000.0, self.pfeed.value() * 1000.0,
                    self.plunge.currentData(), self.angle.value(), self.cw.currentIndex() == 1,
                    [g for g, c in self.mats.items() if c.isChecked()])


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
        s.form.addRow("Группа", self.cb_group)
        self.lst_tools = QListWidget()
        self.lst_tools.setMinimumHeight(130)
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
        s = Section("Режим траекторий", True)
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
        groups = sorted({t.group for t in self.tools}) or ["Концевые"]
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
        self.lst_tools.clear()
        c = self.get_context() or {}
        for t in self.tools:
            if g in ("", "Все") or t.group == g:
                self.lst_tools.addItem(t.title + f"  ({KINDS[t.kind]}, {t.feed / 1000:g} м/мин)")
                self.lst_tools.item(self.lst_tools.count() - 1).setData(Qt.UserRole, self.tools.index(t))
        from ..cam.tools import suggest_tools
        sug = suggest_tools(self.tools, c.get("diameter", 0) or 0, c.get("thickness", 0) or 0)
        self.lb_tool_hint.setText("Подходят под раскладку: " + (", ".join(f"№{t.number}" for t in sug) if sug else "нет подходящих"))

    def _selected(self) -> int:
        it = self.lst_tools.currentItem()
        return int(it.data(Qt.UserRole)) if it is not None else -1

    def _groups(self):
        return sorted({t.group for t in self.tools}) or ["Концевые"]

    def _new_tool(self):
        d = ToolDialog(Tool(), self._groups(), self)
        if d.exec() == QDialog.Accepted:
            self.tools.append(d.result_tool())
            save_tools(self.tools)
            self.refresh()

    def _edit_tool(self):
        i = self._selected()
        if i < 0:
            return
        d = ToolDialog(self.tools[i], self._groups(), self)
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
