import math

import numpy as np

from catnesting.cam.autoplan import AutoRules, build_paths, plan
from catnesting.cam.paths import Loop
from catnesting.cam.tools import Tool


def _rect(x, y, w, h):
    return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], float)


def _circle(cx, cy, d, n=64):
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return np.c_[cx + d / 2 * np.cos(a), cy + d / 2 * np.sin(a)]


TOOLS = [Tool(name="Ф8", diameter=8.0, number=1, cut_length=25.0), Tool(name="Ф6", diameter=6.0, number=2, cut_length=25.0),
         Tool(name="Ф3", diameter=3.0, number=3, cut_length=25.0), Tool(name="Ф5", diameter=5.0, number=4, cut_length=25.0)]


def _loops():
    return [Loop(0, 0, "outer", _rect(0, 0, 400, 300), "Деталь", "CUT_OUTER", part=0),
            Loop(1, 0, "inner", _rect(100, 100, 100, 60), "Деталь", "CUT_INNER", part=0),
            Loop(2, 0, "drill", _circle(50, 50, 5.0), "Деталь", "Z_5_12", 12.0, 5.0, 0),
            Loop(3, 0, "pocket", _rect(250, 100, 80, 12), "Деталь", "NZ_8", 8.0, 0.0, 0)]


def test_order_and_tools():
    steps, skipped = plan(_loops(), AutoRules(outer_tool=1, inner_tool=1, pocket_tool=2), TOOLS, 16.0)
    assert not skipped
    assert [s.stage for s in steps] == ["drill", "pocket", "inner", "outer"]
    by = {s.stage: s for s in steps}
    assert by["drill"].op == "drill" and by["drill"].tool.diameter == 5.0          # по диаметру отверстия
    assert by["pocket"].op == "pocket" and by["pocket"].tool.number == 2
    assert by["inner"].side == "in" and by["inner"].tool.number == 1
    assert by["outer"].side == "out" and by["outer"].tabs == 4


def test_fallback_to_smaller_tool_and_skip():
    narrow = Loop(5, 0, "pocket", _rect(0, 0, 70, 7.0), "Д", "NZ_5", 5.0, 0.0, 0)
    steps, skipped = plan([narrow], AutoRules(pocket_tool=1), TOOLS, 16.0)
    assert steps and steps[0].tool.diameter < 7.0                      # Ø8 не лезет — взяли поменьше
    tiny = Loop(6, 0, "pocket", _rect(0, 0, 70, 2.0), "Д", "NZ_5", 5.0, 0.0, 0)
    steps, skipped = plan([tiny], AutoRules(pocket_tool=1), TOOLS, 16.0)
    assert not steps and skipped


def test_switches_and_existing_paths():
    r = AutoRules(do_outer=False, do_pocket=False, tabs=0)
    steps, _ = plan(_loops(), r, TOOLS, 16.0)
    assert {s.stage for s in steps} == {"drill", "inner"}
    steps, _ = plan(_loops(), AutoRules(), TOOLS, 16.0, have={0, 1, 2, 3})
    assert steps == []                                                  # уже есть — не трогаем
    steps, _ = plan(_loops(), AutoRules(replace=True), TOOLS, 16.0, have={0, 1, 2, 3})
    assert len(steps) == 4


def test_build_paths_with_tabs_makes_program():
    from catnesting.cam.post import Post
    steps, _ = plan(_loops(), AutoRules(outer_tool=1, inner_tool=1), TOOLS, 16.0)
    paths = build_paths(steps, AutoRules(), 16.0)
    outer = next(p for p in paths if p.op == "cut" and p.loop.kind == "outer")
    assert outer.tabs == 4
    cs = outer.cam_settings()
    assert cs.tab_n == 4
    assert all(p.contour() is not None or p.center_drill for p in paths)
