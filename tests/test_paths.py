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
