"""The videogen package: each name is defined in one module, modules reach each other as module.name, and
pipeline.<name> reads and sets a name on the module that defines it (webui.py and the tests rely on that)."""
from __future__ import annotations

import ast
from pathlib import Path

import pipeline as pl
from videogen import common, config

PACKAGE = Path(pl.__file__).resolve().parent / "videogen"


def defined_names(tree: ast.Module) -> set[str]:
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
            names.update(g for n in ast.walk(node) if isinstance(n, ast.Global) for g in n.names)
        elif isinstance(node, ast.Assign):
            names.update(n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def modules() -> dict[str, ast.Module]:
    return {p.stem: ast.parse(p.read_text(encoding="utf-8")) for p in sorted(PACKAGE.glob("*.py"))}


def test_every_name_is_defined_in_one_module():
    seen = {}
    for module, tree in modules().items():
        for name in defined_names(tree):
            assert name not in seen, f"{name} is defined in both {seen[name]} and {module}"
            seen[name] = module


def test_modules_import_siblings_not_their_names():
    for module, tree in modules().items():
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").startswith("videogen")):
                assert node.level == 1 and node.module is None, \
                    f"{module}.py imports names from a sibling; use 'from . import x' and x.name instead"


def test_pipeline_names_read_and_set_the_defining_module(monkeypatch):
    original = common.log
    with monkeypatch.context() as m:
        fake = lambda msg: None   # noqa: E731
        m.setattr(pl, "log", fake)
        assert common.log is fake and pl.log is fake
    assert common.log is original and pl.log is original


def test_configure_is_seen_through_pipeline(monkeypatch):
    monkeypatch.setenv("MUSIC_VOLUME", "0.2")
    pl.configure()
    assert config.MUSIC_VOLUME == 0.2 and pl.MUSIC_VOLUME == 0.2
