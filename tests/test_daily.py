"""The scheduled run of specs/collection.md, on answers recorded from PNCP, each run on a new machine."""
import csv
import io
import json
import shutil
import subprocess
import sys
from datetime import date, timedelta
from hashlib import sha256
from itertools import count
from pathlib import Path

import duckdb
import pytest

from edital_aberto import daily, stores
from edital_aberto.documents.run import run as documents
from edital_aberto.pncp import endpoints

from test_collect import (NOW, OPEN, OPEN_LIST, UPDATES, Killed, Pncp, address, captures, open_rows, row_of,  # noqa: F401
                          rows_of)
from test_documents import FIXTURES, capture


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(endpoints, "COLLECTION_INTERVALS", {})
    monkeypatch.setattr(endpoints, "DETAIL_INTERVAL", 0)


class Machines:
    """Each scheduled run starts with an empty folder and the same stores."""

    def __init__(self, folder, pncp, documents=None):
        self.folder, self.pncp, self.documents, self.number = folder, pncp, documents, count()
        self.store = folder / "store"

    def run(self):
        work = self.folder / f"machine-{next(self.number)}"
        return daily.run(str(self.store), work, transport=self.pncp, now=lambda: self.pncp.now, documents=self.documents)

    def files(self, name):
        return {path.relative_to(self.store / name).as_posix(): path.read_bytes()
                for path in sorted((self.store / name).rglob("*")) if path.is_file()}

    def catalog(self):
        from edital_aberto.tables.archive import attach_lake, catalog_info, load_extensions
        with duckdb.connect() as db:
            load_extensions(db)
            attach_lake(db, self.store / "public", alias="lake", read_only=True)
            return catalog_info(db, "lake")

    def open_controls(self):
        from edital_aberto.tables.archive import attach_lake, load_extensions
        with duckdb.connect() as db:
            load_extensions(db)
            attach_lake(db, self.store / "public", alias="lake", read_only=True)
            return db.execute("""SELECT control FROM lake.records
                WHERE purchase IS NULL AND status = 1 AND gone_by IS DISTINCT FROM 'history' AND gone_by IS DISTINCT FROM 'address'
                ORDER BY 1""").fetchall()

    def state(self, name):
        digest = json.loads((self.store / "state/manifest.json").read_bytes()).get(name)
        return digest and json.loads((self.store / "state/blobs" / digest).read_bytes())

    def saved(self):
        return set(json.loads((self.store / "state/manifest.json").read_bytes()))


def source(captures):
    pncp = Pncp(captures, 69, 73)
    pncp.show(OPEN_LIST, open_rows(captures)[:20])
    pncp.show(UPDATES, [row_of(captures, OPEN)], mode=8)
    return pncp


def test_each_closed_day_enters_the_record_and_the_tables_once(tmp_path, captures):
    """Goal: once a day the closed day is added to the record as one file, then to the tables and the open tenders."""
    machines = Machines(tmp_path, source(captures))
    assert machines.run() == 0
    first = machines.files("record")
    assert list(first) == ["responses/2026/12/22.parquet"]
    assert machines.catalog()["days"] == ["2026-12-22"] and machines.open_controls()
    assert not [path for path in machines.saved() if path.startswith(("staged/2026-12-22", "responses"))]

    machines.pncp.now += timedelta(hours=1)
    assert machines.run() == 0
    assert machines.files("record") == first

    machines.pncp.now = NOW + timedelta(days=1)
    assert machines.run() == 0
    assert list(machines.files("record")) == ["responses/2026/12/22.parquet", "responses/2026/12/23.parquet"]
    assert machines.files("record")["responses/2026/12/22.parquet"] == first["responses/2026/12/22.parquet"]
    catalog, open_now = machines.catalog(), machines.open_controls()
    assert catalog["days"] == ["2026-12-22", "2026-12-23"]
    assert "edital.ducklake" in machines.files("public")

    daily.rebuild(str(machines.store), tmp_path / "rebuild")
    assert machines.catalog()["build"] != catalog["build"] and machines.catalog()["days"] == catalog["days"]
    assert machines.open_controls() == open_now


def test_a_publication_says_what_history_it_moved_and_what_it_took(tmp_path, captures, capsys, monkeypatch):
    """specs/collection.md: each publication notes what it brought, sent and took, and the budget comes from that."""
    machines = Machines(tmp_path, source(captures))
    assert machines.run() == 0
    held = machines.files("public")
    capsys.readouterr()
    staged, publish = {}, daily.publish

    def watched(public, out):
        staged.update((path.relative_to(out).as_posix(), path.stat().st_size) for path in out.rglob("*") if path.is_file())
        return publish(public, out)

    monkeypatch.setattr(daily, "publish", watched)
    machines.pncp.now = NOW + timedelta(days=1)
    assert machines.run() == 0
    [usage] = [json.loads(line)["usage"] for line in capsys.readouterr().out.splitlines()
               if line.startswith('{"published":')]
    after = machines.files("public")
    sent = [name for name in after if name not in held or name in ("edital.ducklake", "fields.csv")]
    assert usage["uploaded_bytes"] == sum(len(after[name]) for name in sent)
    brought = sum(size for name, size in staged.items() if name.startswith("data/") and name in held)
    assert usage["downloaded_bytes"] == brought > 0
    for took in ("seconds", "publish_seconds", "cpu_seconds", "peak_memory_bytes"):
        assert usage[took] > 0, took


def test_switch_from_old_format_rebuilds_from_record_and_removes_legacy_files(tmp_path, captures):
    """If the hourly job published days in the old format before DuckLake lands, rebuild all record days and remove legacy files."""
    machines = Machines(tmp_path, source(captures))
    assert machines.run() == 0
    # Simulate an existing old-format public store while record already holds 2026-12-22.
    pub = machines.store / "public"
    shutil.rmtree(pub)
    for rel, body in (
        ("catalog.json", b'{"build":"old","first_day":"2026-12-22","last_day":"2026-12-22","days":["2026-12-22"],"index":["index/2026-12-22"]}'),
        ("tables/2026-12-22/purchase/SE.parquet", b"old"),
        ("open/2026-12-22/purchase/SE.parquet", b"old"),
        ("index/2026-12-22/00.parquet", b"old"),
    ):
        p = pub / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)

    machines.pncp.now = NOW + timedelta(days=1)
    assert machines.run() == 0
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]
    remaining = machines.files("public")
    assert "edital.ducklake" in remaining
    assert not any(k == "catalog.json" or k.startswith(("tables/", "open/", "index/")) for k in remaining)


@pytest.mark.parametrize("dies_at", ["responses/", "data/", "edital.ducklake"])
def test_a_run_that_dies_while_publishing_is_finished_by_the_next(tmp_path, captures, monkeypatch, dies_at):
    """Goal: a killed run is continued by the next; a day whose catalog is missing is published again."""
    machines = Machines(tmp_path, source(captures))
    upload, dead = stores.Folder.upload, []

    def dying(store, pairs):
        # Nothing leaves a machine that has died, the saved state included.
        if dead or any(key.startswith(dies_at) for _, key in pairs):
            dead.append(True)
            raise Killed
        upload(store, pairs)

    with monkeypatch.context() as patch:
        patch.setattr(stores.Folder, "upload", dying)
        with pytest.raises(Killed):
            machines.run()
    assert not (machines.store / "public/edital.ducklake").exists()
    recorded = machines.files("record")

    machines.pncp.now += timedelta(hours=1)
    assert machines.run() == 0
    assert machines.catalog()["days"] == ["2026-12-22"] and machines.open_controls()
    assert list(machines.files("record")) == ["responses/2026/12/22.parquet"]
    assert recorded.items() <= machines.files("record").items()


def test_a_run_that_dies_while_saving_leaves_the_state_before_it(tmp_path, captures, monkeypatch):
    """Goal: a killed run is continued by the next, from the last state saved whole."""
    machines = Machines(tmp_path, source(captures))
    assert machines.run() == 0
    upload = stores.Folder.upload

    def dying(store, pairs):
        if any(key == daily.MANIFEST for _, key in pairs):
            raise Killed
        upload(store, pairs)

    machines.pncp.now += timedelta(days=1)
    with monkeypatch.context() as patch:
        patch.setattr(stores.Folder, "upload", dying)
        with pytest.raises(Killed):
            machines.run()
    machines.pncp.now += timedelta(hours=2)  # after the maintenance hour
    assert machines.run() == 0
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]
    assert list(machines.files("record")) == ["responses/2026/12/22.parquet", "responses/2026/12/23.parquet"]


def test_a_refusal_of_the_first_calls_stops_the_collection(tmp_path, captures):
    """Goal: the first live run starts with a few calls of each route and stops if PNCP refuses them."""
    pncp = source(captures)
    machines = Machines(tmp_path, pncp)
    recorded = pncp.__call__

    def refusing(url, params, **hooks):
        status, headers, body = recorded(url, params, **hooks)
        return (403, headers, b"") if url.endswith("/proposta") else (status, headers, body)

    machines.pncp = refusing
    refusing.now = pncp.now
    assert machines.run() == 1
    assert [path for path, _ in pncp.calls] == ["contratacoes/atualizacao", "contratacoes/proposta"]
    pncp.calls.clear()
    assert machines.run() == 1
    assert pncp.calls == [] and not machines.files("record")


@pytest.mark.parametrize("minutes", [57, 80])  # 03:57 and 04:20 in Brasília
def test_no_call_is_made_during_the_maintenance_hour(tmp_path, captures, minutes):
    """Ministry's reply, LAI request 18002.015781/2026-20: PNCP has maintenance from 4 to 5 AM in Brasília."""
    pncp = source(captures)
    machines = Machines(tmp_path, pncp)
    pncp.now = NOW + timedelta(minutes=minutes)
    assert machines.run() == 0
    assert pncp.calls == []
    pncp.now += timedelta(hours=2)
    assert machines.run() == 0
    assert pncp.calls and machines.catalog()["days"] == ["2026-12-22"]


def test_a_run_that_reaches_the_maintenance_hour_before_collecting_makes_no_call(tmp_path, captures, monkeypatch):
    """Goal: the daily work waits through the maintenance. The time before the first call counts, however long."""
    pncp = source(captures)
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0
    pncp.calls.clear()
    pncp.now = NOW + timedelta(days=1, minutes=17)  # 03:17 in Brasília
    read_cat = daily.read_catalog

    def slow(public, address):
        # The published catalog arrives only after 04:00.
        pncp.now = NOW + timedelta(days=1, minutes=65)
        return read_cat(public, address)

    monkeypatch.setattr(daily, "read_catalog", slow)
    assert machines.run() == 0
    assert pncp.calls == []


def short(rows):
    """A list that reports one record more than it ever gives."""
    return rows + rows[:1]


def declared(machines):
    return [(row["list"], row.get("day")) for row in machines.catalog()["differences"] or []]


def overtaken(pncp):
    """The maintenance hour arrives while the collection is reading: the second time the last list of the first calls is asked."""
    asked = []

    def stop(path):
        asked.extend([path] * (path == "atas/atualizacao"))
        if len(asked) == 2:
            pncp.now = NOW + timedelta(minutes=65)

    pncp.stop = stop


def test_a_collection_that_ends_in_maintenance_reads_again_later_and_keeps_what_fell_short(tmp_path, captures):
    """Goal: the second reading of the first working day waits through the maintenance, and every closed day that fell
    short stays declared (specs/collection.md), though later runs read the same list again."""
    pncp = source(captures)
    pncp.show(UPDATES, short(rows_of(captures, 73)[:3]), mode=7)
    machines = Machines(tmp_path, pncp)
    pncp.now = NOW + timedelta(minutes=17)  # 03:17 in Brasília
    overtaken(pncp)
    assert machines.run() == 0
    assert machines.files("record") == {} and machines.state("second_reading.json") is None

    pncp.stop = lambda path: None
    pncp.now = NOW + timedelta(days=1)
    assert machines.run() == 0
    assert machines.catalog()["days"] == ["2026-12-23"] and machines.state("second_reading.json")["day"] == "2026-12-23"
    assert declared(machines) == [("updates:7", "2026-12-22"), ("updates:7", "2026-12-23")]


def test_a_comparison_that_is_whole_again_is_no_longer_declared(tmp_path, captures):
    """specs/mcp.md: a comparison without a day is declared only until the next report."""
    pncp = source(captures)
    pncp.show(OPEN_LIST, short(open_rows(captures)[:20]))
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0
    undated = lambda: [name for name, day in declared(machines) if day is None]
    assert undated() == ["open"]
    pncp.show(OPEN_LIST, open_rows(captures)[:20])
    pncp.now += timedelta(days=8)  # the open list is compared once a week
    # Some tenders that fell due meanwhile answer nothing, and the day is ready once they are declared gaps.
    for _ in range(12):
        assert machines.run() == 0
        pncp.now += timedelta(hours=2)
    assert len(machines.catalog()["days"]) > 1 and undated() == []


def test_the_first_working_day_reads_one_list_a_second_time(tmp_path, captures, monkeypatch):
    """Goal: on the first live working day, compare one list read last page first with a second reading."""
    pncp = source(captures)
    first, second = rows_of(captures, 73)[:2]
    pncp.show(UPDATES, [first], mode=6)
    read_again = daily.second_reading

    def a_record_later(*arguments):
        pncp.show(UPDATES, [first, second], mode=6)
        return read_again(*arguments)

    monkeypatch.setattr(daily, "second_reading", a_record_later)
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0
    found = machines.state("second_reading.json")
    assert (found["day"], found["list"], found["first"], found["second"]) == ("2026-12-22", "updates:6", 1, 2)
    assert (found["only_first"], found["only_second"]) == ([], [second["numeroControlePNCP"]])
    pncp.now += timedelta(days=1)
    assert machines.run() == 0
    assert machines.state("second_reading.json") == found


def test_a_second_reading_that_reaches_the_maintenance_hour_takes_the_day_to_a_later_run(tmp_path, captures, monkeypatch):
    """specs/collection.md: a second reading that does not fit before the maintenance postpones the day's join."""
    pncp = source(captures)
    machines = Machines(tmp_path, pncp)
    read_again = daily.second_reading

    def late(*arguments):
        pncp.now = NOW + timedelta(minutes=60)  # 04:00 in Brasília
        return read_again(*arguments)

    monkeypatch.setattr(daily, "second_reading", late)
    pncp.now = NOW + timedelta(minutes=17)  # 03:17 in Brasília
    assert machines.run() == 0
    assert machines.files("record") == {} and any(name.startswith("staged/") for name in machines.saved())

    monkeypatch.setattr(daily, "second_reading", read_again)
    pncp.now = NOW + timedelta(hours=2)
    assert machines.run() == 0
    assert machines.catalog()["days"] == ["2026-12-22"] and machines.state("second_reading.json")["day"] == "2026-12-22"


def test_a_lost_state_is_recovered_from_the_record_and_the_tables(tmp_path, captures):
    """specs/collection.md: without the state, the record says which days are closed; without one of the record and the
    tables, the collection stops instead of starting the archive again."""
    machines = Machines(tmp_path, source(captures))
    assert machines.run() == 0
    first = machines.files("record")
    shutil.rmtree(machines.store / "state")
    machines.pncp.now += timedelta(days=1)
    assert machines.run() == 0
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"] and first.items() <= machines.files("record").items()

    shutil.rmtree(machines.store / "state")
    (machines.store / "public/edital.ducklake").unlink()
    machines.pncp.calls.clear()
    machines.pncp.now = NOW + timedelta(days=2, minutes=65)  # 04:05 in Brasília
    assert machines.run() == 0
    assert machines.pncp.calls == [] and not any(name.startswith("responses/") for name in machines.saved())
    machines.pncp.now += timedelta(hours=2)
    with pytest.raises(ValueError, match="o estado se perdeu"):
        machines.run()
    assert machines.pncp.calls == [] and not any(name.startswith("responses/") for name in machines.saved())


def test_a_state_older_than_the_record_never_returns_its_answers(tmp_path, captures):
    """Goal: each day is added once. Answers older than a recorded day must not enter a later one."""
    pncp = source(captures)
    machines = Machines(tmp_path, pncp)
    pncp.now = NOW + timedelta(minutes=17)  # 03:17 in Brasília: collected, and left for later by the maintenance
    overtaken(pncp)
    assert machines.run() == 0
    shutil.copytree(machines.store / "state", tmp_path / "older")
    pncp.stop = lambda path: None
    pncp.now = NOW + timedelta(hours=2)
    assert machines.run() == 0 and machines.catalog()["days"] == ["2026-12-22"]
    shutil.rmtree(machines.store / "state")
    shutil.copytree(tmp_path / "older", machines.store / "state")

    pncp.now = NOW + timedelta(days=1)
    assert machines.run() == 0
    times = [duckdb.execute("SELECT min(epoch(seen_at)), max(epoch(seen_at)) FROM read_parquet(?)",
                            [str(machines.store / f"record/responses/2026/12/{day}.parquet")]).fetchone() for day in (22, 23)]
    assert times[0][1] < times[1][0]


def test_pages_enter_the_record_and_originals_stay_private(tmp_path, captures):
    """The scheduled run passes the collection's answers to documents and publishes only the pages (specs/documents.md)."""
    scan = next(FIXTURES.glob("*proposal-page-1.pdf")).read_bytes()
    url = "https://pncp.gov.br/pncp-api/v1/orgaos/77778819000109/compras/2026/43/arquivos/1"
    offline = tmp_path / "offline"
    offline.mkdir()
    (offline / sha256(url.encode()).hexdigest()).write_bytes(scan)
    pncp = source(captures)
    pncp.history(OPEN, (6, 0, "2026-12-22T10:00:00"))
    listing = json.loads(capture(dict(url=url, titulo="proposta.pdf"), "procurement_documents")["body"])
    pncp.answers[address(OPEN, "arquivos")] = 200, json.dumps(listing).encode()
    machines = Machines(tmp_path, pncp, documents=("--offline-files", str(offline)))
    for moment in (NOW, NOW + timedelta(hours=1), NOW + timedelta(days=1)):
        pncp.now = moment
        assert machines.run() == 0
    pages = duckdb.execute("SELECT url, method, text FROM read_parquet(?) WHERE method IS NOT NULL",
                           [str(machines.store / "record/pages/2026/12/23.parquet")]).fetchall()
    assert [(found, method) for found, method, _ in pages] == [(url, "image")] and "PROPOSTA" in pages[0][2].upper()
    assert machines.files("originals") == {sha256(url.encode()).hexdigest(): scan}
    assert scan not in [*machines.files("record").values(), *machines.files("public").values()]
    assert not [path for path in machines.saved() if path.startswith("documents/pages")]

    pncp.now = NOW + timedelta(days=2)
    pncp.history(OPEN, (6, 0, "2026-12-22T10:00:00"), (6, 0, "2026-12-24T23:00:00"))
    pncp.show(UPDATES, [row_of(captures, OPEN) | dict(dataAtualizacaoGlobal="2026-12-24T23:00:00")], mode=8)
    assert machines.run() == 0
    pncp.now += timedelta(days=1)
    assert machines.run() == 0
    assert [path for path, _ in pncp.calls].count("orgaos/77778819000109/compras/2026/43/arquivos") == 2
    assert not {"pages/2026/12/24.parquet", "pages/2026/12/25.parquet"} & set(machines.files("record"))


def scanned(tmp_path, captures):
    """An open tender naming one scanned file, whose original the reader retains."""
    scan = next(FIXTURES.glob("*proposal-page-1.pdf")).read_bytes()
    url = "https://pncp.gov.br/pncp-api/v1/orgaos/77778819000109/compras/2026/43/arquivos/1"
    offline = tmp_path / "offline"
    offline.mkdir()
    (offline / sha256(url.encode()).hexdigest()).write_bytes(scan)
    pncp = source(captures)
    pncp.history(OPEN, (6, 0, "2026-12-22T10:00:00"))
    listing = json.loads(capture(dict(url=url, titulo="proposta.pdf"), "procurement_documents")["body"])
    pncp.answers[address(OPEN, "arquivos")] = 200, json.dumps(listing).encode()
    return Machines(tmp_path, pncp, documents=("--offline-files", str(offline))), {sha256(url.encode()).hexdigest(): scan}


def test_the_record_alone_gives_the_counts_of_the_budget(tmp_path, captures):
    """specs/architecture.md: one query over the record repeats the counts of the budget, among them the files removed."""
    machines, original = scanned(tmp_path, captures)
    [size] = map(len, original.values())
    text = (FIXTURES / "unused-encrypted-member.docx").read_bytes()
    url = "https://pncp.gov.br/pncp-api/v1/orgaos/77778819000109/compras/2026/43/arquivos/2"
    (tmp_path / "offline" / sha256(url.encode()).hexdigest()).write_bytes(text)
    listing = address(OPEN, "arquivos")
    added = json.loads(capture(dict(url=url, titulo="termo.docx"), "procurement_documents")["body"])
    machines.pncp.answers[listing] = 200, json.dumps(json.loads(machines.pncp.answers[listing][1]) + added).encode()
    for moment in (NOW, NOW + timedelta(hours=1), NOW + timedelta(days=1)):
        machines.pncp.now = moment
        assert machines.run() == 0
    # Two days later the tender's history cites its files again, and their list no longer names the one it had.
    machines.pncp.history(OPEN, (6, 0, "2026-12-22T10:00:00"), (6, 0, "2026-12-24T23:00:00"))
    machines.pncp.show(UPDATES, [row_of(captures, OPEN) | dict(dataAtualizacaoGlobal="2026-12-24T23:00:00")], mode=8)
    machines.pncp.answers[address(OPEN, "arquivos")] = 200, b"[]"
    for days in (2, 3):
        machines.pncp.now = NOW + timedelta(days=days)
        assert machines.run() == 0

    script = Path(__file__).parents[1] / "scripts/record_counts.py"
    printed = subprocess.run([sys.executable, str(script), str(machines.store / "record")],
                             check=True, capture_output=True, text=True).stdout
    counted = {(row["day"], row["measure"], row["route"]): float(row["value"])
               for row in csv.DictReader(io.StringIO(printed))}
    of = lambda measure, route="": {day: value for (day, name, of), value in counted.items()
                                    if (name, of) == (measure, route)}
    assert of("calls", "procurement_documents") == {"2026-12-22": 1, "2026-12-24": 1}
    assert of("files") == {"2026-12-23": 2} and of("file_bytes") == {"2026-12-23": size + len(text)}
    assert of("weak_file_bytes") == {"2026-12-23": size} and of("weak_file_share") == {"2026-12-23": .5}
    assert of("pages_image") == of("excerpts_native") == {"2026-12-23": 1} and not of("pages_native")
    assert of("private_area_days") == {"2026-12-23": pytest.approx(90_000_000_000 / size)}
    assert of("removed_files") == {"2026-12-24": 2}
    record = machines.files("record")
    assert of("record_bytes")["2026-12-23"] == sum(len(record[f"{kind}/2026/12/23.parquet"])
                                                   for kind in ("responses", "pages"))


@pytest.mark.parametrize("dies_at", ["pages/", "edital.ducklake"])
def test_a_run_that_dies_while_publishing_loses_neither_an_original_nor_the_pages(tmp_path, captures, monkeypatch, dies_at):
    """specs/documents.md: a weak file's original is retained; the record keeps its pages."""
    machines, original = scanned(tmp_path, captures)
    assert machines.run() == 0
    upload, dead = stores.Folder.upload, []

    def dying(store, pairs):
        if dead or any(key.startswith(dies_at) for _, key in pairs):
            upload(store, [] if dead else [(path, key) for path, key in pairs if not key.startswith(dies_at)])
            dead.append(True)
            raise Killed
        upload(store, pairs)

    # The run that reads the file also closes a day, and dies with that day half published.
    machines.pncp.now = NOW + timedelta(days=1)
    with monkeypatch.context() as patch:
        patch.setattr(stores.Folder, "upload", dying)
        with pytest.raises(Killed):
            machines.run()
    machines.pncp.now += timedelta(hours=2)
    assert machines.run() == 0
    assert machines.files("originals") == original
    assert "pages/2026/12/23.parquet" in machines.files("record")


def test_a_reader_killed_between_files_keeps_what_it_had_read(tmp_path):
    """specs/documents.md: the next run reconciles the readings already written with the state."""
    scan = next(FIXTURES.glob("*proposal-page-1.pdf")).read_bytes()
    urls = [f"https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos/{n}" for n in (16, 17)]
    listings = [capture(dict(url=url, titulo="proposta.pdf"), "procurement_documents") | dict(url=url.rsplit("/", 1)[0] + f"?{n}")
                for n, url in enumerate(urls)]
    folder, private = tmp_path / "record", tmp_path / "private"
    read = []

    def killed(url):
        if read:
            raise Killed
        read.append(url)
        return 200, {}, scan

    with pytest.raises(Killed):
        documents(listings, folder, private, transport=killed)
    (folder / "pages/cut-0.tmp").write_bytes(b'{"url"')
    documents([], folder, private, transport=lambda url: (200, {}, scan))
    assert sorted(json.loads((private / "documents.json").read_bytes())["kept"]) == urls
    assert not list((folder / "pages").glob("*.tmp"))


def test_a_weak_reading_without_its_original_is_read_again_from_the_record(tmp_path):
    """specs/documents.md: --reread takes weak files from the private area or from PNCP again."""
    scan = next(FIXTURES.glob("*proposal-page-1.pdf")).read_bytes()
    url = "https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos/16"
    folder, private = tmp_path / "record", tmp_path / "private"
    listing = capture(dict(url=url, titulo="proposta.pdf"), "procurement_documents")
    documents([listing], folder, private, transport=lambda url: (200, {}, scan), limit=0)
    [first] = (folder / "pages").glob("*.jsonl")
    receipt = json.loads(first.read_text().splitlines()[0])
    assert receipt["retained"] is False and not (private / sha256(url.encode()).hexdigest()).exists()
    report = documents([], folder, private, transport=lambda url: (200, {}, scan), reread=True, receipts=[receipt])
    assert report["read"] == 1 and len(list((folder / "pages").glob("*.jsonl"))) == 2


def test_only_the_second_run_in_a_row_that_pncp_never_answers_fails(tmp_path, captures, capsys):
    """specs/collection.md: one run in which PNCP answers nothing warns, the next one in a row fails, and an answer
    starts the count again."""
    pncp = source(captures)
    pncp.history(OPEN, (6, 0, "2026-12-22T10:00:00"))
    files = address(OPEN, "arquivos")
    # One part is left to ask again, so the runs of the same day call PNCP without reading a list, which would also fail
    # for staying on a page.
    pncp.answers[files] = 500, b""
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    def silent(url, params, **hooks):
        hooks["on_attempt"](url, -1, {}, b"", None)
        return -1, {}, b""

    def scheduled(transport, moment):
        transport.now = moment
        machines.pncp = transport
        capsys.readouterr()
        code = machines.run()
        return code, [line for line in capsys.readouterr().out.splitlines() if line.startswith("::")]

    warned = 0, ["::warning::o PNCP não respondeu nenhuma chamada"]
    assert scheduled(silent, NOW + timedelta(hours=2)) == warned
    assert scheduled(silent, NOW + timedelta(hours=5)) == (
        1, ["::error::o PNCP não respondeu nenhuma chamada nesta execução nem na anterior"])
    pncp.answers[files] = 200, b"[]"
    assert scheduled(pncp, NOW + timedelta(hours=10)) == (0, [])
    assert scheduled(silent, NOW + timedelta(days=1)) == warned


def test_a_list_that_stays_on_a_page_fails_from_the_second_run(tmp_path, captures, capsys):
    """Goal: a list stuck on a page does not show as passed; one page that fails once does."""
    pncp = source(captures)
    machines = Machines(tmp_path, pncp)
    answer = pncp.__call__

    def broken(url, params, **hooks):
        if not url.endswith("/proposta"):
            return answer(url, params, **hooks)
        hooks["on_attempt"](url, 200, {}, b"{", None)
        return 200, {}, b"{"

    broken.now = pncp.now
    machines.pncp = broken
    assert machines.run() == 0
    broken.now += timedelta(hours=2)
    assert machines.run() == 1
    assert "parada na página 1" in capsys.readouterr().out
    pncp.now = broken.now + timedelta(hours=1)
    machines.pncp = pncp
    assert machines.run() == 0


def test_invalid_document_listing_does_not_block_daily_publication(tmp_path, captures, capsys):
    pncp = source(captures)
    url = 'https://pncp.gov.br/pncp-api/v1/orgaos/77778819000109/compras/2026/43/arquivos/1'
    invalid = [b'<html>unavailable</html>', b'{"data": []}', b'[null]', b'[{}]', b'[{"url":"https://[broken"}]',
               json.dumps([dict(url=url, titulo=1.5)]).encode()]
    others = [row for row in open_rows(captures) if row['numeroControlePNCP'] != OPEN]
    rows = [row_of(captures, OPEN), *others[:len(invalid) - 1]]
    tenders = dict(zip((row['numeroControlePNCP'] for row in rows), invalid, strict=True))
    pncp.show(OPEN_LIST, rows)
    items = b'[{"numeroItem":1}]'
    for tender, body in tenders.items():
        pncp.history(tender, (4, 0, '2026-12-22T10:00:00'), (6, 0, '2026-12-22T10:00:00'))
        pncp.answers[address(tender, 'arquivos')] = 200, body
        pncp.answers[address(tender, 'itens?pagina=1&tamanhoPagina=500')] = 200, items
    machines = Machines(tmp_path, pncp, documents=('--offline-files', str(tmp_path)))

    for attempt, hour in enumerate((0, 2, 4, 9), 1):
        pncp.now = NOW + timedelta(hours=hour)
        assert machines.run() == 0
        pending = machines.state('state.json')['pending']
        assert {tender: pending[tender]['parts']['procurement_documents'][0] for tender in tenders} == dict.fromkeys(tenders, attempt)
    discoveries = [entry['document_discovery'] for line in capsys.readouterr().out.splitlines()
                   if 'document_discovery' in (entry := json.loads(line))]
    assert discoveries[-1]['invalid_responses'] == {'procurement_documents': 4 * len(tenders)}
    assert machines.catalog()['days'] == ['2026-12-22']
    from edital_aberto.tables.archive import attach_lake
    with duckdb.connect() as db:
        attach_lake(db, machines.store / 'public', alias='lake', read_only=True)
        gaps = dict(db.execute('SELECT control, has_gap FROM lake.records WHERE list_contains(?, control)', [list(tenders)]).fetchall())
    assert gaps == dict.fromkeys(tenders, True)
    first = str(machines.store / 'record/responses/2026/12/22.parquet')
    for tender, body in tenders.items():
        assert duckdb.execute('SELECT DISTINCT status, body FROM read_parquet(?) WHERE url LIKE ?',
                              [first, '%' + address(tender, 'arquivos')]).fetchall() == [(200, body)]
        assert duckdb.execute('SELECT body FROM read_parquet(?) WHERE url LIKE ?',
                              [first, '%' + address(tender, 'itens?pagina=1&tamanhoPagina=500')]).fetchall() == [(items,)]

    files = {tender: 'https://pncp.gov.br/pncp-api' + address(tender, 'arquivos/1').removeprefix('/api/pncp') for tender in tenders}
    for tender, found in files.items():
        listed_file = capture(dict(url=found, titulo='proposta.pdf'), 'procurement_documents')
        pncp.answers[address(tender, 'arquivos')] = 200, listed_file['body'].encode()
    pncp.now = NOW + timedelta(days=1)
    assert machines.run() == 0
    assert set(files.values()) <= set(machines.state('private/documents.json')['pending'])
    assert not set(tenders) & set(machines.state('state.json')['pending'])
    assert machines.catalog()['days'] == ['2026-12-22', '2026-12-23']


def listing(*rows):
    return json.dumps(dict(data=rows, totalRegistros=len(rows), totalPaginas=1, numeroPagina=1)).encode()


@pytest.mark.parametrize('path, body, calls', [
    ('/arquivos', b'[{"url":"https://pncp.gov.br/pncp-api/v1/orgaos/77778819000109/compras/2026/43/arquivos/1"}]', 12),
    ('/arquivos', b'[null]', 11),
    ('/arquivos', b'[{"url":"https://[broken"}]', 11),
    ('/contratacoes/proposta', listing(None), 6),
    ('/contratacoes/proposta', listing(dict(numeroControlePNCP=5)), 6),
    ('/contratos/atualizacao', listing(None), 11),
    ('/atas/atualizacao', listing(None), 11),
])
def test_startup_samples_only_what_it_can_read(path, body, calls, capsys):
    def transport(url, params=None, **hooks):
        if url.endswith(path):
            return 200, {}, body
        if url.endswith('/contratacoes/proposta'):
            return 200, {}, listing(dict(numeroControlePNCP='77778819000109-1-000043/2026'))
        return 204, {}, b''

    daily.probe(transport, NOW.date())
    assert len(capsys.readouterr().out.splitlines()) == calls


def test_sleep_past_maintenance_stops_further_calls(tmp_path, captures, monkeypatch):
    """specs/collection.md: a sleep that carries the run past 4 AM Brasilia must not make further PNCP calls."""
    import time as time_module
    from datetime import datetime, timezone

    # Start at 03:17 Brasilia (06:17 UTC), 43 minutes before the 04:00 Brasilia maintenance hour.
    pncp = source(captures)
    pncp.now = datetime(2026, 12, 23, 6, 17, tzinfo=timezone.utc)
    machines = Machines(tmp_path, pncp)
    # Seed state so probe does not run; this test observes the collection loop itself.
    assert machines.run() == 0
    pncp.now = datetime(2026, 12, 24, 6, 17, tzinfo=timezone.utc)

    wall_clock = [1000.0]
    uptime_clock = [500.0]
    slept = False

    monkeypatch.setattr(time_module, "monotonic", lambda: uptime_clock[0])
    monkeypatch.setattr(time_module, "clock_gettime", lambda _cid: wall_clock[0])

    def sleep_during_first_call(url, params=None, **hooks):
        nonlocal slept
        answer = pncp(url, params, **hooks)
        if not slept:
            slept = True
            # Simulate 63 minutes of macOS sleep: monotonic pauses, wall/boottime and now advance to 04:20 BRT.
            wall_clock[0] += 63 * 60
            pncp.now += timedelta(minutes=63)
        return answer

    calls_before = len(pncp.calls)
    work = tmp_path / "after-sleep"
    daily.run(str(machines.store), work, transport=sleep_during_first_call, now=lambda: pncp.now, documents=None)
    assert slept
    assert len(pncp.calls) - calls_before == 1


def test_main_no_documents_skips_document_queue(tmp_path, monkeypatch):
    """CLI --no-documents passes documents=None so national OCR/document reading stays paused."""
    seen = {}

    def fake_run(where, work, *, seconds, documents):
        seen.update(where=where, work=work, seconds=seconds, documents=documents)
        return 0

    monkeypatch.setattr(daily, "run", fake_run)
    assert daily.main([str(tmp_path), "--store", "hf:example", "--no-documents"]) == 0
    assert seen["documents"] is None
    with pytest.raises(SystemExit) as rejected:
        daily.main([str(tmp_path), "--store", "hf:example", "--no-documents", "--offline-files", str(tmp_path)])
    assert rejected.value.code == 2


def test_long_daily_run_retries_failed_open_tender_and_publishes_same_run(tmp_path, captures, monkeypatch):
    """A single daily run (seconds=86400) retries a failed open-tender part later in the same run and publishes."""
    pncp = source(captures)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    # Fail the open tender's history on the first attempt, then answer normally on the retry an hour later.
    target = address(OPEN, "historico")
    attempts = [0]

    def flaky(url, params=None, **hooks):
        if target in url and attempts[0] < 1:
            attempts[0] += 1
            hooks["before_attempt"]()
            hooks["on_attempt"](url, 503, {}, b"", None)
            return 503, {}, b""
        return pncp(url, params, **hooks)

    def advance(wait_seconds):
        pncp.now += timedelta(seconds=wait_seconds)

    monkeypatch.setattr(daily.time, "sleep", advance)
    work = tmp_path / "long-retry"
    code = daily.run(str(machines.store), work, seconds=86400, transport=flaky, now=lambda: pncp.now, documents=None)
    assert code == 0
    assert attempts[0] >= 1
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]


def test_long_daily_run_saves_finished_turns_before_interruption(tmp_path, captures, monkeypatch):
    """When a multi-turn daily run is interrupted on a later turn, finished turns are already saved in the store."""
    pncp = source(captures)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1)
    before_manifest = (machines.store / "state/manifest.json").read_bytes()
    turns = [0]
    manifest_at_turn2_start = []
    real_collect = daily.collect

    def collect_two_turns(work, day, seconds, **kwargs):
        turns[0] += 1
        if turns[0] == 1:
            return real_collect(work, day, 0.0001, **kwargs)
        manifest_at_turn2_start.append((machines.store / "state/manifest.json").read_bytes())
        raise SystemExit("simulated kill on turn 2")

    monkeypatch.setattr(daily, "collect", collect_two_turns)
    work = tmp_path / "interrupted-turn2"
    with pytest.raises(SystemExit, match="simulated kill"):
        daily.run(str(machines.store), work, seconds=86400, transport=pncp, now=lambda: pncp.now, documents=None)
    assert turns[0] == 2
    assert manifest_at_turn2_start[0] != before_manifest


def test_long_daily_run_retries_part_failing_twice_then_answers(tmp_path, captures, monkeypatch):
    """A part that fails twice (making the second turn silent) still retries and publishes in the same run."""
    pncp = Pncp(captures, 69, 73)
    pncp.show(OPEN_LIST, [row_of(captures, OPEN)])
    pncp.show(UPDATES, [row_of(captures, OPEN)], mode=8)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    # Mark monthly comparison done so turn 2 calls only the retrying part and becomes silent on its second 503.
    work_seed = tmp_path / "seed-twice"
    _, _, _, state_store, orig_store = daily.open_stores(str(machines.store))
    daily.restore(state_store, work_seed)
    st = json.loads((work_seed / "state.json").read_bytes())
    st["month"]["done"] = True
    (work_seed / "state.json").write_text(json.dumps(st))
    daily.save(state_store, orig_store, work_seed, set())

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    target = address(OPEN, "historico")
    succeed_after = pncp.now + timedelta(hours=2)
    failed_times = []

    def fail_twice(url, params=None, **hooks):
        if target in url and pncp.now < succeed_after:
            failed_times.append(pncp.now)
            hooks["before_attempt"]()
            hooks["on_attempt"](url, 503, {}, b"", None)
            return 503, {}, b""
        return pncp(url, params, **hooks)

    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    code = daily.run(str(machines.store), tmp_path / "fail-twice", seconds=86400, transport=fail_twice,
                     now=lambda: pncp.now, documents=None)
    assert code == 0
    assert len(set(failed_times)) >= 2
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]


def test_long_daily_run_retries_failed_list_without_failed_parts(tmp_path, captures, monkeypatch):
    """When a list fails on turn 1 with no failed part, a later turn retries it and publishes the day."""
    pncp = Pncp(captures, 69)
    pncp.show(OPEN_LIST, [])
    pncp.show(UPDATES, [], mode=8)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    succeed_after = pncp.now + timedelta(minutes=30)
    failed_once = [False]

    def fail_list_once(url, params=None, **hooks):
        if "contratacoes/atualizacao" in url and (params or {}).get("codigoModalidadeContratacao") == 8 and pncp.now < succeed_after:
            failed_once[0] = True
            hooks["before_attempt"]()
            hooks["on_attempt"](url, 503, {}, b"", None)
            return 503, {}, b""
        return pncp(url, params, **hooks)

    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    code = daily.run(str(machines.store), tmp_path / "list-retry", seconds=86400, transport=fail_list_once,
                     now=lambda: pncp.now, documents=None)
    assert code == 0
    assert failed_once[0]
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]


def test_long_daily_run_recovers_after_silent_turn(tmp_path, captures, monkeypatch):
    """One completely silent turn (PNCP outage) does not end the daily run; the next turn recovers and publishes."""
    pncp = source(captures)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    outage_until = pncp.now + timedelta(minutes=30)

    def outage_then_ok(url, params=None, **hooks):
        if pncp.now < outage_until:
            hooks["before_attempt"]()
            hooks["on_attempt"](url, 503, {}, b"", None)
            return 503, {}, b""
        return pncp(url, params, **hooks)

    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    code = daily.run(str(machines.store), tmp_path / "silent-turn", seconds=86400, transport=outage_then_ok,
                     now=lambda: pncp.now, documents=None)
    assert code == 0
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]


def test_long_daily_run_waits_an_hour_for_previous_day_failed_part(tmp_path, captures, monkeypatch):
    """A part that first failed the day before is not retried twice within the same hour."""
    pncp = source(captures)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    # Inject a failed pending part whose first failure was 24 hours earlier.
    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    target = address(OPEN, "historico")
    call_times = []
    waits = []

    def always_fail_then_succeed(url, params=None, **hooks):
        if target in url:
            call_times.append(pncp.now)
            if len(call_times) < 2:
                hooks["before_attempt"]()
                hooks["on_attempt"](url, 503, {}, b"", None)
                return 503, {}, b""
        return pncp(url, params, **hooks)

    def record_sleep(wait_seconds):
        waits.append(wait_seconds)
        pncp.now += timedelta(seconds=wait_seconds)

    monkeypatch.setattr(daily.time, "sleep", record_sleep)
    # Seed a state where OPEN's history already failed once 24h ago so first + 1h is already in the past.
    work_seed = tmp_path / "seed"
    daily.restore(daily.open_stores(str(machines.store))[3], work_seed)
    st = json.loads((work_seed / "state.json").read_bytes())
    st["pending"][OPEN] = dict(
        after=None, since="2026-12-22T10:00:00+00:00", deadline="2028-12-31T23:59:59",
        parts={"procurement_history": [1, (pncp.now - timedelta(hours=24)).isoformat(timespec="seconds")]},
    )
    (work_seed / "state.json").write_text(json.dumps(st))
    _, _, _, state_store, orig_store = daily.open_stores(str(machines.store))
    daily.save(state_store, orig_store, work_seed, set())

    code = daily.run(str(machines.store), tmp_path / "old-fail", seconds=86400, transport=always_fail_then_succeed,
                     now=lambda: pncp.now, documents=None)
    assert code == 0
    assert len(call_times) >= 2
    assert (call_times[1] - call_times[0]).total_seconds() >= 3600
    assert all(w >= 3600 for w in waits)


def test_long_daily_run_recovers_from_store_errors_at_start_and_save(tmp_path, captures, monkeypatch):
    """Transient store connection errors at startup and during save retry until the limit and still publish."""
    pncp = source(captures)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    real_open = daily.open_stores
    real_save = daily.save
    open_calls = [0]
    save_calls = [0]

    def flaky_open(where):
        open_calls[0] += 1
        if open_calls[0] == 1:
            raise ConnectionError("network unreachable at wake")
        return real_open(where)

    def flaky_save(state, originals, work, held):
        save_calls[0] += 1
        if save_calls[0] == 1:
            raise ConnectionError("transient store error on save")
        return real_save(state, originals, work, held)

    monkeypatch.setattr(daily, "open_stores", flaky_open)
    monkeypatch.setattr(daily, "save", flaky_save)
    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    code = daily.run(str(machines.store), tmp_path / "store-retry", seconds=86400, transport=pncp,
                     now=lambda: pncp.now, documents=None)
    assert code == 0
    assert open_calls[0] >= 2
    assert save_calls[0] >= 2
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]


def test_long_daily_run_returns_zero_when_stuck_page_clears_in_later_turn(tmp_path, captures, monkeypatch):
    """A page stuck in early turns that succeeds in a later turn returns exit code 0 from the last turn."""
    pncp = Pncp(captures, 69)
    pncp.show(OPEN_LIST, [])
    pncp.show(UPDATES, [], mode=8)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    turn = [0]
    real_collect = daily.collect

    def stuck_then_clear(work, day, seconds, **kwargs):
        turn[0] += 1
        report = real_collect(work, day, seconds, **kwargs)
        if turn[0] <= 2:
            # Simulate a page stuck in turns 1 and 2 before clearing in turn 3.
            report["stuck"] = {"updates:8": 1}
            report["ready_to_join"] = False
        return report

    monkeypatch.setattr(daily, "collect", stuck_then_clear)
    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    code = daily.run(str(machines.store), tmp_path / "stuck-clears", seconds=86400, transport=pncp,
                     now=lambda: pncp.now, documents=None)
    assert turn[0] == 3
    assert code == 0


def test_store_retry_preserves_unrelated_files_in_work_folder(tmp_path, captures, monkeypatch):
    """A store retry clears only collection paths and leaves unrelated files in the work folder untouched."""
    pncp = Pncp(captures, 69)
    pncp.show(OPEN_LIST, [])
    pncp.show(UPDATES, [], mode=8)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    work = tmp_path / "shared-work"
    work.mkdir()
    keep = work / "notes.txt"
    keep.write_text("do not delete")

    real_open = daily.open_stores
    calls = [0]

    def fail_once(where):
        calls[0] += 1
        if calls[0] == 1:
            raise ConnectionError("wifi not ready")
        return real_open(where)

    monkeypatch.setattr(daily, "open_stores", fail_once)
    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    assert daily.run(str(machines.store), work, seconds=86400, transport=pncp, now=lambda: pncp.now, documents=None) == 0
    assert keep.read_text() == "do not delete"


def test_failed_save_after_finished_turn_retries_without_rereading(tmp_path, captures, monkeypatch):
    """If save fails once after a finished turn, finally retries save and keeps that turn without re-reading PNCP."""
    pncp = Pncp(captures, 69)
    pncp.show(OPEN_LIST, [])
    pncp.show(UPDATES, [], mode=8)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    real_save = daily.save
    save_calls = [0]

    def fail_first_save(*args, **kwargs):
        save_calls[0] += 1
        if save_calls[0] == 1:
            raise ConnectionError("transient save error")
        return real_save(*args, **kwargs)

    calls_before = len(pncp.calls)
    monkeypatch.setattr(daily, "save", fail_first_save)
    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    assert daily.run(str(machines.store), tmp_path / "save-retry", seconds=86400, transport=pncp,
                     now=lambda: pncp.now, documents=None) == 0
    assert save_calls[0] >= 2
    # updates:8 for 2026-12-23 was read only once, not re-read after the transient save failure.
    updates8 = [q for path, q in pncp.calls[calls_before:]
                if path == "contratacoes/atualizacao" and q.get("codigoModalidadeContratacao") == "8"]
    assert len(updates8) == 1
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]


def test_long_daily_run_recovers_from_duckdb_read_catalog_error(tmp_path, captures, monkeypatch):
    """A transient DuckDB IOException in read_catalog retries in the same daily run and publishes."""
    pncp = Pncp(captures, 69)
    pncp.show(OPEN_LIST, [])
    pncp.show(UPDATES, [], mode=8)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    real_read_catalog = daily.read_catalog
    calls = [0]

    def flaky_catalog(*args, **kwargs):
        calls[0] += 1
        if calls[0] == 1:
            raise duckdb.IOException("IO Error: Could not establish connection error for HTTP HEAD")
        return real_read_catalog(*args, **kwargs)

    monkeypatch.setattr(daily, "read_catalog", flaky_catalog)
    monkeypatch.setattr(daily.time, "sleep", lambda s: setattr(pncp, "now", pncp.now + timedelta(seconds=s)))
    assert daily.run(str(machines.store), tmp_path / "duckdb-retry", seconds=86400, transport=pncp,
                     now=lambda: pncp.now, documents=None) == 0
    assert calls[0] >= 2
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]


def test_long_daily_run_recovers_from_tables_process_error(tmp_path, captures, monkeypatch):
    """A failed tables subprocess retries after RETRY_WAIT in the same daily run and publishes."""
    import subprocess as sp

    pncp = Pncp(captures, 69)
    pncp.show(OPEN_LIST, [])
    pncp.show(UPDATES, [], mode=8)
    pncp.now = NOW
    machines = Machines(tmp_path, pncp)
    assert machines.run() == 0

    pncp.now = NOW + timedelta(days=1, hours=3, minutes=17)
    real_tables = daily.tables
    calls = [0]
    waits = []

    def flaky_tables(*args, **kwargs):
        calls[0] += 1
        if calls[0] == 1:
            raise sp.CalledProcessError(1, ["tables"])
        return real_tables(*args, **kwargs)

    def record_sleep(wait_seconds):
        waits.append(wait_seconds)
        pncp.now += timedelta(seconds=wait_seconds)

    monkeypatch.setattr(daily, "tables", flaky_tables)
    monkeypatch.setattr(daily.time, "sleep", record_sleep)
    assert daily.run(str(machines.store), tmp_path / "tables-retry", seconds=86400, transport=pncp,
                     now=lambda: pncp.now, documents=None) == 0
    assert calls[0] >= 2
    assert any(w >= daily.RETRY_WAIT for w in waits)
    assert machines.catalog()["days"] == ["2026-12-22", "2026-12-23"]
