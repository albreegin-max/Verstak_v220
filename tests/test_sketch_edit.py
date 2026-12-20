from catnesting.sketch import path as bz
from catnesting.sketch.model import Entity, Sketch, rect_entity


def _ids(sk):
    return [e.id for e in sk.entities]


def test_ellipse_has_four_nodes():
    sk = Sketch()
    c = sk.add(Entity("circle", "FK_16", [(0, 0)], r=10))
    sk.resize({c.id}, 3, 1, 0, 0)
    e = sk.get(c.id)
    assert e.kind == "path" and len(e.bz) == 4
    x0, y0, x1, y1 = e.bbox()
    assert abs((x1 - x0) - 60) < 0.1 and abs((y1 - y0) - 20) < 0.1


def test_reorder():
    sk = Sketch()
    a, b, c = (sk.add(rect_entity(i, 0, i + 1, 1)) for i in range(3))
    sk.reorder({a.id}, "front")
    assert _ids(sk) == [b.id, c.id, a.id]
    sk.reorder({a.id}, "backward")
    assert _ids(sk) == [b.id, a.id, c.id]
    sk.reorder({c.id}, "back")
    assert _ids(sk) == [c.id, b.id, a.id]
    sk.reorder({c.id}, "forward")
    assert _ids(sk) == [b.id, c.id, a.id]


def test_close_selected_join_and_close():
    sk = Sketch()
    l1 = sk.add(Entity("line", "FK_16", [(0, 0), (10, 0)]))
    l2 = sk.add(Entity("line", "FK_16", [(10.2, 0), (10, 10)]))
    l3 = sk.add(Entity("line", "FK_16", [(10, 10.1), (0, 0.1)]))
    j, c, bad, ids = sk.close_selected({l1.id, l2.id, l3.id}, tol=0.5)
    assert j == 1 and len(sk.entities) == 1 and sk.entities[0].is_closed()
    # одиночная разомкнутая полилиния просто замыкается
    sk2 = Sketch()
    p = sk2.add(Entity("poly", "FK_16", [(0, 0), (10, 0), (10, 10)], [0, 0, 0], False))
    j, c, bad, ids = sk2.close_selected({p.id})
    assert c == 1 and sk2.get(p.id).closed
    # отрезок замкнуть нельзя
    sk3 = Sketch()
    l = sk3.add(Entity("line", "FK_16", [(0, 0), (1, 0)]))
    assert sk3.close_selected({l.id})[2] == 1


def test_delete_segment():
    sk = Sketch()
    r = sk.add(rect_entity(0, 0, 10, 10))
    r.to_path()
    parts = bz.delete_segment(r.bz, True, 1)
    assert len(parts) == 1 and len(parts[0]) == 4
    parts = bz.delete_segment(r.bz, False, 1)
    assert [len(x) for x in parts] == [2, 2]


def test_resize_without_snapshot_keeps_history():
    sk = Sketch()
    r = sk.add(rect_entity(0, 0, 10, 10))
    n = len(sk._undo)
    sk.resize({r.id}, 2.0, 1.0, 0, 0, snap=False)
    assert len(sk._undo) == n
    b = sk.get(r.id).bbox()
    assert abs((b[2] - b[0]) - 20) < 1e-6 and abs((b[3] - b[1]) - 10) < 1e-6
    sk.resize({r.id}, 0.5, 1.0, 0, 0)
    assert len(sk._undo) == n + 1


def test_hidden_and_move_to_layer():
    sk = Sketch()
    a = sk.add(rect_entity(0, 0, 10, 10))
    b = sk.add(rect_entity(20, 0, 30, 10))
    assert len(sk.paths()) == 2
    assert sk.set_hidden({a.id}, True) == 1
    assert len(sk.paths()) == 1 and len(sk.paths(visible_only=False)) == 2
    sk.undo()
    assert not sk.get(a.id).hidden
    sk.layers.setdefault("L2", type(next(iter(sk.layers.values())))("L2"))
    assert sk.move_to_layer({b.id}, "L2") == 1 and sk.get(b.id).layer == "L2"
