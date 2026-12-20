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


def test_init_no_use_before_assign():
    """В __init__ нельзя вызывать self.X.метод(), пока self.X не создан (так упала вкладка ЧПУ в 0.53.2: View3D.cv)."""
    bad = []
    for f in sorted(os.listdir(GUI)):
        if not f.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(GUI, f), encoding="utf-8").read())
        for c in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for m in c.body:
                if not (isinstance(m, ast.FunctionDef) and m.name == "__init__"):
                    continue
                first = {}
                for n in ast.walk(m):
                    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self" and isinstance(n.ctx, ast.Store):
                        first[n.attr] = min(first.get(n.attr, 10 ** 9), n.lineno)
                lam = [(x.lineno, getattr(x, "end_lineno", x.lineno)) for x in ast.walk(m) if isinstance(x, ast.Lambda)]
                for n in ast.walk(m):
                    if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Attribute) and isinstance(n.value.value, ast.Name)
                            and n.value.value.id == "self" and n.value.attr in first and n.lineno < first[n.value.attr]
                            and not any(a <= n.lineno <= b for a, b in lam)):
                        bad.append(f"{f}:{n.lineno} {c.name}.{n.value.attr}")
    assert not bad, bad
