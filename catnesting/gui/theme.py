"""Оформление Верстака (ребрендинг): «интерфейс на стекле, проект под стеклом». Сдержанное стекло без размытия:
полупрозрачные панели с тонкой светлой кромкой и едва заметным бликом сверху, тонкие контурные иконки,
оранжевый — только для действий, активных инструментов и важных состояний. Шрифт Inter, тёмная/светлая тема."""
from __future__ import annotations

import os
import sys
import tempfile

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPixmap

DARK = {
    "bg": "#0e1014", "side": "#0b0c0f", "card": "#16191e", "card2": "#1d2127",
    "border": "rgba(255,255,255,34)",
    "text": "#e8eaee", "sub": "#8d94a0", "hover": "rgba(255,255,255,15)", "press": "rgba(255,255,255,28)",
    "sel": "#3a2615", "accent": "#ff7a1a", "accent2": "#ff9140", "onacc": "#1a0e04",
    "chk": "rgba(255,122,26,48)",
    # «стекло»: лёгкий блик сверху вниз, без размытия фона (быстро на любом ПК)
    "glass": "qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,17), stop:0.35 rgba(255,255,255,8), stop:1 rgba(255,255,255,5))",
    "inp": "rgba(255,255,255,8)",
    "win": "qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0c0e11, stop:1 #151920)",
    "canvas": (20, 22, 27), "tip": "#1d2127", "ok": "#6fcf97", "bad": "#e5675c",
}
LIGHT = {
    "bg": "#eef0f3", "side": "#e4e7ec", "card": "#ffffff", "card2": "#f1f3f6",
    "border": "rgba(0,0,0,38)",
    "text": "#1b1e24", "sub": "#7b8290", "hover": "rgba(0,0,0,9)", "press": "rgba(0,0,0,18)",
    "sel": "#ffe6d2", "accent": "#ee6a0c", "accent2": "#ff8230", "onacc": "#ffffff",
    "chk": "rgba(238,106,12,38)",
    "glass": "qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,235), stop:1 rgba(255,255,255,170))",
    "inp": "rgba(255,255,255,150)",
    "win": "qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #f4f6f8, stop:1 #e6e9ee)",
    "canvas": (232, 235, 241), "tip": "#ffffff", "ok": "#1e8e56", "bad": "#d63e33",
}

TECH_FONT = ""     # чертёжный шрифт для номеров на холсте (ISOCPEUR / GOST type A / Bahnschrift, если установлены)

QSS = """
* { font-family: "@font"; font-size: 12px; font-weight: 400; }
QMainWindow, QDialog { background: @win; }
QWidget { color: @text; }
QSplitter::handle { background: transparent; }
QLabel { background: transparent; }

QToolBar#SideBar { background: @side; border: none; padding: 8px 8px; spacing: 3px; }
QToolBar#SideBar::separator { background: transparent; height: 6px; }
QToolBar#SideBar QLabel#Brand { font-size: 16px; font-weight: 500; padding-left: 6px; }
QToolBar#SideBar QLabel#Head { color: @sub; font-size: 10px; font-weight: 500; padding: 8px 0 0 6px; }
QToolBar#SideBar QToolButton { background: transparent; border: 1px solid @border; border-radius: 10px; padding: 6px 4px;
    font-weight: 400; color: @text; }
QToolBar#SideBar QToolButton:hover { background: @hover; }
QToolBar#SideBar QToolButton:pressed { background: @press; }
QToolBar#SideBar QToolButton:checked { background: @chk; border: 1px solid @accent; color: @text; font-weight: 500; }
QToolBar#SideBar QToolButton:disabled { background: transparent; border: 1px solid transparent; color: @sub; }
QToolBar#SideBar QToolButton#DangerTool { background: #c0392b; border: 1px solid #c0392b; color: #ffffff; font-weight: 500; }
QToolBar#SideBar QToolButton#DangerTool:hover { background: #d9503f; }
QPushButton#DangerBtn { background: #c0392b; color: #ffffff; font-weight: 500; border: 1px solid #c0392b; border-radius: 10px; }
QPushButton#DangerBtn:hover { background: #d9503f; }
QToolBar#SideBar QToolButton#PrimaryTool { background: @accent; border: 1px solid @accent; color: @onacc; font-weight: 500; }
QToolBar#SideBar QToolButton#PrimaryTool:hover { background: @accent2; }
QToolBar#SideBar QToolButton#PrimaryTool:disabled { background: transparent; border: 1px solid @border; color: @sub; }

#Panel, #RightScroll { background: @glass; border: 1px solid @border; border-radius: 14px; }
#Center { background: transparent; }
QScrollArea#RightScroll > QWidget > QWidget { background: transparent; }

QGroupBox { background: transparent; border: 1px solid @border; border-radius: 12px; margin-top: 14px;
            padding: 12px 10px 8px 10px; font-weight: 500; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; color: @sub; background: transparent; }

QMenuBar { background: transparent; padding: 2px 6px 0 6px; }
QMenuBar::item { background: transparent; padding: 4px 10px; border-radius: 8px; }
QMenuBar::item:selected { background: @hover; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: @text; border: 1px solid @border; border-radius: 10px; padding: 4px 6px 4px 12px;
    margin: 4px 3px 2px 3px; font-weight: 400; }
QTabBar::tab:selected { background: @chk; border: 1px solid @accent; color: @text; font-weight: 500; }
QTabBar::tab:hover:!selected { background: @hover; }
QTabBar#ProjTabs::tab { background: transparent; border: 1px solid @border; padding: 3px 6px 3px 10px; margin: 2px 3px 0 3px;
    font-weight: 400; }
QTabBar#ProjTabs::tab:selected { background: transparent; border: 1px solid @accent; color: @text; font-weight: 500; }
QTabBar#ProjTabs::tab:hover:!selected { background: @hover; }
QToolButton#SectionHead { background: transparent; border: none; border-bottom: 1px solid @border; border-radius: 0;
    padding: 4px 2px; text-align: left; font-weight: 500; color: @text; }
QToolButton#SectionHead:hover { color: @accent; }
QToolButton#ModeBtn, QToolButton#ModeBtn:checked { background: transparent; border: 1px solid @border; padding: 3px 12px;
    font-weight: 400; color: @sub; }
QToolButton#ModeBtn:checked { background: @chk; color: @text; border: 1px solid @accent; font-weight: 500; }
QToolButton#ModeBtn:hover:!checked { background: @hover; color: @text; }
QTabBar#MainTabs::tab { background: transparent; border: none; border-bottom: 1px solid transparent; border-radius: 0; padding: 4px 16px;
    margin: 0 3px; font-weight: 400; font-size: 13px; color: @sub; }
QTabBar#MainTabs::tab:selected { background: transparent; border: none; border-bottom: 1px solid @accent; color: @text; font-weight: 500; }
QTabBar#MainTabs::tab:hover:!selected { background: transparent; color: @text; }
QTabBar QToolButton#TabClose { background: transparent; border: none; border-radius: 7px; padding: 0 4px; font-size: 10px;
    font-weight: 400; color: @sub; }
QTabBar QToolButton#TabClose:hover { background: @press; color: @text; }
QToolButton#TabAdd { background: transparent; border: 1px solid @border; border-radius: 10px; padding: 2px 9px; margin-top: 3px;
    font-size: 14px; font-weight: 400; }
QToolButton#TabAdd:hover { background: @chk; border: 1px solid @accent; color: @text; }
QMenu { background: @card; border: 1px solid @border; border-radius: 10px; padding: 5px; }
QMenu::item { padding: 5px 22px 5px 12px; border-radius: 6px; }
QMenu::item:selected { background: @sel; color: @text; }
QMenu::item:disabled { color: @sub; }
QMenu::separator { height: 1px; background: @border; margin: 4px 8px; }
QToolButton#GuideBtn, QToolButton#GuideBtn:checked { background: transparent; border: 1px solid @border; border-radius: 10px;
    padding: 5px 10px; font-weight: 400; }
QToolButton#GuideBtn:hover { background: @hover; }
QPushButton { background: @inp; border: 1px solid @border; border-radius: 10px; padding: 6px 12px; font-weight: 400; }
QPushButton:hover { background: @hover; }
QPushButton:pressed { background: @press; }
QPushButton:disabled { color: @sub; }
QPushButton:default { border: 1px solid @accent; }
QPushButton#RunButton { border: 1px solid @accent; color: @onacc; font-size: 14px; font-weight: 500; border-radius: 12px;
    background: @accent; }
QPushButton#RunButton:hover { background: @accent2; }
QPushButton#SendGreen { background: @accent; border: 1px solid @accent; color: @onacc; font-weight: 500; padding: 6px 22px; }
QPushButton#SendGreen:hover { background: @accent2; }
QPushButton#SendBlue { background: #2f7de1; border: 1px solid #2f7de1; color: #ffffff; font-weight: 500; padding: 6px 22px; }
QPushButton#SendBlue:hover { background: #4a92f0; }
QPushButton#RunButton:disabled { background: transparent; border: 1px solid @border; color: @sub; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background: @inp; border: 1px solid @border; border-radius: 8px;
    padding: 2px 8px; selection-background-color: @accent; selection-color: @onacc; min-height: 20px; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid @accent; }
QComboBox QAbstractItemView { background: @card; border: 1px solid @border; selection-background-color: @sel;
    selection-color: @text; outline: none; padding: 3px; }

QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 22px; border: none;
    border-top-right-radius: 8px; border-bottom-right-radius: 8px; background: transparent; }
QComboBox::down-arrow { image: url(@arrowdown); width: 10px; height: 10px; }
QSpinBox, QDoubleSpinBox { padding-right: 22px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 18px;
    border: none; background: transparent; border-top-right-radius: 8px; margin: 1px 1px 0 0; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
    width: 18px; border: none; background: transparent; border-bottom-right-radius: 8px; margin: 0 1px 1px 0; }
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::down-button:hover { background: @hover; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(@arrowup); width: 7px; height: 7px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(@arrowdown); width: 7px; height: 7px; }
QCheckBox { spacing: 6px; background: transparent; }
QCheckBox::indicator, QTableView::indicator, QListView::indicator { width: 13px; height: 13px; border-radius: 4px;
    border: 1px solid @sub; background: transparent; }
QCheckBox::indicator:hover { border: 1px solid @accent; }
QCheckBox::indicator:checked, QTableView::indicator:checked, QListView::indicator:checked {
    background: @accent; border: 1px solid @accent; image: url(@checkicon); }
QRadioButton { spacing: 6px; background: transparent; }
QRadioButton::indicator { width: 13px; height: 13px; border-radius: 7px; border: 1px solid @sub; background: transparent; }
QRadioButton::indicator:checked { border: 1px solid @accent; background: qradialgradient(cx:0.5, cy:0.5, radius:0.5,
    fx:0.5, fy:0.5, stop:0 @accent, stop:0.55 @accent, stop:0.6 transparent, stop:1 transparent); }

QTableWidget, QListWidget, QTextEdit, QTreeWidget { background: transparent; border: 1px solid @border; border-radius: 10px;
    padding: 2px; outline: none; }
QTableWidget { gridline-color: transparent; }
QTableWidget::item { padding: 1px 5px; border: none; border-bottom: 1px solid @border; }
QTableWidget::item:selected, QTableWidget::item:selected:active, QTableWidget::item:selected:!active,
QListWidget::item:selected, QListWidget::item:selected:active, QListWidget::item:selected:!active,
QTreeWidget::item:selected, QTreeWidget::item:selected:active, QTreeWidget::item:selected:!active {
    background: @sel; color: @text; }
QListWidget::item { padding: 2px 6px; border-radius: 6px; }
QListWidget::item:hover, QTreeWidget::item:hover { background: @hover; }
QTreeWidget::item { padding: 1px 4px; border-radius: 6px; }
QHeaderView::section { background: transparent; color: @sub; border: none; padding: 5px 4px; font-weight: 500; }
QTableCornerButton::section { background: transparent; border: none; }

QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: @press; border-radius: 3px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: @sub; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
QScrollBar::handle:horizontal { background: @press; border-radius: 3px; min-width: 28px; }
QScrollBar::handle:horizontal:hover { background: @sub; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

Canvas { border: 1px solid @border; border-radius: 14px; }
#StatsCard { background: transparent; border: 1px solid @border; border-radius: 12px; padding: 8px 12px; }
QProgressBar { background: transparent; border: 1px solid @border; border-radius: 5px; text-align: center; min-height: 10px; }
QProgressBar::chunk { background: @accent; border-radius: 4px; }
QStatusBar { background: transparent; color: @sub; }
QToolTip { background: @tip; color: @text; border: 1px solid @border; padding: 4px 6px; }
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
    pen = QPen(QColor(color), 4.0)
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
    pen = QPen(QColor(color), 4.0)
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
    fdir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
    if os.path.isdir(fdir):                        # Inter — ближайший к «SF Pro» с iPhone шрифт, лежит рядом с программой
        for fn in sorted(os.listdir(fdir)):
            if fn.lower().endswith((".otf", ".ttf")):
                QFontDatabase.addApplicationFont(os.path.join(fdir, fn))
    have = set(QFontDatabase.families())
    ui_font = next((f for f in ("Inter", "SF Pro Text", "Segoe UI Variable Text", "Segoe UI", "Noto Sans") if f in have), "Segoe UI")
    TECH_FONT = next((f for f in ("ISOCPEUR", "GOST type A", "GOST Common", "Bahnschrift", "Consolas") if f in have), "")
    f0 = QFont(ui_font)
    f0.setPixelSize(12)
    app.setFont(f0)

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
    from . import sketch_icons
    sketch_icons.set_light(light)
    out = dict(t)
    out["light"] = light
    return out
