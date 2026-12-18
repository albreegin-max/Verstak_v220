import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from catnesting.cam.tools import Tool, load_tools, save_tools, suggest_tools, tool_warnings  # noqa: E402


def test_roundtrip(tmp_path):
    p = str(tmp_path / "t.json")
    ts = load_tools(p)
    assert len(ts) >= 3 and os.path.exists(p)
    ts.append(Tool("Новая", diameter=3, cut_length=15))
    save_tools(ts, p)
    assert "Новая" in [t.name for t in load_tools(p)]


def test_suggest_and_warn(tmp_path):
    ts = load_tools(str(tmp_path / "t.json"))
    s = suggest_tools(ts, 8, 16)
    assert s and all(t.diameter <= 8 and t.cut_length >= 16.2 for t in s)
    assert s[0].diameter == 8
    short = Tool(diameter=8, cut_length=10)
    assert tool_warnings(short, 8, 16)
    assert not tool_warnings(ts[0], 8, 16)


def test_machine_filter_and_kinds(tmp_path):
    ts = load_tools(str(tmp_path / "t.json"))
    ts.append(Tool("Только Filato", machine="Filato Optima", diameter=4, cut_length=30))
    assert "Только Filato" not in [t.name for t in suggest_tools(ts, 8, 16, machine="KDT 2710")]
    assert "Только Filato" in [t.name for t in suggest_tools(ts, 8, 16, machine="Filato Optima")]
    prof = Tool("Фасонная", kind="profile", diameter=4, cut_length=30)
    assert prof not in suggest_tools([prof], 8, 16)          # фасонные пока не подбираются


def test_groups(tmp_path, monkeypatch):
    from catnesting.cam import tools as T
    monkeypatch.setattr(T, "groups_path", lambda: str(tmp_path / "g.json"))
    assert T.load_groups([Tool(group="Спиральные")]) == ["Спиральные", "Фасонные"]
    T.save_groups(["А", "Б"])
    assert T.load_groups([Tool(group="В")]) == ["А", "Б", "В", "Фасонные"]
