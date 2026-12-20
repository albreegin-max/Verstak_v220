import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from catnesting.importer import read_drawing  # noqa: E402
from catnesting.sketch.dxf import write_dxf  # noqa: E402
from catnesting.sketch.model import Entity, Sketch  # noqa: E402
from catnesting.sketch.svg import write_svg  # noqa: E402


def _sk():
    sk = Sketch("t")
    sk.add(Entity("poly", "FK_16", [(0, 0), (100, 0), (100, 50), (0, 50)], [0, 0, 0, 0], True), snap=False)
    sk.add(Entity("circle", "FK_16", [(50, 25)], r=10), snap=False)
    return sk


def _area(raw):
    from catnesting.sketch.model import Sketch as S
    return sorted(round(float(np.ptp(p.points()[:, 0])), 1) for p in raw.paths) if hasattr(raw.paths[0], "points") else len(raw.paths)


def test_svg_roundtrip(tmp_path):
    sk = _sk()
    f = str(tmp_path / "a.svg")
    write_svg(sk, f)
    txt = open(f, encoding="utf-8").read()
    assert "<svg" in txt and "viewBox" in txt and "<circle" in txt
    new = Sketch.from_raw(read_drawing(f), "x")
    assert len(new.entities) == 2
    xs = sorted(round(e.bbox()[2] - e.bbox()[0], 1) for e in new.entities)
    assert xs == [20.0, 100.0]


def test_dxf_subset_export(tmp_path):
    sk = _sk()
    sub = Sketch("s")
    sub.layers.clear()
    sub.add(sk.entities[1], snap=False)
    f = str(tmp_path / "a.dxf")
    write_dxf(sub, f)
    new = Sketch.from_raw(read_drawing(f), "x")
    assert len(new.entities) == 1 and new.entities[0].kind == "circle"
