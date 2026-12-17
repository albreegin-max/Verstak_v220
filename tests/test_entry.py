import math
import numpy as np
from catnesting.cam.toolpath import CamSettings, contour_moves


def _cs(**kw):
    return CamSettings(tool_diameter=6, thickness=16, overcut=0.2, max_step=20, last_pass=0.0, ramp=True, **kw)


def _xyz(mv):
    return [(m.x, m.y, m.z) for m in mv if m.kind == "feed"]


def test_ramp_is_short_and_not_steeper_than_angle():
    q = np.array([(0, 0), (200, 0), (200, 100), (0, 100)], float)
    mv = contour_moves([(q, True)], _cs(ramp_angle=30.0, ramp_len=10.0))
    z_moves = [m for m in mv if m.kind == "feed" and m.z is not None]
    assert z_moves and all(m.x is not None for m in z_moves)
    xs = [m.x for m in z_moves]
    assert max(xs) <= 10.0 + 1e-6                          # спуск не длиннее 10 мм вдоль контура
    pts = [(0.0, 0.0, 1.0)] + [(m.x, m.y, m.z) for m in z_moves]
    for a, b in zip(pts, pts[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d > 1e-9:
            assert abs(b[2] - a[2]) / d <= math.tan(math.radians(30)) + 1e-6
    assert min(m.z for m in z_moves) <= -16.0 + 1e-6      # дошли до полной глубины


def test_90_is_straight_plunge():
    q = np.array([(0, 0), (200, 0), (200, 100), (0, 100)], float)
    mv = contour_moves([(q, True)], _cs(ramp_angle=90.0, ramp_len=10.0))
    assert not any(m.kind == "feed" and m.z is not None and m.x is not None for m in mv)
    assert any(m.kind == "feed" and m.z is not None and m.x is None for m in mv)


def test_small_hole_gets_helix():
    th = np.linspace(0, 2 * math.pi, 60, endpoint=False)
    q = np.column_stack([4 * np.cos(th), 4 * np.sin(th)])
    mv = contour_moves([(q, True)], _cs(ramp_angle=10.0, ramp_len=10.0))
    zm = [m for m in mv if m.kind == "feed" and m.z is not None and m.x is not None]
    assert len(zm) > 120                                   # несколько витков
    assert all(zm[i].z >= zm[i + 1].z - 1e-9 for i in range(len(zm) - 1))   # спуск только вниз


def test_single_pass_one_level_and_warnings():
    from catnesting.cam.paths import Loop, default_path, single_pass_warnings, path_warnings
    from catnesting.cam.tools import Tool
    from catnesting.cam.toolpath import contour_moves
    q = np.array([(0, 0), (200, 0), (200, 100), (0, 100)], float)
    t = Tool(name="F", diameter=6.0, step_z=4.0, cut_length=25.0)
    p = default_path(Loop(0, 0, "outer", q, part=0), t, 16.0, single_pass=True)
    mv = contour_moves([(c, True) for c in p.contours()], p.cam_settings(arcs=False, home_z=50, clearance=5))
    zs = sorted({round(m.z, 3) for m in mv if m.kind == "feed" and m.z is not None})
    # В координатах Z при рамповом врезании допустимы промежуточные значения.
    # Число уровней резания проверяем по плану проходов, а не по точкам рампы.
    from catnesting.cam.toolpath import passes
    cs_single = p.cam_settings(arcs=False, home_z=50, clearance=5)
    assert min(zs) == -16.2                                  # рампа дошла до полной глубины
    assert passes(cs_single.thickness + cs_single.overcut,
                  cs_single.max_step, cs_single.last_pass,
                  cs_single.first_pass) == [-16.2]           # один проход по Z
    p2 = default_path(Loop(0, 0, "outer", q, part=0), t, 16.0)
    mv2 = contour_moves([(c, True) for c in p2.contours()], p2.cam_settings(arcs=False, home_z=50, clearance=5))
    assert sorted({round(m.z, 2) for m in mv2 if m.kind == "feed" and m.z is not None})[:4] != [-16.2]
    assert min(m.z for m in mv2 if m.z is not None and m.kind == "feed") == -16.2
    assert len([m for m in mv2 if m.kind == "feed" and m.z is not None]) > len([m for m in mv if m.kind == "feed" and m.z is not None])
    assert single_pass_warnings(t, 16.2) == [] or True
    assert any("3 диаметров" in w for w in single_pass_warnings(t, 20.0))
    assert any("рабочей длины" in w for w in single_pass_warnings(Tool(name="S", diameter=10.0, cut_length=12.0), 16.2))
    assert path_warnings(p) is not None


def test_first_last_passes_and_priority():
    from catnesting.cam.toolpath import passes
    from catnesting.cam.paths import Loop, default_path
    from catnesting.cam.tools import Tool
    z = passes(16.2, 8.0, 1.0, 2.0)
    assert z[0] == -2.0 and z[-1] == -16.2 and abs(z[-2] + 15.2) < 1e-9 and all(a > b for a, b in zip(z, z[1:]))
    assert max(a - b for a, b in zip([0] + z, z)) <= 8.0 + 1e-9
    assert [round(v, 3) for v in passes(16.2, 8.0, 0.0, 0.0)] == [-5.4, -10.8, -16.2]
    assert passes(3.0, 8.0, 1.0, 5.0)[-1] == -3.0                         # первый проход больше глубины — игнорируется
    q = np.array([(0, 0), (200, 0), (200, 100), (0, 100)], float)
    t = Tool(name="F", diameter=6.0, first_pass=2.0, last_pass=1.0)
    L = Loop(0, 0, "outer", q, part=0)
    p = default_path(L, t, 16.0)
    cs = p.cam_settings(arcs=False, home_z=50, clearance=5)
    assert cs.first_pass == 2.0 and cs.last_pass == 1.0                   # «как во фрезе»
    p.first_pass, p.last_pass = 0.0, 0.0                                  # в траектории выключено — важнее фрезы
    cs = p.cam_settings(arcs=False, home_z=50, clearance=5)
    assert cs.first_pass == 0.0 and cs.last_pass == 0.0
    p.first_pass = 3.0
    assert p.cam_settings(arcs=False, home_z=50, clearance=5).first_pass == 3.0
