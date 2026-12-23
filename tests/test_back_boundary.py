import numpy as np
from catnesting.core.layers import parse_layer
from catnesting.sketch.model import Sketch
from catnesting.sketch.boolean import snap_to, drop_slivers


def test_back_layer():
    a = parse_layer("B_NZ_4")
    assert a.kind == "pocket" and a.depth == 4 and a.back
    assert not parse_layer("NZ_4").back
    assert parse_layer("B_Z_8_12").kind == "drill"
    assert parse_layer("B_OTHER").kind == "other" and not parse_layer("B_OTHER").back


def test_autoplan_skips_back():
    from catnesting.cam.paths import Loop
    from catnesting.cam.autoplan import AutoRules, plan
    pts = np.array([[0, 0], [30, 0], [30, 20], [0, 20]], float)
    l = Loop(0, 0, "pocket", pts, "d", "B_NZ_4", 4, 0, 0, back=True)
    steps, skipped = plan([l], AutoRules(), [], 16)
    assert not steps and skipped and "обратн" in skipped[0][1]


def test_snap_no_sliver():
    A = [np.array([[0, 0], [100, 0], [100, 100], [0, 100]], float)]
    B = [np.array([[0.1, 0.05], [99.9, 0.05], [99.9, 99.95], [0.1, 99.95]], float)]
    S = snap_to(B, A)[0]
    assert np.allclose(S, A[0])
    thin = np.array([[0, 0], [100, 0], [100, 0.1], [0, 0.1]], float)
    assert drop_slivers([thin]) == []


def test_boundary_at():
    from catnesting.sketch.model import rect_entity
    sk = Sketch()
    for x in (0, 10):
        e = rect_entity(x, 0, x + 20, 20)
        e.id = sk._next
        sk._next += 1
        sk.entities.append(e)
    n, msg, ids = sk.boundary_at(15, 10)
    assert n == 1
    b = sk.get(next(iter(ids))).bbox()
    assert abs(b[0] - 10) < 0.05 and abs(b[2] - 20) < 0.05


def test_tool_op_layer_roundtrip():
    from catnesting.sketch.model import tool_layer_name, layer_title
    n = tool_layer_name("chamfer", 3, 0, "V-фреза 90")
    op = parse_layer(n)
    assert op.sub == "chamfer" and op.depth == 3 and op.tool == "V-фреза 90" and op.kind == "pocket"
    assert "фаска" in layer_title(n)
    d = parse_layer(tool_layer_name("drill", 12, 0, "Сверло 5"))
    assert d.kind == "drill" and d.depth == 12


def test_autoplan_named_tool_chamfer():
    from catnesting.cam.paths import Loop
    from catnesting.cam.autoplan import AutoRules, plan, build_paths
    from catnesting.cam.tools import Tool
    v = Tool(name="V90", kind="v_bit", diameter=12, angle=90, number=5)
    st = Tool(name="F8", diameter=8, number=1)
    pts = np.array([[0, 0], [300, 0], [300, 200], [0, 200]], float)
    outer = Loop(0, 0, "outer", pts, "d", "CUT_OUTER", part=0)
    ch = Loop(1, 0, "pocket", pts.copy(), "d", "OP_CHAMFER_3_0_V90", 3.0, 0, 0, sub="chamfer", op_tool="V90")
    steps, skipped = plan([outer, ch], AutoRules(), [v, st], 16)
    assert not skipped
    assert steps[0].loop is ch and steps[0].tool is v and steps[0].side == "on"      # фаска раньше внешнего реза
    paths = build_paths(steps, AutoRules(), 16)
    assert paths[0].depth_value == 3.0 and paths[0].real_side == "on"
    bad = Loop(2, 0, "pocket", pts.copy(), "d", "OP_POCKET_5_0_Нет", 5.0, 0, 0, op_tool="Нет")
    _, sk = plan([bad], AutoRules(), [st], 16)
    assert sk and "не найдена" in sk[0][1]
