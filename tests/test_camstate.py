import json
import numpy as np
from catnesting.cam.camstate import loops_to_list, loops_from_list, paths_to_list, paths_from_list, rebind_paths
from catnesting.cam.paths import Loop, default_path
from catnesting.cam.tools import Tool


def _mk():
    sq = lambda x, y, s: np.array([(x, y), (x + s, y), (x + s, y + s), (x, y + s)], float)
    a = Loop(0, 0, "outer", sq(10, 10, 100), layer="FK_16", part=0)
    b = Loop(1, 0, "inner", sq(30, 30, 20), layer="IK_16", part=0)
    return [a, b]


def test_roundtrip_json():
    loops = _mk()
    t = Tool(name="F6", diameter=6.0, number=3)
    p = default_path(loops[0], t, 16.0)
    p.start_xy = (60.0, 10.0)
    p.allowance = 0.3
    data = json.loads(json.dumps({"l": loops_to_list(loops), "p": paths_to_list([p])}))
    l2 = loops_from_list(data["l"])
    p2 = paths_from_list(data["p"], {l.id: l for l in l2})[0]
    assert p2.tool.diameter == 6.0 and p2.tool.number == 3 and p2.start_xy == (60.0, 10.0) and p2.allowance == 0.3
    assert p2.loop is l2[0] and np.allclose(l2[1].pts, loops[1].pts)


def test_rebind_keeps_unchanged_parts_only():
    old = _mk()
    t = Tool(name="F6", diameter=6.0)
    ps = [default_path(old[0], t, 16.0), default_path(old[1], t, 16.0)]
    new = [Loop(5, 0, "outer", old[0].pts.copy(), layer="FK_16", part=0),            # осталась на месте
           Loop(6, 0, "inner", old[1].pts + 50, layer="IK_16", part=0)]              # уехала
    out, kept, lost = rebind_paths({0: old}, {0: ps}, {0: new})
    assert kept == 1 and lost == 1 and out[0][0].loop is new[0]


def test_reorder_and_sort():
    from catnesting.cam.paths import reorder_paths, sort_paths
    sq = lambda x, s: np.array([(x, 0), (x + s, 0), (x + s, s), (x, s)], float)
    t = Tool(name="F", diameter=6.0)
    big = Loop(0, 0, "outer", sq(0, 100), part=0)
    sm = Loop(1, 0, "outer", sq(200, 20), part=1)
    hole = Loop(2, 0, "inner", sq(10, 10), part=0)
    ps = [default_path(big, t, 16.0), default_path(sm, t, 16.0), default_path(hole, t, 16.0)]
    new, sel = reorder_paths(ps, [2], 0, False)
    assert new[0] is ps[2] and sel == [0] and len(new) == 3
    new, sel = reorder_paths(ps, [0, 1], 2, True)
    assert new == [ps[2], ps[0], ps[1]] and sel == [1, 2]
    assert reorder_paths(ps, [1], 1, True)[0] == ps
    out = sort_paths(ps, "kind")
    assert out[0] is ps[2]
    out = sort_paths(ps, "small")
    assert [p.loop.part for p in out] == [1, 0, 0] and out[1] is ps[2]
