from collections import defaultdict

from ..historico import exigir, json_canonico, ler_json

GRUPO_LINHAS = 1024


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
