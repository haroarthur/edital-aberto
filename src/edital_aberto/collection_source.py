"""Interpret PNCP lists and history without changing the recorded bodies."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .pncp import endpoints as e
from .pncp.identifiers import control_parts, hash_json, linked_procurement, read_json


BRAZIL = ZoneInfo("America/Sao_Paulo")
LIST_KINDS = {
    "updates": "compra", "open_proposals": "compra", "publications": "compra",
    "contract_updates": "contrato", "contract_publications": "contrato", "price_record_updates": "ata",
}
HISTORIES = {"compra": "procurement_history", "contrato": "contract_history", "ata": "price_record_history"}
HISTORY_KIND = {route: kind for kind, route in HISTORIES.items()}
PAGED = set(HISTORY_KIND) | {"items"}
DEFERRED = {"item_results", "contract_history", "contract_documents", "contract_amendments",
            "amendment_documents", "contract_commitments", "price_record_history", "price_record_documents"}


def timestamp(value):
    try:
        moment = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return ""
    return (moment.replace(tzinfo=BRAZIL) if moment.tzinfo is None else moment.astimezone(BRAZIL)).isoformat()


def payload(body):
    try:
        return read_json(body)
    except (ValueError, TypeError):
        return None


def summary(kind, row):
    number = row.get("numeroControlePNCPAta" if kind == "ata" else "numeroControlePNCP")
    control_parts(kind, number)
    parent = number if kind == "compra" else linked_procurement(row)
    return number, {
        "parent": parent, "hash": hash_json(row), "publication": timestamp(row.get("dataPublicacaoPncp")),
        "deadline": timestamp(row.get("dataEncerramentoProposta")),
        "opening": timestamp(row.get("dataAberturaProposta")),
        "mode": row.get("modalidadeId"), "status": row.get("situacaoCompraId"),
    }


def list_page(route, status, body, page):
    if status == 204:
        return 0, 0, {}
    answer = payload(body) if status == 200 else None
    if not isinstance(answer, dict):
        return None
    pages, total = answer.get("totalPaginas"), answer.get("totalRegistros")
    disposition, received, _ = e.payload_rows(e.REGISTRY[route], status, answer)
    if (disposition not in {"ok", "empty"} or type(pages) is not int or pages < 0
            or type(total) is not int or total < 0 or answer.get("numeroPagina") != page
            or (page <= pages and total and not received)):
        return None
    try:
        rows = dict(summary(LIST_KINDS[route], row) for _, row in received)
    except (ValueError, AttributeError):
        return None
    return pages, total, rows


def dates(start, end):
    return dict(dataInicial=start.strftime("%Y%m%d"), dataFinal=end.strftime("%Y%m%d"))


def anniversary(day, years):
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def open_filters(day):
    return {"dataFinal": date(day.year + e.OPEN_PROPOSALS.horizon_years - 1, 12, 31).strftime("%Y%m%d")}


def request(route, control, page, argument):
    endpoint = e.REGISTRY[route]
    if route in LIST_KINDS:
        return endpoint.url(), endpoint.parameters(page, **argument)
    kind = "ata" if route.startswith("price_record_") else "contrato" if (
        route.startswith("contract_") or route == "amendment_documents") else "compra"
    cnpj, sequence, year, *record = control_parts(kind, control)
    identifiers = dict(cnpj=cnpj, sequence=int(sequence), year=int(year))
    if record:
        identifiers["record"] = int(record[0])
    if route == "item_results":
        identifiers["item"] = argument
    if route == "amendment_documents":
        identifiers["amendment"] = argument
    return endpoint.url(**identifiers), ({"pagina": page, "tamanhoPagina": e.COLLECTION_PAGE_SIZE}
                                          if route in PAGED else {})


# A part can have several independently removed records, particularly results of the same item.
EVENTS = {
    1: ("compra", None, ()), 2: ("ata", None, ()), 3: ("contrato", None, ()),
    4: ("compra", "items", ("itemNumero",)),
    5: ("compra", "item_results", ("itemNumero", "itemResultadoSequencial")),
    6: ("compra", "procurement_documents", ("documentoSequencial",)),
    7: ("ata", "price_record_documents", ("documentoAtaSequencial",)),
    8: ("contrato", "contract_documents", ("sequencialDocumentoContrato",)),
    9: ("contrato", "contract_amendments", ("sequencialTermoContrato",)),
    10: ("contrato", "amendment_documents", ("sequencialTermoContrato", "sequencialDocumentoTermoContrato")),
    17: ("contrato", "contract_commitments", ("sequencialEmpenho",)),
}


def history_events(route, control, events, latest):
    kind = HISTORY_KIND[route]
    cnpj, sequence, year, *record = control_parts(kind, control)
    prefix = "contrato" if kind == "contrato" else "compra"
    expected = {f"{prefix}OrgaoCnpj": cnpj, f"{prefix}Ano": int(year), f"{prefix}Sequencial": int(sequence)}
    if record:
        expected["ataSequencial"] = int(record[0])
    accepted = {}
    for event in events:
        if any(event.get(field) != value for field, value in expected.items()):
            return False
        category = event.get("categoriaLogManutencao")
        when = timestamp(event.get("logManutencaoDataInclusao"))
        if not when or type(category) is not int:
            return False
        spec = EVENTS.get(category)
        if spec is None or spec[0] != kind:
            key, part, arg = f"unmapped:{category}", None, None
        else:
            _, part, fields = spec
            numbers = [event.get(field) for field in fields]
            if any(type(number) is not int for number in numbers):
                return False
            key = ":".join(map(str, [category, *numbers]))
            arg = numbers[0] if part in {"item_results", "amendment_documents"} else None
        action = event.get("tipoLogManutencao")
        if type(action) is not int:
            return False
        mark = [when, action, hash_json(event)]
        previous = accepted.get(key, latest.get(key))
        if previous is None or mark >= previous[:3]:
            accepted[key] = [*mark, part, arg, event.get("justificativa") if action == 2 else None]
    latest.update(accepted)
    return True
