import numpy as np
from catnesting.cam.toolpath import CamSettings, contour_moves, tab_zones


def _rect(w=200.0, h=100.0):
    return np.array([[0, 0], [w, 0], [w, h], [0, h]], float)


def test_tab_zones_spacing():
    z = tab_zones(600.0, 4, 6.0)
    assert len(z) == 4 and abs(z[0][1] - z[0][0] - 6.0) < 1e-9
    assert tab_zones(600.0, 0, 6.0) == []
    assert len(tab_zones(30.0, 4, 6.0)) == 1          # малый контур — перемычек не больше, чем помещается


def test_tabs_lift_on_final_passes_only():
    cs = CamSettings(thickness=16.0, overcut=0.2, max_step=10.0, last_pass=1.0, tab_n=4, tab_w=6.0, tab_h=3.0, ramp=False, arcs=False)
    mv = contour_moves([(_rect(), True)], cs)
    zs = [m.z for m in mv if m.kind == "feed" and m.z is not None]
    z_top = -(16.0 - 3.0)
    assert any(abs(z - z_top) < 1e-9 for z in zs)       # подъём на верх перемычки
    assert min(zs) <= -16.0 + 1e-9                      # а в остальных местах — на полную глубину
    # на каждой перемычке: подъём → ход по XY → спуск
    lifts = sum(1 for a, b in zip(zs, zs[1:]) if abs(a - z_top) < 1e-9 and b < z_top - 1e-9)
    assert lifts >= 4


def test_no_tabs_by_default():
    cs = CamSettings(thickness=16.0, ramp=False, arcs=False)
    mv = contour_moves([(_rect(), True)], cs)
    zs = {m.z for m in mv if m.kind == "feed" and m.z is not None}
    assert all(z <= -0.0 for z in zs) and -13.0 not in zs


def test_tabs_with_ramp_entry_and_arcs():
    cs = CamSettings(thickness=18.0, overcut=0.2, max_step=10.0, last_pass=1.0, tab_n=3, tab_w=8.0, tab_h=4.0, ramp=True, ramp_angle=30.0, arcs=True)
    a = np.linspace(0, 2 * np.pi, 120, endpoint=False)
    circ = np.c_[100 * np.cos(a), 100 * np.sin(a)]
    mv = contour_moves([(circ, True)], cs)
    zs = [m.z for m in mv if m.kind in ("feed",) and m.z is not None]
    assert any(abs(z - -(18.0 - 4.0)) < 1e-9 for z in zs)
    xy = [(m.x, m.y) for m in mv if m.x is not None]
    assert all(np.isfinite(v) for p in xy for v in p)
