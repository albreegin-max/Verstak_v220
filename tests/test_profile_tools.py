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
    t = Tool(kind="v_bit", diameter=10, angle=90, rel_offset=-1.0)        # V: край реза на поверхности = глубина (3) − 1 → ось на 2 мм от кромки
    p = default_path(_sq(), t, 10.0, op="cut", side="out", depth=3.0)
    q = p.contours()[0]
    assert abs(q[:, 0].min() - 48.0) < 0.05 and abs(q[:, 0].max() - 152.0) < 0.05


def test_sim_v_chamfer_slope():
    t = Tool(kind="v_bit", diameter=10, angle=90, rel_offset=-1.0, step_z=10.0)
    p = default_path(_sq(), t, 10.0, op="cut", side="out", depth=3.0, single_pass=True)
    sim = simulate(200, 200, 10.0, [p], max_px=200)
    row = sim.h[100]                                                  # y=100, x от 0..200 (s=1)
    assert abs(row[60] - 10.0) < 1e-3                                 # внутри детали материал не тронут
    assert abs(row[47] - 7.5) < 0.05                                  # ρ=0,5 → 7 + 0,5
    assert abs(row[49] - 8.5) < 0.05                                  # ρ=1,5 → 7 + 1,5 (наклон 45° для V 90°)
    assert abs(row[50] - 9.5) < 0.05                                  # ρ=2,5


def test_solid_has_sloped_levels():
    t = Tool(kind="v_bit", diameter=10, angle=90, rel_offset=-1.0, step_z=10.0)
    p = default_path(_sq(), t, 10.0, op="cut", side="out", depth=3.0, single_pass=True)
    sol = build_solid(200, 200, 10.0, [p])
    assert sol.relief is not None and sol.relief.zmin < 10.0 - 0.5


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


def test_v_bit_offset_from_surface_edge_independent_of_depth():
    """Припуск 60 мм от вектора до КРАЯ реза: чем глубже V-фреза, тем дальше от вектора её ось."""
    for depth, want in ((2.0, 62.0), (5.0, 65.0), (8.0, 68.0)):
        t = Tool(kind="v_bit", diameter=32, angle=90)
        p = default_path(_sq(), t, 16.0, op="cut", side="out", depth=depth, allowance=60.0)
        q = p.contours()[0]
        assert abs((50.0 - q[:, 0].min()) - want) < 0.05, (depth, q[:, 0].min())
    t = Tool(kind="ball", diameter=10)                     # остальные фасонные — от края фрезы, глубина не влияет
    assert t.axis_r_at(1.0) == t.axis_r_at(4.0) == 5.0


def test_custom_v_profile_surface_mode():
    prof = [[0.0, 0.0], [16.0, 16.0]]                      # V90 из DXF, D32
    t = Tool(kind="custom", diameter=32, profile=prof, edge_ref="surface")
    assert abs(t.axis_r_at(9.0) - 9.0) < 0.05
    assert Tool(kind="custom", diameter=32, profile=prof).axis_r_at(9.0) == 16.0      # по умолчанию — от макс. диаметра
    p = default_path(_sq(), t, 16.0, op="cut", side="out", depth=9.0, allowance=60.0)
    assert abs((50.0 - p.contours()[0][:, 0].min()) - 69.0) < 0.1


def test_v_tip_width_and_height():
    import dataclasses
    t = Tool(kind="v_bit", diameter=32, angle=90, tip_w=2.0, cut_length=10.0)
    assert abs(t.cut_len_calc - 10.0) < 1e-9 and abs(t.v_rho_max() - 11.0) < 1e-9
    assert abs(t.axis_r_at(5.0) - 6.0) < 1e-9                         # 1 (полуширина кончика) + 5·tg45
    assert Tool.from_dict(dataclasses.asdict(t)).tip_w == 2.0
    h = t.profile_h([0.5, 1.0, 3.0, 20.0])
    assert h[0] == 0 and h[1] == 0 and abs(h[2] - 2.0) < 1e-9 and h[3] == float("inf")


def _rect_loop(w=10.0, h=5.0):
    return Loop(0, 0, "outer", np.array([[20, 20], [20 + w, 20], [20 + w, 20 + h], [20, 20 + h]], float), "г", part=0)


def test_engrave_depth_limited_by_width_and_sharp_corners():
    """5×10 мм, V90, заданная глубина 9: фрезе по геометрии доступно только 2,5 мм."""
    t = Tool(kind="v_bit", diameter=28, angle=90, step_z=14.0, step_over=1.0)
    p = default_path(_rect_loop(), t, 18.0, op="engrave", depth=9.0)
    z = p.ring_depths()
    assert z and abs(max(z) - 2.5) < 0.02 and len(z) == len(p.contours())
    assert all(abs(zz - round(zz)) < 0.01 or zz > 2.4 for zz in z)               # кольца 1, 2 и схлопнутое ≈2,5
    q0 = p.contours()[0]                                                          # первое кольцо — прямоугольник с острыми углами (4 вершины)
    assert len(q0) == 4


def test_engrave_wide_area_caps_at_depth_and_clears():
    t = Tool(kind="v_bit", diameter=28, angle=90, step_z=14.0, step_over=1.0)
    p = default_path(_rect_loop(40, 30), t, 18.0, op="engrave", depth=5.0)
    z = p.ring_depths()
    assert max(z) == 5.0 and sum(1 for v in z if v == 5.0) > 3                 # дальше предела — проходы-параллели на 5 мм


def test_engrave_program_sim_and_relief():
    from catnesting.cam.paths import paths_program
    from catnesting.cam.post import Post
    from catnesting.cam.relief import profile_passes
    t = Tool(kind="v_bit", diameter=28, angle=90, step_z=14.0)
    p = default_path(_rect_loop(), t, 18.0, op="engrave", depth=9.0)
    sim = simulate(80, 60, 18.0, [p], max_px=160)
    assert sim.h.min() < 18.0 - 2.0                                             # реально прорезало на ~2,5 мм
    assert len(profile_passes([p], 18.0)) == len(p.ring_depths())
    sol = build_solid(80, 60, 18.0, [p])
    assert sol.relief is not None and sol.relief.zmin < 18.0 - 2.0


def test_pocket_with_narrow_slot_still_clears_center():
    """Узкий паз в контуре схлопывал всё смещение — выборка делала 3–4 кольца у края. Теперь добирается до центра."""
    from catnesting.cam.paths import CamPath
    P = np.array([[0, 0], [190, 0], [190, -60], [200, -60], [200, 0], [400, 0], [400, 400], [0, 400]], float)
    t = Tool(kind="end", diameter=8, step_over=6.0)
    p = default_path(Loop(0, 0, "outer", P, "д", part=0), t, 18.0, op="pocket", depth=6.0)
    cl = p.contours()
    assert len(cl) > 25
    cen = np.array([200.0, 200.0])
    assert min(float(np.hypot(*(q - cen).T).min()) for q in cl) < 15.0                # дошли до середины
    from catnesting.cam.sim import simulate
    sim = simulate(400, 400, 18.0, [p], max_px=200)
    assert sim.h[100, 100] < 17.0                                                      # в центре материал снят


def test_raster_level_rings_branches():
    from catnesting.cam.rasterofs import level_rings
    U = np.array([[0, 0], [60, 0], [60, 40], [40, 40], [40, 10], [20, 10], [20, 40], [0, 40]], float)    # «П» вверх дном: две ветки-ножки
    r = level_rings(U, [1.0, 6.0, 8.0])
    assert len(r) >= 5 and any(l for _q, _k, l in r)                                  # на глубоких уровнях две ветки и есть переход между ними
