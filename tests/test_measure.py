import numpy as np

from catnesting.cam.measure import Snap3D, snap2d


def test_snap2d():
    sq = np.array([[0, 0], [100, 0], [100, 50], [0, 50]], float)
    assert snap2d([sq], 2, 1, 5) == ((0.0, 0.0), "вершина")
    assert snap2d([sq], 52, 1, 5)[1] == "середина"
    p, kind = snap2d([sq], 30, 2, 5)
    assert kind == "ребро" and abs(p[1]) < 1e-9 and snap2d([sq], 30, 20, 5) is None


def test_snap3d_top_view():
    rect = np.array([[0, 0], [0, 100], [100, 100], [100, 0]], float)
    pocket = np.array([[20, 20], [20, 40], [40, 40], [40, 20]], float)
    s = Snap3D([(8.0, [pocket])], rect, 16.0)
    proj = lambda X, Y, Z: (np.asarray(X) * 2.0, np.asarray(Y) * 2.0, np.asarray(Y) * 0 + 1)          # вид сверху, 2 px/мм
    unproj = lambda sx, sy, Z: (sx / 2.0, sy / 2.0, 100.0 - Z)                                        # чем выше плоскость, тем ближе
    p, k = s.pick(40.5, 40.5, proj, unproj, 6)
    assert k == "вершина" and abs(p[0] - 20) < 1e-9
    p, k = s.pick(60, 60, proj, unproj, 3)                 # внутри выборки, вдали от рёбер — дно на высоте 8
    assert k == "поверхность" and abs(p[2] - 8.0) < 1e-9
    p, k = s.pick(160, 160, proj, unproj, 3)                 # вне выборки — верх плиты
    assert k == "поверхность" and abs(p[2] - 16.0) < 1e-9
