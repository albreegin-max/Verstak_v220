import numpy as np

from catnesting.sketch import path as P
from catnesting.sketch.model import Entity, Sketch, rect_entity


def poly_path():
    e = Entity("poly", "FK_16", [(0, 0), (100, 0), (100, 50), (0, 50)], [0.0] * 4, True)
    e.to_path()
    return e


def test_to_path_keeps_geometry():
    e = rect_entity(0, 0, 100, 50)
    before = e.outline(0.01)
    e.to_path()
    assert e.kind == "path" and len(e.bz) == 4 and e.closed
    after = e.outline(0.01)
    assert abs(before[:, 0].max() - after[:, 0].max()) < 1e-9 and e.bbox() == (0, 0, 100, 50)
    c = Entity("circle", "Z_8_10", [(0, 0)], r=10)
    c.to_path()
    r = np.hypot(*c.outline(0.005).T)
    assert abs(r.min() - 10) < 0.01 and abs(r.max() - 10) < 0.01


def test_insert_delete_and_types():
    e = poly_path()
    i, t, d, pt = P.nearest(e.bz, True, 50, 1)
    assert i == 0 and d < 1.1
    j = P.split_segment(e.bz, True, i, t)
    assert j == 1 and len(e.bz) == 5 and abs(e.bz[1].p[1]) < 1e-9
    assert P.delete_nodes(e.bz, True, [1]) and len(e.bz) == 4
    assert not P.delete_nodes(e.bz, True, [0, 1])                # меньше 3 узлов нельзя
    P.set_segment_kind(e.bz, True, 0, "curve")
    assert e.bz[0].b is not None and e.bz[1].a is not None
    P.set_segment_kind(e.bz, True, 0, "line")
    assert e.bz[0].b is None


def test_split_curve_keeps_shape():
    nodes = [P.BNode((0, 0), b=(0, 50)), P.BNode((100, 0), a=(100, 50))]
    before = P.to_polyline_points(nodes, False, 0.01)
    k = P.split_segment(nodes, False, 0, 0.3)
    after = P.to_polyline_points(nodes, False, 0.01)
    # каждая точка новой кривой лежит на старой (в пределах допуска)
    a, b = before[:-1], before[1:]
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-12)
    for q in after[::7]:
        u = np.clip(((q - a) * ab).sum(1) / L2, 0, 1)
        assert np.min(np.hypot(*(a + u[:, None] * ab - q).T)) < 0.05
    assert nodes[k].t == P.SMOOTH


def test_handles_smooth_and_symmetric():
    nodes = [P.BNode((0, 0), b=(10, 0)), P.BNode((50, 0), a=(40, 0), b=(60, 0), t=P.SMOOTH), P.BNode((100, 0), a=(90, 0))]
    P.set_handle(nodes, 1, "b", (60, 10))
    va = np.array(nodes[1].a) - np.array(nodes[1].p)
    vb = np.array(nodes[1].b) - np.array(nodes[1].p)
    assert abs(va[0] * vb[1] - va[1] * vb[0]) < 1e-9 and abs(np.hypot(*va) - 10) < 1e-9     # длина сохранилась
    P.set_type(nodes, 1, P.SYM)
    assert abs(np.hypot(*(np.array(nodes[1].a) - nodes[1].p)) - np.hypot(*(np.array(nodes[1].b) - nodes[1].p))) < 1e-9


def test_slide_direction_and_reshape():
    e = poly_path()
    d = P.constraint_dir(e.bz, True, 1, (50, 3))            # узел (100,0): соседи — сегменты по X и по Y
    assert abs(abs(d[0]) - 1) < 1e-9
    d = P.constraint_dir(e.bz, True, 1, (2, 40))
    assert abs(abs(d[1]) - 1) < 1e-9
    nodes = [P.BNode((0, 0)), P.BNode((100, 0))]
    P.reshape_segment(nodes, False, 0, 0.5, (50, 30))
    mid = P.to_polyline_points(nodes, False, 0.01)
    assert abs(mid[:, 1].max() - 30) < 0.5


def test_break_close_reverse_move():
    e = poly_path()
    (op,) = P.break_at(e.bz, True, 2)
    assert len(op) == 5 and op[0].p == op[-1].p
    nodes = P.clone(e.bz)
    P.move_segment(nodes, True, 0, (0, 5))
    assert nodes[0].p[1] == 5 and nodes[1].p[1] == 5 and nodes[2].p[1] == 50
    P.reverse(nodes)
    assert nodes[0].p == (0, 50)


def test_path_in_sketch_roundtrip(tmp_path):
    from catnesting.formats.dxf_reader import read_dxf
    from catnesting.sketch.dxf import write_dxf
    sk = Sketch()
    e = sk.add(rect_entity(0, 0, 100, 50, "FK_16"))
    e.to_path()
    P.set_segment_kind(e.bz, True, 0, "curve")
    P.reshape_segment(e.bz, True, 0, 0.5, (50, -10))
    f = str(tmp_path / "p.dxf")
    write_dxf(sk, f)
    raw = read_dxf(f)
    assert len(raw.paths) == 1
    mv = sk.move([e.id], 10, 10)
    assert mv and mv[0].kind == "path" and abs(mv[0].bz[0].p[0] - 10) < 1e-9


def test_auto_smooth_creates_handles():
    nodes = [P.BNode((0, 0)), P.BNode((50, 20)), P.BNode((100, 0))]
    P.set_type(nodes, 1, P.SMOOTH, closed=False)
    assert nodes[1].a is not None and nodes[1].b is not None
    va = np.array(nodes[1].a) - nodes[1].p
    vb = np.array(nodes[1].b) - nodes[1].p
    assert abs(va[0] * vb[1] - va[1] * vb[0]) < 1e-9
