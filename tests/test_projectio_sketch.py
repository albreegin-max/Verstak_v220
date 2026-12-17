from types import SimpleNamespace as NS
from catnesting.sketch.model import Sketch, rect_entity
from catnesting.projectio import _blob


def test_blob_for_sketch_without_file():
    sk = Sketch()
    sk.add(rect_entity(0, 0, 300, 200))
    sf = NS(raw=sk.to_raw("Эскиз"))
    b = _blob(sf)
    assert b and b"SECTION" in b
    assert sf.blob == b
