"""PDF-отчёт: карты раскроя по материалам, спецификация деталей, кромки полоской. Без Qt (reportlab)."""
from __future__ import annotations

import datetime
import os
import sys
from dataclasses import dataclass, field

from reportlab.pdfgen.canvas import FILL_EVEN_ODD

from ..core.geometry import apply_mat

ACCENT = (0.43, 0.60, 0.31)         # приглушённый зелёный — только тонкие акценты
DARK = (0.13, 0.14, 0.17)
GREY = (0.45, 0.46, 0.50)
LIGHT = (0.80, 0.81, 0.83)
EDGE = (0.72, 0.27, 0.22)           # цвет линии кромки
# цвета штриховки деталей — приглушённые, различаются направлением линий и лёгким оттенком
PALETTE = [(0.42, 0.55, 0.38), (0.62, 0.52, 0.30), (0.34, 0.50, 0.62), (0.62, 0.40, 0.40), (0.50, 0.44, 0.62),
           (0.34, 0.55, 0.52), (0.62, 0.46, 0.34), (0.52, 0.55, 0.32)]
EDGE_NAMES = ("верх", "низ", "лево", "право")

PAGE_W, PAGE_H = 842.0, 595.0       # A4 альбомная, pt
MM = 72.0 / 25.4


@dataclass
class ReportMaterial:
    name: str
    result: object                       # NestResult выбранного варианта
    groups: list = field(default_factory=list)   # позиции деталей этого материала
    blocks: dict = field(default_factory=dict)   # имя блока -> {"kits": n, "auto": bool}


# ------------------------------------------------------------------ шрифты
def _font_candidates():
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    win = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    return [
        (os.path.join(win, "segoeui.ttf"), os.path.join(win, "segoeuib.ttf")),
        (os.path.join(win, "arial.ttf"), os.path.join(win, "arialbd.ttf")),
        (os.path.join(here, "assets", "fonts", "DejaVuSans.ttf"), os.path.join(here, "assets", "fonts", "DejaVuSans-Bold.ttf")),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ]


def tech_font() -> str:
    """Чертёжный шрифт для номеров на карте (ISOCPEUR / GOST type A, если установлены), иначе обычный."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    win = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in ("isocpeur.ttf", "ISOCPEUR.TTF", "GOST_A.TTF", "gost_a.ttf", "gost-type-a.ttf"):
        f = os.path.join(win, name)
        if os.path.exists(f):
            try:
                pdfmetrics.registerFont(TTFont("CN-Tech", f))
                return "CN-Tech"
            except Exception:  # noqa: BLE001
                continue
    return register_fonts()[0]


def register_fonts() -> tuple[str, str]:
    """Регистрирует шрифт с кириллицей. Возвращает (обычный, жирный)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for reg, bold in _font_candidates():
        if os.path.exists(reg):
            try:
                pdfmetrics.registerFont(TTFont("CN-Regular", reg))
                pdfmetrics.registerFont(TTFont("CN-Bold", bold if os.path.exists(bold) else reg))
                return "CN-Regular", "CN-Bold"
            except Exception:  # noqa: BLE001
                continue
    return "Helvetica", "Helvetica-Bold"


# ------------------------------------------------------------------ рисование
class _Doc:
    def __init__(self, path: str, title: str, version: str):
        from reportlab.pdfgen import canvas
        self.c = canvas.Canvas(path, pagesize=(PAGE_W, PAGE_H))
        self.c.setTitle(title)
        self.c.setAuthor("CatNesting")
        self.f, self.fb = register_fonts()
        self.title = title
        self.version = version
        self.page = 0
        self.sub = ""

    # --- рамка страницы: тонкая рамка чертежа, шапка и штамп (основная надпись) внизу
    def new_page(self, heading: str, sub: str = ""):
        c = self.c
        if self.page:
            c.showPage()
        self.page += 1
        self.sub = sub
        m = 10 * MM
        c.setStrokeColorRGB(*DARK)
        c.setLineWidth(0.9)
        c.rect(m * 0.6, m * 0.6, PAGE_W - 1.2 * m, PAGE_H - 1.2 * m, stroke=1, fill=0)
        # шапка
        c.setFillColorRGB(*DARK)
        c.setFont(self.fb, 12.5)
        c.drawString(m + 2, PAGE_H - m - 15, heading)
        c.setFont(self.f, 9.5)
        c.setFillColorRGB(*GREY)
        c.drawRightString(PAGE_W - m - 2, PAGE_H - m - 15, self.title)
        c.setStrokeColorRGB(*DARK)
        c.setLineWidth(0.5)
        c.line(m * 0.6, PAGE_H - m - 22, PAGE_W - m * 0.6, PAGE_H - m - 22)
        # штамп
        x0, x1, y0 = m * 0.6, PAGE_W - m * 0.6, m * 0.6
        h = 16
        c.line(x0, y0 + h, x1, y0 + h)
        cells = [("Проект", self.title, 0.40), ("Раздел", heading, 0.30), ("Дата", datetime.date.today().strftime("%d.%m.%Y"), 0.10),
                 ("Программа", f"CatNesting {self.version}", 0.12), ("Стр.", str(self.page), 0.08)]
        cx = x0
        W = x1 - x0
        for k, (lab, val, fr) in enumerate(cells):
            w = W * fr
            if k:
                c.line(cx, y0, cx, y0 + h)
            c.setFillColorRGB(*GREY)
            c.setFont(self.f, 6)
            c.drawString(cx + 3, y0 + h - 6.5, lab)
            c.setFillColorRGB(*DARK)
            c.setFont(self.f, 8)
            c.drawString(cx + 3, y0 + 3, self.fit(val, w - 6, 8))
            cx += w
        c.setFillColorRGB(*DARK)

    def text(self, x, y, s, size=9.5, bold=False, color=DARK, align="l"):
        c = self.c
        c.setFont(self.fb if bold else self.f, size)
        c.setFillColorRGB(*color)
        {"l": c.drawString, "r": c.drawRightString, "c": c.drawCentredString}[align](x, y, str(s))

    def fit(self, s: str, width: float, size: float, bold=False) -> str:
        from reportlab.pdfbase.pdfmetrics import stringWidth
        font = self.fb if bold else self.f
        if stringWidth(s, font, size) <= width:
            return s
        while len(s) > 1 and stringWidth(s + "…", font, size) > width:
            s = s[:-1]
        return s + "…"

    def table(self, x, y, cols, rows, row_h=15.0, head_h=18.0, bottom=None, size=9, on_break=None):
        """Таблица с шапкой. cols: [(заголовок, ширина, выравнивание)]. Возвращает y после таблицы.
        При нехватке места вызывает on_break() (должна открыть новую страницу и вернуть новый y)."""
        c = self.c
        bottom = bottom if bottom is not None else 10 * MM + 14
        w = sum(cw for _h, cw, _a in cols)

        def head(y):
            c.setFillColorRGB(0.93, 0.935, 0.94)
            c.rect(x, y - head_h, w, head_h, stroke=0, fill=1)
            c.setStrokeColorRGB(*DARK)
            c.setLineWidth(0.6)
            c.line(x, y - head_h, x + w, y - head_h)
            c.line(x, y, x + w, y)
            cx = x
            for h, cw, al in cols:
                self.text(cx + (cw - 5 if al == "r" else cw / 2 if al == "c" else 5), y - head_h + 5.5, h, size, True,
                          align=al)
                cx += cw
            return y - head_h

        y = head(y)
        for k, row in enumerate(rows):
            if y - row_h < bottom:
                if on_break is None:
                    break
                y = on_break()
                y = head(y)
            c.setStrokeColorRGB(*LIGHT)
            c.setLineWidth(0.3)
            c.line(x, y - row_h, x + w, y - row_h)
            cx = x
            for (h, cw, al), val in zip(cols, row):
                s = self.fit(str(val), cw - 8, size)
                self.text(cx + (cw - 5 if al == "r" else cw / 2 if al == "c" else 5), y - row_h + 4.5, s, size, align=al)
                cx += cw
            y -= row_h
        c.setStrokeColorRGB(*DARK)
        c.setLineWidth(0.6)
        c.line(x, y, x + w, y)
        return y

    def save(self):
        self.c.showPage()
        self.c.save()


def _color(i: int):
    return PALETTE[i % len(PALETTE)]


def draw_sheet(doc: _Doc, sheet, x0, y0, w_pt, h_pt):
    """Карта раскроя листа в прямоугольнике (x0, y0, w_pt, h_pt); Y листа направлен вверх."""
    c = doc.c
    sc = min(w_pt / sheet.width, h_pt / sheet.height)
    ox = x0 + (w_pt - sheet.width * sc) / 2
    oy = y0 + (h_pt - sheet.height * sc)          # карта прижата к шапке

    def P(pt):
        return ox + pt[0] * sc, oy + pt[1] * sc

    # лист и поле раскладки
    c.setFillColorRGB(1, 1, 1)
    c.setStrokeColorRGB(*DARK)
    c.setLineWidth(0.9)
    c.rect(ox, oy, sheet.width * sc, sheet.height * sc, stroke=1, fill=1)
    mg = sheet.margin
    if mg > 0:
        c.setDash(2.5, 2.5)
        c.setLineWidth(0.3)
        c.setStrokeColorRGB(*GREY)
        c.rect(ox + mg * sc, oy + mg * sc, (sheet.width - 2 * mg) * sc, (sheet.height - 2 * mg) * sc, stroke=1, fill=0)
        c.setDash()
    for p in sheet.placed:
        col = _color(p.group_index)
        path = c.beginPath()
        for lp in [p.part.outer] + list(p.part.holes):
            pts = apply_mat(p.matrix, lp.polygon)
            if len(pts) < 3:
                continue
            path.moveTo(*P(pts[0]))
            for q in pts[1:]:
                path.lineTo(*P(q))
            path.close()
        # подложка — едва заметный оттенок, поверх тонкая штриховка (направление чередуется по позициям)
        c.setFillColorRGB(*[1 - (1 - v) * 0.16 for v in col])
        c.setStrokeColorRGB(*DARK)
        c.setLineWidth(0.45)
        c.drawPath(path, stroke=0, fill=1, fillMode=FILL_EVEN_ODD)
        c.saveState()
        c.clipPath(path, stroke=0, fill=0, fillMode=FILL_EVEN_ODD)
        _hatch(c, p, P, col, p.group_index % 2 == 0)
        c.restoreState()
        c.setStrokeColorRGB(*DARK)
        c.drawPath(path, stroke=1, fill=0, fillMode=FILL_EVEN_ODD)      # отверстия остаются пустыми
        _draw_edges(c, p, P, sc)
    # сверловка и пазы неполной глубины — тонкая пунктирная линия
    c.setDash(1.2, 1.2)
    c.setLineWidth(0.25)
    c.setStrokeColorRGB(*GREY)
    for p in sheet.placed:
        for segs, _closed, _layer in getattr(p.part, "drills", []):
            for sg in segs:
                pts = apply_mat(p.matrix, sg.flatten(0.3))
                if len(pts) < 2:
                    continue
                pa = c.beginPath()
                pa.moveTo(*P(pts[0]))
                for q in pts[1:]:
                    pa.lineTo(*P(q))
                c.drawPath(pa, stroke=1, fill=0)
    c.setDash()
    # номера деталей — поверх всего, чертёжным шрифтом
    tf = tech_font()
    for p in sheet.placed:
        x1, y1, x2, y2 = p.bbox
        wpt, hpt = (x2 - x1) * sc, (y2 - y1) * sc
        size = min(wpt, hpt) * 0.42
        if size < 4.0:
            continue
        size = min(size, 11.0)
        cx, cy = P(((x1 + x2) / 2, (y1 + y2) / 2))
        label = str(p.group.number or p.group_index + 1)
        from reportlab.pdfbase.pdfmetrics import stringWidth
        tw = stringWidth(label, tf, size)
        c.setFillColorRGB(1, 1, 1)                               # подложка под номер — читается поверх штриховки
        c.rect(cx - tw / 2 - 1.5, cy - size * 0.4, tw + 3, size * 0.95, stroke=0, fill=1)
        c.setFillColorRGB(*DARK)
        c.setFont(tf, size)
        c.drawCentredString(cx, cy - size * 0.3, label)


def _hatch(c, p, P, col, back: bool):
    """Тонкая штриховка под 45° внутри габарита детали (контур отсекается clipPath)."""
    x1, y1, x2, y2 = p.bbox
    ax, ay = P((x1, y1))
    bx, by = P((x2, y2))
    step = 4.2
    c.setStrokeColorRGB(*col)
    c.setLineWidth(0.22)
    w, h = bx - ax, by - ay
    n = int((w + h) / step) + 2
    for k in range(n):
        d = k * step
        if back:
            c.line(ax + d, ay, ax + d - h, by)
        else:
            c.line(ax + d - h, ay, ax + d, by)


def _draw_edges(c, p, P, sc):
    """Кромка — цветная полоска вдоль стороны рамки детали (стороны заданы в исходном чертеже: верх/низ/лево/право)."""
    edges = getattr(p.group, "edges", None)
    if not edges or not any(edges):
        return
    x1, y1, x2, y2 = p.part.outer.bbox
    sides = [((x1, y2), (x2, y2)), ((x1, y1), (x2, y1)), ((x1, y1), (x1, y2)), ((x2, y1), (x2, y2))]
    ctr = apply_mat(p.matrix, [((x1 + x2) / 2, (y1 + y2) / 2)])[0]
    cx, cy = P(ctr)
    width = max(1.4, 2.0 * sc)
    c.setStrokeColorRGB(*EDGE)
    c.setLineWidth(width)
    c.setLineCap(0)
    for on, (a, b) in zip(edges, sides):
        if not on:
            continue
        pa, pb = apply_mat(p.matrix, [a, b])
        ax, ay = P(pa)
        bx, by = P(pb)
        dx, dy = bx - ax, by - ay
        n = (dx * dx + dy * dy) ** 0.5
        if n < 1e-6:
            continue
        nx, ny = -dy / n, dx / n
        if (cx - ax) * nx + (cy - ay) * ny < 0:
            nx, ny = -nx, -ny
        off = width / 2
        c.line(ax + nx * off, ay + ny * off, bx + nx * off, by + ny * off)


def _qty_on_sheet(sheet):
    out: dict = {}
    for p in sheet.placed:
        key = id(p.group)
        out.setdefault(key, [p.group, 0])[1] += 1
    return sorted(out.values(), key=lambda t: (t[0].number or 0, t[0].name))


def _edges_text(g) -> str:
    e = getattr(g, "edges", None)
    return ", ".join(n for on, n in zip(e, EDGE_NAMES) if on) if e and any(e) else "—"


def _placed_total(res, g) -> int:
    return sum(1 for sh in res.sheets for p in sh.placed if p.group is g)


def build_pdf(path: str, project_name: str, materials: list[ReportMaterial], version: str = "") -> None:
    """Пишет PDF-отчёт: сводка, карты раскроя каждого листа, спецификация деталей по материалам."""
    doc = _Doc(path, f"{project_name}", version)
    m = 10 * MM
    today = datetime.date.today().strftime("%d.%m.%Y")

    # ---- сводка
    doc.new_page("Карты раскроя", today)
    y = PAGE_H - m - 24 - 22
    doc.text(m + 8, y, project_name, 22, True)
    y -= 20
    doc.text(m + 8, y, f"Дата: {today}    Материалов: {len(materials)}", 10.5, color=GREY)
    y -= 26
    rows = []
    for mt in materials:
        r = mt.result
        used = [sh for sh in r.sheets if sh.placed]
        placed = sum(len(sh.placed) for sh in used)
        area = sum(sh.used_area for sh in used)
        sarea = sum(sh.width * sh.height for sh in used) or 1.0
        sh0 = used[0] if used else (r.sheets[0] if r.sheets else None)
        size = f"{sh0.width:.0f} × {sh0.height:.0f}" if sh0 else "—"
        miss = sum(n for _g, n, _w in r.unplaced)
        rows.append([mt.name, size, len(used), placed, f"{area / sarea * 100:.1f} %", f"{miss}" if miss else "—"])
    cols = [("Материал", 250, "l"), ("Лист, мм", 120, "c"), ("Листов", 70, "c"), ("Деталей", 80, "c"),
            ("КИМ", 80, "c"), ("Не разм.", 70, "c")]
    doc.table(m + 8, y, cols, rows, row_h=18, head_h=20, size=10.5)

    # ---- карты и спецификации
    for mt in materials:
        r = mt.result
        sheets = [sh for sh in r.sheets if sh.placed]
        for k, sh in enumerate(sheets, 1):
            doc.new_page(f"{mt.name} — лист {k} из {len(sheets)}", project_name)
            top = PAGE_H - m - 24 - 12
            right_w = 215
            map_x, map_y = m + 4, m + 12
            map_w, map_h = PAGE_W - 2 * m - right_w - 18, top - map_y
            draw_sheet(doc, sh, map_x, map_y, map_w, map_h)
            rx = PAGE_W - m - right_w
            y = top
            doc.text(rx, y - 4, "Лист", 11, True)
            y -= 20
            used_area = sh.used_area
            info = [("Размер", f"{sh.width:.0f} × {sh.height:.0f} мм"), ("Отступ от края", f"{sh.margin:g} мм"),
                    ("Деталей на листе", len(sh.placed)), ("КИМ листа", f"{used_area / (sh.width * sh.height) * 100:.1f} %")]
            for a, b in info:
                doc.text(rx, y, a, 9.5, color=GREY)
                doc.text(rx + right_w, y, b, 9.5, True, align="r")
                y -= 14
            y -= 6
            doc.c.setStrokeColorRGB(*EDGE)
            doc.c.setLineWidth(3)
            doc.c.line(rx, y + 3, rx + 22, y + 3)
            doc.text(rx + 28, y, "кромка", 9, color=GREY)
            y -= 22
            doc.text(rx, y, "Детали на листе", 11, True)
            y -= 8
            rows = [[g.number or "", g.name, n, f"{g.width:.0f} × {g.height:.0f}"] for g, n in _qty_on_sheet(sh)]
            cols = [("№", 28, "c"), ("Название", 95, "l"), ("Шт.", 32, "c"), ("Размер", 60, "c")]
            doc.table(rx, y, cols, rows, row_h=14.5, head_h=17, size=8.5)

        # спецификация материала
        def brk():
            doc.new_page(f"{mt.name} — спецификация деталей", project_name)
            return PAGE_H - m - 24 - 16

        brk()
        y = PAGE_H - m - 24 - 16
        rows = []
        bl = mt.blocks or {}

        def want(g):
            return g.qty * (bl[g.block]["kits"] if getattr(g, "block", "") in bl else 1)

        ordered = [g for g in mt.groups if not getattr(g, "block", "") in bl] + \
                  [g for n in bl for g in mt.groups if getattr(g, "block", "") == n]
        for g in ordered:
            if not g.enabled or want(g) <= 0:
                continue
            placed = _placed_total(r, g)
            w = want(g)
            rows.append([g.number or "", g.name, f"{placed}" + ("" if placed == w else f" из {w}"),
                         f"{g.width:.0f} × {g.height:.0f}", f"{g.area / 1e6:.3f}", _edges_text(g),
                         (f"{g.block} (×{bl[g.block]['kits']})" if getattr(g, "block", "") in bl else "—")])
        total = sum(_placed_total(r, g) for g in mt.groups if g.enabled)
        cols = [("№", 36, "c"), ("Название", 220, "l"), ("Кол-во", 70, "c"), ("Размер, мм", 100, "c"),
                ("Площадь, м²", 80, "c"), ("Кромка", 120, "l"), ("Комплект", 150, "l")]
        y = doc.table(m + 8, y, cols, rows, row_h=16, head_h=19, size=9.5, on_break=brk)
        doc.text(m + 8, y - 16, f"Всего деталей: {total}", 10, True)
        if bl:
            kt = ", ".join(f"{n}: {b['kits']} компл." for n, b in bl.items()
                           if any(g.block == n and g.enabled for g in mt.groups))
            if kt:
                doc.text(m + 8, y - 32, f"Блоки-комплекты — {kt}", 10, False)
    doc.save()
