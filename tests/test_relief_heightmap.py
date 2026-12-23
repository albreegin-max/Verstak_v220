import numpy as np
from catnesting.core.layers import parse_layer
from catnesting.cam import heightmap as H
from catnesting.cam.relief_path import relief_moves, tip_surface
from catnesting.cam.tools import Tool
from catnesting.cam.toolpath import CamSettings

SQ = np.array([[0, 0], [60, 0], [60, 40], [0, 40]], float)


def test_layer_relief():
    op = parse_layer("OP_RELIEF_4.5_0.2_Шар 6@ab12cd34")
    assert op.sub == "relief" and op.relief == "ab12cd34" and op.tool == "Шар 6" and op.depth == 4.5 and op.allowance == 0.2


def test_profile_heightmap():
    hm = H.from_profile([SQ], H.profile_points("bevel", 10, 4), 0.5)
    assert abs(hm.max_depth - 4.0) < 1e-6
    iy, ix = int((20 - hm.y0) / 0.5), int((30 - hm.x0) / 0.5)
    assert hm.depth[iy, ix] == hm.max_depth                     # в центре — полная глубина
    assert hm.depth[int((20 - hm.y0) / 0.5), int((2 - hm.x0) / 0.5)] < 1.5   # у кромки — мелко
    assert not hm.mask[0, 0] and hm.depth[0, 0] == 0


def test_stl_pyramid_and_roundtrip(tmp_path):
    apex = np.array([30, 20, 10.])
    b = [np.array([x, y, 0.]) for x, y in SQ]
    tris = np.array([[b[i], b[(i + 1) % 4], apex] for i in range(4)])
    hm = H.from_stl(tris, [SQ], 5, 0.5)
    c = hm.depth[int((20 - hm.y0) / 0.5), int((30 - hm.x0) / 0.5)]
    e = hm.depth[int((1 - hm.y0) / 0.5), int((1 - hm.x0) / 0.5)]
    assert c < 0.6 and e > 4.0                                   # вершина пирамиды — у поверхности, край — глубоко
    p = str(tmp_path / "r.npz")
    hm.save(p)
    hm2 = H.Heightmap.load(p)
    assert np.allclose(hm.depth, hm2.depth) and hm2.step == 0.5
    # STL: двоичный и текстовый
    import struct
    raw = b"\0" * 80 + struct.pack("<I", len(tris)) + b"".join(struct.pack("<12fH", 0, 0, 1, *t.ravel(), 0) for t in tris)
    f = tmp_path / "a.stl"
    f.write_bytes(raw)
    assert np.allclose(H.load_stl(str(f)), tris)
    txt = "solid x\n" + "".join("facet normal 0 0 1\nouter loop\n" + "".join(f"vertex {v[0]} {v[1]} {v[2]}\n" for v in t) + "endloop\nendfacet\n" for t in tris) + "endsolid"
    g = tmp_path / "b.stl"
    g.write_text(txt)
    assert np.allclose(H.load_stl(str(g)), tris)


def test_relief_moves_no_gouge():
    hm = H.from_profile([SQ], H.profile_points("round", 12, 3), 0.5)
    ball = Tool(name="B6", kind="ball", diameter=6, number=2)
    cs = CamSettings()
    tip = tip_surface(hm, ball)
    mv = relief_moves(hm, ball, cs)
    assert mv
    zs = [m.z for m in mv if m.kind == "feed" and m.z is not None]
    assert min(zs) >= tip.min() - 1e-6 and max(zs) <= 0.0       # глубже рельефа не уходит, выше поверхности не режет
    assert min(zs) <= -2.0                                       # но рельеф реально выбирается
    for m in mv:                                                 # режет только в пределах области
        if m.kind == "feed" and m.x is not None:
            assert -0.01 <= m.x <= 60.01 and -0.01 <= m.y <= 40.01


def test_relief_program_moves_uses_matrix(tmp_path, monkeypatch):
    from catnesting.cam.paths import CamPath, Loop, relief_program_moves
    hm = H.from_profile([SQ], H.profile_points("bevel", 10, 3), 0.5)
    p = tmp_path / "abc.npz"
    hm.save(str(p))
    monkeypatch.setattr("catnesting.cam.heightmap.relief_path", lambda rid: str(p))
    ball = Tool(name="B6", kind="ball", diameter=6, number=2)
    mat = (1, 0, 100, 0, 1, 50)                                  # сдвиг на (100, 50)
    loop = Loop(0, 0, "pocket", SQ.copy(), "d", "OP_RELIEF_3_0_B6@abc", 3.0, 0, 0, sub="relief", op_tool="B6", relief="abc", mat=mat)
    cp = CamPath(loop, ball, op="relief", depth_value=3.0)
    warns = []
    mv = relief_program_moves(cp, cp.cam_settings(), None, warns)
    xs = [m.x for m in mv if m.x is not None]
    assert min(xs) >= 99.9 and max(xs) <= 160.1 and not warns
    loop.relief = "none"
    monkeypatch.setattr("catnesting.cam.heightmap.relief_path", lambda rid: str(tmp_path / "no.npz"))
    assert relief_program_moves(cp, cp.cam_settings(), None, warns) == [] and warns
