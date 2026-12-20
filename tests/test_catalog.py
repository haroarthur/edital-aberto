"""The offline Sergipe catalog keeps its history and sources when replayed from SQLite."""
import sys
from pathlib import Path

import pytest

from edital_aberto.catalog.history import Snapshot
from edital_aberto.catalog.objects import read_object, write_object
from edital_aberto.cli import example, project_catalog
from edital_aberto.model.database import connect
from edital_aberto.pncp.identifiers import InvalidObservation, read_json

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/sergipe"
PAGE_NOTICE = "13118245000160-1-000029/2026"


@pytest.fixture
def catalog(tmp_path):
    data = example(tmp_path / "replay", SAMPLE)
    return Path(data["banco"]), Path(data["site"]), data["de"], data["ate"]


def read_ref(site, reference):
    return read_object(site / "dados", reference)


def notices(site, pointer):
    summary = read_ref(site, pointer["resumo"])
    periods = read_ref(site, summary["regioes"]["SE"]["periodos"])["periodos"]
    return [row for ref in periods["2026-09"] for row in read_ref(site, ref)["linhas"]]


def detail(site, pointer, notice=PAGE_NOTICE):
    return read_ref(site, next(row["detalhe"] for row in notices(site, pointer) if row["id"] == notice))


def pointer(site):
    return read_json((site / "atual-catalogo.json").read_bytes())


def test_pinned_snapshot_shows_document_metadata_before_page(catalog, tmp_path):
    database, _, _, _ = catalog
    with connect(database, readonly=True) as db:
        earliest = Snapshot(db).editions[1]
    site = tmp_path / "earliest"
    start = project_catalog(database, earliest, site)
    assert start["manifesto"]["sha256"] == earliest
    manifest = read_ref(site, start["manifesto"])
    assert manifest["cobertura"]["ufs"] == []
    aviso = detail(site, start)
    assert not aviso["paginas"] and 26 in {p["documento"] for p in aviso["pendentes"]}
    assert len(notices(site, start)) == 6


def test_page_release_and_revocation_match_the_exact_revision(catalog, tmp_path):
    database, released, before, after = catalog
    released_pointer = pointer(released)
    [released_page] = detail(released, released_pointer)["paginas"]
    summary = read_ref(released, released_pointer["resumo"])
    [ref] = summary["permissoes"]
    [permission] = read_ref(released, ref)["linhas"]
    assert permission["revisao_documento"] == released_page["revisao_documento"]
    assert permission["revisao_compra"] == released_page["revisao_compra"]
    assert permission["fonte"].endswith("/compras/2026/29/arquivos/26")
    text = read_object(released / "textos", permission["arquivo"])
    assert text["texto"] == "AVISO DE HOMOLOGAÇÃO CONCORRÊNCIA ELETRÔNICA Nº 8/2026"
    withheld = tmp_path / "withheld"
    withheld_pointer = project_catalog(database, after, withheld, before=before)
    [withheld_page] = detail(withheld, withheld_pointer)["paginas"]
    assert withheld_page["estado"] == "retida"
    assert not read_ref(withheld, withheld_pointer["resumo"])["permissoes"]
    assert not list((withheld / "textos").iterdir())


def test_public_catalog_withholds_free_text_page_locator(catalog, tmp_path):
    from edital_aberto.model.load import materialize
    from edital_aberto.pncp.identifiers import canonical_json
    from edital_aberto.raw.store import Capture, add_batch, add_capture, finish_batch

    database, _, _, _ = catalog
    page = read_json((SAMPLE / "award_page.json").read_bytes())
    order = read_json((SAMPLE / "order.json").read_bytes())
    locator = "homologacao/parecer-interno.pdf, página 1"
    body = canonical_json(dict(page, localizador=locator)).encode()
    observed = order["segunda"]["observado_em"]
    with connect(database) as db:
        batch = add_batch(db, "leitura-interna", observed)
        add_capture(db, batch, Capture(None, observed, "saved", body, hints={"source": "sergipe_page", "observations": [dict(
            endpoint=None, table="page_excerpt", path="", control=PAGE_NOTICE, owner=("document", 26), representation="excerpt")]}))
        finish_batch(db, batch)
        materialize(db)
        edition = Snapshot(db).edition
        assert db.execute("SELECT localizador FROM page_excerpt WHERE localizador=?", (locator,)).fetchone()[0] == locator
    site = tmp_path / "public"
    notice = detail(site, project_catalog(database, edition, site))
    public_pages = notice["paginas"]
    evidence = read_ref(site, notice["evidencia"])
    assert [p.get("localizador") for p in public_pages] == ["página 1", None]
    assert [p["localizador"] for p in evidence["paginas"]] == ["página 1", None]
    assert [r["chave"][-1] for r in evidence["registros"] if r["tipo"] == "pagina"] == ["página 1", None]


def test_rejects_approval_for_another_snapshot_and_corrupt_catalog_object(catalog, tmp_path):
    database, site, before, after = catalog
    with pytest.raises(InvalidObservation, match="outra edição"):
        project_catalog(database, after, tmp_path / "invalid", approval={"edicao": before, "paginas": []})
    summary = read_ref(site, pointer(site)["resumo"])
    summary_ref = summary["regioes"]["SE"]["periodos"]
    corrupted = site / "dados" / f"{summary_ref['sha256']}.json"
    corrupted.write_bytes(b"corrompido")
    with pytest.raises(InvalidObservation, match="corrompido"):
        project_catalog(database, after, site, before=before, approval=None)


def test_regeneration_keeps_metadata_objects_and_drops_old_page_permissions(catalog):
    database, site, before, after = catalog
    summary = read_ref(site, pointer(site)["resumo"])
    object_path = site / "dados" / f"{summary['regioes']['SE']['periodos']['sha256']}.json"
    original = object_path.stat().st_ino
    updated = project_catalog(database, after, site, before=before)
    assert read_ref(site, updated["resumo"])["regioes"] == summary["regioes"]
    assert object_path.stat().st_ino == original
    assert not list((site / "textos").iterdir())


def test_comparison_reads_changes_sources_and_gaps_from_the_same_snapshot(catalog):
    _, site, _, _ = catalog
    history = detail(site, pointer(site), "11270608000152-1-000007/2026")
    evidence = read_ref(site, history["evidencia"])
    records = {row["revisao"]: row for row in evidence["registros"]}
    contracts = [records[row["revisao"]] for row in evidence["mudancas"] if records[row["revisao"]]["tipo"] == "contrato"]
    assert [row["dados"]["sequencialContrato"] for row in contracts] == [13, 14]
    assert contracts[0]["resposta"]["caminho"] == "/data"
    assert contracts[0]["fonte"].endswith("/contratos/2026/13")
    assert any("Item 8026034: o evento consta no PNCP" in row["motivo"] for row in evidence["lacunas"])


def test_large_history_round_trips_in_size_limited_parts(tmp_path):
    records = read_json((SAMPLE / "captures/detail_sample.json").read_bytes())
    pages = [read_json((SAMPLE / f"captures/boquim/{name}.json").read_bytes()) for name in
             ("items", "procurement_history", "procurement_documents")]
    history = [records, pages] * 6
    ref = write_object(tmp_path, history)
    assert ref["fragmentado"] and all(f.stat().st_size <= 512 * 1024 for f in tmp_path.iterdir())
    assert read_object(tmp_path, ref) == history


@pytest.mark.parametrize("change,message", [("origin", "documentos do órgão"), ("reading", "difere da leitura")])
def test_rejects_non_agency_and_altered_page_approval(catalog, tmp_path, change, message):
    database, _, _, edition = catalog
    page = read_json((SAMPLE / "award_page.json").read_bytes())
    with connect(database, readonly=True) as db:
        [citation] = Snapshot(db).comparison(PAGE_NOTICE)["dossie"]["paginas"]
    request = dict(citation, aviso=PAGE_NOTICE, origem="orgao", dados=page)
    altered = dict(origem="licitante") if change == "origin" else dict(dados=dict(page, localizador="página 2"))
    with pytest.raises(InvalidObservation, match=message):
        project_catalog(database, edition, tmp_path / "rejected", approval={"edicao": edition, "paginas": [request | altered]})


@pytest.mark.parametrize("outcome", ["ilegivel", "ausente", "pendente", "substituida"])
def test_unavailable_or_superseded_page_never_gets_a_download(catalog, tmp_path, outcome):
    from edital_aberto.model.load import materialize
    from edital_aberto.pncp.identifiers import canonical_json
    from edital_aberto.raw.store import Capture, add_batch, add_capture, finish_batch

    database, _, _, approved_edition = catalog
    page = read_json((SAMPLE / "award_page.json").read_bytes())
    order = read_json((SAMPLE / "order.json").read_bytes())
    with connect(database) as db:
        approved = Snapshot(db, approved_edition)
        [citation] = approved.comparison(PAGE_NOTICE)["dossie"]["paginas"]
        before = dict(citation, aviso=PAGE_NOTICE, origem="orgao", dados=page)
        observed = order["segunda"]["observado_em"]
        batch = add_batch(db, f"revisão-{outcome}", observed)
        if outcome == "substituida":
            path = SAMPLE / "captures/detail_sample.json"
            body = path.read_bytes()
            works = read_json(body)
            position, work = next((i, w) for i, w in enumerate(works) if w["numeroControlePNCP"] == PAGE_NOTICE)
            index, record = next((i, d) for i, d in enumerate(work["arquivos"]) if d["sequencialDocumento"] == 26)
            select = [field for field in record if field != "_head"]
            add_capture(db, batch, Capture("procurement_documents", observed, "saved", body, work["status"]["arquivos"],
                PAGE_NOTICE, hints={"source": "sergipe_procurements", "observations": [dict(
                path=f"/{position}/arquivos/{index}", shape="object", select_fields=select)]}))
        else:
            # Keep the real page's identity while exercising each recorded reading outcome.
            body = canonical_json(dict(estado=outcome, parte=page["parte"], localizador=page["localizador"])).encode()
            add_capture(db, batch, Capture(None, observed, "saved", body, hints={"source": "sergipe_page", "observations": [dict(
                endpoint=None, table="page_excerpt", path="", control=PAGE_NOTICE, owner=("document", 26), representation="excerpt")]}))
        finish_batch(db, batch)
        materialize(db)
        edition = Snapshot(db).edition
    site = tmp_path / f"site-{outcome}"
    result = project_catalog(database, edition, site, approval={"edicao": edition, "paginas": [before]})
    [reading] = detail(site, result)["paginas"]
    assert reading["estado"] == outcome
    assert reading["revisao_documento"] == citation["revisao_documento"]
    assert not read_ref(site, result["resumo"])["permissoes"]
    assert not list((site / "textos").iterdir())


def test_comparison_keeps_seven_terms_separate_from_reported_amount_and_rectification(catalog):
    from decimal import Decimal

    # This assertion belongs to the catalog comparison, not the SQL sum.
    database, _, before, after = catalog
    with connect(database, readonly=True) as db:
        snapshot = Snapshot(db, after)
        contract = snapshot.comparison("13098736000196-1-000136/2025", before)["dossie"]
        cumbe = snapshot.comparison("13112289000182-1-000010/2026", before)["dossie"]
        terms = [r for r in contract["registros"] if r["tipo"] == "termo"]
        assert [change["revisao"] for change in contract["mudancas"]] == [term["revisao"] for term in terms]
        assert [term["chave"][-1] for term in terms] == list(range(1, 8))
        assert contract["informados"][0]["valor"] == Decimal("2323648.64")
        assert contract["calculados"][0]["valor"] == Decimal("2496306.66")
        gaps = {gap["revisao"] for gap in cumbe["lacunas"] if gap.get("categoria") == "Contratação"}
        assert len(gaps) == 3
        assert gaps <= {change["revisao"] for change in cumbe["mudancas"]
                         if change["classe"] == "retificacao_informada" and not change["campos"]}


def test_a_b_a_keeps_null_distinct_from_absent_in_each_reversal(tmp_path):
    from edital_aberto.model.database import initialize
    from edital_aberto.model.load import materialize
    from edital_aberto.raw.store import Capture, add_batch, add_capture, finish_batch

    detail_capture = SAMPLE / "captures/boquim/contract_2026_13.json"
    linked_capture = ROOT / "tests/fixtures/pncp/entities/11270608000152-2026-7/price_record_1_contracts.json"
    order = read_json((SAMPLE / "order.json").read_bytes())
    control = "11270608000152-1-000007/2026"
    sources = [(detail_capture, "/data"), (linked_capture, "/data/data/0"), (detail_capture, "/data")]
    with connect(tmp_path / "reversal.sqlite3") as db:
        initialize(db)
        for key, (source, path) in zip(("referencias", "primeira", "segunda"), sources, strict=True):
            phase = order[key]
            batch = add_batch(db, phase["id"], phase["observado_em"])
            body = source.read_bytes()
            source_record = read_json(body)
            # Exercise one revision stream with two real payload shapes, without claiming these were a historical reversal.
            add_capture(db, batch, Capture("contract", phase["observado_em"], "saved", body, source_record["_status"],
                    control, source_record["_url"], hints={"observations": [dict(path=path)]}))
            finish_batch(db, batch)
        materialize(db)
        snapshot = Snapshot(db)
        result = snapshot.comparison(control, snapshot.editions[1])["dossie"]
        assert [change["classe"] for change in result["mudancas"]] == ["correcao", "correcao"]
        assert [field for change in result["mudancas"] for field in change["campos"]
                if field["campo"] == "/codigoPaisFornecedor"] == [
            dict(campo="/codigoPaisFornecedor", antes=True, depois=False),
            dict(campo="/codigoPaisFornecedor", antes=False, depois=True),
        ]
        first, second, third = result["registros"]
        assert first["dados"]["codigoPaisFornecedor"] is third["dados"]["codigoPaisFornecedor"] is None
        assert "codigoPaisFornecedor" not in second["dados"]
        assert first["sha256"] == third["sha256"] and first["revisao"] != third["revisao"]
        assert [second["anterior"], third["anterior"]] == [first["revisao"], second["revisao"]]


def test_amendment_document_owner_includes_its_contract():
    from edital_aberto.catalog.history import record_key
    from edital_aberto.pncp.identifiers import canonical_json

    contracts = ("11270608000152-2-000013/2026", "11270608000152-2-000014/2026")
    keys = [record_key("document", canonical_json(["contract", contract, "contract_amendment", 1]), "1")
            for contract in contracts]
    assert keys == [
        ["documento", "contrato:11270608000152-2-000013/2026/termo:1", 1],
        ["documento", "contrato:11270608000152-2-000014/2026/termo:1", 1],
    ]


if __name__ == "__main__":
    root = Path(sys.argv[1])
    data = example(root)
    Path(data["site"]).rename(root / "site-released")
    project_catalog(Path(data["banco"]), data["ate"], root / "site-withheld", before=data["de"])
