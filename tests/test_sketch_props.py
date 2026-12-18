import math

from catnesting.sketch import props as P
from catnesting.sketch.model import Entity, Sketch


def _rect_sk():
    sk = Sketch()
    e = sk.add(Entity("poly", "0", [(10, 20), (110, 20), (110, 80), (10, 80)], closed=True, bulges=[0, 0, 0, 0]))
    return sk, {e.id}


def test_anchor_and_position():
    sk, ids = _rect_sk()
    box = P.sel_box(sk, ids)
    assert P.anchor_point(box, "tl") == (10, 80) and P.anchor_point(box, "c") == (60, 50) and P.anchor_point(box, "br") == (110, 20)
    P.set_position(sk, ids, "c", 0, 0)
    assert P.sel_box(sk, ids) == (-50, -30, 50, 30)
    P.set_position(sk, ids, "bl", x=5)
    b = P.sel_box(sk, ids)
    assert abs(b[0] - 5) < 1e-9 and abs(b[1] + 30) < 1e-9


def test_size_about_anchor_and_lock():
    sk, ids = _rect_sk()
    b = P.set_size(sk, ids, "bl", w=200, lock=True)         # 100×60 → 200×120, левый нижний на месте
    assert abs(b[0] - 10) < 1e-6 and abs(b[1] - 20) < 1e-6 and abs(b[2] - 210) < 1e-6 and abs(b[3] - 140) < 1e-6
    b = P.set_size(sk, ids, "c", h=60)                       # без замка — только высота, вокруг центра
    assert abs((b[2] - b[0]) - 200) < 1e-6 and abs((b[3] - b[1]) - 60) < 1e-6
    assert abs((b[0] + b[2]) / 2 - 110) < 1e-6


def test_scale_percent_and_rotate():
    sk, ids = _rect_sk()
    b = P.scale_percent(sk, ids, "c", 50)
    assert abs((b[2] - b[0]) - 50) < 1e-6 and abs((b[3] - b[1]) - 30) < 1e-6
    b = P.rotate(sk, ids, "c", 90)
    assert abs((b[2] - b[0]) - 30) < 1e-6 and abs((b[3] - b[1]) - 50) < 1e-6
    assert P.snap_angle(37, 15) == 30 and P.snap_angle(38, 15) == 45 and P.snap_angle(37, 0) == 37
    b0 = P.sel_box(sk, ids)
    b1 = P.rotate(sk, ids, "c", 7, step=15, multiple=True)     # 7° → ближайшее кратное 0° → без изменений
    assert b0 == b1


def test_nudge():
    sk, ids = _rect_sk()
    P.nudge(sk, ids, 1, 0, 2.0, 10)
    assert abs(P.sel_box(sk, ids)[0] - 30) < 1e-9
    P.nudge(sk, ids, 0, -1, 2.0, 0.1)
    assert abs(P.sel_box(sk, ids)[1] - 19.8) < 1e-9
