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
