"""Contrato do catálogo: mesmas evidências da edição Parquet fixada."""
import sys
from pathlib import Path

import pytest

from test_edicoes import Rodada, ler, observar
from edital_aberto.cli import example, project_catalog
from edital_aberto.historico import HistoricoInvalido, hash_json, ler_json

ID_PAGINA = "13118245000160-1-000029/2026"
SEM_ARQUIVOS = dict(acao="conjunto", tipo="documento", aviso=ID_PAGINA, dono="compra",
                    dados=[], total=0, fonte="/arquivos")


def replay(raiz):
    fonte = ler("samples/recorte/SE-obras-engenharia/detalhes_amostra.json")
    registro = next(a for a in fonte if a["numeroControlePNCP"] == ID_PAGINA)
    compra = registro["contratacao"]
    documento = next(d for d in registro["arquivos"] if d["sequencialDocumento"] == 26)
    pagina = ler("examples/sergipe/award_page.json")
    r = Rodada(raiz)
    r.descobrir(*(a["contratacao"] for a in fonte))
    metadados = r.gravar("metadados", "detalhes", observar("compra", compra),
                         observar("documento", documento, aviso=ID_PAGINA))["edicao"]
    revisoes = {m["tipo"]: m["id"] for m in r.linhas("mudancas")}
    citacao = dict(aviso=ID_PAGINA, revisao_documento=revisoes["documento"], revisao_compra=revisoes["compra"])
    texto = dict(acao="pagina", **citacao, dados=pagina)
    disponivel = r.gravar("texto", "texto", texto)["edicao"]
    resultados = {"metadados": metadados, "disponivel": disponivel}
    for estado in ("ilegivel", "ausente", "pendente"):
        falha = dict(estado=estado, parte=pagina["parte"], localizador=pagina["localizador"])
        resultados[estado] = r.gravar(estado, "texto", {**texto, "dados": falha})["edicao"]
    r.gravar("restaurado", "texto", texto)
    resultados["retirada"] = r.gravar("sem-arquivo", "detalhes", SEM_ARQUIVOS)["edicao"]
    resultados["substituida"] = r.gravar("reativada", "detalhes", observar("documento", documento, aviso=ID_PAGINA))["edicao"]
    return resultados, dict(**citacao, leitura=hash_json(pagina), origem="orgao", dados=pagina)


def ler_arquivo(site, ref):
    return ler_json((site / "dados" / f"{ref['sha256']}.json").read_bytes())


def avisos(site, ponteiro):
    resumo = ler_arquivo(site, ponteiro["resumo"])
    periodos = ler_arquivo(site, resumo["regioes"]["SE"]["periodos"])["periodos"]
    refs = periodos["2026-09"]
    return [l for ref in refs for l in ler_arquivo(site, ref)["linhas"]]


def test_mesma_edicao_e_metadados_antes_de_texto(tmp_path):
    origem, site = tmp_path / "parquet", tmp_path / "site"
    edicoes, _ = replay(origem)
    cache = (origem / ".estado.sqlite3").read_bytes()
    p = project_catalog(origem, edicoes["metadados"], site)
    assert p["manifesto"]["sha256"] == edicoes["metadados"]
    assert (origem / ".estado.sqlite3").read_bytes() == cache
    manifesto = ler_arquivo(site, p["manifesto"])
    assert manifesto["cobertura"]["ufs"] == [] and manifesto["cobertura"]["ids"] == 5
    resumo = ler_arquivo(site, p["resumo"])
    assert resumo["regioes"]["SP"] == {"periodos": None, "total": 0}
    assert set(a["id"] for a in avisos(site, p)) == {
        "13098181000182-1-000160/2026", "13118245000160-1-000028/2026", ID_PAGINA,
        "13112289000182-1-000010/2026", "13100680000167-1-000011/2026",
    }
    l = next(a for a in avisos(site, p) if a["id"] == ID_PAGINA)
    d = ler_arquivo(site, l["detalhe"])
    assert l["encerramento"] == "2026-09-01T09:00:00"
    assert d["pendentes"][0]["documento"] == 26 and d["paginas"] == []


def test_aprovacao_de_texto_e_revogacao_na_revisao_exata(tmp_path):
    origem = tmp_path / "parquet"
    edicoes, aprovado = replay(origem)
    for estado in ("disponivel", "retida", "ilegivel", "ausente", "pendente", "retirada", "substituida"):
        site = tmp_path / estado
        edicao = edicoes["disponivel" if estado == "retida" else estado]
        p = project_catalog(origem, edicao, site, approval={"edicao": edicao, "paginas": [] if estado == "retida" else [aprovado]})
        l = next(a for a in avisos(site, p) if a["id"] == ID_PAGINA)
        [pagina] = ler_arquivo(site, l["detalhe"])["paginas"]
        resumo = ler_arquivo(site, p["resumo"])
        assert pagina["estado"] == ("retida" if estado == "disponivel" else estado)
        assert pagina["revisao_documento"] == aprovado["revisao_documento"]
        assert pagina["revisao_compra"] == aprovado["revisao_compra"]
        if estado == "disponivel":
            [ref] = resumo["permissoes"]
            lote = ler_arquivo(site, ref)
            assert lote["edicao"] == edicao
            [pagina] = lote["linhas"]
            assert pagina["localizador"] == "página 1"
            assert pagina["fonte"].endswith("/compras/2026/29/arquivos/26")
            texto = ler_json((site / "textos" / f"{pagina['arquivo']['sha256']}.json").read_bytes())
            assert texto["aviso"] == ID_PAGINA and texto["edicao"] == edicao
            assert texto["texto"] == "AVISO DE HOMOLOGAÇÃO CONCORRÊNCIA ELETRÔNICA Nº 8/2026"
        else:
            assert not resumo["permissoes"] and not list((site / "textos").iterdir())
            assert "arquivo" not in pagina and "fonte" not in pagina
            assert all(aprovado["dados"]["texto"].encode() not in f.read_bytes() for f in (site / "dados").iterdir())


def test_rejeita_aprovacao_incompativel_e_parte_corrompida(tmp_path):
    origem, site = tmp_path / "parquet", tmp_path / "site"
    edicoes, aprovado = replay(origem)
    edicao = edicoes["disponivel"]
    with pytest.raises(HistoricoInvalido, match="documentos do órgão"):
        project_catalog(origem, edicao, site, approval={"edicao": edicao, "paginas": [{**aprovado, "origem": "licitante"}]})
    with pytest.raises(HistoricoInvalido, match="difere da leitura"):
        project_catalog(origem, edicao, site, approval={"edicao": edicao, "paginas": [{**aprovado,
            "dados": {**aprovado["dados"], "localizador": "página 2"}}]})
    with pytest.raises(HistoricoInvalido, match="outra edição"):
        project_catalog(origem, edicao, site, approval={"edicao": edicoes["retirada"], "paginas": [aprovado]})
    manifesto = ler_json((origem / "manifestos" / f"{edicao}.json").read_bytes())
    parte = origem / manifesto["arquivos"][0]["caminho"]
    parte.write_bytes(parte.read_bytes() + b"\n")
    with pytest.raises(HistoricoInvalido, match="SHA-256 ou tamanho"):
        project_catalog(origem, edicao, site)
    assert not site.exists()


def test_incremental_reusa_metadados_confere_hash_e_nao_herda_permissao(tmp_path):
    """Uma nova edição sem mudanças não pode reescrever as partições ou renovar o texto."""
    from edital_aberto.edicoes import Edicoes
    from edital_aberto.pipeline.replay import batch
    origem, site = tmp_path / "acervo", tmp_path / "incremental"
    edicoes, aprovado = replay(origem)
    acervo = Edicoes(origem)
    acervo.restaurar_ponteiro(edicoes["substituida"], edicoes["disponivel"])
    de, ate = edicoes["metadados"], edicoes["disponivel"]
    p = project_catalog(origem, ate, site, before=de, approval=dict(edicao=ate, paginas=[aprovado]))
    resumo = ler_arquivo(site, p["resumo"])
    assert list((site / "textos").iterdir())
    dados = site / "dados"
    anteriores = {f: (f.stat().st_ino, f.stat().st_mtime_ns) for f in dados.iterdir()}
    ordem = dict(id="conferencia", observado_em=acervo.verificar()["etapas"]["texto"]["observado_em"])
    nova = acervo.publicar(batch("indices", ordem, [], previous=ate))["edicao"]
    incremental = project_catalog(origem, nova, site, before=de)
    assert not list((site / "textos").iterdir())
    assert ler_arquivo(site, incremental["resumo"])["regioes"] == resumo["regioes"]
    assert all((f.stat().st_ino, f.stat().st_mtime_ns) == antes for f, antes in anteriores.items())
    assert incremental["resumo"] == project_catalog(origem, nova, tmp_path / "integral", before=de)["resumo"]
    detalhe = avisos(site, incremental)[0]["detalhe"]
    alvo = dados / f"{detalhe['sha256']}.json"
    alvo.write_bytes(b"!" + alvo.read_bytes()[1:])
    with pytest.raises(HistoricoInvalido, match="hash"):
        project_catalog(origem, nova, site, before=de)


def test_atualizacao_de_um_aviso_preserva_os_outros_e_equivale_ao_integral(tmp_path):
    origem, site = tmp_path / "acervo", tmp_path / "site"
    edicoes, _ = replay(origem)
    de = edicoes["metadados"]
    p = project_catalog(origem, edicoes["disponivel"], site, before=de)
    antes = {l["id"]: l["detalhe"] for l in avisos(site, p)}
    nova = project_catalog(origem, edicoes["retirada"], site, before=de)
    depois = {l["id"]: l["detalhe"] for l in avisos(site, nova)}
    assert [k for k in antes if antes[k] != depois[k]] == [ID_PAGINA]
    assert nova["resumo"] == project_catalog(origem, edicoes["retirada"], tmp_path / "integral", before=de)["resumo"]


def test_historico_extenso_reconstroi_todas_as_leituras_em_partes_limitadas(tmp_path):
    """O limite de 512 KiB não pode truncar os registros de origem."""
    from edital_aberto.catalog.objects import read_object, write_object
    registros = ler("samples/recorte/SE-obras-engenharia/detalhes_amostra.json")
    paginas = [ler(f"samples/entidades/11270608000152-2026-7/{nome}.json") for nome in
               ("itens", "contratacao_historico", "contratacao_arquivos")]
    historico = [registros, paginas] * 6
    ref = write_object(tmp_path, historico)
    assert ref["fragmentado"] and all(f.stat().st_size <= 512 * 1024 for f in tmp_path.iterdir())
    assert read_object(tmp_path, ref) == historico


if __name__ == "__main__":
    raiz = Path(sys.argv[1])
    raiz.mkdir()
    dados = example(raiz)
    (raiz / "site").rename(raiz / "site-disponivel")
    r = Rodada(raiz / "acervo")
    r.edicao = dados["ate"]
    r.cursores["detalhes"] = r.a.verificar()["etapas"]["detalhes"]["cursor"]
    retirada = r.gravar("sem-arquivo", "detalhes", SEM_ARQUIVOS)
    project_catalog(r.a.raiz, retirada["edicao"], raiz / "site-retirada", before=dados["de"])
