"""Architecture: verify the boundaries of the installed package."""
import ast
import importlib
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

import edital_aberto
from edital_aberto import cli


# The approved architecture orders these layers even before they all have code.
CORE_ORDER = ("pncp", "raw", "model", "documents", "pipeline")
LEGACY_IMPORTS = {
    "catalog": {"pncp", "model", "dossie"},
    "historico": {"pncp"},
    "edicoes": {"historico"},
    "dossie": {"historico"},
    "pipeline": {"historico"},
}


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
    """Stage 0: an installed core layer cannot import any later layer."""
    root = Path(edital_aberto.__file__).parent
    layers = set(CORE_ORDER) | LEGACY_IMPORTS.keys()
    for layer in sorted(layers):
        folder = root / layer
        if layer == "documents" and not folder.exists():
            continue
        assert folder.is_dir(), f"missing installed layer {layer}"
        earlier = set(CORE_ORDER[:CORE_ORDER.index(layer)]) if layer in CORE_ORDER else set()
        allowed = {layer} | earlier | LEGACY_IMPORTS.get(layer, set())
        for path in sorted(folder.rglob("*.py")):
            name = ".".join(("edital_aberto", *path.relative_to(root).with_suffix("").parts))
            package = name.rsplit(".", 1)[0]
            for imported in imported_modules(ast.parse(path.read_bytes()), package):
                top, _, local = imported.partition(".")
                assert top not in {"scripts", "tests", "coletor", "samples"}, (name, imported)
                if top == "edital_aberto":
                    assert not local or local.split(".")[0] in allowed, f"{name} must not import {imported}"
                if layer not in {"edicoes", "model"}:
                    assert top not in {"pyarrow", "sqlite3"}, (name, imported)
                if layer in {"historico", "dossie"}:
                    assert top not in {"socket", "http", "urllib", "requests", "pathlib", "argparse"}, (name, imported)
            if path.name != "__main__.py":
                importlib.import_module(name.removesuffix(".__init__"))


@pytest.mark.parametrize("name", ["edicoes", "catalogo"])
def test_preserved_cli_help_names_its_subcommand(name, monkeypatch, capsys):
    """Stage 0 preserves the existing edition and catalog commands."""
    monkeypatch.setattr(sys, "argv", ["edital-aberto", name, "--help"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 0
    assert capsys.readouterr().out.splitlines()[0].startswith(f"usage: edital-aberto {name} ")


def test_monthly_collector_is_not_a_cli_command(monkeypatch, capsys):
    """Stage 0 removes the old monthly collector from the installed CLI."""
    monkeypatch.setattr(sys, "argv", ["edital-aberto", "mensal"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    error = capsys.readouterr().err
    assert "invalid choice: 'mensal'" in error
    assert "'catalogo'" in error and "'exemplo'" in error
