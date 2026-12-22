"""Главное окно «Верстака»: файлы, позиции, настройки листа, раскладка и просмотр."""
from __future__ import annotations

import os
import sys
import time
import traceback

from PySide6.QtCore import QSettings, QSize, QStandardPaths, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QBrush, QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QSizePolicy, QToolButton, QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QGridLayout, QInputDialog, QMenu,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
                               QLabel, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QProgressBar, QPushButton,
                               QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QTextEdit, QToolBar,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, BRAND, BRAND_CREDIT, BRAND_TAGLINE, __version__
from ..core.materials import Library, Material, default_library
from ..core.model import ImportOptions, blind_layers
from ..core.project import Project, SheetSettings
from ..importer import read_drawing
from ..core.numbering import assign_numbers
from ..nesting.engine import compute_stats, nest, nest_autofill, nest_kits, verify_result
from .canvas import Canvas
from .nuke import nuke_pixmap
from .start_dialog import StartDialog
from .i18n import T, retranslate, set_lang
from .theme import apply_theme, history_icon

THEME_NAMES = {"auto": "авто", "dark": "тёмная", "light": "светлая"}
THEME_ORDER = ["auto", "dark", "light"]

TEXTS = {
    "roast": {
        "add_files": "Захреначь ещё!", "add_folder": "Захреначь папку!",
        "rm_file": "Выкинь файл", "rm_pos": "Выкинь позицию", "clear": "Всё под нож!",
        "open_proj": "Открыть проект", "save_proj": "Сохранить проект",
        "all_on": "Все в бой", "all_off": "Все по домам",
        "run": "ХРЕНАЧЬ РАСКЛАДКУ!", "run_tb": "Хреначь раскладку!", "busy": "Хреначу…",
        "stop": "Хватит!", "stop_tb": "Хватит!",
        "dxf": "Слить в DXF", "svg": "Слить в SVG",
        "files_title": "Что будем кромсать", "parts_title": "Жертвы раскроя",
        "drop_hint": "⇩  Бросай сюда DXF/SVG или целую папку — не стесняйся",
        "status_start": "Кидай файлы DXF/SVG или папку — прямо в окно, не стесняйся",
        "status_run": "Хреначу раскладку…", "status_done": "Готово. Больше в лист не влезет.",
        "status_added": "Захреначено файлов: {n}",
        "no_parts": "Нечего хреначить: добавь файлы и проверь галочки и количество.",
        "pick_file": "Сначала ткни в файл в списке.", "pick_pos": "Сначала ткни в позицию в таблице.",
        "no_result": "Сначала нахреначь раскладку, потом сливай.",
        "saved": "Готово, унесло:",
        "tone": "Тон: прожарка",
    },
    "normal": {
        "add_files": "Добавить файлы", "add_folder": "Добавить папку",
        "rm_file": "Удалить файл", "rm_pos": "Удалить позицию", "clear": "Очистить список",
        "open_proj": "Открыть проект", "save_proj": "Сохранить проект",
        "all_on": "Все вкл.", "all_off": "Все выкл.",
        "run": "ЗАПУСТИТЬ РАСКЛАДКУ", "run_tb": "Запустить раскладку", "busy": "Идёт расчёт…",
        "stop": "Стоп", "stop_tb": "Остановить",
        "dxf": "Сохранить DXF", "svg": "Сохранить SVG",
        "files_title": "Файлы", "parts_title": "Позиции деталей",
        "drop_hint": "⇩  Перетащите сюда файлы DXF/SVG или целую папку из Проводника",
        "status_start": "Добавьте файлы DXF/SVG или папку с ними (можно перетащить в окно)",
        "status_run": "Раскладка…", "status_done": "Раскладка готова",
        "status_added": "Добавлено файлов: {n}",
        "no_parts": "Нет деталей для раскладки: добавьте файлы и проверьте галочки и количество.",
        "pick_file": "Выберите файл в списке «Файлы».", "pick_pos": "Выберите позицию в таблице.",
        "no_result": "Сначала выполните раскладку.",
        "saved": "Сохранено:",
        "tone": "Тон: деловой",
    },
}


class Doc:
    """Один открытый проект (вкладка проектов): всё, что настроено и рассчитано."""

    def __init__(self, name: str = "Без названия", path: str | None = None):
        self.name = name
        self.path = path
        self.project = Project()
        self.mresults: dict = {}
        self.mvariant: dict = {}
        self.tabs: list[str] = []
        self.cur_mat = ""
        self.ui: dict | None = None
        self.saved_sig = None
        self.dirty = False


def app_icon():
    """Иконка приложения («Верстак») из встроенных данных."""
    import base64
    from PySide6.QtGui import QIcon, QPixmap
    from .icon_data import PNG_B64
    pm = QPixmap()
    pm.loadFromData(base64.b64decode(PNG_B64))
    return QIcon(pm)


def roast_verdict(util: float) -> str:
    if util >= 85:
        return "Красавчик: станок будет доволен."
    if util >= 70:
        return "Нормально, но можно хреначить жёстче."
    return "Слабовато, листы плачут. Разреши вращение, сними текстуру или добавь вариантов."


COL_ON, COL_NUM, COL_NAME, COL_QTY, COL_SIZE, COL_ROT, COL_GRAIN, COL_KIT = range(8)
ROTATIONS = ["Нет", "0°/180°", "Кратно 90°", "Свободно"]
ACCURACY = [("Быстро (6 мм)", 6.0), ("Нормально (4 мм)", 4.0), ("Точно (2,5 мм)", 2.5)]


class LayersDialog(QDialog):
    def __init__(self, name: str, layers: dict[str, int], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Слои: {name}")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("В файле несколько слоёв. Отметьте слои с деталями\n"
                             "(размерные линии, рамки и т.п. можно отключить):"))
        self.lst = QListWidget()
        for lname, cnt in sorted(layers.items()):
            it = QListWidgetItem(f"{lname}  ({cnt} объектов)")
            it.setData(Qt.UserRole, lname)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            blind = lname in blind_layers(layers)
            if blind:
                it.setText(it.text() + "  — глухое сверление: сохраняется, не режется")
            it.setCheckState(Qt.Checked)
            self.lst.addItem(it)
        lay.addWidget(self.lst)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def selected(self) -> set[str]:
        return {self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())
                if self.lst.item(i).checkState() == Qt.Checked}


class NestWorker(QThread):
    """Считает раскладки для списка заданий — по одному заданию на материал.
    job = {"name", "groups", "settings", "fixed", "locked"}; результат — {материал: [варианты]}."""
    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, jobs: list[dict]):
        super().__init__()
        self.jobs = jobs
        self.kits_used: dict[str, int] = {}
        self.auto_info: dict[str, dict] = {}
        self.shared: dict[str, int] = {}
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def _share_kits(self, cn):
        """Блок с «Авто», у которого есть детали в нескольких материалах: число комплектов — наименьшее из тех,
        что помещаются в каждом материале (иначе изделие не соберётся); дальше блок считается заданным."""
        self.shared = {}
        owners: dict = {}
        for job in self.jobs:
            for bn, b in (job.get("blocks") or {}).items():
                if b.get("auto"):
                    owners.setdefault(bn, []).append(job)
        names = [bn for bn, js in owners.items() if len(js) > 1]
        if not names:
            return
        kmin: dict = {}
        for job in self.jobs:
            mine = [bn for bn in names if bn in (job.get("blocks") or {})]
            if not mine:
                continue
            self.progress.emit(0.0, f"[{job['name']}] подбор общего числа комплектов…")
            _r, k = nest_autofill(job["groups"], job["settings"], lambda f, m: self.progress.emit(0.0, m), cn,
                                  job["fixed"], job["locked"], job["blocks"], job.get("share", 0) / 100.0, kits_only=True)
            for bn in mine:
                kmin[bn] = min(kmin.get(bn, 10 ** 9), k.get(bn, 0))
        self.shared = {bn: max(1, kmin[bn]) for bn in kmin}
        for job in self.jobs:
            for bn, kk in self.shared.items():
                if bn in (job.get("blocks") or {}):
                    job["blocks"][bn] = {"kits": kk, "auto": False}

    def run(self):
        try:
            out = {}
            n = len(self.jobs)
            cn = lambda: self._cancel  # noqa: E731
            self._share_kits(cn)
            for i, job in enumerate(self.jobs):
                pref = f"[{job['name']}] " if n > 1 else ""
                cb = lambda f, m, i=i, pref=pref: self.progress.emit((i + f) / n, pref + m)  # noqa: E731
                st = job["settings"]
                if job.get("blocks") or any(g.enabled and g.auto for g in job["groups"]):
                    results, counts = nest_autofill(job["groups"], st, cb, cn, job["fixed"], job["locked"],
                                                    job.get("blocks"), job.get("share", 0) / 100.0)
                    for bn, kk in self.shared.items():
                        if bn in (job.get("blocks") or {}):
                            results[0].auto_info["kits"][bn] = kk
                    self.auto_info[job["name"]] = results[0].auto_info
                elif st.kit_mode:
                    results, k = nest_kits(job["groups"], st, st.kits, cb, cn, job["fixed"], job["locked"])
                    self.kits_used[job["name"]] = k
                else:
                    results = nest(job["groups"], st, cb, cn, job["fixed"], job["locked"])
                results[0].verify          # проверка лучшего варианта считается здесь, в фоне; остальных — при открытии
                out[job["name"]] = results
            self.done.emit(out)
        except InterruptedError:
            self.failed.emit("")
        except Exception:  # noqa: BLE001
            self.failed.emit(traceback.format_exc())


def _dspin(lo, hi, val, dec=1, step=1.0, suffix=" мм"):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    s.setGroupSeparatorShown(False)
    return s


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{BRAND} {__version__} — Раскладка")
        self.setWindowIcon(app_icon())
        try:
            ag = QApplication.primaryScreen().availableGeometry()
            self.resize(min(1500, ag.width() - 40), min(900, ag.height() - 60))
        except Exception:  # noqa: BLE001
            self.resize(1400, 850)
        self.setMinimumSize(900, 560)
        self.project = Project()
        self.entries: list = []
        self._file_rows: list = []                      # номера файлов проекта, показанных в списке текущей вкладки
        self.mresults: dict[str, list] = {}       # раскладки по материалам
        self.mvariant: dict[str, int] = {}
        self._look_cache: dict = {}
        self._loading_panel = False
        self.library = self._load_library()
        first = self.library.first()
        self.cur_mat = first.name if first else ""
        self.project.default_material = self.cur_mat
        self.tabs: list[str] = [self.cur_mat]      # открытые вкладки: по одной на материал
        self._tabs_busy = False
        self._row_entry: list = []
        self._entry_row: dict = {}
        self.worker: NestWorker | None = None
        self._busy = False
        try:
            r = QSettings("CatNesting", "CatNesting").value("roast", True)
            self.roast = str(r).lower() in ("1", "true", "yes")
        except Exception:  # noqa: BLE001
            self.roast = True

        try:
            self.theme_mode = str(QSettings("CatNesting", "CatNesting").value("theme", "dark"))
        except Exception:  # noqa: BLE001
            self.theme_mode = "dark"
        if self.theme_mode not in THEME_ORDER:
            self.theme_mode = "dark"
        try:
            self.lang = "en" if str(QSettings("CatNesting", "CatNesting").value("lang", "ru")) == "en" else "ru"
        except Exception:  # noqa: BLE001
            self.lang = "ru"
        set_lang(self.lang)
        self.docs: list[Doc] = [Doc()]
        self.cur_doc = 0
        self._ptabs_busy = False
        self._build_toolbar()
        split = QSplitter()
        self.split = split
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        split.setContentsMargins(12, 8, 12, 4)
        self.left = self._build_left()
        split.addWidget(self.left)
        split.addWidget(self._build_center())
        self.right = self._build_right()
        split.addWidget(self.right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([700, 560, 330])
        self.stack = QStackedWidget()
        self.stack.addWidget(self._placeholder("Конструктор",
                                               "Проектирование мебели: корпус, фасады, фурнитура, автоматический раскрой.\n"
                                               "Раздел в разработке — пока здесь пусто."))
        self.stack.addWidget(self._placeholder("Чертежи",
                                               "Чертежи и карты: габариты, спецификации, карты сверловки, печать.\n"
                                               "Раздел в разработке — пока здесь пусто."))
        from .sketch_tab import SketchTab
        self.sketch_tab = SketchTab(self._sketch_to_layout, lambda: [(m.name, float(m.eff_thickness or 0)) for m in self.library.all()],
                                    material_of=lambda n: next((m for m in self.library.all() if m.name == n), None))
        self.stack.addWidget(self.sketch_tab)
        from .cam_tab import CamTab
        from .production_tab import ProductionTab
        self.cam_tab = CamTab(self._cam_context)
        self.cam_tab.machines_requested.connect(self.open_machines)
        self.prod_tab = ProductionTab(split, self.cam_tab)          # раздел «Производство» = раскрой + ЧПУ
        self.stack.addWidget(self.prod_tab)
        self.stack.addWidget(self._placeholder("Постобработка и сборка",
                                               "Готовые программы под станок, проверка и сборка изделия.\n"
                                               "Раздел в разработке — пока здесь пусто."))
        self.stack.addWidget(self._placeholder("Упаковка",
                                               "Упаковочные листы, маркировка деталей, комплектация заказа.\n"
                                               "Раздел в разработке — пока здесь пусто."))
        self.stack.addWidget(self._placeholder("Отчёт",
                                               "Итоговые отчёты по заказу: детали, материалы, смета, программы.\n"
                                               "Раздел в разработке — пока здесь пусто."))
        self.stack.setCurrentIndex(3)
        self.setCentralWidget(self.stack)
        # Принимает файлы всё окно; дочерние виджеты пропускают их наверх
        self.setAcceptDrops(True)
        for wdg in (self.canvas, self.canvas.viewport(), self.table, self.table.viewport(),
                    self.file_list, self.file_list.viewport(), self.report, self.report.viewport()):
            wdg.setAcceptDrops(False)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.setVisible(False)
        self.statusBar().addPermanentWidget(self.progress)
        self.setMenuWidget(self._build_menu_row())
        self._build_menu()
        self._fit_menubar()
        for w in (self.act_add, self.act_folder, self.act_run, self.act_cancel, self.act_dxf, self.act_svg, self.act_tone,
                  self.act_theme, self.act_clear, self.b_add, self.b_folder, self.b_rmfile, self.b_rmpos, self.b_clear,
                  self.b_on, self.b_off, self.lbl_files, self.lbl_parts, self.btn_stop, self.btn_run):
            w._noi18n = True                    # их текст задаёт код (тон «прожарка/деловой», тема)
        for w in (self.stats, self.total_label, self.cb_variant, self.cb_sheet, self.cb_curmat):
            w._noi18n = True                    # динамические тексты не трогаем
        self._fill_mat_combos()
        self.refresh_all()
        self._apply_theme()
        self._apply_texts()
        self._apply_lang()
        self.statusBar().showMessage(self.tx("status_start"))
        self.docs[0].tabs = list(self.tabs)
        self.docs[0].cur_mat = self.cur_mat
        self.docs[0].ui = self._ui_snapshot()
        self.docs[0].saved_sig = self._sig()
        self._sync_ptabs()
        self._ptimer = QTimer(self)
        self._ptimer.timeout.connect(self._sync_ptabs)
        self._ptimer.start(2000)
        QTimer.singleShot(0, self._startup)

    # ------------------------------------------------------------ материалы
    @property
    def view_mat(self) -> str:
        """Раскладка показывается для активной вкладки."""
        return self.cur_mat

    @property
    def results(self) -> list:
        return self.mresults.get(self.cur_mat, [])

    @staticmethod
    def _library_path() -> str:
        d = QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation) or os.path.expanduser("~")
        return os.path.join(d, "materials.json")

    def _load_library(self) -> Library:
        try:
            with open(self._library_path(), "r", encoding="utf-8") as f:
                lib = Library.from_json(f.read())
            if lib.all():
                return lib
        except Exception:  # noqa: BLE001
            pass
        return default_library()

    def _save_library(self):
        try:
            path = self._library_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.library.to_json())
        except Exception:  # noqa: BLE001
            pass

    def _mat_of(self, g) -> str:
        """Материал позиции; если он удалён из библиотеки — первая вкладка."""
        if g.material and self.library.find(g.material) is not None:
            return g.material
        return self.tabs[0] if self.tabs else self.cur_mat

    def _tab_idx(self) -> list[int]:
        """Номера позиций (в self.entries) активной вкладки."""
        return [k for k, (_sf, g) in enumerate(self.entries) if self._mat_of(g) == self.cur_mat]

    def _tab_groups(self) -> list:
        return [self.entries[k][1] for k in self._tab_idx()]

    def _groups_of(self, name: str) -> list:
        return [g for _sf, g in self.entries if self._mat_of(g) == name]

    def _look(self, m: Material):
        """(плитка-QPixmap, яркость) текстуры материала; кэшируется."""
        key = (m.texture, m.color, hash(m.image_b64), m.texture_vertical)
        c = self._look_cache.get(key)
        if c is None:
            from ..core.textures import luminance, material_tile
            from .materials_dialog import tile_pixmap
            c = (tile_pixmap(m), luminance(material_tile(m.texture, m.color, m.image_b64, m.texture_vertical)))
            if len(self._look_cache) > 40:
                self._look_cache.clear()
            self._look_cache[key] = c
        return c

    def _apply_sheet_look(self):
        m = self.library.find(self.view_mat)
        try:
            if m is None:
                self.canvas.set_sheet_look(None)
            else:
                self.canvas.set_sheet_look(*self._look(m))
        except Exception:  # noqa: BLE001
            self.canvas.set_sheet_look(None)

    def _fill_mat_combos(self):
        """Список материалов в правой панели (текущий материал) и в строке просмотра раскладки."""
        names = [m.name for m in self.library.all()]
        self._loading_panel = True
        self.cb_curmat.blockSignals(True)
        self.cb_curmat.clear()
        for n in names:
            self.cb_curmat.addItem(n)
        if self.cur_mat not in names and names:
            self.cur_mat = names[0]
            self.project.default_material = self.cur_mat
        self.cb_curmat.setCurrentText(self.cur_mat)
        self.cb_curmat.blockSignals(False)
        self._loading_panel = False
        self._bind_panel()

    def _bind_panel(self):
        """Показывает в панели «Лист материала» параметры текущего материала."""
        m = self.library.find(self.cur_mat)
        if m is None:
            return
        self._loading_panel = True
        self.sp_w.setValue(m.width)
        self.sp_h.setValue(m.height)
        self.sp_count.setValue(m.count)
        self.sp_thick.setValue(m.thickness)
        self.sp_margin.setValue(m.margin)
        self.sp_gap.setValue(m.gap)
        self.sp_tool.setValue(m.tool_diameter)
        self.cb_tex.setCurrentIndex(1 if m.texture_vertical else 0)
        self.cb_origin.setCurrentIndex(max(0, self.cb_origin.findData(getattr(m, "origin", "bl"))))
        self._loading_panel = False

    def _panel_changed(self, *_a):
        """Правка параметров листа в панели записывается в текущий материал."""
        if self._loading_panel:
            return
        m = self.library.find(self.cur_mat)
        if m is None:
            return
        m.width, m.height = self.sp_w.value(), self.sp_h.value()
        m.count, m.margin, m.gap = self.sp_count.value(), self.sp_margin.value(), self.sp_gap.value()
        m.tool_diameter = self.sp_tool.value()
        m.thickness = self.sp_thick.value()
        m.texture_vertical = self.cb_tex.currentIndex() == 1
        m.origin = self.cb_origin.currentData() or "bl"
        self._save_library()

    def _on_curmat(self, _i=0):
        """Выбор материала в панели меняет материал активной вкладки (позиции вкладки переезжают вместе с ней)."""
        if self._loading_panel:
            return
        name = self.cb_curmat.currentText()
        if not name or name == self.cur_mat or self.library.find(name) is None:
            return
        if name in self.tabs:
            QMessageBox.information(self, T("Материал"), T("Этот материал уже открыт в другой вкладке. "
                                    "Перенесите позиции туда правой кнопкой: «Перенести в материал»."))
            self._fill_mat_combos()
            return
        old = self.cur_mat
        for g in self._tab_groups():
            g.material = name
        self.mresults.pop(old, None)
        self.mvariant.pop(old, None)
        self.tabs[self.tabs.index(old)] = name
        self.cur_mat = name
        self.project.default_material = name
        self._fill_mat_combos()
        self._sync_tabbar()
        self._fill_table()
        self._show_tab()
        self.statusBar().showMessage(T("Материал вкладки") + f": {name}")

    def open_materials(self):
        from .materials_dialog import MaterialsDialog
        if self._busy:
            return
        dlg = MaterialsDialog(self.library, self.cur_mat, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.library = dlg.lib
        self._look_cache.clear()
        self._save_library()
        for n in [n for n in self.mresults if self.library.find(n) is None]:
            self.mresults.pop(n, None)
        self.tabs = [n for n in self.tabs if self.library.find(n) is not None]
        if not self.tabs:
            first = self.library.first()
            self.tabs = [first.name] if first else []
        if self.cur_mat not in self.tabs and self.tabs:
            self.cur_mat = self.tabs[0]
        self.project.default_material = self.cur_mat
        for g in [g for _sf, g in self.entries]:
            g.material = self._mat_of(g)             # позиции удалённых материалов уходят в первую вкладку
        self._fill_mat_combos()
        self.refresh_all()
        self._show_tab()

    def _set_edge(self, rows: list[int], side: int, on: bool):
        """Кромка по рамке детали в исходном чертеже (сверху/снизу/слева/справа); на картах PDF рисуется полоской."""
        for r in rows:
            g = self.entries[r][1]
            if side < 0:
                g.edges = (False, False, False, False)
            else:
                e = list(g.edges)
                e[side] = on
                g.edges = tuple(e)
        self.statusBar().showMessage(T("Кромка обновлена (видна на картах в PDF-отчёте)."))

    def _set_material(self, rows: list[int], name: str):
        """Переносит выбранные позиции в материал name (вкладка откроется, если её ещё нет)."""
        touched = {name}
        for r in rows:
            g = self.entries[r][1]
            touched.add(self._mat_of(g))
            g.material = name
        for n in touched:
            self.mresults.pop(n, None)
        if name not in self.tabs:
            self.tabs.append(name)
        self.refresh_all()
        self._show_tab()
        self.statusBar().showMessage(T("Перенесено в материал") + f": {name}")

    def _after_results_changed(self):
        if not self.mresults:
            self._clear_results()
        self._show_tab()

    def _show_material(self, name: str):
        """Заполняет варианты и показывает раскладку материала активной вкладки."""
        res = self.mresults.get(name, [])
        self.cb_variant.blockSignals(True)
        self.cb_variant.clear()
        for k, r in enumerate(res, 1):
            mark = "  ★ лучший" if k == 1 else ""
            self.cb_variant.addItem(f"{k}. {r.strategy}: листов {r.stats['sheets']}, "
                                    f"плотность {r.stats['density']:.0f}%{mark}")
        self.cb_variant.blockSignals(False)
        if res:
            v = min(max(0, self.mvariant.get(name, 0)), len(res) - 1)
            self.cb_variant.setCurrentIndex(v)
            self._on_variant(v)

    def _show_tab(self):
        """Показывает активную вкладку: раскладку, если она есть, иначе детали."""
        self._sync_tabbar()
        has = bool(self.mresults.get(self.cur_mat))
        self.act_sheet.setEnabled(has)
        self.act_dxf.setEnabled(bool(self.mresults))
        self.act_svg.setEnabled(bool(self.mresults))
        self.act_cnc.setEnabled(bool(self.mresults) and self.project.cut_mode != "saw")
        self.act_report.setEnabled(bool(self.mresults))
        if has:
            self._show_material(self.cur_mat)
            self.act_sheet.setChecked(True)
            self.act_parts.setChecked(False)
        else:
            for cb in (self.cb_variant, self.cb_sheet):
                cb.blockSignals(True)
                cb.clear()
                cb.blockSignals(False)
            self.stats.setText("")
            self.act_sheet.setChecked(False)
            self.act_parts.setChecked(True)
            self.canvas.show_groups(self._tab_groups())

    # ------------------------------------------------------------ вкладки
    def _build_menu_row(self) -> QWidget:
        """Верхняя полоса: вкладки проектов, ниже — меню, сразу за ним вкладки материалов и кнопка «+»."""
        from PySide6.QtWidgets import QMenuBar, QTabBar
        wrap = QWidget()
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        # --- разделы программы: Конструктор / Чертежи / Нестинг
        self.maintabs = QTabBar()
        self.maintabs.setObjectName("MainTabs")
        self.maintabs.setExpanding(False)
        self.maintabs.setDrawBase(False)
        self.maintabs.setFocusPolicy(Qt.NoFocus)
        for name in ("Конструктор", "Чертежи", "Эскизы", "Производство", "Постобработка и сборка", "Упаковка", "Отчёт"):
            self.maintabs.addTab(name)
        self.maintabs.setCurrentIndex(3)
        self.maintabs.currentChanged.connect(self._on_maintab)
        mrow0 = QWidget()
        ml0 = QHBoxLayout(mrow0)
        ml0.setContentsMargins(10, 4, 10, 0)
        ml0.addWidget(self.maintabs)
        ml0.addStretch(1)
        from PySide6.QtWidgets import QToolButton
        self.btn_mode_mill = QToolButton()
        self.btn_mode_mill.setObjectName("ModeBtn")
        self.btn_mode_mill.setText("Фрезеровка")
        self.btn_mode_mill.setToolTip("Раскрой под фрезерный станок с ЧПУ: контуры по форме деталей")
        self.btn_mode_saw = QToolButton()
        self.btn_mode_saw.setObjectName("ModeBtn")
        self.btn_mode_saw.setText("Распил")
        self.btn_mode_saw.setToolTip("Раскрой под форматно-раскроечную пилу: сквозные резы от края до края, "
                                     "детали сложной формы — габаритной рамкой")
        for b in (self.btn_mode_mill, self.btn_mode_saw):
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
        self.btn_mode_mill.setChecked(True)
        self.btn_mode_mill.clicked.connect(lambda: self.set_cut_mode("mill"))
        self.btn_mode_saw.clicked.connect(lambda: self.set_cut_mode("saw"))
        ml0.addWidget(QLabel("Режим раскроя:"))
        ml0.addWidget(self.btn_mode_mill)
        ml0.addWidget(self.btn_mode_saw)
        col.addWidget(mrow0)
        # --- проекты
        prow = QWidget()
        pl = QHBoxLayout(prow)
        pl.setContentsMargins(10, 4, 10, 0)
        pl.setSpacing(6)
        self.ptabs = QTabBar()
        self.ptabs.setObjectName("ProjTabs")
        self.ptabs.setExpanding(False)
        self.ptabs.setDrawBase(False)
        self.ptabs.setMovable(False)
        self.ptabs.setUsesScrollButtons(True)
        self.ptabs.setElideMode(Qt.ElideRight)
        self.ptabs.setFocusPolicy(Qt.NoFocus)
        self.ptabs.currentChanged.connect(self._on_ptab_changed)
        pl.addWidget(self.ptabs)
        self.btn_newproj = QToolButton()
        self.btn_newproj.setObjectName("TabAdd")
        self.btn_newproj.setText("+")
        self.btn_newproj.setToolTip("Новый проект (Ctrl+N)")
        self.btn_newproj.setCursor(Qt.PointingHandCursor)
        self.btn_newproj.setFocusPolicy(Qt.NoFocus)
        self.btn_newproj.clicked.connect(lambda: self.new_project())
        pl.addWidget(self.btn_newproj)
        pl.addStretch(1)
        col.addWidget(prow)
        # --- меню + материалы
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(6)
        self._mb = QMenuBar()
        self._mb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        lay.addWidget(self._mb)
        lay.addSpacing(10)
        self.tabbar = QTabBar()
        self.tabbar.setExpanding(False)
        self.tabbar.setDrawBase(False)
        self.tabbar.setMovable(False)
        self.tabbar.setUsesScrollButtons(True)
        self.tabbar.setElideMode(Qt.ElideRight)
        self.tabbar.setFocusPolicy(Qt.NoFocus)
        self.tabbar.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabbar.customContextMenuRequested.connect(self._tab_menu)
        self.tabbar.currentChanged.connect(self._on_tab_changed)
        lay.addWidget(self.tabbar)
        self.btn_addtab = QToolButton()
        self.btn_addtab.setObjectName("TabAdd")
        self.btn_addtab.setText("+")
        self.btn_addtab.setToolTip("Новая вкладка: ещё один материал со своим листом и своим списком деталей")
        self.btn_addtab.setCursor(Qt.PointingHandCursor)
        self.btn_addtab.setFocusPolicy(Qt.NoFocus)
        self.btn_addtab.clicked.connect(self._add_tab)
        lay.addWidget(self.btn_addtab)
        lay.addStretch(1)
        col.addWidget(row)
        return wrap

    def _placeholder(self, title: str, text: str) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addStretch(1)
        h = QLabel(f"<h1>{title}</h1>")
        h.setAlignment(Qt.AlignCenter)
        t = QLabel(text)
        t.setAlignment(Qt.AlignCenter)
        t.setWordWrap(True)
        lay.addWidget(h)
        lay.addWidget(t)
        lay.addStretch(2)
        return w

    def _fit_menubar(self):
        self._mb.setFixedWidth(self._mb.sizeHint().width() + 14)

    def _sync_tabbar(self):
        if not hasattr(self, "tabbar"):
            return
        self._tabs_busy = True
        tb = self.tabbar
        while tb.count() > len(self.tabs):
            tb.removeTab(tb.count() - 1)
        while tb.count() < len(self.tabs):
            tb.addTab("")
        for i, name in enumerate(self.tabs):
            m = self.library.find(name)
            done = bool(self.mresults.get(name))
            tb.setTabText(i, ("✓ " if done else "") + name)
            tb.setTabToolTip(i, (m.title if m else name) + ("\n" + T("раскладка готова") if done else ""))
            btn = QToolButton()
            btn.setObjectName("TabClose")
            btn.setText("✕")
            btn.setToolTip(T("Закрыть вкладку"))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _c=False, b=btn: self._close_tab(self._tab_of_button(b)))
            tb.setTabButton(i, tb.ButtonPosition.RightSide, btn)
        if self.cur_mat in self.tabs:
            tb.setCurrentIndex(self.tabs.index(self.cur_mat))
        self._tabs_busy = False
        self.btn_addtab.setEnabled(not self._busy)

    def _tab_of_button(self, btn) -> int:
        for i in range(self.tabbar.count()):
            if self.tabbar.tabButton(i, self.tabbar.ButtonPosition.RightSide) is btn:
                return i
        return -1

    def _on_tab_changed(self, i: int):
        if self._tabs_busy or not (0 <= i < len(self.tabs)) or self.tabs[i] == self.cur_mat:
            return
        if self._busy:
            self._sync_tabbar()
            return
        self.cur_mat = self.tabs[i]
        self.project.default_material = self.cur_mat
        self._fill_mat_combos()
        self._fill_table()
        self._show_tab()
        self._cam_refresh_if_visible()

    def _cam_refresh_if_visible(self):
        """Вкладка ЧПУ открыта, а материал/вариант сменили сверху — подтянуть новые листы сразу."""
        try:
            if self.maintabs.currentIndex() == 3 and self.prod_tab.step() > 0:
                self.cam_tab.refresh()
        except Exception:  # noqa: BLE001
            pass

    def _add_tab(self):
        if self._busy:
            return
        menu = QMenu(self)
        free = 0
        for grp, ms in self.library.groups.items():
            avail = [m for m in ms if m.name not in self.tabs]
            if not avail:
                continue
            sub = menu.addMenu(grp) if len(self.library.groups) > 1 else menu
            for m in avail:
                free += 1
                sub.addAction(f"{m.name} · {m.width:.0f}×{m.height:.0f}").triggered.connect(
                    lambda _c=False, n=m.name: self._open_tab(n))
        if not free:
            QMessageBox.information(self, T("Новая вкладка"), T("Все материалы из списка уже открыты. "
                                    "Добавьте материал: «Материалы → Списки материалов…»."))
            return
        menu.addSeparator()
        menu.addAction(T("Списки материалов…")).triggered.connect(self.open_materials)
        menu.exec(self.btn_addtab.mapToGlobal(self.btn_addtab.rect().bottomLeft()))

    def _open_tab(self, name: str):
        if name not in self.tabs:
            self.tabs.append(name)
        self.cur_mat = name
        self.project.default_material = name
        self._fill_mat_combos()
        self._fill_table()
        self._show_tab()
        self.statusBar().showMessage(T("Новые файлы будут добавляться в материал") + f": {name}")

    def _tab_menu(self, pos):
        i = self.tabbar.tabAt(pos)
        if i < 0:
            return
        menu = QMenu(self)
        menu.addAction(T("Закрыть вкладку")).triggered.connect(lambda: self._close_tab(i))
        menu.exec(self.tabbar.mapToGlobal(pos))

    def _close_tab(self, i: int):
        if self._busy or not (0 <= i < len(self.tabs)):
            return
        if len(self.tabs) == 1:
            QMessageBox.information(self, T("Вкладка"), T("Последнюю вкладку закрыть нельзя."))
            return
        name = self.tabs[i]
        idxs = [k for k, (_sf, g) in enumerate(self.entries) if self._mat_of(g) == name]
        target = self.tabs[i + 1] if i + 1 < len(self.tabs) else self.tabs[i - 1]
        if idxs:
            box = QMessageBox(self)
            box.setWindowTitle(T("Закрыть вкладку"))
            box.setText(f"«{name}»: {len(idxs)} {T('поз.')}")
            b_move = box.addButton(T("Перенести в") + f" «{target}»", QMessageBox.AcceptRole)
            b_del = box.addButton(T("Удалить позиции"), QMessageBox.DestructiveRole)
            box.addButton(T("Отмена"), QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_move:
                for k in idxs:
                    self.entries[k][1].material = target
                self.mresults.pop(target, None)
            elif clicked is b_del:
                for k in idxs:
                    self.project.remove_group(self.entries[k][1])
            else:
                return
        self.mresults.pop(name, None)
        self.mvariant.pop(name, None)
        self.tabs.pop(i)
        if self.cur_mat == name:
            self.cur_mat = target
            self.project.default_material = target
        self._fill_mat_combos()
        self.refresh_all()
        self._show_tab()

    def _ensure_tabs(self):
        """Вкладка есть у каждого материала, который используется позициями; хотя бы одна вкладка всегда открыта."""
        for _sf, g in self.entries:
            g.material = self._mat_of(g)
            if g.material and g.material not in self.tabs:
                self.tabs.append(g.material)
        if not self.tabs:
            first = self.library.first()
            self.tabs = [first.name] if first else []
        if self.cur_mat not in self.tabs and self.tabs:
            self.cur_mat = self.tabs[0]
            self.project.default_material = self.cur_mat

    def _apply_theme(self):
        colors = apply_theme(QApplication.instance(), self.theme_mode)
        self.canvas.set_theme_colors(colors["canvas"])
        self.palette_colors = colors
        self._refresh_history_icons()
        self._sync_history()
        self._tune_selection(colors)
        self._ok_color, self._bad_color = colors["ok"], colors["bad"]
        self.act_theme.setText(T(f"Тема: {THEME_NAMES[self.theme_mode]}"))
        if self.results:
            self._show_stats(self.results[max(0, self.cb_variant.currentIndex())])

    def _tune_selection(self, colors):
        """Выделенная строка — спокойная зелёная подложка, а не яркая полоса, сливающаяся с галочками."""
        from PySide6.QtGui import QColor, QPalette
        for wdg in (self.table, self.file_list):
            pal = wdg.palette()
            for grp in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
                pal.setColor(grp, QPalette.Highlight, QColor(colors["sel"]))
                pal.setColor(grp, QPalette.HighlightedText, QColor(colors["text"]))
            wdg.setPalette(pal)

    def cycle_theme(self):
        self.theme_mode = THEME_ORDER[(THEME_ORDER.index(self.theme_mode) + 1) % len(THEME_ORDER)]
        try:
            QSettings("CatNesting", "CatNesting").setValue("theme", self.theme_mode)
        except Exception:  # noqa: BLE001
            pass
        self._apply_theme()

    def tx(self, key: str) -> str:
        return T(TEXTS["roast" if self.roast else "normal"][key])

    def _apply_texts(self):
        t = self.tx
        self.act_add.setText(t("add_files"))
        self.act_folder.setText(t("add_folder"))
        self.act_run.setText(t("run_tb"))
        self.act_cancel.setText(t("stop_tb"))
        self.act_dxf.setText(t("dxf"))
        self.act_svg.setText(t("svg"))
        self.act_tone.setText(t("tone"))
        self.b_add.setText(t("add_files"))
        self.b_folder.setText(t("add_folder"))
        self.b_rmfile.setText(t("rm_file"))
        self.b_rmpos.setText(t("rm_pos"))
        self.b_clear.setText(t("clear"))
        self.act_clear.setText(t("clear"))
        self.b_on.setText(t("all_on"))
        self.b_off.setText(t("all_off"))
        self.lbl_files.setText(f"<b>{t('files_title')}</b>")
        self.lbl_parts.setText(f"<b>{t('parts_title')}</b>")
        self.btn_stop.setText(t("stop"))
        self.btn_run.setText(t("busy") if self._busy else t("run"))
        self.refresh_all()
        if self.results:
            self._show_stats(self.results[max(0, self.cb_variant.currentIndex())])

    def toggle_tone(self):
        self.roast = not self.roast
        try:
            QSettings("CatNesting", "CatNesting").setValue("roast", self.roast)
        except Exception:  # noqa: BLE001
            pass
        self._apply_texts()

    # ---------------------------------------------------------------- меню и язык
    def _build_menu(self):
        mb = self._mb
        m = mb.addMenu("Файл")
        for a in (self.act_new, self.act_open, self.act_save, self.act_saveas, self.act_closeproj):
            m.addAction(a)
        m.addSeparator()
        for a in (self.act_add, self.act_folder, self.act_clear):
            m.addAction(a)
        act_spec = QAction("Импорт спецификации БАЗИС (xls, csv)…", self)
        act_spec.setToolTip("Таблица «Детали для раскроя»: материал, количество, кромка по сторонам — применяется к загруженным чертежам")
        act_spec.triggered.connect(self.import_spec)
        m.addAction(act_spec)
        m.addSeparator()
        m.addAction(self.act_dxf)
        m.addAction(self.act_svg)
        m.addAction(self.act_cnc)
        m.addAction(self.act_report)
        m.addSeparator()
        m.addAction(self.act_nuke)
        m.addSeparator()
        ex = QAction("Выход", self)
        ex.triggered.connect(self.close)
        m.addAction(ex)

        m = mb.addMenu("Проект")
        from PySide6.QtGui import QActionGroup
        grp = QActionGroup(self)
        self.act_mode_mill = QAction("Раскрой: фрезеровка (ЧПУ)", self)
        self.act_mode_saw = QAction("Раскрой: распил пилой", self)
        for a, mode in ((self.act_mode_mill, "mill"), (self.act_mode_saw, "saw")):
            a.setCheckable(True)
            grp.addAction(a)
            a.triggered.connect(lambda _=False, md=mode: self.set_cut_mode(md))
            m.addAction(a)
        self.act_mode_mill.setChecked(True)

        m = mb.addMenu("Правка")
        m.addAction(self.act_undo)
        m.addAction(self.act_redo)
        m.addAction(self.act_rot)
        a = QAction("Выделить всё", self)
        a.triggered.connect(lambda: self.canvas.select_all())
        m.addAction(a)
        a = QAction("Снять выделение", self)
        a.triggered.connect(lambda: self.canvas.clear_selection())
        m.addAction(a)
        m.addSeparator()
        self.act_gap = QAction("Держать отступ на фрезу при перетаскивании", self)
        self.act_gap.setCheckable(True)
        try:
            on = str(QSettings("CatNesting", "CatNesting").value("drag_gap", True)).lower() in ("1", "true", "yes")
        except Exception:  # noqa: BLE001
            on = True
        self.act_gap.setChecked(on)
        self.canvas.constrain_drag = on
        self.act_gap.setToolTip("Включено: деталь нельзя придвинуть к соседям ближе зазора/диаметра фрезы.\n"
                                "Выключено: двигать можно свободно, а детали, нарушающие зазор или наложенные, подсвечиваются красным.")
        self.act_gap.toggled.connect(self._on_gap_toggle)
        m.addAction(self.act_gap)
        m.addSeparator()
        a = QAction("Снять текстуру со всех деталей (все материалы)", self)
        a.setToolTip("У всех деталей всех материалов выключается «Текст.»: их можно вращать на 90° свободно")
        a.triggered.connect(lambda: self.set_grain_all(False, True))
        m.addAction(a)
        a = QAction("Включить текстуру у всех деталей (все материалы)", self)
        a.triggered.connect(lambda: self.set_grain_all(True, True))
        m.addAction(a)

        m = mb.addMenu("Вид")
        for a in (self.act_parts, self.act_sheet, self.act_fit, self.act_labels):
            m.addAction(a)

        m = mb.addMenu("Линии")
        a = QAction("Линия по линии (привязка)", self)
        a.triggered.connect(lambda: self.add_guide("pick"))
        m.addAction(a)
        a = QAction("Вертикальная линия", self)
        a.triggered.connect(lambda: self.add_guide("v"))
        m.addAction(a)
        a = QAction("Горизонтальная линия", self)
        a.triggered.connect(lambda: self.add_guide("h"))
        m.addAction(a)
        a = QAction("Удалить все линии", self)
        a.triggered.connect(lambda: self.canvas.clear_guides())
        m.addAction(a)

        m = mb.addMenu("Материалы")
        a = QAction("Списки материалов…", self)
        a.setShortcut("Ctrl+M")
        a.triggered.connect(self.open_materials)
        m.addAction(a)

        m = mb.addMenu("Настройки")
        act_mach = QAction("Станки (пресеты ЧПУ)…", self)
        act_mach.setToolTip("Ориентация стола, начало координат, привязка Z, пост-процессор — настроить станок один раз")
        act_mach.triggered.connect(self.open_machines)
        m.addAction(act_mach)
        lm = m.addMenu("Язык")
        from PySide6.QtGui import QActionGroup
        grp = QActionGroup(self)
        self.act_langs = {}
        for code, name in (("ru", "Русский"), ("en", "English")):
            a = QAction(name, self)
            a.setCheckable(True)
            a.setChecked(self.lang == code)
            a._noi18n = True
            a.triggered.connect(lambda _c=False, c=code: self.set_language(c))
            grp.addAction(a)
            lm.addAction(a)
            self.act_langs[code] = a
        a = QAction("Папка проектов…", self)
        a.triggered.connect(lambda: self.set_projects_dir())
        m.addAction(a)
        m.addAction(self.act_theme)
        m.addAction(self.act_tone)

        m = mb.addMenu("Справка")
        a = QAction("О программе", self)
        a.triggered.connect(lambda: QMessageBox.information(
            self, BRAND, f"{BRAND} {__version__}\n{BRAND_TAGLINE}\n\n" + T("Раскладка деталей по реальным контурам.") + f"\n\n{BRAND_CREDIT}"))
        m.addAction(a)

    def _kit_toggled(self, on: bool):
        lab = self.sp_count.parentWidget().layout().labelForField(self.sp_count) if self.sp_count.parentWidget() and \
            hasattr(self.sp_count.parentWidget().layout(), "labelForField") else None
        if lab is not None:
            lab._noi18n = True
            lab.setText(T("Лимит (комплекты)") if on else T("Лимит листов"))
        if on:
            self.statusBar().showMessage(T("Комплект: количество в таблице — деталей в одном комплекте. Задайте лимит листов; "
                                           "число комплектов программа подберёт по максимальному КИМ."))

    def _sync_history(self):
        cu, cr = self.canvas.can_undo(), self.canvas.can_redo()
        for w in (self.act_undo, self.btn_undo):
            w.setEnabled(cu)
        for w in (self.act_redo, self.btn_redo):
            w.setEnabled(cr)

    def _refresh_history_icons(self):
        color = self.palette_colors["text"] if hasattr(self, "palette_colors") else "#cccccc"
        self.btn_undo.setIcon(history_icon(False, color))
        self.btn_redo.setIcon(history_icon(True, color))

    def add_guide(self, orient: str):
        if not self.canvas.has_sheet():
            self.statusBar().showMessage(T("Вспомогательные линии рисуются на листе: сначала выполните раскладку."))
            return
        if orient == "pick":
            self.canvas.begin_guide_pick()
        else:
            self.canvas.add_guide(orient)

    def set_language(self, lang: str):
        self.lang = lang
        set_lang(lang)
        try:
            QSettings("CatNesting", "CatNesting").setValue("lang", lang)
        except Exception:  # noqa: BLE001
            pass
        self._apply_theme()
        self._apply_texts()
        self._apply_lang()

    def _apply_lang(self):
        set_lang(self.lang)
        retranslate(self)
        if hasattr(self, "_mb"):
            QTimer.singleShot(0, self._fit_menubar)
        for code, a in getattr(self, "act_langs", {}).items():
            a.setChecked(code == self.lang)
        if self.results:
            self._show_stats(self.results[max(0, self.cb_variant.currentIndex())])

    # ---------------------------------------------------------------- панели
    def _build_toolbar(self):
        tb = QToolBar("Основная")
        tb.setObjectName("SideBar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setFixedWidth(318)
        self.addToolBar(Qt.LeftToolBarArea, tb)
        self.sidebar = tb
        brand = QWidget()
        bl = QHBoxLayout(brand)
        bl.setContentsMargins(0, 0, 0, 6)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(40, 40))
        name = QLabel(BRAND)
        name.setObjectName("Brand")
        bl.addWidget(logo)
        bl.addWidget(name, 1)
        tb.addWidget(brand)

        side = QWidget()
        grid = QGridLayout(side)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        pos = [0, 0]
        self._side_btns = {}

        def head(text):
            if pos[1]:
                pos[0] += 1
                pos[1] = 0
            lab = QLabel(text)
            lab.setObjectName("Head")
            grid.addWidget(lab, pos[0], 0, 1, 2)
            pos[0] += 1

        def add(act, full=False):
            btn = QToolButton()
            btn.setDefaultAction(act)
            btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.setMinimumHeight(34)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)          # Пробел должен достаться холсту, а не кнопке
            if full:
                if pos[1]:
                    pos[0] += 1
                    pos[1] = 0
                grid.addWidget(btn, pos[0], 0, 1, 2)
                pos[0] += 1
            else:
                grid.addWidget(btn, pos[0], pos[1])
                pos[1] += 1
                if pos[1] == 2:
                    pos[0] += 1
                    pos[1] = 0
            self._side_btns[act] = btn
            return btn
        head("ФАЙЛЫ")
        self.act_add = QAction("Добавить файлы", self)
        self.act_add.setShortcut("Ctrl+I")
        self.act_add.triggered.connect(self.add_files)
        add(self.act_add)
        self.act_folder = QAction("Добавить папку", self)
        self.act_folder.triggered.connect(self.add_folder)
        add(self.act_folder)
        self.act_clear = QAction("Очистить список", self)
        self.act_clear.triggered.connect(self.clear_all)
        add(self.act_clear)
        head("ПРОЕКТ")
        self.act_new = QAction("Новый проект", self)
        self.act_new.setShortcut("Ctrl+N")
        self.act_new.setToolTip("Создать новый проект в отдельной вкладке (файл проекта создаётся сам)")
        self.act_new.triggered.connect(lambda: self.new_project())
        add(self.act_new)
        self.act_closeproj = QAction("Закрыть проект", self)
        self.act_closeproj.setShortcut("Ctrl+W")
        self.act_closeproj.triggered.connect(lambda: self._close_doc(self.cur_doc))
        self.act_nuke = QAction(QIcon(nuke_pixmap(64)), "Ядерная кнопка: стереть весь проект…", self)
        self.act_nuke.setToolTip("Одним нажатием стирает всё в проекте: файлы, позиции, раскладки (с подтверждением)")
        self.act_nuke.triggered.connect(self.nuke_project)
        self.act_open = QAction("Открыть проект", self)
        self.act_open.setShortcut("Ctrl+O")
        self.act_open.setToolTip("Открыть сохранённый проект (.catn): файлы, позиции, настройки и раскладка")
        self.act_open.triggered.connect(self.open_project)
        add(self.act_open)
        self.act_save = QAction("Сохранить проект", self)
        self.act_save.setShortcut("Ctrl+S")
        self.act_save.setToolTip("Сохранить проект (.catn) целиком, чтобы потом открыть и исправить")
        self.act_save.triggered.connect(lambda: self.save_project(False))
        self.act_saveas = QAction("Сохранить как…", self)
        self.act_saveas.setShortcut("Ctrl+Shift+S")
        self.act_saveas.triggered.connect(lambda: self.save_project(True))
        add(self.act_save)
        head("РАСКЛАДКА")
        self.act_run = QAction("Запустить раскладку", self)
        self.act_run.setShortcut("F5")
        self.act_run.triggered.connect(self.run_nesting)
        add(self.act_run, True)
        self.act_cancel = QAction("Остановить", self)
        self.act_cancel.setEnabled(False)
        self.act_cancel.triggered.connect(self.cancel_nesting)
        add(self.act_cancel, True)
        self.act_gocnc = QAction("Программа ЧПУ", self)
        self.act_gocnc.setToolTip("Перейти на вкладку ЧПУ: станок, фрезы, траектории")
        self.act_gocnc.triggered.connect(self.go_cnc)
        add(self.act_gocnc, True)
        head("СОХРАНИТЬ")
        self.act_dxf = QAction("Сохранить DXF", self)
        self.act_dxf.setEnabled(False)
        self.act_dxf.setToolTip("Сохранить текущий вариант раскладки в DXF (1:1, мм)")
        self.act_dxf.triggered.connect(lambda: self._export("dxf"))
        add(self.act_dxf)
        self.act_svg = QAction("Сохранить SVG", self)
        self.act_svg.setEnabled(False)
        self.act_svg.setToolTip("Сохранить текущий вариант раскладки в SVG (1:1, мм)")
        self.act_svg.triggered.connect(lambda: self._export("svg"))
        add(self.act_svg)
        self.act_cnc = QAction("Быстрый G-код", self)
        self.act_cnc.setEnabled(False)
        self.act_cnc.setToolTip("Управляющая программа для станка (G-код) по листам раскроя: пост-процессор ArtCAM .con")
        self.act_cnc.triggered.connect(self._export_cnc)
        add(self.act_cnc)
        self.act_report = QAction("Отчёт PDF", self)
        self.act_report.setEnabled(False)
        self.act_report.setToolTip("Карты раскроя по материалам, спецификация деталей, кромки — в красивом PDF")
        self.act_report.triggered.connect(self.export_report)
        add(self.act_report)
        head("ПРОСМОТР")
        self.act_parts = QAction("Детали", self)
        self.act_parts.setCheckable(True)
        self.act_parts.setChecked(True)
        self.act_parts.triggered.connect(self.show_parts_view)
        add(self.act_parts)
        self.act_sheet = QAction("Раскладка", self)
        self.act_sheet.setCheckable(True)
        self.act_sheet.setEnabled(False)
        self.act_sheet.triggered.connect(self.show_sheet_view)
        add(self.act_sheet)
        head("ХОЛСТ")
        fit = self.act_fit = QAction("Показать всё", self)
        fit.triggered.connect(lambda: self.canvas.fit_all())
        add(fit)
        lab = self.act_labels = QAction("Номера", self)
        lab.setCheckable(True)
        lab.setChecked(True)
        lab.toggled.connect(lambda on: self.canvas.set_labels_visible(on))
        add(lab)
        head("ПРАВКА (Пробел — поворот)")
        self.act_rot = QAction("Повернуть на 90°", self)
        self.act_rot.setToolTip("Повернуть выбранные детали на 90° (клавиша Пробел). Выбор: щелчок, Shift+щелчок — несколько.\n"
                                "Ось вращения — в меню правой кнопки мыши.")
        self.act_rot.triggered.connect(lambda: self.canvas.rotate_selected(90.0))
        add(self.act_rot)
        self.act_undo = QAction("Отменить правку", self)
        self.act_undo.setShortcuts(["Ctrl+Z"])
        self.act_undo.triggered.connect(lambda: self.canvas.undo())
        add(self.act_undo)
        self.act_redo = QAction("Вернуть правку", self)
        self.act_redo.setShortcuts(["Ctrl+Y", "Ctrl+Shift+Z"])
        self.act_redo.triggered.connect(lambda: self.canvas.redo())
        add(self.act_redo)
        head("ВНЕШНИЙ ВИД")
        self.act_theme = QAction("Тема", self)
        self.act_theme.triggered.connect(self.cycle_theme)
        add(self.act_theme)
        self.act_tone = QAction("Тон: прожарка", self)
        self.act_tone.setToolTip("Переключить подписи: прожарка / деловой тон")
        self.act_tone.triggered.connect(self.toggle_tone)
        add(self.act_tone)
        self._side_btns[self.act_run].setObjectName("PrimaryTool")
        self._side_btns[self.act_gocnc].setObjectName("DangerTool")
        from .sketch_icons import iconize
        for act, nm in ((self.act_add, "add_files"), (self.act_folder, "add_folder"), (self.act_clear, "clear"),
                        (self.act_new, "new"), (self.act_open, "open_proj"), (self.act_save, "save"),
                        (self.act_run, "play_dark"), (self.act_cancel, "stop"), (self.act_gocnc, "play_white"),
                        (self.act_dxf, "dxf"), (self.act_svg, "svg"), (self.act_cnc, "gcode"), (self.act_report, "pdf"),
                        (self.act_parts, "parts"), (self.act_sheet, "layout"), (self.act_fit, "fit"),
                        (self.act_labels, "numbers"), (self.act_rot, "rot90"), (self.act_undo, "undo"),
                        (self.act_redo, "redo"), (self.act_theme, "theme"), (self.act_tone, "tone")):
            b = self._side_btns.get(act)
            if b is not None:
                b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                iconize(b, nm, 20)
        tb.addWidget(side)
    def _build_left(self) -> QWidget:
        w = QWidget()
        w.setObjectName("Panel")
        w.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        self.lbl_files = QLabel("<b>Файлы</b>")
        lay.addWidget(self.lbl_files)
        self.file_list = QListWidget()
        self.file_list.setMaximumHeight(130)
        lay.addWidget(self.file_list)
        row = QHBoxLayout()
        self.b_add = QPushButton("Добавить файлы")
        self.b_add.clicked.connect(self.add_files)
        self.b_folder = QPushButton("Добавить папку")
        self.b_folder.clicked.connect(self.add_folder)
        self.b_rmfile = QPushButton("Удалить файл")
        self.b_rmfile.clicked.connect(self.remove_file)
        self.b_clear = QPushButton("Очистить список")
        self.b_clear.clicked.connect(self.clear_all)
        from .sketch_icons import iconize
        for b, nm in ((self.b_add, "add_files"), (self.b_folder, "add_folder"), (self.b_rmfile, "remove"), (self.b_clear, "clear")):
            iconize(b, nm, 18)
            row.addWidget(b)
        lay.addLayout(row)

        self.lbl_parts = QLabel("<b>Позиции деталей</b>")
        hrow = QHBoxLayout()
        hrow.addWidget(self.lbl_parts, 1)
        self.btn_wide = QToolButton()
        self.btn_wide.setObjectName("GuideBtn")
        self.btn_wide.setText("⇔ Шире")
        self.btn_wide.setCheckable(True)
        self.btn_wide.setCursor(Qt.PointingHandCursor)
        self.btn_wide.setFocusPolicy(Qt.NoFocus)
        self.btn_wide.setToolTip("Растянуть список деталей на большую часть окна (повторный щелчок — вернуть).\n"
                                 "Границу между списком и листом можно также тянуть мышью.")
        self.btn_wide.toggled.connect(self._toggle_wide)
        hrow.addWidget(self.btn_wide)
        lay.addLayout(hrow)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["", "№", "Название / файл", "Кол-во", "Размер, мм", "Вращение", "Текст.", "Компл."])
        self.table.horizontalHeaderItem(COL_ROT).setToolTip("Разрешённые повороты детали при раскладке")
        self.table.horizontalHeaderItem(COL_GRAIN).setToolTip("У детали есть направление текстуры")
        self.table.horizontalHeaderItem(COL_KIT).setToolTip(
            "Галочка — собрать деталь в блок-комплект (появится окно с названием блока).\n"
            "Количество блока и автоподбор — в заголовке блока; число деталей в комплекте — в графе «Кол-во».")
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)             # каждую колонку можно тянуть, соседние не трогаются
        hh.setMinimumSectionSize(24)
        hh.setSectionsMovable(False)                                 # случайное перетаскивание заголовков сбивало колонки
        hh.setSectionsClickable(True)
        hh.setStretchLastSection(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)   # не влезло — прокрутка, а не наползание колонок
        self._col_min = {COL_ON: 30, COL_NUM: 30, COL_NAME: 90, COL_QTY: 150, COL_SIZE: 90, COL_ROT: 96,
                         COL_GRAIN: 44, COL_KIT: 50}
        defaults = {COL_ON: 34, COL_NUM: 34, COL_NAME: 130, COL_QTY: 150, COL_SIZE: 104, COL_ROT: 110, COL_GRAIN: 52,
                    COL_KIT: 56}
        for col, cw in defaults.items():
            self.table.setColumnWidth(col, cw)
        try:
            raw = str(QSettings("CatNesting", "CatNesting").value("table_widths_v3", "") or "")
            ws = [int(x) for x in raw.split(",") if x]
            if len(ws) == 8:
                for col, cw in enumerate(ws):
                    self.table.setColumnWidth(col, max(cw, self._col_min[col]))
        except Exception:  # noqa: BLE001
            pass
        hh.sectionResized.connect(self._on_col_resized)
        hh.sectionClicked.connect(self._on_header_click)
        self.table.horizontalHeaderItem(COL_GRAIN).setToolTip(
            "У детали есть направление текстуры.\nКлик по заголовку — снять/включить у всех деталей этого материала.")
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        QShortcut(QKeySequence.Delete, self.table, activated=self.remove_group, context=Qt.WidgetShortcut)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        self.b_rmpos = QPushButton("Удалить позицию")
        self.b_rmpos.clicked.connect(self.remove_group)
        self.b_on = QPushButton("Все вкл.")
        self.b_on.clicked.connect(lambda: self._set_all(True))
        self.b_off = QPushButton("Все выкл.")
        self.b_off.clicked.connect(lambda: self._set_all(False))
        for b, nm in ((self.b_rmpos, "remove"), (self.b_on, "all_on"), (self.b_off, "all_off")):
            iconize(b, nm, 18)
            row.addWidget(b)
        lay.addLayout(row)
        krow = QHBoxLayout()
        self.chk_kit = QCheckBox("Комплект")
        self.chk_kit.setToolTip("Количество в таблице — число деталей в ОДНОМ комплекте. Программа раскладывает\n"
                                "целые комплекты: сама подбирает число комплектов под лимит листов (или по заданному).")
        self.sp_kits = QSpinBox()
        self.sp_kits.setRange(0, 10000)
        self.sp_kits.setSpecialValueText("подобрать")
        self.sp_kits.setPrefix("комплектов: ")
        self.sp_kits.setEnabled(False)
        self.chk_kit.toggled.connect(self.sp_kits.setEnabled)
        self.chk_kit.toggled.connect(self._kit_toggled)
        self.chk_kit.setVisible(False)                  # старый общий режим комплектов заменён блоками в таблице
        self.sp_kits.setVisible(False)
        self.sp_share = QSpinBox()
        self.sp_share.setRange(0, 90)
        self.sp_share.setSingleStep(5)
        self.sp_share.setSuffix(" %")
        self.sp_share.setPrefix(T("резерв для отдельных деталей: "))
        self.sp_share.setToolTip(T("Автоподбор блоков не займёт эту долю листов — её добирают отдельные детали с «Авто». "
                                   "0 — блоки берут всё, что поместится."))
        self.sp_share.valueChanged.connect(self._on_share)
        lay.addWidget(self.sp_share)
        self.total_label = QLabel("")
        lay.addWidget(self.total_label)
        run_row = QHBoxLayout()
        self.btn_run = QPushButton("ЗАПУСТИТЬ РАСКЛАДКУ")
        self.btn_run.setObjectName("RunButton")
        self.btn_run.setMinimumHeight(48)
        iconize(self.btn_run, "play_dark", 24)
        self.btn_run.setCursor(Qt.PointingHandCursor)
        self.btn_run.clicked.connect(self.run_nesting)
        run_row.addWidget(self.btn_run, 3)
        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setMinimumHeight(48)
        iconize(self.btn_stop, "stop", 22)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.cancel_nesting)
        run_row.addWidget(self.btn_stop, 1)
        lay.addLayout(run_row)
        return w

    def _build_center(self) -> QWidget:
        w = QWidget()
        w.setObjectName("Center")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.btn_undo = QToolButton()
        self.btn_redo = QToolButton()
        for b, act, tip in ((self.btn_undo, self.act_undo, "Назад (Ctrl+Z)"), (self.btn_redo, self.act_redo, "Вперёд (Ctrl+Y)")):
            b.setObjectName("GuideBtn")
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.setIconSize(QSize(20, 20))
            b.clicked.connect(act.trigger)
            bar.addWidget(b)
        bar.addSpacing(8)
        bar.addWidget(QLabel("Вариант:"))
        self.cb_variant = QComboBox()
        self.cb_variant.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_variant.setMinimumContentsLength(14)
        self.cb_variant.currentIndexChanged.connect(self._on_variant)
        bar.addWidget(self.cb_variant)
        bar.addWidget(QLabel("Лист:"))
        self.cb_sheet = QComboBox()
        self.cb_sheet.currentIndexChanged.connect(self._on_sheet)
        bar.addWidget(self.cb_sheet)
        bar.addStretch(1)
        lay.addLayout(bar)
        bar = QHBoxLayout()
        bar.addStretch(1)
        for text, orient in (("╱ Линия по линии", "pick"), ("│ Верт.", "v"), ("─ Гориз.", "h")):
            gb = QToolButton()
            gb.setObjectName("GuideBtn")
            gb.setText(text)
            gb.setToolTip("Вспомогательная линия: появится на листе, её можно тянуть мышью.\n"
                          "Двойной щелчок по линии — ввести положение числом, правая кнопка — удалить.\n"
                          "Детали при перетаскивании прилипают к линиям краями."
                          if orient != "pick" else
                          "Создать вспомогательную линию по линии детали: щёлкните по любой линии — новая линия пройдёт под тем же "
                          "углом через точку привязки (угол, узел, центр, пересечение, центр отверстия, сетка).")
            gb.setCursor(Qt.PointingHandCursor)
            gb.setFocusPolicy(Qt.NoFocus)
            gb.clicked.connect(lambda _c=False, o=orient: self.add_guide(o))
            bar.addWidget(gb)
        bar.addWidget(QLabel("Шаг привязки:"))
        self.sp_snap = _dspin(0, 1000, 0, 1, 1.0)
        self.sp_snap.setSpecialValueText("выкл.")
        self.sp_snap.setToolTip("Точки привязки на листе и шаг стрелок на клавиатуре. 0 — без привязки.")
        self.sp_snap.valueChanged.connect(lambda v: self.canvas.set_snap(v))
        bar.addWidget(self.sp_snap)
        lay.addLayout(bar)
        self.canvas = Canvas()
        self.canvas.group_clicked.connect(self._on_canvas_group)
        self.canvas.edited.connect(lambda m: self.statusBar().showMessage(m))
        self.canvas.changed.connect(self._on_canvas_edit)
        self.canvas.renest_requested.connect(self.renest_around)
        self.canvas.history_changed.connect(self._sync_history)
        self.canvas.guides_changed.connect(lambda: self.statusBar().showMessage(T("Линии изменены.")))
        self.canvas.info.connect(lambda m: self.statusBar().showMessage(m))
        lay.addWidget(self.canvas, 1)
        self.stats = QLabel("")
        self.stats.setObjectName("StatsCard")
        self.stats.setWordWrap(True)
        self.stats.setTextFormat(Qt.RichText)
        lay.addWidget(self.stats)
        return w

    def _build_right(self) -> QWidget:
        inner = QWidget()
        inner.setObjectName("RightInner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(12, 8, 12, 12)

        from .widgets import Section
        box = Section("Лист материала", True)
        form = box.form
        self.sp_w = _dspin(10, 20000, 2800)
        self.sp_h = _dspin(10, 20000, 2070)
        self.sp_count = QSpinBox()
        self.sp_count.setRange(0, 1000)
        self.sp_count.setSpecialValueText("сколько нужно")
        self.sp_count.setToolTip("Лимит листов. 0 — сколько потребуется. В режиме «комплект» с пустым числом комплектов\n"
                                 "программа подберёт максимум комплектов, которые влезут в этот лимит.")
        self.sp_margin = _dspin(0, 500, 10)
        self.sp_margin.setToolTip("Отступ от края листа до деталей")
        self.sp_gap = _dspin(0, 200, 5)
        self.sp_gap.setToolTip("Минимальное расстояние между контурами деталей. Меньше 1 мм программа не использует")
        self.sp_tool = _dspin(0, 100, 0)
        self.sp_tool.setToolTip("Если задан, зазор между деталями будет не меньше диаметра фрезы")
        self.sp_thick = _dspin(0, 100, 0, 1, 1.0)
        self.sp_thick.setSpecialValueText("по названию")
        self.sp_thick.setToolTip("Толщина плиты, мм. Нужна для программы ЧПУ (глубина реза) и подбора материала по слою БАЗИС (FK_16).\n"
                                 "«По названию» — число в конце названия материала («ЛДСП Белый 16» → 16).")
        self.cb_curmat = QComboBox()
        self.cb_curmat.setMinimumContentsLength(12)
        self.cb_curmat.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_curmat.setToolTip("Материал, параметры которого показаны ниже. В него же попадают новые файлы.\n"
                                  "У каждого материала свой размер листа, отступы, лимит листов и направление текстуры.")
        self.cb_curmat.currentIndexChanged.connect(self._on_curmat)
        self.btn_mats = QPushButton("Списки…")
        self.btn_mats.setToolTip("Списки материалов: группы, цвета и текстуры (Ctrl+M)")
        self.btn_mats.clicked.connect(self.open_materials)
        mrow = QHBoxLayout()
        mrow.addWidget(self.cb_curmat, 1)
        mrow.addWidget(self.btn_mats)
        form.addRow("Материал", mrow)
        form.addRow("Длина листа (X)", self.sp_w)
        form.addRow("Ширина листа (Y)", self.sp_h)
        self.cb_tex = QComboBox()
        self.cb_tex.addItems(["Вдоль длины", "Вдоль ширины"])
        self.cb_tex.setToolTip("Куда направлены волокна на листе. Волокна детали идут вдоль её нарисованной оси X\n"
                               "(как в БАЗИС-Мебельщик), поэтому при «Вертикально» такие детали укладываются повёрнутыми на 90°.")
        form.addRow("Толщина плиты", self.sp_thick)
        form.addRow("Текстура листа", self.cb_tex)
        self.cb_origin = QComboBox()
        for k, t in (("bl", "Левый нижний угол"), ("tl", "Левый верхний угол"), ("br", "Правый нижний угол"), ("tr", "Правый верхний угол")):
            self.cb_origin.addItem(t, k)
        self.cb_origin.setToolTip("От какого угла листа укладываются детали. Задайте тот угол, от которого начинается лист на станке\n"
                                  "(начало координат станка): детали встанут вплотную к нему, а свободное место останется с противоположной стороны.\n"
                                  "Сами детали при этом не отражаются.")
        form.addRow("Начало раскладки", self.cb_origin)
        form.addRow("Лимит листов", self.sp_count)
        form.addRow("Отступ от края", self.sp_margin)
        form.addRow("Зазор между деталями", self.sp_gap)
        form.addRow("Диаметр фрезы", self.sp_tool)
        for sw in (self.sp_w, self.sp_h, self.sp_thick, self.sp_margin, self.sp_gap, self.sp_tool, self.sp_count):
            sw.valueChanged.connect(self._panel_changed)
        self.cb_tex.currentIndexChanged.connect(self._panel_changed)
        self.cb_origin.currentIndexChanged.connect(self._panel_changed)
        self._form_sheet = form
        lay.addWidget(box)

        box = Section("Алгоритм", True)
        form = box.form
        self.sp_kerf = _dspin(0.5, 20, 4, 1, 0.5)
        self.sp_kerf.setToolTip("Толщина пропила пилы. Между соседними деталями оставляется ровно этот зазор")
        self.cb_depth = QComboBox()
        from ..nesting.saw import DEPTH_NAMES
        for k in sorted(DEPTH_NAMES):
            self.cb_depth.addItem(f"{k} — {DEPTH_NAMES[k]}", k)
        self.cb_depth.setCurrentIndex(2)
        self.cb_depth.setToolTip("Насколько долго подбирать раскрой. Больше — плотнее карта, но дольше расчёт.\n"
                                 "Поиск прекращается раньше, если достигнут теоретический минимум листов.")
        self.chk_bbox = QCheckBox("Сравнивать с габаритной рамкой")
        self.chk_bbox.setChecked(True)
        self.chk_bbox.setToolTip("Кроме раскладки по контуру, считается прямоугольная укладка деталей габаритными рамками (как под пилу).\n"
                                 "Для деталей простой формы она часто плотнее; в списке вариантов её можно выбрать.")
        self.chk_bbox.toggled.connect(self._on_saw_changed)
        form.addRow(self.chk_bbox)
        form.addRow("Ширина реза (диск)", self.sp_kerf)
        form.addRow("Глубина оптимизации", self.cb_depth)
        self.sp_kerf.valueChanged.connect(self._on_saw_changed)
        self.cb_depth.currentIndexChanged.connect(self._on_saw_changed)
        self.chk_texture = QCheckBox("Беречь направление текстуры")
        self.chk_texture.setChecked(True)
        self.chk_texture.setToolTip("Включено: детали с отметкой «Текстура» не поворачиваются на 90°, "
                                    "допустимы только 0° и 180°.\nВыключено: действует выбранное вращение позиции.")
        form.addRow(self.chk_texture)
        self.chk_free = QCheckBox("Свободное вращение")
        self.chk_free.setToolTip("Программа сама подбирает угол поворота каждой детали, в том числе косые углы,\n"
                                 "чтобы уложить плотнее. Несовместимо с сохранением текстуры.")
        self.chk_free.toggled.connect(lambda on: on and self.chk_texture.setChecked(False))
        self.chk_texture.toggled.connect(lambda on: on and self.chk_free.setChecked(False))
        form.addRow(self.chk_free)
        self.cb_acc = QComboBox()
        for text, _ in ACCURACY:
            self.cb_acc.addItem(text)
        self.cb_acc.setCurrentIndex(1)
        form.addRow("Точность поиска", self.cb_acc)
        self.sp_simp = _dspin(0, 1.0, 0.05, 3, 0.01)
        self.sp_simp.setSpecialValueText("без упрощения")
        self.sp_simp.setToolTip("При сохранении в DXF/SVG прямые участки из множества точек сливаются в одну линию,\n"
                                "плавные кривые заменяются несколькими кривыми Безье. Допуск отклонения формы.\n"
                                "Меньше значение — больше точек. «Без упрощения» — все исходные точки.")
        form.addRow("Упрощение DXF", self.sp_simp)
        self._form_algo = form
        self.sp_var = QSpinBox()
        self.sp_var.setRange(1, 10)
        self.sp_var.setValue(6)
        self.sp_var.setToolTip("Сколько вариантов с разным порядком деталей попробовать. Лучший показывается первым")
        form.addRow("Вариантов раскладки", self.sp_var)
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(0, 64)
        self.sp_workers.setSpecialValueText("все ядра")
        self.sp_workers.setToolTip("Сколько процессов использовать для расчёта: варианты считаются одновременно.\n"
                                   "«Все ядра» — по числу ядер процессора. Меньше — компьютер остаётся отзывчивее.")
        form.addRow("Процессов расчёта", self.sp_workers)
        lay.addWidget(box)
        self._apply_mode_ui()

        box = Section("Параметры импорта", False)
        form = box.form
        self.join_tol = _dspin(0.001, 5.0, 0.05, 3, 0.01)
        self.join_tol.setToolTip("Концы линий ближе этого расстояния считаются соединёнными")
        self.flat_tol = _dspin(0.001, 1.0, 0.02, 3, 0.01)
        self.flat_tol.setToolTip("Максимальное отклонение полигона от настоящей кривой")
        self.chk_engrave = QCheckBox("Гравировка внутри детали")
        self.chk_engrave.setChecked(True)
        self.chk_engrave.setToolTip("Вырезы с контурами внутри (кольца, лепестки) и открытые линии внутри детали\n"
                                    "не вырезаются, а сохраняются как рисунок на слое ENGRAVE.")
        form.addRow(self.chk_engrave)
        self.drop_frame = QCheckBox("Игнорировать внешнюю рамку")
        form.addRow("Допуск стыковки", self.join_tol)
        form.addRow("Точность кривых", self.flat_tol)
        form.addRow(self.drop_frame)
        btn = QPushButton("Применить к файлам")
        btn.clicked.connect(self.rebuild_import)
        form.addRow(btn)
        lay.addWidget(box)

        box = Section("Отчёт", False)
        self.report = QTextEdit()
        self.report.setReadOnly(True)
        self.report.setMinimumHeight(140)
        box.form.addRow(self.report)
        lay.addWidget(box)
        lay.addStretch(1)

        for cb in (self.cb_tex, self.cb_acc, self.cb_curmat):
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(9)
        for sp in (self.sp_w, self.sp_h, self.sp_thick, self.sp_count, self.sp_margin, self.sp_gap, self.sp_tool, self.sp_simp, self.sp_var,
                   self.sp_workers, self.join_tol, self.flat_tol):
            sp.setMinimumWidth(60)
        self.sp_kerf.setMinimumWidth(60)
        self._sec_sheet = None
        inner.setMinimumWidth(0)
        sa = QScrollArea()
        sa.setObjectName("RightScroll")
        sa.setWidgetResizable(True)
        sa.setWidget(inner)
        sa.setMinimumWidth(300)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return sa

    # ------------------------------------------------------------ файлы
    def _import_paths(self, paths: list[str], ask_layers: bool):
        errors = []
        added = 0
        by_thick = 0
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in paths:
                try:
                    raw = read_drawing(p)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{os.path.basename(p)}: {exc}")
                    continue
                layers = None
                if ask_layers and len(raw.layers) > 1:
                    QApplication.restoreOverrideCursor()
                    dlg = LayersDialog(os.path.basename(p), raw.layers, self)
                    ok = dlg.exec() == QDialog.Accepted
                    QApplication.setOverrideCursor(Qt.WaitCursor)
                    if not ok:
                        continue
                    layers = dlg.selected()
                try:
                    self._sync_options()
                    sf_new = self.project.add_raw(raw, layers)
                    added += 1
                    by_thick += self._material_by_thickness(sf_new)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{os.path.basename(p)}: {exc}")
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh_all()
        self.statusBar().showMessage(self.tx("status_added").format(n=added) + (
            " " + T("Материал по толщине слоя") + f": {by_thick}." if by_thick else ""))
        if errors:
            QMessageBox.warning(self, "Не все файлы загружены", "\n".join(errors[:15]))

    def _sketch_to_layout(self, raw, name: str, material: str = ""):
        """Эскиз -> деталь в списке раскладки (как импортированный файл).
        material — материал, на котором рисовали: листа нет — предлагаем создать; лист уже открыт — спрашиваем, добавить ли в него."""
        mat = material if material and material in [m.name for m in self.library.all()] else ""
        use = ""
        if mat:
            if mat in self.tabs:
                r = QMessageBox.question(self, "Эскиз → раскладка", f"Лист «{mat}» уже открыт в раскладке.\n\nДобавить деталь «{name}» в него?\n"
                                         f"(«Нет» — добавить в текущий лист «{self.cur_mat}».)", QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                if r == QMessageBox.Cancel:
                    return
                use = mat if r == QMessageBox.Yes else ""
            else:
                r = QMessageBox.question(self, "Эскиз → раскладка", f"В раскладке нет листа «{mat}», на котором рисовали «{name}».\n\nСоздать лист и добавить деталь на него?\n"
                                         f"(«Нет» — добавить в текущий лист «{self.cur_mat}».)", QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                if r == QMessageBox.Cancel:
                    return
                use = mat if r == QMessageBox.Yes else ""
        try:
            self._sync_options()
            sf_new = self.project.add_raw(raw, None)
            by = 0
            if use:
                for g in sf_new.result.groups:
                    g.material = use
                if use not in self.tabs:
                    self.tabs.append(use)
                self._open_tab(use)
            else:
                by = self._material_by_thickness(sf_new)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Эскиз → раскладка", f"Не удалось добавить деталь: {exc}")
            return
        self.refresh_all()
        self.maintabs.setCurrentIndex(3)
        self.statusBar().showMessage(f"Эскиз «{name}» добавлен" + (f" на лист «{use}»." if use else " в список деталей.") +
                                     (" Материал подобран по толщине слоя." if by else ""))

    def import_spec(self):
        """Спецификация БАЗИС («Детали для раскроя»): количество, материал, кромка по сторонам — по размерам деталей чертежей."""
        from ..formats.bazis_spec import edges_for, match_rows, read_spec
        if self._busy:
            return
        if not self.entries:
            QMessageBox.information(self, "Спецификация", T("Сначала добавьте чертежи деталей (DXF) — спецификация применяется к ним."))
            return
        path, _ = QFileDialog.getOpenFileName(self, "Спецификация БАЗИС", "", "Спецификации (*.xls *.xlsx *.csv);;Все файлы (*)")
        if not path:
            return
        try:
            rows = [r for r in read_spec(path) if r.cut]
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Спецификация", f"{exc}")
            return
        pairs, lost = match_rows([g for _sf, g in self.entries], rows)
        made = []
        for row, g in pairs:
            g.qty = max(0, row.qty)
            g.edges = edges_for(g.width, g.height, row)
            if row.name:
                g.name = row.name
            if row.orient:
                g.grain = True
            if row.material:
                m = self._material_for_row(row)
                if m is not None:
                    if m.name not in [x.name for x in self.library.all()]:
                        made.append(m.name)
                    g.material = m.name
                    if m.name not in self.tabs:
                        self.tabs.append(m.name)
        if made:
            self._save_library()
        self.refresh_all()
        notes = [f"{r.title}: паз {r.groove}" for r, _g in pairs if r.groove]
        text = f"Строк в спецификации: {len(rows)}. Сопоставлено с чертежами: {len(pairs)}."
        if made:
            text += "\n" + T("Создан материал") + ": " + ", ".join(made) + " (" + T("размер листа поправьте в «Материалы»") + ")."
        if lost:
            text += "\n" + T("Нет чертежа с такими размерами") + ":\n  " + "\n  ".join(r.title for r in lost[:12])
        if notes:
            text += "\n" + T("Пазы по спецификации (в DXF — слои NZ_…)") + ":\n  " + "\n  ".join(notes[:12])
        text += "\n\n" + T("Кромка: L1 — нижняя/левая, L2 — верхняя/правая сторона по длине; W1 — левая/нижняя, W2 — правая/верхняя по ширине. "
                          "Если стороны перепутаны — поправьте правым кликом по детали → «Кромка».")
        QMessageBox.information(self, "Спецификация БАЗИС", text)

    def _material_for_row(self, row):
        """Материал библиотеки по названию и толщине строки спецификации; нет такого — создаётся новый."""
        name = row.material.lower()
        cand = [m for m in self.library.all() if name in m.name.lower()]
        by_t = [m for m in cand if row.thickness > 0 and abs(m.eff_thickness - row.thickness) < 0.01]
        if by_t or cand:
            return (by_t or cand)[0]
        new = Material(self.library.unique_name(f"{row.material} {row.thickness:g}".strip()), "ЛДСП", 2800, 2070, 10, 5)
        new.thickness = row.thickness
        self.library.add(new)
        return new

    def _material_by_thickness(self, sf) -> int:
        """Деталям со слоем вида FK_16 назначает материал с такой же толщиной (если в библиотеке он есть); -> сколько назначено."""
        n = 0
        for g in sf.result.groups:
            t = g.thickness
            if t <= 0:
                continue
            cand = [m for m in self.library.all() if abs(m.eff_thickness - t) < 0.01]
            if not cand:
                continue
            m = next((c for c in cand if c.name == self.cur_mat), cand[0])
            g.material = m.name
            if m.name not in self.tabs:
                self.tabs.append(m.name)
            n += 1
        return n

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Добавить чертежи", "", "Чертежи (*.dxf *.svg);;Все файлы (*)")
        if paths:
            self._import_paths(paths, ask_layers=len(paths) == 1)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Папка с чертежами")
        if not d:
            return
        paths = []
        for root, _dirs, files in os.walk(d):
            for f in sorted(files):
                if f.lower().endswith((".dxf", ".svg")):
                    paths.append(os.path.join(root, f))
        if not paths:
            QMessageBox.information(self, "Папка пуста", "В папке нет файлов DXF или SVG.")
            return
        self._import_paths(paths, ask_layers=False)

    # ------------------------------------------------- перетаскивание файлов
    @staticmethod
    def _collect_dropped(urls) -> list[str]:
        paths: list[str] = []
        for u in urls:
            if not u.isLocalFile():
                continue
            p = u.toLocalFile()
            if os.path.isdir(p):
                for root, _dirs, files in os.walk(p):
                    paths += [os.path.join(root, f) for f in sorted(files) if f.lower().endswith((".dxf", ".svg"))]
            elif p.lower().endswith((".dxf", ".svg")):
                paths.append(p)
        return paths

    def dragEnterEvent(self, e):
        if not self._busy and e.mimeData().hasUrls() and self._collect_dropped(e.mimeData().urls()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if not self._busy and e.mimeData().hasUrls() else e.ignore()

    def dropEvent(self, e):
        paths = self._collect_dropped(e.mimeData().urls())
        if not paths or self._busy:
            e.ignore()
            return
        e.acceptProposedAction()
        self._import_paths(paths, ask_layers=len(paths) == 1)

    def _selected_rows(self) -> list[int]:
        """Номера выбранных позиций в self.entries (строки-заголовки материалов пропускаются)."""
        rows = {ix.row() for ix in self.table.selectedIndexes()}
        if not rows and self.table.currentRow() >= 0:
            rows = {self.table.currentRow()}
        out = {self._row_entry[r] for r in rows if 0 <= r < len(self._row_entry) and self._row_entry[r] is not None}
        return sorted(e for e in out if 0 <= e < len(self.entries))

    def remove_file(self):
        r = self.file_list.currentRow()
        i = self._file_rows[r] if 0 <= r < len(getattr(self, "_file_rows", [])) else -1
        if i < 0 or i >= len(self.project.files):
            rows = self._selected_rows()                # файл не выбран — берём файл выбранной позиции
            if rows:
                i = self.project.files.index(self.entries[rows[0]][0])
            elif len(self._file_rows) == 1:
                i = self._file_rows[0]
            else:
                QMessageBox.information(self, "Удаление", self.tx("pick_file"))
                return
        self.project.remove_file(i)
        self._clear_results()
        self.refresh_all()

    def remove_group(self):
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "Удаление", self.tx("pick_pos"))
            return
        for g in [self.entries[r][1] for r in rows]:
            self.project.remove_group(g)
        self._clear_results()
        self.refresh_all()

    def clear_all(self):
        if not self.project.files:
            return
        if QMessageBox.question(self, "Очистить список", "Убрать из списка все файлы и позиции?\n"
                                "Результат раскладки тоже будет сброшен.") != QMessageBox.Yes:
            return
        self.project.files.clear()
        self._clear_results()
        self.refresh_all()

    # ------------------------------------------------------------ проект (.catn)
    def _cam_state(self):
        try:
            return self.cam_tab.export_state()
        except Exception:  # noqa: BLE001
            return None                                     # ошибка состояния ЧПУ не должна ломать сохранение проекта

    def save_project(self, as_new: bool = False) -> bool:
        from ..projectio import EXT, save_project
        doc = self.docs[self.cur_doc]
        path = doc.path
        if as_new or not path:
            start = os.path.join(self._projects_dir(), self._safe_name(doc.name) + EXT)
            path, _ = QFileDialog.getSaveFileName(self, "Сохранить проект", path or start, f"Проект Верстака (*{EXT})")
        if not path:
            return False
        if not path.lower().endswith(EXT):
            path += EXT
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            self._sync_options()
            if self.view_mat:
                self.mvariant[self.view_mat] = max(0, self.cb_variant.currentIndex())
            self.project.default_material = self.cur_mat
            for _sf, g in self.entries:
                g.material = self._mat_of(g)
            used = {g.material for _sf, g in self.entries} | set(self.tabs) | set(self.mresults)
            mats = [m for m in self.library.all() if m.name in used]
            save_project(path, self.project, self._settings(), self.mresults or None, dict(self.mvariant),
                         {"simplify": self.sp_simp.value(), "snap": self.sp_snap.value(), "tabs": list(self.tabs),
                          "tab": self.cur_mat, "cam": self._cam_state()}, __version__, mats)
        except Exception:  # noqa: BLE001
            QMessageBox.critical(self, "Ошибка сохранения проекта", traceback.format_exc())
            return False
        doc.path = path
        doc.name = os.path.splitext(os.path.basename(path))[0]
        doc.saved_sig = self._sig()
        self._update_title()
        self._sync_ptabs()
        self.statusBar().showMessage(f"Проект сохранён: {path}")
        return True

    def open_project(self, path=None):
        from ..projectio import EXT, ProjectError, load_project
        if self._busy:
            return
        if not path or not isinstance(path, str):
            path, _ = QFileDialog.getOpenFileName(self, "Открыть проект", self._projects_dir(),
                                                  f"Проект Верстака (*{EXT});;Все файлы (*)")
        if not path:
            return
        for i, d in enumerate(self.docs):
            if d.path and os.path.normcase(os.path.abspath(d.path)) == os.path.normcase(os.path.abspath(path)):
                self._switch_doc(i)                                     # этот проект уже открыт
                return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            data = load_project(path)
        except ProjectError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Открыть проект", str(e))
            return
        except Exception:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Ошибка открытия проекта", traceback.format_exc())
            return
        QApplication.restoreOverrideCursor()
        doc = self._new_doc(os.path.splitext(os.path.basename(path))[0], path, reuse=True)
        self.project = data["project"]
        s, o = data["settings"], data["project"].options
        self.library.merge(data["materials"])           # материалы проекта, которых нет в библиотеке, добавляются
        self._save_library()
        self._look_cache.clear()
        self.cur_mat = self.project.default_material if self.library.find(self.project.default_material) else \
            (self.library.first().name if self.library.first() else "")
        self.project.default_material = self.cur_mat
        ui = data["ui"]
        self.tabs = [n for n in ui.get("tabs", []) if self.library.find(n) is not None]
        want = ui.get("tab")
        if want and self.library.find(want) is not None:
            self.cur_mat = want
            self.project.default_material = want
        if self.cur_mat not in self.tabs:
            self.tabs.insert(0, self.cur_mat)
        self._fill_mat_combos()
        if s.free_rotation:
            self.chk_texture.setChecked(False)
            self.chk_free.setChecked(True)
        else:
            self.chk_free.setChecked(False)
            self.chk_texture.setChecked(s.keep_texture)
        for k, (_name, res) in enumerate(ACCURACY):
            if abs(res - s.resolution) < 1e-9:
                self.cb_acc.setCurrentIndex(k)
        self.sp_var.setValue(s.variants)
        self.sp_workers.setValue(s.workers)
        self.chk_kit.setChecked(s.kit_mode)
        self.sp_kits.setValue(s.kits)
        self.sp_snap.setValue(data["ui"].get("snap", 0.0))
        self.flat_tol.setValue(o.flatten_tol)
        self.join_tol.setValue(o.join_tol)
        self.drop_frame.setChecked(o.drop_container)
        self.chk_engrave.setChecked(o.engrave)
        if "simplify" in data["ui"]:
            self.sp_simp.setValue(data["ui"]["simplify"])
        self._clear_results()
        self.refresh_all()
        mres = {n: r for n, r in data["mresults"].items() if r}
        if mres:
            self._set_loaded_results(mres, data["mvariants"])
        if ui.get("cam"):
            try:
                self.cam_tab.import_state(ui["cam"])
            except Exception:  # noqa: BLE001
                data["warnings"].append("Состояние вкладки ЧПУ не удалось восстановить:\n" + traceback.format_exc(limit=3))
        doc.saved_sig = self._sig()
        self._update_title()
        self._sync_ptabs()
        msg = f"Проект открыт: {os.path.basename(path)}"
        self.statusBar().showMessage(msg)
        if data["warnings"]:
            QMessageBox.warning(self, "Открыть проект", "\n".join(data["warnings"]))

    def _set_loaded_results(self, mres: dict, mvar: dict):
        self.mresults = dict(mres)
        self.mvariant = {n: int(mvar.get(n, 0)) for n in mres}
        if self.cur_mat not in self.mresults:
            self.cur_mat = next(iter(self.mresults))
            self.project.default_material = self.cur_mat
            self._fill_mat_combos()
            self._fill_table()
        self._show_tab()

    # ------------------------------------------------------------ проекты (вкладки проектов)
    def _projects_dir(self) -> str:
        try:
            d = str(QSettings("CatNesting", "CatNesting").value("projects_dir", "") or "")
        except Exception:  # noqa: BLE001
            d = ""
        if not d:
            base = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")
            d = os.path.join(base, "CatNesting проекты")
        return d

    def set_projects_dir(self, d: str | None = None):
        if d is None:
            d = QFileDialog.getExistingDirectory(self, "Папка проектов", self._projects_dir())
        if d:
            try:
                QSettings("CatNesting", "CatNesting").setValue("projects_dir", d)
            except Exception:  # noqa: BLE001
                pass
            self.statusBar().showMessage(f"Папка проектов: {d}")

    @staticmethod
    def _safe_name(name: str) -> str:
        import re
        return re.sub(r'[\\/:*?"<>|]', "_", name).strip(" .") or "Проект"

    def _unique_path(self, folder: str, name: str) -> str:
        from ..projectio import EXT
        base = self._safe_name(name)
        path = os.path.join(folder, base + EXT)
        n = 2
        while os.path.exists(path):
            path = os.path.join(folder, f"{base} ({n}){EXT}")
            n += 1
        return path

    def _suggest_name(self) -> str:
        from ..projectio import EXT
        folder = self._projects_dir()
        used = {d.name.lower() for d in self.docs}
        n = 1
        while f"проект {n}" in used or os.path.exists(os.path.join(folder, f"Проект {n}{EXT}")):
            n += 1
        return f"Проект {n}"

    def _ui_snapshot(self) -> dict:
        return {"free": self.chk_free.isChecked(), "tex": self.chk_texture.isChecked(), "acc": self.cb_acc.currentIndex(),
                "var": self.sp_var.value(), "workers": self.sp_workers.value(), "kit": self.chk_kit.isChecked(),
                "kits": self.sp_kits.value(), "snap": self.sp_snap.value(), "simp": self.sp_simp.value()}

    def _apply_ui(self, ui: dict | None):
        o = self.project.options
        if ui:
            if ui.get("free"):
                self.chk_texture.setChecked(False)
                self.chk_free.setChecked(True)
            else:
                self.chk_free.setChecked(False)
                self.chk_texture.setChecked(bool(ui.get("tex", True)))
            self.cb_acc.setCurrentIndex(int(ui.get("acc", self.cb_acc.currentIndex())))
            self.sp_var.setValue(int(ui.get("var", self.sp_var.value())))
            self.sp_workers.setValue(int(ui.get("workers", self.sp_workers.value())))
            self.chk_kit.setChecked(bool(ui.get("kit", False)))
            self.sp_kits.setValue(int(ui.get("kits", 0)))
            self.sp_snap.setValue(float(ui.get("snap", 0.0)))
            self.sp_simp.setValue(float(ui.get("simp", self.sp_simp.value())))
        self.flat_tol.setValue(o.flatten_tol)
        self.join_tol.setValue(o.join_tol)
        self.drop_frame.setChecked(o.drop_container)
        self.chk_engrave.setChecked(o.engrave)

    def _sig(self) -> int:
        """Отпечаток состояния проекта: сравнивается с отпечатком на момент сохранения, чтобы знать о несохранённых правках."""
        parts: list = [tuple(self.tabs), self.cur_mat, tuple(sorted(self._ui_snapshot().items()))]
        for sf, g in self.project.entries():
            parts.append((sf.name, g.sample.signature(), g.qty, g.enabled, g.rotation, g.grain, g.auto, g.edges, g.material, g.block))
        parts.append(tuple(sorted((n, b["kits"], b["auto"]) for n, b in self.project.blocks.items())))
        parts.append(self.project.parts_share)
        for n in sorted(self.mresults):
            res = self.mresults[n]
            v = min(self.mvariant.get(n, 0), max(0, len(res) - 1))
            if not res:
                continue
            for sh in res[v].sheets:
                parts.append((n, v, sh.index, repr(getattr(sh, "guides", None))))
                for p in sh.placed:
                    parts.append((p.group_index, round(p.angle, 1), round(float(p.matrix[0, 2]), 1),
                                  round(float(p.matrix[1, 2]), 1), p.flip, p.frozen, p.lock_rot, p.gid))
        return hash(repr(parts))

    def _is_dirty(self, i: int | None = None) -> bool:
        i = self.cur_doc if i is None else i
        if i == self.cur_doc:
            return self._sig() != self.docs[i].saved_sig
        return self.docs[i].dirty

    def _is_pristine(self, doc: Doc) -> bool:
        return doc.path is None and not self.project.files and not self.mresults

    def _capture_doc(self):
        d = self.docs[self.cur_doc]
        self._sync_options()
        if self.view_mat:
            self.mvariant[self.view_mat] = max(0, self.cb_variant.currentIndex())
        d.dirty = self._sig() != d.saved_sig
        d.project, d.mresults, d.mvariant = self.project, self.mresults, self.mvariant
        d.tabs, d.cur_mat, d.ui = list(self.tabs), self.cur_mat, self._ui_snapshot()

    def _restore_doc(self, doc: Doc):
        self.project = doc.project
        self.mresults, self.mvariant = doc.mresults, doc.mvariant
        first = self.library.first()
        self.tabs = [n for n in doc.tabs if self.library.find(n) is not None] or ([first.name] if first else [])
        self.cur_mat = doc.cur_mat if doc.cur_mat in self.tabs else (self.tabs[0] if self.tabs else "")
        self.project.default_material = self.cur_mat
        self._apply_ui(doc.ui)
        self._fill_mat_combos()
        self.refresh_all()
        self._show_tab()
        for attr in ("_undo", "_redo"):
            lst = getattr(self.canvas, attr, None)
            if isinstance(lst, list):
                lst.clear()
        self._sync_history()
        self._update_title()

    def _update_title(self):
        d = self.docs[self.cur_doc]
        self.setWindowTitle(f"{BRAND} {__version__} — {d.name}")

    def _new_doc(self, name: str, path: str | None, reuse: bool = False) -> Doc:
        """Новая вкладка проекта. reuse=True: если текущая вкладка пустая и безымянная — используется она."""
        cur = self.docs[self.cur_doc]
        if reuse and self._is_pristine(cur):
            doc = cur
        else:
            self._capture_doc()
            import dataclasses
            doc = Doc()
            doc.project.options = dataclasses.replace(self.project.options)     # настройки импорта переходят в новый проект
            doc.ui = self._ui_snapshot()
            first = self.library.first()
            doc.tabs = [first.name] if first else []
            doc.cur_mat = doc.tabs[0] if doc.tabs else ""
            self.docs.append(doc)
            self.cur_doc = len(self.docs) - 1
            self._restore_doc(doc)
        doc.name, doc.path = name, path
        doc.saved_sig = self._sig()
        self._update_title()
        self._sync_ptabs()
        return doc

    def _switch_doc(self, i: int):
        if i == self.cur_doc or not (0 <= i < len(self.docs)):
            return
        if self._busy:
            self._sync_ptabs()
            return
        self._capture_doc()
        self.cur_doc = i
        self._restore_doc(self.docs[i])
        self._sync_ptabs()

    def _on_ptab_changed(self, i: int):
        if not self._ptabs_busy:
            self._switch_doc(i)

    def _sync_ptabs(self):
        if not hasattr(self, "ptabs"):
            return
        self._ptabs_busy = True
        tb = self.ptabs
        while tb.count() > len(self.docs):
            tb.removeTab(tb.count() - 1)
        while tb.count() < len(self.docs):
            tb.addTab("")
            i = tb.count() - 1
            btn = QToolButton()
            btn.setObjectName("TabClose")
            btn.setText("✕")
            btn.setToolTip(T("Закрыть проект"))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _c=False, b=btn: self._close_doc(self._ptab_of_button(b)))
            tb.setTabButton(i, tb.ButtonPosition.RightSide, btn)
        for i, d in enumerate(self.docs):
            dirty = self._is_dirty(i)
            text = ("● " if dirty else "") + d.name
            if tb.tabText(i) != text:
                tb.setTabText(i, text)
            tip = d.path or T("Проект ещё не сохранён")
            if tb.tabToolTip(i) != tip:
                tb.setTabToolTip(i, tip)
        if tb.currentIndex() != self.cur_doc:
            tb.setCurrentIndex(self.cur_doc)
        tb.setEnabled(not self._busy)
        self.btn_newproj.setEnabled(not self._busy)
        self._ptabs_busy = False

    def _ptab_of_button(self, btn) -> int:
        for i in range(self.ptabs.count()):
            if self.ptabs.tabButton(i, self.ptabs.ButtonPosition.RightSide) is btn:
                return i
        return -1

    def new_project(self, name: str | None = None):
        if self._busy:
            return
        if not name:
            name, ok = QInputDialog.getText(self, T("Новый проект"), T("Название проекта:"), text=self._suggest_name())
            if not ok or not name.strip():
                return
        self._create_project(name.strip(), reuse=True)

    def _create_project(self, name: str, reuse: bool = False):
        """Создаёт вкладку проекта и сразу файл проекта в папке проектов."""
        from ..projectio import save_project
        folder = self._projects_dir()
        path = self._unique_path(folder, name)
        doc = self._new_doc(os.path.splitext(os.path.basename(path))[0], path, reuse=reuse)
        try:
            os.makedirs(folder, exist_ok=True)
            save_project(path, self.project, self._settings(), None, 0, {"tabs": list(self.tabs), "tab": self.cur_mat},
                         __version__, [m for m in self.library.all() if m.name in self.tabs])
        except Exception:  # noqa: BLE001
            doc.path = None
            QMessageBox.warning(self, T("Новый проект"), T("Не удалось создать файл проекта в папке") + f" {folder}\n"
                                + T("Проект создан без файла: сохраните его через «Сохранить как…»."))
        doc.saved_sig = self._sig()
        self._sync_ptabs()
        self.statusBar().showMessage(f"{T('Проект создан')}: {doc.path or doc.name}")

    def _close_doc(self, i: int) -> bool:
        if self._busy or not (0 <= i < len(self.docs)):
            return False
        if i != self.cur_doc:
            self._switch_doc(i)
        doc = self.docs[self.cur_doc]
        if self._is_dirty():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle(T("Закрыть проект"))
            box.setText(f"«{doc.name}»: " + T("есть несохранённые изменения. Сохранить проект?"))
            b_save = box.addButton(T("Сохранить"), QMessageBox.AcceptRole)
            b_drop = box.addButton(T("Не сохранять"), QMessageBox.DestructiveRole)
            box.addButton(T("Отмена"), QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_save:
                if not self.save_project(False):
                    return False
            elif clicked is not b_drop:
                return False
        self.docs.pop(self.cur_doc)
        if not self.docs:
            nd = Doc()
            nd.ui = self._ui_snapshot()
            first = self.library.first()
            nd.tabs = [first.name] if first else []
            nd.cur_mat = nd.tabs[0] if nd.tabs else ""
            self.docs.append(nd)
            self.cur_doc = 0
            self._restore_doc(nd)
            nd.saved_sig = self._sig()
        else:
            self.cur_doc = min(self.cur_doc, len(self.docs) - 1)
            self._restore_doc(self.docs[self.cur_doc])
        self._sync_ptabs()
        return True

    def _startup(self):
        """При запуске: предложить создать проект (имя -> файл проекта), открыть существующий или работать без него."""
        dlg = StartDialog(self._projects_dir(), self._suggest_name(), self)
        dlg.exec()
        if dlg.action == "new":
            if dlg.folder != self._projects_dir():
                self.set_projects_dir(dlg.folder)
            self._create_project(dlg.name, reuse=True)
        elif dlg.action == "open":
            self.open_project()

    def closeEvent(self, ev):
        if self._busy and self.worker:
            self.worker.cancel()
        self._capture_doc()
        for i in range(len(self.docs)):
            if self.docs[i].dirty or (i == self.cur_doc and self._is_dirty()):
                if i != self.cur_doc:
                    self._switch_doc(i)
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Question)
                box.setWindowTitle(T("Выход"))
                box.setText(f"«{self.docs[i].name}»: " + T("есть несохранённые изменения. Сохранить проект?"))
                b_save = box.addButton(T("Сохранить"), QMessageBox.AcceptRole)
                b_drop = box.addButton(T("Не сохранять"), QMessageBox.DestructiveRole)
                box.addButton(T("Отмена"), QMessageBox.RejectRole)
                box.exec()
                clicked = box.clickedButton()
                if clicked is b_save:
                    if not self.save_project(False):
                        ev.ignore()
                        return
                elif clicked is not b_drop:
                    ev.ignore()
                    return
                self.docs[i].dirty = False
        ev.accept()

    def nuke_project(self):
        """Ядерная кнопка: одним нажатием стирает всё содержимое проекта (после подтверждения)."""
        if self._busy:
            return
        box = QMessageBox(self)
        box.setWindowTitle(T("Ядерная кнопка"))
        box.setIconPixmap(nuke_pixmap(110))
        box.setText("<b>" + T("Стереть весь проект?") + "</b>")
        box.setInformativeText(T("Файлы, позиции, раскладки и вкладки материалов будут удалены. "
                                 "Файл проекта на диске не изменится, пока вы не сохраните."))
        yes = box.addButton(T("Да, бабахнуть!"), QMessageBox.DestructiveRole)
        no = box.addButton(T("Нет, я передумал"), QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        if box.clickedButton() is not yes:
            return
        import dataclasses
        old = self.project.options
        self.project = Project()
        self.project.options = dataclasses.replace(old)
        first = self.library.first()
        self.tabs = [first.name] if first else []
        self.cur_mat = self.tabs[0] if self.tabs else ""
        self.project.default_material = self.cur_mat
        self._clear_results()
        self._fill_mat_combos()
        self.refresh_all()
        self._show_tab()
        self._sync_ptabs()
        self.statusBar().showMessage(T("Бабах! Проект стёрт."))

    def export_report(self):
        """PDF-отчёт: сводка, карты раскроя каждого листа по материалам, спецификация деталей, кромки полоской."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from ..export.report import ReportMaterial, build_pdf
        mats = []
        for name in self.tabs:
            lst = self.mresults.get(name)
            if not lst:
                continue
            v = self.mvariant.get(name, 0)
            if name == self.cur_mat:
                v = max(0, self.cb_variant.currentIndex())
            mats.append(ReportMaterial(name, lst[min(v, len(lst) - 1)], self._groups_of(name),
                                       {n: dict(b) for n, b in self.project.blocks.items()}))
        if not mats:
            QMessageBox.information(self, "Отчёт", self.tx("no_result"))
            return
        doc = self.docs[self.cur_doc]
        folder = os.path.dirname(doc.path) if doc.path else self._projects_dir()
        default = os.path.join(folder, f"{self._safe_name(doc.name)}_карты_раскроя.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить отчёт", default, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            assign_numbers([g for _, g in self.entries])
            build_pdf(path, doc.name, mats, __version__)
        except Exception:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Ошибка отчёта", traceback.format_exc())
            return
        QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(f"Отчёт сохранён: {path}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _sync_options(self):
        self.project.options = ImportOptions(flatten_tol=self.flat_tol.value(), join_tol=self.join_tol.value(),
                                             drop_container=self.drop_frame.isChecked(),
                                             engrave=self.chk_engrave.isChecked())

    def rebuild_import(self):
        self._sync_options()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.project.rebuild()
        finally:
            QApplication.restoreOverrideCursor()
        self._clear_results()
        self.refresh_all()

    # ------------------------------------------------------------ таблица
    def _fill_files(self):
        """Список файлов текущей вкладки материала: только файлы, у которых есть позиции в этом материале."""
        self._file_rows = []
        self.file_list.clear()
        for k, sf in enumerate(self.project.files):
            n = sum(1 for g in sf.result.groups if self._mat_of(g) == self.cur_mat)
            if n:
                self._file_rows.append(k)
                self.file_list.addItem(f"{sf.name}  —  позиций: {n}")
        if not self._file_rows:
            hint = QListWidgetItem(self.tx("drop_hint") if not self.project.files else T("В этом материале файлов нет"))
            hint.setFlags(Qt.NoItemFlags)
            self.file_list.addItem(hint)

    def refresh_all(self):
        self.entries = self.project.entries()
        self._ensure_tabs()
        self._sync_tabbar()
        self._fill_table()
        self._fill_report()
        if self.act_sheet.isChecked() and self.results:
            return
        self.act_parts.setChecked(True)
        self.canvas.show_groups(self._tab_groups())

    def _prune_blocks(self):
        """Убирает пустые блоки и пометки у деталей, чей блок не существует."""
        bl = self.project.blocks
        for _sf, g in self.entries:
            if g.block and g.block not in bl:
                g.block = ""
        used = {g.block for _sf, g in self.entries if g.block}
        for n in [n for n in bl if n not in used]:
            del bl[n]

    def _toggle_wide(self, on: bool):
        sp = self.split
        sizes = sp.sizes()
        total = sum(sizes)
        if on:
            self._sizes_before = sizes
            right = max(sizes[2], 300)
            left = int(total * 0.62)
            sp.setSizes([left, max(total - left - right, 200), right])
            self.btn_wide.setText("⇔ Уже")
        else:
            sp.setSizes(getattr(self, "_sizes_before", None) or [700, 560, 330])
            self.btn_wide.setText("⇔ Шире")

    def _on_col_resized(self, col: int, old: int, new: int):
        """Колонка не может стать уже своего содержимого (иначе «Кол-во/Авто» и другие ячейки наползают друг на друга)."""
        mn = self._col_min.get(col, 24)
        if new < mn:
            hh = self.table.horizontalHeader()
            hh.blockSignals(True)
            self.table.setColumnWidth(col, mn)
            hh.blockSignals(False)
            self.table.horizontalHeader().viewport().update()
        self._save_header()

    def _save_header(self, *_a):
        try:
            ws = [self.table.columnWidth(c) for c in range(self.table.columnCount())]
            QSettings("CatNesting", "CatNesting").setValue("table_widths_v3", ",".join(str(w) for w in ws))
        except Exception:  # noqa: BLE001
            pass

    def _on_header_click(self, col: int):
        if col == COL_GRAIN:
            idx = self._tab_idx()
            self.set_grain_all(not any(self.entries[k][1].grain for k in idx), False)

    def set_grain_all(self, on: bool, every_material: bool):
        """Включает/снимает «Текст.» у деталей текущего материала или у всех материалов."""
        idx = range(len(self.entries)) if every_material else self._tab_idx()
        for k in idx:
            self.entries[k][1].grain = on
        self._fill_table()
        self.statusBar().showMessage(T("Текстура включена у деталей") if on else T("Текстура снята с деталей"))

    # ------------------------------------------------------------ режим раскроя
    def set_cut_mode(self, mode: str, announce: bool = True):
        mode = "saw" if mode == "saw" else "mill"
        changed = mode != self.project.cut_mode
        self.project.cut_mode = mode
        self._apply_mode_ui()
        if changed and announce:
            self.statusBar().showMessage(T("Режим раскроя: распил пилой — результат нужно пересчитать") if mode == "saw"
                                         else T("Режим раскроя: фрезеровка — результат нужно пересчитать"))

    def _apply_mode_ui(self):
        """Показывает только те параметры, что относятся к текущему режиму."""
        from .widgets import set_row_visible
        saw = getattr(getattr(self, "project", None), "cut_mode", "mill") == "saw"
        if not hasattr(self, "_form_sheet"):
            return
        for w in (self.sp_gap, self.sp_tool):
            set_row_visible(self._form_sheet, w, not saw)
        lab = self._form_sheet.labelForField(self.sp_margin)
        if lab is not None:
            lab.setText("Обрезка кромок" if saw else "Отступ от края")
        set_row_visible(self._form_algo, self.sp_kerf, saw)
        set_row_visible(self._form_algo, self.cb_depth, saw)
        self.chk_bbox.setVisible(not saw)
        for w in (self.chk_free, self.cb_acc, self.sp_var, self.sp_workers, self.sp_simp):
            if w is self.sp_simp:
                continue
            if isinstance(w, QCheckBox):
                w.setVisible(not saw)
            else:
                set_row_visible(self._form_algo, w, not saw)
        if hasattr(self, "btn_mode_saw"):
            for b, on in ((self.btn_mode_mill, not saw), (self.btn_mode_saw, saw)):
                b.blockSignals(True)
                b.setChecked(on)
                b.blockSignals(False)
        if hasattr(self, "act_mode_saw"):
            self.act_mode_saw.blockSignals(True)
            self.act_mode_mill.blockSignals(True)
            self.act_mode_saw.setChecked(saw)
            self.act_mode_mill.setChecked(not saw)
            self.act_mode_saw.blockSignals(False)
            self.act_mode_mill.blockSignals(False)
        if hasattr(self, "act_cnc"):
            self.act_cnc.setEnabled(bool(getattr(self, "mresults", None)) and not saw)

    def _on_saw_changed(self, *_):
        self.project.saw_kerf = self.sp_kerf.value()
        self.project.saw_depth = int(self.cb_depth.currentData() or 3)
        self.project.bbox_check = self.chk_bbox.isChecked()

    def _sync_mode_from_project(self):
        pr = self.project
        self.chk_bbox.blockSignals(True)
        self.chk_bbox.setChecked(pr.bbox_check)
        self.chk_bbox.blockSignals(False)
        self.sp_kerf.blockSignals(True)
        self.sp_kerf.setValue(pr.saw_kerf)
        self.sp_kerf.blockSignals(False)
        i = self.cb_depth.findData(pr.saw_depth)
        self.cb_depth.blockSignals(True)
        self.cb_depth.setCurrentIndex(i if i >= 0 else 2)
        self.cb_depth.blockSignals(False)
        self._apply_mode_ui()

    def _on_maintab(self, i: int):
        self.stack.setCurrentIndex(i)
        if i == 3:
            self.prod_tab.activated()

    def _cam_context(self) -> dict:
        cm = getattr(self, "cur_mat", "")
        m = self.library.find(cm) if hasattr(self, "library") and cm else None
        sheets, sw, sh = [], 0.0, 0.0
        try:
            rl = self.mresults.get(cm, []) if cm else []
            v = self.mvariant.get(cm, 0)
            if cm == getattr(self, "view_mat", None) and hasattr(self, "cb_variant"):
                v = max(0, self.cb_variant.currentIndex())
            if rl and 0 <= v < len(rl):
                sheets = [x for x in rl[v].sheets if x.placed]
                sw, sh = rl[v].settings.width, rl[v].settings.height
        except Exception:  # noqa: BLE001
            sheets = []
        return {"material": cm if m else "—", "thickness": (m.eff_thickness if m else 0.0),
                "diameter": (m.tool_diameter if m else 0.0), "sheets": sheets, "sheet_w": sw, "sheet_h": sh}

    def go_cnc(self):
        self.maintabs.setCurrentIndex(3)
        self.prod_tab.set_step(1)

    def open_machines(self):
        from .machine_dialog import MachineDialog
        MachineDialog(self).exec()

    def _on_share(self, v: int):
        self.project.parts_share = v

    def _fill_table(self):
        self._sync_mode_from_project()
        self._fill_files()
        self._prune_blocks()
        if self.sp_share.value() != self.project.parts_share:
            self.sp_share.blockSignals(True)
            self.sp_share.setValue(self.project.parts_share)
            self.sp_share.blockSignals(False)
        assign_numbers([g for _, g in self.entries])
        idxs = self._tab_idx()
        bl = self.project.blocks
        singles = [k for k in idxs if not self.entries[k][1].block]
        groups = [(n, [k for k in idxs if self.entries[k][1].block == n]) for n in bl]
        groups = [(n, ks) for n, ks in groups if ks]
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.clearSpans()
        self.table.setRowCount(0)
        layout: list = []                               # (kind, значение): "head" заголовок раздела/блока, "row" позиция
        if groups and singles:
            layout.append(("title", T("Отдельные детали")))
        layout += [("row", k) for k in singles]
        for n, ks in groups:
            layout.append(("block", n))
            layout += [("row", k) for k in ks]
        self._row_entry = [v if kind == "row" else None for kind, v in layout]
        self._entry_row = {v: r for r, (kind, v) in enumerate(layout) if kind == "row"}
        self._row_block = {r: v for r, (kind, v) in enumerate(layout) if kind == "block"}
        self.table.setRowCount(len(layout))
        for r, (kind, v) in enumerate(layout):
            if kind == "row":
                self._fill_row(r, v)
            else:
                self._fill_head(r, kind, v, [k for k in idxs if self.entries[k][1].block == v] if kind == "block" else [])
        self.table.blockSignals(False)
        retranslate(self.table)
        self._update_totals()

    def _fill_head(self, r: int, kind: str, value: str, members: list):
        self.table.setSpan(r, 0, 1, 8)
        self.table.setRowHeight(r, 40 if kind == "block" else 26)
        ph = QTableWidgetItem("")
        ph.setFlags(Qt.NoItemFlags)
        self.table.setItem(r, 0, ph)
        w = QWidget()
        w.setObjectName("BlockHead")
        hl = QHBoxLayout(w)
        hl.setContentsMargins(8, 2, 8, 2)
        hl.setSpacing(8)
        if kind == "title":
            lab = QLabel(f"<b>{value}</b>")
            lab._noi18n = True
            hl.addWidget(lab)
            hl.addStretch(1)
            self.table.setCellWidget(r, 0, w)
            return
        b = self.project.blocks[value]
        others = sorted({self._mat_of(g) for _sf, g in self.entries if g.block == value} - {self.cur_mat})
        more = f" · {T('также')}: {', '.join(others)}" if others else ""
        lab = QLabel(f"▣ <b>{value}</b> <span style='color:gray'>({len(members)} {T('поз.')}{more})</span>")
        lab._noi18n = True
        lab.setToolTip(T("Блок-комплект. Правый клик — переименовать или разобрать."))
        hl.addWidget(lab, 1)
        sp = QSpinBox()
        sp.setRange(1, 9999)
        sp.setPrefix(T("комплектов: "))
        sp.setValue(b["kits"])
        sp.setEnabled(not b["auto"])
        sp.valueChanged.connect(lambda v, n=value: self._on_block_kits(n, v))
        hl.addWidget(sp)
        ak = QCheckBox(T("Авто"))
        ak.setToolTip(T("Автоподбор числа комплектов блока: сколько целых комплектов поместится на листы (лимит листов — справа). "
                        "Блоки подбираются первыми, отдельные детали с «Авто» добирают остаток."))
        ak.setChecked(b["auto"])
        ak.toggled.connect(lambda v, n=value, s_=sp: self._on_block_auto(n, s_, v))
        hl.addWidget(ak)
        self.table.setCellWidget(r, 0, w)

    def _on_block_kits(self, name: str, v: int):
        if name in self.project.blocks:
            self.project.blocks[name]["kits"] = v
            self._update_totals()

    def _on_block_auto(self, name: str, spin, on: bool):
        if name in self.project.blocks:
            self.project.blocks[name]["auto"] = on
            spin.setEnabled(not on)
            self._update_totals()

    def _block_tab(self, name: str):
        for _sf, g in self.entries:
            if g.block == name:
                return self._mat_of(g)
        return None

    def _next_block_name(self) -> str:
        i = 1
        while f"Комплект {i}" in self.project.blocks:
            i += 1
        return f"Комплект {i}"

    def _assign_block(self, rows: list[int]) -> bool:
        """Спрашивает название блока (можно выбрать существующий этой вкладки) и собирает позиции в него."""
        mine = [n for n in self.project.blocks if self._block_tab(n) == self.cur_mat]
        items = [self._next_block_name()] + mine + [n for n in self.project.blocks if n not in mine]
        name, ok = QInputDialog.getItem(self, T("Блок-комплект"),
                                        T("Название блока (выберите существующий или введите новое):"), items, 0, True)
        name = (name or "").strip()
        if not ok or not name:
            return False
        if name not in self.project.blocks:
            self.project.blocks[name] = {"kits": 1, "auto": False}
        for r in rows:
            g = self.entries[r][1]
            g.block = name
            g.auto = False
        return True

    def _on_kit_check(self, k: int, on: bool):
        """Галочка «Компл.» у позиции k (выполняется после выхода из сигнала — таблица перестраивается)."""
        rows = self._selected_rows()
        rows = rows if k in rows else [k]
        if on:
            self._assign_block(rows)
        else:
            for r in rows:
                self.entries[r][1].block = ""
        self._fill_table()

    def _rename_block(self, name: str):
        new, ok = QInputDialog.getText(self, T("Переименовать блок"), T("Новое название:"), text=name)
        new = (new or "").strip()
        if not ok or not new or new == name:
            return
        if new in self.project.blocks:
            QMessageBox.warning(self, T("Блок-комплект"), T("Блок с таким названием уже есть."))
            return
        self.project.blocks = {(new if n == name else n): b for n, b in self.project.blocks.items()}
        for _sf, g in self.entries:
            if g.block == name:
                g.block = new
        self._fill_table()

    def _dissolve_block(self, name: str):
        for _sf, g in self.entries:
            if g.block == name:
                g.block = ""
        self._fill_table()

    def _fill_row(self, r: int, k: int):
        sf, g = self.entries[k]
        on = QTableWidgetItem()
        on.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        on.setCheckState(Qt.Checked if g.enabled else Qt.Unchecked)
        on.setToolTip("Включить позицию в раскладку")
        self.table.setItem(r, COL_ON, on)
        num = QTableWidgetItem(str(g.number or k + 1))
        num.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(r, COL_NUM, num)
        name = QTableWidgetItem(f"{g.name} — {sf.name}")
        name.setToolTip(f"{g.name} — {sf.name}")
        name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(r, COL_NAME, name)
        qw = QWidget()
        ql = QHBoxLayout(qw)
        ql.setContentsMargins(2, 0, 2, 0)
        ql.setSpacing(6)
        spin = QSpinBox()
        spin.setRange(0, 999)                       # больше трёх знаков в позиции не бывает
        spin.setFixedWidth(60)
        spin.setValue(min(999, g.qty))
        spin.setEnabled(not g.auto)
        spin.valueChanged.connect(lambda v, grp=g: self._on_qty(grp, v))
        ql.addWidget(spin)
        in_block = bool(g.block) and g.block in self.project.blocks
        if in_block:
            spin.setToolTip(T("Деталей этой позиции в ОДНОМ комплекте блока"))
            name.setText("    " + name.text())
            ql.addStretch(1)
        ak = QCheckBox("Авто")
        ak.setToolTip("Автоподбор количества: программа сама подберёт, сколько таких деталей поместится на листы "
                      "(лимит листов — в панели справа; если 0 — один лист), учитывая размер листа, отступы и текстуру")
        ak.setChecked(g.auto)
        ak.toggled.connect(lambda v, grp=g, sp=spin: self._on_auto(grp, sp, v))
        if not in_block:
            ql.addWidget(ak)
        self.table.setCellWidget(r, COL_QTY, qw)
        it = QTableWidgetItem(f"{g.width:.0f} × {g.height:.0f}")
        it.setToolTip(f"{g.width:.1f} × {g.height:.1f} мм, площадь {g.area / 100:,.1f} см²".replace(",", " "))
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setTextAlignment(Qt.AlignCenter)
        self.table.setItem(r, COL_SIZE, it)
        cb = QComboBox()
        cb.addItems(ROTATIONS)
        cb.setToolTip("Нет — не вращать; 0°/180° — только переворот; Кратно 90° — повороты на 90°; "
                      "Свободно — угол подбирает программа")
        cb.setCurrentIndex(g.rotation)
        cb.currentIndexChanged.connect(lambda v, grp=g: setattr(grp, "rotation", v))
        self.table.setCellWidget(r, COL_ROT, cb)
        ck = QCheckBox()
        ck.setChecked(g.grain)
        ck.setToolTip("У детали есть направление текстуры (при включённой общей галочке не вращается на 90°)")
        ck.toggled.connect(lambda v, grp=g: setattr(grp, "grain", v))
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setAlignment(Qt.AlignCenter)
        hl.addWidget(ck)
        self.table.setCellWidget(r, COL_GRAIN, holder)
        kc = QCheckBox()
        kc.setChecked(in_block)
        kc.setToolTip(T("В блок-комплект: галочка откроет окно с названием блока"))
        kc.toggled.connect(lambda v, kk=k: QTimer.singleShot(0, lambda: self._on_kit_check(kk, v)))
        kh = QWidget()
        kl = QHBoxLayout(kh)
        kl.setContentsMargins(0, 0, 0, 0)
        kl.setAlignment(Qt.AlignCenter)
        kl.addWidget(kc)
        self.table.setCellWidget(r, COL_KIT, kh)

    def _table_menu(self, pos):
        rows = self._selected_rows()
        menu = QMenu(self)
        hr = self.table.rowAt(pos.y())
        if hr in getattr(self, "_row_block", {}):
            bn = self._row_block[hr]
            menu.addAction(T("Переименовать блок…")).triggered.connect(lambda: QTimer.singleShot(0, lambda: self._rename_block(bn)))
            menu.addAction(T("Разобрать блок (детали станут отдельными)")).triggered.connect(
                lambda: QTimer.singleShot(0, lambda: self._dissolve_block(bn)))
            menu.exec(self.table.viewport().mapToGlobal(pos))
            return
        if rows:
            menu.addAction(T("Собрать в блок-комплект…")).triggered.connect(
                lambda: QTimer.singleShot(0, lambda: self._on_kit_check(rows[0], True)))
            if any(self.entries[r][1].block for r in rows):
                menu.addAction(T("Убрать из блока")).triggered.connect(
                    lambda: QTimer.singleShot(0, lambda: self._on_kit_check(rows[0], False)))
            menu.addSeparator()
            sub = menu.addMenu(T("Перенести в материал"))
            for grp, ms in self.library.groups.items():
                gm = sub.addMenu(grp) if len(self.library.groups) > 1 else sub
                for m in ms:
                    if m.name == self.cur_mat:
                        continue
                    gm.addAction(m.name).triggered.connect(lambda _c=False, n=m.name: self._set_material(rows, n))
            ed = menu.addMenu(T("Кромка"))
            cur = self.entries[rows[0]][1].edges
            for k, nm in enumerate((T("сверху"), T("снизу"), T("слева"), T("справа"))):
                a = ed.addAction(nm)
                a.setCheckable(True)
                a.setChecked(cur[k])
                a.triggered.connect(lambda on, kk=k: self._set_edge(rows, kk, on))
            ed.addSeparator()
            ed.addAction(T("Снять кромку")).triggered.connect(lambda: self._set_edge(rows, -1, False))
            menu.addSeparator()
            menu.addAction(T("Удалить позицию"), self.remove_group)
        if not menu.isEmpty():
            menu.exec(self.table.viewport().mapToGlobal(pos))

    def _fill_report(self):
        lines = []
        for sf in self.project.files:
            i = sf.result.info
            lines.append(f"<b>{sf.name}</b>: {i['units']}; деталей {i['parts']}, отверстий {i['holes']}")
            for w in sf.result.warnings:
                lines.append(f"&nbsp;&nbsp;• {w}")
        self.report.setHtml("<br>".join(lines) if lines else "Файлы не добавлены.")

    def _update_totals(self):
        gl = self._tab_groups()
        bl = self.project.blocks

        def eff(g):
            return g.qty * (bl[g.block]["kits"] if g.block in bl else 1)

        def is_auto(g):
            return (g.auto and g.block not in bl) or (g.block in bl and bl[g.block]["auto"])

        pcs = sum(eff(g) for g in gl if g.enabled and not is_auto(g))
        area = sum(eff(g) * g.area for g in gl if g.enabled and not is_auto(g))
        auto = len({g.block for g in gl if g.enabled and g.block in bl and bl[g.block]["auto"]}) + \
            sum(1 for g in gl if g.enabled and g.auto and g.block not in bl)
        extra = f" + {T('авто')}: {auto} {T('поз.')}" if auto else ""
        self.total_label.setText(f"К раскладке: {pcs} шт., общая площадь {area / 1e6:.3f} м²{extra}")

    def _set_all(self, on: bool):
        for g in self._tab_groups():
            g.enabled = on
        self._fill_table()
        self.canvas.refresh_styles()

    def _on_item_changed(self, item: QTableWidgetItem):
        k = self._row_entry[item.row()] if 0 <= item.row() < len(self._row_entry) else None
        if item.column() == COL_ON and k is not None:
            self.entries[k][1].enabled = item.checkState() == Qt.Checked
            self.canvas.refresh_styles()
            self._update_totals()

    def _on_qty(self, grp, value: int):
        grp.qty = value
        self._update_totals()

    def _on_auto(self, grp, spin, on: bool):
        grp.auto = on
        spin.setEnabled(not on)
        self._update_totals()

    def _on_table_selection(self):
        rows = self._selected_rows()
        if rows:
            sf = self.entries[rows[0]][0]
            k = self.project.files.index(sf) if sf in self.project.files else -1
            if k in self._file_rows:
                self.file_list.setCurrentRow(self._file_rows.index(k))    # «Выкинь файл» работает по выбранной позиции
        if rows and self.act_parts.isChecked():
            idx = self._tab_idx()
            if rows[0] in idx:
                self.canvas.select_group(idx.index(rows[0]))

    def _on_gap_toggle(self, on: bool):
        self.canvas.constrain_drag = bool(on)
        try:
            QSettings("CatNesting", "CatNesting").setValue("drag_gap", bool(on))
        except Exception:  # noqa: BLE001
            pass
        self.statusBar().showMessage("Отступ на фрезу при перетаскивании " + ("включён." if on else
                                     "выключен: нарушения зазора подсвечиваются красным."))

    def _on_canvas_edit(self, msg: str):
        self.statusBar().showMessage(msg)
        v = self.cb_variant.currentIndex()
        if 0 <= v < len(self.results):
            res = self.results[v]
            res.manual_note = msg                   # проверка после ручной правки не пересчитывается
            res.stats = compute_stats(res.sheets, res.settings, res.requested)
            self._show_stats(res)
            self.cb_sheet.blockSignals(True)
            for k, sh in enumerate(res.sheets):
                self.cb_sheet.setItemText(k, f"Лист {sh.index} ({len(sh.placed)} дет.)")
            self.cb_sheet.blockSignals(False)

    def _on_canvas_group(self, gi: int):
        idx = self._tab_idx()
        if not 0 <= gi < len(idx):                     # и на листе, и среди деталей номер — внутри вкладки
            return
        r = self._entry_row.get(idx[gi])
        if r is None:
            return
        self.table.blockSignals(True)
        self.table.selectRow(r)
        self.table.blockSignals(False)

    def _settings(self) -> SheetSettings:
        # раскладка ВСЕГДА вертикальная (длинная сторона вверх), старт слева-снизу; поворот под стол — на вкладке ЧПУ
        sw, sh = self.sp_w.value(), self.sp_h.value()
        tv = self.cb_tex.currentIndex() == 1
        if sw > sh:
            sw, sh = sh, sw
            tv = not tv                      # текстура идёт вдоль длинной стороны: после поворота листа направление меняется
        return SheetSettings(
            width=sw, height=sh, count=self.sp_count.value(),
            margin=self.sp_margin.value(), gap=self.sp_gap.value(), tool_diameter=self.sp_tool.value(),
            keep_texture=self.chk_texture.isChecked(), free_rotation=self.chk_free.isChecked(), resolution=ACCURACY[self.cb_acc.currentIndex()][1],
            variants=self.sp_var.value(), workers=self.sp_workers.value(),
            texture_vertical=tv, origin=self.cb_origin.currentData() or "bl", kit_mode=False, kits=0,
            cut_mode=self.project.cut_mode, saw_kerf=self.sp_kerf.value(),
            saw_depth=int(self.cb_depth.currentData() or 3), bbox_check=self.chk_bbox.isChecked())

    def _set_busy(self, busy: bool):
        self._busy = busy
        self.left.setEnabled(not busy)
        self.right.setEnabled(not busy)
        self.act_run.setEnabled(not busy)
        self.act_cancel.setEnabled(busy)
        self.btn_run.setEnabled(not busy)
        self.btn_run.setText(self.tx("busy") if busy else self.tx("run"))
        self.btn_stop.setEnabled(busy)
        self.progress.setVisible(busy)
        if hasattr(self, "tabbar"):
            self._sync_ptabs()
            self.tabbar.setEnabled(not busy)
            self.btn_addtab.setEnabled(not busy)

    def run_nesting(self, *_args):
        try:
            only = self._ask_tabs()
            if only is None:
                return
            self._run_nesting(None, None, only=only)
        except Exception:  # noqa: BLE001
            self._set_busy(False)
            QMessageBox.critical(self, "Ошибка запуска раскладки", traceback.format_exc())

    def _ask_tabs(self):
        """Какие вкладки раскладывать. Одна вкладка с деталями — спрашивать не нужно (возвращает None = все)."""
        info = []
        for name in self.tabs:
            gl = self._groups_of(name)
            pos = [g for g in gl if g.enabled and g.qty > 0]
            if pos:
                info.append((name, len(pos), sum(g.qty for g in pos)))
        if len(info) < 2:
            return set() if not info else {info[0][0]}
        dlg = QDialog(self)
        dlg.setWindowTitle(T("Какие листы раскладывать"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(T("Отметьте вкладки (материалы), для которых нужна раскладка:")))
        boxes = []
        for name, npos, npcs in info:
            m = self.library.find(name)
            size = f" · {m.width:.0f}×{m.height:.0f}" if m else ""
            ck = QCheckBox(f"{name}{size} — {npos} {T('поз.')}, {npcs} {T('шт.')}"
                           + ("  ✓" if self.mresults.get(name) else ""))
            ck.setChecked(True)
            lay.addWidget(ck)
            boxes.append((name, ck))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.Accepted:
            return None
        chosen = {n for n, ck in boxes if ck.isChecked()}
        if not chosen:
            return None
        return chosen

    def _pins_of(self, name: str, gl: list):
        """Замороженные и с заблокированным вращением детали материала из его текущей раскладки: при запуске раскроя
        замороженные остаются на своих местах, пока заморозка не снята."""
        res = self.mresults.get(name) or []
        v = self.mvariant.get(name, 0)
        if not res:
            return None, None
        res = res[v if 0 <= v < len(res) else 0]
        fixed, locked = [], []
        for k, sh in enumerate(res.sheets):
            for p in sh.placed:
                if p.group_index >= len(gl) or p.group is not gl[p.group_index]:
                    continue
                if not (p.group.enabled and p.group.qty > 0):
                    continue
                if p.frozen:
                    fixed.append(dict(gi=p.group_index, sheet=k, matrix=p.matrix.copy(), angle=p.angle, flip=p.flip,
                                      lock_rot=p.lock_rot, gid=p.gid))
                elif p.lock_rot:
                    locked.append(dict(gi=p.group_index, angle=p.angle, flip=p.flip, gid=p.gid))
        return fixed or None, locked or None

    def renest_around(self):
        """Перераскладка показанного материала: замороженные остаются на местах, с заблокированным вращением —
        сохраняют угол, остальное раскладывается заново."""
        if self._busy or not self.results:
            return
        self._run_nesting(only={self.cur_mat})

    def _run_nesting(self, fixed=None, locked=None, only: set | None = None):
        """Раскладка по материалам: для каждого материала со включёнными деталями — своё задание со своим листом."""
        if self._busy:
            return
        groups = [g for _, g in self.entries]
        assign_numbers(groups)
        for g in groups:
            g.material = self._mat_of(g)
        base = self._settings()
        jobs = []
        self._pinned = 0
        for name in self.tabs:
            if only is not None and name not in only:
                continue
            gl = self._groups_of(name)
            if not any(g.enabled and g.qty > 0 for g in gl):
                continue
            m = self.library.find(name)
            st = m.settings(base)
            if st.usable_w <= 0 or st.usable_h <= 0:
                QMessageBox.warning(self, "Раскладка", f"{name}: " + T("отступ от края больше размера листа."))
                return
            bl = {n: dict(b) for n, b in self.project.blocks.items()
                  if any(g.block == n and g.enabled for g in gl)}
            fx, lk = self._pins_of(name, gl) if fixed is None else (fixed or None, locked or None)
            self._pinned = getattr(self, "_pinned", 0) + (len(fx) if fx else 0)
            jobs.append(dict(name=name, groups=gl, settings=st, fixed=fx, locked=lk,
                             blocks=bl, share=self.project.parts_share))
        if not jobs:
            QMessageBox.information(self, "Раскладка", self.tx("no_parts"))
            return
        self.progress.setValue(0)
        self._set_busy(True)
        self.statusBar().showMessage(self.tx("status_run"))
        self.worker = NestWorker(jobs)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def cancel_nesting(self):
        if self.worker:
            self.worker.cancel()
            self.statusBar().showMessage("Останавливаю…")

    def _on_progress(self, f: float, msg: str):
        self.progress.setValue(int(f * 100))
        self.statusBar().showMessage(msg)

    def _on_failed(self, text: str):
        self._set_busy(False)
        if text:
            QMessageBox.critical(self, "Ошибка раскладки", text)
        self.statusBar().showMessage("Раскладка остановлена" if not text else "Ошибка раскладки")

    def _on_done(self, data: dict):
        self._set_busy(False)
        self.mresults.update(data)
        for n in data:
            self.mvariant[n] = 0
        if self.cur_mat not in data:
            self.cur_mat = next(iter(data))
            self.project.default_material = self.cur_mat
            self._fill_mat_combos()
            self._fill_table()
        self._show_tab()
        ks = getattr(self.worker, "kits_used", {}) if self.worker else {}
        ai = getattr(self.worker, "auto_info", {}) if self.worker else {}
        if ai:
            for i in ai.values():                       # подобранное число комплектов — в заголовки блоков
                for bn, kk in i.get("kits", {}).items():
                    if bn in self.project.blocks:
                        self.project.blocks[bn]["kits"] = max(1, kk)
            self._fill_table()                          # в таблице — подобранные количества
        extra = ""
        if ai:
            parts = []
            for n, i in ai.items():
                it = [f"{k}: {v} " + T("компл.") for k, v in i.get("kits", {}).items()]
                it += [f"{k} — {v}" for k, v in i["counts"].items()]
                if it:
                    parts.append(f"{n}: " + ", ".join(it))
            if parts:
                extra += " " + T("Автоподбор") + ": " + "; ".join(parts)[:200] + "."
        if ks:
            extra = " " + T("Комплектов") + ": " + ", ".join(f"{n}: {k}" if len(ks) > 1 else str(k) for n, k in ks.items()) + "."
        if getattr(self, "_pinned", 0):
            extra += " " + T("Заморожено и оставлено на местах:") + f" {self._pinned}."
        self.statusBar().showMessage(self.tx("status_done") + extra)

    def _clear_results(self):
        self.mresults = {}
        self.mvariant = {}
        self.cb_variant.blockSignals(True)
        self.cb_variant.clear()
        self.cb_variant.blockSignals(False)
        self.cb_sheet.blockSignals(True)
        self.cb_sheet.clear()
        self.cb_sheet.blockSignals(False)
        self.stats.setText("")
        self.act_sheet.setEnabled(False)
        self.act_sheet.setChecked(False)
        self.act_parts.setChecked(True)
        self.act_dxf.setEnabled(False)
        self.act_svg.setEnabled(False)
        self.act_report.setEnabled(False)
        self._sync_tabbar()

    @staticmethod
    def _file_part(name: str) -> str:
        import re
        return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "материал"

    def _export(self, kind: str):
        """Сохраняет раскладки ВСЕХ материалов (выбранный вариант каждого) в папку: «<материал>_<номер листа>.<тип>»."""
        todo = []
        for name, res_list in self.mresults.items():
            v = self.mvariant.get(name, 0)
            if name == self.view_mat:
                v = max(0, self.cb_variant.currentIndex())
            if res_list and 0 <= v < len(res_list) and res_list[v].sheets:
                todo.append((name, res_list[v]))
        if not todo:
            QMessageBox.information(self, "Сохранение", self.tx("no_result"))
            return
        assign_numbers([g for _, g in self.entries])
        d = QFileDialog.getExistingDirectory(self, f"Папка для файлов {kind.upper()}")
        if not d:
            return
        ext = kind
        plan = [(os.path.join(d, f"{self._file_part(name)}_{sh.index}.{ext}"), sh) for name, res in todo for sh in res.sheets]
        exist = [os.path.basename(p) for p, _ in plan if os.path.exists(p)]
        if exist and QMessageBox.question(
                self, "Сохранение", T("Файлы уже есть и будут заменены:") + "\n" + "\n".join(exist[:8])
                + ("\n…" if len(exist) > 8 else "")) != QMessageBox.Yes:
            return
        try:
            from ..export.writers import write_dxf, write_svg
            writer = write_dxf if kind == "dxf" else write_svg
            for p, sh in plan:
                writer(p, sh, simplify=self.sp_simp.value())
        except Exception:  # noqa: BLE001
            QMessageBox.critical(self, "Ошибка сохранения", traceback.format_exc())
            return
        names = "\n".join(os.path.basename(p) for p, _ in plan[:10]) + ("\n…" if len(plan) > 10 else "")
        QMessageBox.information(self, "Сохранение", f"{self.tx('saved')} {d}\n{names}\n\n" + T("Масштаб 1:1, миллиметры."))
        self.statusBar().showMessage(f"{self.tx('saved')} {d} ({len(plan)})")

    def _export_cnc(self):
        """Управляющая программа (G-код) для каждого листа раскроя: пост-процессор ArtCAM .con."""
        todo = []
        for name, res_list in self.mresults.items():
            v = self.mvariant.get(name, 0)
            if name == self.view_mat:
                v = max(0, self.cb_variant.currentIndex())
            if res_list and 0 <= v < len(res_list) and res_list[v].sheets:
                todo.append((name, res_list[v]))
        if not todo:
            QMessageBox.information(self, "Программа ЧПУ", self.tx("no_result"))
            return
        from .cam_dialog import CamDialog
        dlg = CamDialog(self.sp_tool.value(), self)
        if dlg.exec() != QDialog.Accepted:
            return
        post, cs = dlg.result_values()
        if post is None:
            QMessageBox.information(self, "Программа ЧПУ", "Не выбран пост-процессор.")
            return
        d = QFileDialog.getExistingDirectory(self, "Папка для программ ЧПУ")
        if not d:
            return
        from dataclasses import replace

        from ..cam.toolpath import sheet_program
        written, warns = [], []
        try:
            for name, res in todo:
                m = self.library.find(name)
                th = (m.eff_thickness if m else 0) or 16.0
                for sh in res.sheets:
                    fn = f"{self._file_part(name)}_{sh.index}.{post.extension}"
                    text, w = sheet_program(sh, post, replace(cs, thickness=th), f"{name} лист {sh.index}")
                    with open(os.path.join(d, fn), "w", encoding="ascii", newline="") as fh:
                        fh.write(text)
                    written.append(fn)
                    warns += [f"{fn}: {x}" for x in w]
        except Exception:  # noqa: BLE001
            QMessageBox.critical(self, "Ошибка", traceback.format_exc())
            return
        msg = f"Сохранено {len(written)} файл(ов) в {d}:\n" + "\n".join(written[:10]) + ("\n…" if len(written) > 10 else "")
        if warns:
            msg += "\n\nПредупреждения:\n" + "\n".join(warns[:10])
        QMessageBox.information(self, "Программа ЧПУ", msg)
        self.statusBar().showMessage(f"Программы ЧПУ: {len(written)} шт. → {d}")

    def _on_variant(self, idx: int):
        if idx < 0 or idx >= len(self.results):
            return
        self.mvariant[self.view_mat] = idx
        res = self.results[idx]
        self.cb_sheet.blockSignals(True)
        self.cb_sheet.clear()
        for sh in res.sheets:
            self.cb_sheet.addItem(f"Лист {sh.index} ({len(sh.placed)} дет.)")
        self.cb_sheet.blockSignals(False)
        self._show_stats(res)
        if res.sheets:
            self.cb_sheet.setCurrentIndex(0)
            self._on_sheet(0)
        else:
            self.canvas.show_groups([])

    def _on_sheet(self, idx: int):
        v = self.cb_variant.currentIndex()
        if v < 0 or v >= len(self.results) or idx < 0:
            return
        res = self.results[v]
        if idx < len(res.sheets):
            self.act_sheet.setChecked(True)
            self.act_parts.setChecked(False)
            self._apply_sheet_look()
            self.canvas.show_sheet(res.sheets[idx], res.settings.eff_gap)

    def show_parts_view(self):
        self.act_parts.setChecked(True)
        self.act_sheet.setChecked(False)
        self.canvas.show_groups(self._tab_groups())

    def show_sheet_view(self):
        self.act_sheet.setChecked(True)
        self.act_parts.setChecked(False)
        self._on_sheet(self.cb_sheet.currentIndex())

    def _show_stats(self, res):
        st = res.stats
        v = getattr(res, "verify", None)
        mat = self.library.find(self.view_mat)
        rows = [
            f"<b>Листов использовано:</b> {st['sheets']} &nbsp; <b>Размещено деталей:</b> {st['placed']} из {st['requested']}",
            f"<b>Площадь деталей:</b> {st['parts_area'] / 1e6:.3f} м² &nbsp; "
            f"<b>Площадь листов:</b> {st['sheet_area'] / 1e6:.3f} м² &nbsp; "
            f"<b>Отходы:</b> {st['waste_area'] / 1e6:.3f} м²",
            f"<b>Плотность укладки:</b> {st['density']:.1f}% "
            f"<span style='color:gray'>(детали / занятая ими область; последний лист считается по занятому прямоугольнику)</span>",
            f"<b>Использование всего листа:</b> {st['utilization']:.1f}% "
            f"<span style='color:gray'>(остаток листа остаётся свободным для следующих заказов)</span>",
        ]
        if mat is not None:
            rows.insert(0, f"<b>Материал:</b> {mat.name} &nbsp; <b>Лист:</b> {res.settings.width:.0f} × {res.settings.height:.0f} мм, "
                           f"отступ {res.settings.margin:g}, зазор {res.settings.gap:g}")
        ai = getattr(res, "auto_info", None)
        if ai:
            lst = [f"{k} — {v} " + T("компл.") for k, v in ai.get("kits", {}).items()]
            lst += [f"{k} — {v} шт." for k, v in ai["counts"].items()]
            rows.insert(0, "<b>Автоподбор:</b> " + (", ".join(lst) or "—")
                        + f" &nbsp; <span style='color:gray'>(лимит листов: {ai['limit']}"
                        + ("" if ai["limit_given"] else ", не задан — взят 1") + ")</span>")
        ki = getattr(res, "kit_info", None)
        if ki:
            rows.insert(0, f"<b>Комплектов:</b> {ki['kits']} &nbsp; <b>Листов:</b> {ki['sheets']} из {ki['limit']}"
                           f"{'' if ki['limit_given'] else ' (лимит не задан — взято 10)'} &nbsp; "
                           f"<b>КИМ:</b> {ki['kim'] * 100:.1f}% "
                           f"<span style='color:gray'>({'подобрано перебором' if ki['auto'] else 'заданное число комплектов'}; "
                           f"КИМ = площадь деталей / площадь использованных листов)</span>")
        if self.roast:
            rows.append(f"<i>{roast_verdict(st['density'])}</i>")
        for g, n, why in res.unplaced:
            rows.append(f"<span style='color:{self._bad_color}'>Не размещено: {g.name} × {n} ({why})</span>")
        note = getattr(res, "manual_note", None)
        if note:
            rows.append(f"<i>Ручная правка: {note} Проверка раскладки после правок не пересчитывается.</i>")
        if v is not None:
            if v["ok"]:
                md = v["min_distance"]
                rows.append(f"<span style='color:{self._ok_color}'>Проверка: пересечений нет, зазоры соблюдены"
                            + (f" (минимальный {md:.2f} мм)" if md is not None else "") + "</span>")
            else:
                rows.append(f"<span style='color:{self._bad_color}'>Проверка нашла проблемы: " + "; ".join(v["problems"][:3]) + "</span>")
        self.stats.setText("<br>".join(rows))


def _install_excepthook():
    """В оконном .exe нет консоли: любую необработанную ошибку показываем и пишем в файл."""
    log = os.path.join(os.path.expanduser("~"), "CatNesting_error.log")

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass
        try:
            QMessageBox.critical(None, "Ошибка CatNesting", f"{text}\n\nЖурнал: {log}")
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = hook


def _paint_splash(w: int = 760, h: int = 420):
    """Стартовая плашка нового бренда, рисуется кодом: тёмное «стекло», логотип «В» с оранжевой чертой, тонкие линии."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
    pm = QPixmap(w, h)
    pm.fill(QColor(11, 13, 16))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    bg = QLinearGradient(0, 0, w, h)
    bg.setColorAt(0.0, QColor(12, 14, 17))
    bg.setColorAt(1.0, QColor(22, 26, 33))
    p.fillRect(0, 0, w, h, bg)
    # тонкие линии «траектории» справа: вложенные контуры детали, один — оранжевый
    for k in range(7):
        r = QRectF(w * 0.58 + k * 13, 62 + k * 13, w * 0.36 - k * 26, h - 124 - k * 26)
        path = QPainterPath()
        path.addRoundedRect(r, 46 - k * 4, 46 - k * 4)
        pen = QPen(QColor(255, 122, 26, 210) if k == 3 else QColor(255, 255, 255, 26 - k * 2), 1.0)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.drawPath(path)
    # стеклянная панель слева: светлая кромка и блик сверху
    panel = QRectF(34, 34, w * 0.52, h - 68)
    gl = QLinearGradient(0, panel.top(), 0, panel.bottom())
    gl.setColorAt(0.0, QColor(255, 255, 255, 24))
    gl.setColorAt(0.4, QColor(255, 255, 255, 9))
    gl.setColorAt(1.0, QColor(255, 255, 255, 5))
    p.setBrush(gl)
    p.setPen(QPen(QColor(255, 255, 255, 46), 1.0))
    p.drawRoundedRect(panel, 18, 18)
    hl = QLinearGradient(panel.left(), 0, panel.right(), 0)
    hl.setColorAt(0.0, QColor(255, 255, 255, 0))
    hl.setColorAt(0.5, QColor(255, 255, 255, 70))
    hl.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(QPen(hl, 1.0))
    p.drawLine(QPointF(panel.left() + 24, panel.top() + 1), QPointF(panel.right() - 24, panel.top() + 1))
    # логотип: скруглённый квадрат, буква «В», оранжевая диагональ
    lx, ly, ls = panel.left() + 36, panel.top() + 38, 96.0
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 120), 1.4))
    p.drawRoundedRect(QRectF(lx, ly, ls, ls), 22, 22)
    f = QFont()
    f.setPixelSize(64)
    f.setWeight(QFont.Medium)
    p.setFont(f)
    p.setPen(QColor(236, 238, 242))
    p.drawText(QRectF(lx, ly, ls, ls), Qt.AlignCenter, "В")
    p.setPen(QPen(QColor(255, 122, 26), 3.0, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(lx + ls * 0.22, ly + ls * 0.84), QPointF(lx + ls * 0.86, ly + ls * 0.16))
    # название и девиз
    f2 = QFont()
    f2.setPixelSize(46)
    f2.setWeight(QFont.Light)
    f2.setLetterSpacing(QFont.AbsoluteSpacing, 9)
    p.setFont(f2)
    p.setPen(QColor(240, 242, 246))
    p.drawText(QPointF(lx, ly + ls + 74), "ВЕРСТАК")
    f3 = QFont()
    f3.setPixelSize(13)
    f3.setWeight(QFont.Medium)
    f3.setLetterSpacing(QFont.AbsoluteSpacing, 4)
    p.setFont(f3)
    p.setPen(QColor(255, 122, 26))
    p.drawText(QPointF(lx + 2, ly + ls + 104), "ОТ ИДЕИ ДО ПРОЕКТА")
    # версия и тонкая полоска загрузки
    f4 = QFont()
    f4.setPixelSize(12)
    p.setFont(f4)
    p.setPen(QColor(141, 148, 160))
    p.drawText(QRectF(panel.left() + 36, panel.bottom() - 46, panel.width() - 72, 20), Qt.AlignLeft | Qt.AlignVCenter, f"версия {__version__}")
    p.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
    p.drawLine(QPointF(panel.left() + 36, panel.bottom() - 20), QPointF(panel.right() - 36, panel.bottom() - 20))
    p.setPen(QPen(QColor(255, 122, 26), 1.6, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(panel.left() + 36, panel.bottom() - 20), QPointF(panel.left() + 36 + panel.width() * 0.28, panel.bottom() - 20))
    p.end()
    return pm


def _make_splash():
    """Заставка при запуске (новый бренд, рисуется кодом). Не удалась — просто без заставки."""
    try:
        from PySide6.QtWidgets import QSplashScreen
        sp = QSplashScreen(_paint_splash(), Qt.WindowStaysOnTopHint)
        sp.show()
        return sp
    except Exception:  # noqa: BLE001
        return None


def run(argv=None) -> int:
    _install_excepthook()
    if sys.platform == "win32":
        try:                       # свой идентификатор: панель задач показывает иконку «Верстака», а не значок Python/безымянный
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Verstak.App")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(app_icon())
    splash = _make_splash()
    t0 = time.monotonic()
    app.processEvents()
    win = MainWindow()
    if splash is not None:                          # заставка держится минимум ~3 с, потом окно программы
        rest = max(0, int((3.0 - (time.monotonic() - t0)) * 1000))
        from PySide6.QtCore import QTimer

        def _open():
            win.show()
            splash.finish(win)
        QTimer.singleShot(rest, _open)
    else:
        win.show()
    return app.exec()
