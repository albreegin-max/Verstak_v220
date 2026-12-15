import math

import numpy as np

from catnesting.formats.dxf_reader import read_dxf
from catnesting.sketch.dxf import write_dxf
from catnesting.sketch.model import (Entity, Sketch, arc_three_points, op_layer_name, rect_entity, slot_entity)


def test_layer_names_roundtrip():
    from catnesting.core.layers import parse_layer
    assert parse_layer(op_layer_name("drill", diameter=8, depth=12)).diameter == 8
    assert parse_layer(op_layer_name("pocket", depth=7)).depth == 7
    assert parse_layer(op_layer_name("panel", thickness=18)).thickness == 18


def test_undo_redo_and_delete():
    sk = Sketch()
    a = sk.add(rect_entity(0, 0, 100, 50))
    sk.add(Entity("circle", "Z_8_10", [(10, 10)], r=4))
    assert len(sk.entities) == 2
    sk.delete([a.id])
    assert len(sk.entities) == 1
    assert sk.undo() and len(sk.entities) == 2
    assert sk.redo() and len(sk.entities) == 1


def test_move_mirror_array_keep_geometry():
    sk = Sketch()
    r = sk.add(rect_entity(0, 0, 100, 50))
    sk.move([r.id], 10, 20)
    assert sk.get(r.id).bbox() == (10, 20, 110, 70)
    new = sk.mirror([r.id], (0, 0), (0, 1))
    assert len(new) == 1 and abs(new[0].bbox()[0] + 110) < 1e-6
    assert len(sk.array_linear([r.id], 200, 0, 3)) == 2


def test_arc_three_points_and_mirror():
    e = arc_three_points((10, 0), (0, 10), (-10, 0))
    assert e and abs(e.r - 10) < 1e-6
    sk = Sketch()
    a = sk.add(e)
    m = sk.mirror([a.id], (0, 0), (1, 0), copy_=False)[0]
    pts = m.outline(0.01)
    assert pts[:, 1].max() < 1e-6 and pts[:, 1].min() < -9.9      # дуга перевернулась вниз


def test_slot_and_join():
    s = slot_entity((0, 0), (100, 0), 8)
    x0, y0, x1, y1 = s.bbox()
    assert abs(x1 - x0 - 108) < 0.2 and abs(y1 - y0 - 8) < 0.1
    sk = Sketch()
    for a, b in (((0, 0), (10, 0)), ((10, 0), (10, 10)), ((10, 10), (0, 10)), ((0, 10), (0, 0))):
        sk.add(Entity("line", "FK_16", [a, b]))
    assert sk.problems()
    assert sk.join_open() == 1
    assert len(sk.entities) == 1 and sk.entities[0].closed
    assert not [p for p in sk.problems() if "Разомкнутые" in p]


def test_dxf_roundtrip_and_to_raw(tmp_path):
    sk = Sketch()
    sk.add(rect_entity(0, 0, 200, 100, "FK_16"))
    sk.add(Entity("circle", "Z_8_10", [(50, 50)], r=4))
    sk.add(slot_entity((100, 30), (150, 30), 6, "NZ_8"))
    f = str(tmp_path / "s.dxf")
    write_dxf(sk, f)
    raw = read_dxf(f)
    assert {p.layer for p in raw.paths} == {"FK_16", "Z_8_10", "NZ_8"}
    sk2 = Sketch.from_raw(raw)
    assert len(sk2.entities) == 3
    from catnesting.core.assemble import build_parts
    res = build_parts(sk.to_raw())
    assert res.groups and abs(res.groups[0].width - 200) < 0.1
