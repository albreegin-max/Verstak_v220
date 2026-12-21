import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import math  # noqa: E402
import numpy as np  # noqa: E402

from catnesting.cam import solid  # noqa: E402
from catnesting.cam.paths import Loop, default_path  # noqa: E402
from catnesting.cam.relief import build_relief  # noqa: E402
from catnesting.cam.tools import Tool  # noqa: E402


def _rect(x0, y0, x1, y1):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)


def _vpath(depth=4.0):
    t = Tool("V", kind="v_bit", diameter=12, angle=90, number=2)
    return default_path(Loop(0, 0, "outer", _rect(50, 50, 150, 150)), t, 16.0, depth=depth)


def test_profile_tool_not_stepped_but_relief():
    s = solid.build_solid(200, 200, 16.0, [_vpath()])
    assert all(not l.floor for l in s.levels)                # только «окно» в верхней грани под рельеф
    assert s.levels and s.levels[-1].loops
    assert s.relief is not None and len(s.rquads) > 100
    assert s.relief.zmin < 16.0 - 1.0


def test_relief_depth_and_rounded_corner():
    from catnesting.cam.relief import profile_passes
    p = _vpath()
    rel = build_relief(200, 200, 16.0, [p])
    poly, z0, tool = profile_passes([p], 16.0)[0]
    mid = (poly[0] + poly[1]) / 2
    assert abs(rel.height_at(mid[None])[0] - z0) < 0.6          # на оси прохода — дно (кончик фрезы)
    assert z0 < 16.0 - 1.0
    # V-канавка 90°: на расстоянии d от оси высота = z0 + d
    n = np.array([-(poly[1] - poly[0])[1], (poly[1] - poly[0])[0]])
    n /= np.hypot(*n)
    q = mid + n * 2.0
    q2 = mid - n * 2.0
    assert min(abs(rel.height_at(q[None])[0] - (z0 + 2.0)), abs(rel.height_at(q2[None])[0] - (z0 + 2.0))) < 0.2
    # внешний угол: диагональ дальше от оси, чем по нормали ⇒ рельеф выше (скругление), не «острый угол»
    c = poly[0]
    assert rel.height_at(np.array([[100.0, 100.0]]))[0] == 16.0
    assert rel.height_at(c[None])[0] <= z0 + 0.6


def test_quad_normals_up_and_slope():
    from catnesting.cam.relief import quad_normals
    Q = np.array([[[0, 0, 0], [1, 0, 1], [1, 1, 1], [0, 1, 0]],            # скат 45°
                  [[0, 0, 5], [1, 0, 5], [1, 1, 5], [0, 1, 5]]], float)    # плоскость
    n = quad_normals(Q)
    assert abs(n[0, 2] - math.sqrt(0.5)) < 1e-9 and abs(n[0, 0]) > 0.7
    assert abs(n[1, 2] - 1.0) < 1e-9
