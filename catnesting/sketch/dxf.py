"""Запись эскиза в DXF (R2000, ASCII): LINE / CIRCLE / ARC / LWPOLYLINE со слоями — читается Базис, Corel, AutoCAD и самим Верстаком."""
from __future__ import annotations

from .model import Sketch


def _w(out, code, val):
    out.append(f"{code:>3}")
    out.append(str(val))


def _sty(out, e):
    """Толщина (370, в сотых долях мм) и цвет (420, true color) линии объекта — только для чертежа, на раскрой не влияют."""
    if getattr(e, "lw", 0) > 0:
        _w(out, 370, int(round(e.lw * 100)))
    c = getattr(e, "color", "")
    if c and len(c) == 7 and c.startswith("#"):
        _w(out, 420, int(c[1:], 16))


def write_dxf(sk: Sketch, path: str):
    out: list[str] = []
    _w(out, 0, "SECTION"); _w(out, 2, "HEADER"); _w(out, 9, "$ACADVER"); _w(out, 1, "AC1015")
    _w(out, 9, "$INSUNITS"); _w(out, 70, 4); _w(out, 0, "ENDSEC")
    _w(out, 0, "SECTION"); _w(out, 2, "TABLES"); _w(out, 0, "TABLE"); _w(out, 2, "LAYER"); _w(out, 70, len(sk.layers))
    for name in sk.layers:
        _w(out, 0, "LAYER"); _w(out, 2, name); _w(out, 70, 0); _w(out, 62, 7); _w(out, 6, "CONTINUOUS")
    _w(out, 0, "ENDTAB"); _w(out, 0, "ENDSEC")
    _w(out, 0, "SECTION"); _w(out, 2, "ENTITIES")
    for e in sk.entities:
        if e.kind == "line":
            _w(out, 0, "LINE"); _w(out, 8, e.layer); _sty(out, e)
            for k, p in enumerate(e.pts):
                _w(out, 10 + k, f"{p[0]:.6f}"); _w(out, 20 + k, f"{p[1]:.6f}"); _w(out, 30 + k, 0)
        elif e.kind == "circle":
            _w(out, 0, "CIRCLE"); _w(out, 8, e.layer); _sty(out, e)
            _w(out, 10, f"{e.pts[0][0]:.6f}"); _w(out, 20, f"{e.pts[0][1]:.6f}"); _w(out, 30, 0); _w(out, 40, f"{e.r:.6f}")
        elif e.kind == "arc":
            _w(out, 0, "ARC"); _w(out, 8, e.layer); _sty(out, e)
            _w(out, 10, f"{e.pts[0][0]:.6f}"); _w(out, 20, f"{e.pts[0][1]:.6f}"); _w(out, 30, 0); _w(out, 40, f"{e.r:.6f}")
            _w(out, 50, f"{e.a0:.6f}"); _w(out, 51, f"{e.a1:.6f}")
        elif e.kind == "path":
            o = e.outline(0.02)
            if len(o) > 1 and e.closed and float(((o[0] - o[-1]) ** 2).sum()) < 1e-12:
                o = o[:-1]
            _w(out, 0, "LWPOLYLINE"); _w(out, 8, e.layer); _sty(out, e); _w(out, 90, len(o)); _w(out, 70, 1 if e.closed else 0)
            for x, y in o:
                _w(out, 10, f"{x:.6f}"); _w(out, 20, f"{y:.6f}")
        else:
            _w(out, 0, "LWPOLYLINE"); _w(out, 8, e.layer); _sty(out, e); _w(out, 90, len(e.pts)); _w(out, 70, 1 if e.closed else 0)
            bl = list(e.bulges) + [0.0] * (len(e.pts) - len(e.bulges))
            for p, b in zip(e.pts, bl):
                _w(out, 10, f"{p[0]:.6f}"); _w(out, 20, f"{p[1]:.6f}")
                if abs(b) > 1e-12:
                    _w(out, 42, f"{b:.9f}")
    _w(out, 0, "ENDSEC"); _w(out, 0, "EOF")
    with open(path, "w", encoding="cp1251", errors="replace", newline="\r\n") as f:
        f.write("\n".join(out) + "\n")
    sk.path = path
