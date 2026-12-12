import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from catnesting.core.project import Project, SheetSettings  # noqa: E402
from catnesting.nesting.engine import nest, verify_result  # noqa: E402
from catnesting.projectio import load_project, save_project  # noqa: E402
from test_export import ROOT  # noqa: E402
from catnesting.importer import read_drawing  # noqa: E402


def _groups(qty=3):
    pr = Project()
    for f in sorted(os.listdir(os.path.join(ROOT, "samples")))[:3]:
        if f.lower().endswith(".dxf"):
            pr.add_raw(read_drawing(os.path.join(ROOT, "samples", f)))
    gs = [g for _, g in pr.entries()]
    for g in gs:
        g.qty, g.rotation = qty, 3
    return pr, gs


def test_eff_gap_and_defaults():
    s = SheetSettings(cut_mode="saw", saw_kerf=3.0, gap=9)
    assert s.eff_gap == 3.0 or 3.0 <= s.eff_gap < 9
    assert Project().cut_mode == "mill"


def test_saw_nest_places_everything_with_kerf():
    pr, gs = _groups()
    s = SheetSettings(width=2000, height=1200, margin=10, gap=6, cut_mode="saw", saw_kerf=4, saw_depth=2)
    res = nest(gs, s)[0]
    assert getattr(res, "mode", "") == "saw"
    assert not res.unplaced
    assert all(sh.cuts for sh in res.sheets)
    v = verify_result(res)
    assert v["ok"]


def test_saw_roundtrip(tmp_path):
    pr, gs = _groups()
    pr.cut_mode, pr.saw_kerf, pr.saw_depth = "saw", 3.5, 4
    s = SheetSettings(width=2000, height=1200, cut_mode="saw", saw_kerf=3.5, saw_depth=4)
    p = str(tmp_path / "a.catn")
    save_project(p, pr, s, None)
    back = load_project(p)["project"]
    assert (back.cut_mode, back.saw_kerf, back.saw_depth) == ("saw", 3.5, 4)


def test_mill_bbox_candidate():
    pr, gs = _groups(qty=6)
    s = SheetSettings(width=2000, height=1200, margin=10, gap=6, variants=1, bbox_check=True)
    rs = nest(gs, s)
    box = [r for r in rs if r.strategy.startswith("габаритная")]
    assert box and box[0].mode == "mill" and not box[0].unplaced
    assert all(not sh.cuts for sh in box[0].sheets)
    assert verify_result(box[0])["ok"]
    assert not [r for r in nest(gs, SheetSettings(width=2000, height=1200, margin=10, gap=6, variants=1, bbox_check=False))
                if r.strategy.startswith("габаритная")]
