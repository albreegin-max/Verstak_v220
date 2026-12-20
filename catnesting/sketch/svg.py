"""Запись эскиза в SVG (единицы — мм, ось Y вниз по правилам SVG: чертёж отражается, как принято в Corel/Inkscape)."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

from .model import Sketch


def _f(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def write_svg(sk: Sketch, path: str, ents=None) -> None:
    ents = list(sk.entities if ents is None else ents)
    boxes = [e.bbox() for e in ents]
    if boxes:
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    else:
        x0 = y0 = 0.0
        x1 = y1 = 100.0
    pad = 1.0
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    W, H = x1 - x0, y1 - y0
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(W)}mm" height="{_f(H)}mm" viewBox="{_f(x0)} {_f(-y1)} {_f(W)} {_f(H)}">']
    layers: dict[str, list] = {}
    for e in ents:
        layers.setdefault(e.layer, []).append(e)
    for name, items in layers.items():
        col = sk.layers[name].color if name in sk.layers else "#000000"
        out.append(f'<g id="{escape(name, {chr(34): "&quot;"})}" fill="none" stroke="{col}" stroke-width="0.2" stroke-linecap="round" stroke-linejoin="round">')
        for e in items:
            st = ""
            if getattr(e, "color", ""):
                st += f' stroke="{e.color}"'
            if getattr(e, "lw", 0) > 0:
                st += f' stroke-width="{_f(e.lw)}"'
            if e.kind == "line":
                (ax, ay), (bx, by) = e.pts[0], e.pts[1]
                out.append(f'<line x1="{_f(ax)}" y1="{_f(-ay)}" x2="{_f(bx)}" y2="{_f(-by)}"{st}/>')
            elif e.kind == "circle":
                out.append(f'<circle cx="{_f(e.pts[0][0])}" cy="{_f(-e.pts[0][1])}" r="{_f(e.r)}"{st}/>')
            elif e.kind == "arc":
                cx, cy = e.pts[0]
                a0, a1 = math.radians(e.a0), math.radians(e.a1)
                sw = (e.a1 - e.a0) % 360.0
                p0 = (cx + e.r * math.cos(a0), cy + e.r * math.sin(a0))
                p1 = (cx + e.r * math.cos(a1), cy + e.r * math.sin(a1))
                large = 1 if sw > 180.0 else 0
                out.append(f'<path d="M{_f(p0[0])} {_f(-p0[1])} A{_f(e.r)} {_f(e.r)} 0 {large} 0 {_f(p1[0])} {_f(-p1[1])}"{st}/>')
            else:                                                        # poly / path: ломаная с шагом 0,02 мм по кривым и дугам
                o = e.outline(0.02)
                if len(o) < 2:
                    continue
                if e.closed and len(o) > 1 and float(((o[0] - o[-1]) ** 2).sum()) < 1e-12:
                    o = o[:-1]
                d = "M" + " L".join(f"{_f(x)} {_f(-y)}" for x, y in o) + (" Z" if e.closed else "")
                out.append(f'<path d="{d}"{st}/>')
        out.append("</g>")
    out.append("</svg>")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
