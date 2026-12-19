"""PNR-53: snapshot the real procurement observations without losing provenance."""
from hashlib import sha256
from pathlib import Path

from edital_aberto.cli import example
from edital_aberto.model.database import connect
from edital_aberto.model.fields import unclassified
from edital_aberto.pncp.identifiers import read_json
from edital_aberto.pipeline.run import rebuild

ROOT = Path(__file__).resolve().parents[1]
BOQUIM = "11270608000152-1-000007/2026"
PEDRINHAS = "13098736000196-1-000136/2025"
CUMBE = "13112289000182-1-000010/2026"


def test_sql_answers_the_three_reference_questions(tmp_path):
    output = example(tmp_path, ROOT / "examples/sergipe")
    with connect(Path(output["banco"]), readonly=True) as db:
        total = db.execute("""SELECT valorTotalHomologado,
            (SELECT SUM(valorTotalHomologado) FROM current_item_result WHERE procurement_control=p.procurement_control),
            (SELECT COUNT(*) FROM current_item_result WHERE procurement_control=p.procurement_control)
            FROM current_procurement p WHERE p.procurement_control=?""", (BOQUIM,)).fetchone()
        assert tuple(total) == (13510, 11000, 3)
        contract = db.execute("""SELECT c.numeroControlePNCP, c.valorGlobal, c.valorInicial, COUNT(*), SUM(a.valorAcrescido)
            FROM current_contract c JOIN current_contract_amendment a ON a.parent_id=c.entity_id
            WHERE c.procurement_control=? GROUP BY c.numeroControlePNCP""", (PEDRINHAS,)).fetchone()
        assert tuple(contract) == ("13098736000196-2-000072/2025", 232364864, 232364864, 7, 17265802)
        events = db.execute("""SELECT categoriaLogManutencaoNome, COUNT(*) FROM current_event
            WHERE procurement_control=? AND tipoLogManutencaoNome='Retificação' GROUP BY 1 ORDER BY 1""", (CUMBE,))
        assert [tuple(row) for row in events] == [("Contratação", 3), ("Item de Contratação", 5)]


def test_rebuild_retains_saved_bytes_and_all_paths_have_a_dictionary_entry(tmp_path):
    output = example(tmp_path / "original", ROOT / "examples/sergipe")
    database, rebuilt = Path(output["banco"]), tmp_path / "rebuilt.sqlite3"
    rebuild(database, rebuilt)
    with connect(database, readonly=True) as original, connect(rebuilt, readonly=True) as copy:
        assert list(original.iterdump()) == list(copy.iterdump())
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
            original_url(endpoint, **route).replace("https://pncp.gov.br", f"http://127.0.0.1:{server.server_port}"))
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
        assert db.execute("SELECT valorTotalHomologado FROM current_procurement").fetchone()[0] == 13510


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
