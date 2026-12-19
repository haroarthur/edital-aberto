"""Replay the Sergipe captures. Observation times order the replay, not the original capture."""
from importlib.resources import files

from ..historico import Lote
from ..pncp.endpoints import (CONTRACT_AMENDMENTS, PROCUREMENT_CONTRACTS, PROCUREMENT_DOCUMENTS,
                              PROCUREMENT_HISTORY, PUBLICATIONS)
from ..pncp.identifiers import control_parts, hash_json, read_json, require
from ..raw.responses import Response

PAGE_DIGEST = "302cb2ca9c7905afcd2b084373174bbd9f4ad4dc759ccb19a5abbde7563a5f60"
COVERAGE_GAP = "Amostra de Sergipe em replay. Sem varredura completa de propostas ou detalhes."


def detail_observations(response, kind, notice, owner="compra"):
    require(response.status == 200, f"detalhe não confirmado: HTTP {response.status}")
    records = response.data if isinstance(response.data, list) else [response.data]
    require(all(isinstance(record, dict) for record in records), "registro de detalhe inválido")
    return [dict(acao="observar", tipo=kind, aviso=notice, dono=owner, fonte=response.source, dados=record)
            for record in records]


def batch(stage, observation, operations, *, previous=None, previous_cursor=None, gaps=()) -> Lote:
    return Lote(id=observation["id"], observado_em=observation["observado_em"], etapa=stage, anterior=previous,
                cursor_anterior=previous_cursor, cursor=observation["id"], operacoes=operations, lacunas=list(gaps))


def sergipe(folder):
    captures = files("edital_aberto.raw.captures")
    order = read_json((folder / "order.json").read_bytes())
    page = read_json((folder / "award_page.json").read_bytes())
    require(hash_json(page) == PAGE_DIGEST, "trecho diferente da página de referência")
    initial, later = [], []

    def capture(name):
        path = captures / f"entidades/11270608000152-2026-7/{name}.json"
        return Response.from_capture(read_json(path.read_bytes()))

    def admit(procurement, source):
        initial.append(dict(acao="referencia", dados=procurement, fonte=source))
        return procurement["numeroControlePNCP"]

    procurement = capture("contratacao")
    notice = admit(procurement.data, procurement.source)
    initial.extend(detail_observations(procurement, "compra", notice))
    for kind, name in (("item", "itens"), ("evento", "contratacao_historico"), ("documento", "contratacao_arquivos")):
        initial.extend(detail_observations(capture(name), kind, notice))
    for item in order["resultados"]:
        initial.extend(detail_observations(capture(f"item_{item}_resultados"), "resultado", notice, f"item:{item}"))
    for kind, names, operations in (
        ("ata", [f"ata_{i}" for i in order["atas"]], initial),
        ("contrato", [f"contrato_2026_{i}" for i in order["contratos"]], later),
    ):
        for name in names:
            response = capture(name)
            operations.extend(detail_observations(response, kind, notice))
            owner = f"{kind}:{response.data['numeroControlePNCP']}"
            operations.extend(detail_observations(capture(f"{name}_arquivos"), "documento", notice, owner))

    works = read_json((captures / "recorte/SE-obras-engenharia/detalhes_amostra.json").read_bytes())
    publications = PUBLICATIONS.url()
    for work in works:
        procurement = work["contratacao"]
        notice = admit(procurement, publications)
        require(notice == work["numeroControlePNCP"], "obra de outro aviso")
        # The capture preserves the publication listing row, not a procurement detail response.
        identity = dict(cnpj=procurement["orgaoEntidade"]["cnpj"],
                        year=procurement["anoCompra"], sequence=procurement["sequencialCompra"])
        if notice == order["aviso_pagina"]:
            initial.extend(detail_observations(Response(publications, 200, procurement), "compra", notice))
            document = next(d for d in work["arquivos"] if d["sequencialDocumento"] == order["documento"])
            response = Response(PROCUREMENT_DOCUMENTS.url(**identity), work["status"]["arquivos"], document)
            initial.extend(detail_observations(response, "documento", notice))
        response = Response(PROCUREMENT_HISTORY.url(**identity), work["status"]["historico"], work["historico"])
        later.extend(detail_observations(response, "evento", notice))

    pedrinhas = read_json((captures / "eventos/contrato_com_termos.json").read_bytes())
    contract = pedrinhas["contrato"]
    notice = admit(dict(numeroControlePNCP=pedrinhas["contratacao_numeroControlePNCP"],
                        dataPublicacaoPncp=pedrinhas["contratacao_dataPublicacaoPncp"]), publications)
    cnpj = contract["orgaoEntidade"]["cnpj"]
    _, sequence, year = control_parts("compra", notice)
    source = PROCUREMENT_CONTRACTS.url(cnpj=cnpj, year=year, sequence=int(sequence))
    initial.extend(detail_observations(Response(source, 200, contract), "contrato", notice))
    source = CONTRACT_AMENDMENTS.url(cnpj=cnpj, year=contract["anoContrato"], sequence=contract["sequencialContrato"])
    later.extend(detail_observations(Response(source, 200, pedrinhas["termos"]),
                                     "termo", notice, "contrato:" + contract["numeroControlePNCP"]))
    return order, initial, later, page
