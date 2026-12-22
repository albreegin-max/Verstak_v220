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


def test_boolean_diff_hole_is_one_object_and_empty_keeps_sources():
    from catnesting.sketch.model import Entity, Sketch

    def rect(x0, y0, x1, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    sk = Sketch("t")
    a = sk.add(Entity("poly", "FK_16", rect(0, 0, 100, 100), [0] * 4, True), snap=False)
    b = sk.add(Entity("poly", "FK_16", rect(20, 20, 80, 80), [0] * 4, True), snap=False)
    n, _ = sk.boolean("diff", [b.id, a.id])                    # из малого вычли большой — пусто: исходные целы
    assert n == 0 and len(sk.entities) == 2
    n, _ = sk.boolean("diff", [a.id, b.id])
    assert n == 2 and len({e.group for e in sk.entities}) == 1 and sk.entities[0].group != 0


def test_boolean_pair_first_cuts_second_and_stays():
    from catnesting.sketch.model import Entity, Sketch

    def rect(x0, y0, x1, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    sk = Sketch("t")
    big = sk.add(Entity("poly", "FK_16", rect(0, 0, 100, 100), [0] * 4, True), snap=False)
    hole = sk.add(Entity("poly", "FK_16", rect(20, 20, 80, 80), [0] * 4, True), snap=False)
    n, msg, new = sk.boolean_pair("diff", {hole.id}, {big.id})       # первый (малый) вырезает из второго (большого)
    assert n == 2 and len(new) == 2
    assert sk.get(hole.id) is not None and sk.get(big.id) is None     # первый остался, второй заменён
    assert len({sk.get(i).group for i in new}) == 1                   # деталь с дырой — один объект
    n2, _msg, _ = sk.boolean_pair("diff", {sk.get(next(iter(new))).id}, {hole.id})
    assert n2 >= 0
    # первый шире второго — вырезать нечего, ничего не пропадает
    sk2 = Sketch("t")
    a = sk2.add(Entity("poly", "FK_16", rect(0, 0, 100, 100), [0] * 4, True), snap=False)
    b = sk2.add(Entity("poly", "FK_16", rect(20, 20, 80, 80), [0] * 4, True), snap=False)
    n, _m, _ = sk2.boolean_pair("diff", {a.id}, {b.id})
    assert n == 0 and len(sk2.entities) == 2
    # объединение: второй становится суммой
    sk3 = Sketch("t")
    a = sk3.add(Entity("poly", "FK_16", rect(0, 0, 60, 60), [0] * 4, True), snap=False)
    b = sk3.add(Entity("poly", "FK_16", rect(40, 0, 100, 60), [0] * 4, True), snap=False)
    n, _m, new = sk3.boolean_pair("union", {a.id}, {b.id})
    assert n == 1 and sk3.get(a.id) is not None and abs(sk3.get(next(iter(new))).bbox()[2] - 100) < 1e-6


def test_union_of_nested_objects_is_one_hollow_object():
    from catnesting.sketch.model import Entity, Sketch

    def rect(x0, y0, x1, y1):
        return Entity(kind="poly", pts=[(x0, y0), (x1, y0), (x1, y1), (x0, y1)], bulges=[0] * 4, closed=True)
    sk = Sketch()
    sk.add(rect(0, 0, 100, 80))
    sk.add(rect(30, 20, 70, 60))
    n, _msg = sk.boolean("union", {e.id for e in sk.entities})
    assert n == 2 and len(sk.entities) == 2 and sk.entities[0].group == sk.entities[1].group != 0     # рамка с дырой — один объект
    sk2 = Sketch()                                                                                   # частичное перекрытие — обычная сумма
    sk2.add(rect(0, 0, 50, 50))
    sk2.add(rect(30, 30, 80, 80))
    n2, _ = sk2.boolean("union", {e.id for e in sk2.entities})
    assert n2 == 1 and len(sk2.entities) == 1


def test_weld_keeps_only_outer_contour():
    from catnesting.sketch.model import Sketch, rect_entity
    sk = Sketch()
    a = sk.add(rect_entity(0, 0, 100, 100))
    b = sk.add(rect_entity(20, 20, 40, 40))           # внутри
    n, msg, new = sk.weld({a.id, b.id})
    assert n == 1 and len(sk.entities) == 1
    assert sk.entities[0].group == 0
    bx = sk.entities[0].bbox()
    assert abs(bx[2] - 100) < 1e-6 and abs(bx[3] - 100) < 1e-6


def test_weld_overlap_and_group_with_hole():
    from catnesting.sketch.model import Sketch, rect_entity
    sk = Sketch()
    a = sk.add(rect_entity(0, 0, 50, 50))
    b = sk.add(rect_entity(30, 10, 80, 60))
    n, _, new = sk.weld({a.id, b.id})
    assert n == 1
    # деталь с дырой (группа) сохраняет свою дыру, как в Corel
    sk2 = Sketch()
    o = sk2.add(rect_entity(0, 0, 100, 100))
    h = sk2.add(rect_entity(30, 30, 60, 60))
    sk2.combine_objects({o.id, h.id})
    n, _, _ = sk2.weld({o.id})
    assert n == 2 and len(sk2.entities) == 2


def test_weld_two_rings_keeps_holes_and_union_outline():
    from catnesting.sketch.model import Sketch, Entity
    sk = Sketch()
    ids = []
    for cx in (0.0, 50.0):
        o = sk.add(Entity("circle", "0", [(cx, 0.0)], r=30.0))
        h = sk.add(Entity("circle", "0", [(cx, 0.0)], r=20.0))
        sk.combine_objects({o.id, h.id})
        ids += [o.id, h.id]
    n, _, new = sk.weld(set(ids))
    assert n == 3                                 # общий внешний контур + две дыры
    assert len({e.group for e in sk.entities}) == 1 and sk.entities[0].group != 0
