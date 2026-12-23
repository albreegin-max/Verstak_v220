import math
from catnesting.core.layers import parse_layer
from catnesting.sketch.bend import BendRecipe, bend_plan, build_bend


def test_plan_closes_angle():
    rc = BendRecipe(radius=150, angle=90, thickness=16, residual=1.5, tool_d=3)
    p = bend_plan(rc)
    assert p["n"] * p["phi_deg"] >= 90 - 1e-6 and (p["n"] - 1) * p["phi_deg"] < 90
    assert abs(p["hinge_r"] - (150 + 14.5 + 0.75)) < 1e-9
    assert abs(p["bend_len"] - p["hinge_r"] * math.pi / 2) < 1e-9
    assert not p["warn"]


def test_build_geometry_and_layers():
    rc = BendRecipe(tool="Ф3", tool_d=3)
    es, info = build_bend(rc)
    assert es[0].layer == "FK_16" and abs(es[0].bbox()[3] - info["total_len"]) < 1e-6
    g = [e for e in es[1:]]
    assert len(g) == info["n"]
    op = parse_layer(g[0].layer)
    assert op.kind == "pocket" and op.tool == "Ф3" and abs(op.depth - 14.5) < 1e-6
    ys = [(e.bbox()[1] + e.bbox()[3]) / 2 for e in g]
    steps = [b - a for a, b in zip(ys, ys[1:])]
    assert all(abs(s - info["pitch"]) < 1e-6 for s in steps)
    assert ys[0] > rc.flat_a and ys[-1] < es[0].bbox()[3] - rc.flat_b


def test_two_layers_and_warn():
    es, info = build_bend(BendRecipe(two_layers=True))
    assert len(es) == 2 + 2 * info["n"] or len(es) > 10
    a, b = info["layers"]
    assert b["total_len"] > a["total_len"]                         # наружная длиннее
    w = bend_plan(BendRecipe(radius=5, tool_d=12, residual=1.0))["warn"]
    assert w
