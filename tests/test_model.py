"""PNR-53: snapshot the real procurement observations without losing provenance."""
from hashlib import sha256
from pathlib import Path

import pytest

from edital_aberto.cli import example
from edital_aberto.model.database import connect
from edital_aberto.model.fields import unclassified
from edital_aberto.pncp.identifiers import read_json
from edital_aberto.pipeline.run import freeze, rebuild

ROOT = Path(__file__).resolve().parents[1]
BOQUIM = "11270608000152-1-000007/2026"
PEDRINHAS = "13098736000196-1-000136/2025"
CUMBE = "13112289000182-1-000010/2026"


def test_sql_answers_the_three_reference_questions(tmp_path):
    output = example(tmp_path, ROOT / "examples/sergipe")
    statements = (ROOT / "docs/stage-one.sql").read_text(encoding="utf-8").strip().removesuffix(";")
    boquim, results, pedrinhas, amendments, cumbe, _ = statements.split(";")
    with connect(Path(output["banco"]), readonly=True) as db:
        total = db.execute(boquim).fetchone()
        assert tuple(total) == (BOQUIM, "135.1", 3, pytest.approx(110.0, rel=0, abs=1e-8))
        amounts = [row["valorTotalHomologado"] for row in db.execute(results)]
        assert amounts == ["12.0", "49.0", "49.0"]
        contract = db.execute(pedrinhas).fetchone()
        assert tuple(contract) == ("13098736000196-2-000072/2025", "2323648.64", "2323648.64", 7,
                                   pytest.approx(172658.02, rel=0, abs=1e-8))
        terms = [row["valorAcrescido"] for row in db.execute(amendments)]
        assert terms == ["172658.02", "0.0", "0.0", "0.0", "0.0", "0.0", "0.0"]
        events = [row["categoriaLogManutencaoNome"] for row in db.execute(cumbe)]
        assert sorted(events) == ["Contratação"] * 3 + ["Item de Contratação"] * 5


def test_rebuild_retains_saved_bytes_and_all_paths_have_a_dictionary_entry(tmp_path):
    output = example(tmp_path / "original", ROOT / "examples/sergipe")
    database, rebuilt = Path(output["banco"]), tmp_path / "rebuilt.sqlite3"
    rebuild(database, rebuilt)
    fixture = tmp_path / "raw.jsonl"
    with fixture.open("w", encoding="utf-8") as stream:
        freeze(database, stream)
    rebuilt_fixture = tmp_path / "rebuilt-fixture.sqlite3"
    rebuild(fixture, rebuilt_fixture, fixture=True)
    with (connect(database, readonly=True) as original, connect(rebuilt, readonly=True) as copy,
          connect(rebuilt_fixture, readonly=True) as from_fixture):
        assert list(original.iterdump()) == list(copy.iterdump()) == list(from_fixture.iterdump())
        assert not list(copy.execute("PRAGMA foreign_key_check"))
        assert not list(unclassified(copy))
        captured = ROOT / "examples/sergipe/captures/boquim/items.json"
        first = copy.execute("""SELECT r.body, r.sha256, i.json_path, i.source_json
            FROM current_item i JOIN raw_response r ON r.id=i.raw_response_id WHERE numeroItem=8026031""").fetchone()
        assert first["body"] == captured.read_bytes()
        assert first["sha256"] == sha256(captured.read_bytes()).hexdigest()
        assert first["json_path"] == "/data/0"
        assert read_json(first["source_json"]) == read_json(captured.read_bytes())["data"][0]
        kinds = copy.execute("""SELECT json_type(p.source_json,'$.orgaoSubRogado'),
            json_type(p.source_json,'$.unidadeOrgao.id'), json_type(p.source_json,'$.fontesOrcamentarias')
            FROM current_procurement p WHERE procurement_control=?""", (BOQUIM,)).fetchone()
        assert tuple(kinds) == ("null", None, "array")


def test_live_capture_rebuild_classifies_paths_and_preserves_five_document_inventories(tmp_path):
    """PNR-53 requires inventory and dictionary coverage for each of the five live controls."""
    from base64 import b64decode
    from json import loads

    fixture = ROOT / "tests/fixtures/pncp/live/sergipe-five.jsonl"
    expected = {}
    for line in fixture.read_text(encoding="utf-8").splitlines():
        row = loads(line)
        capture = row.get("capture", {})
        if capture.get("endpoint") == "procurement_documents":
            control = capture["control"]
            assert control not in expected
            documents = loads(b64decode(capture["body"]))
            expected[control] = sorted((doc["sequencialDocumento"], doc["titulo"], doc["url"], row["id"], f"/{i}")
                                       for i, doc in enumerate(documents))
    assert set(expected) == {BOQUIM, PEDRINHAS, CUMBE, "13118245000160-1-000029/2026", "13128814000158-1-000144/2026"}

    database = tmp_path / "live.sqlite3"
    rebuild(fixture, database, fixture=True)
    statements = (ROOT / "docs/stage-one.sql").read_text(encoding="utf-8").strip().removesuffix(";")
    with connect(database, readonly=True) as db:
        missing = list(unclassified(db))
        assert not missing, [tuple(row) for row in missing]
        actual = {}
        for row in db.execute(statements.rsplit(";", 1)[1]):
            assert row["state"] == "ok"
            actual.setdefault(row["procurement_control"], []).append(
                (row["sequencialDocumento"], row["titulo"], row["url"], row["resposta"], row["json_path"]))
        assert actual == expected


def test_same_document_number_does_not_merge_contracts_or_procurements(tmp_path):
    output = example(tmp_path, ROOT / "examples/sergipe")
    with connect(Path(output["banco"]), readonly=True) as db:
        contracts = db.execute("""SELECT c.numeroControlePNCP, d.titulo
            FROM current_document d JOIN current_contract c ON c.entity_id=d.parent_id
            WHERE d.procurement_control=? AND d.sequencialDocumento=1 ORDER BY c.numeroControlePNCP""", (BOQUIM,))
        assert [row[0] for row in contracts] == ["11270608000152-2-000013/2026", "11270608000152-2-000014/2026"]


def test_capture_cutoff_records_calls_not_made_without_inventing_a_response(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    from edital_aberto.pipeline.run import ingest
    from edital_aberto.pncp import endpoints

    saved = read_json((ROOT / "examples/sergipe/captures/boquim/procurement.json").read_bytes())
    body = (ROOT / "examples/sergipe/captures/boquim/procurement.json").read_bytes().split(b'"data": ', 1)[1].rsplit(b'}', 1)[0]
    received = []

    class Consulta(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.path)
            self.send_response(saved["_status"])
            self.end_headers()
            self.wfile.write(body)

    original_url = endpoints.Endpoint.url
    database = tmp_path / "ingestion.sqlite3"
    with HTTPServer(("127.0.0.1", 0), Consulta) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        monkeypatch.setattr(endpoints.Endpoint, "url", lambda endpoint, **route:
            original_url(endpoint, **route).replace(endpoints.PNCP_ORIGIN, f"http://127.0.0.1:{server.server_port}"))
        try:
            receipt = ingest(database, [BOQUIM], budget=1)
        finally:
            server.shutdown()
            worker.join()
    assert receipt["chamadas"] == 1
    assert received == ["/api/consulta/v1/orgaos/11270608000152/compras/2026/7"]
    with connect(database, readonly=True) as db:
        rows = db.execute("""SELECT s.state,r.status,r.body,r.sha256 FROM response_state s
            JOIN raw_response r ON r.id=s.raw_response_id WHERE s.endpoint IN ('procurement','items') ORDER BY r.id""")
        assert [tuple(row) for row in rows] == [("ok", 200, body, sha256(body).hexdigest()), ("not_made", None, None, None)]
        assert db.execute("SELECT numeroControlePNCP FROM current_procurement").fetchone()[0] == BOQUIM


def test_tls_failure_records_the_exception_and_cause_on_each_attempt(tmp_path, monkeypatch):
    from socketserver import BaseRequestHandler, TCPServer
    from ssl import SSL_ERROR_SSL
    from threading import Thread
    from types import SimpleNamespace

    from edital_aberto.model.database import initialize
    from edital_aberto.model.load import materialize
    from edital_aberto.pipeline.run import Ingestion, control_route
    from edital_aberto.pncp import client, endpoints
    from edital_aberto.raw.store import add_batch

    class PlaintextService(BaseRequestHandler):
        def handle(self):
            self.request.recv(4096)
            self.request.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    database, fixture, rebuilt = (tmp_path / name for name in ("failed.sqlite3", "raw.jsonl", "rebuilt.sqlite3"))
    with TCPServer(("127.0.0.1", 0), PlaintextService) as server, connect(database) as db:
        host = f"https://127.0.0.1:{server.server_address[1]}"
        original_url = endpoints.Endpoint.url
        monkeypatch.setattr(endpoints.Endpoint, "url", lambda self, **route:
                            original_url(self, **route).replace(endpoints.PNCP_ORIGIN, host))
        monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=lambda: 1000, sleep=lambda _: None))
        monkeypatch.setattr(client, "_last", {})
        initialize(db)
        observed = "2026-12-18T09:00:00-03:00"
        batch = add_batch(db, "transporte-local", observed)
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            list(Ingestion(db, batch, 3).walk(endpoints.PROCUREMENT, control_route("compra", BOQUIM), control=BOQUIM))
        finally:
            server.shutdown()
            worker.join()
        materialize(db)
    with fixture.open("w", encoding="utf-8") as stream:
        freeze(database, stream)
    rebuild(fixture, rebuilt, fixture=True)
    with connect(rebuilt, readonly=True) as db:
        rows = db.execute("""SELECT r.status, r.body, r.hints_json, s.state, s.reason
            FROM raw_response r JOIN response_state s ON s.raw_response_id=r.id ORDER BY r.id""").fetchall()
        assert [(row["status"], row["body"], row["state"]) for row in rows] == [(-1, b"", "failed")] * 3
        for row in rows:
            wrapper, cause = read_json(row["hints_json"])["transport_error"]
            assert (wrapper["type"], cause["type"], cause["errno"]) == ("URLError", "SSLError", SSL_ERROR_SSL)
            assert "WRONG_VERSION_NUMBER" in cause["message"]
            assert "SSLError" in row["reason"]


def test_ingest_stops_at_the_first_certificate_verification_failure(tmp_path, monkeypatch, capsys):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from ssl import PROTOCOL_TLS_SERVER, SSLContext
    from subprocess import run
    from threading import Thread
    from types import SimpleNamespace
    from urllib.request import build_opener

    from edital_aberto.cli import main
    from edital_aberto.pncp import client, endpoints

    # Trust the disposable certificate so that only its hostname is rejected.
    certificate, key = tmp_path / "localhost.pem", tmp_path / "localhost-key.pem"
    run(["openssl", "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
         "-out", str(certificate), "-keyout", str(key)], check=True, capture_output=True)
    context = SSLContext(PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    monkeypatch.setattr(client, "_NO_REDIRECT", build_opener(client.NoRedirect()))
    monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=lambda: 1000, sleep=lambda _: None))
    monkeypatch.setattr(client, "_last", {})
    database = tmp_path / "ingestion.sqlite3"
    with HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        host = f"https://127.0.0.1:{server.server_port}"
        original_url = endpoints.Endpoint.url
        monkeypatch.setattr(endpoints.Endpoint, "url", lambda self, **route:
                            original_url(self, **route).replace(endpoints.PNCP_ORIGIN, host))
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with pytest.raises(SystemExit) as stopped:
                main(["ingerir", str(database), BOQUIM, PEDRINHAS])
        finally:
            server.shutdown()
            worker.join()
    assert stopped.value.code == 1
    assert "certificate verify failed" in capsys.readouterr().err
    with connect(database, readonly=True) as db:
        rows = db.execute("""SELECT r.endpoint, r.procurement_control, r.status, s.state, s.reason, b.completed
            FROM raw_response r JOIN response_state s ON s.raw_response_id=r.id
            JOIN observation_batch b ON b.id=r.batch_id""").fetchall()
        assert [tuple(row)[:4] for row in rows] == [("procurement", BOQUIM, -1, "failed")]
        assert "SSLCertVerificationError" in rows[0]["reason"]
        assert "IP address mismatch" in rows[0]["reason"]
        assert rows[0]["completed"] == 0


def test_http_empty_and_failed_are_classified_by_the_declared_endpoint():
    from edital_aberto.pncp import endpoints as e

    entity = ROOT / "tests/fixtures/pncp/entities/11270608000152-2026-7"
    limits = ROOT / "tests/fixtures/pncp/limits"
    empty = read_json((entity / "contract_2026_13_commitments.json").read_bytes())
    failed = read_json((limits / "missing_procurement.json").read_bytes())
    page_end = read_json((limits / "page_past_end.json").read_bytes())
    assert e.payload_rows(e.CONTRACT_COMMITMENTS, empty["_status"], empty["data"]) == ("empty", (), False)
    assert e.payload_rows(e.PROCUREMENT, failed["status"], failed["resposta"]) == ("failed", (), False)
    assert e.payload_rows(e.PUBLICATIONS, page_end["status"], None) == ("empty", (), False)


def test_repeated_saved_response_adds_evidence_without_another_revision(tmp_path):
    from edital_aberto.model.database import initialize
    from edital_aberto.model.load import materialize
    from edital_aberto.raw.store import Capture, add_batch, add_capture

    source = ROOT / "examples/sergipe/captures/boquim/procurement.json"
    saved = read_json(source.read_bytes())
    order = read_json((ROOT / "examples/sergipe/order.json").read_bytes())
    database = tmp_path / "resume.sqlite3"
    with connect(database) as db:
        initialize(db)
        first = order["referencias"]
        batch = add_batch(db, first["id"], first["observado_em"])
        add_capture(db, batch, Capture("procurement", first["observado_em"], "saved", source.read_bytes(),
                    saved["_status"], BOQUIM, saved["_url"], hints={"observations": [{"path": "/data"}]}))
        materialize(db)
    with connect(database) as db:
        second = order["segunda"]
        batch = add_batch(db, second["id"], second["observado_em"])
        add_capture(db, batch, Capture("procurement", second["observado_em"], "saved", source.read_bytes(),
                    saved["_status"], BOQUIM, saved["_url"], hints={"observations": [{"path": "/data"}]}))
    with connect(database) as db:
        materialize(db)
        row = db.execute("""SELECT COUNT(*), COUNT(DISTINCT o.revision_id), COUNT(DISTINCT o.raw_response_id)
            FROM record_observation o JOIN revision r ON r.id=o.revision_id JOIN entity e ON e.id=r.entity_id
            WHERE e.kind='procurement' AND e.procurement_control=?""", (BOQUIM,)).fetchone()
        assert tuple(row) == (2, 1, 2)


def test_invalid_link_is_kept_as_a_gap_without_blocking_later_captures(tmp_path):
    from edital_aberto.model.database import initialize
    from edital_aberto.model.load import materialize
    from edital_aberto.raw.store import Capture, add_batch, add_capture

    folder = ROOT / "examples/sergipe/captures/boquim"
    with connect(tmp_path / "archive.sqlite3") as db:
        initialize(db)
        morning = "2026-12-18T09:00:00-03:00"
        batch = add_batch(db, "referencias-salvas", morning)
        for name, endpoint, control in (("contract_2026_13", "contract", PEDRINHAS),
                                        ("procurement", "procurement", BOQUIM)):
            body = (folder / f"{name}.json").read_bytes()
            saved = read_json(body)
            add_capture(db, batch, Capture(endpoint, morning, "saved", body, saved["_status"], control, saved["_url"],
                                          hints={"observations": [{"path": "/data"}]}))
        materialize(db)
        materialize(db)
        got = db.execute("SELECT state,reason FROM response_state ORDER BY id").fetchall()
        assert [tuple(row) for row in got] == [("invalid", "vínculo com outra compra"), ("ok", None)]
        assert db.execute("SELECT numeroControlePNCP FROM current_procurement").fetchone()[0] == BOQUIM
        assert db.execute("SELECT COUNT(*) FROM current_contract").fetchone()[0] == 0


def test_bodiless_capture_does_not_claim_to_contain_json_null(tmp_path):
    from edital_aberto.model.database import initialize
    from edital_aberto.model.load import materialize
    from edital_aberto.raw.store import Capture, add_batch, add_capture

    saved = read_json((ROOT / "tests/fixtures/pncp/limits/page_past_end.json").read_bytes())
    with connect(tmp_path / "archive.sqlite3") as db:
        initialize(db)
        observed = "2026-12-16T14:18:44-03:00"
        batch = add_batch(db, "pesquisa-de-paginacao", observed)
        add_capture(db, batch, Capture("publications", observed, "http", saved["resposta"].encode(), saved["status"],
                                      url=saved["url"], parameters=saved["params"]))
        materialize(db)
        assert db.execute("SELECT state FROM response_state").fetchone()[0] == "empty"
        assert db.execute("SELECT COUNT(*) FROM observed_path").fetchone()[0] == 0


def test_schema_change_rejects_stale_database_but_raw_rebuild_still_works(tmp_path, monkeypatch):
    import pytest

    from edital_aberto.model import database as storage
    from edital_aberto.pncp.identifiers import InvalidObservation

    output = example(tmp_path / "from", ROOT / "examples/sergipe")
    database, rebuilt = Path(output["banco"]), tmp_path / "rebuilt.sqlite3"
    original_route = storage.REGISTRY["items"]
    from dataclasses import replace
    changed = replace(original_route, empty_meaning="Sem itens nesta página; não prova exclusão da compra.")
    monkeypatch.setitem(storage.REGISTRY, "items", changed)
    with connect(database) as db, pytest.raises(InvalidObservation, match="use edital-aberto reconstruir"):
        storage.initialize(db)
    rebuild(database, rebuilt)
    with connect(rebuilt) as db:
        storage.require_schema(db)
        assert db.execute("SELECT empty_meaning FROM endpoint WHERE name='items'").fetchone()[0] == (
            "Sem itens nesta página; não prova exclusão da compra.")
        assert db.execute("SELECT COUNT(*) FROM current_item WHERE procurement_control=?", (BOQUIM,)).fetchone()[0] == 4


def test_interrupted_batch_is_visible_in_the_catalog_and_rebuild(tmp_path, monkeypatch):
    import pytest

    from edital_aberto.catalog.history import Snapshot
    from edital_aberto.pipeline import run

    output = example(tmp_path / "archive", ROOT / "examples/sergipe")
    database, rebuilt = Path(output["banco"]), tmp_path / "rebuilt.sqlite3"

    def interrupt(self, control):
        raise KeyboardInterrupt

    monkeypatch.setattr(run.Ingestion, "procurement", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run.ingest(database, [BOQUIM, PEDRINHAS, CUMBE, "13118245000160-1-000029/2026", "13128814000158-1-000144/2026"], budget=500)
    rebuild(database, rebuilt)
    with connect(rebuilt, readonly=True) as db:
        notes = Snapshot(db).context(None)["lacunas"]["observações"]
        assert "Lote interrompido: nem todas as consultas previstas foram feitas." in notes
        query = (ROOT / "docs/stage-one.sql").read_text(encoding="utf-8").rsplit(";", 2)[-2]
        rows = [dict(row) for row in db.execute(query)]
        assert len({r["procurement_control"] for r in rows if r["lote_concluido"] == 0}) == 5
        [missing] = [r for r in rows if r["procurement_control"] == BOQUIM and r["lote_concluido"] == 0]
        assert (missing["state"], missing["status"], missing["resposta"], missing["sequencialDocumento"]) == (
            "unrecorded", None, None, None)
        assert any(r["procurement_control"] == BOQUIM and r["lote_concluido"] == 1 and r["sequencialDocumento"] == 1
                   for r in rows)
