"""Routes and response shapes used by the PNCP collector."""
from dataclasses import dataclass
from typing import Literal

from .client import CONSULTATION, PNCP


@dataclass(frozen=True)
class Pagination:
    shape: Literal["envelope", "array"]
    page_size: int


@dataclass(frozen=True)
class Endpoint:
    api: str
    path: str
    pagination: Pagination | None = None

    def url(self, **identifiers):
        return f"{self.api}/v1{self.path.format(**identifiers)}"


_ENVELOPE = Pagination("envelope", 50)
_PROCUREMENT = "/orgaos/{cnpj}/compras/{year}/{sequence}"
_PRICE_RECORD = _PROCUREMENT + "/atas/{record}"
_CONTRACTS = "/orgaos/{cnpj}/contratos"
_CONTRACT = _CONTRACTS + "/{year}/{sequence}"
_AMENDMENT = _CONTRACT + "/termos/{amendment}"

PUBLICATIONS = Endpoint(CONSULTATION, "/contratacoes/publicacao", _ENVELOPE)
OPEN_PROPOSALS = Endpoint(CONSULTATION, "/contratacoes/proposta", _ENVELOPE)
MODALITIES = Endpoint(PNCP, "/modalidades")
PROCUREMENT = Endpoint(CONSULTATION, _PROCUREMENT)
PROCUREMENT_HISTORY = Endpoint(PNCP, _PROCUREMENT + "/historico")
PROCUREMENT_DOCUMENTS = Endpoint(PNCP, _PROCUREMENT + "/arquivos")
ITEMS = Endpoint(PNCP, _PROCUREMENT + "/itens", Pagination("array", 500))
# /resultados ignores page parameters and would return the same rows on every page.
ITEM_RESULTS = Endpoint(PNCP, _PROCUREMENT + "/itens/{item}/resultados")
PRICE_RECORDS = Endpoint(PNCP, _PROCUREMENT + "/atas", _ENVELOPE)
PRICE_RECORD_DOCUMENTS = Endpoint(PNCP, _PRICE_RECORD + "/arquivos")
PROCUREMENT_CONTRACTS = Endpoint(PNCP, _CONTRACTS + "/contratacao/{year}/{sequence}", _ENVELOPE)
CONTRACT_DOCUMENTS = Endpoint(PNCP, _CONTRACT + "/arquivos")
CONTRACT_AMENDMENTS = Endpoint(PNCP, _CONTRACT + "/termos")
AMENDMENT_DOCUMENTS = Endpoint(PNCP, _AMENDMENT + "/arquivos")
