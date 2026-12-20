import numpy as np

from catnesting.cam.paths import Loop, default_path
from catnesting.cam.profile_dxf import profile_from_dxf, profile_from_polylines
from catnesting.cam.solid import build_solid
from catnesting.cam.tools import Tool
from catnesting.sketch.dxf import write_dxf
from catnesting.sketch.model import Entity, Sketch


def test_fold_and_normalize():
    # V с обеих сторон оси, кончик на Y=5 → кончик в 0, ρ = |x|
    pr = profile_from_polylines([[(-4, 9), (0, 5), (4, 9)]])
    assert pr[0][1] == 4.0 or min(h for _r, h in pr) == 0.0
    assert max(r for r, _h in pr) == 4.0 and max(h for _r, h in pr) == 4.0


def test_tool_profile_h_and_steps():
    t = Tool(kind="custom", diameter=8, profile=[[0, 0], [4, 4]])        # 90° V
    assert abs(float(t.profile_h(2.0)) - 2.0) < 0.02 and np.isinf(float(t.profile_h(5.0)))
    assert abs(t.cut_len_calc - 4.0) < 1e-9
    st = t.profile_steps(8)
    assert st and all(st[i][1] <= st[i + 1][1] + 1e-9 for i in range(len(st) - 1)) and abs(st[-1][1] - 4.0) < 0.02
    t2 = Tool.from_dict(__import__("dataclasses").asdict(t))
    assert t2.kind == "custom" and t2.profile == [[0, 0], [4, 4]]


def test_import_dxf_and_solid(tmp_path):
    sk = Sketch()
    sk.add(Entity("poly", "0", [(0, 0), (3, 0), (3, 2), (5, 4)], [0, 0, 0, 0], False))   # ступенька и скос
    f = str(tmp_path / "prof.dxf")
    write_dxf(sk, f)
    pr = profile_from_dxf(f)
    assert pr[0] == [0.0, 0.0] and max(r for r, _ in pr) == 5.0
    t = Tool(kind="custom", diameter=10, profile=pr, step_z=10.0)
    L = Loop(0, 0, "outer", np.array([[50, 50], [150, 50], [150, 150], [50, 150]], float), "д", part=0)
    p = default_path(L, t, 16.0, op="cut", side="out", depth=3.0, single_pass=True)
    sol = build_solid(200, 200, 16.0, [p])
    assert sol.relief is not None and sol.relief.H.min() < 16.0 - 0.5
