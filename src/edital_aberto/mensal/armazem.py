"""Armazém Parquet: uma tabela por pasta, um arquivo por mês de publicação (zstd nível 9)."""
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .esquema import TABELAS


class Armazem:
    def __init__(self, raiz):
        self.raiz = Path(raiz)
        self.dados = {}   # (tabela, mes) -> {pk: linha}
        self.sujos = set()
        self.gravados = set()   # arquivos gravados nesta execução

    def _arquivo(self, tabela, mes):
        return self.raiz / tabela / f"{mes}.parquet"

    def mes(self, tabela, mes):
        chave = (tabela, mes)
        if chave not in self.dados:
            arq = self._arquivo(tabela, mes)
            linhas = pq.read_table(arq).to_pylist() if arq.exists() else []
            pk = TABELAS[tabela]
            self.dados[chave] = {tuple(l[k] for k in pk): l for l in linhas}
        return self.dados[chave]

    def linhas(self, tabela, mes, numero):
        return [l for l in self.mes(tabela, mes).values() if l["numero_controle_pncp"] == numero]

    def gravar(self, tabela, mes, linhas):
        """Insere ou troca linhas pela chave; só marca o arquivo como sujo se algo mudou."""
        pk, atual = TABELAS[tabela], self.mes(tabela, mes)
        for l in linhas:
            k = tuple(l[c] for c in pk)
            if atual.get(k) != l:
                atual[k] = l
                self.sujos.add((tabela, mes))

    def trocar(self, tabela, mes, numero, linhas):
        """Substitui todas as linhas da contratação `numero` na tabela por `linhas`."""
        pk, atual = TABELAS[tabela], self.mes(tabela, mes)
        novas = {tuple(l[c] for c in pk): l for l in linhas}
        antigas = {k: l for k, l in atual.items() if l["numero_controle_pncp"] == numero}
        if antigas != novas:
            for k in antigas:
                del atual[k]
            atual.update(novas)
            self.sujos.add((tabela, mes))

    def existente(self, tabela, mes, chave):
        return self.mes(tabela, mes).get(chave)

    def fechar_abertas(self, modalidade, uf, ainda_abertas):
        """Marca aberta=false nas contratações gravadas como abertas que saíram da listagem de /proposta."""
        for arq in sorted((self.raiz / "contratacao").glob("*.parquet")):
            colunas = pq.read_table(arq, columns=["numero_controle_pncp", "aberta", "modalidade_id", "uf"]).to_pylist()
            for l in colunas:
                if (l["aberta"] and l["modalidade_id"] == modalidade and (not uf or l["uf"] == uf)
                        and l["numero_controle_pncp"] not in ainda_abertas):
                    linha = self.existente("contratacao", arq.stem, (l["numero_controle_pncp"],))
                    self.gravar("contratacao", arq.stem, [{**linha, "aberta": False}])

    def salvar(self):
        gravados = []
        for tabela, mes in sorted(self.sujos):
            linhas = sorted(self.dados[(tabela, mes)].values(), key=lambda l: [str(l[c]) for c in TABELAS[tabela]])
            arq = self._arquivo(tabela, mes)
            arq.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.Table.from_pylist(linhas), arq, compression="zstd", compression_level=9)
            gravados.append(f"{tabela}/{mes}")
        self.gravados.update(gravados)
        self.sujos.clear()
        return gravados
