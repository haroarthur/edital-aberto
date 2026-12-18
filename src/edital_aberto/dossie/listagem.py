"""Resumo para listagens. O cliente não escolhe a revisão nem interpreta os vínculos."""
import datetime as dt
from dataclasses import dataclass

from ..historico import UFS
from .comparacao import Edicao


@dataclass(frozen=True)
class Aviso:
    id: str
    uf: str
    mes: str
    recorte: str
    ultima: int
    alteracao: int
    tamanho: int
    resumo: dict


def escopo(r):
    try:
        mes = dt.date.fromisoformat((r["data_publicacao"] or "")[:10]).isoformat()[:7]
    except ValueError:
        mes = "--"
    return r["uf"] if r["uf"] in UFS else "--", mes, r.get("recorte", "")


def listar(edicao: Edicao):
    campos = ("objeto", "orgao", "municipio", "encerramento", "numero_compra", "elegibilidade", "listada", "detalhes_pendentes")
    for aviso, r, geracao, alteracao, tamanho in edicao.listar(escopo):
        uf, mes, recorte = escopo(r)
        resumo = dict({c: r[c] for c in campos}, id=aviso, uf=uf, publicacao=r["data_publicacao"] or "",
                      revisao=r["revisao_compra"])
        yield Aviso(aviso, uf, mes, recorte, geracao, alteracao, tamanho, resumo)
