import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from catnesting.core.project import SheetSettings  # noqa: E402
from catnesting.nesting.engine import nest, allowed_angles  # noqa: E402
from dxfgen import Dxf  # noqa: E402
from test_nesting import groups_from, rect  # noqa: E402


def S(**kw):
    base = dict(width=1000, height=800, count=1, margin=10, gap=5, variants=1, workers=1, resolution=4)
    base.update(kw)
    return SheetSettings(**base)


class TestFeatures(unittest.TestCase):
    def test_texture_vertical(self):
        d = Dxf()
        rect(d, 0, 0, 300, 100)
        g = groups_from(d, [2])[0]
        g.grain = True
        g.rotation = 2
        self.assertEqual(allowed_angles(g, S(keep_texture=True)), [0.0, 180.0])
        self.assertEqual(allowed_angles(g, S(keep_texture=True, texture_vertical=True)), [90.0, 270.0])

    def test_frozen_and_locked(self):
        d = Dxf()
        rect(d, 0, 0, 300, 100)
        gs = groups_from(d, [4])
        M = np.array([[0, -1, 500.0], [1, 0, 200.0], [0, 0, 1]])   # повёрнута на 90°, в середине листа
        fixed = [dict(gi=0, sheet=0, matrix=M, angle=90.0, flip=False, lock_rot=True, gid=0)]
        locked = [dict(gi=0, angle=0.0, flip=False, gid=7)]
        res = nest(gs, S(free_rotation=True), fixed=fixed, locked=locked)[0]
        pl = res.sheets[0].placed
        self.assertEqual(len(pl), 4)
        fr = [p for p in pl if p.frozen]
        self.assertEqual(len(fr), 1)
        self.assertTrue(np.allclose(fr[0].matrix, M, atol=1e-6))
        lk = [p for p in pl if p.lock_rot and not p.frozen]
        self.assertEqual(len(lk), 1)
        self.assertAlmostEqual(lk[0].angle % 360, 0.0)
        self.assertEqual(lk[0].gid, 7)
        self.assertTrue(res.verify["ok"], res.verify)

    def test_flip_locked(self):
        d = Dxf()
        d.lwpolyline([(0, 0), (200, 0), (200, 50), (50, 50), (50, 150), (0, 150)])
        gs = groups_from(d, [2])
        res = nest(gs, S(), locked=[dict(gi=0, angle=0.0, flip=True, gid=0)])[0]
        self.assertEqual(sum(1 for p in res.sheets[0].placed if p.flip), 1)
        self.assertTrue(res.verify["ok"], res.verify)


if __name__ == "__main__":
    unittest.main()


class TestKitsNumbers(unittest.TestCase):
    def test_kits_limit(self):
        from catnesting.nesting.engine import nest_kits
        d = Dxf()
        rect(d, 0, 0, 400, 300)
        rect(d, 1000, 0, 200, 200)
        gs = groups_from(d, [1, 2])
        res, k = nest_kits(gs, S(count=2), 0)
        self.assertGreaterEqual(k, 2)
        r = res[0]
        self.assertFalse(r.unplaced)
        self.assertLessEqual(len(r.sheets), 2)
        self.assertEqual(r.placed_count, 3 * k)
        res2, k2 = nest_kits(gs, S(count=0), 3)
        self.assertEqual(k2, 3)
        self.assertEqual(res2[0].placed_count, 9)

    def test_numbers_and_export(self):
        import tempfile
        from catnesting.core.numbering import assign_numbers
        from catnesting.export.writers import write_dxf, write_svg
        d = Dxf()
        rect(d, 0, 0, 300, 200)
        rect(d, 1000, 0, 200, 200)
        rect(d, 2000, 0, 100, 100)
        gs = groups_from(d)
        gs[0].name = "Бок 2"
        gs[1].name = "Полка"
        gs[2].name = "Дно 1"
        nums = assign_numbers(gs)
        self.assertEqual(nums, {0: 2, 1: 3, 2: 1})
        res = nest(gs, S())[0]
        with tempfile.TemporaryDirectory() as t:
            write_dxf(os.path.join(t, "a.dxf"), res.sheets[0])
            write_svg(os.path.join(t, "a.svg"), res.sheets[0])
            x = open(os.path.join(t, "a.dxf"), encoding="ascii").read()
            self.assertEqual(x.count("\nTEXT\n"), 3)
            self.assertIn("NUMBERS", x)
            self.assertEqual(open(os.path.join(t, "a.svg"), encoding="utf-8").read().count("<text"), 3)


class TestKitAuto(unittest.TestCase):
    def test_auto_maximises_kim(self):
        from catnesting.nesting.engine import nest_kits
        d = Dxf()
        rect(d, 0, 0, 450, 380)
        rect(d, 1000, 0, 230, 230)
        gs = groups_from(d, [1, 2])
        res, k = nest_kits(gs, S(count=3, width=1200, height=800), 0)
        info = res[0].kit_info
        self.assertEqual(info["kits"], k)
        self.assertLessEqual(info["sheets"], 3)
        self.assertFalse(res[0].unplaced)
        self.assertTrue(info["auto"])
        by_k = {t[0]: t[2] for t in info["tried"] if t[3]}
        self.assertAlmostEqual(info["kim"], max(by_k.values()), delta=0.08)   # итог не хуже лучшего из пробных
        self.assertGreaterEqual(k, 3)

    def test_fixed_kits(self):
        from catnesting.nesting.engine import nest_kits
        d = Dxf()
        rect(d, 0, 0, 300, 200)
        gs = groups_from(d, [2])
        res, k = nest_kits(gs, S(count=2), 5)
        self.assertEqual(k, 5)
        self.assertEqual(res[0].placed_count, 10)
        self.assertFalse(res[0].kit_info["auto"])
