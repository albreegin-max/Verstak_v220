import glob
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from catnesting.cam.machine import Machine  # noqa: E402
from catnesting.cam.paths import CamPath, Loop, default_path, extract_loops, nearest_vertex, paths_program, sheet_signature  # noqa: E402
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
