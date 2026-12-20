import numpy as np
from catnesting.cam.paths import Loop, default_path
from catnesting.cam.sim import simulate
from catnesting.cam.solid import build_solid
from catnesting.cam.tools import Tool


def _sq():
    return Loop(0, 0, "outer", np.array([[50, 50], [150, 50], [150, 150], [50, 150]], float), "д", part=0)


def test_axis_and_cut_len():
    v = Tool(kind="v_bit", diameter=32, angle=90)
    assert abs(v.axis_r - 16) < 1e-9 and abs(v.cut_len_calc - 16) < 1e-9
    r = Tool(kind="roundover", diameter=16, arc_r=6, inner_d=4, rel_offset=-7.8)
    assert abs(r.axis_r - 0.2) < 1e-9
    r.rel_inner = True
    assert abs(r.axis_r - (2 - 7.8 if 2 - 7.8 > 0 else 0)) < 1e-9
    assert Tool().axis_r == 4.0


def test_profile_steps_monotonic():
    for t in (Tool(kind="v_bit", diameter=20, angle=60), Tool(kind="ball", diameter=12), Tool(kind="roundover", diameter=16, arc_r=6, inner_d=4)):
        st = t.profile_steps(10)
        assert all(st[i][0] <= st[i + 1][0] + 1e-9 for i in range(len(st) - 1))
        assert all(st[i][1] <= st[i + 1][1] + 1e-9 for i in range(len(st) - 1))
        assert abs(st[-1][1] - t.diameter / 2) < 1e-6


def test_contour_offset_uses_axis_r():
    t = Tool(kind="v_bit", diameter=10, angle=90, rel_offset=-3.0)        # ось на 2 мм от кромки
    p = default_path(_sq(), t, 10.0, op="cut", side="out", depth=3.0)
    q = p.contours()[0]
    assert abs(q[:, 0].min() - 48.0) < 0.05 and abs(q[:, 0].max() - 152.0) < 0.05


def test_sim_v_chamfer_slope():
    t = Tool(kind="v_bit", diameter=10, angle=90, rel_offset=-3.0, step_z=10.0)
    p = default_path(_sq(), t, 10.0, op="cut", side="out", depth=3.0, single_pass=True)
    sim = simulate(200, 200, 10.0, [p], max_px=200)
    row = sim.h[100]                                                  # y=100, x от 0..200 (s=1)
    assert abs(row[60] - 10.0) < 1e-3                                 # внутри детали материал не тронут
    assert abs(row[47] - 7.5) < 0.05                                  # ρ=0,5 → 7 + 0,5
    assert abs(row[49] - 8.5) < 0.05                                  # ρ=1,5 → 7 + 1,5 (наклон 45° для V 90°)
    assert abs(row[50] - 9.5) < 0.05                                  # ρ=2,5


def test_solid_has_sloped_levels():
    t = Tool(kind="v_bit", diameter=10, angle=90, rel_offset=-3.0, step_z=10.0)
    p = default_path(_sq(), t, 10.0, op="cut", side="out", depth=3.0, single_pass=True)
    sol = build_solid(200, 200, 10.0, [p])
    assert sol.relief is not None and sol.relief.H.min() < 10.0 - 0.5


def test_tool_roundtrip_and_not_suggested():
    from catnesting.cam.tools import Tool as T, suggest_tools
    t = T(kind="roundover", diameter=16, arc_r=6, inner_d=4, rel_offset=-7.8, rel_inner=True, angle=60)
    t2 = T.from_dict(__import__("dataclasses").asdict(t))
    assert (t2.kind, t2.arc_r, t2.inner_d, t2.rel_offset, t2.rel_inner, t2.angle) == ("roundover", 6, 4, -7.8, True, 60)
    old = T.from_dict({"name": "старая", "kind": "straight", "diameter": 6.0})        # старые фрезы без новых полей читаются
    assert old.axis_r == 3.0
    assert t not in suggest_tools([t, old], 0, 16)


def test_hole_inside_pocket_wall_stops_at_pocket_floor():
    """Сквозное отверстие внутри выборки: его стенка идёт от стола до дна выборки, а не до верха плиты."""
    from catnesting.cam import solid as sm
    pocket = np.array([[20, 20], [20, 80], [80, 80], [80, 20]], float)
    hole = np.array([[45, 45], [45, 55], [55, 55], [55, 45]], float)
    w = sm.level_walls([(0.0, [hole]), (8.0, [pocket])], 16.0)
    assert np.allclose(w[0][3], 8.0)            # отверстие: до дна выборки
    assert np.allclose(w[1][3], 16.0)           # выборка: до верха
