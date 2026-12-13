import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from catnesting.cam.machine import Machine, load_machines, save_machine, delete_machine  # noqa: E402
from catnesting.core.layers import parse_layer  # noqa: E402


def test_layers():
    assert parse_layer("FK_16").thickness == 16
    z = parse_layer("Z_8_12")
    assert (z.kind, z.diameter, z.depth) == ("drill", 8, 12)
    assert parse_layer("DRILL_8_D16").kind == "drill" and parse_layer("DRILL_8_D16").depth == 16
    p = parse_layer("NZ_8")
    assert p.kind == "pocket" and p.depth == 8 and parse_layer("POCKET_D8").depth == 8
    assert parse_layer("CUT_INNER").kind == "cut_inner" and parse_layer("xyz").kind == "other"
    assert parse_layer("Z_5,5_10").diameter == 5.5


def test_presets_roundtrip(tmp_path):
    f = str(tmp_path)
    ms = load_machines(f)
    assert {m.name for m in ms} == {"KDT 2710", "Filato Optima", "Пильный центр"}
    m = Machine("Мой станок", "v", "tr", "table", 3000, 1500)
    save_machine(m, f)
    back = {x.name: x for x in load_machines(f)}
    assert back["Мой станок"].origin == "tr" and back["Мой станок"].z_ref == "table"
    assert delete_machine("Мой станок", f)
    assert "Мой станок" not in {x.name for x in load_machines(f)}


def test_machine_xy():
    h = Machine(origin="bl")
    assert h.to_machine_xy(100, 50, 2800, 2070) == (100, 50)
    assert Machine(origin="tr").to_machine_xy(100, 50, 2800, 2070) == (2700, 2020)
    assert Machine(origin="c").to_machine_xy(1400, 1035, 2800, 2070) == (0, 0)
    x, y = Machine(orientation="v").to_machine_xy(100, 50, 2800, 2070)
    assert (x, y) == (2070 - 50, 100)


def test_table_geometry():
    r, o, (ex, ey) = Machine(table_x=3000, table_y=1500).table_geometry(2800, 2070)
    assert r == (0, 0, 3000, 1500) and o == (0, 0) and ex == (1, 0) and ey == (0, 1)
    m = Machine(orientation="v", table_x=2100, table_y=2800)
    r, o, (ex, ey) = m.table_geometry(2800, 2070)
    assert o == (0, 2070)                       # начало станка = левый верхний угол листа
    assert m.to_machine_xy(*o, 2800, 2070) == (0, 0)
    assert ex == (0, -1) and ey == (1, 0)       # станочный X идёт вниз по листу, Y — вправо
    r, o, _ = Machine(origin="tr", table_x=3000, table_y=2200).table_geometry(2800, 2070)
    assert o == (2800, 2070) and r[2] == 2800 and r[3] == 2070


def test_sheet_fits():
    from catnesting.cam.machine import Machine
    m = Machine(name="t", orientation="v", table_x=2100, table_y=2800)
    assert m.sheet_fits(2800, 2070)          # лист повёрнут на 90°
    m.orientation = "h"
    assert not m.sheet_fits(2800, 2070)      # длинная сторона 2800 > стол по X 2100


def test_preview_geometry():
    from catnesting.cam import preview as pv
    for op, side in (("cut", "out"), ("cut", "in"), ("cut", "on"), ("pocket", ""), ("drill", "")):
        sc = pv.scene(op, side)
        assert len(sc["path"]) > 3 and sc["title"]
        x, y, a = pv.point_at(sc["path"], 0.37, sc["closed"])
        assert 0 <= x <= pv.W and 0 <= y <= pv.H
        assert pv.chevrons(sc["path"], closed=sc["closed"])
    out = pv.scene("cut", "out")["path"]
    inn = pv.scene("cut", "in")["path"]
    assert out[:, 0].max() > inn[:, 0].max()          # снаружи путь шире, чем внутри
