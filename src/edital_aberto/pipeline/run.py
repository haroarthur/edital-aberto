"""Walk a procurement's public links and record all HTTP attempts before modeling them."""
import datetime as dt
from dataclasses import dataclass

from ..model.database import connect, initialize
from ..model.load import materialize
from ..pncp import client, endpoints as e
from ..pncp.identifiers import control_parts, read_json, require
from ..raw.store import Capture, add_batch, add_capture, export_fixture, finish_batch, import_fixture

DEFAULT_CALL_LIMIT = 499


def now():
    return dt.datetime.now(dt.UTC).isoformat(timespec="microseconds")


def control_route(kind, control):
    cnpj, sequence, year, *_ = control_parts(kind, control)
    return dict(cnpj=cnpj, year=int(year), sequence=int(sequence))


class CallLimit(Exception):
    pass


@dataclass
class Ingestion:
    db: object
    batch: int
    budget: int
    calls: int = 0

    def take_slot(self):
        if self.calls == self.budget:
            raise CallLimit
        self.calls += 1

    def walk(self, endpoint, route, *, control=None, owner=(), reason=None, representation="detail"):
        url = endpoint.url(**route)
        page = 1
        while True:
            parameters = endpoint.parameters(page)
            hints = {"owner": owner, "representation": representation}
            started_at = None

            def begin_attempt():
                nonlocal started_at
                self.take_slot()
                started_at = now()

            def record(requested_url, status, headers, body, transport_error):
                public_headers = {key: value for key, value in headers.items()
                                  if key.lower() in {"content-type", "content-length", "date", "location", "retry-after"}}
                attempt = hints | {"requested_at": started_at}
                if transport_error:
                    attempt["transport_error"] = transport_error
                add_capture(self.db, self.batch, Capture(endpoint.name, now(), "http", body, status, control,
                            requested_url, parameters, route, public_headers, attempt))
                self.db.commit()

            try:
                if reason:
                    raise CallLimit
                status, _, body = client.fetch(url, parameters, max_retries=3, before_attempt=begin_attempt,
                                               on_attempt=record)
            except CallLimit:
                add_capture(self.db, self.batch, Capture(endpoint.name, now(), "not_made", None, control=control,
                            url=client.request_url(url, parameters), parameters=parameters, route=route,
                            hints=hints | {"reason": reason or "teto de chamadas atingido"}))
                self.db.commit()
                return
            try:
                payload = read_json(body) if body else None
            except (ValueError, UnicodeError):
                return
            state, rows, more = e.payload_rows(endpoint, status, payload)
            if state != "ok":
                return
            yield from (row for _, row in rows)
            if not more:
                return
            page += 1

    def procurement(self, control):
        route = control_route("compra", control)

        def purchase(endpoint, **options):
            return self.walk(endpoint, route, control=control, **options)

        procurements = list(purchase(e.PROCUREMENT))
        items = list(purchase(e.ITEMS))
        for item in items:
            number = item.get("numeroItem")
            if type(number) is not int or number <= 0:
                continue
            reason = "PNCP informa temResultado=false" if item.get("temResultado") is False else None
            list(self.walk(e.ITEM_RESULTS, route | {"item": number}, control=control, owner=("item", number), reason=reason))
        for endpoint in (e.PROCUREMENT_DOCUMENTS, e.PROCUREMENT_HISTORY, e.BUDGET_SOURCES):
            list(purchase(endpoint))

        contracts = {}

        def track_contracts(rows):
            for row in rows:
                key = row.get("numeroControlePNCP") or row.get("numeroControle")
                if key:
                    contracts[key] = None

        for record in purchase(e.PRICE_RECORDS, representation="linked"):
            key = record.get("numeroControlePNCP") or record.get("numeroControlePNCPAta")
            if not key:
                continue
            number = int(control_parts("ata", key, procurement=control)[-1])
            ata_route = route | {"record": number}
            owner = ("price_record", key)
            list(self.walk(e.PRICE_RECORD, ata_route, control=control))
            for endpoint in (e.PRICE_RECORD_DOCUMENTS, e.PRICE_RECORD_HISTORY):
                list(self.walk(endpoint, ata_route, control=control, owner=owner))
            track_contracts(self.walk(e.PRICE_RECORD_CONTRACTS, ata_route, control=control, owner=owner,
                                      representation="reference"))
        track_contracts(purchase(e.PROCUREMENT_CONTRACTS, representation="linked"))
        for key in contracts:
            contract_route = control_route("contrato", key)
            owner = ("contract", key)
            list(self.walk(e.CONTRACT, contract_route, control=control))
            for endpoint in (e.CONTRACT_DOCUMENTS, e.CONTRACT_HISTORY, e.CONTRACT_COMMITMENTS):
                list(self.walk(endpoint, contract_route, control=control, owner=owner))
            for amendment in self.walk(e.CONTRACT_AMENDMENTS, contract_route, control=control, owner=owner):
                number = amendment.get("sequencialTermoContrato")
                if type(number) is int and number > 0:
                    list(self.walk(e.AMENDMENT_DOCUMENTS, contract_route | {"amendment": number}, control=control,
                                   owner=(*owner, "contract_amendment", number)))

        organization = {"cnpj": route["cnpj"]}
        list(self.walk(e.ORGANIZATION, organization))
        units = {unit["codigoUnidade"] for row in procurements if isinstance(unit := row.get("unidadeOrgao"), dict)
                 and unit.get("codigoUnidade")}
        for unit in sorted(units):
            list(self.walk(e.UNIT, organization | {"unit": unit}))


def ingest(database, controls, *, budget=DEFAULT_CALL_LIMIT):
    require(budget > 0, "limite de chamadas deve ser positivo")
    require(controls and len(set(controls)) == len(controls), "informe controles distintos")
    for control in controls:
        control_parts("compra", control)
    with connect(database) as db:
        initialize(db)
        materialize(db)
        observed_at = now()
        batch = add_batch(db, f"pncp-{observed_at}", observed_at, "Consulta ao PNCP por número de controle.")
        db.commit()
        ingestion = Ingestion(db, batch, budget)
        try:
            for control in controls:
                ingestion.procurement(control)
            for domain in e.DOMAINS:
                list(ingestion.walk(domain, {}))
            finish_batch(db, batch)
        finally:
            materialize(db)
            db.commit()
        states = dict(db.execute("""SELECT state, COUNT(*) FROM response_state s JOIN raw_response r
            ON r.id=s.raw_response_id WHERE r.batch_id=? GROUP BY state""", (batch,)))
        return dict(lote=batch, chamadas=ingestion.calls, respostas=states, controles=list(controls))


def freeze(database, stream):
    with connect(database, readonly=True) as db:
        export_fixture(db, stream)


def rebuild(source, destination, *, fixture=False):
    require(not destination.exists(), "o destino de reconstrução já existe")
    with connect(destination) as output:
        initialize(output)
        if fixture:
            with source.open(encoding="utf-8") as stream:
                import_fixture(output, stream)
        else:
            with connect(source, readonly=True) as db:
                db.execute("BEGIN")
                for row in db.execute("SELECT * FROM observation_batch ORDER BY id"):
                    batch = dict(row)
                    output.execute("INSERT INTO observation_batch VALUES (?,?,?,?,?)", (batch["id"], batch["label"],
                        batch["observed_at"], batch["note"], batch.get("completed", 0)))
                for row in db.execute("SELECT * FROM raw_response ORDER BY id"):
                    output.execute(f"INSERT INTO raw_response VALUES ({','.join('?' for _ in row)})", tuple(row))
        materialize(output)
