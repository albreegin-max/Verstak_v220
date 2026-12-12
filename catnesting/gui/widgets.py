"""Небольшие общие виджеты интерфейса."""
from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QFormLayout, QToolButton, QVBoxLayout, QWidget


class Section(QWidget):
    """Сворачиваемый раздел панели: заголовок со стрелкой и форма внутри. Состояние запоминается."""

    def __init__(self, title: str, expanded: bool = True, parent=None):
        super().__init__(parent)
        self.title = title
        self._key = "section_" + title
        try:
            saved = QSettings("CatNesting", "CatNesting").value(self._key, None)
            if saved is not None:
                expanded = str(saved).lower() in ("1", "true", "yes")
        except Exception:  # noqa: BLE001
            pass
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 2)
        lay.setSpacing(2)
        self.head = QToolButton()
        self.head.setObjectName("SectionHead")
        self.head.setCheckable(True)
        self.head.setChecked(expanded)
        self.head.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setFocusPolicy(Qt.NoFocus)
        self.head.setSizePolicy(self.head.sizePolicy().horizontalPolicy(), self.head.sizePolicy().verticalPolicy())
        self.head.toggled.connect(self._toggle)
        lay.addWidget(self.head)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(8, 2, 4, 6)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setVerticalSpacing(5)
        self.form.setHorizontalSpacing(8)
        lay.addWidget(self.body)
        self._update()

    def _update(self):
        on = self.head.isChecked()
        self.head.setText(("▾  " if on else "▸  ") + self.title)
        self.body.setVisible(on)

    def _toggle(self, on: bool):
        self._update()
        try:
            QSettings("CatNesting", "CatNesting").setValue(self._key, bool(on))
        except Exception:  # noqa: BLE001
            pass


def set_row_visible(form: QFormLayout, field: QWidget, on: bool):
    """Показывает/скрывает строку формы целиком (подпись и поле)."""
    lab = form.labelForField(field)
    if lab is not None:
        lab.setVisible(on)
    field.setVisible(on)
