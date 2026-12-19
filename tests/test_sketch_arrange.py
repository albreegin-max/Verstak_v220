from catnesting.sketch import arrange as A
from catnesting.sketch.model import Sketch, rect_entity


def _mk():
    sk = Sketch()
    a = sk.add(rect_entity(0, 0, 10, 10))
    b = sk.add(rect_entity(30, 5, 50, 25))
    c = sk.add(rect_entity(100, -5, 105, 0))
    return sk, a, b, c


def test_align_and_undo():
    sk, a, b, c = _mk()
    ids = {a.id, b.id, c.id}
    A.align(sk, ids, "left")
    assert all(abs(sk.get(i).bbox()[0] - 0) < 1e-9 for i in ids)
    assert sk.undo() and abs(sk.get(c.id).bbox()[0] - 100) < 1e-9
    A.align(sk, ids, "top", ref="active", active_id=b.id)
    assert all(abs(sk.get(i).bbox()[3] - 25) < 1e-9 for i in ids)


def test_distribute():
    sk, a, b, c = _mk()
    ids = {a.id, b.id, c.id}
    A.distribute(sk, ids, "x", "gap")
    g1 = sk.get(b.id).bbox()[0] - sk.get(a.id).bbox()[2]
    g2 = sk.get(c.id).bbox()[0] - sk.get(b.id).bbox()[2]
    assert abs(g1 - g2) < 1e-9
    A.distribute(sk, ids, "x", "fixed", gap=5)
    assert abs(sk.get(b.id).bbox()[0] - sk.get(a.id).bbox()[2] - 5) < 1e-9
    A.distribute(sk, ids, "x", "zone", zone=(0, 0, 200, 50))
    assert abs(sk.get(a.id).bbox()[0]) < 1e-9 and abs(sk.get(c.id).bbox()[2] - 200) < 1e-9
