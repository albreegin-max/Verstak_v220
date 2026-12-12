import glob
import math
import os
import unittest

import numpy as np

from catnesting.cam.post import Post
from catnesting.cam.toolpath import CamSettings, offset_loop, passes, sheet_program, sheet_toolpaths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = sorted(glob.glob(os.path.join(ROOT, "catnesting", "cam", "posts", "*.con")))


def _sheet():
    from test_export import TestAutoAndReport
    from catnesting.core.project import SheetSettings
    from catnesting.nesting.engine import nest
    gs = TestAutoAndReport()._groups()
    for g in gs:
        g.qty = 2
    return nest(gs, SheetSettings(width=1000, height=700, variants=1, workers=1))[0].sheets[0]


class TestCam(unittest.TestCase):
    def test_offset_rect(self):
        sq = np.array([[0, 0], [100, 0], [100, 50], [0, 50]], float)
        o = offset_loop(sq, 3.0)
        self.assertAlmostEqual(o[:, 0].min(), -3, 3)
        self.assertAlmostEqual(o[:, 1].max(), 53, 3)
        i = offset_loop(sq, -3.0)
        self.assertAlmostEqual(i[:, 0].min(), 3, 3)
        self.assertAlmostEqual(i[:, 1].max(), 47, 3)
        self.assertIsNone(offset_loop(sq[:, :] * 0.05, -3.0))     # отверстие меньше фрезы

    def test_passes(self):
        self.assertEqual(passes(16.0, 8), [-8.0, -16.0])
        self.assertEqual(passes(16.2, 10, 1.0), [-7.6, -15.2, -16.2])

    def test_posts_found_and_parse(self):
        self.assertGreaterEqual(len(POSTS), 4)
        for f in POSTS:
            p = Post.from_file(f)
            self.assertTrue(p.lists["START"] and p.lists["END"], f)
            self.assertIn("RAPID_RATE_MOVE" if "RAPID_RATE_MOVE" in p.single else "FIRST_RAPID_RATE_MOVE", p.single)

    def test_programs(self):
        sh = _sheet()
        for f in POSTS:
            p = Post.from_file(f)
            text, warn = sheet_program(sh, p, CamSettings(tool_diameter=6, thickness=16), "Тумба 1")
            self.assertIn("M30", text)
            self.assertIn("G1", text)
            self.assertGreater(text.count("\r\n"), 50)
            self.assertTrue(text.isascii())
            self.assertIn("Z-16.2", text)
            self.assertIn("Z-15.2", text)
            if p.has_arcs:
                self.assertTrue("G2" in text or "G3" in text, f)   # дуги вместо мелких отрезков
                self.assertLess(text.count("\r\n"), 2500)

    def test_arcs_off_and_order(self):
        sh = _sheet()
        p = Post.from_file(POSTS[0])
        p = Post.from_file([f for f in POSTS if "Syntec" in f][0])
        t1, _ = sheet_program(sh, p, CamSettings(arcs=False, ramp=False, order="nearest"), "x")
        t2, _ = sheet_program(sh, p, CamSettings(), "x")
        self.assertGreater(t1.count("\r\n"), t2.count("\r\n"))


class TestArcs(unittest.TestCase):
    def test_arc_moves_consistent(self):
        from catnesting.cam.toolpath import contour_moves
        sh = _sheet()
        cs = CamSettings()
        loops, _ = sheet_toolpaths(sh, cs)
        mv = contour_moves(loops, cs)
        cur = None
        arcs = 0
        for m in mv:
            if m.kind in ("cw", "ccw"):
                arcs += 1
                ctr = (cur[0] + m.i, cur[1] + m.j)
                r1 = math.hypot(m.i, m.j)
                r2 = math.hypot(m.x - ctr[0], m.y - ctr[1])
                self.assertAlmostEqual(r1, r2, 3)
                self.assertAlmostEqual(r1, abs(m.r), 3)
            if m.x is not None and m.y is not None:
                cur = (m.x, m.y)
        self.assertGreater(arcs, 5)
