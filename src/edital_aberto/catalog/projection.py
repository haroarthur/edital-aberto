"""Project a fixed archive edition into the static catalog."""
import datetime as dt
import tempfile
from importlib.resources import files
from itertools import chain, groupby
from pathlib import Path
from typing import Protocol

from ..dossie import Edicao, comparar, contexto, dossie
from ..dossie.listagem import listar
from ..pncp.identifiers import PROCUREMENT_CONTROL, UFS, canonical_json, read_json, require
from .objects import read_object, write_json, write_slices, read_json_object, write_object, replace_file
from .permissions import release_pages


def notice_detail(data, edition, notice, before):
    result = comparar(notice, before, edition) if before else dossie(notice, edition)
    d = result["dossie"]
    pages = []
    for p in d["paginas"]:
        page = {k: p[k] for k in ("documento", "dono", "revisao_compra", "revisao_documento", "estado", "leitura")}
        if p["estado"] == "disponivel":
            page["estado"] = "retida"
        if p["localizador"]:
            page["localizador"] = p["localizador"]
        pages.append(page)
    return write_object(data, dict(schema=2, aviso=notice, revisoes=d["revisoes"], paginas=pages,
        pendentes=d["pendentes"], observado_em=d["observado_em"], evidencia=write_object(data, d)))


def previous_projection(destination, edition, before):
    if not destination.exists():
        return {}, 0
    p = read_json((destination / "atual-catalogo.json").read_bytes())
    require(p["schema"] == 2, "use um diretório novo para migrar o catálogo")
    data = destination / "dados"
    m, summary = read_json_object(data, p["manifesto"]), read_json_object(data, p["resumo"])
    source = p["manifesto"]["sha256"]
    require(summary["schema"] == 2 and summary["edicao"] == source == summary["contexto"]["ate"] and
           edition.geracao(source) == m["geracao"], "raiz do catálogo incompatível")
    if summary["contexto"]["de"] != before:
        return {}, 0
    return summary["regioes"], m["geracao"]


def existing_rows(data, scope, refs):
    for ref in refs:
        part = read_json_object(data, ref)
        require(part["schema"] == 2 and all(part[k] == v for k, v in scope.items()) and
               len(part["linhas"]) == ref["linhas"], "escopo de partição divergente")
        yield from part["linhas"]


def partition_rows(data, edition, before, generation, group, existing):
    previous = next(existing, None)
    for item in group:
        notice = item.id
        while previous and previous["id"] < notice:
            previous = next(existing, None)
        if item.ultima <= generation:
            require(previous and all(previous[k] == v for k, v in item.resumo.items()), "aviso divergente na partição")
            d = read_object(data, previous["detalhe"])
            require(d["schema"] == 2 and d["aviso"] == notice and read_object(data, d["evidencia"])["aviso"] == notice,
                   "evidência de outro aviso")
            yield previous
        else:
            yield dict(item.resumo, detalhe=notice_detail(data, edition, notice, before))


def update_partition(data, edition, before, generation, key, group, refs):
    first = next(group)
    existing = existing_rows(data, key, refs)
    stream = partition_rows(data, edition, before, generation, chain([first], group), existing)
    # A notice can move to another region without changing the other notices in this group.
    if first.alteracao <= generation and sum(r["linhas"] for r in refs) == first.tamanho:
        for _ in stream:
            pass
        return refs
    return list(write_slices(data, key, stream))


class CatalogEdition(Edicao, Protocol):
    def descritores(self) -> dict[str, bytes]: ...


def generate(edition: CatalogEdition, destination, *, before=None, approval=None, base="./"):
    ctx = contexto(edition, before)
    previous_regions, generation = previous_projection(destination, edition, before)
    # Publish a new site only after its pointer has been written.
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        site = destination if destination.exists() else Path(folder) / "site"
        p = build(edition, site, before, approval, base, ctx, previous_regions, generation)
        if site != destination:
            site.rename(destination)
        return p


def build(edition, destination, before, approval, base, ctx, previous_regions, generation):
    data, text_files = destination / "dados", destination / "textos"
    data.mkdir(parents=True, exist_ok=True)
    text_files.mkdir(exist_ok=True)
    manifest = write_json(data, edition.manifesto)
    require(manifest["sha256"] == edition.edicao, "manifesto mudou durante a leitura")
    page_permissions, active = release_pages(edition, approval, data, text_files)
    regions = {uf: dict(total=0, periodos=None) for uf in UFS}
    for uf, group in groupby(listar(edition), lambda item: item.uf):
        months = {}
        ref = previous_regions.get(uf, {}).get("periodos")
        previous_region = read_object(data, ref) if ref else None
        if previous_region:
            require(previous_region["schema"] == 2 and previous_region["uf"] == uf, "diretório de outra UF")
        for month, notices in groupby(group, lambda item: item.mes):
            key = dict(uf=uf, mes=month)
            refs = previous_region["periodos"].get(month, []) if previous_region else []
            months[month] = update_partition(data, edition, before, generation, key, notices, refs)
        total = sum(r["linhas"] for refs in months.values() for r in refs)
        if previous_region and months == previous_region["periodos"]:
            regions[uf] = previous_regions[uf]
        else:
            regions[uf] = dict(total=total, periodos=write_object(data, dict(schema=2, uf=uf, periodos=months)))
    summary = write_json(data, dict(schema=2, edicao=edition.edicao, contexto=ctx, regioes=regions,
        permissoes=page_permissions, total=sum(r["total"] for r in regions.values())))
    web = files(__package__) / "web"
    pattern = canonical_json(f"^{PROCUREMENT_CONTROL.pattern}$")
    assets = edition.descritores()
    assets["identifiers.mjs"] = f"export const PROCUREMENT_CONTROL = new RegExp({pattern});\n".encode()
    for name in ("index.html", "catalog.css", "app.mjs", "data.mjs", "history.mjs"):
        assets[name] = (web / name).read_bytes()
    # The HTML parser recognizes </script> even inside a JSON string.
    safe = assets["dataset.jsonld"].replace(b"<", b"\\u003c")
    assets["index.html"] = assets["index.html"].replace(b"<!-- dataset -->", safe)
    for name, content in assets.items():
        path = destination / name
        if not path.exists() or path.read_bytes() != content:
            replace_file(path, content)
    p = dict(schema=2, base=base, manifesto=manifest, resumo=summary,
             gerado_em=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"))
    for path in text_files.glob("*.json"):
        if path.stem not in active:
            path.unlink()
    replace_file(destination / "atual-catalogo.json", canonical_json(p).encode())
    return p
