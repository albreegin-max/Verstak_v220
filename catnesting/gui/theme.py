"""Оформление CatNesting в стиле Котоорганайзера / iOS: тёмные скруглённые карточки,
боковая панель, салатовый акцент, тёмная/светлая тема по системе."""
from __future__ import annotations

import os
import sys
import tempfile

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPixmap

DARK = {
    "bg": "#181a1f", "side": "#131519", "card": "#212329", "card2": "#2b2e35",
    "border": "rgba(255,255,255,20)",
    "text": "#cfd2d9", "sub": "#8a8f9b", "hover": "rgba(255,255,255,18)", "press": "rgba(255,255,255,32)",
    "sel": "#303b2c", "accent": "#7da95a", "accent2": "#8db96a", "onacc": "#10140c",
    "canvas": (26, 28, 33), "tip": "#25272d", "ok": "#7fbf8c", "bad": "#d9776e",
}
LIGHT = {
    "bg": "#eff0f3", "side": "#e1e3e8", "card": "#fafbfc", "card2": "#e8eaee",
    "border": "rgba(0,0,0,26)",
    "text": "#23262c", "sub": "#666b76", "hover": "rgba(0,0,0,14)", "press": "rgba(0,0,0,24)",
    "sel": "#dfe9d3", "accent": "#7aa65a", "accent2": "#8bb46b", "onacc": "#10160a",
    "canvas": (226, 228, 235), "tip": "#fafafc", "ok": "#1e8e56", "bad": "#d63e33",
}

TECH_FONT = ""     # чертёжный шрифт для номеров на холсте (ISOCPEUR / GOST type A / Bahnschrift, если установлены)

QSS = """
* { font-family: "@font", "Segoe UI", "Noto Sans", sans-serif; font-size: 13px; }
QMainWindow, QDialog { background: @bg; }
QWidget { color: @text; }
QSplitter::handle { background: transparent; }
QLabel { background: transparent; }

QToolBar#SideBar { background: @side; border: none; padding: 10px 10px; spacing: 4px; }
QToolBar#SideBar::separator { background: transparent; height: 8px; }
QToolBar#SideBar QLabel#Brand { font-size: 17px; font-weight: 600; padding-left: 6px; }
QToolBar#SideBar QLabel#Head { color: @sub; font-size: 11px; font-weight: 600; padding: 10px 0 0 6px; }
QToolBar#SideBar QToolButton { background: @card; border: none; border-radius: 12px; padding: 8px 4px;
    font-weight: 600; color: @text; }
QToolBar#SideBar QToolButton:hover { background: @card2; }
QToolBar#SideBar QToolButton:pressed { background: @press; }
QToolBar#SideBar QToolButton:checked { background: @accent; color: @onacc; }
QToolBar#SideBar QToolButton:disabled { background: transparent; color: @sub; }
QToolBar#SideBar QToolButton#DangerTool { background: #c0392b; color: #ffffff; }
QToolBar#SideBar QToolButton#DangerTool:hover { background: #d9503f; }
QPushButton#DangerBtn { background: #c0392b; color: #ffffff; font-weight: 700; border: none; border-radius: 8px; }
QPushButton#DangerBtn:hover { background: #d9503f; }
QToolBar#SideBar QToolButton#PrimaryTool { background: @accent; color: @onacc; }
QToolBar#SideBar QToolButton#PrimaryTool:hover { background: @accent2; }
QToolBar#SideBar QToolButton#PrimaryTool:disabled { background: @card; color: @sub; }

#Panel, #RightScroll { background: @card; border: 1px solid @border; border-radius: 18px; }
#Center { background: transparent; }
QScrollArea#RightScroll > QWidget > QWidget { background: transparent; }

QGroupBox { background: @card2; border: none; border-radius: 14px; margin-top: 18px;
            padding: 16px 12px 12px 12px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; color: @sub; background: transparent; }

QMenuBar { background: transparent; padding: 4px 8px 0 8px; }
QMenuBar::item { background: transparent; padding: 6px 12px; border-radius: 10px; }
QMenuBar::item:selected { background: @hover; }
QTabBar { background: transparent; }
QTabBar::tab { background: @card2; color: @text; border: none; border-radius: 11px; padding: 6px 8px 6px 14px;
    margin: 5px 3px 2px 3px; font-weight: 600; }
QTabBar::tab:selected { background: @accent; color: @onacc; }
QTabBar::tab:hover:!selected { background: @hover; }
QTabBar#ProjTabs::tab { background: transparent; border: 1px solid @border; padding: 4px 6px 4px 12px; margin: 2px 3px 0 3px;
    font-weight: 600; }
QTabBar#ProjTabs::tab:selected { background: @card; border: 1px solid @accent; color: @text; }
QTabBar#ProjTabs::tab:hover:!selected { background: @hover; }
QToolButton#SectionHead { background: transparent; border: none; border-bottom: 1px solid @border; border-radius: 0;
    padding: 5px 2px; text-align: left; font-weight: 600; color: @text; }
QToolButton#SectionHead:hover { color: @accent; }
QToolButton#ModeBtn, QToolButton#ModeBtn:checked { background: transparent; border: 1px solid @border; padding: 4px 14px;
    font-weight: 600; color: @sub; }
QToolButton#ModeBtn:checked { background: @accent; color: @onacc; border: 1px solid @accent; }
QToolButton#ModeBtn:hover:!checked { background: @hover; color: @text; }
QTabBar#MainTabs::tab { background: transparent; border: none; border-bottom: 2px solid transparent; padding: 5px 18px;
    margin: 0 4px; font-weight: 600; font-size: 14px; color: @sub; }
QTabBar#MainTabs::tab:selected { border-bottom: 2px solid @accent; color: @text; }
QTabBar#MainTabs::tab:hover:!selected { color: @text; }
QTabBar QToolButton#TabClose { background: transparent; border: none; border-radius: 8px; padding: 0 5px; font-size: 11px;
    font-weight: 600; color: @sub; }
QTabBar QToolButton#TabClose:hover { background: @press; color: @text; }
QToolButton#TabAdd { background: @card2; border: none; border-radius: 11px; padding: 3px 11px; margin-top: 3px;
    font-size: 16px; font-weight: 600; }
QToolButton#TabAdd:hover { background: @accent; color: @onacc; }
QMenu { background: @card; border: 1px solid @border; border-radius: 12px; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 14px; border-radius: 8px; }
QMenu::item:selected { background: @sel; color: @text; }
QMenu::item:disabled { color: @sub; }
QMenu::separator { height: 1px; background: @border; margin: 5px 8px; }
QToolButton#GuideBtn, QToolButton#GuideBtn:checked { background: @card2; border: none; border-radius: 12px; padding: 7px 12px;
    font-weight: 600; }
QToolButton#GuideBtn:hover { background: @hover; }
QPushButton { background: @card2; border: none; border-radius: 12px; padding: 9px 14px; font-weight: 600; }
QPushButton:hover { background: @hover; }
QPushButton:pressed { background: @press; }
QPushButton:disabled { color: @sub; }
QPushButton#RunButton { border: none; color: @onacc; font-size: 16px; font-weight: 600; border-radius: 16px;
    background: @accent; }
QPushButton#RunButton:hover { background: @accent2; }
QPushButton#RunButton:disabled { background: @card2; color: @sub; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background: @card; border: 1px solid @border; border-radius: 10px;
    padding: 5px 10px; selection-background-color: @accent; selection-color: @onacc; min-height: 22px; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid @accent; }
QComboBox QAbstractItemView { background: @card; border: 1px solid @border; selection-background-color: @sel;
    selection-color: @text; outline: none; padding: 4px; }

QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 28px; border: none;
    border-top-right-radius: 10px; border-bottom-right-radius: 10px; background: transparent; }
QComboBox::down-arrow { image: url(@arrowdown); width: 12px; height: 12px; }
QSpinBox, QDoubleSpinBox { padding-right: 26px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 24px;
    border: none; background: transparent; border-top-right-radius: 10px; margin: 2px 2px 0 0; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
    width: 24px; border: none; background: transparent; border-bottom-right-radius: 10px; margin: 0 2px 2px 0; }
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::down-button:hover { background: @hover; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(@arrowup); width: 9px; height: 9px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(@arrowdown); width: 9px; height: 9px; }
QCheckBox { spacing: 10px; background: transparent; }
QCheckBox::indicator, QTableView::indicator, QListView::indicator { width: 20px; height: 20px; border-radius: 6px;
    border: 2px solid @sub; background: transparent; }
QCheckBox::indicator:hover { border: 2px solid @accent; }
QCheckBox::indicator:checked, QTableView::indicator:checked, QListView::indicator:checked {
    background: @accent; border: 2px solid @accent; image: url(@checkicon); }

QTableWidget, QListWidget, QTextEdit { background: @card; border: 1px solid @border; border-radius: 14px; padding: 4px;
    outline: none; }
QTableWidget { gridline-color: transparent; }
QTableWidget::item { padding: 3px 6px; border: none; border-bottom: 1px solid @border; }
QTableWidget::item:selected, QTableWidget::item:selected:active, QTableWidget::item:selected:!active,
QListWidget::item:selected, QListWidget::item:selected:active, QListWidget::item:selected:!active {
    background: @sel; color: @text; }
QListWidget::item { padding: 8px 8px; border-radius: 8px; }
QListWidget::item:hover { background: @hover; }
QHeaderView::section { background: transparent; color: @sub; border: none; padding: 8px 4px; font-weight: 600; }
QTableCornerButton::section { background: transparent; border: none; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: @press; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: @sub; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: @press; border-radius: 4px; min-width: 30px; }
QScrollBar::handle:horizontal:hover { background: @sub; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

Canvas { border: 1px solid @border; border-radius: 18px; }
#StatsCard { background: @card; border: 1px solid @border; border-radius: 16px; padding: 12px 16px; }
QProgressBar { background: @card2; border: none; border-radius: 6px; text-align: center; min-height: 14px; }
QProgressBar::chunk { background: @accent; border-radius: 6px; }
QStatusBar { background: transparent; color: @sub; }
QToolTip { background: @tip; color: @text; border: 1px solid @border; padding: 6px 8px; }
QMessageBox { background: @bg; }
"""


def system_is_light() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return int(winreg.QueryValueEx(key, "AppsUseLightTheme")[0]) == 1
    except OSError:
        return False


def _check_icon(color: str, tag: str) -> str:
    """Рисует белую/тёмную галочку для включённых флажков и возвращает путь к PNG."""
    path = os.path.join(tempfile.gettempdir(), f"CatNesting_check_{tag}.png").replace("\\", "/")
    pm = QPixmap(40, 40)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 5.5)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.drawLine(10, 21, 17, 28)
    p.drawLine(17, 28, 30, 12)
    p.end()
    pm.save(path, "PNG")
    return path


def _arrow_icon(color: str, up: bool, tag: str) -> str:
    path = os.path.join(tempfile.gettempdir(), f"CatNesting_arrow_{'up' if up else 'down'}_{tag}.png").replace("\\", "/")
    pm = QPixmap(40, 40)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 5.5)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    if up:
        p.drawPolyline([QPointF(9, 25), QPointF(20, 14), QPointF(31, 25)])
    else:
        p.drawPolyline([QPointF(9, 15), QPointF(20, 26), QPointF(31, 15)])
    p.end()
    pm.save(path, "PNG")
    return path


def history_icon(redo: bool, color: str):
    """Иконка «назад»/«вперёд» (изогнутая стрелка) нужного цвета."""
    from PySide6.QtGui import QIcon, QPainterPath
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 6.0)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    if redo:
        p.translate(64, 0)
        p.scale(-1, 1)
    path = QPainterPath()
    path.moveTo(20, 20)
    path.cubicTo(44, 12, 56, 28, 50, 44)       # дуга уходит вправо-вниз
    p.drawPath(path)
    p.drawPolyline([QPointF(30, 8), QPointF(18, 20), QPointF(32, 31)])
    p.end()
    return QIcon(pm)


def apply_theme(app, mode: str = "auto") -> dict:
    """mode: auto (как в системе) / dark / light. Возвращает палитру цветов темы."""
    light = system_is_light() if mode == "auto" else mode == "light"
    t = LIGHT if light else DARK
    app.setStyle("Fusion")
    global TECH_FONT
    from PySide6.QtGui import QFontDatabase
    have = set(QFontDatabase.families())
    ui_font = next((f for f in ("Bahnschrift", "Segoe UI", "Noto Sans") if f in have), "Segoe UI")
    TECH_FONT = next((f for f in ("ISOCPEUR", "GOST type A", "GOST Common", "Bahnschrift", "Consolas") if f in have), "")
    app.setFont(QFont(ui_font, 10))

    pal = QPalette()
    c = QColor
    pal.setColor(QPalette.Window, c(t["bg"]))
    pal.setColor(QPalette.WindowText, c(t["text"]))
    pal.setColor(QPalette.Base, c(t["card"]))
    pal.setColor(QPalette.AlternateBase, c(t["card2"]))
    pal.setColor(QPalette.Text, c(t["text"]))
    pal.setColor(QPalette.Button, c(t["card2"]))
    pal.setColor(QPalette.ButtonText, c(t["text"]))
    pal.setColor(QPalette.Highlight, c(t["sel"]))
    pal.setColor(QPalette.HighlightedText, c(t["text"]))
    pal.setColor(QPalette.ToolTipBase, c(t["tip"]))
    pal.setColor(QPalette.ToolTipText, c(t["text"]))
    pal.setColor(QPalette.PlaceholderText, c(t["sub"]))
    app.setPalette(pal)

    tag = "light" if light else "dark"
    qss = QSS.replace("@font", ui_font).replace("@checkicon", _check_icon(t["onacc"], tag))
    qss = qss.replace("@arrowdown", _arrow_icon(t["sub"], False, tag)).replace("@arrowup", _arrow_icon(t["sub"], True, tag))
    for k in sorted(t, key=len, reverse=True):      # сначала длинные имена: @card2 раньше @card
        if isinstance(t[k], str):
            qss = qss.replace("@" + k, t[k])
    app.setStyleSheet(qss)
    out = dict(t)
    out["light"] = light
    return out
