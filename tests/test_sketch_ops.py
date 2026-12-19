import numpy as np
from catnesting.sketch.ops import calc, slot_width, slot_along, offset_poly
from catnesting.sketch.boolean import signed_area


def test_calc():
    assert calc("50", 10) == 50 and calc("+5", 10) == 15 and calc("*2", 10) == 20 and calc("/4", 10) == 2.5
    assert calc("-5", 10) == -5 and calc("- 5", 10) == 5 and calc("-=3", 10) == 7
    assert abs(calc("100/3+2", 0) - 35.3333333) < 1e-5 and calc("abc", 1) is None and calc("1/0", 1) is None
    assert calc("12,5", 0) == 12.5


def test_slot_width():
    assert slot_width("flat", 8, 5) == 8
    assert abs(slot_width("v", 0, 4, 90) - 8) < 1e-9
    assert slot_width("ball", 8, 2) < 8 and slot_width("ball", 8, 10) == 8


def test_slot_along_bend():
    reg = slot_along([(0, 0), (100, 0), (100, 50)], 8)
    area = sum(signed_area(l) for l in reg)
    assert 8 * 150 < area < 8 * 150 + 80 and len(reg) == 1


def test_offset():
    sq = np.array([(0, 0), (100, 0), (100, 100), (0, 100)], float)
    a = offset_poly(sq, 5, False)
    assert abs(abs(signed_area(a)) - 110 * 110) < 1e-6
    b = offset_poly(sq, 5, True)
    assert abs(signed_area(b)) < 110 * 110 and abs(signed_area(b)) > 100 * 100
    assert abs(abs(signed_area(offset_poly(sq, -10, False))) - 80 * 80) < 1e-6
    assert offset_poly(sq, -60, False) is None


def test_resize_and_region():
    from catnesting.sketch.model import Sketch, Entity, rect_entity
    sk = Sketch()
    c = sk.add(Entity("circle", "FK_16", [(0, 0)], r=10))
    r = sk.add(rect_entity(0, 0, 10, 10))
    sk.resize({c.id}, 2, 2, 0, 0)
    assert abs(sk.get(c.id).r - 20) < 1e-9
    sk.resize({c.id, r.id}, 2, 1, 0, 0)
    assert sk.get(c.id).kind == "path" and len(sk.get(c.id).bz) == 4 and abs(sk.get(c.id).bbox()[2] - 40) < 0.1
    assert abs(sk.get(r.id).bbox()[2] - 20) < 1e-9
    ids = sk.add_region(slot_along([(0, 0), (50, 0)], 8), "NZ_5", tool="v90")
    assert sk.get(ids[0]).tool == "v90" and "NZ_5" in sk.layers
