"""Мультяшный ядерный гриб для кнопки «стереть проект»."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QPolygonF, QRadialGradient


def _star(p: QPainter, cx: float, cy: float, r: float, color: str):
    pts = []
    import math
    for k in range(8):
        a = math.pi / 4 * k
        rr = r if k % 2 == 0 else r * 0.42
        pts.append(QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)))
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawPolygon(QPolygonF(pts))


def nuke_pixmap(size: int = 96) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 100.0, size / 100.0)
    # вспышка
    g = QRadialGradient(QPointF(50, 46), 50)
    g.setColorAt(0.0, QColor(255, 236, 120, 235))
    g.setColorAt(0.55, QColor(255, 170, 60, 120))
    g.setColorAt(1.0, QColor(255, 120, 40, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(QRectF(0, 0, 100, 100))
    # земля
    p.setBrush(QColor("#5d4636"))
    p.drawEllipse(QRectF(10, 80, 80, 14))
    # ножка
    p.setBrush(QColor("#ff9d3d"))
    p.drawPolygon(QPolygonF([QPointF(40, 86), QPointF(60, 86), QPointF(56, 52), QPointF(44, 52)]))
    p.setBrush(QColor("#ffc45c"))
    p.drawPolygon(QPolygonF([QPointF(46, 84), QPointF(52, 84), QPointF(51, 54), QPointF(47, 54)]))
    # шапка из кружков
    for cx, cy, r, col in ((50, 34, 21, "#ff6a2b"), (31, 44, 14, "#ff6a2b"), (69, 44, 14, "#ff6a2b"),
                           (38, 24, 14, "#ff7a33"), (62, 24, 14, "#ff7a33")):
        p.setBrush(QColor(col))
        p.setPen(QPen(QColor("#a83a10"), 1.6))
        p.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))
    p.setPen(Qt.NoPen)
    for cx, cy, r in ((46, 26, 9), (63, 21, 6), (32, 38, 6)):
        p.setBrush(QColor(255, 205, 90, 200))
        p.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))
    # рожица
    for ex in (43, 58):
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor("#5a1d06"), 1.2))
        p.drawEllipse(QRectF(ex - 5, 33, 10, 11))
        p.setBrush(QColor("#2b0e03"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(ex - 1.6, 37, 4, 5))
    p.setPen(QPen(QColor("#5a1d06"), 1.8, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(QColor("#7a1f08"))
    p.drawChord(QRectF(42, 44, 16, 11), 180 * 16, 180 * 16)
    # искры
    _star(p, 12, 16, 7, "#ffe14d")
    _star(p, 88, 14, 6, "#ffe14d")
    _star(p, 90, 56, 5, "#fff2a8")
    _star(p, 9, 60, 4.5, "#fff2a8")
    p.end()
    return pm
