"""Índices efêmeros de uma cadeia conferida, sem escrever no cache do coletor."""
import hashlib

from ..historico import exigir, instante, json_canonico, ler_json
from .metadados import acervo, descritores, versao


class Leitura:
    def __init__(self, banco, edicao, manifesto):
        self.banco = banco
        self.edicao = edicao
        self.manifesto = manifesto
        banco.executescript("""
            CREATE TABLE registros (sha TEXT PRIMARY KEY, corpo TEXT NOT NULL);
            CREATE TABLE eventos (aviso TEXT, geracao INTEGER, ordem INTEGER, conteudo TEXT,
                PRIMARY KEY(aviso, geracao, ordem));
            CREATE TABLE tocados (aviso TEXT PRIMARY KEY, geracao INTEGER);
        """)

    def indexar(self, edicao, manifesto, partes, tamanho):
        geracao = manifesto["geracao"]
        for tabela in ("conteudos", "mudancas", "estado"):
            if tabela not in partes:
                continue
            ordem = 0
            for lote in partes[tabela].iter_batches(batch_size=tamanho):
                tocados = set()
                for linha in lote.to_pylist():
                    if tabela == "conteudos":
                        sha = hashlib.sha256(linha["json"].encode()).hexdigest()
                        exigir(sha == linha["sha256"], "hash do registro não confere")
                        self.banco.execute("INSERT INTO registros VALUES (?, ?)", (sha, linha["json"]))
                    elif tabela == "mudancas":
                        ordem += 1
                        exigir(linha["geracao"] == geracao and linha["ordem"] == ordem, "ordem de eventos inválida")
                        if aviso := linha["aviso"]:
                            tocados.add(aviso)
                            self.banco.execute("INSERT INTO eventos VALUES (?, ?, ?, ?)",
                                (aviso, geracao, ordem, json_canonico(dict(linha, edicao=edicao))))
                    elif linha["tabela"] in {"catalogo", "entidade", "pagina"}:
                        # Um lote pode concluir detalhes sem emitir uma revisão.
                        tocados.add(linha["grupo"])
                self.banco.executemany("INSERT OR REPLACE INTO tocados VALUES (?, ?)",
                                       ((aviso, geracao) for aviso in tocados))

    def descritores(self, *, cadeia=False):
        avisos = self.banco.execute("""SELECT json_extract(valor, '$.uf'), json_extract(valor, '$.data_publicacao')
                                       FROM estado WHERE tabela='catalogo'""")
        dataset = acervo(self.edicao, self.manifesto, avisos)
        if cadeia and self.manifesto["anterior"]:
            anteriores = self.banco.execute("""SELECT edicao, lag(edicao) OVER (ORDER BY geracao)
                                               FROM edicoes WHERE edicao != ? ORDER BY geracao""", (self.edicao,))
            dataset["@included"] = [versao(e, anterior) for e, anterior in anteriores]
        return descritores(dataset)

    def geracao(self, edicao):
        linha = self.banco.execute("SELECT geracao FROM edicoes WHERE edicao=?", (edicao,)).fetchone()
        exigir(linha, "edição não é ancestral do destino")
        return linha[0]

    def registro(self, sha):
        linha = self.banco.execute("SELECT corpo FROM registros WHERE sha=?", (sha,)).fetchone()
        exigir(linha, "registro ausente na edição")
        return ler_json(linha[0])

    def eventos(self, aviso):
        for (evento,) in self.banco.execute(
                "SELECT conteudo FROM eventos WHERE aviso=? ORDER BY geracao, ordem", (aviso,)):
            yield ler_json(evento)

    def ficha(self, aviso):
        linha = self.banco.execute("SELECT valor FROM estado WHERE tabela='catalogo' AND grupo=?", (aviso,)).fetchone()
        exigir(linha, "aviso não observado nesta edição")
        ficha = ler_json(linha[0])
        datas = self.banco.execute("SELECT json_extract(valor,'$.visto_por_ultimo') FROM estado "
                                   "WHERE tabela='entidade' AND grupo=?", (aviso,))
        ficha["observado_em"] = max((v for v, in datas), key=instante, default=ficha["visto_primeiro"])
        return ficha

    def listar(self, escopo):
        self.banco.create_function("escopo", 1, lambda valor: json_canonico(escopo(ler_json(valor))), deterministic=True)
        sql = """SELECT e.grupo, e.valor, t.geracao, max(t.geracao) OVER recorte, count(*) OVER recorte
                 FROM estado e JOIN tocados t ON e.grupo=t.aviso WHERE e.tabela='catalogo'
                 WINDOW recorte AS (PARTITION BY escopo(e.valor))
                 ORDER BY escopo(e.valor), e.grupo"""
        for aviso, valor, ultima, alteracao, tamanho in self.banco.execute(sql):
            yield aviso, ler_json(valor), ultima, alteracao, tamanho
