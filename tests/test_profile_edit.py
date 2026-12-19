import math

from catnesting.cam import profile_edit as pe
from catnesting.cam.tools import Tool


def test_flatten_lines_and_tip():
    pr = pe.flatten([[0, 2, 0], [5, 2, 0], [5, 8, 0]])
    assert pr[0] == [0.0, 0.0] and pr[-1] == [5.0, 6.0]


def test_flatten_adds_axis_point():
    pr = pe.flatten([[1, 0, 0], [4, 3, 0]])
    assert pr[0][0] == 0.0 and len(pr) == 3


def test_arc_radius_and_endpoints():
    pr = pe.flatten([[0, 0, 0], [4, 0, 0], [8, 4, 4]])       # четверть окружности R=4
    assert pr[-1] == [8.0, 4.0]
    arc = [p for p in pr if p[0] > 4.0 + 1e-6]
    # центр дуги на (4, 4) (слева по ходу) либо (8, 0) — проверим, что точки равноудалены от какого-то центра
    best = min((abs(max(math.hypot(p[0] - c[0], p[1] - c[1]) for p in arc) - min(math.hypot(p[0] - c[0], p[1] - c[1]) for p in arc)), c) for c in ((4, 4), (8, 0)))
    assert best[0] < 0.05 and len(arc) >= 3


def test_validate_errors():
    assert pe.validate([[0, 0, 0]], 10, 10)[0][0] == "err"
    errs = [lv for lv, _t in pe.validate([[0, 0, 0], [6, 0, 0]], 10, 10)]
    assert "err" in errs                                       # ρ=6 > D/2=5
    cross = [[0, 0, 0], [4, 4, 0], [4, 0, 0], [0, 4, 0]]
    assert any(lv == "err" and "пересека" in t for lv, t in pe.validate(cross, 10, 10))
    assert not [1 for lv, _t in pe.validate(pe.default_nodes(10, 8), 10, 8) if lv == "err"]


def test_silhouette_symmetric_and_tool_fields():
    pr = pe.flatten(pe.default_nodes(10, 8))
    sil = pe.silhouette(pr, 8, 6, 40)
    xs = sorted(round(x, 6) for x, _ in sil)
    assert abs(xs[0] + xs[-1]) < 1e-9 and max(y for _x, y in sil) == 40
    t = Tool(kind="custom", profile=pr, profile_src=pe.default_nodes(10, 8), shank_d=6, total_len=40)
    t2 = Tool.from_dict(t.__dict__ | {})
    assert t2.profile_src == t.profile_src and t2.shank_d == 6
