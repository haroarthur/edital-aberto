"""Public PNCP read contracts shared by the HTTP client and SQLite metadata."""
import re
from dataclasses import asdict, dataclass
from string import Formatter
from typing import Literal
from urllib.parse import quote

from .identifiers import read_json

PNCP_ORIGIN = "https://www.pncp.gov.br"
CONSULTATION = f"{PNCP_ORIGIN}/api/consulta"
PNCP = f"{PNCP_ORIGIN}/api/pncp"
INTERVALS = {CONSULTATION: 4.5, PNCP: 1.0}


@dataclass(frozen=True)
class Pagination:
    shape: Literal["envelope", "array"]
    page_size: int
    page_parameter: str = "pagina"
    size_parameter: str = "tamanhoPagina"
    remaining_field: str = "paginasRestantes"
    default_size: int = 10


@dataclass(frozen=True)
class Endpoint:
    name: str
    api: str
    path: str
    shape: Literal["object", "array", "envelope"]
    table: str | None = None
    pagination: Pagination | None = None
    query: tuple[str, ...] = ()
    empty_statuses: tuple[int, ...] = ()
    empty_meaning: str = "Nenhum detalhe confirmado; não prova exclusão."
    not_found_message: str | None = None
    horizon_years: int | None = None

    def url(self, **identifiers):
        parts = {key: quote(str(value), safe="") for key, value in identifiers.items()}
        return f"{self.api}/v1{self.path.format(**parts)}"

    def parameters(self, page=1, **filters):
        if filters.keys() - set(self.query):
            raise ValueError(f"parâmetro desconhecido: {self.name}")
        if self.pagination:
            pagination = self.pagination
            filters.update({pagination.page_parameter: page, pagination.size_parameter: pagination.page_size})
        return filters

    def metadata(self):
        metadata = asdict(self)
        metadata["parameters"] = {"path": [field for _, field, _, _ in Formatter().parse(self.path) if field],
                                  "query": self.query}
        return metadata


REGISTRY = {}


def endpoint(name, path, shape, table=None, *, api=PNCP, paging=None, empty=(), meaning=None, **kwargs):
    if shape != "object" and meaning is None:
        meaning = "Nenhum registro devolvido neste escopo; não prova exclusão."
    if meaning is not None:
        kwargs["empty_meaning"] = meaning
    result = Endpoint(name, api, path, shape, table, paging, empty_statuses=empty, **kwargs)
    if name in REGISTRY:
        raise ValueError(f"rota duplicada: {name}")
    REGISTRY[name] = result
    return result


_ENVELOPE = Pagination("envelope", 50)
_ORGANIZATION = "/orgaos/{cnpj}"
_PROCUREMENT = _ORGANIZATION + "/compras/{year}/{sequence}"
_PRICE_RECORD = _PROCUREMENT + "/atas/{record}"
_CONTRACTS = _ORGANIZATION + "/contratos"
_CONTRACT = _CONTRACTS + "/{year}/{sequence}"
_AMENDMENT = _CONTRACT + "/termos/{amendment}"
_LIST_FILTERS = ("dataFinal", "codigoModalidadeContratacao", "uf")

PUBLICATIONS = endpoint("publications", "/contratacoes/publicacao", "envelope", "procurement", api=CONSULTATION,
                        paging=_ENVELOPE, empty=(204,), query=("dataInicial", *_LIST_FILTERS))
UPDATES = endpoint("updates", "/contratacoes/atualizacao", "envelope", "procurement", api=CONSULTATION,
                   paging=_ENVELOPE, empty=(204,), query=("dataInicial", *_LIST_FILTERS))
OPEN_PROPOSALS = endpoint("open_proposals", "/contratacoes/proposta", "envelope", "procurement", api=CONSULTATION,
                          paging=_ENVELOPE, empty=(204,), query=_LIST_FILTERS, horizon_years=3)
ORGANIZATION = endpoint("organization", _ORGANIZATION, "object", "organization")
UNIT = endpoint("unit", _ORGANIZATION + "/unidades/{unit}", "object", "unit")
PROCUREMENT = endpoint("procurement", _PROCUREMENT, "object", "procurement", api=CONSULTATION)
PROCUREMENT_HISTORY = endpoint("procurement_history", _PROCUREMENT + "/historico", "array", "event", empty=(204,))
PROCUREMENT_DOCUMENTS = endpoint("procurement_documents", _PROCUREMENT + "/arquivos", "array", "document", empty=(204,))
ITEMS = endpoint("items", _PROCUREMENT + "/itens", "array", "item", paging=Pagination("array", 10), empty=(204,))
# /resultados ignores page parameters and would return the same rows on every page.
ITEM_RESULTS = endpoint("item_results", _PROCUREMENT + "/itens/{item}/resultados", "array", "item_result", empty=(204,))
BUDGET_SOURCES = endpoint("budget_sources", _PROCUREMENT + "/fonte-orcamentaria", "array", empty=(204,))
PRICE_RECORDS = endpoint("price_records", _PROCUREMENT + "/atas", "envelope", "price_record", paging=_ENVELOPE, empty=(204,))
PRICE_RECORD = endpoint("price_record", _PRICE_RECORD, "object", "price_record")
PRICE_RECORD_HISTORY = endpoint("price_record_history", _PRICE_RECORD + "/historico", "array", "event", empty=(204,))
PRICE_RECORD_DOCUMENTS = endpoint("price_record_documents", _PRICE_RECORD + "/arquivos", "array", "document", empty=(204,))
PRICE_RECORD_PARTIES = endpoint("price_record_parties", _PRICE_RECORD + "/partesenvolvidas", "envelope", "price_record_party",
                                paging=_ENVELOPE, empty=(204,))
PRICE_RECORD_CONTRACTS = endpoint("price_record_contracts", _PRICE_RECORD + "/contratos", "envelope", "contract",
                                  paging=_ENVELOPE, empty=(204,))
PROCUREMENT_CONTRACTS = endpoint("procurement_contracts", _CONTRACTS + "/contratacao/{year}/{sequence}", "envelope",
                                "contract", paging=_ENVELOPE, empty=(204,), not_found_message="não há contrato")
CONTRACT = endpoint("contract", _CONTRACT, "object", "contract")
CONTRACT_HISTORY = endpoint("contract_history", _CONTRACT + "/historico", "array", "event", empty=(204,))
CONTRACT_DOCUMENTS = endpoint("contract_documents", _CONTRACT + "/arquivos", "array", "document", empty=(204,))
CONTRACT_AMENDMENTS = endpoint("contract_amendments", _AMENDMENT.rsplit("/", 1)[0], "array", "contract_amendment", empty=(204,))
CONTRACT_COMMITMENTS = endpoint("contract_commitments", _CONTRACT + "/empenhos", "envelope", paging=_ENVELOPE,
                               empty=(204,), not_found_message="nenhum empenho do contrato encontrado")
CONTRACT_INVOICES = endpoint("contract_invoices", _CONTRACT + "/instrumentocobranca", "array", "invoice", empty=(204,))
AMENDMENT_DOCUMENTS = endpoint("amendment_documents", _AMENDMENT + "/arquivos", "array", "document", empty=(204,))

DOMAINS = tuple(endpoint(name, "/" + path, "array", "domain_code", empty=(204,)) for name, path in (
    ("modalities", "modalidades"), ("bidding_modes", "modos-disputas"), ("budget_source_codes", "fontes-orcamentarias"),
    ("award_criteria", "criterios-julgamentos"), ("catalogs", "catalogos"), ("company_sizes", "portes-empresa"),
    ("contract_types", "tipos-contratos"), ("document_types", "tipos-documentos"), ("legal_bases", "amparos-legais"),
    ("legal_forms", "naturezas-juridicas"), ("notice_types", "tipos-instrumentos-convocatorios"),
    ("party_types", "tipos-parte-envolvida"), ("result_statuses", "situacoes-compra-item-resultado"),
    ("plan_item_categories", "categoriaItemPcas"),
))


def decode_payload(body):
    try:
        return read_json(body)
    except (ValueError, TypeError, RecursionError):
        return None


# The address a listed file must give. No host it admits can make urlsplit raise.
FILE_ADDRESS = r"^https://[A-Za-z0-9.-]+([/?#]|$)"
# names_a_file again, for the queries that read recorded answers: the tables and the recovery of a lost state.
NAMES_A_FILE_SQL = f"""CREATE TEMP MACRO names_a_file(file) AS
    coalesce(regexp_matches(coalesce(nullif(file->>'url', ''), file->>'uri'), '{FILE_ADDRESS}'), false)
    AND coalesce(json_type(file, '$.titulo'), 'NULL') IN ('VARCHAR', 'NULL')"""


def names_a_file(row):
    """A listed file gives its address and, when it has a title, a text one."""
    url = row.get("url") or row.get("uri")
    return isinstance(url, str) and bool(re.match(FILE_ADDRESS, url)) and isinstance(row.get("titulo"), str | None)


def party_page_totals(answer, page):
    """The page and row totals a whole page reports, or None. Every page of one reading must report the same two."""
    if not isinstance(answer, dict) or answer.get("numeroPagina") != page:
        return None
    pages, remaining, total = (answer.get(key) for key in ("totalPaginas", "paginasRestantes", "totalRegistros"))
    size = PRICE_RECORD_PARTIES.pagination.page_size
    if (any(type(value) is not int or value < 0 for value in (pages, remaining, total))
            or pages != -(-total // size) or remaining != max(0, pages - page) or page > max(1, pages)
            or not isinstance(rows := answer.get("data"), list) or len(rows) != max(0, min(size, total - (page - 1) * size))):
        return None
    return pages, total


def payload_rows(endpoint, status, payload, *, paged=True):
    """Return (state, rows with JSON Pointer locations, another page).

    A reader that does not follow the pages passes paged=False and does not need the count of those left.
    """
    if status in endpoint.empty_statuses:
        return "empty", (), False
    if status == 404 and endpoint.not_found_message and isinstance(payload, dict):
        message = payload.get("message")
        if isinstance(message, str) and endpoint.not_found_message in message.casefold():
            return "empty", (), False
    if status != 200:
        return "failed", (), False
    if payload is None:
        return "null", (), False
    if endpoint.shape == "object":
        return ("ok", (("", payload),), False) if isinstance(payload, dict) else ("invalid", (), False)
    base, rows, more = "", payload, False
    if endpoint.shape == "envelope":
        if not isinstance(payload, dict):
            return "invalid", (), False
        if "data" not in payload:
            return "absent", (), False
        base, rows = "/data", payload["data"]
        if type(remaining := payload.get(endpoint.pagination.remaining_field)) is int:
            more = remaining > 0
        elif rows and paged:
            return "invalid", (), False
    if rows is None:
        return "null", (), False
    if not isinstance(rows, list) or (more and not rows) or not all(isinstance(row, dict) for row in rows):
        return "invalid", (), False
    if endpoint.table == "document" and not all(map(names_a_file, rows)):
        return "invalid", (), False
    if endpoint.shape == "array" and endpoint.pagination:
        more = len(rows) >= endpoint.pagination.page_size
    return ("ok" if rows else "empty"), tuple((f"{base}/{i}", row) for i, row in enumerate(rows)), more


COLLECTION_PAGE_SIZE = 500
COLLECTION_INTERVALS = {"updates": 3.1, "publications": 3.1, "open_proposals": 3.1, "procurement": 3.1,
                        "contract_updates": 1.05, "price_record_updates": 1.05,
                        "contract_publications": 1.05}
DETAIL_INTERVAL = 1 / 2.8
_CONTRACT_LIST = Pagination("envelope", COLLECTION_PAGE_SIZE)
_CONTRACT_DATES = ("dataInicial", "dataFinal")
CONTRACT_UPDATES = endpoint("contract_updates", "/contratos/atualizacao", "envelope", api=CONSULTATION,
                            paging=_CONTRACT_LIST, empty=(204,), query=_CONTRACT_DATES)
PRICE_RECORD_UPDATES = endpoint("price_record_updates", "/atas/atualizacao", "envelope", api=CONSULTATION,
                                paging=_CONTRACT_LIST, empty=(204,), query=_CONTRACT_DATES)
CONTRACT_PUBLICATIONS = endpoint("contract_publications", "/contratos", "envelope", api=CONSULTATION,
                                 paging=_CONTRACT_LIST, empty=(204,), query=_CONTRACT_DATES)
