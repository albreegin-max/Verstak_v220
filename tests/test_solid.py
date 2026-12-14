import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from catnesting.cam import solid  # noqa: E402
from catnesting.cam.paths import Loop, default_path  # noqa: E402
from catnesting.cam.tools import Tool  # noqa: E402


def _rect(x0, y0, x1, y1):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)


def _area(loops):
    return sum(solid.loop_area(q) for q in loops)


def test_iso_loops_circle_orientation_and_area():
    g = 0.5
    ys, xs = np.mgrid[0:60, 0:60]
    phi = (np.hypot((xs - 0.5) * g - 15, (ys - 0.5) * g - 15) - 6.0).astype(np.float32)
    phi[0, :] = phi[-1, :] = phi[:, 0] = phi[:, -1] = 1
    L = solid.iso_loops(phi, g)
    assert len(L) == 1
    assert abs(solid.loop_area(L[0]) - np.pi * 36) < 1.0          # воздух слева ⇒ площадь положительна (против часовой)
    c = L[0].mean(axis=0)
    assert abs(c[0] - 15) < 0.2 and abs(c[1] - 15) < 0.2


def test_solid_through_cut_and_pocket():
    t = Tool("A", diameter=6, number=1)
    through = default_path(Loop(0, 0, "outer", _rect(100, 100, 200, 200)), t, 16.0)
    pocket = default_path(Loop(1, 0, "pocket", _rect(300, 100, 400, 200)), t, 16.0, op="pocket", depth=5.0)
    s = solid.build_solid(500, 300, 16.0, [through, pocket])
    assert [round(l.z, 1) for l in s.levels] == [0.0, 11.0]
    a0, a1 = s.levels[0], s.levels[1]
    # рез снаружи детали шириной в диаметр фрезы: кольцо между 100..200 и 94..206 → площадь воздуха ≈ 106²−100² (скруглённые углы)
    ring = sum(abs(solid.loop_area(q)) for q in a0.loops if abs(solid.loop_area(q)) > 1000) 
    assert len(a0.loops) == 2
    outer = max(a0.loops, key=lambda q: abs(solid.loop_area(q)))
    inner = min(a0.loops, key=lambda q: abs(solid.loop_area(q)))
    assert abs(abs(solid.loop_area(inner)) - 100 * 100) < 100          # деталь цела (±1%)
    exp = 100 * 100 + 4 * 100 * 6 + np.pi * 36
    assert abs(abs(solid.loop_area(outer)) - exp) < 120
    # выборка: накопленная область уровня 11 = рез + прямоугольник выборки
    big = [q for q in a1.loops if abs(solid.loop_area(q)) > 5000 and q.mean(axis=0)[0] > 250]
    assert len(big) == 1 and abs(abs(solid.loop_area(big[0])) - 100 * 100) < 250
    # воздух слева у внешней границы реза: обход против часовой
    assert solid.loop_area(outer) > 0 and solid.loop_area(inner) < 0


def test_simplify_keeps_shape():
    a = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    c = np.column_stack([50 * np.cos(a), 50 * np.sin(a)])
    q = solid.simplify_loop(c, 0.05)
    assert 20 < len(q) < 200
    assert abs(solid.loop_area(q) - solid.loop_area(c)) < 15


def test_pocket_step_over_ridges_visible_in_solid():
    from catnesting.cam.paths import path_warnings
    t = Tool("A", diameter=4, number=1, step_over=1.5)
    p = default_path(Loop(1, 0, "pocket", _rect(250, 250, 350, 330)), t, 6.0, op="pocket", depth=2.0)
    s = solid.build_solid(800, 600, 6.0, [p])
    assert len(s.levels) == 1 and len(s.levels[0].loops) == 1            # дно выбрано целиком — без гребней
    assert abs(solid.loop_area(s.levels[0].loops[0]) - 100 * 80) < 150
    t2 = Tool("B", diameter=4, number=2, step_over=6.0)
    p2 = default_path(Loop(1, 0, "pocket", _rect(250, 250, 350, 330)), t2, 6.0, op="pocket", depth=2.0)
    assert len(solid.build_solid(800, 600, 6.0, [p2]).levels[0].loops) > 1   # шаг больше диаметра — гребни видны в модели
    assert any("гребни" in w for w in path_warnings(p2)) and not any("гребни" in w for w in path_warnings(p))
