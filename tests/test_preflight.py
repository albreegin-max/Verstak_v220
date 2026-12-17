import numpy as np
from catnesting.cam.paths import Loop, default_path
from catnesting.cam.tools import Tool
from catnesting.cam.machine import Machine
from catnesting.cam.preflight import check, problem_set


def _loop(x0, y0, w, h, kind="outer", part=0, id=0):
    return Loop(id, 0, kind, np.array([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]], float), "д", part=part)


def _path(loop, **kw):
    return default_path(loop, Tool(), thickness=16, **kw)


def test_clean():
    m = Machine(table_x=2800, table_y=2100)
    assert check([_path(_loop(100, 100, 300, 200))], m, 2100, 2800) == []


def test_out_of_field_and_duplicate_and_depth():
    m = Machine(orientation="v", table_x=1000, table_y=1000)
    L = _loop(1500, 1500, 300, 200)
    a, b = _path(L), _path(L)
    b.depth_value = 30
    iss = check([a, b], m, 2100, 2800)
    t = " ".join(i.text for i in iss)
    assert "рабочее поле" in t and "Дублирует" in t and "больше толщины" in t
    assert problem_set(iss) == {0, 1}


def test_tool_number_conflict_and_empty():
    L1, L2 = _loop(0, 0, 100, 100, id=0), _loop(200, 0, 100, 100, id=1)
    a, b = _path(L1), _path(L2)
    b.tool = Tool(name="Другая", diameter=6.0, number=a.tool.number)
    assert any("Один номер" in i.text for i in check([a, b]))
    a.enabled = b.enabled = False
    assert check([a, b])[0].k == -1


def test_safe_height_vs_thickness():
    m = Machine(table_x=2800, table_y=2100, home_z=10)
    p = default_path(_loop(100, 100, 300, 200), Tool(), thickness=16)
    assert any("безопасной высоты" in i.text for i in check([p], m, 2100, 2800))
    m.home_z = 50
    assert not any("безопасной высоты" in i.text for i in check([p], m, 2100, 2800))
