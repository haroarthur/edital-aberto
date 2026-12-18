"""Conversão de respostas de detalhe, sem concluir ausência a partir de uma página."""
from dataclasses import dataclass
from urllib.parse import urlencode

from ..historico import Lote, exigir, ler_json
from . import pncp


@dataclass(frozen=True)
class Resposta:
    fonte: str
    status: int
    dados: object

    @classmethod
    def salva(cls, captura):
        return cls(endereco(captura["_url"], captura["_params"]), captura["_status"], captura["data"])

    @classmethod
    def consultar(cls, url, params=None):
        fonte = endereco(url, params)
        status, _, corpo = pncp.fetch(fonte)
        return cls(fonte, status, ler_json(corpo) if status == 200 else None)

    def observar(self, tipo, aviso, dono="compra"):
        exigir(self.status == 200, f"detalhe não confirmado: HTTP {self.status}")
        registros = self.dados if isinstance(self.dados, list) else [self.dados]
        exigir(all(isinstance(r, dict) for r in registros), "registro de detalhe inválido")
        return [dict(acao="observar", tipo=tipo, aviso=aviso, dono=dono, fonte=self.fonte, dados=r)
                for r in registros]


def endereco(url, params):
    return url + ("?" + urlencode(params) if params else "")


def lote(etapa, ordem, operacoes, *, anterior=None, cursor_anterior=None, lacunas=()) -> Lote:
    return Lote(id=ordem["id"], observado_em=ordem["observado_em"], etapa=etapa, anterior=anterior,
                cursor_anterior=cursor_anterior, cursor=ordem["id"], operacoes=operacoes, lacunas=list(lacunas))
