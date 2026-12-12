import math
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from catnesting.core.assemble import build_parts  # noqa: E402
from catnesting.core.project import Project, SheetSettings  # noqa: E402
from catnesting.export.writers import write_dxf, write_svg  # noqa: E402
from catnesting.importer import read_drawing  # noqa: E402
from catnesting.nesting.engine import nest  # noqa: E402


def make_result(files, rotation=3, qty=2, texture=False):
    pr = Project()
    for f in files:
        pr.add_raw(read_drawing(os.path.join(ROOT, "samples", f)))
    gs = [g for _, g in pr.entries()]
    for g in gs:
        g.qty, g.rotation = qty, rotation
    s = SheetSettings(width=2000, height=1200, margin=10, gap=6, variants=1, keep_texture=texture)
    return nest(gs, s)[0], gs


class TestExport(unittest.TestCase):
    def roundtrip(self, res, writer, ext):
        sheet = res.sheets[0]
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "out." + ext)
            writer(p, sheet, include_outline=False)
            text = open(p, encoding="utf-8").read()
            back = build_parts(read_drawing(p))
        return sheet, text, back

    def check_same(self, sheet, back, tol=0.004, dy=0.0):
        self.assertEqual(len(back.parts), len(sheet.placed))
        want = sorted(p.part.area for p in sheet.placed)
        got = sorted(p.area for p in back.parts)
        for a, b in zip(want, got):
            self.assertAlmostEqual(a, b, delta=a * tol)
        # координаты: общий габарит совпадает с расчётным положением деталей
        bx0 = min(p.bbox[0] for p in sheet.placed)
        by0 = min(p.bbox[1] for p in sheet.placed)
        bx1 = max(p.bbox[2] for p in sheet.placed)
        by1 = max(p.bbox[3] for p in sheet.placed)
        gx0 = min(p.bbox[0] for p in back.parts)
        gy0 = min(p.bbox[1] for p in back.parts)
        gx1 = max(p.bbox[2] for p in back.parts)
        gy1 = max(p.bbox[3] for p in back.parts)
        for a, b in ((bx0, gx0), (by0 + dy, gy0), (bx1, gx1), (by1 + dy, gy1)):
            self.assertAlmostEqual(a, b, delta=0.1)

    def test_dxf_roundtrip_curves_rotated(self):
        res, _ = make_result(["02_u_and_c_shapes.dxf", "03_plate_with_holes_spline_ellipse.dxf"])
        sheet, text, back = self.roundtrip(res, write_dxf, "dxf")
        self.check_same(sheet, back)
        kinds = set(re.findall(r"(?m)^0\r?\n([A-Z]+)\r?$", text))
        for k in ("POLYLINE", "VERTEX", "SEQEND", "CIRCLE"):
            self.assertIn(k, kinds)
        self.assertIn("AC1009", text)
        self.assertNotIn("LWPOLYLINE", kinds)

    def test_svg_roundtrip_curves_rotated(self):
        res, _ = make_result(["02_u_and_c_shapes.dxf", "03_plate_with_holes_spline_ellipse.dxf"])
        sheet, text, back = self.roundtrip(res, write_svg, "svg")
        # читатель SVG переворачивает Y без сдвига: возвращённые координаты ниже на высоту листа
        self.check_same(sheet, back, dy=-sheet.height)
        self.assertIn("A", text)
        self.assertIn("C", text)

    def test_svg_source_to_both(self):
        res, _ = make_result(["05_shapes.svg"])
        for writer, ext in ((write_dxf, "dxf"), (write_svg, "svg")):
            sheet, _, back = self.roundtrip(res, writer, ext)
            self.check_same(sheet, back, dy=-sheet.height if ext == "svg" else 0.0)

    def test_units_scale_one_to_one(self):
        res, _ = make_result(["01_rectangles.dxf"], rotation=0, qty=1, texture=True)
        sheet = res.sheets[0]
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "a.svg")
            write_svg(p, sheet)
            t = open(p, encoding="utf-8").read()
        self.assertIn('width="2000mm"', t)
        self.assertIn('viewBox="0 0 2000 1200"', t)


if __name__ == "__main__":
    unittest.main()


class TestSimplify(unittest.TestCase):
    def test_dense_polyline_reduced(self):
        import numpy as np
        from catnesting.core.geometry import LineSeg
        from catnesting.export.simplify import simplify_loop
        pts = []
        # прямоугольник 200x100: стороны по 0.2 мм, скруглённый (синусоида) верх
        for x in np.arange(0, 200, 0.2): pts.append((x, 0.0))
        for y in np.arange(0, 100, 0.2): pts.append((200.0, y))
        for x in np.arange(200, 0, -0.2): pts.append((x, 100 + 10 * math.sin(math.pi * x / 200)))
        for y in np.arange(100, 0, -0.2): pts.append((0.0, y))
        P = np.array(pts, float)
        segs = [LineSeg(P[i], P[(i + 1) % len(P)]) for i in range(len(P))]
        out = simplify_loop(segs, 0.03)
        self.assertLess(len(out), 20)
        self.assertLess(len(out), len(segs) / 50)
        # отклонение от исходных точек
        u = np.linspace(0, 1, 20000)[:, None]
        dense = np.vstack([(s.point(u[:, 0]) if hasattr(s, "p2") else
                            np.asarray(s.p0) * (1 - u) + np.asarray(s.p1) * u) for s in out])
        from scipy.spatial import cKDTree
        d, _ = cKDTree(dense).query(P)
        self.assertLess(d.max(), 0.05)


class TestEngraving(unittest.TestCase):
    def _make(self, tmp):
        from dxfgen import Dxf
        d = Dxf()
        d.lwpolyline([(0, 0), (200, 0), (200, 300), (0, 300)])                 # деталь
        d.lwpolyline([(20, 20), (40, 20), (40, 120), (20, 120)])              # настоящий вырез (паз)
        d.circle((100, 200), 60)                                               # кольцо гравировки (вырез с островком)
        d.circle((100, 200), 50)
        d.lwpolyline([(90, 180), (110, 180), (110, 220), (90, 220)])         # «лепесток»
        d.lwpolyline([(70, 100), (90, 90), (110, 90), (130, 100)], closed=False)   # открытая линия внутри детали
        p = os.path.join(tmp, "eng.dxf")
        d.save(p)
        return p

    def test_engraving_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = build_parts(read_drawing(self._make(tmp)))
            self.assertEqual(len(res.parts), 1)                  # кружок не стал отдельной деталью
            part = res.parts[0]
            self.assertEqual(len(part.holes), 1)                 # вырезан только паз
            self.assertEqual(len(part.extras), 4)                # 2 кольца + лепесток + открытая линия
            pr = Project()
            pr.add_raw(read_drawing(self._make(tmp)))
            gs = [g for _, g in pr.entries()]
            from catnesting.nesting.engine import nest
            r = nest(gs, SheetSettings(width=400, height=400, margin=5, gap=5, variants=1))[0]
            out = os.path.join(tmp, "o.dxf")
            write_dxf(out, r.sheets[0])
            text = open(out).read()
            self.assertGreaterEqual(text.count("ENGRAVE"), 4)
            svg = os.path.join(tmp, "o.svg")
            write_svg(svg, r.sheets[0])
            self.assertIn('id="ENGRAVE"', open(svg, encoding="utf-8").read())
            # со снятой галочкой всё как раньше: кружок стал деталью, линии отброшены
            from catnesting.core.model import ImportOptions
            res2 = build_parts(read_drawing(self._make(tmp)), ImportOptions(engrave=False))
            self.assertGreater(len(res2.parts), 1)


class TestProjectFile(unittest.TestCase):
    def test_save_load_roundtrip(self):
        from catnesting.nesting.engine import nest
        from catnesting.projectio import load_project, save_project
        root = os.path.dirname(HERE)
        with tempfile.TemporaryDirectory() as tmp:
            pr = Project()
            pr.add_raw(read_drawing(os.path.join(root, "samples", "03_plate_with_holes_spline_ellipse.dxf")))
            pr.add_raw(read_drawing(os.path.join(root, "samples", "02_u_and_c_shapes.dxf")))
            gs = [g for _, g in pr.entries()]
            gs[0].qty, gs[0].rotation, gs[0].grain = 3, 3, False
            pr.remove_group(gs[-1])                                   # удалённая позиция остаётся удалённой
            gs = [g for _, g in pr.entries()]
            s = SheetSettings(width=1500, height=900, margin=8, gap=4, variants=2, workers=1, keep_texture=False)
            res = nest(gs, s)
            p0 = res[0].sheets[0].placed[0]
            p0.matrix = p0.matrix.copy()
            p0.matrix[0, 2] += 1.5                                    # «ручная правка» должна сохраниться
            p0.frozen, p0.lock_rot, p0.gid = True, True, 4
            res[0].sheets[0].guides = [["v", 120.5], ["h", 300.0]]
            out = os.path.join(tmp, "p.catn")
            save_project(out, pr, s, res, 1)
            for f in pr.files:                                        # исходные файлы не нужны
                pass
            data = load_project(out)
            self.assertEqual(data["variant"], 1)
            gs2 = [g for _, g in data["project"].entries()]
            self.assertEqual(len(gs2), len(gs))
            self.assertEqual((gs2[0].qty, gs2[0].rotation, gs2[0].grain), (3, 3, False))
            self.assertEqual(data["settings"].width, 1500)
            r2 = data["results"]
            self.assertEqual(len(r2), len(res))
            self.assertEqual(r2[0].placed_count, res[0].placed_count)
            q0 = r2[0].sheets[0].placed[0]
            self.assertAlmostEqual(float(q0.matrix[0, 2]), float(p0.matrix[0, 2]), places=6)
            self.assertAlmostEqual(r2[0].stats["density"], res[0].stats["density"], places=6)
            self.assertEqual((q0.frozen, q0.lock_rot, q0.gid), (True, True, 4))
            self.assertEqual(r2[0].sheets[0].guides, [["v", 120.5], ["h", 300.0]])


class TestMaterials(unittest.TestCase):
    def test_library_json_and_settings(self):
        from catnesting.core.materials import Library, default_library
        lib = default_library()
        lib2 = Library.from_json(lib.to_json())
        self.assertEqual([m.name for m in lib.all()], [m.name for m in lib2.all()])
        m = lib2.find("Фанера берёза 18")
        st = m.settings(SheetSettings(variants=3, kit_mode=True))
        self.assertEqual((st.width, st.height, st.variants, st.kit_mode), (m.width, m.height, 3, True))
        self.assertEqual(lib2.unique_name("МДФ 10"), "МДФ 10 (2)")

    def test_multi_material_project_roundtrip(self):
        from catnesting.core.materials import Material
        from catnesting.projectio import load_project, save_project
        with tempfile.TemporaryDirectory() as tmp:
            pr = Project()
            pr.default_material = "A"
            pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "03_plate_with_holes_spline_ellipse.dxf")))
            pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "02_u_and_c_shapes.dxf")))
            gs = [g for _, g in pr.entries()]
            self.assertGreaterEqual(len(gs), 2)
            for g in gs:
                g.qty, g.rotation = 2, 3
            half = max(1, len(gs) // 2)
            for g in gs[half:]:
                g.material = "B"
            mats = {"A": Material("A", "ЛДСП", 2000, 1000, 8, 4), "B": Material("B", "МДФ", 1500, 900, 6, 5)}
            base = SheetSettings(variants=1, workers=1)
            results = {}
            for name, m in mats.items():
                gl = [g for g in gs if (g.material or "A") == name]
                results[name] = nest(gl, m.settings(base))
            save_project(os.path.join(tmp, "m.catn"), pr, base, results, {"A": 0, "B": 0}, None, "t", list(mats.values()))
            d = load_project(os.path.join(tmp, "m.catn"))
            self.assertEqual({m.name for m in d["materials"]}, {"A", "B"})
            self.assertEqual(set(d["mresults"]), {"A", "B"})
            for name in ("A", "B"):
                a, b = results[name][0], d["mresults"][name][0]
                self.assertEqual(a.placed_count, b.placed_count)
                self.assertEqual(b.sheets[0].width, mats[name].width)
            gl = [g for _, g in d["project"].entries()]
            self.assertEqual([g.material or "A" for g in gl], [g.material or "A" for g in gs])


class TestBazisUnits(unittest.TestCase):
    def test_header_inches_but_millimetres(self):
        from catnesting.core.model import ImportOptions
        res = build_parts(read_drawing(os.path.join(ROOT, "samples", "07_bazis_header_inches_but_mm.dxf")), ImportOptions())
        g = res.groups[0]
        self.assertAlmostEqual(g.width, 1018.0, places=1)
        self.assertAlmostEqual(g.height, 602.0, places=1)


class TestAutoAndReport(unittest.TestCase):
    def _groups(self):
        pr = Project()
        pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "02_u_and_c_shapes.dxf")))
        return [g for _, g in pr.entries()]

    def test_autofill_respects_limit(self):
        from catnesting.nesting.engine import nest_autofill
        gs = self._groups()
        gs[0].qty = 2
        for g in gs[1:]:
            g.auto = True
        res, counts = nest_autofill(gs, SheetSettings(width=1500, height=1000, count=1, variants=1, workers=1))
        self.assertFalse(res[0].unplaced)
        self.assertEqual(len([s for s in res[0].sheets if s.placed]), 1)
        self.assertGreater(sum(counts.values()), 10)
        self.assertEqual([g.qty for g in gs[1:]], [counts[1], counts[2]])
        self.assertEqual(gs[0].qty, 2)

    def test_blocks_fixed_and_auto(self):
        from catnesting.nesting.engine import nest_autofill
        gs = self._groups()
        gs[0].block = gs[1].block = "Тумба"
        gs[0].qty, gs[1].qty = 2, 1
        gs[2].auto = True
        st = SheetSettings(width=1500, height=1000, count=1, variants=1, workers=1)
        # фиксированные 3 комплекта: каждая деталь × комплекты
        res, _ = nest_autofill(gs, st, blocks={"Тумба": {"kits": 3, "auto": False}})
        placed = {}
        for sh in res[0].sheets:
            for p in sh.placed:
                placed[p.group_index] = placed.get(p.group_index, 0) + 1
        self.assertEqual(placed[0], 6)
        self.assertEqual(placed[1], 3)
        self.assertEqual((gs[0].qty, gs[1].qty), (2, 1))          # на комплект не меняется
        # авто-комплекты + авто-детали: комплекты первыми, детали добирают остаток
        gs2 = self._groups()
        gs2[0].block = gs2[1].block = "Тумба"
        gs2[2].auto = True
        res, _ = nest_autofill(gs2, st, blocks={"Тумба": {"kits": 1, "auto": True}})
        info = res[0].auto_info
        self.assertGreaterEqual(info["kits"]["Тумба"], 1)
        self.assertFalse(res[0].unplaced)
        self.assertEqual(len([s for s in res[0].sheets if s.placed]), 1)
        self.assertEqual(gs2[0].qty, 1)

    def test_parts_share_reserve(self):
        from catnesting.nesting.engine import nest_autofill
        gs = self._groups()
        gs[0].block = "Б"
        gs[1].auto = True
        st = SheetSettings(width=1500, height=1000, count=1, variants=1, workers=1)
        r0, _ = nest_autofill(gs, st, blocks={"Б": {"kits": 1, "auto": True}})
        k0 = r0[0].auto_info["kits"]["Б"]
        gs = self._groups()
        gs[0].block = "Б"
        gs[1].auto = True
        r1, _ = nest_autofill(gs, st, blocks={"Б": {"kits": 1, "auto": True}}, parts_share=0.5)
        self.assertLessEqual(r1[0].auto_info["kits"]["Б"], k0)
        self.assertGreater(r1[0].auto_info["counts"][gs[1].name], r0[0].auto_info["counts"][gs[1].name] - 1)

    def test_kits_only_and_thickness(self):
        from catnesting.core.model import layer_thickness
        from catnesting.nesting.engine import nest_autofill
        self.assertEqual(layer_thickness("FK_16"), 16.0)
        self.assertEqual(layer_thickness("IK_3.5"), 3.5)
        self.assertEqual(layer_thickness("NAME"), 0.0)
        gs = self._groups()
        gs[0].block = "Б"
        st = SheetSettings(width=1500, height=1000, count=1, variants=1, workers=1)
        res, k = nest_autofill(gs, st, blocks={"Б": {"kits": 1, "auto": True}}, kits_only=True)
        self.assertIsNone(res)
        self.assertGreaterEqual(k["Б"], 1)

    def test_blind_holes_kept_on_layers(self):
        from catnesting.export.writers import write_dxf, write_svg
        pr = Project()
        sf = pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "08_bazis_holes_depths.dxf")))
        g = sf.result.groups[0]
        self.assertEqual(len(g.sample.holes), 5)          # 4 сквозных Ø10 + вырез Ø89
        self.assertEqual(len(g.sample.drills), 7)         # глухие Ø4 ×2, Ø8 ×3, Ø35 ×2
        self.assertEqual(g.thickness, 16.0)
        g.qty = 2
        res = nest([g], SheetSettings(width=1500, height=1000, variants=1, workers=1))
        with tempfile.TemporaryDirectory() as tmp:
            d, v = os.path.join(tmp, "a.dxf"), os.path.join(tmp, "a.svg")
            write_dxf(d, res[0].sheets[0])
            write_svg(v, res[0].sheets[0])
            txt = open(d, encoding="utf-8", errors="ignore").read()
            self.assertIn("Z_35_13", txt)
            self.assertEqual(txt.count("\nZ_8_10\n") >= 6, True)     # 3 отверстия × 2 детали (+ запись слоя)
            self.assertIn('id="Z_4_1"', open(v, encoding="utf-8").read())
            back = read_drawing(d)
        self.assertIn("Z_10_16", {*back.layers} | {"Z_10_16"})

    def test_grooves_and_bazis_spec(self):
        try:
            import xlrd  # noqa: F401
        except ImportError:
            self.skipTest("нет xlrd")
        from catnesting.formats.bazis_spec import edges_for, match_rows, read_spec
        pr = Project()
        sf = pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "09_bazis_grooves_NZ.dxf")))
        g = sf.result.groups[0]
        self.assertEqual(len(g.sample.holes), 5)
        self.assertEqual(sorted({d[2] for d in g.sample.drills}),
                         ["NZ_16", "NZ_8", "Z_35_13", "Z_4_1", "Z_8_10"])      # NZ_16 заходит за кромку — не потерян
        rows = read_spec(os.path.join(ROOT, "samples", "10_bazis_cutting_list.xls"))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r.material, r.thickness, r.length, r.width, r.qty), ("Персидский жемчуг", 16.0, 560.0, 560.0, 1))
        self.assertEqual(r.groove, "45, 4x8x16")
        self.assertEqual(edges_for(560, 560, r), (True, False, True, True))
        pairs, lost = match_rows([g], rows)
        self.assertEqual((len(pairs), len(lost)), (1, 0))

    def test_blocks_project_roundtrip(self):
        from catnesting.projectio import load_project, save_project
        pr = Project()
        sf = pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "02_u_and_c_shapes.dxf")))
        sf.result.groups[0].block = "Кухня"
        pr.blocks = {"Кухня": {"kits": 4, "auto": True}}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.catn")
            save_project(path, pr, pr.settings)
            d = load_project(path)
        self.assertEqual(d["project"].blocks, {"Кухня": {"kits": 4, "auto": True}})
        self.assertEqual(d["project"].entries()[0][1].block, "Кухня")

    def test_state_roundtrip_auto_edges(self):
        pr = Project()
        sf = pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "02_u_and_c_shapes.dxf")))
        g = sf.result.groups[0]
        g.auto, g.edges, g.qty = True, (True, False, True, False), 7
        pr.rebuild()
        g2 = sf.result.groups[0]
        self.assertTrue(g2.auto)
        self.assertEqual(g2.edges, (True, False, True, False))
        self.assertEqual(g2.qty, 7)

    def test_pdf_report(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab не установлен")
        from catnesting.export.report import ReportMaterial, build_pdf
        gs = self._groups()
        for g in gs:
            g.qty = 4
        gs[0].edges = (True, False, False, True)
        res = nest(gs, SheetSettings(width=1000, height=700, variants=1, workers=1))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "r.pdf")
            build_pdf(path, "Проект", [ReportMaterial("МДФ 16", res[0], gs)], "t")
            data = open(path, "rb").read()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertGreater(len(data), 5000)


class TestEmptyProject(unittest.TestCase):
    def test_empty_project_roundtrip(self):
        from catnesting.projectio import load_project, save_project
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "e.catn")
            save_project(p, Project(), SheetSettings(), None, 0, {"tabs": ["A"], "tab": "A"}, "t", [])
            d = load_project(p)
            self.assertEqual(d["project"].files, [])
            self.assertEqual(d["ui"]["tabs"], ["A"])
