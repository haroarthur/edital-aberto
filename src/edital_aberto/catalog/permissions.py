"""Page access is scoped to an edition, not to a reusable notice object."""
from itertools import groupby

from ..dossie import dossie
from ..pncp.identifiers import SHA, require, hash_json
from .objects import write_json, write_slices, read_json_object


def release_pages(edition, approval, data, text_files):
    if approval is None:
        return [], set()
    require(approval["edicao"] == edition.edicao, "aprovação de páginas aponta para outra edição")
    active = set()

    def pages():
        for notice, group in groupby(sorted(approval["paginas"], key=lambda p: p["aviso"]), lambda p: p["aviso"]):
            readings = {(p["revisao_documento"], p["revisao_compra"], p["leitura"]): p
                        for p in dossie(notice, edition)["dossie"]["paginas"]}
            for p in group:
                require(p.get("origem") == "orgao", "apenas registros liberados de documentos do órgão")
                key = (p["revisao_documento"], p["revisao_compra"], p["leitura"])
                require(all(SHA.fullmatch(sha) for sha in key), "aprovação sem revisão e leitura exatas")
                require(hash_json(p["dados"]) == key[-1], "conteúdo autorizado difere da leitura registrada")
                reading = readings.pop(key, None)
                if not reading:
                    require(any(k[:2] == key[:2] for k in readings), "autorização de outro documento ou compra")
                    continue
                if reading["estado"] != "disponivel":
                    continue
                text = p["dados"]["texto"]
                require(isinstance(text, str) and text.strip(), "página liberada sem texto")
                identity = dict(aviso=notice, revisao_documento=key[0], revisao_compra=key[1], leitura=key[2])
                ref = write_json(text_files, dict(edicao=edition.edicao, **identity, texto=text))
                active.add(ref["sha256"])
                yield dict(**identity, arquivo=ref, parte=p["dados"]["parte"], localizador=p["dados"]["localizador"],
                           fonte=p["dados"]["fonte_original"], sha256_original=p["dados"]["sha256_original"])

    refs = []
    for ref in write_slices(data, dict(edicao=edition.edicao), pages()):
        rows = read_json_object(data, ref)["linhas"]
        refs.append(dict(ref, inicio=rows[0]["aviso"], fim=rows[-1]["aviso"]))
    return refs, active
