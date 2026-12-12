"""Окно при запуске: создать проект (имя -> файл проекта создаётся сам), открыть существующий или пропустить."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout)

from .. import BRAND, BRAND_CREDIT, BRAND_TAGLINE, __version__
from .i18n import T


class StartDialog(QDialog):
    """После exec(): .action in ("new", "open", "skip"), .name, .folder."""

    def __init__(self, folder: str, suggested: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{BRAND} — " + T("Новый проект"))
        self.setMinimumWidth(520)
        self.action = "skip"
        self.folder = folder
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        t = QLabel(f"<div style='font-size:34px; font-weight:700; letter-spacing:1px'>{BRAND}</div>"
                   f"<div style='font-size:15px'>{BRAND_TAGLINE}</div>")
        lay.addWidget(t)
        c = QLabel(f"<span style='color:gray'>v{__version__} · {BRAND_CREDIT}</span>")
        lay.addWidget(c)
        lay.addWidget(QLabel(T("Назовите проект — файл проекта создастся сам в папке проектов.")))
        self.ed = QLineEdit(suggested)
        self.ed.selectAll()
        lay.addWidget(self.ed)
        row = QHBoxLayout()
        self.lbl = QLabel()
        self.lbl.setWordWrap(True)
        row.addWidget(self.lbl, 1)
        b = QPushButton(T("Изменить…"))
        b.clicked.connect(self._pick)
        row.addWidget(b)
        lay.addLayout(row)
        self._show_folder()
        btns = QHBoxLayout()
        b_open = QPushButton(T("Открыть проект…"))
        b_open.clicked.connect(lambda: self._done("open"))
        b_skip = QPushButton(T("Без проекта"))
        b_skip.clicked.connect(lambda: self._done("skip"))
        b_new = QPushButton(T("Создать проект"))
        b_new.setObjectName("RunButton")
        b_new.setDefault(True)
        b_new.clicked.connect(lambda: self._done("new"))
        btns.addWidget(b_open)
        btns.addWidget(b_skip)
        btns.addStretch(1)
        btns.addWidget(b_new)
        lay.addLayout(btns)

    def _show_folder(self):
        self.lbl.setText(T("Папка проектов") + f": <b>{self.folder}</b>")

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, T("Папка проектов"), self.folder)
        if d:
            self.folder = d
            self._show_folder()

    def _done(self, action: str):
        self.action = action
        self.name = self.ed.text().strip()
        if action == "new" and not self.name:
            self.ed.setFocus()
            return
        self.accept()
