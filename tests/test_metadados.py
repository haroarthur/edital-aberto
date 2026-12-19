"""Modelo de dados, regra 5: formatos legíveis por máquina a partir da edição fixada."""
import hashlib
import re

import pyarrow.parquet as pq
import pytest
from jsonschema import Draft202012Validator

from edital_aberto.cli import example, project_catalog
from edital_aberto.pipeline.replay import sergipe as capturas
from edital_aberto.dossie import comparar, dossie
from edital_aberto.edicoes import Edicoes
from edital_aberto.historico import ler_json
from test_edicoes import RAIZ, Rodada


@pytest.fixture
def sergipe(tmp_path):
    ids = example(tmp_path)
    return Edicoes(tmp_path / "acervo"), ids["de"], ids["ate"]


def test_pacote_descreve_todas_as_partes_ate_o_hash_escolhido(sergipe, tmp_path):
    acervo, de, _ = sergipe
    destino = tmp_path / "pacote"
    acervo.exportar(destino, edicao=de)
    pacote = ler_json((destino / "datapackage.json").read_bytes())
    assert pacote["$schema"] == "https://datapackage.org/profiles/2.0/datapackage.json"
    assert pacote["id"] == de
    partes = {}
    atual = de
    while atual:
        manifesto = ler_json((acervo.raiz / "manifestos" / f"{atual}.json").read_bytes())
        for p in manifesto["arquivos"]:
            partes[p["caminho"]] = (atual, manifesto["geracao"], p["tabela"])
        atual = manifesto["anterior"]
    chaves = {"mudancas": ["geracao", "ordem"], "conteudos": ["sha256"], "estado": ["tabela", "chave"]}
    assert len({r["name"] for r in pacote["resources"]}) == len(partes)
    for r in pacote["resources"]:
        assert partes.pop(r["path"]) == (r["edicao"], r["geracao"], r["tabela"])
        arquivo = destino / r["path"]
        assert r["format"] == "parquet" and r["bytes"] == arquivo.stat().st_size
        assert r["hash"] == "sha256:" + hashlib.sha256(arquivo.read_bytes()).hexdigest()
        esquema = r["schema"]
        assert esquema["$schema"] == "https://datapackage.org/profiles/2.0/tableschema.json"
        assert esquema["primaryKey"] == chaves[r["tabela"]]
        tipos = {"INT64": "integer", "BYTE_ARRAY": "string"}
        colunas = pq.ParquetFile(arquivo).schema
        assert [(c["name"], c["type"]) for c in esquema["fields"]] == [
            (c.name, tipos[c.physical_type]) for c in colunas]
    assert not partes


def test_dataset_liga_edicoes_e_separa_termos_da_licenca_do_codigo(sergipe, tmp_path):
    acervo, de, ate = sergipe
    destino = tmp_path / "pacote"
    acervo.exportar(destino)
    dados = ler_json((destino / "dataset.jsonld").read_bytes())
    primeira, segunda = dados.pop("@included")
    assert "dcat:previousVersion" not in primeira
    assert primeira["dcat:version"] == acervo.verificar(de)["anterior"]
    assert segunda["dcat:previousVersion"]["@id"] == primeira["@id"]
    assert segunda["dcat:version"] == de and dados["dcat:previousVersion"]["@id"] == segunda["@id"]
    assert dados["dcat:version"] == ate and dados["dcat:inSeries"]["@type"] == "dcat:DatasetSeries"
    assert set(dados["@type"]) == {"Dataset", "dcat:Dataset"}
    assert dados["dct:source"]["@id"] == "https://pncp.gov.br/"
    assert (destino / dados["dct:rights"]["@id"]).read_bytes() == (RAIZ / "DATA.md").read_bytes()
    assert "license" not in dados and "dct:license" not in dados
    assert dados["dct:relation"]["@type"] == "SoftwareSourceCode"
    assert dados["dct:relation"]["license"]["@id"] == "https://spdx.org/licenses/MIT.html"
    assert dados["temporalCoverage"] == "2026-09-16/2026-11-03"
    assert [uf["name"] for uf in dados["spatialCoverage"]] == ["BR-SE"]
    html = (tmp_path / "site/index.html").read_text()
    [embutido] = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert ler_json(embutido) == dados
    project_catalog(acervo.raiz, primeira["dcat:version"], tmp_path / "inicial")
    inicio = ler_json((tmp_path / "inicial/dataset.jsonld").read_bytes())
    assert inicio["@id"] == primeira["@id"] and "dcat:previousVersion" not in inicio


def test_cobertura_nao_atribui_uf_ao_aviso_sem_detalhe_nem_antecipa_a_proxima_edicao(tmp_path):
    _, inicio, _, _ = capturas(RAIZ / "examples/sergipe")
    referencias = [op for op in inicio if op["acao"] == "referencia"]
    pedrinhas = next(op for op in referencias if "unidadeOrgao" not in op["dados"])
    boquim = next(op for op in referencias if op["dados"].get("unidadeOrgao", {}).get("municipioNome") == "Boquim")
    r = Rodada(tmp_path / "acervo")
    antes = r.gravar("pedrinhas", "detalhes", pedrinhas)["edicao"]
    depois = r.gravar("boquim", "detalhes", boquim)["edicao"]
    site = tmp_path / "site"
    project_catalog(r.a.raiz, antes, site)
    dados = ler_json((site / "dataset.jsonld").read_bytes())
    assert "spatialCoverage" not in dados and "dct:spatial" not in dados
    assert dados["temporalCoverage"] == "2026-11-03/2026-11-03"
    project_catalog(r.a.raiz, depois, site)
    dados = ler_json((site / "dataset.jsonld").read_bytes())
    assert dados["dct:spatial"][0]["dct:identifier"] == "BR-SE"
    assert dados["dct:temporal"]["dcat:startDate"]["@value"] == "2026-09-21"
    assert dados["dct:temporal"]["dcat:endDate"]["@value"] == "2026-11-03"


def test_esquemas_validam_dossies_comparacoes_e_objetos_do_catalogo(sergipe, tmp_path):
    acervo, de, ate = sergipe
    site = tmp_path / "site"
    contrato = ler_json((site / "dossie-1.schema.json").read_bytes())
    estatico = ler_json((site / "catalogo-2.schema.json").read_bytes())
    for esquema in (contrato, estatico):
        Draft202012Validator.check_schema(esquema)
    catalogo = Draft202012Validator(estatico)
    ponteiro = ler_json((site / "atual-catalogo.json").read_bytes())
    catalogo.validate(ponteiro)
    assert not catalogo.is_valid({**ponteiro, "schema": 1})
    for pasta in ("dados", "textos"):
        for arquivo in (site / pasta).glob("*.json"):
            catalogo.validate(ler_json(arquivo.read_bytes()))
    validador = Draft202012Validator(contrato)
    with acervo.leitura_verificada(ate) as leitura:
        for aviso, _ in acervo.inspecionar("catalogo"):
            documento = dossie(aviso, leitura)
            validador.validate(documento)
            validador.validate(comparar(aviso, de, leitura))
            del documento["dossie"]["registros"][0]["revisao"]
            assert not validador.is_valid(documento)
