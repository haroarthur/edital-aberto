"""Descritores derivados da edição conferida, sem endereços de hospedagem."""
from datetime import date
from importlib.metadata import distribution

import pyarrow as pa

from ..historico import UFS, exigir, json_canonico
from .esquemas import CATALOGO, DOSSIE

PERFIS = "https://datapackage.org/profiles/2.0"
CHAVES = {"mudancas": ["geracao", "ordem"], "conteudos": ["sha256"], "estado": ["tabela", "chave"]}
TIPOS = {pa.int64(): "integer", pa.string(): "string", pa.large_string(): "string"}
TITULO = "Edital Aberto: histórico de contratações públicas do PNCP"
FONTE = "Portal Nacional de Contratações Públicas (PNCP)"
SERIE = "urn:uuid:12b2114d-9cb0-4348-ad09-c1467d0300d9"


def pacote(leitura, cadeia, esquemas):
    recursos = []
    for identificador, manifesto in cadeia:
        for parte in manifesto["arquivos"]:
            tabela = parte["tabela"]
            campos = [{"name": c.name, "type": TIPOS[c.type]} for c in esquemas[tabela]]
            recursos.append({
                "name": f"{tabela}-{manifesto['geracao']}", "format": "parquet",
                "mediatype": "application/vnd.apache.parquet", "path": parte["caminho"],
                "bytes": parte["bytes"], "hash": "sha256:" + parte["sha256"],
                "tabela": tabela, "edicao": identificador, "geracao": manifesto["geracao"],
                "versaoParquet": manifesto["schema"],
                "schema": {"$schema": f"{PERFIS}/tableschema.json", "fields": campos,
                           "primaryKey": CHAVES[tabela], "missingValues": []},
            })
    return {"$schema": f"{PERFIS}/datapackage.json", "name": "edital-aberto", "title": TITULO,
            "id": leitura.edicao, "version": "1.0.0", "resources": recursos,
            "sources": [{"title": FONTE, "path": leitura.manifesto["dados"]["origem"]}]}


def versao(edicao, anterior):
    dados = {"@id": f"urn:sha256:{edicao}", "@type": ["Dataset", "dcat:Dataset"],
             "dcat:version": edicao, "dcat:inSeries": {"@id": SERIE}}
    if anterior:
        dados["dcat:previousVersion"] = {"@id": f"urn:sha256:{anterior}"}
    return dados


def acervo(edicao, manifesto, avisos):
    ufs = set()
    inicio = fim = None
    for uf, publicacao in avisos:
        if uf in UFS:
            ufs.add(uf)
        try:
            dia = date.fromisoformat((publicacao or "")[:10]).isoformat()
        except ValueError:
            continue
        inicio, fim = min(inicio or dia, dia), max(fim or dia, dia)

    fonte = {"@id": manifesto["dados"]["origem"], "name": FONTE}
    termos = {"@id": "DADOS.md", "@type": "dct:RightsStatement",
              "description": "Indique o PNCP como fonte, mantenha os identificadores e links de origem e consulte "
                             "as condições na fonte. A licença do código não cobre os dados nem os documentos."}
    descricao = ("Avisos e revisões observados no PNCP. A cobertura indica as UFs conhecidas e o intervalo "
                 "das datas de publicação das compras, sem garantia de coleta completa.")
    dados = {
        "@context": {"@vocab": "https://schema.org/", "dcat": "http://www.w3.org/ns/dcat#",
                     "dct": "http://purl.org/dc/terms/", "xsd": "http://www.w3.org/2001/XMLSchema#"},
        **versao(edicao, manifesto["anterior"]), "identifier": edicao, "version": edicao,
        "name": TITULO, "dct:title": TITULO, "description": descricao, "dct:description": descricao,
        "dcat:inSeries": {"@id": SERIE, "@type": "dcat:DatasetSeries", "dct:title": TITULO},
        "isBasedOn": fonte, "dct:source": fonte, "usageInfo": {"@id": "DADOS.md"}, "dct:rights": termos,
        "dct:relation": {"@type": "SoftwareSourceCode", "name": "Edital Aberto",
                         "license": {"@id": "https://spdx.org/licenses/MIT.html"}},
        "dct:conformsTo": [{"@id": "https://www.w3.org/TR/vocab-dcat-3/"},
                           {"@id": "urn:edital-aberto:metadados:1"}],
    }
    if ufs:
        locais = [{"@type": ["AdministrativeArea", "dct:Location"], "name": f"BR-{uf}",
                   "dct:identifier": f"BR-{uf}"} for uf in sorted(ufs)]
        dados.update({"spatialCoverage": locais, "dct:spatial": locais})
    if inicio:
        dados["temporalCoverage"] = f"{inicio}/{fim}"
        dados["dct:temporal"] = {"@type": "dct:PeriodOfTime",
                                "dcat:startDate": {"@type": "xsd:date", "@value": inicio},
                                "dcat:endDate": {"@type": "xsd:date", "@value": fim}}
    return dados


def descritores(dataset):
    # O descritor 1 publica DADOS.md mesmo com o novo nome na distribuição.
    termos = distribution("edital-aberto").read_text("licenses/DATA.md")
    exigir(termos, "termos dos dados ausentes na instalação")
    return {"dataset.jsonld": json_canonico(dataset).encode(), "DADOS.md": termos.encode(),
            "dossie-1.schema.json": json_canonico(DOSSIE).encode(),
            "catalogo-2.schema.json": json_canonico(CATALOGO).encode()}
