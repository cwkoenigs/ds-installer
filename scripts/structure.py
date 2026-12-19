"""Index CLI handlers, options and flows from source without executing handlers."""

import argparse
import ast
import re
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src/ds"


def summary(node):
    return (ast.get_docstring(node) or node.__class__.__name__).splitlines()[0]


def bindings(tree):
    return {
        node.targets[0].id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
    }


def parameters(fn, module, trees):
    result = {}
    for arg in fn.args.args + fn.args.kwonlyargs:
        node = arg.annotation
        if node is None:
            continue
        ref = ast.unparse(node).split(".")
        if len(ref) <= 2:
            owner = ref[0] if len(ref) == 2 else module
            if owner in trees:
                node = bindings(trees[owner]).get(ref[-1], node)
        for call in ast.walk(node):
            if not isinstance(call, ast.Call) or ast.unparse(call.func) not in ("typer.Argument", "typer.Option"):
                continue
            option = ast.unparse(call.func) == "typer.Option"
            flag = "--" + arg.arg.replace("_", "-") if option else arg.arg.upper()
            if option and call.args and isinstance(call.args[0], ast.Constant):
                flag = call.args[0].value
            help_text = next(
                (kw.value.value for kw in call.keywords if kw.arg == "help" and isinstance(kw.value, ast.Constant)), ""
            )
            result.setdefault("options" if option else "arguments", {})[flag] = help_text
    return result


def index():
    trees = {p.stem: ast.parse(p.read_text(), filename=str(p)) for p in sorted(SRC.glob("*.py"))}
    if set(ast.literal_eval(bindings(trees["__init__"])["__all__"])) != set(trees) - {"__init__", "__main__"}:
        raise ValueError("Update src/ds/__init__.py to list the DS modules.")
    files, flows, functions = {}, {}, {}
    for module, tree in trees.items():
        local = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        functions[module] = local
        uses = sorted(
            {a.name for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "ds" for a in n.names}
        )
        calls = {}
        for name, fn in local.items():
            names = {ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)}
            calls[name] = sorted(
                f"{module}.{v}" if v in local else v for v in names if v in local or v.split(".")[0] in uses
            )
        files[module + ".py"] = {
            "for": summary(tree),
            "uses": uses,
            "functions": {k: summary(v) for k, v in local.items()},
            "calls": calls,
        }
        for name, node in bindings(tree).items():
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "engine.Flow":
                flows[f"{module}.{name}"] = {
                    kw.arg: [
                        f"{module}.{step.id}" if isinstance(step, ast.Name) else ast.unparse(step)
                        for step in kw.value.elts
                    ]
                    for kw in node.keywords
                }
    for phases in flows.values():
        for steps in phases.values():
            for step in steps:
                owner, fn = step.split(".")
                if fn not in functions[owner]:
                    raise ValueError(f"Missing flow step {step}")
    commands = {}
    table = bindings(trees["cli"])["COMMANDS"]
    tests = {p: p.read_text() for p in sorted((ROOT / "tests").glob("test_*.py"))}
    for key, handler in zip(table.keys, table.values, strict=True):
        label, target = ast.literal_eval(key), ast.unparse(handler)
        module, name = target.split(".")
        fn = functions[module][name]
        if label in commands:
            raise ValueError(f"Duplicate command {label}")
        related = {f"{module}.{n.id}" for n in ast.walk(fn) if isinstance(n, ast.Name)} & flows.keys()
        words = r"""['"],\s*['"]""".join(map(re.escape, label.split()))
        commands[label] = {
            "does": summary(fn),
            "runs": target,
            "source": f"src/ds/{module}.py:{fn.lineno}",
            **parameters(fn, module, trees),
            "flows": sorted(related),
            "tests": [
                p.relative_to(ROOT).as_posix()
                for p, s in tests.items()
                if re.search(r"""['"]""" + words + r"""['"]""", s)
            ],
        }
    return {
        "package": "ds",
        "version": tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"],
        "commands": commands,
        "flows": flows,
        "files": files,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    path = ROOT / "structure.yaml"
    data = index()
    if parser.parse_args().check:
        if not path.exists() or yaml.safe_load(path.read_text()) != data:
            raise SystemExit("Command map is stale. Run ./dev refresh.")
    else:
        path.write_text("# Generated by ./dev refresh\n" + yaml.safe_dump(data, sort_keys=False, width=110))
