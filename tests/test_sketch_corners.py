import math

import numpy as np

from catnesting.sketch import corners as C
from catnesting.sketch.model import Sketch, rect_entity


def _area(e):
    o = e.outline(0.005)
    x, y = o[:, 0], o[:, 1]
    return abs(0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def test_rect_corner_areas():
    sk = Sketch()
    r = 10.0
    exp = {C.ROUND: 6000 - (4 - math.pi) * r * r, C.SCALLOP: 6000 - math.pi * r * r, C.CHAMFER: 6000 - 4 * 10 * 6 / 2}
    for mode, area in exp.items():
        e = sk.add(rect_entity(0, 0, 100, 60))
        assert C.apply(e, mode, r, 10, 6) == 4
        assert abs(_area(e) - area) < 0.5, (mode, _area(e), area)
        e2 = sk.add(rect_entity(0, 0, 100, 60))
        e2.to_path()
        assert C.apply(e2, mode, r, 10, 6) == 4
        assert abs(_area(e2) - area) < 0.5, (mode, "path", _area(e2), area)


def test_only_selected_and_clamp():
    sk = Sketch()
    e = sk.add(rect_entity(0, 0, 100, 60))
    assert C.apply(e, C.ROUND, 10, only={0}) == 1 and len(e.pts) == 5
    big = sk.add(rect_entity(0, 0, 20, 20))
    C.apply(big, C.ROUND, 50)                       # радиус больше стороны — урезается, контур остаётся корректным
    x0, y0, x1, y1 = big.bbox()
    assert abs(x1 - x0 - 20) < 1e-6 and _area(big) > 0
