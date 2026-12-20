"""Architecture: verify the boundaries of the installed package."""
import ast
import importlib
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

import edital_aberto
from edital_aberto import cli


CORE_ORDER = ("pncp", "raw", "model", "documents", "pipeline")
CATALOG_IMPORTS = {"catalog": {"pncp", "model"}}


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
    layers = set(CORE_ORDER) | CATALOG_IMPORTS.keys()
    for layer in sorted(layers):
        folder = root / layer
        if layer == "documents" and not folder.exists():
            continue
        assert folder.is_dir(), f"missing installed layer {layer}"
        earlier = set(CORE_ORDER[:CORE_ORDER.index(layer)]) if layer in CORE_ORDER else set()
        allowed = {layer} | earlier | CATALOG_IMPORTS.get(layer, set())
        for path in sorted(folder.rglob("*.py")):
            name = ".".join(("edital_aberto", *path.relative_to(root).with_suffix("").parts))
            package = name.rsplit(".", 1)[0]
            for imported in imported_modules(ast.parse(path.read_bytes()), package):
                top, _, local = imported.partition(".")
                assert top not in {"scripts", "tests", "coletor", "samples"}, (name, imported)
                if top == "edital_aberto":
                    assert not local or local.split(".")[0] in allowed, f"{name} must not import {imported}"
                if layer != "model":
                    assert top not in {"pyarrow", "sqlite3"}, (name, imported)
            if path.name != "__main__.py":
                importlib.import_module(name.removesuffix(".__init__"))


@pytest.mark.parametrize("name", ["ingerir", "catalogo"])
def test_cli_help_names_its_subcommand(name, monkeypatch, capsys):
    """Subcommand help shows the invocation a user can run."""
    monkeypatch.setattr(sys, "argv", ["edital-aberto", name, "--help"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 0
    assert capsys.readouterr().out.splitlines()[0].startswith(f"usage: edital-aberto {name} ")


def test_monthly_collector_is_not_a_cli_command(monkeypatch, capsys):
    """Reject the retired collector without hiding the catalog or examples."""
    monkeypatch.setattr(sys, "argv", ["edital-aberto", "mensal"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 2
    error = capsys.readouterr().err
    assert "invalid choice: 'mensal'" in error
    assert "'catalogo'" in error and "'exemplo'" in error


def test_ingest_rejects_an_incomplete_control_without_creating_an_archive(tmp_path, capsys):
    database = tmp_path / "invalid.sqlite3"
    with pytest.raises(SystemExit) as result:
        cli.main(["ingerir", str(database), "11270608000152-1-7/2026"])
    assert result.value.code == 1
    assert "use o número de controle completo da compra" in capsys.readouterr().err
    assert not database.exists()
