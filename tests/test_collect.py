"""Collection acceptance in specs/collection.md, on recorded PNCP answers."""
from collections import deque
from datetime import UTC, date, datetime, timedelta
import gzip
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import duckdb
import pytest

from edital_aberto import cli, collect as collection
from edital_aberto import collection_record as record
from edital_aberto.collection_source import dates, summary
from edital_aberto.pncp import client


DAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 23, 6, tzinfo=UTC)
CLOSED_ON_DAY = "06928790000156-1-000051/2026"
OLD_CLOSED = "92963560000160-1-001683/2026"
OPEN = "77778819000109-1-000043/2026"
GONE = "13099395000173-1-000112/2026"
SAMPLE = Path(__file__).parent / "fixtures/pncp/collection/december-22.json.gz"


@pytest.fixture(scope="module")
def captures():
    with gzip.open(SAMPLE, "rt", encoding="utf-8") as stream:
        return {int(n): row for n, row in json.load(stream).items()}


class Replay:
    def __init__(self, captures, *script):
        self.captures = captures
        self.script = deque(script)
        self.trace = []

    def __call__(self, url, params, *, before_attempt, on_attempt, **_):
        address = client.request_url(url, params)
        parsed = urlsplit(address)
        self.trace.append((parsed.path, dict(parse_qsl(parsed.query))))
        before_attempt()
        if not self.script:
            raise collection.TimeBudget
        selected = self.script.popleft()
        if selected is None:
            raise collection.TimeBudget
        if callable(selected):
            status, body = selected()
        else:
            capture = self.captures[selected]
            status, body = capture["status"], capture.get("body", "").encode()
            original = urlsplit(capture["url"])
            assert parsed.path == original.path
            assert dict(parse_qsl(parsed.query)) == dict(parse_qsl(original.query))
        on_attempt(address, status, {}, body, None)
        return status, {}, body


def make_collector(tmp_path, captures, *script):
    replay = Replay(captures, *script)
    collector = collection.Collector(tmp_path, DAY, DAY, 30, replay, lambda: NOW)
    return collector, replay


def rows_of(captures, number):
    return json.loads(captures[number]["body"])["data"]


def observed_rows(path):
    with duckdb.connect() as db:
        return db.execute("SELECT route, url, epoch_us(seen_at), status, body FROM read_parquet(?)",
                          [str(path)]).fetchall()


def test_closed_list_reads_backwards_and_uses_the_last_total(tmp_path, captures):
    """Collection acceptance: a closed list shifting during the pass loses no row still in scope."""
    first = json.loads(captures[73]["body"])
    last = json.loads(captures[216]["body"])
    removed = first["data"][0]["numeroControlePNCP"]
    # The first row's new timestamp moves it off the day; PNCP pulls page two's first row into page one.
    moved = first | {"data": first["data"][1:] + last["data"][:1], "totalRegistros": 86}
    collector, replay = make_collector(tmp_path, captures, 73, 216, lambda: (200, json.dumps(moved).encode()))
    with (tmp_path / "run.jsonl").open("wb") as collector.log:
        rows, count = collector.scan("updates", dates(DAY, DAY) | {"codigoModalidadeContratacao": 7})
    assert [int(query["pagina"]) for _, query in replay.trace] == [1, 2, 1]
    assert count == {"total": 86, "distinct": 86, "difference": 0, "error": None}
    expected = {row["numeroControlePNCP"] for row in first["data"] + last["data"]} - {removed}
    assert rows.keys() == expected


def test_joins_one_day_without_replacing_it_and_recovers_after_state_loss(tmp_path, captures, monkeypatch, capsys):
    """Collection acceptance: proposal window admission and reconstruction from the immutable record."""
    tmp_path = tmp_path / "acervo d'abril"

    class ReplayDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(collection, "datetime", ReplayDateTime)
    monkeypatch.setattr(cli, "datetime", ReplayDateTime)
    transport = Replay(captures, 69, None)
    monkeypatch.setattr(collection, "MODALITIES", (3,))
    monkeypatch.setattr(client, "fetch", transport)
    args = ["collect", str(tmp_path), "--since", str(DAY), "--day", str(DAY), "--seconds", "30"]
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["lists"]["updates:3"]["distinct"] == 2
    state = json.loads((tmp_path / "state.json").read_text())
    assert set(state["catalog"]) == {CLOSED_ON_DAY}
    assert OLD_CLOSED not in state["catalog"]
    assert cli.main(["join-day", str(tmp_path), str(DAY)]) == 0
    parquet = Path(json.loads(capsys.readouterr().out)["arquivo"])
    raw = parquet.read_bytes()
    [(route, url, seen_at, status, body)] = observed_rows(parquet)
    assert (route, url, status) == ("updates", "https://www.pncp.gov.br" + captures[69]["url"], 200)
    assert seen_at == int(NOW.timestamp()) * 1_000_000
    assert hashlib.sha256(body).hexdigest() == captures[69]["sha"]
    (tmp_path / "state.json").unlink()
    transport.trace.clear()
    assert cli.main(args) == 0
    assert transport.trace[0][0].endswith("/contratacoes/proposta")
    assert json.loads(capsys.readouterr().out)["staged_day"] == "2026-12-23"
    state = json.loads((tmp_path / "state.json").read_text())
    assert set(state["catalog"]) == {CLOSED_ON_DAY}
    assert set(state["pending"]) == {f"procurement_history:{CLOSED_ON_DAY}:"}
    assert cli.main(["join-day", str(tmp_path), str(DAY)]) == 0
    assert parquet.read_bytes() == raw


def test_partial_and_interrupted_list_resumes_without_confirming_incomplete_rows(tmp_path, captures, monkeypatch):
    """Collection acceptance: resume a descending scan, preserving a partial response as evidence only."""
    partial = captures[216]["body"].encode()[:-20]
    monkeypatch.setattr(collection, "MODALITIES", (7,))
    first, _ = make_collector(tmp_path, captures, 73, lambda: (200, partial))
    output = first.run()
    assert output["lists"]["updates:7"]["error"] == "página 2 incompleta"
    assert not first.state["catalog"] and not first.state["deleted"]
    second, replay = make_collector(tmp_path, captures, 216, None)
    assert second.run()["interrupted"]
    assert replay.trace[0][1]["pagina"] == "2"
    third, replay = make_collector(tmp_path, captures, 73, None)
    assert third.run()["lists"]["updates:7"]["distinct"] == 87
    assert replay.trace[0][1]["pagina"] == "1"
    path = record.join_day(tmp_path, DAY)
    assert partial in [row[-1] for row in observed_rows(path)]
    assert "04011805000191-1-000066/2026" in third.state["catalog"]


def test_history_selects_parts_and_prioritizes_the_open_tender(tmp_path, captures):
    """Collection acceptance: use the row's deadline and follow only live changes named in its history."""
    collector, replay = make_collector(tmp_path, captures, 385, 585, None)
    open_row = next(row for row in rows_of(captures, 315) if row["numeroControlePNCP"] == OPEN)
    closed_row = next(row for row in rows_of(captures, 69) if row["numeroControlePNCP"] == CLOSED_ON_DAY)
    collection.integrate(collector.state, "updates", dict(summary("compra", row) for row in (closed_row, open_row)),
                         (NOW - timedelta(hours=1)).isoformat())
    with pytest.raises(collection.TimeBudget), (tmp_path / "details.jsonl").open("wb") as collector.log:
        collector.work(set())
    assert [path.rsplit("/", 1)[-1] for path, _ in replay.trace] == ["historico", "itens", "arquivos"]
    assert all("77778819000109/compras/2026/43/" in path for path, _ in replay.trace)
    assert replay.trace[1][1]["tamanhoPagina"] == "500"
    assert set(collector.state["pending"]) == {f"procurement_history:{CLOSED_ON_DAY}:", f"procurement_documents:{OPEN}:"}


def test_comparison_retains_only_differences_and_requires_deletion_in_history(tmp_path, captures):
    """Collection acceptance: distinguish a missing tender from a deletion and omit identical comparison bodies."""
    collector, _ = make_collector(tmp_path, captures, 69, 69, 68, 774)
    state = collector.state
    folder = record.staged(tmp_path, DAY)
    folder.mkdir(parents=True)
    with (folder / "compare.jsonl").open("wb") as collector.log:
        filters = dates(DAY, DAY) | {"codigoModalidadeContratacao": 3}
        assert collector.compare("changed", "updates", filters, set())
        assert collector.compare("same", "updates", filters, {CLOSED_ON_DAY})
            # The prior observation is no longer served. The catalog carries its control, not a fabricated HTTP body.
        state["catalog"][GONE] = dict(kind="compra", deadline="", history=None, parent=GONE)
        assert collector.compare("missing", "updates", dates(DAY, DAY) | {"codigoModalidadeContratacao": 2}, {GONE})
        assert state["missing"][GONE] == "2026-12-23" and GONE not in state["deleted"]
        collector.work({f"procurement_history:{CLOSED_ON_DAY}:"})
    assert state["deleted"][GONE] == {"date": "2026-09-29T11:38:02-03:00", "reason": "Ajuste de itens"}
    responses = observed_rows(record.join_day(tmp_path, DAY))
    assert responses[0][-1] == captures[69]["body"].encode()
    assert responses[1][-1] is None
    assert responses[2][-1] is None


def test_refusal_and_usage_are_visible_when_the_recording_ends(tmp_path, captures, monkeypatch):
    """Collection acceptance: a refusal consumes the budget and remains in usage, not deletion evidence."""
    monkeypatch.setattr(collection, "MODALITIES", (11,))
    collector, _ = make_collector(tmp_path, captures, 77)
    output = collector.run()
    usage = output["usage"]
    assert output["lists"]["updates:11"]["error"] == "página inicial incompleta"
    assert not output["deleted"]
    assert usage["routes"]["updates"]["calls"] == usage["refusals"] == 1
    assert usage["downloaded_gb"] == len(captures[77]["body"].encode()) / 1e9
    assert usage["seconds"] > 0 and usage["cpu_seconds"] > 0 and usage["peak_memory_bytes"] > 0
    path = record.join_day(tmp_path, DAY)
    assert [(row[3], row[4]) for row in observed_rows(path)] == [(429, captures[77]["body"].encode())]
    assert json.loads(next(record.staged(tmp_path, DAY).glob("*.usage.json")).read_text()) == usage


def test_first_monthly_round_starts_at_the_oldest_publication(tmp_path, captures, monkeypatch):
    """Collection acceptance: date slices cover the old open archive without running twice in one day."""
    monkeypatch.setattr(collection, "MODALITIES", (12,))
    collector, replay = make_collector(tmp_path, captures, *([lambda: (204, b"")] * 4))
    old_open = rows_of(captures, 95)[0]
    since = date(2023, 3, 24)
    collection.integrate(collector.state, "open_proposals", dict([summary("compra", old_open)]), NOW.isoformat())
    span = (NOW.date() - since).days // 31
    with (tmp_path / "monthly.jsonl").open("wb") as collector.log:
        collector.monthly()
        collector.monthly()
        assert len(replay.trace) == 2
        collector.now = lambda: NOW + timedelta(days=1)
        collector.monthly()
    assert replay.trace[0][1]["dataInicial"] == "20230324"
    assert replay.trace[0][1]["dataFinal"] == (since + timedelta(days=span - 1)).strftime("%Y%m%d")
    assert replay.trace[1][1]["dataInicial"] == "20230324"
    assert replay.trace[2][1]["dataInicial"] == (since + timedelta(days=span)).strftime("%Y%m%d")


def test_weekly_open_check_does_not_turn_a_partial_page_into_absence(tmp_path, captures):
    """Collection acceptance: weekly open comparison does not infer absence from an interrupted list."""
    collector, replay = make_collector(tmp_path, captures, 95, None)
    open_row = next(row for row in rows_of(captures, 315) if row["numeroControlePNCP"] == OPEN)
    collection.integrate(collector.state, "updates", dict([summary("compra", open_row)]), NOW.isoformat())
    collector.state["open_checked"] = "2026-12-17"
    with (tmp_path / "weekly.jsonl").open("wb") as collector.log:
        collector.weekly()
        assert replay.trace == []
        collector.now = lambda: NOW + timedelta(days=1)
        with pytest.raises(collection.TimeBudget):
            collector.weekly()
    assert collector.state["open_checked"] == "2026-12-17"
    assert not collector.state["missing"] and not collector.state["deleted"]
    assert [query["pagina"] for _, query in replay.trace] == ["1", "536"]


@pytest.mark.parametrize("blocked", ["tender_updates", "first_open_list"])
def test_linked_lists_wait_for_tender_admission(tmp_path, captures, monkeypatch, blocked):
    """Review: do not close linked lists before their tenders can enter the archive."""
    monkeypatch.setattr(collection, "MODALITIES", (3,))
    truncated = lambda: (200, captures[95]["body"].encode()[:-10])
    script = [truncated, 95, truncated] if blocked == "tender_updates" else [69, 95, truncated]
    collector, replay = make_collector(tmp_path, captures, *script)
    result = collector.run()
    reached = {path for path, _ in replay.trace}
    assert "/api/consulta/v1/contratos/atualizacao" not in reached
    assert "/api/consulta/v1/atas/atualizacao" not in reached
    assert not collector.state.get("open_checked")
    assert ("updates:3" in collector.state["closed"]) == (blocked == "first_open_list")
    assert result["linked_lists_waiting_for"] == (
        ["open_proposals", "updates:3"] if blocked == "tender_updates" else ["open_proposals"])


def recorded_page(captures, number, *, page, pages, total, rows):
    original = json.loads(captures[number]["body"])
    return lambda: (200, json.dumps(original | dict(numeroPagina=page, totalPaginas=pages,
                    paginasRestantes=pages-page, totalRegistros=total, data=rows)).encode())


def test_first_open_load_admits_pages_before_an_interruption(tmp_path, captures):
    """Review: a successful page contributes tenders even when a later page cannot finish."""
    observed = rows_of(captures, 95)[0]
    suffix = recorded_page(captures, 95, page=536, pages=536, total=26765, rows=[observed])
    collector, _ = make_collector(tmp_path, captures, 95, suffix, None)
    with pytest.raises(collection.TimeBudget), (tmp_path / "weekly.jsonl").open("wb") as collector.log:
        collector.weekly()
    assert observed["numeroControlePNCP"] in collector.state["catalog"]
    assert not collector.state.get("open_checked")


@pytest.mark.parametrize("route", ["open_proposals", "publications"])
def test_comparison_finishes_a_moving_list(tmp_path, captures, route):
    """Review: changed totals do not discard a complete backward traversal."""
    first, last = rows_of(captures, 73), rows_of(captures, 216)
    shorter = route == "open_proposals"
    def page(n, rows, total):
        return recorded_page(captures, 73, page=n, pages=2, total=total, rows=rows)
    collector, replay = make_collector(tmp_path, captures, page(1, first, 87), page(2, last, 87),
                                       page(1, first, 88 if shorter else 86))
    filters = {"dataFinal": "20281231"} if shorter else dates(DAY, DAY) | {"codigoModalidadeContratacao": 7}
    with (tmp_path / "comparison.jsonl").open("wb") as collector.log:
        assert collector.compare("moving", route, filters, set())
    report = collector.state["comparisons"]["moving"]
    assert (report["distinct"], report["difference"]) == (87, -1 if shorter else 1)
    assert [query["pagina"] for _, query in replay.trace] == ["1", "2", "1"]


def test_weekly_absence_excludes_unopened_and_revoked_tenders(tmp_path, captures):
    """Review: a future deadline alone does not mean a tender is receiving proposals."""
    unopened = "87613113000140-1-000145/2026"
    revoked = "91987669000174-1-000124/2023"
    open_rows = rows_of(captures, 95)
    retained = [row for row in open_rows if row["numeroControlePNCP"] != revoked]
    collector, _ = make_collector(tmp_path, captures,
                                  recorded_page(captures, 95, page=1, pages=1, total=49, rows=retained))
    collector.state["open_checked"] = "2026-12-16"
    rows = [r for r in rows_of(captures, 73) + open_rows + rows_of(captures, 315)
            if r["numeroControlePNCP"] in {unopened, revoked, OPEN}]
    collection.integrate(collector.state, "updates", dict(summary("compra", row) for row in rows), NOW.isoformat())
    with (tmp_path / "comparison.jsonl").open("wb") as collector.log:
        collector.weekly()
    assert set(collector.state["missing"]) == {OPEN}


def test_confirmed_missing_items_are_recorded_and_not_retried(tmp_path, captures):
    """Review: HTTP 404 for a removed tender's items is evidence of a gap, not an endless job."""
    collector, replay = make_collector(tmp_path, captures, 21, None)
    control = "13107180000157-1-000088/2026"
    collector.state["catalog"][control] = {"deadline": ""}
    collection.queue(collector.state, "items", control, NOW.isoformat())
    folder = record.staged(tmp_path, DAY)
    folder.mkdir(parents=True)
    with (folder / "terminal.jsonl").open("wb") as collector.log:
        collector.work(set())
        collector.work(set())
    assert collector.state["pending"] == {} and collector.state["deleted"] == {}
    assert len(replay.trace) == 1
    assert [(row[3], row[4]) for row in observed_rows(record.join_day(tmp_path, DAY))] == [
        (404, captures[21]["body"].encode())]


def test_join_day_reports_a_duckdb_error_without_a_traceback(tmp_path, capsys):
    """Review: a malformed staged observation fails the command without exposing a driver traceback."""
    folder = record.staged(tmp_path, DAY)
    folder.mkdir(parents=True)
    (folder / "corrupt.jsonl").write_bytes(b'{"route":\n')
    with pytest.raises(SystemExit) as failure:
        cli.main(["join-day", str(tmp_path), str(DAY)])
    assert failure.value.code == 1 and not record.record_path(tmp_path, DAY).exists()
    assert capsys.readouterr().err.startswith("Não foi possível concluir:")


def test_linked_lists_resume_after_tender_admission(tmp_path, captures, monkeypatch):
    """Review: the hold clears as soon as the tender prerequisites close."""
    monkeypatch.setattr(collection, "MODALITIES", (3,))
    open_page = recorded_page(captures, 95, page=1, pages=1, total=50, rows=rows_of(captures, 95))
    collector, replay = make_collector(tmp_path, captures, 69, open_page, None)
    assert not collector.run()["linked_lists_waiting_for"]
    assert replay.trace[-1][0] == "/api/consulta/v1/contratos/atualizacao"
    assert collector.state["open_checked"] == "2026-12-23"
    assert CLOSED_ON_DAY in collector.state["catalog"]


def test_open_absence_uses_the_whole_resumed_survey_window(tmp_path, captures, monkeypatch):
    """Review: a tender must be open throughout a survey to infer absence from its pages."""
    monkeypatch.setattr(collection, "MODALITIES", (7,))
    closes_during = "04011805000191-1-000066/2026"
    opens_between = "00396895000125-1-000610/2026"
    opened_at_start = NOW + timedelta(hours=4, minutes=55)
    clock = [opened_at_start]
    open_rows = rows_of(captures, 95)
    first_page = recorded_page(captures, 95, page=1, pages=2, total=50, rows=open_rows[:25])
    last_page = recorded_page(captures, 95, page=2, pages=2, total=50, rows=open_rows[25:])
    collector, _ = make_collector(tmp_path, captures, first_page, last_page, None)
    collector.now = lambda: clock[0]
    state = collector.state
    state["open_checked"] = "2026-12-16"
    state["closed"] = {scope: DAY.isoformat() for scope in ("updates:7", "contract_updates:", "price_record_updates:")}
    state["month"] = {"month": "2026-12-01", "done": True}
    before = [r for r in rows_of(captures, 216) + rows_of(captures, 315)
              if r["numeroControlePNCP"] in {closes_during, opens_between, OPEN}]
    collection.integrate(state, "updates", dict(summary("compra", row) for row in before), NOW.isoformat())
    state["pending"].clear()
    assert collector.run()["interrupted"]

    def finish_page():
        clock[0] = opened_at_start + timedelta(minutes=45)
        return first_page()

    clock[0] = opened_at_start + timedelta(minutes=10)
    resumed, _ = make_collector(tmp_path, captures, finish_page, None)
    resumed.now = lambda: clock[0]
    resumed.run()
    assert resumed.state["open_checked"] == "2026-12-23"
    assert set(resumed.state["missing"]) == {OPEN}
