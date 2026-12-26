"""Interpret PNCP lists and history without changing the recorded bodies."""
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .pncp import endpoints as e
from .pncp.identifiers import control_parts, linked_procurement, read_json


BRAZIL = ZoneInfo("America/Sao_Paulo")
LIST_KINDS = {
    "updates": "compra", "open_proposals": "compra", "publications": "compra",
    "contract_updates": "contrato", "contract_publications": "contrato", "price_record_updates": "ata",
}
# These bring what changed on a day. The others are only compared with the archive.
UPDATE_LISTS = "updates", "contract_updates", "price_record_updates"
HISTORIES = {"compra": "procurement_history", "contrato": "contract_history", "ata": "price_record_history"}
HISTORY_KIND = {route: kind for kind, route in HISTORIES.items()}
ADDRESSES = {"compra": "procurement", "contrato": "contract", "ata": "price_record"}
PAGED = set(HISTORY_KIND) | {"items"}


@dataclass(frozen=True)
class Page:
    pages: int
    total: int | None
    rows: dict
    unreadable: tuple = ()  # the control number each row that could not be read gives itself


def local(value):
    """PNCP's time as Brazilian wall-clock text, which sorts in time order."""
    try:
        moment = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return ""
    return (moment.astimezone(BRAZIL).replace(tzinfo=None) if moment.tzinfo else moment).isoformat()


def payload(body):
    try:
        return read_json(body)
    except (ValueError, TypeError):
        return None


def kind_of(control):
    return "contrato" if control[14:17] == "-2-" else "ata" if control.count("-") == 3 else "compra"


def number_field(kind):
    return "numeroControlePNCPAta" if kind == "ata" else "numeroControlePNCP"


def summary(kind, row):
    number = row.get(number_field(kind))
    control_parts(kind, number)
    publication = local(row.get("dataPublicacaoPncp"))
    return number, {
        "parent": number if kind == "compra" else linked_procurement(row),
        "publication": publication, "updated": local(row.get("dataAtualizacaoGlobal")),
        "opening": max(publication, local(row.get("dataAberturaProposta"))), "deadline": local(row.get("dataEncerramentoProposta")),
    }


def list_page(route, status, body, page):
    """Read one page of a list, or None when it does not carry the rows its own header announces.

    A row that cannot be read is left out and named. Several rows of which none can be read are another format of the
    list, not bad rows, so that page is None too. A page past the end of a list that shrank is empty and says nothing about the total.
    """
    if status == 204:
        return Page(0, 0 if page == 1 else None, {})
    answer = payload(body) if status == 200 else None
    if not isinstance(answer, dict):
        return None
    pages, total, received = answer.get("totalPaginas"), answer.get("totalRegistros"), answer.get("data")
    size = e.REGISTRY[route].pagination.page_size
    if (type(pages) is not int or type(total) is not int or answer.get("numeroPagina") != page
            or not isinstance(received, list) or pages != -(-total // size)
            or len(received) != max(0, min(size, total - size * (page - 1)))
            or not all(isinstance(row, dict) for row in received)):
        return None
    kind, rows, unreadable = LIST_KINDS[route], {}, []
    for row in received:
        try:
            number, facts = summary(kind, row)
            rows[number] = facts
        except ValueError:
            unreadable.append(str(row.get(number_field(kind))))
    if len(unreadable) > 1 and not rows:
        return None
    return Page(pages, total if pages or page == 1 else None, rows, tuple(unreadable))


def scope_of(route, filters):
    return f"{route}:{filters.get('codigoModalidadeContratacao', '')}"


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
    cnpj, sequence, year, *record = control_parts(kind_of(control), control)
    identifiers = dict(cnpj=cnpj, sequence=int(sequence), year=int(year), item=argument, amendment=argument)
    if record:
        identifiers["record"] = int(record[0])
    if route in PAGED:
        return endpoint.url(**identifiers), {"pagina": page, "tamanhoPagina": e.COLLECTION_PAGE_SIZE}
    if endpoint == e.PRICE_RECORD_PARTIES:
        return endpoint.url(**identifiers), endpoint.parameters(page)
    return endpoint.url(**identifiers), {"pagina": page} if page > 1 else {}


# What an event of each category changes: the history it belongs to, the route that brings the part and the item or
# amendment whose address is read. Without a route, the event is about the record itself.
EVENTS = {
    1: ("compra", None, None), 2: ("ata", None, None), 3: ("contrato", None, None),
    4: ("compra", "items", None), 5: ("compra", "item_results", "itemNumero"),
    6: ("compra", "procurement_documents", None), 7: ("ata", "price_record_documents", None),
    8: ("contrato", "contract_documents", None), 9: ("contrato", "contract_amendments", None),
    10: ("contrato", "amendment_documents", "sequencialTermoContrato"),
    15: ("contrato", "contract_invoices", None), 17: ("contrato", "contract_commitments", None),
}
DELETION = 2


def changes(control, events, after):
    """The parts with an event since a day, the record's own last event, and the categories nobody reads yet.

    None when the answer is not this record's history. A removal also changes its part: only a newer answer from the same
    address shows that the row is gone.
    """
    kind = kind_of(control)
    cnpj, sequence, year, *record = control_parts(kind, control)
    prefix = "contrato" if kind == "contrato" else "compra"
    expected = {f"{prefix}OrgaoCnpj": cnpj, f"{prefix}Ano": int(year), f"{prefix}Sequencial": int(sequence)}
    if record:
        expected["ataSequencial"] = int(record[0])
    parts, unread, own = set(), set(), ("", 0)
    for event in events:
        when, category, action = (local(event.get("logManutencaoDataInclusao")), event.get("categoriaLogManutencao"),
                                  event.get("tipoLogManutencao"))
        if not when or type(action) is not int or any(event.get(field) != value for field, value in expected.items()):
            return None
        owner, route, field = EVENTS.get(category, (None, None, None))
        if owner != kind:
            unread.add(category)
        elif route is None:
            own = max(own, (when, action))
        elif when >= after:
            if field and type(event.get(field)) is not int:
                return None
            parts.add(f"{route}:{event[field]}" if field else route)
    return parts, own, unread
