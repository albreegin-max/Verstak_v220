import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from catnesting.core.snaps import SheetGeometry, clip_line, nearest_chord, nearest_snap  # noqa: E402
from catnesting.nesting.engine import nest  # noqa: E402
from catnesting.core.project import SheetSettings  # noqa: E402
from dxfgen import Dxf  # noqa: E402
from test_nesting import groups_from, rect  # noqa: E402


class TestSnaps(unittest.TestCase):
    def setUp(self):
        d = Dxf()
        rect(d, 0, 0, 300, 200)
        d.circle((150, 100), 30)
        gs = groups_from(d, [1])
        s = SheetSettings(width=1000, height=800, count=1, margin=10, gap=5, variants=1, workers=1)
        self.res = nest(gs, s)[0]
        self.sheet = self.res.sheets[0]
        self.geo = SheetGeometry(self.sheet)

    def test_corner_and_angle(self):
        p = self.sheet.placed[0]
        b = p.bbox
        near_corner = (b[0] + 1.0, b[1] + 1.5)
        pt, kind = nearest_snap(self.geo, near_corner, 5.0)
        self.assertEqual(kind, "угол")
        self.assertAlmostEqual(pt[0], b[0], places=3)
        # линия: угол кратен 90
        ch = nearest_chord(self.geo, (b[0] + 100, b[1] + 0.5), 3.0)
        self.assertIsNotNone(ch)
        self.assertTrue(min(ch[2] % 90, 90 - ch[2] % 90) < 1e-6)

    def test_guide_intersection_and_mid(self):
        g = [["v", 100.0], ["l", 0.0, 0.0, 45.0]]
        pt, kind = nearest_snap(self.geo, (101, 99), 6.0, g)
        self.assertEqual(kind, "пересечение вспомогательных линий")
        self.assertTrue(np.allclose(pt, (100, 100)))
        b = self.sheet.placed[0].bbox
        pt, kind = nearest_snap(self.geo, ((b[0] + b[2]) / 2 + 1, b[1] + 1), 6.0)
        self.assertIn(kind, ("центр линии", "угол", "узел"))

    def test_clip(self):
        a, b = clip_line(np.array([5.0, 5.0]), np.array([1.0, 1.0]) / 2 ** .5, (0, 0, 10, 10))
        self.assertTrue(np.allclose(a, (0, 0)) and np.allclose(b, (10, 10)))


if __name__ == "__main__":
    unittest.main()
