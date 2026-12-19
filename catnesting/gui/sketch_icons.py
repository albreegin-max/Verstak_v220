"""Значки вкладки «Эскизы», нарисованные кодом (без файлов): понятны с первого взгляда, подсказка — во всплывающем окне."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

FG = QColor(214, 222, 235)
ACC = QColor(139, 224, 74)
RED = QColor(235, 90, 80)
BLUE = QColor(110, 170, 255)
S = 28


def _pen(col=FG, w=1.8):
    p = QPen(col, w)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


def _dot(p, x, y, col=ACC, r=2.2):
    p.setPen(QPen(QColor(20, 22, 28), 1))
    p.setBrush(QBrush(col))
    p.drawEllipse(QPointF(x, y), r, r)
    p.setPen(_pen())
    p.setBrush(Qt.NoBrush)


def _draw(name: str, p: QPainter):
    p.setPen(_pen())
    p.setBrush(Qt.NoBrush)
    if name == "line":
        p.drawLine(QPointF(5, 23), QPointF(23, 5))
        _dot(p, 5, 23)
        _dot(p, 23, 5)
    elif name == "poly":
        p.drawPolyline(QPolygonF([QPointF(4, 22), QPointF(10, 8), QPointF(17, 17), QPointF(24, 5)]))
        for x, y in ((4, 22), (10, 8), (17, 17), (24, 5)):
            _dot(p, x, y, r=1.9)
    elif name == "rect":
        p.drawRect(QRectF(4.5, 8.5, 19, 12))
        _dot(p, 4.5, 8.5)
        _dot(p, 23.5, 20.5)
    elif name == "circle":
        p.drawEllipse(QPointF(14, 14), 9, 9)
        _dot(p, 14, 14, r=1.6)
        p.setPen(_pen(ACC, 1.4))
        p.drawLine(QPointF(14, 14), QPointF(21.4, 9))
    elif name == "arc":
        pa = QPainterPath(QPointF(4, 22))
        pa.cubicTo(QPointF(4, 6), QPointF(24, 4), QPointF(24, 22))
        p.drawPath(pa)
        _dot(p, 4, 22)
        _dot(p, 24, 22)
        _dot(p, 14, 8.2, BLUE)
    elif name == "slot":
        pa = QPainterPath()
        pa.addRoundedRect(QRectF(3.5, 9.5, 21, 9), 4.5, 4.5)
        p.drawPath(pa)
        _dot(p, 8, 14, r=1.6)
        _dot(p, 20, 14, r=1.6)
    elif name == "move":
        p.drawLine(QPointF(14, 3), QPointF(14, 25))
        p.drawLine(QPointF(3, 14), QPointF(25, 14))
        for pts in (((14, 3), (11, 7), (17, 7)), ((14, 25), (11, 21), (17, 21)), ((3, 14), (7, 11), (7, 17)), ((25, 14), (21, 11), (21, 17))):
            p.drawPolyline(QPolygonF([QPointF(*pts[1]), QPointF(*pts[0]), QPointF(*pts[2])]))
    elif name == "copy":
        p.drawRect(QRectF(4.5, 4.5, 12, 12))
        p.setPen(_pen(ACC, 1.8))
        p.drawRect(QRectF(11.5, 11.5, 12, 12))
    elif name == "rotate":
        pa = QPainterPath()
        pa.arcMoveTo(QRectF(5, 5, 18, 18), 40)
        pa.arcTo(QRectF(5, 5, 18, 18), 40, 270)
        p.drawPath(pa)
        p.setBrush(QBrush(ACC))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(19.5, 3), QPointF(24.5, 9.5), QPointF(16, 9.5)]))
    elif name == "mirror":
        p.setPen(_pen(RED, 1.4))
        pen = _pen(RED, 1.4)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.drawLine(QPointF(14, 2), QPointF(14, 26))
        p.setPen(_pen())
        p.drawPolygon(QPolygonF([QPointF(11, 6), QPointF(11, 22), QPointF(3, 22)]))
        p.setPen(_pen(ACC, 1.8))
        p.drawPolygon(QPolygonF([QPointF(17, 6), QPointF(17, 22), QPointF(25, 22)]))
    elif name == "size":
        p.drawRect(QRectF(5.5, 5.5, 12, 12))
        p.setPen(_pen(ACC, 1.8))
        p.drawLine(QPointF(14, 14), QPointF(24, 24))
        p.drawPolyline(QPolygonF([QPointF(24, 17), QPointF(24, 24), QPointF(17, 24)]))
    elif name == "combine":
        p.drawRect(QRectF(4.5, 4.5, 13, 13))
        p.drawRect(QRectF(10.5, 10.5, 13, 13))
        _dot(p, 14, 14, r=1.4)
    elif name == "ungroup":
        p.drawRect(QRectF(3.5, 3.5, 11, 11))
        p.setPen(_pen(ACC, 1.8))
        p.drawRect(QRectF(15.5, 15.5, 9, 9))
    elif name in ("union", "diff", "inter"):
        a = QPainterPath()
        a.addEllipse(QPointF(11, 14), 8, 8)
        b = QPainterPath()
        b.addEllipse(QPointF(18, 14), 8, 8)
        res = {"union": a.united(b), "diff": a.subtracted(b), "inter": a.intersected(b)}[name]
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(139, 224, 74, 190)))
        p.drawPath(res)
        p.setBrush(Qt.NoBrush)
        pen = _pen(FG, 1.3)
        pen.setStyle(Qt.DashLine if name != "union" else Qt.SolidLine)
        p.setPen(_pen(FG, 1.4))
        p.drawPath(a)
        p.drawPath(b)
    elif name == "undo":
        pa = QPainterPath(QPointF(8, 12))
        pa.cubicTo(QPointF(12, 6), QPointF(24, 8), QPointF(23, 19))
        p.drawPath(pa)
        p.drawPolyline(QPolygonF([QPointF(13, 6), QPointF(7, 12), QPointF(14, 16)]))
    elif name == "redo":
        pa = QPainterPath(QPointF(20, 12))
        pa.cubicTo(QPointF(16, 6), QPointF(4, 8), QPointF(5, 19))
        p.drawPath(pa)
        p.drawPolyline(QPolygonF([QPointF(15, 6), QPointF(21, 12), QPointF(14, 16)]))
    elif name == "delete":
        p.drawLine(QPointF(8, 8), QPointF(20, 20))
        p.drawLine(QPointF(20, 8), QPointF(8, 20))
        p.setPen(_pen(RED, 2.2))
        p.drawLine(QPointF(6, 6), QPointF(22, 22))
        p.drawLine(QPointF(22, 6), QPointF(6, 22))
    elif name == "join":
        p.drawLine(QPointF(3, 20), QPointF(12, 14))
        p.drawLine(QPointF(16, 14), QPointF(25, 8))
        p.setPen(_pen(ACC, 2))
        p.drawLine(QPointF(12, 14), QPointF(16, 14))
        _dot(p, 12, 14, r=1.6)
        _dot(p, 16, 14, r=1.6)
    elif name == "measure":                      # жёлтая рулетка (строительная): корпус, катушка и выдвинутая лента с делениями
        Y = QColor(255, 205, 40)
        D = QColor(60, 48, 10)
        p.setPen(QPen(D, 1.2))
        p.setBrush(QBrush(Y))
        p.drawRoundedRect(QRectF(3.5, 6.5, 14, 15), 4, 4)
        p.setBrush(QBrush(QColor(40, 42, 50)))
        p.drawEllipse(QPointF(10.5, 14), 3.6, 3.6)
        p.setPen(QPen(D, 1.0))
        p.setBrush(QBrush(Y))
        p.drawRect(QRectF(17.5, 17.5, 8.5, 3.2))           # лента
        p.setPen(QPen(D, 1.0))
        for k in range(0, 4):
            p.drawLine(QPointF(19.5 + k * 2, 17.5), QPointF(19.5 + k * 2, 18.9 if k % 2 else 19.6))
        p.setPen(QPen(D, 1.4))
        p.drawLine(QPointF(26, 16.3), QPointF(26, 21.9))   # крючок
        p.setPen(_pen())
        p.setBrush(Qt.NoBrush)
    elif name == "close":
        p.drawPolyline(QPolygonF([QPointF(6, 20), QPointF(6, 7), QPointF(21, 7), QPointF(21, 20)]))
        p.setPen(_pen(ACC, 2))
        p.drawLine(QPointF(6, 20), QPointF(21, 20))
        _dot(p, 6, 20, r=1.6)
        _dot(p, 21, 20, r=1.6)
    elif name == "check":
        p.drawEllipse(QPointF(14, 14), 10, 10)
        p.setPen(_pen(ACC, 2.2))
        p.drawPolyline(QPolygonF([QPointF(9, 14.5), QPointF(13, 18.5), QPointF(20, 9.5)]))
    elif name == "fit":
        for (x, y, dx, dy) in ((4, 4, 1, 1), (24, 4, -1, 1), (4, 24, 1, -1), (24, 24, -1, -1)):
            p.drawPolyline(QPolygonF([QPointF(x + 7 * dx, y), QPointF(x, y), QPointF(x, y + 7 * dy)]))
        p.drawRect(QRectF(10, 10, 8, 8))
    elif name == "3d":
        top = QPolygonF([QPointF(14, 4), QPointF(24, 9), QPointF(14, 14), QPointF(4, 9)])
        p.drawPolygon(top)
        p.drawPolyline(QPolygonF([QPointF(4, 9), QPointF(4, 19), QPointF(14, 24), QPointF(24, 19), QPointF(24, 9)]))
        p.drawLine(QPointF(14, 14), QPointF(14, 24))
    elif name == "grid":
        for k in (6, 11, 16, 21):
            p.drawLine(QPointF(k, 4), QPointF(k, 24))
            p.drawLine(QPointF(4, k + 1), QPointF(24, k + 1))
    elif name == "open":
        p.drawPolyline(QPolygonF([QPointF(3, 9), QPointF(3, 23), QPointF(22, 23), QPointF(25, 12), QPointF(9, 12), QPointF(7, 23)]))
        p.drawPolyline(QPolygonF([QPointF(3, 9), QPointF(3, 6), QPointF(10, 6), QPointF(12, 9), QPointF(21, 9), QPointF(21, 12)]))
    elif name == "save":
        p.drawRect(QRectF(4.5, 4.5, 19, 19))
        p.drawRect(QRectF(9.5, 4.5, 9, 7))
        p.setPen(_pen(ACC, 1.8))
        p.drawRect(QRectF(8.5, 15.5, 11, 8))
    elif name == "hint":
        p.drawEllipse(QPointF(14, 14), 10, 10)
        p.drawLine(QPointF(14, 13), QPointF(14, 20))
        _dot(p, 14, 9, FG, 1.4)
    else:                                                     # запасной значок
        p.drawRect(QRectF(5.5, 5.5, 17, 17))


def icon(name: str, size: int = S) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(2 * size / S, 2 * size / S)
    _draw(name, p)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)
