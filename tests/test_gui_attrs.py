"""Без Qt ловит опечатки вида «в values() читается self.single, которого в __init__ нет» (так упало создание траекторий в 0.48/0.49)."""
import ast
import os

GUI = os.path.join(os.path.dirname(__file__), "..", "catnesting", "gui")


def _check(fname):
    tree = ast.parse(open(os.path.join(GUI, fname), encoding="utf-8").read())
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assigned, used = {}, {}
    for c in classes:
        a, u = set(), {}
        for n in ast.walk(c):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self":
                if isinstance(n.ctx, ast.Store):
                    a.add(n.attr)
                else:
                    u.setdefault(n.attr, n.lineno)
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n is not c:
                a.add(n.name)
        for n in c.body:
            if isinstance(n, ast.Assign):
                a.update(t.id for t in n.targets if isinstance(t, ast.Name))
        assigned[c.name], used[c.name] = a, u
    custom = set().union(*assigned.values())
    bad = []
    for c in classes:
        for attr, ln in used[c.name].items():
            if attr in custom and attr not in assigned[c.name]:
                bases = {b.id for b in c.bases if isinstance(b, ast.Name)}
                if not (bases & set(assigned)):      # наследуется от другого класса файла — пропускаем
                    bad.append(f"{fname}:{ln} {c.name}.{attr}")
    return bad


def test_self_attrs_defined():
    bad = [x for f in ("cam_tab.py", "sketch_tab.py", "sketch_props.py", "node_edit.py", "sketch_ruler.py", "sketch_panels.py", "profile_editor.py") for x in _check(f)]
    assert not bad, bad
