"""Publicação local de observações PNCP e cópia independente de edições Parquet."""
import argparse
import contextlib
import fcntl
import hashlib
import os
import shutil
import sqlite3
import tempfile
from collections import defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .historico import ETAPAS, SHA, Historico, HistoricoInvalido, exigir, hash_json, json_canonico, ler_json

VERSAO = 1
MAX_ENTRADA = 64 * 1024 * 1024
GRUPO_LINHAS = 1024
MUDANCAS = pa.schema([
    (c, pa.int64() if c in {"geracao", "ordem"} else pa.string())
    for c in ("id", "geracao", "ordem", "lote", "tipo", "aviso", "chave", "acao", "fonte", "observado_em",
              "instante_pncp", "conteudo_sha256", "artefato_sha256", "anterior", "prova_sha256")
])
ESQUEMAS = {
    "mudancas": MUDANCAS,
    "conteudos": pa.schema([("sha256", pa.string()), ("json", pa.large_string())]),
    "estado": pa.schema([("tabela", pa.string()), ("chave", pa.string()), ("grupo", pa.string()),
                         ("valor", pa.large_string())]),
}


def sha_arquivo(path):
    with path.open("rb") as arquivo:
        return hashlib.file_digest(arquivo, "sha256").hexdigest()


def sincronizar_diretorio(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def gravar_bytes(destino, dados, *, trocar=False):
    with tempfile.NamedTemporaryFile(dir=destino.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(dados)
            f.flush()
            os.fsync(f.fileno())
            if trocar:
                os.replace(temp, destino)
            else:
                try:
                    os.link(temp, destino)
                except FileExistsError:
                    exigir(destino.read_bytes() == dados, "conteúdo imutável existente é diferente")
            sincronizar_diretorio(destino.parent)
        finally:
            temp.unlink(missing_ok=True)


class Estado:
    """Cache transacional descartável. A edição verificada é a autoridade."""
    def __init__(self, banco, edicoes):
        self.banco = banco
        self.edicoes = edicoes
        banco.executescript("""
            CREATE TABLE IF NOT EXISTS estado (
                tabela TEXT NOT NULL, chave TEXT NOT NULL, grupo TEXT, valor TEXT NOT NULL,
                PRIMARY KEY(tabela, chave));
            CREATE INDEX IF NOT EXISTS por_grupo ON estado(tabela, grupo);
            CREATE TABLE IF NOT EXISTS edicoes (
                geracao INTEGER PRIMARY KEY, edicao TEXT NOT NULL, lote TEXT NOT NULL UNIQUE,
                recibo TEXT NOT NULL);
        """)
        self.delta = {}

    def get(self, tabela, chave):
        linha = self.banco.execute("SELECT valor FROM estado WHERE tabela=? AND chave=?",
                                  (tabela, json_canonico(chave))).fetchone()
        return ler_json(linha[0]) if linha else None

    def iterar(self, tabela, grupo=None):
        sql = "SELECT chave, valor FROM estado WHERE tabela=?"
        args = (tabela,)
        if grupo is not None:
            sql += " AND grupo=?"
            args += (grupo,)
        ultima = ""
        while linhas := self.banco.execute(sql + " AND chave>? ORDER BY chave LIMIT ?",
                                           (*args, ultima, GRUPO_LINHAS)).fetchall():
            for k, v in linhas:
                yield ler_json(k), ler_json(v)
            ultima = linhas[-1][0]

    def items(self, tabela, grupo=None):
        return list(self.iterar(tabela, grupo))

    def conteudos(self, chaves):
        por_geracao = defaultdict(set)
        for sha in set(chaves):
            geracao = self.get("conteudo", sha)
            exigir(geracao is not None, "conteúdo sem edição de origem")
            por_geracao[geracao].add(sha)
        registros = {}
        for geracao, procurados in por_geracao.items():
            linha = self.banco.execute("SELECT edicao FROM edicoes WHERE geracao=?", (geracao,)).fetchone()
            exigir(linha, "conteúdo sem edição de origem")
            m = self.edicoes._manifesto(linha[0])
            info = next((p for p in m["arquivos"] if p["tabela"] == "conteudos"), None)
            exigir(info, "edição de origem sem parte de conteúdo")
            for lote in self.edicoes._parte(info).iter_batches(batch_size=GRUPO_LINHAS):
                for p in lote.to_pylist():
                    sha = p["sha256"]
                    if sha in procurados:
                        registros[sha] = ler_json(p["json"])
                        procurados.remove(sha)
                if not procurados:
                    break
            exigir(not procurados, "conteúdo ausente na edição de origem")
        return registros

    def por_lote(self, lote):
        linha = self.banco.execute("SELECT recibo FROM edicoes WHERE lote=?", (lote,)).fetchone()
        return ler_json(linha[0]) if linha else None

    def ponta(self):
        linha = self.banco.execute("SELECT edicao FROM edicoes ORDER BY geracao DESC LIMIT 1").fetchone()
        return linha[0] if linha else None

    def aplicar(self, linha):
        t, k, g, v = (linha[c] for c in ("tabela", "chave", "grupo", "valor"))
        if v is None:
            self.banco.execute("DELETE FROM estado WHERE tabela=? AND chave=?", (t, k))
        else:
            self.banco.execute("INSERT OR REPLACE INTO estado VALUES (?, ?, ?, ?)", (t, k, g, v))

    def put(self, tabela, chave, valor, grupo=None):
        linha = dict(tabela=tabela, chave=json_canonico(chave), grupo=grupo, valor=json_canonico(valor))
        self.aplicar(linha)
        self.delta[tabela, linha["chave"]] = linha

    def delete(self, tabela, chave, grupo=None):
        linha = dict(tabela=tabela, chave=json_canonico(chave), grupo=grupo, valor=None)
        self.aplicar(linha)
        self.delta[tabela, linha["chave"]] = linha

    def registrar(self, edicao, manifesto):
        recibo = {**manifesto["recibo"], "edicao": edicao}
        self.banco.execute("INSERT INTO edicoes VALUES (?, ?, ?, ?)",
                           (manifesto["geracao"], edicao, recibo["lote"], json_canonico(recibo)))
        return recibo


class Edicoes:
    def __init__(self, raiz):
        self.raiz = Path(raiz)

    def _manifesto(self, edicao):
        exigir(isinstance(edicao, str) and SHA.fullmatch(edicao), "identificador de edição inválido")
        arq = self.raiz / "manifestos" / f"{edicao}.json"
        dados = arq.read_bytes()
        exigir(hashlib.sha256(dados).hexdigest() == edicao, "SHA-256 do manifesto não confere")
        m = ler_json(dados)
        exigir(m["schema"] == VERSAO, "versão de esquema incompatível")
        return m

    def _ponta(self):
        arq = self.raiz / "atual.json"
        if not arq.exists():
            return None
        recibo = ler_json(arq.read_bytes())
        manifesto = self._manifesto(recibo["edicao"])
        exigir(recibo == {**manifesto["recibo"], "edicao": recibo["edicao"]}, "recibo da edição não confere")
        return recibo["edicao"]

    def _cadeia(self, edicao, ate=None):
        geracao = None
        while edicao and edicao != ate:
            m = self._manifesto(edicao)
            exigir(geracao is None or m["geracao"] == geracao - 1, "sequência de manifestos inválida")
            geracao = m["geracao"]
            yield edicao, m
            edicao = m["anterior"]
        exigir(edicao == ate or geracao in {None, 1}, "histórico não começa na geração 1")

    def _parte(self, info):
        tabela, sha = info["tabela"], info["sha256"]
        exigir(tabela in ESQUEMAS and isinstance(sha, str) and SHA.fullmatch(sha), "referência de parte inválida")
        caminho = f"partes/{tabela}/{sha}.parquet"
        exigir(info["caminho"] == caminho, "caminho de parte não confere")
        arq = self.raiz / caminho
        exigir(arq.stat().st_size == info["bytes"] and sha_arquivo(arq) == sha, "SHA-256 ou tamanho da parte não confere")
        parte = pq.ParquetFile(arq)
        exigir(parte.schema_arrow == ESQUEMAS[tabela] and parte.metadata.num_rows == info["linhas"],
               "esquema ou contagem da parte não confere")
        return parte

    def _partes(self, m):
        partes = {}
        for info in m["arquivos"]:
            exigir(info["tabela"] not in partes, "tabela repetida no manifesto")
            partes[info["tabela"]] = self._parte(info)
        return partes

    def verificar(self, edicao=None):
        edicao = edicao or self._ponta()
        exigir(edicao, "nenhuma edição para verificar")
        for _, m in self._cadeia(edicao):
            self._partes(m)
        return self._manifesto(edicao)

    @contextlib.contextmanager
    def _bloqueio(self):
        self.raiz.mkdir(parents=True, exist_ok=True)
        with (self.raiz / ".lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @contextlib.contextmanager
    def _estado(self, edicao, *, cache=True):
        with contextlib.closing(sqlite3.connect(self.raiz / ".estado.sqlite3" if cache else "")) as banco:
            estado = Estado(banco, self)
            with banco:
                cache = estado.ponta()
                faltam = list(self._cadeia(edicao, ate=cache))
                predecessor = faltam[-1][1]["anterior"] if faltam else edicao
                if cache != predecessor:
                    banco.execute("DELETE FROM estado")
                    banco.execute("DELETE FROM edicoes")
                for id_, m in reversed(faltam):
                    partes = self._partes(m)
                    if "estado" in partes:
                        for batch in partes["estado"].iter_batches(batch_size=GRUPO_LINHAS):
                            for linha in batch.to_pylist():
                                estado.aplicar(linha)
                    estado.registrar(id_, m)
                yield estado

    def _gravar_partes(self, tabelas):
        partes = []
        for tabela, linhas in tabelas.items():
            if not linhas:
                continue
            pasta = self.raiz / "partes" / tabela
            pasta.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=pasta) as temp:
                dados = pa.Table.from_pylist(linhas, schema=ESQUEMAS[tabela])
                pq.write_table(dados, temp.name, compression="zstd", compression_level=9, row_group_size=GRUPO_LINHAS)
                os.fsync(temp.fileno())
                exigir(pq.ParquetFile(temp.name).read().equals(dados), "leitura Parquet diverge do lote")
                sha = sha_arquivo(Path(temp.name))
                nome = f"{sha}.parquet"
                try:
                    os.link(temp.name, pasta / nome)
                except FileExistsError:
                    pass
                sincronizar_diretorio(pasta)
                info = dict(tabela=tabela, sha256=sha, bytes=os.stat(temp.name).st_size, linhas=len(linhas),
                            caminho=f"partes/{tabela}/{nome}")
                self._parte(info)
                partes.append(info)
        if partes:
            sincronizar_diretorio(self.raiz / "partes")
        return partes

    def _trocar_ponteiro(self, recibo):
        gravar_bytes(self.raiz / "atual.json", json_canonico(recibo).encode(), trocar=True)

    def publicar(self, lote):
        entrada = json_canonico(lote).encode()
        exigir(len(entrada) <= MAX_ENTRADA and isinstance(lote["id"], str) and 0 < len(lote["id"]) <= 128
               and lote["etapa"] in ETAPAS and isinstance(lote["operacoes"], list), "envelope de lote inválido")
        entrada_sha = hashlib.sha256(entrada).hexdigest()
        with self._bloqueio():
            ponta = self._ponta()
            anterior = self._manifesto(ponta) if ponta else {}
            if anterior:
                self._partes(anterior)
            with self._estado(ponta) as estado:
                recibo = estado.por_lote(lote["id"])
                if recibo:
                    exigir(recibo["entrada_sha256"] == entrada_sha, "ID de lote já usado com outra entrada")
                    return recibo
                exigir(lote["anterior"] == ponta, "predecessor não é a edição atual")
                etapas = dict(anterior.get("etapas", {}))
                etapa = lote["etapa"]
                exigir(lote["cursor_anterior"] == etapas.get(etapa, {}).get("cursor"), "cursor de etapa divergente")
                geracao = anterior.get("geracao", 0) + 1
                h = Historico(estado, lote, geracao)
                h.aplicar()
                tabelas = {"mudancas": h.mudancas,
                           "conteudos": [dict(sha256=k, json=v) for k, v in sorted(h.conteudos.items())],
                           "estado": [linha for _, linha in sorted(estado.delta.items())]}
                contagens = {t: len(linhas) for t, linhas in tabelas.items()}
                lacunas = lote.get("lacunas", [])
                exigir(isinstance(lacunas, list) and all(isinstance(l, str) and l for l in lacunas), "lacunas inválidas")
                etapas[etapa] = dict(cursor=lote["cursor"], observado_em=h.agora, geracao=geracao, lacunas=lacunas)
                cortes = [dict(etapa=e, escopo=s, inicio=c["inicio"], fim=c["fim"], janela=c["janela"])
                          for (e, s), c in estado.items("corte_feed")]
                cobertura = estado.get("cobertura", "listas")
                if cobertura:
                    cobertura = {**cobertura, "lacunas": [
                        {"motivo": l["motivo"], **{k: len(v) for k, v in l.items() if k != "motivo"}}
                        for l in cobertura["lacunas"]]}
                recibo = dict(lote=lote["id"], etapa=etapa, entrada_sha256=entrada_sha, geracao=geracao,
                              cursor=lote["cursor"], anterior=ponta, contagens=contagens, sem_vinculo=h.sem_vinculo,
                              pendencias_expiradas=h.pendencias_expiradas)
                manifesto = dict(schema=VERSAO, geracao=geracao, anterior=ponta, recibo=recibo, etapas=etapas,
                                 cobertura=cobertura, cortes_atualizacoes=cortes,
                                 indices=dict(estado.items("indice")),
                                 dados={"origem": "https://pncp.gov.br/", "licenca": None,
                                        "termos": "Dados de origem PNCP, separados da licença do código."},
                                 arquivos=self._gravar_partes(tabelas))
                edicao = hash_json(manifesto)
                pasta = self.raiz / "manifestos"
                pasta.mkdir(exist_ok=True)
                gravar_bytes(pasta / f"{edicao}.json", json_canonico(manifesto).encode())
                sincronizar_diretorio(self.raiz)
                recibo = estado.registrar(edicao, manifesto)
                # Se o processo morrer depois daqui, a próxima execução recompõe o cache pelo recibo apontado.
                self._trocar_ponteiro(recibo)
                return recibo

    @contextlib.contextmanager
    def _leitura(self):
        with self._bloqueio():
            ponta = self._ponta()
            if ponta:
                self._partes(self._manifesto(ponta))
            with self._estado(ponta) as estado:
                yield estado

    @contextlib.contextmanager
    def leitura_verificada(self, edicao):
        manifesto = self._manifesto(edicao)
        # A edição fixada pode não ser a ponta; não troque o cache do coletor.
        with self._estado(edicao, cache=False) as estado:
            yield manifesto, estado

    def inspecionar(self, tabela, grupo=None):
        with self._leitura() as estado:
            return estado.items(tabela, grupo)

    def conteudo(self, sha):
        with self._leitura() as estado:
            return estado.conteudos([sha])[sha]

    def restaurar_ponteiro(self, esperada, destino):
        with self._bloqueio():
            exigir(esperada and esperada == self._ponta() and destino != esperada, "predecessor não é a edição atual")
            exigir(any(e == destino for e, _ in self._cadeia(esperada)), "destino não é ancestral da edição atual")
            m = self.verificar(destino)
            recibo = {**m["recibo"], "edicao": destino}
            self._trocar_ponteiro(recibo)
            return recibo

    def exportar(self, destino):
        edicao = self._ponta()
        exigir(edicao, "nenhuma edição para exportar")
        destino = Path(destino).resolve()
        exigir(not destino.exists() and self.raiz.resolve() not in destino.parents, "destino deve ser novo e independente")
        with tempfile.TemporaryDirectory(dir=destino.parent) as temp:
            copia = Path(temp) / "copia"
            for id_, m in self._cadeia(edicao):
                caminhos = [f"manifestos/{id_}.json", *(p["caminho"] for p in m["arquivos"])]
                self._partes(m)
                for caminho in caminhos:
                    saida = copia / caminho
                    if not saida.exists():
                        saida.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(self.raiz / caminho, saida)
                        with saida.open("rb") as arquivo:
                            os.fsync(arquivo.fileno())
                        sincronizar_diretorio(saida.parent)
            m = Edicoes(copia).verificar(edicao)
            recibo = {**m["recibo"], "edicao": edicao}
            Edicoes(copia)._trocar_ponteiro(recibo)
            for pasta in (copia / "partes", copia):
                if pasta.exists():
                    sincronizar_diretorio(pasta)
            exigir(not destino.exists(), "destino já existe")
            os.rename(copia, destino)
            sincronizar_diretorio(destino.parent)
        return recibo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raiz", type=Path)
    modos = parser.add_subparsers(dest="modo", required=True)
    modos.add_parser("aplicar").add_argument("lote", type=Path)
    modos.add_parser("verificar").add_argument("--edicao")
    modos.add_parser("recibo")
    modos.add_parser("conteudo").add_argument("sha256")
    modos.add_parser("exportar").add_argument("destino", type=Path)
    modos.add_parser("restaurar").add_argument("destino", type=Path)
    rollback = modos.add_parser("recuar")
    rollback.add_argument("esperada")
    rollback.add_argument("destino")
    inspecao = modos.add_parser("inspecionar")
    inspecao.add_argument("tabela", choices=("catalogo", "entidade", "pagina", "cobertura", "varredura", "indice", "pendente"))
    inspecao.add_argument("--grupo")
    args = parser.parse_args()
    edicoes = Edicoes(args.raiz)
    try:
        if args.modo == "aplicar":
            exigir(args.lote.stat().st_size <= MAX_ENTRADA, "arquivo de entrada excede o limite do lote")
            saida = edicoes.publicar(ler_json(args.lote.read_bytes()))
        elif args.modo == "verificar":
            saida = edicoes.verificar(args.edicao)
        elif args.modo == "recibo":
            ponta = edicoes._ponta()
            saida = {**edicoes._manifesto(ponta)["recibo"], "edicao": ponta} if ponta else None
        elif args.modo == "recuar":
            saida = edicoes.restaurar_ponteiro(args.esperada, args.destino)
        elif args.modo == "inspecionar":
            saida = edicoes.inspecionar(args.tabela, args.grupo)
        elif args.modo == "conteudo":
            saida = edicoes.conteudo(args.sha256)
        else:
            saida = edicoes.exportar(args.destino)
    except (OSError, ValueError, TypeError, KeyError, pa.ArrowException, sqlite3.Error) as exc:
        parser.exit(1, f"edição não confirmada: {exc if isinstance(exc, HistoricoInvalido) else type(exc).__name__}\n")
    print(json_canonico(saida))


if __name__ == "__main__":
    main()
