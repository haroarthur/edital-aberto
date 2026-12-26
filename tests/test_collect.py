"""What the collector promises in specs/collection.md, on answers recorded from PNCP."""
import gzip
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from itertools import count
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import duckdb
import pytest

from edital_aberto import cli
from edital_aberto import collect as collection
from edital_aberto import collection_record as record
from edital_aberto.collection_source import list_page
from edital_aberto.mcp.service import Reader
from edital_aberto.pncp import client
from edital_aberto.tables import __main__ as table_cli
from edital_aberto.tables.__main__ import build


DAY = date(2026, 12, 22)
EVE = date(2026, 12, 21)
NOW = datetime(2026, 12, 23, 6, tzinfo=UTC)
READ = datetime(2026, 12, 22, 9, tzinfo=UTC)
UPDATES, OPEN_LIST, PUBLICATIONS = (f"contratacoes/{name}" for name in ("atualizacao", "proposta", "publicacao"))
CONTRACT_UPDATES, CONTRACTS, ATA_UPDATES = "contratos/atualizacao", "contratos", "atas/atualizacao"
CLOSED_ON_DAY = "06928790000156-1-000051/2026"
CLOSED_BEFORE = "92963560000160-1-001683/2026"
OPEN = "77778819000109-1-000043/2026"
DELETED = "13099395000173-1-000112/2026"
COMMITTED = "29406625000130-2-000136/2026"
ORIGIN = "https://www.pncp.gov.br"
SAMPLE = Path(__file__).parent / "fixtures/pncp/collection/december-22.json.gz"
ATA_PAGE = Path(__file__).parent / "fixtures/pncp/live/ata-page.json"


@pytest.fixture(scope="module")
def captures():
    with gzip.open(SAMPLE, "rt", encoding="utf-8") as stream:
        return {int(n): row for n, row in json.load(stream).items()}


class Killed(BaseException):
    """The end of a process that nothing can catch."""


class Pncp:
    """PNCP at one moment: its recorded answers by address, lists made of recorded rows, and 204 where it has nothing."""

    def __init__(self, captures, *recorded):
        self.captures, self.now, self.calls, self.answered = captures, NOW, [], Counter()
        self.answers = {captures[n]["url"]: (captures[n]["status"], captures[n].get("body", "").encode()) for n in recorded}
        self.lists = {}
        self.stop = lambda path: None

    def __call__(self, url, params, *, before_attempt, on_attempt, **_):
        before_attempt()
        address = client.request_url(url, params)
        parts = urlsplit(address)
        path, query = parts.path.split("/v1/")[1], dict(parse_qsl(parts.query))
        self.stop(path)
        self.calls.append((path, query))
        answer = self.answers.get(address.removeprefix(ORIGIN))
        if answer is None and (path, query.get("codigoModalidadeContratacao")) in self.lists:
            answer = self.lists[path, query.get("codigoModalidadeContratacao")](int(query["pagina"]), int(query["tamanhoPagina"]))
        status, body = answer or (204, b"")
        self.answered[address.split("/v1/")[1], status, body] += 1
        on_attempt(address, status, {}, body, None)
        return status, {}, body

    def show(self, path, rows, *, mode=None, total=None):
        """Serve a list. A callable in place of the rows sees each page asked for."""
        def answer(page, size):
            found = rows(page) if callable(rows) else rows
            return listed(found[size * (page - 1):size * page], len(found) if total is None else total, page, size)
        self.lists[path, mode and str(mode)] = answer

    def history(self, control, *events):
        self.answers[address(control, "historico?pagina=1&tamanhoPagina=500")] = 200, json.dumps(
            [event(self.captures, control, *one) for one in events]).encode()

    def paths(self, *, details=False):
        return [path for path, _ in self.calls if (of_record(path) if details else not path.startswith("orgaos/"))]

    def details(self):
        """The parts asked for, by the record's address."""
        return [tuple(path.removeprefix("orgaos/").rsplit("/", 1)) for path in self.paths(details=True)]


def of_record(path):
    """Whether an address is of a tender, a contract or an ata, and not of a registry."""
    return bool(re.search("^orgaos/[^/]+/(compras|contratos)/", path))


def listed(rows, total, page, size):
    pages = -(-total // size)
    if not rows:
        return 204, b""
    return 200, json.dumps(dict(data=rows, totalRegistros=total, totalPaginas=pages, numeroPagina=page,
                                paginasRestantes=pages - page, empty=False)).encode()


def address(control, tail=""):
    cnpj, sequence, year, ata = re.fullmatch(r"(\d{14})-[12]-(\d{6})/(\d+)(?:-(\d{6}))?", control).groups()
    path = f"/api/pncp/v1/orgaos/{cnpj}/{'contratos' if '-2-' in control else 'compras'}/{year}/{int(sequence)}"
    return "/".join(filter(None, [path, ata and f"atas/{int(ata)}", tail]))


def asked(control, part):
    return address(control, part).removeprefix("/api/pncp/v1/orgaos/").rsplit("/", 1)


def event(captures, control, category, action, when, numbers={}):
    """A recorded event with the identity, the kind and the date of another."""
    contract = "-2-" in control
    recorded = json.loads(captures[53 if contract else 385]["body"])[0]
    prefix = "contrato" if contract else "compra"
    ata = {"ataSequencial": int(control[-6:])} if control.count("-") == 3 else {}
    return recorded | ata | {
        f"{prefix}OrgaoCnpj": control[:14], f"{prefix}Sequencial": int(control[17:23]), f"{prefix}Ano": int(control[24:].split("-")[0]),
        "categoriaLogManutencao": category, "tipoLogManutencao": action, "logManutencaoDataInclusao": when} | numbers


def rows_of(captures, number):
    return json.loads(captures[number]["body"])["data"]


def row_of(captures, control):
    return next(row for number in (69, 73, 216, 95, 315) for row in rows_of(captures, number) if row["numeroControlePNCP"] == control)


def open_rows(captures):
    """The recorded rows that the list of open proposals shows at NOW."""
    return [row for number in (95, 315, 216, 73) for row in rows_of(captures, number)
            if row["situacaoCompraId"] == 1 and row["dataEncerramentoProposta"]
            and row["dataAberturaProposta"] < "2026-12-23T03:00:00" < row["dataEncerramentoProposta"]]


def run(folder, pncp, *, day=DAY):
    return collection.collect(folder, day, 30, transport=pncp, now=lambda: pncp.now)


def told(rows, *, seen_at=READ, history_at=READ):
    """The answers that bring these rows and their histories to the tables."""
    for row in rows:
        control = row.get("numeroControlePNCPAta") or row["numeroControlePNCP"]
        yield ("contract_updates" if "-2-" in control else "updates",
               f"https://pncp.gov.br/api/consulta/v1/lista?dataInicial=20261220&pagina=1", seen_at, 200, json.dumps(dict(data=[row])).encode())
        if history_at:
            yield "contract_history" if "-2-" in control else "procurement_history", ORIGIN + address(control, "historico?pagina=1"), history_at, 204, b""


def tables(folder, *answers, day=DAY):
    """Publish a day with these answers, read by an earlier collection."""
    earlier = folder / "earlier"
    with record.staging(earlier) as staged:
        (staged / f"{day}.jsonl").write_bytes(b"".join(map(record.encode, answers)))
    build(folder / "public", [record.join_day(earlier, day)])


def removal(folder, day, control):
    """How the tables tell that a record left, once this day of the record is in them."""
    from edital_aberto.tables.archive import attach_lake, load_extensions
    build(folder / "public", [record.join_day(folder, day)])
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder / "public", alias="lake", read_only=True)
        return db.execute("SELECT gone_by, strftime(gone AT TIME ZONE 'America/Sao_Paulo', '%Y-%m-%dT%H:%M:%S') FROM lake.records WHERE control = ?",
                          [control]).fetchone()


def at_rest(folder, pncp, **changes):
    """Leave a folder as the runs of the day before would: every list closed and nothing to compare this month."""
    lists, now, pncp.lists, pncp.now = pncp.lists, pncp.now, {}, pncp.now - timedelta(days=1)
    run(folder, pncp, day=EVE)
    pncp.lists, pncp.now = lists, now
    pncp.calls.clear()
    file = folder / "state.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | dict(month=dict(month="2026-12-01", done=True)) | changes))


def recorded(folder):
    """Every answer kept, joined or still staged, as (path and query, status, body)."""
    with duckdb.connect() as db:
        rows = [row for path in record.record_files(folder)
                for row in db.execute("SELECT url, status, body FROM read_parquet(?)", [str(path)]).fetchall()]
    for log in [*folder.glob("staged/*.jsonl"), *folder.glob("staged/*.partial")]:
        with log.open("rb") as lines:
            rows += [(url, status, body) for _, url, _, status, body in map(record.decode, lines)]
    return [(url.split("/v1/")[1], status, body) for url, status, body in rows]


# What a run costs


def test_an_hour_without_news_calls_nothing_and_does_not_open_the_archive(tmp_path, captures):
    """Review: recurring work follows what changed and what is outstanding, not the size of the archive."""
    pncp = Pncp(captures, 69)
    run(tmp_path, pncp)
    before = (tmp_path / "state.json").read_bytes()
    pncp.calls.clear()
    (tmp_path / "public").mkdir()
    (tmp_path / "public/edital.ducklake").write_text("an index that cannot be opened")
    pncp.now += timedelta(hours=1)
    assert run(tmp_path, pncp)["usage"]["routes"] == {}
    assert pncp.calls == [] and (tmp_path / "state.json").read_bytes() == before
    # Prove the corrupt catalog actually fails if Index tries to open it (never swallowed as empty).
    from edital_aberto.collection_index import Index
    with pytest.raises((duckdb.Error, ValueError, OSError)):
        Index(tmp_path / "public", tmp_path / ".spill")


def test_the_state_forgets_what_the_tables_show(tmp_path, captures):
    """Review: no second catalogue of the archive in the operational state."""
    pncp = Pncp(captures, 69, 73, 216)
    at_rest(tmp_path, pncp)
    admitted = [row for number in (69, 73, 216) for row in rows_of(captures, number)
                if (row["dataEncerramentoProposta"] or "") > max(row["dataPublicacaoPncp"], "2026-12-21T00:00:00")]
    assert run(tmp_path, pncp)["awaiting_tables"] == len(admitted) > 0
    build(tmp_path / "public", [record.join_day(tmp_path, DAY)])
    pncp.show(UPDATES, [row_of(captures, CLOSED_BEFORE)], mode=3)
    pncp.now += timedelta(days=1)
    assert run(tmp_path, pncp, day=DAY + timedelta(days=1))["awaiting_tables"] == 0
    assert not re.findall(r"\d{14}-\d-\d{6}/\d{4}", (tmp_path / "state.json").read_text())


# What a list proves


@pytest.mark.parametrize("total", [2, 60])
def test_a_page_with_fewer_rows_than_it_reports_does_not_close_the_first_open_list(tmp_path, captures, total):
    """Review: an answer that reported two records and brought one was accepted and released the lists that depend on it."""
    pncp, rows = Pncp(captures), open_rows(captures)[:total]
    pncp.show(OPEN_LIST, rows[:-1], total=total)
    result = run(tmp_path, pncp)
    assert "checked" not in result["open"] and result["linked_lists_waiting_for"] == ["open_proposals"]
    assert not result["ready_to_join"]
    assert not {CONTRACT_UPDATES, ATA_UPDATES, PUBLICATIONS, CONTRACTS} & set(pncp.paths())
    pncp.show(OPEN_LIST, rows)
    result = run(tmp_path, pncp)
    assert result["open"] == {"checked": "2026-12-23"} and result["linked_lists_waiting_for"] == []
    assert (result["comparisons"]["open"]["total"], result["comparisons"]["open"]["verified"]) == (total, True)
    assert {CONTRACT_UPDATES, ATA_UPDATES, PUBLICATIONS, CONTRACTS} <= set(pncp.paths())


def test_the_first_monthly_round_waits_for_the_open_list_and_reaches_the_oldest_tender(tmp_path, captures):
    """Review: the monthly range was set from a partial catalogue after the first open list had failed."""
    pncp, rows = Pncp(captures, 69), open_rows(captures)[:100]
    # The last page answers, and then the first one fails.
    pncp.lists[OPEN_LIST, None] = lambda page, size: (
        (500, b"") if pncp.paths().count(OPEN_LIST) > 2 else listed(rows[size * (page - 1):size * page], len(rows), page, size))
    result = run(tmp_path, pncp)
    assert result["awaiting_tables"] > 1 and result["month"] is None
    assert not {PUBLICATIONS, CONTRACTS} & set(pncp.paths())
    pncp.show(OPEN_LIST, rows)
    assert run(tmp_path, pncp)["month"]["oldest"] == "2023-03-24"
    for _ in range(30):
        pncp.now += timedelta(days=1)
        month = run(tmp_path, pncp)["month"]
    assert month["done"]
    ranges = [(query["dataInicial"], query["dataFinal"]) for path, query in pncp.calls if path == CONTRACTS]
    first, last = map(sorted, zip(*ranges))
    assert (len(ranges), first[0], last[-1]) == (31, "20230324", "20261222")
    assert ranges == sorted(ranges, reverse=True)
    following = [(datetime.strptime(day, "%Y%m%d") + timedelta(days=1)).strftime("%Y%m%d") for day in last]
    assert first[1:] == following[:-1]


def test_a_row_that_leaves_a_closed_day_is_not_lost_and_the_last_total_counts(tmp_path, captures):
    """specs/collection.md: a list that changes while it is read loses no record."""
    rows = rows_of(captures, 73) + rows_of(captures, 216)
    pncp = Pncp(captures)
    # A tender that changes again leaves the day before the first page is read the second time, and the rest moves back.
    pncp.lists[UPDATES, "7"] = lambda page, size: (
        listed(rows[:size], len(rows), 1, size) if len([q for p, q in pncp.calls if p == UPDATES and q["codigoModalidadeContratacao"] == "7"]) == 1
        else listed(rows[50:], len(rows), 2, size) if page == 2 else listed(rows[1:51], len(rows) - 1, 1, size))
    result = run(tmp_path, pncp)["lists"]["updates:7"]
    assert result == dict(day="2026-12-22", total=86, distinct=86, difference=0, traversed=True, verified=True, error=None)
    assert [query["pagina"] for path, query in pncp.calls if query.get("codigoModalidadeContratacao") == "7" and path == UPDATES] == ["1", "2", "1"]


@pytest.mark.parametrize("first", [False, True])
def test_an_open_tender_pushed_onto_a_page_already_read_is_not_missing(tmp_path, captures, first):
    """Review: a moving list hid open tenders, and the count alone did not show it, least of all in the first list."""
    rows = open_rows(captures)[:62]
    moved, entered, left = rows[49]["numeroControlePNCP"], rows[61], rows[60]
    pncp = Pncp(captures)
    if not first:
        at_rest(tmp_path, pncp, open=dict(checked="2026-12-16"))
        tables(tmp_path, *told(row for row in rows if row is not entered))
    before = rows[:60] + [left]
    # After the last page, one tender is revoked there and a new one enters at the top: the total stays the same.
    after = [entered] + rows[:60]
    pncp.show(OPEN_LIST, lambda page: after if pncp.paths().count(OPEN_LIST) > 2 else before)
    result = run(tmp_path, pncp)["comparisons"]["open"]
    assert (result["total"], result["verified"], result["missing"]) == (61, True, 0)
    assert (tuple(asked(moved, "historico")) in pncp.details()) == first


@pytest.mark.parametrize("first, withheld", [(False, 0), (True, 0), (True, 1)])
def test_the_open_list_ends_while_tenders_keep_entering(tmp_path, captures, first, withheld):
    """A simulated national day: in working hours a tender always enters during a reading, and the first list never ended."""
    pncp, rows = Pncp(captures), sorted(open_rows(captures), key=lambda row: row["dataEncerramentoProposta"], reverse=True)
    # The last of these closes at 08:30, between the two readings.
    gone, late, rows = rows[0], rows[1:-60], rows[-60:]
    if not first:
        at_rest(tmp_path, pncp, open=dict(checked="2026-12-16"))
        tables(tmp_path, *told([gone] + rows))
    for n, row in enumerate(late):
        # Some enter when they are published, and others, published before, when they open.
        entered = "dataAberturaProposta" if n % 2 else "dataPublicacaoPncp"
        rows.append(row | {entered: (datetime(2026, 12, 23, 8, 12) + timedelta(minutes=10 * n)).isoformat()})
    pncp.now = NOW + timedelta(hours=5)

    def shown(page):
        pncp.now += timedelta(minutes=10)
        clock = pncp.now.astimezone(collection.BRAZIL).replace(tzinfo=None).isoformat()
        # What PNCP withholds is in the total, and another row comes in its place.
        return [rows[n - withheld] if n == 30 else row for n, row in enumerate(rows)
                if max(row["dataPublicacaoPncp"], row["dataAberturaProposta"]) <= clock < row["dataEncerramentoProposta"]]

    pncp.show(OPEN_LIST, shown)
    result = run(tmp_path, pncp)["comparisons"]["open"]
    assert (result["verified"], result["difference"], result["missing"]) == (not withheld, -withheld, 0 if first else 1)
    # Two whole readings, each after the first page that tells how many there are.
    assert [query["pagina"] for path, query in pncp.calls if path == OPEN_LIST] == ["1", "2", "1"] * 2


def test_a_total_that_the_rows_never_reach_is_declared_and_does_not_block(tmp_path, captures):
    """Review: tell reading every page from having every record."""
    rows = open_rows(captures)[:59]
    pncp = Pncp(captures)
    pncp.show(OPEN_LIST, rows + rows[:1])
    result = run(tmp_path, pncp)
    comparison = result["comparisons"]["open"]
    assert (comparison["total"], comparison["distinct"], comparison["traversed"], comparison["verified"]) == (60, 59, True, False)
    [difference] = result["gaps"]["differences"]
    assert (difference["list"], difference["total"], difference["distinct"]) == ("open", 60, 59)
    assert result["linked_lists_waiting_for"] == [] and CONTRACT_UPDATES in pncp.paths()
    # One whole pass more, and no other: two pages twice, after the first page that tells how many there are.
    assert [query["pagina"] for path, query in pncp.calls if path == OPEN_LIST] == ["1", "2", "1", "1", "2", "1"]
    # The next reading of a list replaces what the last one declared.
    file, declared = tmp_path / "state.json", []
    for shown in (rows + rows[:1], rows):
        file.write_text(json.dumps(json.loads(file.read_text()) | dict(open=dict(checked="2026-12-16"))))
        pncp.show(OPEN_LIST, shown)
        declared.append(len(run(tmp_path, pncp)["gaps"]["differences"]))
    assert declared == [1, 0]


def test_a_run_that_closes_several_days_declares_each_one_that_fell_short(tmp_path, captures):
    """specs/collection.md: for a closed day, each difference from PNCP's totals is listed."""
    rows = rows_of(captures, 73)[:3]
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    whole = "20261223"
    pncp.show(UPDATES, lambda page: rows if pncp.calls[-1][1]["dataInicial"] == whole else rows + rows[:1], mode=7)
    pncp.now += timedelta(days=2)
    result = run(tmp_path, pncp, day=date(2026, 12, 24))
    assert [(short["list"], short["day"], short["total"], short["distinct"]) for short in result["gaps"]["differences"]] == [
        ("updates:7", "2026-12-22", 4, 3), ("updates:7", "2026-12-24", 4, 3)]


def test_undated_differences_from_collect_report_do_not_pile_up_and_clear_when_whole(tmp_path, captures, monkeypatch):
    """Review: tables --report keeps dated differences, replaces undated comparisons on the next report, and keeps both without one."""
    open_list = [row for row in open_rows(captures) if row["dataEncerramentoProposta"] > "2027-01-01"][:59]
    updated = rows_of(captures, 73)[:3]
    pncp = Pncp(captures)
    public = tmp_path / "public"

    def publish(day, report=None):
        joined = record.join_day(tmp_path, day)
        argv = ["tables", str(public), "--day", str(joined)]
        if report is not None:
            path = tmp_path / f"report-{day}.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            argv += ["--report", str(path)]
        monkeypatch.setattr("sys.argv", argv)
        table_cli.main()
        answer = Reader(str(public), "BR", lambda: pncp.now).ask("list_changes", dict(since=DAY.isoformat()))
        from edital_aberto.tables.archive import attach_lake, catalog_info, load_extensions
        with duckdb.connect() as db:
            load_extensions(db)
            attach_lake(db, public, alias="lake", read_only=True)
            catalog = catalog_info(db, "lake")
        return catalog["differences"], answer["cobertura"]["listas_incompletas"]

    pncp.show(OPEN_LIST, open_list + open_list[:1])
    pncp.show(UPDATES, updated + updated[:1], mode=7)
    day1 = run(tmp_path, pncp, day=DAY)
    diffs, shown = publish(DAY, day1)
    assert [(d["list"], d.get("day")) for d in diffs] == [("updates:7", "2026-12-22"), ("open", None)]
    assert shown["total"] == 2

    pncp.now += timedelta(days=1)
    pncp.show(UPDATES, updated, mode=7)
    day2 = run(tmp_path, pncp, day=date(2026, 12, 23))
    diffs, shown = publish(date(2026, 12, 23), day2)
    assert [(d["list"], d.get("day")) for d in diffs] == [("updates:7", "2026-12-22"), ("open", None)]
    assert shown["total"] == 2

    pncp.now += timedelta(days=1)
    run(tmp_path, pncp, day=date(2026, 12, 24))
    diffs, shown = publish(date(2026, 12, 24))
    assert [(d["list"], d.get("day")) for d in diffs] == [("updates:7", "2026-12-22"), ("open", None)]
    assert shown["total"] == 2

    pncp.now += timedelta(days=5)
    pncp.show(OPEN_LIST, open_list)
    day4 = run(tmp_path, pncp, day=date(2026, 12, 29))
    assert day4["gaps"]["differences"] == []
    diffs, shown = publish(date(2026, 12, 29), day4)
    assert [(d["list"], d.get("day")) for d in diffs] == [("updates:7", "2026-12-22")]
    assert shown == dict(total=1, primeiras=[dict(lista="updates:7", informados=4, lidos=3)])


def test_absence_needs_a_tender_open_during_the_whole_survey(tmp_path, captures):
    """specs/collection.md: a missing row counts only when the list had to show it at every moment of its reading."""
    unopened, revoked = "87613113000140-1-000145/2026", "91987669000174-1-000124/2023"
    closes_during = "04011805000191-1-000066/2026"
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp, open=dict(checked="2026-12-16"))
    known = [row_of(captures, control) for control in (unopened, closes_during, OPEN)]
    tables(tmp_path, *told(known + [row_of(captures, revoked) | {"situacaoCompraId": 2}]))
    shown = [row for row in open_rows(captures) if row["numeroControlePNCP"] != OPEN][:60]
    pncp.now = datetime.fromisoformat(row_of(captures, closes_during)["dataEncerramentoProposta"] + "-03:00") - timedelta(minutes=5)

    def stop(path):
        if path == OPEN_LIST and pncp.paths().count(OPEN_LIST) == 2:
            raise collection.TimeBudget

    pncp.show(OPEN_LIST, shown)
    pncp.stop = stop
    assert run(tmp_path, pncp, day=DAY)["stop"] == "time_budget"
    pncp.stop, pncp.now = lambda path: None, pncp.now + timedelta(minutes=10)
    result = run(tmp_path, pncp, day=DAY)["comparisons"]["open"]
    assert result["missing"] == 1 and {tuple(asked(OPEN, "historico"))} == {
        path for path in pncp.details() if path[1] == "historico" and path[0] in {asked(row["numeroControlePNCP"], "historico")[0] for row in known}}


# Interrupted, killed and lost


def test_a_killed_run_loses_neither_an_answer_nor_the_work_it_found(tmp_path, captures):
    """Review: the tables showed a change that only a killed run had seen, and nobody read its history."""
    seen = row_of(captures, OPEN) | {"dataAtualizacaoGlobal": "2026-12-20T10:00:00"}
    pncp = Pncp(captures, 385, 585)
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([seen | {"valorTotalEstimado": 1}]), day=EVE)
    run(tmp_path, pncp)
    file = tmp_path / "state.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | dict(open=dict(checked="2026-12-16"))))
    pncp.show(OPEN_LIST, [seen, *(row for row in open_rows(captures)[:60] if row["numeroControlePNCP"] != OPEN)])

    def kill(path):
        if pncp.paths().count(OPEN_LIST) == 3:
            raise Killed

    pncp.stop = kill
    before = file.read_bytes()
    with pytest.raises(Killed):
        run(tmp_path, pncp)
    [unfinished] = tmp_path.glob("staged/*.partial")
    with unfinished.open("ab") as log:
        log.write(b'{"route":"open_proposals","url":"https://')
    assert file.read_bytes() == before

    def out_of_time(path):
        raise collection.TimeBudget

    pncp.stop = out_of_time
    assert run(tmp_path, pncp)["stop"] == "time_budget"
    build(tmp_path / "public", [record.join_day(tmp_path, DAY)])
    pncp.stop, pncp.now = lambda path: None, NOW + timedelta(hours=1)
    run(tmp_path, pncp)
    assert tuple(asked(OPEN, "historico")) in pncp.details()
    assert Counter(address for address, _, _ in recorded(tmp_path)) == Counter(address for address, _, _ in pncp.answered.elements())


@pytest.mark.parametrize("lost", [False, True])
def test_an_answer_never_enters_a_later_day_than_a_newer_one(tmp_path, captures, monkeypatch, lost):
    """specs/mcp.md: the index keeps what the last file says, so an older answer would bring an old deadline back."""
    pncp, row = Pncp(captures, 385), row_of(captures, OPEN)

    def kill(path):
        if path.endswith("/historico"):
            raise Killed

    pncp.stop = kill
    for later in range(6):
        # The deadline moves every day, and the tender leaves the list of one day for the list of the next.
        day, pncp.now = DAY + timedelta(days=later), NOW + timedelta(days=later)
        pncp.show(UPDATES, lambda page: [row | {"dataEncerramentoProposta": f"{day.replace(year=2027)}T09:00:00"}]
                  if pncp.calls[-1][1]["dataInicial"] == f"{day:%Y%m%d}" else [], mode=8)
        with pytest.raises(Killed):
            run(tmp_path, pncp, day=day)
    pncp.stop, pncp.now = lambda path: None, pncp.now + timedelta(hours=1)
    rename, renamed = Path.rename, []

    def killed_halfway(log, target):
        if len(renamed) == 3:
            raise Killed
        renamed.append(rename(log, target))

    with monkeypatch.context() as patch, pytest.raises(Killed):
        patch.setattr(Path, "rename", killed_halfway)
        run(tmp_path, pncp, day=day)
    first = record.join_day(tmp_path, day)
    build(tmp_path / "public", [first])
    if lost:
        (tmp_path / "state.json").unlink()
    after, pncp.now = day + timedelta(days=1), pncp.now + timedelta(days=1)
    run(tmp_path, pncp, day=after)
    second = record.join_day(tmp_path, after)
    build(tmp_path / "public", [second])
    from edital_aberto.tables.archive import attach_lake, load_extensions
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, tmp_path / "public", alias="lake", read_only=True)
        newest, oldest = (db.execute(f"SELECT epoch_us({which}(seen_at)) FROM read_parquet(?)", [str(file)]).fetchone()[0]
                          for which, file in (("max", first), ("min", second)))
        deadline, = db.execute("SELECT deadline::DATE::VARCHAR FROM lake.records WHERE control = ?", [OPEN]).fetchone()
    assert deadline == "2027-12-27" and newest < oldest


def odd_year(row):
    """The row with the year PNCP holds for a tender of Natal: 20226."""
    control = row["numeroControlePNCP"][:-4] + "20226"
    return row | {"numeroControlePNCP": control, "anoCompra": 20226}


def test_a_tender_whose_year_has_five_digits_is_kept_with_its_parts(tmp_path, captures):
    """The recorded page 153 of the open list, which one such number used to reject whole."""
    with gzip.open(SAMPLE.with_name("open-proposals-page-153.json.gz"), "rt", encoding="utf-8") as stream:
        body = stream.read()
    view = list_page("open_proposals", 200, body, 153)
    natal = "08241747000496-1-000001/20226"
    assert len(view.rows) == 50 and natal in view.rows and not view.unreadable
    row = odd_year(open_rows(captures)[0])
    control = row["numeroControlePNCP"]
    pncp = Pncp(captures)
    pncp.show(OPEN_LIST, [row])
    pncp.history(control, (1, 0, "2026-12-20T10:00:00"))
    result = run(tmp_path, pncp)
    assert result["gaps"]["differences"] == [] and result["backlog"] == {}
    assert {tuple(asked(control, part)) for part in ("historico", "itens")} <= set(pncp.details())
    from edital_aberto.tables.archive import attach_lake, load_extensions
    build(tmp_path / "public", [record.join_day(tmp_path, DAY)])
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, tmp_path / "public", alias="lake", read_only=True)
        kept = db.execute("SELECT control FROM lake.records").fetchall()
    assert kept == [(control,)]


def test_a_price_record_of_a_five_digit_year_stays_with_its_tender(tmp_path, captures):
    from edital_aberto.tables.archive import attach_lake, load_extensions
    row = odd_year(open_rows(captures)[0])
    control = row["numeroControlePNCP"]
    ata = dict(numeroControlePNCPAta=control + "-000001", numeroControlePNCPCompra=control)
    tables(tmp_path, *told([row]), *told([ata], history_at=None),
           ("price_record_history", ORIGIN + address(ata["numeroControlePNCPAta"], "historico?pagina=1"), READ, 204, b""))
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, tmp_path / "public", alias="lake", read_only=True)
        kept = db.execute("SELECT control, purchase FROM lake.records ORDER BY control").fetchall()
    assert kept == [(control, None), (control + "-000001", control)]


@pytest.mark.parametrize("number", ["sem número", None])
def test_one_unreadable_row_is_declared_and_does_not_stop_its_list(tmp_path, captures, number):
    from edital_aberto.tables.archive import attach_lake, load_extensions
    rows = open_rows(captures)[:59]
    rows[3] = rows[3] | {"numeroControlePNCP": number}
    pncp = Pncp(captures)
    pncp.show(OPEN_LIST, rows)
    result = run(tmp_path, pncp)
    assert result["open"] == {"checked": "2026-12-23"} and CONTRACT_UPDATES in pncp.paths()
    [difference] = result["gaps"]["differences"]
    assert (difference["list"], difference["total"], difference["distinct"], difference["unreadable"]) == (
        "open", 59, 58, [str(number)])
    build(tmp_path / "public", [record.join_day(tmp_path, DAY)])
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, tmp_path / "public", alias="lake", read_only=True)
        kept, = db.execute("SELECT count(*) FROM lake.records").fetchone()
    assert kept == 58


def test_a_page_of_which_no_row_can_be_read_is_not_a_reading():
    rows = [{"numeroControle": str(n)} for n in range(2)]
    assert list_page("open_proposals", *listed(rows, 2, 1, 50), 1) is None


def test_a_partial_answer_is_kept_as_evidence_and_the_list_resumes_at_its_page(tmp_path, captures):
    """specs/collection.md: a reading that comes in half changes nothing, and the next run goes on from there."""
    pncp = Pncp(captures, 73, 216)
    whole, partial = pncp.answers[captures[216]["url"]], captures[216]["body"].encode()[:-20]
    pncp.answers[captures[216]["url"]] = 200, partial
    first = run(tmp_path, pncp)["lists"]["updates:7"]
    assert (first["error"], first["traversed"], first["verified"]) == ("página 2 incompleta", False, False)
    pncp.answers[captures[216]["url"]] = whole
    pncp.calls.clear()
    second = run(tmp_path, pncp)["lists"]["updates:7"]
    assert (second["distinct"], second["verified"], second["error"]) == (87, True, None)
    assert [query["pagina"] for path, query in pncp.calls if path == UPDATES] == ["2", "1"]
    assert partial in [body for *_, body in recorded(tmp_path)]


def test_a_lost_state_comes_back_from_the_record_and_the_tables(tmp_path, captures):
    """specs/architecture.md: without the state, the record tells which days are closed and which parts nobody read."""
    pncp = Pncp(captures, 69, 385, 585)
    half_read, changed = row_of(captures, OPEN), row_of(captures, CLOSED_ON_DAY)
    new = changed | {"numeroControlePNCP": DELETED}
    finished = min(open_rows(captures), key=lambda row: row["dataEncerramentoProposta"])
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([changed | {"valorTotalEstimado": 1}]), day=EVE)
    for mode, row in enumerate((finished, half_read, changed, new), start=7):
        pncp.show(UPDATES, [row], mode=mode)
    stopped_at = "/arquivos"

    def stop(path):
        if path.endswith(stopped_at):
            raise collection.TimeBudget

    pncp.stop = stop
    run(tmp_path, pncp)
    assert tuple(asked(finished["numeroControlePNCP"], "itens")) in pncp.details()
    joined, before = record.join_day(tmp_path, DAY), record.record_path(tmp_path, EVE)
    (tmp_path / "state.json").unlink()
    pncp.calls.clear()

    def refused():
        with pytest.raises(ValueError, match="complete a pasta responses ou refaça as tabelas"):
            run(tmp_path, pncp)
        return pncp.calls == [] and not (tmp_path / "state.json").exists()

    away = joined.rename(tmp_path / "away.parquet")
    assert refused(), "the tables without a record"
    away.rename(joined)
    record.record_path(tmp_path / "earlier", EVE).rename(before)
    assert refused(), "the record goes further than the tables"
    build(tmp_path / "public", [joined])
    before.rename(away)
    assert refused(), "the record lacks a day of the tables"
    away.rename(before)
    pncp.show(OPEN_LIST, [finished, half_read])
    # The monthly comparison would also find a tender without a history, so the run ends before it.
    stopped_at = PUBLICATIONS
    backlog = run(tmp_path, pncp)["backlog"]
    assert UPDATES not in pncp.paths()
    assert pncp.details() == [tuple(asked(OPEN, part)) for part in ("historico", "arquivos")]
    assert {level: waiting["count"] for level, waiting in backlog.items()} == {"1": 2}


def test_a_refused_answer_does_not_stop_the_recovery_and_is_asked_for_again(tmp_path, captures):
    """Review: one malformed answer, in a record that is never rewritten, made every recovery fail."""
    tenders, half_read = open_rows(captures)[:5] + open_rows(captures)[65:67], open_rows(captures)[5:65]
    controls = [row["numeroControlePNCP"] for row in tenders]
    undecoded, undated, uncategorized, no_items, no_files, no_address, no_object = controls
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    # DuckDB 1.5.0's try() ended the process that recovered a day with this many answers of other tenders.
    others = [(route, f"{ORIGIN}/api/pncp/v1/orgaos/{undated[:14]}/compras/2025/{number}/{part}", READ, status, body)
              for number in range(3000) for route, part, status, body in (
                  ("items", "itens?pagina=1&tamanhoPagina=500", 200, b"[]"), ("procurement_documents", "arquivos", 404, b""),
                  ("procurement_history", "historico?pagina=1&tamanhoPagina=500", 200, b"[]"))]
    (tmp_path / "staged/earlier.jsonl").write_bytes(b"".join(map(record.encode, [
        ("items", ORIGIN + address(undated, "itens?pagina=1&tamanhoPagina=500"), READ, 200, b"[]"), *others])))
    pncp.show(UPDATES, tenders, mode=8)
    pncp.show(OPEN_LIST, tenders + half_read[50:])
    pncp.history(undated, (4, 1, "ontem"))
    pncp.history(uncategorized, ("x", 0, "2026-12-22T10:00:00"))
    pncp.history(no_items, (4, 0, "2026-12-22T10:00:00"))
    pncp.history(no_files, (6, 0, "2026-12-22T10:00:00"))
    pncp.history(no_address, (6, 0, "2026-12-22T10:00:00"))
    pncp.history(no_object, (4, 0, "2026-12-22T10:00:00"))
    good = dict(pncp.answers), dict(pncp.lists)
    pncp.answers |= {address(undecoded, "historico?pagina=1&tamanhoPagina=500"): (200, b'[{"usuarioNome":"\xff"}]'),
                     address(no_items, "itens?pagina=1&tamanhoPagina=500"): (200, b'[{"descricao":"\xff"}]'),
                     address(no_files, "arquivos"): (200, b"<html></html>"),
                     address(no_address, "arquivos"): (200, b"[{}]"),
                     address(no_object, "itens?pagina=1&tamanhoPagina=500"): (200, b"[null]")}
    refused_lists = {"5": b'{"data":[{"objetoCompra":"\xff"}],"totalRegistros":1,"totalPaginas":1,"numeroPagina":1}',
                     "6": b'{"data":[],"totalRegistros":"0","totalPaginas":0,"numeroPagina":1}'}
    for mode, body in refused_lists.items():
        pncp.lists[UPDATES, mode] = lambda page, size, body=body: (200, body)
    # After the first look, page 1 fails. One list still has its second page, and the other one shrank and has none.
    for mode, second in (("4", listed(half_read[50:], 60, 2, 50)), ("7", (204, b""))):
        pncp.lists[UPDATES, mode] = lambda page, size, second=second, looks=count(): (
            second if page == 2 else (500, b"") if next(looks) else listed(half_read[:size], 60, 1, size))
    assert run(tmp_path, pncp)["backlog"]["0"]["failing"] == 6
    build(tmp_path / "public", [record.join_day(tmp_path, DAY)])
    (tmp_path / "state.json").unlink()
    pncp.answers, pncp.lists = good
    pncp.history(undated)
    pncp.calls.clear()

    def stop(path):
        # The monthly comparison would find every tender missing from the lists by publication.
        if path == PUBLICATIONS:
            raise collection.TimeBudget

    pncp.stop = stop
    run(tmp_path, pncp)
    assert {(query["codigoModalidadeContratacao"], query["dataInicial"]) for path, query in pncp.calls if path == UPDATES} == {
        (mode, "20261222") for mode in ("4", "5", "6", "7")}
    assert {path for path in pncp.details() if path[1] == "historico"} == {
        tuple(asked(control, "historico")) for control in controls if control != uncategorized}


def test_after_a_lost_state_an_answer_of_the_wrong_shape_or_record_is_asked_for_again(tmp_path, captures):
    """specs/collection.md: an answer the collection refused does not count as read, and its part goes back to the queue."""
    rows = open_rows(captures)[:4]
    controls = [row["numeroControlePNCP"] for row in rows]
    atas = [rows_of(captures, 152)[0] | dict(numeroControlePNCPAta=control + "-000001", numeroControlePNCPCompra=control)
            for control in controls]
    *refused_atas, read_ata = ata_controls = [row["numeroControlePNCPAta"] for row in atas]
    enveloped = controls[3]
    contract = rows_of(captures, 144)[0] | dict(numeroControlePncpCompra=enveloped)
    committed = contract["numeroControlePNCP"]
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    pncp.show(UPDATES, rows, mode=8)
    pncp.show(ATA_UPDATES, atas)
    pncp.show(CONTRACT_UPDATES, [contract])
    pncp.history(enveloped, (4, 0, "2026-12-22T10:00:00"))
    pncp.history(committed, (17, 0, "2026-12-22T10:00:00"))
    for control in ata_controls:
        pncp.history(control, (2, 0, "2026-12-22T10:00:00"))
    # Refused: ata pages that name no ata, are empty or are a list; a bare list where PNCP sends a page object, and the
    # reverse. The last ata's page is good.
    page = json.loads(json.loads(ATA_PAGE.read_bytes())["page"]["body"])
    pncp.answers |= {address(refused_atas[0]): (200, b"{}"),
                     address(refused_atas[1]): (204, b""),
                     address(refused_atas[2]): (200, b"[]"),
                     address(read_ata): (200, json.dumps(page | dict(numeroControlePNCP=read_ata)).encode()),
                     address(committed, "empenhos"): (200, b"[]"),
                     address(enveloped, "itens?pagina=1&tamanhoPagina=500"): (200, b'{"data":[],"paginasRestantes":0}')}
    backlog = run(tmp_path, pncp)["backlog"]
    assert (backlog["0"]["failing"], backlog["2"]["failing"]) == (1, 4)
    build(tmp_path / "public", [record.join_day(tmp_path, DAY)])
    (tmp_path / "state.json").unlink()
    pncp.calls.clear()
    run(tmp_path, pncp)
    refused = [*(asked(control, "") for control in refused_atas), asked(committed, "empenhos"), asked(enveloped, "itens")]
    assert [part for part in refused if tuple(part) not in pncp.details()] == []
    assert tuple(asked(read_ata, "")) not in pncp.details()


# What changed and what left


def test_a_history_brings_only_what_changed_since_it_was_last_read(tmp_path, captures):
    """Review: a later sighting in a list moved the date from which events were read, and what came between was lost."""
    row = row_of(captures, OPEN)
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([row | {"valorTotalEstimado": 1}], seen_at=datetime(2026, 12, 21, 9, tzinfo=UTC),
                           history_at=datetime(2026, 12, 10, 9, tzinfo=UTC)))
    pncp.history(OPEN, (1, 0, "2026-12-01T10:00:00"), (6, 0, "2026-12-01T10:00:00"), (4, 1, "2026-12-15T10:00:00"),
                 (5, 0, "2026-12-16T10:00:00", dict(itemNumero=7)), (1, 1, "2026-12-22T10:00:00"))
    pncp.show(UPDATES, [row], mode=8)
    run(tmp_path, pncp)
    assert pncp.details() == [tuple(asked(OPEN, part)) for part in ("historico", "itens", "itens/7/resultados")]


def test_a_record_the_tables_do_not_show_yet_is_still_known(tmp_path, captures):
    """Review: with the tables a day behind, the next collection reads only what changed."""
    row, entered = row_of(captures, OPEN), [(1, 0, "2026-12-01T10:00:00"), (4, 0, "2026-12-01T10:00:00"), (6, 0, "2026-12-01T10:00:00")]
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([row_of(captures, CLOSED_BEFORE)]), day=EVE)
    pncp.show(UPDATES, [row], mode=8)
    pncp.history(OPEN, *entered)
    run(tmp_path, pncp)
    assert pncp.details() == [tuple(asked(OPEN, part)) for part in ("historico", "itens", "arquivos")]
    pncp.calls.clear()
    pncp.now += timedelta(days=1)
    pncp.history(OPEN, *entered, (6, 0, "2026-12-23T10:00:00"))
    run(tmp_path, pncp, day=DAY + timedelta(days=1))
    assert pncp.details() == [tuple(asked(OPEN, part)) for part in ("historico", "arquivos")]


def test_a_result_taken_back_is_read_again(tmp_path, captures):
    """Review: a removal also changes its part, and only a newer answer from the address shows that the row is gone."""
    row = row_of(captures, OPEN)
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([row | {"valorTotalEstimado": 1}]))
    pncp.history(OPEN, (5, 0, "2026-12-15T10:00:00", dict(itemNumero=3)), (5, 2, "2026-12-22T10:00:00", dict(itemNumero=3)))
    pncp.show(UPDATES, [row], mode=8)
    run(tmp_path, pncp)
    assert pncp.details() == [tuple(asked(OPEN, part)) for part in ("historico", "itens/3/resultados")]
    assert (address(OPEN, "itens/3/resultados").removeprefix("/api/pncp/v1/"), 204, b"") in recorded(tmp_path)


def test_commitments_are_read_to_the_last_page_and_not_asked_for_again(tmp_path, captures):
    """specs/collection.md: a part leaves the queue once it is read. Only commitments come in numbered pages, and each good answer was refused."""
    tender = row_of(captures, OPEN)
    contract = rows_of(captures, 144)[0] | {"numeroControlePNCP": COMMITTED, "numeroControlePncpCompra": OPEN}
    pncp = Pncp(captures, 660)
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([tender]), day=EVE)
    page = json.loads(captures[720]["body"])
    for number, tail in enumerate(("empenhos", "empenhos?pagina=2"), start=1):
        pncp.answers[address(COMMITTED, tail)] = 200, json.dumps(page | dict(
            data=[row | {"sequencialEmpenho": number} for row in page["data"]], numeroPagina=number, paginasRestantes=2 - number,
            totalPaginas=2, totalRegistros=2)).encode()
    pncp.show(CONTRACT_UPDATES, [contract])
    pncp.show(OPEN_LIST, [tender])

    def stop(path):
        # The monthly comparison would find the tender missing from the lists by publication.
        if path == PUBLICATIONS:
            raise collection.TimeBudget

    pncp.stop = stop
    assert run(tmp_path, pncp)["backlog"] == {}
    assert [query for path, query in pncp.calls if path.endswith("/empenhos")] == [{}, {"pagina": "2"}]
    build(tmp_path / "public", [record.join_day(tmp_path, DAY)])
    record.record_path(tmp_path / "earlier", EVE).rename(record.record_path(tmp_path, EVE))
    (tmp_path / "state.json").unlink()
    assert run(tmp_path, pncp)["backlog"] == {}


def test_a_deleted_tender_is_told_by_its_history_and_read_no_further(tmp_path, captures):
    """specs/collection.md: a tender that leaves the lists gets the date and the reason of its deletion."""
    row = row_of(captures, OPEN) | {"numeroControlePNCP": DELETED}
    pncp = Pncp(captures, 774)
    at_rest(tmp_path, pncp, open=dict(checked="2026-12-16"))
    tables(tmp_path, *told([row], history_at=datetime(2026, 9, 24, 9, tzinfo=UTC)), day=EVE)
    result = run(tmp_path, pncp)
    assert result["comparisons"]["open"]["missing"] == 1 and result["backlog"] == {}
    assert pncp.details() == [tuple(asked(DELETED, "historico"))]
    [history] = [body for path, _, body in recorded(tmp_path) if of_record(path)]
    assert history == captures[774]["body"].encode()
    assert removal(tmp_path, DAY, DELETED) == ("history", "2026-09-29T11:38:02")


def test_an_absence_without_an_event_is_dated_by_the_address_of_the_record(tmp_path, captures):
    """specs/collection.md: a contract may leave its list without any event, and the archive must tell it from a short list."""
    contract = rows_of(captures, 144)[0] | {"numeroControlePncpCompra": OPEN, "dataPublicacaoPncp": "2026-12-20T10:00:00"}
    control = contract["numeroControlePNCP"]
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp, month=None)
    tables(tmp_path, *told([row_of(captures, OPEN) | {"dataPublicacaoPncp": "2025-01-01T10:00:00"}, contract]), day=EVE)
    pncp.history(control, (3, 0, "2026-12-20T10:00:00"), (8, 0, "2026-12-20T10:00:00"))
    pncp.answers[address(control)] = captures[21]["status"], captures[21]["body"].encode()
    result = run(tmp_path, pncp)
    assert result["comparisons"]["contract_publications:"]["missing"] == 1
    assert pncp.details() == [tuple(asked(control, "historico")), tuple(address(control).removeprefix("/api/pncp/v1/orgaos/").rsplit("/", 1))]
    assert result["backlog"] == {}
    assert removal(tmp_path, DAY, control) == ("address", "2026-12-23T03:00:00")


def test_a_comparison_keeps_the_page_only_when_a_row_differs(tmp_path, captures):
    """specs/collection.md: a page without news enters the record without its body, and a correction without a date is found."""
    same, corrected, back, vanished, unread = open_rows(captures)[:5]
    controls = [row["numeroControlePNCP"] for row in (same, corrected, back, unread)]
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp, open=dict(checked="2026-12-16"))
    november = datetime(2026, 11, 30, 9, tzinfo=UTC)
    tables(tmp_path, *told([same, corrected, back, vanished], seen_at=november, history_at=november),
           *told([unread], seen_at=november, history_at=None), day=november.date())
    # In December no list shows two of them any more, and only one of the two still answers at its own address.
    tables(tmp_path, *(("procurement", ORIGIN + address(row["numeroControlePNCP"]), READ, status, body)
                       for row, status, body in ((back, 200, json.dumps(back).encode()), (vanished, 410, b"{}"))))
    pncp.show(OPEN_LIST, [same])
    result = run(tmp_path, pncp)
    assert result["comparisons"]["open"]["missing"] == 3
    bodies = lambda: [body for path, status, body in recorded(tmp_path) if path.startswith(OPEN_LIST) and status == 200]
    assert set(bodies()) == {None}
    asked_for = {path for path in pncp.details() if path[1] == "historico"}
    assert asked_for == {tuple(asked(control, "historico")) for control in controls[1:]}
    file = tmp_path / "state.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | dict(open=dict(checked="2026-12-16"), recent={}, pending={})))
    pncp.calls.clear()
    pncp.show(OPEN_LIST, [same, corrected | {"objetoCompra": "corrigido"}, back, unread])
    run(tmp_path, pncp)
    assert {path for path in pncp.details() if path[1] == "historico"} == asked_for
    assert [json.loads(body)["totalRegistros"] for body in bodies() if body] == [4]


def test_what_changed_today_is_left_to_the_list_of_its_own_day(tmp_path, captures):
    """Review: an open tender that changed after the closed day was recorded and read twice."""
    row = row_of(captures, OPEN) | {"dataAtualizacaoGlobal": "2026-12-23T01:00:00"}
    pncp = Pncp(captures, 385, 585)
    at_rest(tmp_path, pncp, open=dict(checked="2026-12-16"))
    pncp.show(OPEN_LIST, [row])
    run(tmp_path, pncp)
    assert pncp.details() == []
    pncp.now += timedelta(days=1)
    pncp.show(UPDATES, [row], mode=8)
    run(tmp_path, pncp, day=DAY + timedelta(days=1))
    assert pncp.details()[0] == tuple(asked(OPEN, "historico"))


def test_contracts_and_atas_enter_only_with_their_tender(tmp_path, captures):
    """specs/collection.md: a contract or an ata is read only for a tender of the archive."""
    tender = row_of(captures, OPEN)
    linked = [row | {"numeroControlePNCPCompra": OPEN, "numeroControlePncpCompra": OPEN} for row in (rows_of(captures, 144)[0], rows_of(captures, 152)[0])]
    ata = linked[1] | {"numeroControlePNCPAta": f"{OPEN}-000001"}
    del ata["numeroControlePncpCompra"], linked[0]["numeroControlePNCPCompra"]
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([tender]))
    pncp.show(CONTRACT_UPDATES, [linked[0], *rows_of(captures, 144)[1:]])
    pncp.show(ATA_UPDATES, [ata, *rows_of(captures, 152)[1:]])
    run(tmp_path, pncp)
    assert pncp.details() == [*(tuple(asked(control, "historico")) for control in (linked[0]["numeroControlePNCP"], f"{OPEN}-000001")),
                              ("77778819000109/compras/2026/43/atas", "1")]


# The queue


def test_open_tenders_go_first_by_deadline(tmp_path, captures):
    """specs/collection.md: open tenders by deadline, then the closed ones."""
    urgent, later = sorted(open_rows(captures), key=lambda row: row["dataEncerramentoProposta"])[:2]
    rows = row_of(captures, CLOSED_ON_DAY), later, urgent
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    for mode, row in enumerate(rows, start=1):
        pncp.show(UPDATES, [row], mode=mode)
    pncp.stop = lambda path: setattr(pncp, "now", pncp.now + timedelta(seconds=1))
    run(tmp_path, pncp)
    histories = [path for path in pncp.details() if path[1] == "historico"]
    assert histories == [tuple(asked(row["numeroControlePNCP"], "historico")) for row in reversed(rows)]


def test_a_failing_part_waits_ever_longer_and_only_a_lasting_failure_lets_the_day_go(tmp_path, captures):
    """Review: parts that always fail were asked for in every run, and one failed reading released the day."""
    row = max(open_rows(captures), key=lambda row: row["dataEncerramentoProposta"])
    history = tuple(asked(row["numeroControlePNCP"], "historico"))
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    pncp.show(UPDATES, [row], mode=8)
    pncp.answers["/api/pncp/v1/orgaos/" + "/".join(history) + "?pagina=1&tamanhoPagina=500"] = 500, b""

    def stop(path):
        if path.startswith("orgaos/"):
            raise collection.TimeBudget

    # What waited long before its first failure is not tried any sooner after it.
    pncp.stop = stop
    run(tmp_path, pncp)
    pncp.stop, pncp.now = lambda path: None, pncp.now + timedelta(hours=10)
    asked_at, ready = [], []
    for hour in range(27):
        pncp.calls.clear()
        result = run(tmp_path, pncp)
        asked_at += [hour] * (history in pncp.details())
        ready += [hour] * result["ready_to_join"]
        assert result["backlog"]["0"]["failing"] == 1
        pncp.now += timedelta(hours=1)
    assert asked_at == [0, 1, 4, 9, 16, 25] and ready == list(range(9, 27))


def test_what_pncp_no_longer_serves_is_recorded_and_not_asked_again(tmp_path, captures):
    """Review: a 404 for the items of a removed tender is evidence of a gap, not an endless job."""
    control = "13107180000157-1-000088/2026"
    pncp = Pncp(captures, 21)
    at_rest(tmp_path, pncp)
    pncp.show(UPDATES, [row_of(captures, OPEN) | {"numeroControlePNCP": control}], mode=8)
    assert run(tmp_path, pncp)["backlog"] == {}
    assert run(tmp_path, pncp)["backlog"] == {}
    assert pncp.details() == [tuple(asked(control, part)) for part in ("historico", "itens")]
    assert (captures[21]["url"].split("/v1/")[1], 404, captures[21]["body"].encode()) in recorded(tmp_path)


def test_a_refusal_spends_the_pause_and_is_in_the_usage(tmp_path, captures):
    """specs/collection.md: a refusal is a recorded answer and a cost, never an empty list."""
    pncp = Pncp(captures, 77)
    result = run(tmp_path, pncp)
    assert result["lists"]["updates:11"]["error"] == "página 1 incompleta"
    usage, refusal = result["usage"], captures[77]["body"].encode()
    assert usage["refusals"] == usage["routes"]["updates"]["refusals"] == 1
    assert usage["downloaded_gb"] == len(refusal) / 1e9
    assert usage["seconds"] > 0 and usage["cpu_seconds"] > 0 and usage["peak_memory_bytes"] > 0
    assert (429, refusal) in [(status, body) for _, status, body in recorded(tmp_path)]


# The day


def test_every_answer_enters_one_day_and_a_closed_file_never_changes(tmp_path, captures, monkeypatch, capsys):
    """Review: the boundaries of a published day, with work after it, a day without a file and a second join."""
    folder, pncp = tmp_path / "acervo d'abril", Pncp(captures, 69, 385, 585)
    pncp.show(UPDATES, [row_of(captures, OPEN)], mode=8)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return pncp.now.astimezone(tz)

    def main(*args):
        code = cli.main([args[0], str(folder), *args[1:]])
        assert code == 0
        return json.loads(capsys.readouterr().out)

    monkeypatch.setattr(collection, "datetime", Clock)
    monkeypatch.setattr(cli, "datetime", Clock)
    monkeypatch.setattr(client, "fetch", pncp)

    def stop(path):
        if path.endswith("/arquivos"):
            raise collection.TimeBudget

    pncp.stop = stop
    assert not main("collect", "--seconds", "30")["ready_to_join"]
    pncp.stop = lambda path: None
    assert main("collect", "--seconds", "30")["ready_to_join"]
    first = Path(main("join-day", str(DAY))["arquivo"])
    raw, until = first.read_bytes(), pncp.answered.total()
    assert first == folder / "responses/2026/12/22.parquet"
    pncp.now += timedelta(days=2)
    main("collect", "--seconds", "30")
    assert Path(main("join-day", str(DAY))["arquivo"]).read_bytes() == raw
    second = Path(main("join-day", "2026-12-24")["arquivo"])
    with pytest.raises(SystemExit):
        cli.main(["join-day", str(folder), "2026-12-23"])
    assert "o registro já tem um dia posterior" in capsys.readouterr().err
    with duckdb.connect() as db:
        rows = [db.execute("SELECT url, status, body, seen_at < '2026-12-24' FROM read_parquet(?)", [str(path)]).fetchall() for path in (first, second)]
    assert len(rows[0]) == until and {row[-1] for row in rows[0]} == {True} and {row[-1] for row in rows[1]} == {False}
    assert Counter((url.split("/v1/")[1], status, body or b"") for day in rows for url, status, body, _ in day) == pncp.answered
    kept = {hashlib.sha256(body).hexdigest() for _, _, body, _ in rows[0] if body}
    assert {captures[69]["sha"], captures[385]["sha"], captures[585]["sha"]} <= kept


def test_two_runs_do_not_share_a_folder(tmp_path, captures):
    """Review: a join beside a running collection would leave the answers still being written out of every day."""
    pncp, refused = Pncp(captures), []

    def intrude(path):
        for other in (lambda: run(tmp_path, Pncp(captures)), lambda: record.join_day(tmp_path, DAY)):
            with pytest.raises(ValueError, match="outra execução") as error:
                other()
            refused.append(error)
        pncp.stop = lambda path: None

    pncp.stop = intrude
    assert run(tmp_path, pncp)["stop"] is None
    assert len(refused) == 2


def test_join_day_reports_a_damaged_log_without_a_traceback(tmp_path, capsys):
    """Review: a malformed answer fails the command without a driver's traceback and writes no file."""
    (tmp_path / "staged").mkdir()
    (tmp_path / "staged/damaged.jsonl").write_bytes(b'{"route":\n')
    with pytest.raises(SystemExit) as failure:
        cli.main(["join-day", str(tmp_path), str(DAY)])
    assert failure.value.code == 1 and record.record_files(tmp_path) == []
    assert capsys.readouterr().err.startswith("Não foi possível concluir:")
