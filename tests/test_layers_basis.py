from catnesting.core.layers import parse_layer


def test_basis_underscore_decimals():
    assert parse_layer("Z_4_2_2").diameter == 4.2 and parse_layer("Z_4_2_2").depth == 2
    assert parse_layer("NZ_4_4").kind == "pocket" and parse_layer("NZ_4_4").depth == 4.4
    assert parse_layer("Z_8_12").depth == 12 and parse_layer("Z_8_12_5").depth == 12.5


def test_nz_44_does_not_split_part():
    from catnesting.core.assemble import build_parts
    from catnesting.core.model import RawDrawing, Path
    from catnesting.core.geometry import LineSeg
    import numpy as np

    def rect(x0, y0, x1, y1, layer):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
        return Path([LineSeg(np.array(a, float), np.array(b, float)) for a, b in zip(pts, pts[1:])], True, layer)
    raw = RawDrawing("t.dxf", [rect(0, 0, 250, 250, "FK_7"), rect(16, 0, 20.4, 250, "NZ_4_4")])
    assert len(build_parts(raw).parts) == 1


def test_offset_survives_spikes_and_duplicates():
    import numpy as np
    from catnesting.cam.toolpath import offset_loop
    r = np.array([[0, 0], [20, 0], [40, 0], [40, 10], [40, 10], [60, 10], [40, 10], [0, 10]], float)
    q = offset_loop(r, -1.9)
    assert q is not None and abs(q[:, 0].min() - 1.9) < 1e-6 and abs(q[:, 1].max() - 8.1) < 1e-6


def test_allowance_park_autodepth_pocket_no_retract():
    import glob
    import numpy as np
    from catnesting.cam.machine import Machine
    from catnesting.cam.paths import CamPath, Loop, default_path, paths_program
    from catnesting.cam.post import Post
    from catnesting.cam.tools import Tool
    sq = np.array([[0, 0], [60, 0], [60, 40], [0, 40]], float)
    lp = Loop(0, 0, "outer", sq)
    t = Tool(diameter=8)
    a = CamPath(lp, t, thickness=16, side="out").contour()
    b = CamPath(lp, t, thickness=16, side="out", allowance=0.5).contour()
    assert abs(np.ptp(b[:, 0]) - np.ptp(a[:, 0]) - 1.0) < 1e-6          # припуск +0.5 с каждой стороны
    c = CamPath(lp, t, thickness=16, side="on", allowance=0.5).contour()
    assert abs(np.ptp(c[:, 0]) - 60) < 1e-6                              # вдоль вектора припуск не действует
    pk = Loop(1, 0, "pocket", sq, layer="NZ_6", depth=6.0)
    p = default_path(pk, t, 16.0, op="cut")
    assert p.depth_value == 6.0                                          # глубина из слоя подставляется сама
    p2 = default_path(pk, t, 16.0)
    post = Post.from_file(glob.glob("catnesting/cam/posts/KDT*.con")[0])
    m = Machine("T", "h", "tl", "material", 2800, 2100, invert_y=True, park=True, park_x=10, park_y=-20)
    txt, _w = paths_program([p2], post, "t", 2800, 2100, m)
    lines = txt.splitlines()
    assert any("X10.000" in l and "Y-20.000" in l for l in lines[-8:])
    rapid_z = [l for l in lines if " G0 Z" in l]
    assert len(rapid_z) <= 4                                            # выборка одного уровня: без подъёма между кольцами


def test_crossing_grooves_both_kept():
    import glob
    from catnesting.importer import read_drawing
    from catnesting.core.assemble import build_parts
    fs = glob.glob("/mnt/user-data/attachments/*/0c0b5c7e-1_1.DXF")
    if not fs:
        return
    r = build_parts(read_drawing(fs[0]))
    assert len(r.parts) == 1
    assert sum(1 for d in r.parts[0].drills if d[2] == "NZ_4_4") == 2


def test_cut_map_loads():
    import glob
    from catnesting.cam.dxf_map import load_cut_map
    fs = glob.glob("/mnt/user-data/attachments/*/*3_1.dxf")
    if not fs:
        return
    W, H, loops, _ = load_cut_map(fs[0])
    assert abs(W - 1525) < 1 and abs(H - 1525) < 1 and any(l.kind == "outer" for l in loops)
