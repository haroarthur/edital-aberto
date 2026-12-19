"""PNR-53: keep the browser on the same Sergipe journey after the SQLite migration."""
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


if __name__ == "__main__":
    root = Path(sys.argv[1])
    data = example(root)
    Path(data["site"]).rename(root / "site-released")
    project_catalog(Path(data["banco"]), data["ate"], root / "site-withheld", before=data["de"])
