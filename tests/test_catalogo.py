"""PNR-19 browser-catalog: mesmos avisos e evidências da edição Parquet fixada."""
import sys
from pathlib import Path

import pytest

from test_edicoes import Rodada, ler, observar
from coletor.catalogo import projetar
from coletor.historico import HistoricoInvalido, hash_json, ler_json

ID_PAGINA = "13118245000160-1-000029/2026"


def replay(raiz):
    fonte = ler("samples/recorte/SE-obras-engenharia/detalhes_amostra.json")
    registro = next(a for a in fonte if a["numeroControlePNCP"] == ID_PAGINA)
    compra = registro["contratacao"]
    documento = next(d for d in registro["arquivos"] if d["sequencialDocumento"] == 26)
    pagina = ler("tests/fixtures/pagina_adjudicacao.json")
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
    resultados["retirada"] = r.gravar("sem-arquivo", "detalhes", dict(acao="conjunto", tipo="documento",
        aviso=ID_PAGINA, dono="compra", dados=[], total=0, fonte="/arquivos"))["edicao"]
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
    p = projetar(origem, edicoes["metadados"], site)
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
        p = projetar(origem, edicao, site, aprovacao={"edicao": edicao, "paginas": [] if estado == "retida" else [aprovado]})
        l = next(a for a in avisos(site, p) if a["id"] == ID_PAGINA)
        [pagina] = ler_arquivo(site, l["detalhe"])["paginas"]
        assert pagina["estado"] == estado
        assert pagina["revisao_documento"] == aprovado["revisao_documento"]
        assert pagina["revisao_compra"] == aprovado["revisao_compra"]
        if estado == "disponivel":
            assert pagina["localizador"] == "página 1"
            assert pagina["fonte"].endswith("/compras/2026/29/arquivos/26")
            assert ler_arquivo(site, pagina["arquivo"])["texto"] == "AVISO DE HOMOLOGAÇÃO CONCORRÊNCIA ELETRÔNICA Nº 8/2026"
        else:
            assert "arquivo" not in pagina and "fonte" not in pagina
            assert all(aprovado["dados"]["texto"].encode() not in f.read_bytes() for f in (site / "dados").iterdir())


def test_rejeita_aprovacao_incompativel_e_parte_corrompida(tmp_path):
    origem, site = tmp_path / "parquet", tmp_path / "site"
    edicoes, aprovado = replay(origem)
    edicao = edicoes["disponivel"]
    with pytest.raises(HistoricoInvalido, match="documentos do órgão"):
        projetar(origem, edicao, site, aprovacao={"edicao": edicao, "paginas": [{**aprovado, "origem": "licitante"}]})
    with pytest.raises(HistoricoInvalido, match="difere da leitura"):
        projetar(origem, edicao, site, aprovacao={"edicao": edicao, "paginas": [{**aprovado,
            "dados": {**aprovado["dados"], "localizador": "página 2"}}]})
    with pytest.raises(HistoricoInvalido, match="outra edição"):
        projetar(origem, edicao, site, aprovacao={"edicao": edicoes["retirada"], "paginas": [aprovado]})
    manifesto = ler_json((origem / "manifestos" / f"{edicao}.json").read_bytes())
    parte = origem / manifesto["arquivos"][0]["caminho"]
    parte.write_bytes(parte.read_bytes() + b"\n")
    with pytest.raises(HistoricoInvalido, match="SHA-256 ou tamanho"):
        projetar(origem, edicao, site)
    assert not site.exists()


if __name__ == "__main__":
    raiz = Path(sys.argv[1])
    raiz.mkdir()
    edicoes, aprovado = replay(raiz / "parquet")
    for estado in ("disponivel", "retirada"):
        edicao = edicoes[estado]
        projetar(raiz / "parquet", edicao, raiz / f"site-{estado}", aprovacao={"edicao": edicao, "paginas": [aprovado]})
