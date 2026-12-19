"""The catalog must show the evidence from the pinned Parquet edition."""
import sys
from pathlib import Path

import pytest

from test_edicoes import Rodada as EditionRun, ler as read_fixture, observar as observe
from edital_aberto.cli import example, project_catalog
from edital_aberto.historico import HistoricoInvalido, hash_json, ler_json as read_json

PAGE_NOTICE = "13118245000160-1-000029/2026"
NO_DOCUMENTS = dict(acao="conjunto", tipo="documento", aviso=PAGE_NOTICE, dono="compra",
                    dados=[], total=0, fonte="/arquivos")


def replay(root):
    captures = read_fixture("examples/sergipe/captures/detail_sample.json")
    record = next(a for a in captures if a["numeroControlePNCP"] == PAGE_NOTICE)
    procurement = record["contratacao"]
    document = next(detail for detail in record["arquivos"] if detail["sequencialDocumento"] == 26)
    page = read_fixture("examples/sergipe/award_page.json")
    run = EditionRun(root)
    run.descobrir(*(a["contratacao"] for a in captures))
    metadata = run.gravar("metadados", "detalhes", observe("compra", procurement),
                         observe("documento", document, aviso=PAGE_NOTICE))["edicao"]
    revisions = {m["tipo"]: m["id"] for m in run.linhas("mudancas")}
    citation = dict(aviso=PAGE_NOTICE, revisao_documento=revisions["documento"], revisao_compra=revisions["compra"])
    text = dict(acao="pagina", **citation, dados=page)
    released = run.gravar("texto", "texto", text)["edicao"]
    editions = {"metadados": metadata, "disponivel": released}
    for state in ("ilegivel", "ausente", "pendente"):
        failure = dict(estado=state, parte=page["parte"], localizador=page["localizador"])
        editions[state] = run.gravar(state, "texto", {**text, "dados": failure})["edicao"]
    run.gravar("restaurado", "texto", text)
    editions["retirada"] = run.gravar("sem-arquivo", "detalhes", NO_DOCUMENTS)["edicao"]
    editions["substituida"] = run.gravar("reativada", "detalhes", observe("documento", document, aviso=PAGE_NOTICE))["edicao"]
    return editions, dict(**citation, leitura=hash_json(page), origem="orgao", dados=page)


def read_object_ref(site, ref):
    return read_json((site / "dados" / f"{ref['sha256']}.json").read_bytes())


def notices(site, pointer):
    summary = read_object_ref(site, pointer["resumo"])
    periods = read_object_ref(site, summary["regioes"]["SE"]["periodos"])["periodos"]
    refs = periods["2026-09"]
    return [row for ref in refs for row in read_object_ref(site, ref)["linhas"]]


def test_pinned_edition_and_metadata_before_text(tmp_path):
    source, site = tmp_path / "parquet", tmp_path / "site"
    editions, _ = replay(source)
    cache = (source / ".estado.sqlite3").read_bytes()
    pointer = project_catalog(source, editions["metadados"], site)
    assert pointer["manifesto"]["sha256"] == editions["metadados"]
    assert (source / ".estado.sqlite3").read_bytes() == cache
    manifest = read_object_ref(site, pointer["manifesto"])
    assert manifest["cobertura"]["ufs"] == [] and manifest["cobertura"]["ids"] == 5
    summary = read_object_ref(site, pointer["resumo"])
    assert summary["regioes"]["SP"] == {"periodos": None, "total": 0}
    assert set(a["id"] for a in notices(site, pointer)) == {
        "13098181000182-1-000160/2026", "13118245000160-1-000028/2026", PAGE_NOTICE,
        "13112289000182-1-000010/2026", "13100680000167-1-000011/2026",
    }
    row = next(a for a in notices(site, pointer) if a["id"] == PAGE_NOTICE)
    detail = read_object_ref(site, row["detalhe"])
    assert row["encerramento"] == "2026-09-01T09:00:00"
    assert detail["pendentes"][0]["documento"] == 26 and detail["paginas"] == []


def test_page_release_and_revocation_match_the_exact_revision(tmp_path):
    source = tmp_path / "parquet"
    editions, approved = replay(source)
    for state in ("disponivel", "retida", "ilegivel", "ausente", "pendente", "retirada", "substituida"):
        site = tmp_path / state
        edition = editions["disponivel" if state == "retida" else state]
        pointer = project_catalog(source, edition, site, approval={"edicao": edition, "paginas": [] if state == "retida" else [approved]})
        row = next(a for a in notices(site, pointer) if a["id"] == PAGE_NOTICE)
        [page] = read_object_ref(site, row["detalhe"])["paginas"]
        summary = read_object_ref(site, pointer["resumo"])
        assert page["estado"] == ("retida" if state == "disponivel" else state)
        assert page["revisao_documento"] == approved["revisao_documento"]
        assert page["revisao_compra"] == approved["revisao_compra"]
        if state == "disponivel":
            [ref] = summary["permissoes"]
            batch_data = read_object_ref(site, ref)
            assert batch_data["edicao"] == edition
            [page] = batch_data["linhas"]
            assert page["localizador"] == "página 1"
            assert page["fonte"].endswith("/compras/2026/29/arquivos/26")
            text = read_json((site / "textos" / f"{page['arquivo']['sha256']}.json").read_bytes())
            assert text["aviso"] == PAGE_NOTICE and text["edicao"] == edition
            assert text["texto"] == "AVISO DE HOMOLOGAÇÃO CONCORRÊNCIA ELETRÔNICA Nº 8/2026"
        else:
            assert not summary["permissoes"] and not list((site / "textos").iterdir())
            assert "arquivo" not in page and "fonte" not in page
            assert all(approved["dados"]["texto"].encode() not in f.read_bytes() for f in (site / "dados").iterdir())


def test_rejects_mismatched_approval_and_corrupt_part(tmp_path):
    source, site = tmp_path / "parquet", tmp_path / "site"
    editions, approved = replay(source)
    edition = editions["disponivel"]
    with pytest.raises(HistoricoInvalido, match="documentos do órgão"):
        project_catalog(source, edition, site, approval={"edicao": edition, "paginas": [{**approved, "origem": "licitante"}]})
    with pytest.raises(HistoricoInvalido, match="difere da leitura"):
        project_catalog(source, edition, site, approval={"edicao": edition, "paginas": [{**approved,
            "dados": {**approved["dados"], "localizador": "página 2"}}]})
    with pytest.raises(HistoricoInvalido, match="outra edição"):
        project_catalog(source, edition, site, approval={"edicao": editions["retirada"], "paginas": [approved]})
    manifest = read_json((source / "manifestos" / f"{edition}.json").read_bytes())
    part = source / manifest["arquivos"][0]["caminho"]
    part.write_bytes(part.read_bytes() + b"\n")
    with pytest.raises(HistoricoInvalido, match="SHA-256 ou tamanho"):
        project_catalog(source, edition, site)
    assert not site.exists()


def test_incremental_reuses_metadata_checks_hash_and_drops_approval(tmp_path):
    """An unchanged edition cannot rewrite partitions or renew page approval."""
    from edital_aberto.edicoes import Edicoes
    from edital_aberto.pipeline.replay import batch
    source, site = tmp_path / "archive", tmp_path / "incremental"
    editions, approved = replay(source)
    archive = Edicoes(source)
    archive.restaurar_ponteiro(editions["substituida"], editions["disponivel"])
    before, after = editions["metadados"], editions["disponivel"]
    pointer = project_catalog(source, after, site, before=before, approval=dict(edicao=after, paginas=[approved]))
    summary = read_object_ref(site, pointer["resumo"])
    assert list((site / "textos").iterdir())
    data = site / "dados"
    previous = {f: (f.stat().st_ino, f.stat().st_mtime_ns) for f in data.iterdir()}
    order = dict(id="conferencia", observado_em=archive.verificar()["etapas"]["texto"]["observado_em"])
    new_edition = archive.publicar(batch("indices", order, [], previous=after))["edicao"]
    incremental = project_catalog(source, new_edition, site, before=before)
    assert not list((site / "textos").iterdir())
    assert read_object_ref(site, incremental["resumo"])["regioes"] == summary["regioes"]
    assert all((f.stat().st_ino, f.stat().st_mtime_ns) == original for f, original in previous.items())
    assert incremental["resumo"] == project_catalog(source, new_edition, tmp_path / "full", before=before)["resumo"]
    detail_ref = notices(site, incremental)[0]["detalhe"]
    target = data / f"{detail_ref['sha256']}.json"
    target.write_bytes(b"!" + target.read_bytes()[1:])
    with pytest.raises(HistoricoInvalido, match="hash"):
        project_catalog(source, new_edition, site, before=before)


def test_one_notice_update_preserves_other_notices_and_matches_full_projection(tmp_path):
    source, site = tmp_path / "archive", tmp_path / "site"
    editions, _ = replay(source)
    before = editions["metadados"]
    pointer = project_catalog(source, editions["disponivel"], site, before=before)
    original = {row["id"]: row["detalhe"] for row in notices(site, pointer)}
    new_edition = project_catalog(source, editions["retirada"], site, before=before)
    updated = {row["id"]: row["detalhe"] for row in notices(site, new_edition)}
    assert [k for k in original if original[k] != updated[k]] == [PAGE_NOTICE]
    assert new_edition["resumo"] == project_catalog(source, editions["retirada"], tmp_path / "full", before=before)["resumo"]


def test_large_history_round_trips_in_size_limited_parts(tmp_path):
    """The 512 KiB object limit cannot truncate the source records."""
    from edital_aberto.catalog.objects import read_object, write_object
    records = read_fixture("examples/sergipe/captures/detail_sample.json")
    pages = [read_fixture(f"examples/sergipe/captures/boquim/{name}.json") for name in
               ("items", "procurement_history", "procurement_documents")]
    history = [records, pages] * 6
    ref = write_object(tmp_path, history)
    assert ref["fragmentado"] and all(f.stat().st_size <= 512 * 1024 for f in tmp_path.iterdir())
    assert read_object(tmp_path, ref) == history


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir()
    data = example(root)
    (root / "site").rename(root / "site-released")
    run = EditionRun(root / "acervo")
    run.edicao = data["ate"]
    run.cursores["detalhes"] = run.a.verificar()["etapas"]["detalhes"]["cursor"]
    withdrawal = run.gravar("sem-arquivo", "detalhes", NO_DOCUMENTS)
    project_catalog(run.a.raiz, withdrawal["edicao"], root / "site-withdrawn", before=data["de"])
