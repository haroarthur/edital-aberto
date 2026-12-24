"""Architecture: verify the boundaries of the installed package."""
import ast
import importlib
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

import edital_aberto
from edital_aberto import cli


CORE_ORDER = ("pncp", "documents", "tables", "search", "mcp")


def imported_modules(tree, package):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            if base == "edital_aberto":
                yield from (f"{base}.{alias.name}" for alias in node.names)
            else:
                yield base


def test_installed_layers_only_import_earlier_layers():
    """An installed core layer cannot import a later layer."""
    root = Path(edital_aberto.__file__).parent
    for layer in sorted(CORE_ORDER):
        folder = root / layer
        assert folder.is_dir(), f"missing installed layer {layer}"
        earlier = set(CORE_ORDER[:CORE_ORDER.index(layer)])
        allowed = {layer} | earlier
        for path in sorted(folder.rglob("*.py")):
            name = ".".join(("edital_aberto", *path.relative_to(root).with_suffix("").parts))
            package = name.rsplit(".", 1)[0]
            for imported in imported_modules(ast.parse(path.read_bytes()), package):
                top, _, local = imported.partition(".")
                assert top not in {"scripts", "tests", "coletor", "samples"}, (name, imported)
                if top == "edital_aberto":
                    assert not local or local.split(".")[0] in allowed, f"{name} must not import {imported}"
                assert top != "sqlite3", (name, imported)
            if path.name != "__main__.py":
                importlib.import_module(name.removesuffix(".__init__"))


def test_cli_help_names_documents_subcommand(monkeypatch, capsys):
    """Subcommand help shows the invocation a user can run."""
    monkeypatch.setattr(sys, "argv", ["edital-aberto", "documents", "--help"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("usage: edital-aberto documents ")
