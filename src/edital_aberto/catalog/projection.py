"""Publish a selected SQLite snapshot into the static browser catalog."""
import datetime as dt
import tempfile
from importlib.resources import files
from itertools import groupby
from pathlib import Path

from ..pncp.identifiers import PROCUREMENT_CONTROL, UFS, canonical_json, require
from .objects import replace_file, write_json, write_object, write_slices
from .permissions import release_pages


def notice_detail(data, snapshot, notice, before):
    d = snapshot.comparison(notice, before)["dossie"]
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


def generate(snapshot, destination, *, before=None, approval=None, base="./"):
    context = snapshot.context(before)
    if destination.exists():
        return build(snapshot, destination, before, approval, base, context)
    # Publish a new site only after its pointer has been written.
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        site = Path(folder) / "site"
        pointer = build(snapshot, site, before, approval, base, context)
        site.rename(destination)
    return pointer


def build(snapshot, destination, before, approval, base, context):
    data, text_files = destination / "dados", destination / "textos"
    data.mkdir(parents=True, exist_ok=True)
    text_files.mkdir(exist_ok=True)
    manifest = write_json(data, snapshot.manifest)
    require(manifest["sha256"] == snapshot.edition, "manifesto mudou durante a leitura")
    page_permissions, active = release_pages(snapshot, approval, data, text_files)
    regions = {uf: dict(total=0, periodos=None) for uf in sorted(UFS | {"--"})}
    for uf, group in groupby(snapshot.notices(), lambda item: item.uf):
        months = {}
        for month, notices in groupby(group, lambda item: item.month):
            rows = (dict(item.summary, detalhe=notice_detail(data, snapshot, item.id, before)) for item in notices)
            months[month] = list(write_slices(data, dict(uf=uf, mes=month), rows))
        total = sum(r["linhas"] for refs in months.values() for r in refs)
        regions[uf] = dict(total=total, periodos=write_json(data, dict(schema=2, uf=uf, periodos=months)))
    summary = write_json(data, dict(schema=2, edicao=snapshot.edition, contexto=context, regioes=regions,
        permissoes=page_permissions, total=sum(r["total"] for r in regions.values())))
    web = files(__package__) / "web"
    pattern = canonical_json(f"^{PROCUREMENT_CONTROL.pattern}$")
    assets = {name: (web / name).read_bytes() for name in ("index.html", "catalog.css", "app.mjs", "data.mjs", "history.mjs")}
    assets["identifiers.mjs"] = f"export const PROCUREMENT_CONTROL = new RegExp({pattern});\n".encode()
    descriptor = canonical_json({"@context": "https://schema.org", "@type": "Dataset", "name": "Catálogo PNCP",
                                 "identifier": snapshot.edition, "inLanguage": "pt-BR"}).encode()
    # The HTML parser recognizes </script> even inside a JSON string.
    assets["index.html"] = assets["index.html"].replace(b"<!-- dataset -->", descriptor.replace(b"<", b"\\u003c"))
    for name, content in assets.items():
        path = destination / name
        if not path.exists() or path.read_bytes() != content:
            replace_file(path, content)
    pointer = dict(schema=2, base=base, manifesto=manifest, resumo=summary,
                   gerado_em=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"))
    for path in text_files.glob("*.json"):
        if path.stem not in active:
            path.unlink()
    replace_file(destination / "atual-catalogo.json", canonical_json(pointer).encode())
    return pointer
