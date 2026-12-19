"""Значки кнопок всей программы — в одной стилистике со значками «Эскизов»: контур цвета текста + цветные акценты
(зелёный — главное/создать, синий — перемещение/вид, красный — опасное/стоп). Рисуются кодом, подстраиваются под тему."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QBrush, QColor, QPainterPath, QPolygonF

from . import sketch_icons as si

DARK = QColor(24, 28, 36)
WHITE = QColor(255, 255, 255)
YEL = QColor(245, 200, 60)


def _page(p, x=6.5, y=3.5, w=15, h=21, fold=5):
    """Листок с загнутым углом."""
    p.drawPolyline(QPolygonF([QPointF(x + w - fold, y), QPointF(x, y), QPointF(x, y + h), QPointF(x + w, y + h),
                              QPointF(x + w, y + fold), QPointF(x + w - fold, y), QPointF(x + w - fold, y + fold),
                              QPointF(x + w, y + fold)]))


def _folder(p, col=None):
    p.drawPolyline(QPolygonF([QPointF(3, 22), QPointF(3, 7), QPointF(10, 7), QPointF(12, 10), QPointF(24, 10),
                              QPointF(24, 22), QPointF(3, 22)]))


def _plus(p, cx, cy, r=4, col=None):
    p.setPen(si._pen(col or si.ACC, 2.2))
    p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
    p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))
    p.setPen(si._pen())


def _tri(p, col, filled=True):
    p.setPen(si._pen(col, 1.6))
    p.setBrush(QBrush(col) if filled else QBrush())
    p.drawPolygon(QPolygonF([QPointF(8, 5), QPointF(23, 14), QPointF(8, 23)]))
    p.setBrush(QBrush())
    p.setPen(si._pen())


def _arrow(p, a, b, col, w=1.8, head=4.5):
    p.setPen(si._pen(col, w))
    p.drawLine(a, b)
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    for d in (0.5, -0.5):
        p.drawLine(b, QPointF(b.x() - head * math.cos(ang + d), b.y() - head * math.sin(ang + d)))
    p.setPen(si._pen())


def draw(name: str, p) -> bool:
    """Рисует значок name на сетке 28×28; False — такого значка нет."""
    FG, ACC, RED, BLUE = si.FG, si.ACC, si.RED, si.BLUE
    if name in ("play", "play_dark", "play_white"):
        _tri(p, {"play": ACC, "play_dark": DARK, "play_white": WHITE}[name])
    elif name in ("stop", "stop_white"):
        col = RED if name == "stop" else WHITE
        p.setPen(si._pen(col, 1.6))
        p.setBrush(QBrush(col))
        p.drawRoundedRect(QRectF(7, 7, 14, 14), 2.5, 2.5)
    elif name == "add_files":
        _page(p)
        _plus(p, 19, 20, 4)
    elif name == "add_folder":
        _folder(p)
        _plus(p, 19, 18, 4)
    elif name == "clear":
        for y in (8, 14, 20):
            p.drawLine(QPointF(5, y), QPointF(15, y))
        p.setPen(si._pen(RED, 2.2))
        p.drawLine(QPointF(17, 11), QPointF(24, 19))
        p.drawLine(QPointF(24, 11), QPointF(17, 19))
    elif name == "new":
        _page(p)
        p.setPen(si._pen(ACC, 1.8))
        p.drawLine(QPointF(10, 14), QPointF(18, 14))
        p.drawLine(QPointF(10, 18), QPointF(15, 18))
    elif name == "open_proj":
        _folder(p)
        _arrow(p, QPointF(13, 20), QPointF(13, 13), ACC)
    elif name == "save_as":
        p.drawRect(QRectF(4.5, 4.5, 19, 19))
        p.drawRect(QRectF(9.5, 4.5, 9, 7))
        p.setPen(si._pen(BLUE, 2.2))
        p.drawLine(QPointF(12, 22), QPointF(24, 12))
    elif name == "dxf":
        _page(p)
        p.setPen(si._pen(ACC, 1.8))
        p.drawPolyline(QPolygonF([QPointF(10, 21), QPointF(10, 14), QPointF(14, 11), QPointF(18, 14), QPointF(18, 21), QPointF(10, 21)]))
    elif name == "svg":
        _page(p)
        pa = QPainterPath(QPointF(10, 21))
        pa.cubicTo(QPointF(10, 12), QPointF(18, 22), QPointF(18, 13))
        p.setPen(si._pen(BLUE, 1.9))
        p.drawPath(pa)
    elif name == "gcode":
        _page(p)
        p.setPen(si._pen(ACC, 1.8))
        p.drawPolyline(QPolygonF([QPointF(10, 20), QPointF(10, 14), QPointF(15, 14), QPointF(15, 10), QPointF(18, 10)]))
        si._dot(p, 18, 10, ACC, 1.6)
    elif name == "pdf":
        _page(p)
        p.setPen(si._pen(RED, 3))
        p.drawLine(QPointF(9.5, 18), QPointF(18, 18))
        p.setPen(si._pen(FG, 1.5))
        p.drawLine(QPointF(10, 12), QPointF(17, 12))
    elif name == "parts":
        for x, y in ((4.5, 4.5), (15.5, 4.5), (4.5, 15.5), (15.5, 15.5)):
            p.drawRect(QRectF(x, y, 8, 8))
        p.setPen(si._pen(ACC, 1.8))
        p.drawRect(QRectF(15.5, 4.5, 8, 8))
    elif name == "layout":
        p.drawRect(QRectF(3.5, 5.5, 21, 17))
        p.setPen(si._pen(ACC, 1.8))
        p.drawRect(QRectF(6.5, 8.5, 8, 6))
        p.setPen(si._pen(BLUE, 1.8))
        p.drawRect(QRectF(16.5, 8.5, 5, 11))
        p.drawRect(QRectF(6.5, 16.5, 8, 3))
    elif name == "numbers":
        for x in (10, 17):
            p.drawLine(QPointF(x, 5), QPointF(x - 1.5, 23))
        for y in (11, 17):
            p.drawLine(QPointF(4, y), QPointF(24, y))
    elif name == "rot90":
        pa = QPainterPath()
        pa.arcMoveTo(QRectF(5, 5, 18, 18), 90)
        pa.arcTo(QRectF(5, 5, 18, 18), 90, -270)
        p.drawPath(pa)
        p.setPen(si._pen(ACC, 2))
        p.drawPolyline(QPolygonF([QPointF(9, 6), QPointF(14, 5), QPointF(13, 10)]))
    elif name == "theme":
        p.drawEllipse(QPointF(14, 14), 9, 9)
        pa = QPainterPath()
        pa.moveTo(14, 5)
        pa.arcTo(QRectF(5, 5, 18, 18), 90, -180)
        pa.closeSubpath()
        p.setBrush(QBrush(ACC))
        p.drawPath(pa)
    elif name == "tone":
        pa = QPainterPath()
        pa.addRoundedRect(QRectF(4, 5, 20, 14), 4, 4)
        p.drawPath(pa)
        p.drawPolyline(QPolygonF([QPointF(9, 19), QPointF(9, 24), QPointF(14, 19)]))
        for x in (10, 14, 18):
            si._dot(p, x, 12, ACC, 1.3)
    elif name == "remove":
        p.drawPolyline(QPolygonF([QPointF(7, 9), QPointF(8.5, 24), QPointF(19.5, 24), QPointF(21, 9)]))
        p.drawLine(QPointF(5, 9), QPointF(23, 9))
        p.drawPolyline(QPolygonF([QPointF(11, 9), QPointF(11, 5), QPointF(17, 5), QPointF(17, 9)]))
        p.setPen(si._pen(RED, 1.8))
        p.drawLine(QPointF(12, 13), QPointF(12.5, 20))
        p.drawLine(QPointF(16, 13), QPointF(15.5, 20))
    elif name in ("all_on", "all_off"):
        p.drawRoundedRect(QRectF(5, 5, 18, 18), 3, 3)
        if name == "all_on":
            p.setPen(si._pen(ACC, 2.4))
            p.drawPolyline(QPolygonF([QPointF(9, 14), QPointF(13, 18), QPointF(20, 9)]))
    elif name == "select_all":
        p.setPen(si._pen(FG, 1.6))
        p.drawRect(QRectF(4.5, 4.5, 19, 19))
        p.setPen(si._pen(ACC, 1.8))
        p.drawRect(QRectF(8.5, 8.5, 5, 5))
        p.drawRect(QRectF(15, 15, 5, 5))
    elif name == "start_pt":
        p.drawEllipse(QPointF(14, 14), 8, 8)
        p.setPen(si._pen(ACC, 2))
        p.drawLine(QPointF(14, 2), QPointF(14, 8))
        p.drawLine(QPointF(14, 20), QPointF(14, 26))
        p.drawLine(QPointF(2, 14), QPointF(8, 14))
        p.drawLine(QPointF(20, 14), QPointF(26, 14))
        si._dot(p, 14, 14, RED, 2)
    elif name == "sort":
        for i, w in enumerate((18, 13, 8)):
            p.setPen(si._pen(ACC if i == 0 else FG, 2.4))
            p.drawLine(QPointF(5, 8 + i * 6), QPointF(5 + w, 8 + i * 6))
    elif name == "cut":
        p.drawEllipse(QPointF(8, 21), 3.2, 3.2)
        p.drawEllipse(QPointF(20, 21), 3.2, 3.2)
        p.setPen(si._pen(ACC, 2))
        p.drawLine(QPointF(10, 18.5), QPointF(20, 5))
        p.drawLine(QPointF(18, 18.5), QPointF(8, 5))
    elif name == "move_part":
        p.drawRect(QRectF(4.5, 11.5, 9, 9))
        _arrow(p, QPointF(14, 8), QPointF(24, 8), BLUE, 2)
        _arrow(p, QPointF(24, 8), QPointF(24, 18), BLUE, 2)
    elif name == "map":
        _folder(p)
        p.setPen(si._pen(ACC, 1.8))
        p.drawLine(QPointF(7, 17), QPointF(20, 17))
        p.drawLine(QPointF(13.5, 13), QPointF(13.5, 20))
    elif name == "gear":
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(QPointF(14 + 7.5 * math.cos(a), 14 + 7.5 * math.sin(a)),
                       QPointF(14 + 10.5 * math.cos(a), 14 + 10.5 * math.sin(a)))
        p.drawEllipse(QPointF(14, 14), 7.5, 7.5)
        p.setPen(si._pen(ACC, 1.8))
        p.drawEllipse(QPointF(14, 14), 3, 3)
    elif name == "make_paths":
        p.setPen(si._pen(ACC, 1.8))
        p.drawPolyline(QPolygonF([QPointF(4, 21), QPointF(4, 8), QPointF(14, 8), QPointF(14, 18), QPointF(24, 18)]))
        si._dot(p, 4, 21, ACC)
        _arrow(p, QPointF(18, 18), QPointF(24, 18), ACC)
    elif name == "types":
        for y in (6, 12, 18):
            p.drawRect(QRectF(4.5, y - 1.5, 4, 4))
            p.drawLine(QPointF(11, y + 0.5), QPointF(24, y + 0.5))
        p.setPen(si._pen(ACC, 1.8))
        p.drawRect(QRectF(4.5, 4.5, 4, 4))
    elif name == "wide":
        _arrow(p, QPointF(14, 14), QPointF(24, 14), BLUE, 2)
        _arrow(p, QPointF(14, 14), QPointF(4, 14), BLUE, 2)
    elif name == "to_constructor":
        p.drawPolygon(QPolygonF([QPointF(14, 4), QPointF(23, 9), QPointF(23, 19), QPointF(14, 24), QPointF(5, 19), QPointF(5, 9)]))
        p.drawPolyline(QPolygonF([QPointF(5, 9), QPointF(14, 14), QPointF(23, 9)]))
        p.drawLine(QPointF(14, 14), QPointF(14, 24))
    elif name == "plus":
        _plus(p, 14, 14, 7)
    elif name == "check_ok":
        p.drawEllipse(QPointF(14, 14), 10, 10)
        p.setPen(si._pen(ACC, 2.4))
        p.drawPolyline(QPolygonF([QPointF(9, 14), QPointF(13, 18), QPointF(20, 9)]))
    else:
        return False
    return True
