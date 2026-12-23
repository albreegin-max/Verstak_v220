import numpy as np
from catnesting.cam.cutorder import entry_point, largest_empty_point, plan_for_loops, plan_outer
from catnesting.cam.paths import Loop
from catnesting.cam.autoplan import AutoRules, plan, build_paths
from catnesting.cam.tools import Tool


def R(x, y, w, h):
    return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], float)


def test_anchor_order_and_entries():
    o = {"A": R(0, 0, 800, 600), "B": R(900, 0, 200, 200), "C": R(1150, 0, 200, 200), "D": R(900, 300, 200, 200)}
    order, ent, mode = plan_outer(o, (1500, 1000))
    assert mode == "anchor" and order[-1] == "A"                    # самая большая — последней
    assert order.index("C") < order.index("B")                      # дальняя от якоря раньше ближней
    assert np.allclose(ent["B"], (900, 100)) and np.allclose(ent["D"], (900, 400))      # середина стороны, обращённой к якорю


def test_similar_parts_cut_toward_empty_area():
    o = {i: R(50 + i * 220, 50, 200, 200) for i in range(4)}          # ряд слева, справа и сверху пусто
    order, ent, mode = plan_outer(o, (1500, 1000))
    assert mode == "empty" and len(order) == 4
    t, _ = largest_empty_point(list(o.values()), (1500, 1000))
    d = [np.hypot(*(R_c - t)) for R_c in (o[k].mean(axis=0) for k in order)]
    assert d == sorted(d, reverse=True)                              # дальние от пустой области — первыми


def test_entry_point_curved_and_rect():
    sq = R(0, 0, 100, 60)
    assert np.allclose(entry_point(sq, (500, 30)), (100, 30))
    t = np.linspace(0, 2 * np.pi, 120, endpoint=False)
    circ = np.stack([50 + 40 * np.cos(t), 50 + 40 * np.sin(t)], 1)
    p = entry_point(circ, (0, 50 + 1000))
    assert abs(p[0] - 50) < 3 and p[1] > 85


def test_autoplan_uses_anchor_order():
    t = Tool(name="F8", diameter=8, number=1)
    big = Loop(0, 0, "outer", R(0, 0, 800, 600), "A", "CUT_OUTER", part=0)
    s1 = Loop(1, 0, "outer", R(900, 0, 200, 200), "B", "CUT_OUTER", part=1)
    s2 = Loop(2, 0, "outer", R(1300, 0, 200, 200), "C", "CUT_OUTER", part=2)
    steps, _ = plan([big, s1, s2], AutoRules(), [t], 16, sheet=(1600, 1000))
    assert [s.loop.id for s in steps] == [2, 1, 0]
    paths = build_paths(steps, AutoRules(), 16)
    assert paths[1].start_xy == (900.0, 100.0)
    steps2, _ = plan([big, s1, s2], AutoRules(outer_order="small"), [t], 16, sheet=(1600, 1000))
    assert steps2[-1].loop.id == 0 and steps2[0].start_xy is None


def test_gravity_two_large_with_small():
    o = {"L1": R(0, 0, 600, 500), "L2": R(2000, 0, 700, 500), "big": R(1000, 0, 800, 600),
         "s1": R(620, 50, 100, 100), "s2": R(640, 300, 100, 100),          # рядом с L1
         "s3": R(1880, 50, 100, 100)}                                        # рядом с L2
    order, ent, mode = plan_outer(o, (3000, 1000))
    assert mode == "anchor" and order == ["s2", "s1", "L1", "s3", "L2", "big"]   # группы: мелкие (дальние первыми) → своя крупная; самая большая — последней
    assert np.allclose(ent["s1"], (620, 100))                                # врезание со стороны своей крупной (L1 слева)
    assert np.allclose(ent["s3"], (1980, 100))                               # L2 справа
    assert ent["L1"][0] == 600                                               # крупные тянутся к самой большой
