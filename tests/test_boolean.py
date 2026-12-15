import numpy as np

from catnesting.sketch.boolean import ccw, combine, region_area


def rect(x0, y0, x1, y1):
    return ccw(np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float))


def circle(cx, cy, r, n=180):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.c_[cx + r * np.cos(a), cy + r * np.sin(a)]


def test_union_overlapping_rects():
    r = combine("union", [rect(0, 0, 100, 100)], [rect(50, 50, 150, 150)])
    assert len(r) == 1 and abs(region_area(r) - (10000 + 10000 - 2500)) < 1e-3


def test_intersection_and_difference():
    A, B = [rect(0, 0, 100, 100)], [rect(50, 50, 150, 150)]
    assert abs(region_area(combine("inter", A, B)) - 2500) < 1e-3
    assert abs(region_area(combine("diff", A, B)) - 7500) < 1e-3


def test_difference_makes_hole_when_inside():
    r = combine("diff", [rect(0, 0, 100, 100)], [rect(40, 40, 60, 60)])
    assert len(r) == 2 and abs(region_area(r) - (10000 - 400)) < 1e-3


def test_union_touching_shares_edge_and_disjoint():
    r = combine("union", [rect(0, 0, 100, 100)], [rect(100, 0, 200, 100)])
    assert len(r) == 1 and abs(region_area(r) - 20000) < 1e-3 and len(r[0]) == 4
    r = combine("union", [rect(0, 0, 10, 10)], [rect(50, 50, 60, 60)])
    assert len(r) == 2


def test_circle_minus_rect_slot():
    c = circle(0, 0, 50)
    r = combine("diff", [c], [rect(-60, -5, 60, 5)])
    assert len(r) == 2 and abs(region_area(r) - (np.pi * 2500 - 100 * 10)) < 25
