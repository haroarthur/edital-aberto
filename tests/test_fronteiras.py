"""A distribuição precisa funcionar por camadas, sem o ambiente de pesquisa."""
import ast
import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

import edital_aberto
from edital_aberto import cli


def test_fronteiras_do_pacote_instalado():
    permitidas = {
        "coleta": {"historico"}, "historico": set(), "edicoes": {"historico"},
        "dossie": {"historico"}, "catalogo": {"historico", "dossie"}, "mensal": {"coleta"},
    }
    raiz = Path(edital_aberto.__file__).parent
    for camada, destinos in permitidas.items():
        pasta = raiz / camada
        assert pasta.is_dir()
        for arquivo in pasta.rglob("*.py"):
            nome = ".".join(("edital_aberto", *arquivo.relative_to(raiz).with_suffix("").parts))
            pacote = nome.rsplit(".", 1)[0]
            if arquivo.name != "__main__.py":
                importlib.import_module(nome.removesuffix(".__init__"))
            for node in ast.walk(ast.parse(arquivo.read_bytes())):
                if isinstance(node, ast.Import):
                    modulos = [n.name for n in node.names]
                elif isinstance(node, ast.ImportFrom):
                    base = importlib.util.resolve_name("." * node.level + (node.module or ""), pacote)
                    modulos = [f"{base}.{n.name}" for n in node.names]
                else:
                    continue
                for modulo in modulos:
                    origem, _, caminho = modulo.partition(".")
                    assert origem not in {"scripts", "tests", "coletor", "samples"}, (nome, modulo)
                    if origem == "edital_aberto":
                        assert caminho.split(".")[0] in destinos | {camada}, (nome, modulo)
                    if camada not in {"edicoes", "mensal"}:
                        assert origem not in {"pyarrow", "sqlite3"}, (nome, modulo)
                    if camada in {"historico", "dossie"}:
                        assert origem not in {"socket", "http", "urllib", "requests", "pathlib", "argparse"}, (nome, modulo)


@pytest.mark.parametrize("nome", ["mensal", "edicoes", "catalogo"])
def test_ajuda_do_comando_instalado_inclui_o_subcomando_na_chamada(nome, monkeypatch, capsys):
    """A chamada sem o subcomando faz o analisador principal rejeitar os argumentos."""
    def ajuda(*args):
        monkeypatch.setattr(sys, "argv", ["edital-aberto", *args, "--help"])
        with pytest.raises(SystemExit) as saida:
            cli.main()
        assert saida.value.code == 0
        return capsys.readouterr().out.splitlines()

    assert f"edital-aberto {nome} " in ajuda(nome)[0]
    assert any(linha.strip().startswith(nome + " ") for linha in ajuda())
