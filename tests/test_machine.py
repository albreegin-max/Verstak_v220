import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from catnesting.cam.machine import Machine, load_machines, save_machine, delete_machine  # noqa: E402
from catnesting.core.layers import parse_layer  # noqa: E402


def test_layers():
    assert parse_layer("FK_16").thickness == 16
    z = parse_layer("Z_8_12")
    assert (z.kind, z.diameter, z.depth) == ("drill", 8, 12)
    assert parse_layer("DRILL_8_D16").kind == "drill" and parse_layer("DRILL_8_D16").depth == 16
    p = parse_layer("NZ_8")
    assert p.kind == "pocket" and p.depth == 8 and parse_layer("POCKET_D8").depth == 8
    assert parse_layer("CUT_INNER").kind == "cut_inner" and parse_layer("xyz").kind == "other"
    assert parse_layer("Z_5,5_10").diameter == 5.5


def test_presets_roundtrip(tmp_path):
    f = str(tmp_path)
    ms = load_machines(f)
    assert {m.name for m in ms} == {"KDT 2710", "Filato Optima", "Пильный центр"}
    m = Machine("Мой станок", "v", "tr", "table", 3000, 1500)
    save_machine(m, f)
    back = {x.name: x for x in load_machines(f)}
    assert back["Мой станок"].origin == "tr" and back["Мой станок"].z_ref == "table"
    assert delete_machine("Мой станок", f)
    assert "Мой станок" not in {x.name for x in load_machines(f)}


def test_machine_xy():
    h = Machine(origin="bl")
    assert h.to_machine_xy(100, 50, 2800, 2070) == (100, 50)
    assert Machine(origin="tr").to_machine_xy(100, 50, 2800, 2070) == (2700, 2020)
    assert Machine(origin="c").to_machine_xy(1400, 1035, 2800, 2070) == (0, 0)
    x, y = Machine(orientation="v").to_machine_xy(100, 50, 2800, 2070)
    assert (x, y) == (2070 - 50, 100)


def test_table_geometry():
    r, o, (ex, ey) = Machine(table_x=3000, table_y=1500).table_geometry(2800, 2070)
    assert r == (0, 0, 3000, 1500) and o == (0, 0) and ex == (1, 0) and ey == (0, 1)
    m = Machine(orientation="v", table_x=2100, table_y=2800)
    r, o, (ex, ey) = m.table_geometry(2800, 2070)
    assert o == (0, 2070)                       # начало станка = левый верхний угол листа
    assert m.to_machine_xy(*o, 2800, 2070) == (0, 0)
    assert ex == (0, -1) and ey == (1, 0)       # станочный X идёт вниз по листу, Y — вправо
    r, o, _ = Machine(origin="tr", table_x=3000, table_y=2200).table_geometry(2800, 2070)
    assert o == (2800, 2070) and r[2] == 2800 and r[3] == 2070


def test_sheet_fits():
    from catnesting.cam.machine import Machine
    m = Machine(name="t", orientation="v", table_x=2100, table_y=2800)
    assert m.sheet_fits(2800, 2070)          # лист повёрнут на 90°
    m.orientation = "h"
    assert not m.sheet_fits(2800, 2070)      # длинная сторона 2800 > стол по X 2100


def test_preview_geometry():
    from catnesting.cam import preview as pv
    for op, side in (("cut", "out"), ("cut", "in"), ("cut", "on"), ("pocket", ""), ("drill", "")):
        sc = pv.scene(op, side)
        assert len(sc["path"]) > 3 and sc["title"]
        x, y, a = pv.point_at(sc["path"], 0.37, sc["closed"])
        assert 0 <= x <= pv.W and 0 <= y <= pv.H
        assert pv.chevrons(sc["path"], closed=sc["closed"])
    out = pv.scene("cut", "out")["path"]
    inn = pv.scene("cut", "in")["path"]
    assert out[:, 0].max() > inn[:, 0].max()          # снаружи путь шире, чем внутри


def test_view3d_math():
    from catnesting.cam import view3d_math as vm
    from catnesting.cam.machine import Machine
    # вид сверху: X вправо, Y вверх на экране
    x, y, _ = vm.project(10, 0, 0, 0, 90)
    assert abs(x - 10) < 1e-9 and abs(y) < 1e-9
    x, y, _ = vm.project(0, 10, 0, 0, 90)
    assert abs(x) < 1e-9 and abs(y - 10) < 1e-9
    # высота поднимает точку вверх на экране
    assert vm.project(0, 0, 10, 35, 30)[1] > 0
    for org in ("bl", "br", "tl", "tr", "c"):
        m = Machine(name="t", orientation="h", origin=org, table_x=2700, table_y=2100)
        x0, y0, x1, y1 = vm.table_rect(m)
        assert abs((x1 - x0) - 2700) < 1e-6 and abs((y1 - y0) - 2100) < 1e-6
        a, b, c, d, e, f = vm.sheet_affine(m, 2440, 1220)
        # углы листа попадают в стол
        for (px, py) in ((0, 0), (2440, 0), (0, 1220), (2440, 1220)):
            X, Y = a * px + c * py + e, b * px + d * py + f
            assert x0 - 1e-6 <= X <= x1 + 1e-6 and y0 - 1e-6 <= Y <= y1 + 1e-6, (org, X, Y)
    for org in ("tl", "tr", "bl"):          # Y отрицательный (Delta/Базис): лист остаётся в границах стола
        mi = Machine(name="i", orientation="h", origin=org, table_x=2800, table_y=2100, invert_y=True)
        x0, y0, x1, y1 = vm.table_rect(mi)
        a, b, c, d, e, f = vm.sheet_affine(mi, 2440, 1220)
        for (px, py) in ((0, 0), (2440, 0), (0, 1220), (2440, 1220)):
            X, Y = a * px + c * py + e, b * px + d * py + f
            assert x0 - 1e-6 <= X <= x1 + 1e-6 and y0 - 1e-6 <= Y <= y1 + 1e-6, (org, X, Y)
    mv = Machine(name="v", orientation="v", origin="bl", table_x=2100, table_y=2800)
    x0, y0, x1, y1 = vm.table_rect(mv)
    a, b, c, d, e, f = vm.sheet_affine(mv, 2440, 1220)
    for (px, py) in ((0, 0), (2440, 0), (0, 1220), (2440, 1220)):
        X, Y = a * px + c * py + e, b * px + d * py + f
        assert x0 - 1e-6 <= X <= x1 + 1e-6 and y0 - 1e-6 <= Y <= y1 + 1e-6
    assert vm.nice_step(2700) in (200, 500, 250) and vm.nice_step(95) in (5, 10)


def test_tool_roundtrip_and_repair():
    from catnesting.cam.tools import Tool, default_tools
    from dataclasses import asdict
    for t in default_tools():
        assert isinstance(t.feed, float) or isinstance(t.feed, int)
        assert t.plunge == "ramp" and t.number in (1, 2, 3) and t.rpm == 18000
    bad = {"name": "Фреза 4 мм", "group": "Концевые", "kind": "straight", "diameter": 4.0, "cut_length": 22, "step_z": 8,
           "step_over": 3, "extra_depth": 0.2, "machine": "KDT", "number": 18000.0, "rpm": 12000.0, "feed": 12000.0,
           "plunge_feed": "ramp", "plunge": 60.0, "ramp_angle": False, "clockwise": ["МДФ"]}
    t = Tool.from_dict(bad)
    assert t.rpm == 18000 and t.feed == 12000 and t.plunge == "ramp" and t.ramp_angle == 60.0 and t.materials == ["МДФ"]
    assert isinstance(t.plunge_feed, float) and t.machine == "KDT"


def test_layer_vo_is_pocket():
    from catnesting.core.layers import parse_layer
    from catnesting.core.model import blind_layers
    op = parse_layer("VO_4")
    assert op.kind == "pocket" and op.depth == 4
    assert "VO_4" in blind_layers(["FK_6", "VO_4", "Z_10_6"])


def test_nest_origin_corners():
    import os
    import numpy as np
    from catnesting.core.project import Project, SheetSettings
    from catnesting.importer import read_drawing
    from catnesting.nesting.engine import nest, verify_result
    from test_export import ROOT
    pr = Project()
    pr.add_raw(read_drawing(os.path.join(ROOT, "samples", "03_plate_with_holes_spline_ellipse.dxf")))
    out = {}
    for org in ("bl", "br", "tl", "tr"):
        gs = [g for _, g in pr.entries()]
        for g in gs:
            g.qty = 3
        res = nest(gs, SheetSettings(width=1500, height=1000, margin=10, gap=6, variants=1, workers=1, origin=org, bbox_check=False))[0]
        sh = res.sheets[0]
        assert sh.placed and not res.unplaced
        assert all(float(np.linalg.det(p.matrix[:2, :2])) > 0 for p in sh.placed)       # детали не отражены
        cx = np.mean([(p.bbox[0] + p.bbox[2]) / 2 for p in sh.placed])
        cy = np.mean([(p.bbox[1] + p.bbox[3]) / 2 for p in sh.placed])
        out[org] = (cx, cy)
        assert verify_result(res)["ok"], verify_result(res)["problems"]
    assert out["bl"][0] < 750 and out["bl"][1] < 500
    assert out["br"][0] > 750 and out["br"][1] < 500
    assert out["tl"][0] < 750 and out["tl"][1] > 500
    assert out["tr"][0] > 750 and out["tr"][1] > 500


def test_fit_arcs_no_giant_arc_on_offset_rectangle():
    import numpy as np
    from catnesting.cam.paths import Loop, default_path, paths_program
    from catnesting.cam.post import Post
    from catnesting.cam.tools import Tool
    from catnesting.cam.machine import Machine
    import glob
    posts = glob.glob("catnesting/cam/posts/KDT-Delta*.con")
    post = Post.from_file(posts[0])
    pts = np.array([[10, 10], [610, 10], [610, 310], [10, 310]], float)
    loop = Loop(1, 0, "outer", pts)
    t = Tool(name="t", diameter=4, number=1, step_z=10, step_over=3, extra_depth=0.0, rpm=18000, feed=5000, plunge_feed=5000, plunge="ramp")
    p = default_path(loop, t, 16.0, op="cut", depth=0)
    m = Machine("T", "h", "tl", "material", 2800, 2100, invert_y=True)
    txt, w = paths_program([p], post, "t", 2800, 2100, m, 50, 5)
    import re
    for ln in txt.splitlines():
        if re.search(r"\bG[23]\b", ln):
            nums = [abs(float(v)) for v in re.findall(r"[IJ](-?\d+\.?\d*)", ln)]
            assert max(nums) <= 2.01, ln                     # только угловые дуги радиуса фрезы
    assert not w


def test_numbering_and_limit_warning():
    from catnesting.cam.paths import Loop, default_path, paths_program
    from catnesting.cam.post import Post
    from catnesting.cam.tools import Tool
    from catnesting.cam.machine import Machine
    import glob, numpy as np
    post = Post.from_file(glob.glob("catnesting/cam/posts/KDT-Delta*.con")[0])
    pts = np.array([[2500, 100], [2900, 100], [2900, 300], [2500, 300]], float)
    loop = Loop(1, 0, "outer", pts)
    t = Tool(name="t", diameter=4, number=1, step_z=10, step_over=3, extra_depth=0.0, rpm=18000, feed=5000, plunge_feed=5000, plunge="ramp")
    p = default_path(loop, t, 16.0, op="cut", depth=0)
    txt, w = paths_program([p], post, "t", 3000, 2100, Machine("T", "h", "bl", "material", 2800, 2100), 50, 5)
    assert txt.splitlines()[0].startswith("N10 ")
    assert any("ВЫХОД ЗА РАБОЧЕЕ ПОЛЕ" in x for x in w)


def test_z_ref_table_shifts_heights():
    from catnesting.cam.paths import Loop, default_path, paths_program
    from catnesting.cam.post import Post
    from catnesting.cam.tools import Tool
    from catnesting.cam.machine import Machine
    import glob, re, numpy as np
    post = Post.from_file(glob.glob("catnesting/cam/posts/vanguard*.con")[0])
    pts = np.array([[100, 100], [300, 100], [300, 200], [100, 200]], float)
    t = Tool(name="t", diameter=4, number=1, step_z=10, step_over=3, extra_depth=0.0, rpm=18000, feed=5000, plunge_feed=5000, plunge="ramp")
    p = default_path(Loop(1, 0, "pocket", pts, depth=7.0), t, 16.0, op="pocket", depth=7.0)
    txt, w = paths_program([p], post, "t", 1000, 500, Machine("S", "h", "bl", "table", 2800, 2100), 50, 5)
    zs = [float(v) for v in re.findall(r"Z(-?\d+\.?\d*)", txt)]
    assert min(zs) >= 8.9 and max(zs) == 50.0, (min(zs), max(zs))


def test_sheet_rotation_adapts_to_sheet_side():
    from catnesting.cam.machine import Machine
    v = Machine("F", "v", "bl", "table", 2070, 2800)
    h = Machine("K", "h", "tl", "material", 2800, 2070)
    for w, hh in ((2800, 2070), (2070, 2800)):
        assert v.sheet_fits(w, hh) and h.sheet_fits(w, hh)
    assert v.rotated(2800, 2070) and not v.rotated(2070, 2800)
    assert h.rotated(2070, 2800) and not h.rotated(2800, 2070)
    assert v.to_machine_xy(0, 0, 2070, 2800) == (0, 0)


def test_portrait_layout_origin_bottom_left():
    """Раскладка всегда вертикальная, старт слева-снизу: вертикальный стол — слева-снизу, горизонтальный (поворот по часовой) — слева-сверху."""
    from catnesting.cam.machine import default_machines
    from catnesting.cam import view3d_math as vm
    W, H = 2070.0, 2800.0
    ms = {m.name: m for m in default_machines()}
    f, k = ms["Filato Optima"], ms["KDT 2710"]
    assert not f.rotated(W, H) and k.rotated(W, H)
    x, y = f.to_machine_xy(10, 10, W, H)
    assert abs(x - 10) < 1e-6 and abs(y - 10) < 1e-6
    x, y = k.to_machine_xy(10, 10, W, H)               # деталь у левого нижнего угла раскладки
    assert abs(x - 10) < 1e-6 and abs(y + 10) < 1e-6   # слева-сверху, Y в минус
    x, y = k.to_machine_xy(10, H - 10, W, H)           # у левого верхнего угла раскладки -> вправо вдоль стола
    assert x > H - 50 and abs(y + 10) < 1e-6
    for m in (f, k):                                    # лист целиком внутри поля станка, в 2D и в 3D
        (x0, y0, x1, y1), _o, _e = m.table_geometry(W, H)
        assert x0 <= 1e-6 and y0 <= 1e-6 and x1 >= W - 1e-6 and y1 >= H - 1e-6
        a, b, c, d, e, g = vm.sheet_affine(m, W, H)
        X0, Y0, X1, Y1 = vm.table_rect(m)
        for px, py in ((0, 0), (W, 0), (0, H), (W, H)):
            X, Y = a * px + c * py + e, b * px + d * py + g
            assert X0 - 1e-6 <= X <= X1 + 1e-6 and Y0 - 1e-6 <= Y <= Y1 + 1e-6
