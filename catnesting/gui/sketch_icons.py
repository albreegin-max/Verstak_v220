"""Значки вкладки «Эскизы», нарисованные кодом (без файлов): понятны с первого взгляда, подсказка — во всплывающем окне."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

FG = QColor(214, 222, 235)
ACC = QColor(255, 122, 26)
RED = QColor(235, 90, 80)
BLUE = QColor(110, 170, 255)
S = 28


def _pen(col=None, w=1.8):
    p = QPen(col or FG, w)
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
    if name == "toolop":                              # фреза над кромкой со срезом
        p.drawPolyline(QPolygonF([QPointF(4, 24), QPointF(4, 14), QPointF(12, 14), QPointF(20, 22), QPointF(24, 22)]))
        p.setPen(_pen(ACC, 1.8))
        p.drawLine(QPointF(14, 3), QPointF(14, 10))
        p.drawPolyline(QPolygonF([QPointF(10, 10), QPointF(14, 16), QPointF(18, 10)]))
    elif name == "facade":                            # дверца: рамка и филёнка
        p.drawRoundedRect(QRectF(5, 3, 18, 22), 2, 2)
        p.setPen(_pen(ACC, 1.6))
        p.drawRect(QRectF(9, 7, 10, 14))
    elif name == "relief":                            # волнистый рельеф
        pa = QPainterPath()
        pa.moveTo(3, 18)
        pa.cubicTo(8, 6, 12, 6, 14, 14)
        pa.cubicTo(16, 22, 20, 22, 25, 10)
        p.drawPath(pa)
        p.setPen(_pen(ACC, 1.6))
        p.drawLine(QPointF(3, 24), QPointF(25, 24))
    elif name == "bend":                              # изогнутая полоса с канавками
        pa = QPainterPath()
        pa.moveTo(3, 22)
        pa.lineTo(12, 22)
        pa.arcTo(QRectF(4, 6, 16, 16), 270, 180)
        pa.lineTo(24, 6)
        p.drawPath(pa)
        p.setPen(_pen(ACC, 1.6))
        for yy in (9, 13, 17):
            p.drawLine(QPointF(15, yy), QPointF(19, yy))
    elif name == "boundary":
        p.drawRect(QRectF(4, 8, 14, 14))
        p.drawRect(QRectF(10, 4, 14, 14))
        p.setPen(_pen(ACC, 1.8))
        p.drawRect(QRectF(10, 8, 8, 10))
        _dot(p, 14, 13)
    elif name == "line":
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
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(FG, 1.1))
        p.drawPath(a)
        p.drawPath(b)
        p.setPen(_pen(ACC, 2.0))                      # результат — контуром, без заливки (как остальные значки)
        p.drawPath(res)
    elif name == "weld":
        a = QPainterPath()
        a.addEllipse(QPointF(11, 14), 8, 8)
        b = QPainterPath()
        b.addEllipse(QPointF(18, 14), 8, 8)
        res = a.united(b)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(ACC, 2.0))
        p.drawPath(res)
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
    elif name.startswith("al_"):                 # выравнивание: опорная линия и две полосы (как в CorelDRAW)
        mode = name[3:]
        horiz = mode in ("left", "hcenter", "right")
        p.save()
        if not horiz:                            # вертикальные варианты — тот же рисунок, повёрнутый на 90°
            p.translate(S, 0)
            p.rotate(90)
            mode = {"top": "left", "vcenter": "hcenter", "bottom": "right"}[mode]
        bars = [(8, 15), (16, 9)]                # (смещение по оси, длина) двух полос
        if mode == "left":
            ref = 5
            rects = [QRectF(ref + 1, 6, 16, 6), QRectF(ref + 1, 16, 9, 6)]
        elif mode == "right":
            ref = 23
            rects = [QRectF(ref - 17, 6, 16, 6), QRectF(ref - 10, 16, 9, 6)]
        else:
            ref = 14
            rects = [QRectF(ref - 8, 6, 16, 6), QRectF(ref - 4.5, 16, 9, 6)]
        p.setPen(_pen(FG, 1.4))
        p.setBrush(Qt.NoBrush)
        for r in rects:
            p.drawRect(r)
        p.setPen(_pen(ACC, 2.2))
        p.drawLine(QPointF(ref, 3), QPointF(ref, 25))
        p.restore()
    elif name.startswith("di_"):                 # распределение: три объекта и маркеры (края / центры / промежутки)
        kind, axis = name[3:].split("_")
        p.save()
        if axis == "y":
            p.translate(S, 0)
            p.rotate(90)
        boxes = [QRectF(3, 8, 5, 12), QRectF(11.5, 5, 5, 18), QRectF(20, 10, 5, 8)]
        p.setPen(_pen(FG, 1.4))
        p.setBrush(Qt.NoBrush)
        for b in boxes:
            p.drawRect(b)
        p.setPen(_pen(ACC, 1.8))
        if kind in ("min", "center", "max"):
            for b in boxes:
                x = b.left() if kind == "min" else (b.center().x() if kind == "center" else b.right())
                p.drawLine(QPointF(x, 2), QPointF(x, 26))
        else:                                    # равные промежутки: две стрелки между объектами
            for x0, x1 in ((boxes[0].right(), boxes[1].left()), (boxes[1].right(), boxes[2].left())):
                p.drawLine(QPointF(x0 + 0.6, 14), QPointF(x1 - 0.6, 14))
                p.drawLine(QPointF(x0 + 0.6, 12), QPointF(x0 + 0.6, 16))
                p.drawLine(QPointF(x1 - 0.6, 12), QPointF(x1 - 0.6, 16))
        p.restore()
    elif name == "measure":                      # жёлтая рулетка (строительная): корпус, катушка и выдвинутая лента с делениями
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(FG, 1.6))
        p.drawRoundedRect(QRectF(3.5, 6.5, 14, 15), 4, 4)
        p.drawEllipse(QPointF(10.5, 14), 3.2, 3.2)
        p.setPen(_pen(ACC, 1.8))
        p.drawRect(QRectF(17.5, 17.5, 8.5, 3.2))           # лента — акцент
        for k in range(0, 4):
            p.drawLine(QPointF(19.5 + k * 2, 17.5), QPointF(19.5 + k * 2, 18.9 if k % 2 else 19.6))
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
    elif name == "export":
        p.drawRect(QRectF(4.5, 11.5, 15, 12))
        p.setPen(_pen(ACC, 1.8))
        p.drawLine(QPointF(13, 15), QPointF(24, 4))
        p.drawPolyline(QPolygonF([QPointF(16, 4), QPointF(24, 4), QPointF(24, 12)]))
    elif name == "import":
        p.drawRect(QRectF(9.5, 4.5, 15, 12))
        p.setPen(_pen(ACC, 1.8))
        p.drawLine(QPointF(14, 13), QPointF(3, 24))
        p.drawPolyline(QPolygonF([QPointF(3, 16), QPointF(3, 24), QPointF(11, 24)]))
    elif name == "image":
        p.drawRect(QRectF(3.5, 5.5, 21, 17))
        p.drawPolyline(QPolygonF([QPointF(4, 21), QPointF(10, 13), QPointF(15, 18), QPointF(18, 15), QPointF(24, 21)]))
        _dot(p, 19, 10, ACC, 2.2)
    elif name == "save":
        p.drawRect(QRectF(4.5, 4.5, 19, 19))
        p.drawRect(QRectF(9.5, 4.5, 9, 7))
        p.setPen(_pen(ACC, 1.8))
        p.drawRect(QRectF(8.5, 15.5, 11, 8))
    elif name == "hint":
        p.drawEllipse(QPointF(14, 14), 10, 10)
        p.drawLine(QPointF(14, 13), QPointF(14, 20))
        _dot(p, 14, 9, FG, 1.4)
    elif _app_draw(name, p):
        pass
    else:                                                     # запасной значок
        p.drawRect(QRectF(5.5, 5.5, 17, 17))


def _app_draw(name, p) -> bool:
    from . import app_icons
    return app_icons.draw(name, p)


def iconize(btn, name: str, size: int = 20):
    """Значок на кнопку (QPushButton/QToolButton) с подстройкой под тему."""
    from PySide6.QtCore import QSize
    btn.setIconSize(QSize(size, size))
    bind(btn.setIcon, name, size)


_BIND: list = []
_HOOKS: list = []
_LIGHT = False


def is_light() -> bool:
    return _LIGHT


def on_theme(fn):
    """fn() вызывается после каждой смены темы (холсты и линейки перекрашиваются)."""
    _HOOKS.append(fn)


def canvas_colors() -> dict:
    """Цвета рабочего поля «Эскизов» для текущей темы."""
    if _LIGHT:
        return dict(bg=(247, 248, 250), border=(150, 156, 168), grid=(222, 226, 233), ruler_bg=(236, 239, 244),
                    ruler_tx=(70, 78, 92), ruler_ln=(120, 128, 142), corner_tx="#5a6270", corner_bg="#eceff4")
    return dict(bg=(22, 24, 29), border=(90, 96, 110), grid=(46, 50, 60), ruler_bg=(26, 29, 36),
                ruler_tx=(150, 158, 172), ruler_ln=(110, 118, 132), corner_tx="#8a93a3", corner_bg="#1a1d24")


def set_light(light: bool):
    """Тема сменилась: контур значков — тёмный на светлой теме, светлый на тёмной; все привязанные значки перерисовываются."""
    global FG, _LIGHT
    _LIGHT = light
    FG = QColor(52, 60, 76) if light else QColor(214, 222, 235)
    alive = []
    for setter, name, size in _BIND:
        try:
            setter(icon(name, size))
            alive.append((setter, name, size))
        except RuntimeError:                                  # виджет уже удалён
            pass
    _BIND[:] = alive
    for fn in list(_HOOKS):
        try:
            fn()
        except RuntimeError:
            _HOOKS.remove(fn)


def bind(setter, name: str, size: int = S):
    """setter(icon) сейчас и при каждой смене темы: bind(btn.setIcon, "save", 24)."""
    setter(icon(name, size))
    _BIND.append((setter, name, size))


def icon(name: str, size: int = S) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(2 * size / S, 2 * size / S)
    global FG, ACC
    tint = None
    for suf, col in (("_dark", QColor(24, 28, 36)), ("_white", QColor(255, 255, 255))):
        if name.endswith(suf) and name not in ("play_dark", "play_white"):
            name, tint = name[:-len(suf)], col
    if tint is not None:                                      # значок на цветной кнопке: весь контур одним цветом
        old = FG, ACC
        FG = ACC = tint
        try:
            _draw(name, p)
        finally:
            FG, ACC = old
    else:
        _draw(name, p)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)
