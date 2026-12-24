"""The scheduled run of specs/collection.md, on answers recorded from PNCP, each run on a new machine."""
import json
from datetime import timedelta
from hashlib import sha256
from itertools import count

import duckdb
import pytest

from edital_aberto import daily, stores
from edital_aberto.documents.run import run as documents
from edital_aberto.pncp import endpoints

from test_collect import NOW, OPEN, OPEN_LIST, UPDATES, Killed, Pncp, address, captures, open_rows, row_of  # noqa: F401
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
        return json.loads((self.store / "public/catalog.json").read_bytes())

    def open_controls(self):
        files = [str(path) for path in (self.store / "public/open").rglob("*.parquet")]
        return duckdb.execute("SELECT DISTINCT purchase FROM read_parquet(?) ORDER BY 1", [files]).fetchall()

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
    assert {path.split("/")[1] for path in machines.files("public") if path.startswith(("open/", "index/"))} == {"2026-12-23"}

    daily.rebuild(str(machines.store), tmp_path / "rebuild")
    assert machines.catalog()["build"] != catalog["build"] and machines.catalog()["days"] == catalog["days"]
    assert machines.open_controls() == open_now


@pytest.mark.parametrize("dies_at", ["responses/", "open/", "catalog.json"])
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
    assert not (machines.store / "public/catalog.json").exists()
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


def test_no_call_is_made_during_the_maintenance_hour(tmp_path, captures):
    """Ministry's reply, LAI request 18002.015781/2026-20: PNCP has maintenance from 4 to 5 AM in Brasília."""
    pncp = source(captures)
    machines = Machines(tmp_path, pncp)
    pncp.now = NOW + timedelta(minutes=80)  # 04:20 in Brasília
    assert machines.run() == 0
    assert pncp.calls == []
    pncp.now += timedelta(hours=1)
    assert machines.run() == 0
    assert pncp.calls and machines.catalog()["days"] == ["2026-12-22"]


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

    # The tender changes and names the same file again.
    pncp.now = NOW + timedelta(days=2)
    pncp.history(OPEN, (6, 0, "2026-12-22T10:00:00"), (6, 0, "2026-12-24T23:00:00"))
    pncp.show(UPDATES, [row_of(captures, OPEN) | dict(dataAtualizacaoGlobal="2026-12-24T23:00:00")], mode=8)
    assert machines.run() == 0
    pncp.now += timedelta(days=1)
    assert machines.run() == 0
    assert [path for path, _ in pncp.calls].count("orgaos/77778819000109/compras/2026/43/arquivos") == 2
    assert not {"pages/2026/12/24.parquet", "pages/2026/12/25.parquet"} & set(machines.files("record"))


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
