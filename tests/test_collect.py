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
