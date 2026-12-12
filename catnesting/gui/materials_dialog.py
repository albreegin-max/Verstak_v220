"""Окно «Списки материалов»: группы (ЛДСП, МДФ, Фанера, ХДФ…) и материалы в них. У каждого материала свой размер листа,
отступы, лимит листов, направление текстуры, цвет или текстура."""
from __future__ import annotations

import copy

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.materials import Library, Material
from ..core.textures import KIND_NAMES, KINDS, material_tile, to_b64
from .i18n import T


def tile_pixmap(m: Material, size: int = 0) -> QPixmap:
    img = material_tile(m.texture, m.color, m.image_b64, m.texture_vertical).convert("RGBA")
    qi = QImage(img.tobytes("raw", "RGBA"), img.width, img.height, QImage.Format_RGBA8888).copy()
    pm = QPixmap.fromImage(qi)
    return pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation) if size else pm


def _dspin(lo, hi, val, suffix=" мм"):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(1)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class MaterialsDialog(QDialog):
    def __init__(self, library: Library, current: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(T("Списки материалов"))
        self.resize(900, 560)
        self.lib = copy.deepcopy(library)
        self._loading = False
        self._cur: Material | None = None

        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(22, 22))
        self.tree.currentItemChanged.connect(self._on_select)
        left.addWidget(self.tree, 1)
        row = QHBoxLayout()
        for text, fn in (("Группа +", self._add_group), ("Материал +", self._add_material),
                         ("Копия", self._dup), ("Удалить", self._delete)):
            b = QPushButton(T(text))
            b.clicked.connect(lambda _c=False, f=fn: f())
            row.addWidget(b)
        left.addLayout(row)
        root.addLayout(left, 2)

        right = QVBoxLayout()
        form = QFormLayout()
        self.e_name = QLineEdit()
        self.cb_group = QComboBox()
        self.cb_group.setEditable(True)
        self.sp_w, self.sp_h = _dspin(10, 20000, 2800), _dspin(10, 20000, 2070)
        self.sp_margin, self.sp_gap, self.sp_tool = _dspin(0, 500, 10), _dspin(0, 200, 5), _dspin(0, 100, 0)
        self.sp_thick = _dspin(0, 100, 0)
        self.sp_count = QSpinBox()
        self.sp_count.setRange(0, 1000)
        self.sp_count.setSpecialValueText(T("сколько потребуется"))
        self.cb_dir = QComboBox()
        self.cb_dir.addItems([T("Горизонтально (вдоль длины)"), T("Вертикально (вдоль ширины)")])
        self.cb_tex = QComboBox()
        for k in KINDS + ["image"]:
            self.cb_tex.addItem(T(KIND_NAMES[k]), k)
        self.btn_color = QPushButton(T("Цвет…"))
        self.btn_image = QPushButton(T("Своя картинка…"))
        self.preview = QLabel()
        self.preview.setFixedSize(160, 100)
        self.preview.setStyleSheet("border-radius: 10px;")
        for label, w in (("Название", self.e_name), ("Группа", self.cb_group), ("Длина листа (X)", self.sp_w),
                         ("Ширина листа (Y)", self.sp_h), ("Отступ от края", self.sp_margin),
                         ("Расстояние между деталями", self.sp_gap), ("Диаметр фрезы", self.sp_tool),
                         ("Толщина, мм (0 — не задана)", self.sp_thick), ("Лимит листов", self.sp_count), ("Направление текстуры", self.cb_dir),
                         ("Вид текстуры", self.cb_tex)):
            form.addRow(T(label), w)
        crow = QHBoxLayout()
        crow.addWidget(self.btn_color)
        crow.addWidget(self.btn_image)
        crow.addWidget(self.preview)
        crow.addStretch(1)
        form.addRow(crow)
        right.addLayout(form)
        note = QLabel(T("Текстуры условные; чтобы использовать свою, выберите «Своя картинка…». "
                        "Размеры листов в заготовках типовые — поправьте под свои."))
        note.setWordWrap(True)
        right.addWidget(note)
        right.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton(T("Готово"))
        ok.clicked.connect(self.accept)
        cancel = QPushButton(T("Отмена"))
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        row.addWidget(ok)
        right.addLayout(row)
        root.addLayout(right, 3)

        for w in (self.e_name, self.sp_w, self.sp_h, self.sp_margin, self.sp_gap, self.sp_tool, self.sp_count, self.sp_thick):
            (w.textEdited if isinstance(w, QLineEdit) else w.valueChanged).connect(self._store)
        self.cb_group.editTextChanged.connect(self._store)
        self.cb_dir.currentIndexChanged.connect(self._store)
        self.cb_tex.currentIndexChanged.connect(self._store)
        self.btn_color.clicked.connect(self._pick_color)
        self.btn_image.clicked.connect(self._pick_image)
        self._fill(current)

    # ---------------------------------------------------------------- дерево
    def _fill(self, select: str = ""):
        self.tree.blockSignals(True)
        self.tree.clear()
        target = None
        for g, ms in self.lib.groups.items():
            gi = QTreeWidgetItem([g])
            gi.setData(0, Qt.UserRole, ("g", g))
            f = gi.font(0)
            f.setBold(True)
            gi.setFont(0, f)
            self.tree.addTopLevelItem(gi)
            for m in ms:
                it = QTreeWidgetItem([m.name])
                it.setData(0, Qt.UserRole, ("m", m.name))
                it.setIcon(0, QIcon(tile_pixmap(m, 22)))
                gi.addChild(it)
                if m.name == select:
                    target = it
            gi.setExpanded(True)
        self.tree.blockSignals(False)
        if target is None and self.lib.first() is not None:
            target = self.tree.topLevelItem(0).child(0) if self.tree.topLevelItemCount() and \
                self.tree.topLevelItem(0).childCount() else None
        if target is not None:
            self.tree.setCurrentItem(target)
        else:
            self._cur = None
            self._set_enabled(False)

    def _set_enabled(self, on: bool):
        for w in (self.e_name, self.cb_group, self.sp_w, self.sp_h, self.sp_margin, self.sp_gap, self.sp_tool,
                  self.sp_count, self.sp_thick, self.cb_dir, self.cb_tex, self.btn_color, self.btn_image):
            w.setEnabled(on)

    def _on_select(self, cur, _prev):
        data = cur.data(0, Qt.UserRole) if cur else None
        if not data or data[0] != "m":
            self._cur = None
            self._set_enabled(False)
            return
        m = self.lib.find(data[1])
        self._cur = m
        self._loading = True
        self._set_enabled(True)
        self.e_name.setText(m.name)
        self.cb_group.clear()
        self.cb_group.addItems(list(self.lib.groups))
        self.cb_group.setCurrentText(m.group)
        self.sp_w.setValue(m.width)
        self.sp_h.setValue(m.height)
        self.sp_margin.setValue(m.margin)
        self.sp_gap.setValue(m.gap)
        self.sp_tool.setValue(m.tool_diameter)
        self.sp_count.setValue(m.count)
        self.sp_thick.setValue(m.thickness)
        self.cb_dir.setCurrentIndex(1 if m.texture_vertical else 0)
        self.cb_tex.setCurrentIndex(max(0, self.cb_tex.findData(m.texture)))
        self._loading = False
        self._refresh_preview()

    def _refresh_preview(self):
        if self._cur is not None:
            self.preview.setPixmap(tile_pixmap(self._cur).scaled(160, 100, Qt.KeepAspectRatioByExpanding,
                                                                 Qt.SmoothTransformation).copy(0, 0, 160, 100))

    def _store(self, *_a):
        m = self._cur
        if m is None or self._loading:
            return
        new_name = self.e_name.text().strip()
        if new_name and new_name != m.name and self.lib.find(new_name) is None:
            m.name = new_name
        g = self.cb_group.currentText().strip() or m.group
        if g != m.group:
            self.lib.groups[m.group] = [x for x in self.lib.groups[m.group] if x is not m]
            m.group = g
            self.lib.groups.setdefault(g, []).append(m)
        m.width, m.height = self.sp_w.value(), self.sp_h.value()
        m.margin, m.gap, m.tool_diameter = self.sp_margin.value(), self.sp_gap.value(), self.sp_tool.value()
        m.count = self.sp_count.value()
        m.thickness = self.sp_thick.value()
        m.texture_vertical = self.cb_dir.currentIndex() == 1
        m.texture = self.cb_tex.currentData()
        self._refresh_preview()
        # дерево перерисовываем только когда сменились имя или группа
        it = self.tree.currentItem()
        if it is not None and (it.text(0) != m.name or (it.parent() and it.parent().text(0) != m.group)):
            self.tree.blockSignals(True)
            self._fill(m.name)
            self.tree.blockSignals(False)
            self._on_select(self.tree.currentItem(), None)

    def _pick_color(self):
        if self._cur is None:
            return
        c = QColorDialog.getColor(QColor(self._cur.color), self, T("Цвет материала"))
        if c.isValid():
            self._cur.color = c.name()
            if self._cur.texture == "image":
                self._cur.texture = "plain"
                self.cb_tex.setCurrentIndex(self.cb_tex.findData("plain"))
            self._refresh_preview()
            self._fill(self._cur.name)

    def _pick_image(self):
        if self._cur is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, T("Картинка текстуры"), "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        try:
            from PIL import Image
            self._cur.image_b64 = to_b64(Image.open(path))
            self._cur.texture = "image"
            self.cb_tex.setCurrentIndex(self.cb_tex.findData("image"))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, T("Картинка текстуры"), str(e))
            return
        self._refresh_preview()
        self._fill(self._cur.name)

    # ---------------------------------------------------------------- кнопки
    def _add_group(self):
        name, ok = QInputDialog.getText(self, T("Новая группа"), T("Название группы:"))
        name = name.strip()
        if ok and name and name not in self.lib.groups:
            self.lib.groups[name] = []
            self._fill()

    def _current_group(self) -> str:
        it = self.tree.currentItem()
        if it is not None:
            data = it.data(0, Qt.UserRole)
            if data and data[0] == "g":
                return data[1]
            if it.parent() is not None:
                return it.parent().text(0)
        return next(iter(self.lib.groups), "ЛДСП")

    def _add_material(self):
        g = self._current_group()
        m = Material(self.lib.unique_name("Новый материал"), g)
        self.lib.add(m)
        self._fill(m.name)

    def _dup(self):
        if self._cur is None:
            return
        m = copy.deepcopy(self._cur)
        m.name = self.lib.unique_name(m.name + " копия")
        self.lib.add(m)
        self._fill(m.name)

    def _delete(self):
        it = self.tree.currentItem()
        data = it.data(0, Qt.UserRole) if it else None
        if not data:
            return
        if data[0] == "m":
            self.lib.remove(data[1])
        elif not self.lib.groups.get(data[1]):
            self.lib.groups.pop(data[1], None)
        else:
            QMessageBox.information(self, T("Удалить"), T("Сначала удалите материалы из группы."))
            return
        self._cur = None
        self._fill()
