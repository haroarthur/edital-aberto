"""Exporta arquivos revisados de um commit para uma raiz Git nova, sem rede."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path, PurePosixPath


class ExportacaoRecusada(ValueError):
    pass


SHA256 = re.compile(r"[0-9a-f]{64}")
OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
COMPONENTE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*")
SUFIXOS = {".json", ".md", ".py", ".toml", ".txt"}
WEB = {f"src/edital_aberto/catalogo/web/{nome}" for nome in
       ("index.html", "app.mjs", "catalogo.css", "dados.mjs", "historico.mjs")}
COMPATIBILIDADE = {"coletor/coleta.py", "coletor/edicoes.py", "coletor/catalogo.py", "coletor/requirements.txt"}
TESTES = {f"tests/{nome}" for nome in ("catalogo.test.mjs", "test_catalogo.py", "test_campos_pncp.py",
          "test_coletor.py", "test_dossie.py", "test_edicoes.py", "test_fronteiras.py", "test_lotes.py")}
NOMES_DE_SEGREDOS = {"credentials", "secrets", "segredos"}
DIRETORIOS_EXCLUIDOS = {"data", "dados", "cache", "caches", "__pycache__"} | NOMES_DE_SEGREDOS


def ambiente_git():
    env = {chave: valor for chave, valor in os.environ.items() if not chave.startswith("GIT_")}
    return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "",
            "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}


def git(pasta, *args, entrada=None, env=None):
    r = subprocess.run(["git", "-C", str(pasta), *args], input=entrada, capture_output=True, env=env)
    if r.returncode:
        raise ExportacaoRecusada(f"git {args[0]} falhou: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def ler_manifesto(manifesto):
    arquivos = {}
    grafias = {}
    for numero, linha in enumerate(manifesto.read_text(encoding="utf-8").splitlines(), 1):
        digest, _, nome = linha.partition("  ")
        partes = nome.split("/")
        caminho = PurePosixPath(nome)
        if not SHA256.fullmatch(digest):
            raise ExportacaoRecusada(f"SHA-256 inválido no manifesto, linha {numero}.")
        if nome not in {".gitignore", "LICENSE"} and (
            any(not COMPONENTE.fullmatch(p) or p.endswith(".") for p in partes)
            or (caminho.suffix not in SUFIXOS and nome not in WEB | TESTES)
            or (nome.lower().startswith("tests/") and nome not in TESTES)
            or (nome.lower().startswith("src/edital_aberto/catalogo/web/") and nome not in WEB)
            or nome.lower().startswith("scripts/")
            or (nome.lower().startswith("coletor/") and nome not in COMPATIBILIDADE)
            or any(p.lower() in DIRETORIOS_EXCLUIDOS for p in partes[:-1])
            or nome.lower().startswith("samples/documentos/")
            or caminho.stem.lower() in NOMES_DE_SEGREDOS
        ):
            raise ExportacaoRecusada(f"Caminho não permitido no manifesto, linha {numero}: {nome!r}.")
        for prefixo in caminho.parents:
            grafia = prefixo.as_posix()
            if grafias.setdefault(grafia.lower(), grafia) != grafia:
                raise ExportacaoRecusada(f"Diretórios só diferem em maiúsculas: {nome!r}.")
        if nome.lower() in grafias:
            raise ExportacaoRecusada(f"Caminho repetido ou conflitante no manifesto: {nome!r}.")
        grafias[nome.lower()] = nome
        arquivos[nome] = digest
    if not arquivos:
        raise ExportacaoRecusada("O manifesto está vazio.")
    return arquivos


def ler_arquivos(origem, commit, manifesto, env):
    if not OID.fullmatch(commit) or git(origem, "rev-parse", "--verify", "--end-of-options",
                                       f"{commit}^{{commit}}", env=env).decode().strip() != commit:
        raise ExportacaoRecusada("Informe o identificador Git completo de um commit.")
    arvore = {}
    for registro in git(origem, "ls-tree", "-rz", "--full-tree", commit, env=env).split(b"\0"):
        if registro:
            meta, nome = registro.split(b"\t", 1)
            arvore[nome] = meta.split()
    inventario = arvore.get(b"edicao-publica.sha256")
    if inventario:
        revisado = git(origem, "cat-file", "blob", inventario[2].decode("ascii"), env=env)
        recebido = "".join(f"{sha}  {nome}\n" for nome, sha in manifesto.items()).encode("ascii")
        if revisado != recebido:
            raise ExportacaoRecusada("A lista difere do inventário revisado no commit.")
    arquivos = {}
    for nome, digest in manifesto.items():
        modo, tipo, oid = arvore.get(nome.encode("ascii"), (b"", b"", b""))
        if (modo, tipo) != (b"100644", b"blob"):
            raise ExportacaoRecusada(f"Ausente ou não é um arquivo regular sem bit de execução: {nome}.")
        conteudo = git(origem, "cat-file", "blob", oid.decode("ascii"), env=env)
        if hashlib.sha256(conteudo).hexdigest() != digest:
            raise ExportacaoRecusada(f"SHA-256 não confere: {nome}. Revise os bytes do commit antes de exportar.")
        arquivos[nome] = conteudo
    if "pyproject.toml" in arquivos:
        projeto = tomllib.loads(arquivos["pyproject.toml"].decode())
        if projeto.get("project", {}).get("name") == "edital-aberto":
            faltam = (WEB | TESTES | {"samples/dominios/modalidades.json", "exemplos/sergipe/ordem.json",
                                      "exemplos/sergipe/pagina_adjudicacao.json"}) - arquivos.keys()
            if faltam:
                raise ExportacaoRecusada(f"Recurso obrigatório ausente: {min(faltam)}")
    return arquivos


def criar_raiz(destino, arquivos, env):
    # A identidade do projeto vale também para as entradas escritas no reflog.
    identidade = {"GIT_AUTHOR_NAME": "Edital Aberto", "GIT_AUTHOR_EMAIL": "edital-aberto@example.invalid",
                  "GIT_COMMITTER_NAME": "Edital Aberto", "GIT_COMMITTER_EMAIL": "edital-aberto@example.invalid"}
    env = {**env, **identidade}
    destino.mkdir()
    try:
        # Template vazio e objetos escritos dos bytes revisados evitam hooks e filtros de checkout.
        git(destino, "init", "--quiet", "--initial-branch=main", "--object-format=sha1", "--template=", env=env)
        indice = bytearray()
        for nome, conteudo in arquivos.items():
            caminho = destino / nome
            caminho.parent.mkdir(parents=True, exist_ok=True)
            with caminho.open("xb") as arquivo:
                arquivo.write(conteudo)
            oid = git(destino, "hash-object", "-w", "--stdin", entrada=conteudo, env=env).strip()
            indice.extend(b"100644 " + oid + b"\t" + nome.encode("ascii") + b"\0")
        git(destino, "update-index", "-z", "--index-info", entrada=indice, env=env)
        arvore = git(destino, "write-tree", env=env).decode().strip()
        commit = git(destino, "commit-tree", arvore, "-m", "Edição pública inicial", env=env).decode().strip()
        git(destino, "update-ref", "refs/heads/main", commit, env=env)
        return commit
    except BaseException:
        shutil.rmtree(destino)
        raise


def exportar(origem, commit, manifesto, destino):
    env = ambiente_git()
    if destino.exists() or destino.is_symlink():
        raise ExportacaoRecusada("O destino já existe. Informe um diretório novo.")
    pai = destino.parent.resolve(strict=True)
    if subprocess.run(["git", "-C", str(pai), "rev-parse", "--git-dir"], capture_output=True, env=env).returncode == 0:
        raise ExportacaoRecusada("Crie a edição fora de um repositório Git existente.")
    arquivos = ler_arquivos(origem, commit, ler_manifesto(manifesto), env)
    return criar_raiz(pai / destino.name, arquivos, env), len(arquivos)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origem", type=Path, default=Path.cwd(), help="repositório Git local (padrão: diretório atual)")
    parser.add_argument("--commit", required=True, help="identificador completo do commit revisado")
    parser.add_argument("--manifesto", required=True, type=Path, help="lista revisada de caminhos e hashes SHA-256")
    parser.add_argument("--destino", required=True, type=Path, help="diretório novo, cujo pai já existe")
    args = parser.parse_args()
    try:
        commit, total = exportar(args.origem, args.commit, args.manifesto, args.destino)
    except (OSError, ValueError) as erro:
        parser.exit(1, f"Exportação recusada: {erro}\n")
    print(f"Edição criada em {args.destino}: {total} arquivos, raiz Git {commit}, sem remoto.")


if __name__ == "__main__":
    main()
