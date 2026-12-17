from types import SimpleNamespace as NS
import numpy as np
from catnesting.cam.dragsnap import part_boxes, snap_move, find_place, is_outside, union_box


def L(part, kind, x0, y0, x1, y1):
    return NS(part=part, kind=kind, pts=np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float))


def test_boxes_and_outside():
    b = part_boxes([L(0, "outer", 10, 10, 110, 60), L(0, "inner", 20, 20, 30, 30), L(1, "outer", 200, 0, 300, 50)])
    assert b[0] == (10, 10, 110, 60) and b[1] == (200, 0, 300, 50)
    assert not is_outside(b[0], 1000, 1000) and is_outside((-1, 0, 5, 5), 1000, 1000) and is_outside((0, 0, 1001, 5), 1000, 1000)
    assert union_box([b[0], b[1]]) == (10, 0, 300, 60)


def test_snap_edge_and_neighbor():
    box = (100, 100, 200, 160)
    # у левого края: x0 = 100+dx → хотим gap=6 при dx=-91 (на 3 мм мимо)
    dx, dy, g = snap_move(box, [], 1000, 800, 6, -91, 0, 8)
    assert abs(100 + dx - 6) < 1e-9 and ("v", 6) in g
    # далеко от края — свободно
    dx, dy, g = snap_move(box, [], 1000, 800, 6, -60, 0, 8)
    assert dx == -60 and not g
    # сосед справа: вплотную с зазором
    other = (300, 100, 400, 160)
    dx, dy, g = snap_move(box, [other], 1000, 800, 6, 91, 0, 8)
    assert abs(200 + dx - (300 - 6)) < 1e-9
    # вынесли за край на 20 мм — не липнет (деталь «выпала»)
    dx, dy, g = snap_move(box, [], 1000, 800, 6, -120, 0, 8)
    assert dx == -120


def test_find_place():
    box = (-50, 100, 50, 160)
    others = [(0, 0, 400, 800)]
    r = find_place(box, others, 1000, 800, 6)
    assert r is not None
    nb = (box[0] + r[0], box[1] + r[1], box[2] + r[0], box[3] + r[1])
    assert nb[0] >= 400 + 6 - 1e-9 and nb[2] <= 994 + 1e-9
    assert find_place(box, [(0, 0, 1000, 800)], 1000, 800, 6) is None
    assert find_place((0, 0, 2000, 10), [], 1000, 800, 6) is None
