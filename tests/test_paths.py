import glob
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from catnesting.cam.machine import Machine  # noqa: E402
from catnesting.cam.paths import detach_part, CamPath, Loop, default_path, extract_loops, nearest_vertex, paths_program, sheet_signature  # noqa: E402
from catnesting.cam.post import Post  # noqa: E402
from catnesting.cam.tools import Tool  # noqa: E402
from catnesting.core.project import Project, SheetSettings  # noqa: E402
from catnesting.importer import read_drawing  # noqa: E402
from catnesting.nesting.engine import nest  # noqa: E402
from test_export import ROOT  # noqa: E402


def _sheet():
    pr = Project()
    for f in sorted(os.listdir(os.path.join(ROOT, "samples"))):
        if f.lower().endswith(".dxf"):
            pr.add_raw(read_drawing(os.path.join(ROOT, "samples", f)))
            break
    gs = [g for _, g in pr.entries()]
    for g in gs:
        g.qty = 2
    s = SheetSettings(width=2000, height=1200, margin=10, gap=6, variants=1, bbox_check=False)
    return nest(gs, s)[0].sheets[0]


def test_loops_and_path():
    sh = _sheet()
    loops = extract_loops(sh, 0)
    assert any(l.kind == "outer" for l in loops)
    outer = [l for l in loops if l.kind == "outer"][0]
    t = Tool(diameter=8)
    p = default_path(outer, t, 16.0)
    c = p.contour()
    assert c is not None and abs(p.depth - 16.2) < 1e-9
    # снаружи контура ось фрезы дальше от центра, чем сам контур
    assert np.ptp(c[:, 0]) > np.ptp(outer.pts[:, 0])
    assert sheet_signature(sh)


def test_hole_smaller_than_tool_skipped():
    sq = np.array([[0, 0], [5, 0], [5, 5], [0, 5]], float)
    hole = Loop(0, 0, "inner", sq)
    p = CamPath(hole, Tool(diameter=8), thickness=16)
    assert p.contour() is None


def test_start_point_rotates_contour():
    sq = np.array([[0, 0], [100, 0], [100, 100], [0, 100]], float)
    lp = Loop(0, 0, "outer", sq)
    p = CamPath(lp, Tool(diameter=4), thickness=16, start=2)
    c = p.contour()
    assert np.hypot(*(c[0] - np.array([104, 104]))) < 6        # начало у вершины №2 со смещением
    assert nearest_vertex(lp, 99, 1) == 1


def test_program_and_machine():
    posts = glob.glob(os.path.join(ROOT, "catnesting", "cam", "posts", "*.con"))
    post = Post.from_file(sorted(posts)[0]) if hasattr(Post, "from_file") else Post.load(sorted(posts)[0])
    sh = _sheet()
    loops = extract_loops(sh, 0)
    t1, t2 = Tool("A", diameter=8, number=1), Tool("B", diameter=6, number=2)
    ps = [default_path(l, t1 if l.kind == "inner" else t2, 16.0) for l in loops][:6]
    text, w = paths_program(ps, post, "t", 2000, 1200, Machine(origin="tr"))
    assert "G1" in text or "G01" in text
    assert text.count("M6") + text.count("M06") + text.count("T2") >= 1


def test_ops_drill_pocket_start():
    from catnesting.cam.paths import _insert_start
    circle = np.array([[50 + 10 * np.cos(a), 50 + 10 * np.sin(a)] for a in np.linspace(0, 2 * np.pi, 49)[:-1]])
    hole = Loop(0, 0, "drill", circle, "d", "Z_20_8", 8.0, 20.0)
    t8 = Tool(diameter=8, step_over=6)
    p = default_path(hole, t8, 16.0)
    assert p.op == "drill" and p.depth == 8.0 and not p.center_drill and p.contour() is not None
    t20 = Tool(diameter=20)
    c = default_path(hole, t20, 16.0)
    assert c.center_drill and c.contours() == [] and c.contour() is not None
    sq = Loop(1, 0, "pocket", np.array([[0, 0], [100, 0], [100, 60], [0, 60]], float), "p", "NZ_5", 5.0)
    pk = default_path(sq, t8, 16.0)
    cs = pk.contours()
    assert pk.op == "pocket" and len(cs) >= 3 and abs(cs[0][:, 0].max() - 96) < 1e-6
    ring = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], float)
    q = _insert_start(ring, (5, -0.5))
    assert len(q) == 5 and abs(q[0][0] - 5) < 1e-9 and abs(q[0][1]) < 1e-9
    post = Post.from_file(sorted(glob.glob(os.path.join(ROOT, "catnesting", "cam", "posts", "*.con")))[0])
    text, w = paths_program([p, c, pk], post, "t", 2000, 1000, Machine())
    assert "G" in text and not [x for x in w if "пропущена" in x]


def test_blind_drills_are_extracted():
    from catnesting.core.layers import parse_layer  # noqa: F401
    f = [x for x in glob.glob("/mnt/user-data/attachments/*/*1_1.DXF")] or [x for x in glob.glob(os.path.join(ROOT, "samples", "*.dxf"))]
    pr = Project()
    pr.add_raw(read_drawing(f[0]))
    gs = [g for _, g in pr.entries()]
    sh = nest(gs, SheetSettings(width=2000, height=1200, margin=10, gap=6, variants=1, bbox_check=False))[0].sheets[0]
    n_drills = sum(len(getattr(p.part, "drills", [])) for p in sh.placed)
    loops = extract_loops(sh, 0)
    assert len([l for l in loops if l.kind in ("drill", "pocket")]) + loops.skipped_open == n_drills


def test_loops_know_their_part():
    f = [x for x in glob.glob("/mnt/user-data/attachments/*/*1_1.DXF")] or [x for x in glob.glob(os.path.join(ROOT, "samples", "*.dxf"))]
    pr = Project()
    pr.add_raw(read_drawing(f[0]))
    gs = [g for _, g in pr.entries()]
    sh = nest(gs, SheetSettings(width=2000, height=1200, margin=10, gap=6, variants=1, bbox_check=False))[0].sheets[0]
    loops = extract_loops(sh, 0)
    assert all(l.part >= 0 for l in loops)
    assert {l.part for l in loops} == set(range(len(sh.placed)))
    # у каждой детали ровно один внешний контур
    for k in range(len(sh.placed)):
        assert sum(1 for l in loops if l.part == k and l.kind == "outer") == 1


def _sq(i, x, y, s, part, kind="outer"):
    import numpy as np
    from catnesting.cam.paths import Loop
    return Loop(i, 0, kind, np.array([[x, y], [x + s, y], [x + s, y + s], [x, y + s]], float), part=part)


def test_order_modes():
    import numpy as np
    from catnesting.cam.paths import order_loops
    L = [_sq(p * 10 + 0, (p % 3) * 100, (p // 3) * 100, 50 + p, p) for p in range(9)]
    import random
    random.Random(1).shuffle(L)
    bt = order_loops(L, "bt")
    assert [l.part // 3 for l in bt] == sorted(l.part // 3 for l in bt)           # ряды снизу вверх
    tb = order_loops(L, "tb")
    assert [l.part // 3 for l in tb] == sorted((l.part // 3 for l in tb), reverse=True)
    lr = order_loops(L, "lr")
    assert [l.part % 3 for l in lr] == sorted(l.part % 3 for l in lr)
    rl = order_loops(L, "rl")
    assert [l.part % 3 for l in rl] == sorted((l.part % 3 for l in rl), reverse=True)
    sm = order_loops(L, "small")
    assert [l.part for l in sm] == sorted(l.part for l in sm)                     # габарит растёт вместе с номером
    lg = order_loops(L, "large")
    assert [l.part for l in lg] == sorted((l.part for l in lg), reverse=True)

    def run(order):
        c = np.array([l.pts.mean(axis=0) for l in order])
        return float(np.hypot(*(c[1:] - c[:-1]).T).sum())
    assert run(order_loops(L, "opt", (0, 0))) <= run(L) + 1e-6
    assert len(order_loops(L, "opt")) == 9


def test_order_holes_before_outline():
    from catnesting.cam.paths import order_loops
    L = [_sq(0, 0, 0, 100, 0, "outer"), _sq(1, 10, 10, 5, 0, "inner"), _sq(2, 30, 30, 5, 0, "drill"),
         _sq(3, 200, 0, 100, 1, "outer"), _sq(4, 210, 10, 5, 1, "inner")]
    for mode in ("bt", "opt", "small", "lr"):
        o = order_loops(L, mode)
        for part in (0, 1):
            idx = [k for k, l in enumerate(o) if l.part == part]
            assert o[idx[-1]].kind == "outer"                                       # контур — последним внутри детали


def test_disabled_paths_are_skipped():
    posts = glob.glob(os.path.join(ROOT, "catnesting", "cam", "posts", "*.con"))
    post = Post.from_file(sorted(posts)[0])
    loops = extract_loops(_sheet(), 0)
    t = Tool("A", diameter=6, number=1)
    ps = [default_path(l, t, 16.0) for l in loops][:4]
    full, _ = paths_program(ps, post, "t", 2000, 1200, Machine())
    for p in ps[1:]:
        p.enabled = False
    part, _ = paths_program(ps, post, "t", 2000, 1200, Machine())
    assert 0 < len(part) < len(full)
    ps[0].enabled = False
    none, w = paths_program(ps, post, "t", 2000, 1200, Machine())
    assert none == ""


def test_detach_part():
    import numpy as np
    loops = extract_loops(_sheet(), 0)
    t = Tool("A", diameter=6, number=1)
    ps = [default_path(l, t, 16.0) for l in loops]
    part = loops[0].part
    ps[0].start_xy = tuple(loops[0].pts[0])
    nl, npaths, w, h, name = detach_part(loops, ps, part, 1000, 10.0)
    xs = np.concatenate([l.pts[:, 0] for l in nl])
    ys = np.concatenate([l.pts[:, 1] for l in nl])
    assert abs(xs.min() - 10) < 1e-6 and abs(ys.min() - 10) < 1e-6
    assert abs(w - (xs.max() + 10)) < 1e-6 and abs(h - (ys.max() + 10)) < 1e-6
    assert all(l.sheet == 1000 and l.part == 0 for l in nl)
    assert len(npaths) == len([p for p in ps if p.loop.part == part])
    assert all(p.contour() is not None for p in npaths)
    sp = [p for p in npaths if p.start_xy is not None][0]
    assert abs(sp.start_xy[0] - nl[[l.id for l in nl].index(sp.loop.id)].pts[0][0]) < 1e-6
    post = Post.from_file(sorted(glob.glob(os.path.join(ROOT, "catnesting", "cam", "posts", "*.con")))[0])
    text, _ = paths_program(npaths, post, "t", w, h, Machine())
    assert "G1" in text or "G01" in text


def test_simulation_heightmap():
    import numpy as np
    from catnesting.cam import sim
    from catnesting.cam.paths import Loop
    sq = np.array([[100, 100], [200, 100], [200, 200], [100, 200]], float)
    t = Tool("A", diameter=6, number=1)
    through = default_path(Loop(0, 0, "outer", sq), t, 16.0)
    pocket = default_path(Loop(1, 0, "pocket", np.array([[300, 100], [400, 100], [400, 200], [300, 200]], float)), t, 16.0,
                          op="pocket", depth=5.0)
    r = sim.simulate(500, 300, 16.0, [through, pocket], max_px=500)
    h, s = r.h, r.s

    def at(x, y):
        return float(h[int(y * s), int(x * s)])
    assert at(50, 50) == 16.0                                   # нетронутая плита
    assert at(97, 150) < 0.5 and at(203, 150) < 0.5            # рез снаружи контура: ось на 3 мм от линии
    assert at(150, 150) == 16.0                                 # середина детали цела
    assert abs(at(350, 150) - 11.0) < 0.6                       # выборка глубиной 5 мм: остаётся 11
    assert abs(at(305, 105) - 11.0) < 0.6
    lv = sim.slice_levels(r, 3.0)
    assert lv[0] == 0.0 and lv[-1] == 16.0 and any(abs(v - 11.0) < 0.3 for v in lv)


def test_segment_midpoint_snaps_to_straight_run():
    from catnesting.cam.paths import segment_midpoint
    sq = np.array([[0, 0], [50, 0], [100, 0], [100, 60], [0, 60]], float)       # нижняя сторона из двух коллинеарных рёбер
    mx, my, d = segment_midpoint(sq, 20, 3)
    assert abs(mx - 50) < 1e-6 and abs(my) < 1e-6 and abs(d - 3) < 1e-6
    mx, my, _ = segment_midpoint(sq, 98, 30)
    assert abs(mx - 100) < 1e-6 and abs(my - 30) < 1e-6


def test_nearest_snap_corners_quarters_and_circle():
    from catnesting.cam.paths import nearest_snap
    rect = np.array([[0, 0], [100, 0], [100, 60], [0, 60]], float)
    assert np.allclose(nearest_snap(rect, 22, 4)[:2], (25, 0))          # четверть нижней стороны
    assert np.allclose(nearest_snap(rect, 3, 58)[:2], (0, 60))          # угол
    a = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    circ = np.column_stack([50 + 30 * np.cos(a), 40 + 30 * np.sin(a)])
    px, py, _ = nearest_snap(circ, 79, 45)
    assert abs(px - 80) < 0.1 and abs(py - 40) < 0.1                     # крайняя правая точка окружности
