"""O exportador local só leva bytes revisados para uma nova raiz Git."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.exportar_edicao_publica import ler_manifesto

RAIZ = Path(__file__).resolve().parents[1]
SCRIPTS = RAIZ / "scripts"

EXPORTADOR = SCRIPTS / "exportar_edicao_publica.py"
WORKFLOW = ".github/workflows/coleta-diaria.yml"
AGENDAMENTO = b'name: coleta-diaria\non:\n  schedule:\n    - cron: "17 * * * *"\n'
GUIA_ANTIGO = "# Coletor de metadados do PNCP\n".encode()
GUIA_REVISADO = b"# Edital Aberto\n"
GUIA_ALTERADO = "# Edital Aberto\n\n## Conferir sem coletar\n".encode()


def git(pasta, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.check_output(["git", "-C", str(pasta), *args], env=env)


def commit(pasta, mensagem):
    git(pasta, "add", "--all")
    git(pasta, "-c", "user.name=Edital Aberto", "-c", "user.email=edital-aberto@example.invalid",
        "commit", "--quiet", "-m", mensagem)
    return git(pasta, "rev-parse", "HEAD").decode().strip()


def linha(nome, conteudo):
    return f"{hashlib.sha256(conteudo).hexdigest()}  {nome}\n"


@pytest.fixture
def edicao(tmp_path):
    origem = tmp_path / "pesquisa"
    origem.mkdir()
    git(origem, "init", "--quiet", "--initial-branch=main", "--template=")
    (origem / "README.md").write_bytes(GUIA_ANTIGO)
    workflow = origem / WORKFLOW
    workflow.parent.mkdir(parents=True)
    workflow.write_bytes(AGENDAMENTO)
    commit(origem, "Pesquisa e agendamento")
    (origem / "README.md").write_bytes(GUIA_REVISADO)
    head = commit(origem, "Guia da edição de código")
    git(origem, "remote", "add", "origin", "https://example.invalid/edital-aberto")
    git(origem, "remote", "set-url", "--push", "origin", "offline")
    manifesto = tmp_path / "revisado.sha256"
    manifesto.write_text(linha("README.md", GUIA_REVISADO), encoding="ascii")
    return origem, head, manifesto, tmp_path / "edicao"


def exportar(edicao, *, env=None):
    origem, head, manifesto, destino = edicao
    return subprocess.run([sys.executable, str(EXPORTADOR), "--origem", str(origem), "--commit", head,
                           "--manifesto", str(manifesto), "--destino", str(destino)],
                          capture_output=True, text=True, env=env)


def test_manifesto_da_edicao_aceita_o_guia_de_dados():
    assert "DADOS.md" in ler_manifesto(RAIZ / "edicao-publica.sha256")


def test_exporta_somente_bytes_revisados_em_raiz_independente(edicao):
    origem, head, _, destino = edicao
    (origem / "README.md").write_bytes(GUIA_ALTERADO)
    refs = git(origem, "show-ref")
    pushurl = git(origem, "remote", "get-url", "--push", "origin")
    env = {**os.environ, "GIT_DIR": str(origem / ".git"), "EMAIL": "pesquisa@example.invalid",
           "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(origem / ".git/objects")}

    r = exportar(edicao, env=env)

    assert r.returncode == 0, r.stderr
    assert (destino / "README.md").read_bytes() == GUIA_REVISADO
    assert git(destino, "show", "HEAD:README.md") == GUIA_REVISADO
    assert git(destino, "ls-tree", "--name-only", "-r", "HEAD") == b"README.md\n"
    assert git(destino, "for-each-ref", "--format=%(refname)") == b"refs/heads/main\n"
    assert len(git(destino, "rev-list", "--parents", "--all").split()) == 1
    assert git(destino, "remote") == b""
    objetos = git(destino, "cat-file", "--batch-all-objects", "--batch-check=%(objecttype)")
    assert sorted(objetos.split()) == [b"blob", b"commit", b"tree"]
    assert not (destino / ".git/objects/info/alternates").exists()
    identidade = b"Edital Aberto <edital-aberto@example.invalid>\n"
    assert git(destino, "log", "-1", "--format=%an <%ae>%n%cn <%ce>") == identidade * 2
    for ref in ("HEAD", "refs/heads/main"):
        assert git(destino, "reflog", "show", "--format=%gn <%ge>", ref) == identidade
    assert git(origem, "show-ref") == refs
    assert git(origem, "remote", "get-url", "--push", "origin") == pushurl
    assert git(origem, "rev-parse", "HEAD").decode().strip() == head


def test_recusa_commit_alterado_sem_revisao_e_nao_cria_destino(edicao):
    origem, _, manifesto, destino = edicao
    (origem / "README.md").write_bytes(GUIA_ALTERADO)
    alterado = commit(origem, "Mudança não revisada")

    r = exportar((origem, alterado, manifesto, destino))

    assert r.returncode != 0
    assert "SHA-256 não confere: README.md" in r.stderr
    assert not destino.exists()


def test_recusa_destino_existente_sem_sobrescrever(edicao):
    _, _, _, destino = edicao
    destino.mkdir()
    arquivo = destino / "README.md"
    arquivo.write_bytes(GUIA_ANTIGO)

    r = exportar(edicao)

    assert r.returncode != 0
    assert "O destino já existe" in r.stderr
    assert list(destino.iterdir()) == [arquivo]
    assert arquivo.read_bytes() == GUIA_ANTIGO


def test_recusa_workflow_mesmo_se_incluido_no_manifesto(edicao):
    _, _, manifesto, destino = edicao
    with manifesto.open("a", encoding="ascii") as f:
        f.write(linha(WORKFLOW, AGENDAMENTO))

    r = exportar(edicao)

    assert r.returncode != 0
    assert "Caminho não permitido" in r.stderr and WORKFLOW in r.stderr
    assert not destino.exists()


def test_recusa_arvore_web_fora_da_lista_e_omissao_de_recurso(edicao):
    """A raiz independente exige a seleção exata de recursos e testes revisados."""
    origem, _, lista, destino = edicao
    for nome in ("tests/outro.mjs", "src/edital_aberto/catalogo/web/outro.mjs", "scripts/pncp.py",
                 "coletor/coleta.py", "coletor/requirements.txt"):
        lista.write_text(linha(nome, GUIA_REVISADO))
        with pytest.raises(ValueError, match="Caminho não permitido"):
            ler_manifesto(lista)
    projeto = (RAIZ / "pyproject.toml").read_bytes()
    (origem / "pyproject.toml").write_bytes(projeto)
    lista.write_text(linha("pyproject.toml", projeto))
    head = commit(origem, "Pacote sem os recursos")
    resultado = exportar((origem, head, lista, destino))
    assert resultado.returncode != 0 and "Recurso obrigatório ausente" in resultado.stderr
    assert not destino.exists()
