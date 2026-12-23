import numpy as np
from catnesting.core.layers import parse_layer
from catnesting.sketch.facade import FacadeRecipe, build, default_presets, edge_depth, load_presets, save_presets
from catnesting.cam.tools import Tool


def _area(e):
    o = e.outline(0.05)
    return 0.5 * abs(float(np.sum(o[:, 0] * np.roll(o[:, 1], -1) - np.roll(o[:, 0], -1) * o[:, 1])))


def test_panel_layers_and_geometry():
    es = build(FacadeRecipe(), 400, 700, 18)
    assert es[0].layer == "FK_18" and abs(_area(es[0]) - 280000) < 1
    kinds = [(parse_layer(e.layer).kind, parse_layer(e.layer).sub) for e in es[1:]]
    assert ("pocket", "chamfer") in kinds and ("pocket", "") in kinds
    win = es[-1].bbox()
    assert win == (70.0, 70.0, 330.0, 630.0)


def test_rounded_and_arch_areas():
    r = build(FacadeRecipe(corner_r=20), 400, 700)[0]
    assert abs(_area(r) - (280000 - 4 * 400 * (1 - np.pi / 4))) < 5
    a = build(FacadeRecipe(rise=60), 400, 700)[0]
    assert 271000 < _area(a) < 273500
    assert a.bbox()[3] == 700.0


def test_glass_has_back_rebate_and_through_cut():
    es = build(FacadeRecipe(kind="glass", frame=60, edge="none"), 500, 800)
    layers = [e.layer for e in es]
    assert "CUT_INNER" in layers
    back = [parse_layer(l) for l in layers if l.startswith("B_")]
    assert back and back[0].back and back[0].depth == 8
    reb = next(e for e in es if e.layer.startswith("B_"))
    assert reb.bbox()[0] < 60                       # четверть шире окна


def test_louvers_count_and_inside_window():
    rc = FacadeRecipe(kind="louvers", frame=50, edge="none", pitch=24, slat=8, margin=15)
    es = build(rc, 400, 700)
    slots = [e for e in es if e.layer == "CUT_INNER"]
    assert len(slots) >= 20
    for e in slots:
        b = e.bbox()
        assert b[0] >= 50 and b[2] <= 350 and b[1] >= 50 and b[3] <= 650
    st = build(FacadeRecipe(kind="strips", frame=40, edge="none", strip_tool="Ф6", strip_depth=3), 400, 700)
    assert all(parse_layer(e.layer).tool == "Ф6" for e in st[1:])


def test_edge_depth_and_presets(tmp_path):
    v = Tool(name="V90", kind="v_bit", diameter=12, angle=90)
    assert abs(edge_depth(v, "chamfer", 3) - 3) < 1e-9
    v60 = Tool(name="V60", kind="v_bit", diameter=12, angle=60)
    assert abs(edge_depth(v60, "chamfer", 3) - 3 / np.tan(np.radians(30))) < 1e-6
    p = str(tmp_path / "f.json")
    save_presets(default_presets(), p)
    assert [r.name for r in load_presets(p)] == [r.name for r in default_presets()]
