"""Диалог «Управляющая программа ЧПУ»: выбор поста (.con), инструмента и режимов → файлы программ по листам."""
from __future__ import annotations

import glob
import os
import shutil
import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QCheckBox, QPushButton, QSpinBox, QVBoxLayout)

from ..cam.post import Post
from ..cam.toolpath import CamSettings
from ..cam.tooldb import parse_tdb


def posts_dirs() -> list[str]:
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cam", "posts")
    user = os.path.join(os.path.expanduser("~"), "Documents", "CatNesting", "posts")
    return [base, user]


def list_posts() -> list[tuple[str, str]]:
    out = []
    seen = set()
    for d in posts_dirs():
        if not os.path.isdir(d):
            continue
        for f in sorted(os.path.join(d, n) for n in os.listdir(d) if n.lower().endswith(".con")):
            key = os.path.normcase(os.path.realpath(f))
            if key in seen:  # на Windows *.con и *.CON — один и тот же файл
                continue
            seen.add(key)
            try:
                out.append((Post.from_file(f).description or os.path.basename(f), f))
            except Exception:  # noqa: BLE001
                pass
    return out


class CamDialog(QDialog):
    def __init__(self, tool_diameter: float, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Управляющая программа ЧПУ")
        self.setMinimumWidth(460)
        self.st = QSettings("CatNesting", "CatNesting")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Пост-процессор</b> — формат ArtCAM (.con): станок и стойка определяются выбранным постом."))
        row = QHBoxLayout()
        self.cb_post = QComboBox()
        row.addWidget(self.cb_post, 1)
        b = QPushButton("Добавить .con…")
        b.clicked.connect(self._add_post)
        row.addWidget(b)
        lay.addLayout(row)
        form = QFormLayout()

        def spin(val, lo, hi, dec=1, suf=""):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setValue(val)
            s.setSuffix(suf)
            return s

        g = lambda k, d: float(self.st.value("cam_" + k, d))  # noqa: E731
        trow = QHBoxLayout()
        self.cb_tool = QComboBox()
        self.cb_tool.setMaxVisibleItems(25)
        self.cb_tool.currentIndexChanged.connect(self._pick_tool)
        trow.addWidget(self.cb_tool, 1)
        bt = QPushButton("База .tdb…")
        bt.setToolTip("База инструмента ArtCAM (tools.tdb): выбор фрезы подставляет диаметр, обороты, подачу и шаг по Z")
        bt.clicked.connect(self._add_tdb)
        trow.addWidget(bt)
        lay.addWidget(QLabel("<b>Инструмент</b> из базы ArtCAM (можно править значения ниже):"))
        lay.addLayout(trow)
        self._tools = []
        self.sp_d = spin(g("d", 8.0), 0.5, 50, 2, " мм")
        self.sp_t = QSpinBox()
        self.sp_t.setRange(1, 99)
        self.sp_t.setValue(int(g("t", 1)))
        self.sp_rpm = spin(g("rpm", 18000), 1000, 60000, 0, " об/мин")
        self.sp_f = spin(g("f", 12000), 100, 40000, 0, " мм/мин")
        self.sp_pf = spin(g("pf", 12000), 100, 40000, 0, " мм/мин")
        self.sp_step = spin(g("step", 10), 0.5, 50, 1, " мм")
        self.sp_over = spin(g("over", 0.2), 0, 5, 2, " мм")
        self.sp_clr = spin(g("clr", 5), 1, 50, 1, " мм")
        self.sp_home = spin(g("home", 50), 5, 300, 1, " мм")
        self.sp_last = spin(g("last", 1.0), 0, 10, 2, " мм")
        self.cb_dir = QComboBox()
        self.cb_dir.addItems(["Встречное", "Попутное"])
        self.cb_dir.setCurrentIndex(int(g("dir", 0)))
        self.cb_order = QComboBox()
        self.cb_order.addItems(["Сверху вниз", "Ближайший сосед"])
        self.cb_order.setCurrentIndex(int(g("order", 0)))
        self.ck_ramp = QCheckBox("Врезание по рампе зигзагом")
        self.ck_ramp.setChecked(bool(int(g("ramp", 1))))
        self.sp_ang = spin(g("ang", 60), 1, 89, 0, " °")
        self.sp_rlen = spin(g("rlen", 10), 1, 100, 1, " мм")
        self.ck_arcs = QCheckBox("Дуги G2/G3 (если пост поддерживает)")
        self.ck_arcs.setChecked(bool(int(g("arcs", 1))))
        form.addRow("Диаметр фрезы", self.sp_d)
        form.addRow("Номер инструмента", self.sp_t)
        form.addRow("Обороты шпинделя", self.sp_rpm)
        form.addRow("Подача резания", self.sp_f)
        form.addRow("Подача врезания", self.sp_pf)
        form.addRow("Глубина за проход", self.sp_step)
        form.addRow("Заглубление ниже плиты", self.sp_over)
        form.addRow("Высота быстрых ходов", self.sp_clr)
        form.addRow("Безопасная высота (ZH)", self.sp_home)
        form.addRow("Толщина последнего прохода", self.sp_last)
        form.addRow("Направление резания", self.cb_dir)
        form.addRow("Последовательность", self.cb_order)
        form.addRow("", self.ck_ramp)
        form.addRow("Макс. угол врезания", self.sp_ang)
        form.addRow("Макс. длина рампы", self.sp_rlen)
        form.addRow("", self.ck_arcs)
        lay.addLayout(form)
        lay.addWidget(QLabel("<span style='color:gray'>Z=0 — верх плиты. Сначала режутся отверстия, затем наружные контуры; "
                             "толщина берётся из материала. Сверловка и пазы неполной глубины пока в программу не входят.</span>"))
        btns = QHBoxLayout()
        btns.addStretch(1)
        ok = QPushButton("Сохранить программы…")
        ok.setObjectName("RunButton")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cn = QPushButton("Отмена")
        cn.clicked.connect(self.reject)
        btns.addWidget(cn)
        btns.addWidget(ok)
        lay.addLayout(btns)
        self._fill_posts()
        self._fill_tools()

    def _fill_posts(self, select: str = ""):
        self.cb_post.clear()
        want = select or str(self.st.value("cam_post", ""))
        for title, path in list_posts():
            self.cb_post.addItem(title, path)
            if path == want:
                self.cb_post.setCurrentIndex(self.cb_post.count() - 1)

    def _add_post(self):
        f, _ = QFileDialog.getOpenFileName(self, "Пост-процессор ArtCAM", "", "Пост-процессор (*.con *.con_);;Все файлы (*)")
        if not f:
            return
        d = posts_dirs()[1]
        os.makedirs(d, exist_ok=True)
        name = os.path.basename(f)
        if name.lower().endswith(".con_"):
            name = name[:-1]
        dst = os.path.join(d, name)
        try:
            shutil.copyfile(f, dst)
            Post.from_file(dst)
        except Exception as e:  # noqa: BLE001
            self.setWindowTitle(f"Не удалось прочитать пост: {e}")
            return
        self._fill_posts(dst)

    def result_values(self):
        path = self.cb_post.currentData()
        if not path:
            return None, None
        for k, w in (("d", self.sp_d), ("t", self.sp_t), ("rpm", self.sp_rpm), ("f", self.sp_f), ("pf", self.sp_pf),
                     ("step", self.sp_step), ("over", self.sp_over), ("clr", self.sp_clr), ("home", self.sp_home),
                     ("last", self.sp_last), ("ang", self.sp_ang), ("rlen", self.sp_rlen)):
            self.st.setValue("cam_" + k, w.value())
        self.st.setValue("cam_post", path)
        self.st.setValue("cam_dir", self.cb_dir.currentIndex())
        self.st.setValue("cam_order", self.cb_order.currentIndex())
        self.st.setValue("cam_ramp", int(self.ck_ramp.isChecked()))
        self.st.setValue("cam_arcs", int(self.ck_arcs.isChecked()))
        cs = CamSettings(tool_diameter=self.sp_d.value(), tool_number=int(self.sp_t.value()), rpm=self.sp_rpm.value(),
                         feed=self.sp_f.value(), plunge_feed=self.sp_pf.value(), max_step=self.sp_step.value(),
                         overcut=self.sp_over.value(), clearance=self.sp_clr.value(), home_z=self.sp_home.value(),
                         last_pass=self.sp_last.value(), climb=self.cb_dir.currentIndex() == 1,
                         order="top_down" if self.cb_order.currentIndex() == 0 else "nearest",
                         ramp=self.ck_ramp.isChecked(), ramp_angle=self.sp_ang.value(), ramp_len=self.sp_rlen.value(),
                         arcs=self.ck_arcs.isChecked(), tool_desc=self.cb_tool.currentText().split("  Ø")[0] or "Frez")
        return Post.from_file(path), cs

    # ------------------------------------------------------------ база инструмента
    def _tdb_path(self) -> str:
        user = os.path.join(posts_dirs()[1], "tools.tdb")
        return user if os.path.exists(user) else os.path.join(posts_dirs()[0], "tools.tdb")

    def _fill_tools(self):
        self.cb_tool.blockSignals(True)
        self.cb_tool.clear()
        self.cb_tool.addItem("— свои значения —")
        self._tools = []
        try:
            self._tools = parse_tdb(self._tdb_path())
        except Exception:  # noqa: BLE001
            self._tools = []
        for t in self._tools:
            self.cb_tool.addItem(t.title)
        self.cb_tool.blockSignals(False)

    def _pick_tool(self, i: int):
        if i <= 0 or i > len(self._tools):
            return
        t = self._tools[i - 1]
        self.sp_d.setValue(t.diameter)
        self.sp_rpm.setValue(t.rpm)
        self.sp_f.setValue(min(t.feed, self.sp_f.maximum()))
        self.sp_pf.setValue(min(t.plunge, self.sp_pf.maximum()))
        if t.step_z > 0:
            self.sp_step.setValue(t.step_z)

    def _add_tdb(self):
        f, _ = QFileDialog.getOpenFileName(self, "База инструмента ArtCAM", "", "База инструмента (*.tdb);;Все файлы (*)")
        if not f:
            return
        d = posts_dirs()[1]
        os.makedirs(d, exist_ok=True)
        try:
            shutil.copyfile(f, os.path.join(d, "tools.tdb"))
        except OSError:
            return
        self._fill_tools()
