"""Replay saved Sergipe observations without treating fragments as HTTP bodies."""
from ..model.database import connect, initialize
from ..model.load import materialize
from ..pncp import endpoints as e
from ..pncp.client import request_url
from ..pncp.identifiers import hash_json, read_json, require
from ..raw.store import Capture, add_batch, add_capture, finish_batch
from .run import control_route

PAGE_DIGEST = "302cb2ca9c7905afcd2b084373174bbd9f4ad4dc759ccb19a5abbde7563a5f60"
COVERAGE_GAP = "Amostra de Sergipe em replay. Sem varredura completa de propostas ou detalhes."


def replay(database, folder):
    captures = folder / "captures"
    order = read_json((folder / "order.json").read_bytes())
    with connect(database) as db:
        initialize(db)
        initial, before, after = [add_batch(db, **dict(label=order[k]["id"], observed_at=order[k]["observado_em"],
                                                      note=COVERAGE_GAP))
                                  for k in ("referencias", "primeira", "segunda")]
        times = {i: time for i, time in zip((initial, before, after),
                                           (order[k]["observado_em"] for k in ("referencias", "primeira", "segunda")))}

        def raw(batch, folder, name, endpoint=None, control=None, owner=()):
            body = (folder / f"{name}.json").read_bytes()
            data = read_json(body)
            url, parameters, status = data["_url"], data["_params"], data["_status"]
            add_capture(db, batch, Capture(endpoint.name, times[batch], "saved", body, status, control,
                        request_url(url, parameters), parameters or {}, hints={"observations": [dict(path="/data", owner=owner)]}))
            return data["data"]

        def fragment(batch, location, source, observations):
            add_capture(db, batch, Capture(None, times[batch], "saved", location.read_bytes(),
                                           hints={"source": source, "observations": observations}))

        boquim_path = captures / "boquim"
        boquim = read_json((boquim_path / "procurement.json").read_bytes())["data"]["numeroControlePNCP"]
        raw(initial, boquim_path, "procurement", e.PROCUREMENT, boquim)
        for name, endpoint in (("items", e.ITEMS), ("procurement_history", e.PROCUREMENT_HISTORY),
                               ("procurement_documents", e.PROCUREMENT_DOCUMENTS)):
            raw(initial, boquim_path, name, endpoint, boquim)
        for number in order["resultados"]:
            raw(initial, boquim_path, f"item_{number}_results", e.ITEM_RESULTS, boquim, ("item", number))
        for batch, entity, names, endpoint, documents in (
            (initial, "price_record", (f"price_record_{i}" for i in order["atas"]), e.PRICE_RECORD, e.PRICE_RECORD_DOCUMENTS),
            (after, "contract", (f"contract_2026_{i}" for i in order["contratos"]), e.CONTRACT, e.CONTRACT_DOCUMENTS),
        ):
            for name in names:
                row = raw(batch, boquim_path, name, endpoint, boquim)
                raw(batch, boquim_path, name + "_documents", documents, boquim, (entity, row["numeroControlePNCP"]))

        works = captures / "detail_sample.json"
        references, history = [], []
        for index, work in enumerate(read_json(works.read_bytes())):
            notice, prefix = work["numeroControlePNCP"], f"/{index}"
            route = control_route("compra", notice)
            references.append(dict(endpoint=e.PUBLICATIONS.name, path=prefix + "/contratacao", control=notice, status=200,
                                   shape="object", url=e.PUBLICATIONS.url(), representation="reference"))
            if notice == order["aviso_pagina"]:
                references.append(dict(endpoint=e.PROCUREMENT_DOCUMENTS.name, path=prefix + "/arquivos", control=notice,
                                       status=work["status"]["arquivos"], url=e.PROCUREMENT_DOCUMENTS.url(**route)))
            history.append(dict(endpoint=e.PROCUREMENT_HISTORY.name, path=prefix + "/historico", control=notice,
                                status=work["status"]["historico"], url=e.PROCUREMENT_HISTORY.url(**route)))
        fragment(initial, works, "sergipe_procurements", references)
        fragment(after, works, "sergipe_procurements", history)

        bundle = captures / "contract_with_amendments.json"
        pedrinhas = read_json(bundle.read_bytes())
        notice = pedrinhas["contratacao_numeroControlePNCP"]
        contract = pedrinhas["contrato"]["numeroControlePNCP"]
        fragment(initial, bundle, "sergipe_contract", [
            dict(endpoint=None, table="procurement", path="", control=notice, representation="reference",
                 select_fields=("contratacao_numeroControlePNCP", "contratacao_dataPublicacaoPncp")),
            dict(endpoint=e.PROCUREMENT_CONTRACTS.name, path="/contrato", control=notice, status=200, shape="object",
                 url=e.PROCUREMENT_CONTRACTS.url(**control_route("compra", notice))),
        ])
        fragment(after, bundle, "sergipe_contract", [
            dict(endpoint=e.CONTRACT_AMENDMENTS.name, path="/termos", control=notice, status=200,
                 owner=("contract", contract), url=e.CONTRACT_AMENDMENTS.url(**control_route("contrato", contract))),
        ])
        citation = folder / "award_page.json"
        page = read_json(citation.read_bytes())
        require(hash_json(page) == PAGE_DIGEST, "trecho diferente da página de referência")
        fragment(before, citation, "sergipe_page", [dict(endpoint=None, table="page_excerpt", path="",
                  control=order["aviso_pagina"], owner=("document", order["documento"]), representation="excerpt",
                  url=page["fonte_original"])])
        for batch in (initial, before, after):
            finish_batch(db, batch)
        materialize(db)
        return before, after
