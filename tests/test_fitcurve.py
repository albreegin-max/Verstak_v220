import numpy as np
from catnesting.sketch.fitcurve import fit_polygon
from catnesting.sketch import path as bz
from catnesting.sketch.model import Sketch, Entity, rect_entity


def _dev(nodes, closed, ref):
    ref = np.asarray(ref, float)
    ref = np.vstack([ref, ref[:1]]) if closed else ref
    dense = np.vstack([np.linspace(a, b, 60) for a, b in zip(ref[:-1], ref[1:])])
    o = np.vstack([s.flatten(0.002) for s in bz.segments(nodes, closed)])
    return max(float(np.min(np.hypot(*(dense - p).T))) for p in o)


def test_circle_becomes_few_curves():
    t = np.linspace(0, 2 * np.pi, 600, endpoint=False)
    pts = np.c_[50 * np.cos(t), 50 * np.sin(t)]
    nodes = fit_polygon(pts, True)
    assert nodes is not None and len(nodes) <= 12
    assert _dev(nodes, True, pts) < 0.03


def test_rounded_rect_keeps_lines_and_arcs():
    pts = []
    for cx, cy, a0 in ((90, 40, -90), (10, 40, 0), (10, 10, 90), (90, 10, 180)):
        for a in np.radians(np.linspace(a0, a0 + 90, 40)):
            pts.append((cx + 10 * np.cos(a), cy + 10 * np.sin(a)))
    pts = np.array(pts)
    nodes = fit_polygon(pts, True)
    assert nodes is not None
    assert len(nodes) <= 20
    assert _dev(nodes, True, pts) < 0.03


def test_plain_polygon_stays_polygon():
    assert fit_polygon([(0, 0), (10, 0), (10, 10), (0, 10)], True) is None


def test_boolean_result_is_smooth_curve():
    sk = Sketch()
    a = sk.add(Entity("circle", "0", [(0.0, 0.0)], r=30.0))
    b = sk.add(rect_entity(0, -40, 60, 40))
    sk.boolean("union", [a.id, b.id])
    kinds = {e.kind for e in sk.entities}
    assert "path" in kinds
    p = [e for e in sk.entities if e.kind == "path"][0]
    assert len(p.bz) < 20


def test_ellipse_to_path_is_true_bezier():
    from catnesting.core.geometry import EllipseSeg
    from catnesting.sketch.path import from_segments
    s = EllipseSeg(np.array([0.0, 0.0]), np.array([40.0, 0.0]), np.array([0.0, 20.0]), 0.0, 2 * np.pi)
    nodes = from_segments([s], True)
    assert len(nodes) <= 4
    o = np.vstack([g.flatten(0.002) for g in bz.segments(nodes, True)])
    r = (o[:, 0] / 40) ** 2 + (o[:, 1] / 20) ** 2
    assert abs(r - 1).max() < 1e-3


def test_dxf_spline_imported_as_curve():
    from catnesting.core.geometry import SplineSeg
    from catnesting.formats.dxf_reader import RawDrawing, Path
    ctrl = np.array([[0, 0], [10, 20], [30, 20], [40, 0.0]])
    knots = np.array([0, 0, 0, 0, 1, 1, 1, 1.0])
    raw = RawDrawing(path="x.dxf", paths=[Path([SplineSeg(3, ctrl, knots, None)], False, "0", 0)], unit_note="")
    sk = Sketch.from_raw(raw)
    assert len(sk.entities) == 1 and sk.entities[0].kind == "path"


def _handles_ok(nodes):
    for n in nodes:
        for h in (n.a, n.b):
            if h is not None:
                assert np.hypot(h[0] - n.p[0], h[1] - n.p[1]) < 45        # без «хвостов» в сотни мм


def test_booleans_have_no_spikes_and_keep_area():
    from catnesting.sketch.boolean import combine, _region_area
    for op in ("union", "diff", "inter"):
        sk = Sketch()
        a = sk.add(Entity("circle", "0", [(0.0, 0.0)], r=30.0))
        b = sk.add(Entity("circle", "0", [(35.0, 10.0)], r=30.0))
        ra, rb = sk._region(a), sk._region(b)
        want = abs(_area(combine(op, ra, rb)))
        sk.boolean(op, [a.id, b.id])
        e = sk.entities[0]
        assert e.kind == "path"
        _handles_ok(e.bz)
        got = abs(_area([e.outline(0.005)]))
        assert abs(got - want) / want < 2e-3


def _area(loops):
    t = 0.0
    for lp in loops:
        a = np.asarray(lp, float)
        t += 0.5 * float(np.sum(a[:, 0] * np.roll(a[:, 1], -1) - np.roll(a[:, 0], -1) * a[:, 1]))
    return t
