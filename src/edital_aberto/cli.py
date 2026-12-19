"""Edital Aberto: consulte e verifique o histórico do PNCP."""
import argparse
import sys
from importlib.resources import files
from pathlib import Path

from .catalog.projection import generate
from .dossie import comparar, dossie, verificar
from .edicoes import Edicoes
from .pncp.identifiers import canonical_json, read_json
from .pipeline.replay import COVERAGE_GAP, PAGE_DIGEST, batch, sergipe


def project_catalog(source, edition, destination, **options):
    with Edicoes(source).leitura_verificada(edition) as reader:
        return generate(reader, destination, **options)


def example(destination, folder=None):
    order, initial, later, page = sergipe(folder or files("edital_aberto.examples") / "sergipe")
    archive = Edicoes(destination / "acervo")
    base = archive.publicar(batch("detalhes", order["referencias"], initial, gaps=[COVERAGE_GAP]))
    notice = order["aviso_pagina"]
    with archive.leitura_verificada(base["edicao"]) as reader:
        dossier = dossie(notice, reader)["dossie"]
        [document] = dossier["pendentes"]
        citation = dict(aviso=notice, revisao_compra=dossier["revisao_compra"],
                        revisao_documento=document["revisao_documento"], dados=page)
    before = archive.publicar(batch("texto", order["primeira"], [dict(acao="pagina", **citation)],
                                    previous=base["edicao"]))["edicao"]
    after = archive.publicar(batch("detalhes", order["segunda"], later, previous=before,
                                   previous_cursor=base["cursor"], gaps=[COVERAGE_GAP]))["edicao"]
    approval = dict(edicao=after, paginas=[dict(citation, leitura=PAGE_DIGEST, origem="orgao")])
    project_catalog(archive.raiz, after, destination / "site", before=before, approval=approval)
    return dict(de=before, ate=after, site=str(destination / "site"))


def catalog(argv=None):
    parser = argparse.ArgumentParser(prog="edital-aberto catalogo",
                                     description="Gere ou atualize um catálogo estático verificado.")
    parser.add_argument("source", metavar="origem", type=Path)
    parser.add_argument("edition", metavar="edicao", help="SHA-256 do manifesto de destino")
    parser.add_argument("destination", metavar="destino", type=Path)
    parser.add_argument("--de", dest="before", metavar="DE", help="SHA-256 do manifesto ancestral para comparação")
    parser.add_argument("--aprovacao", dest="approval", metavar="APROVACAO", type=Path,
                        help="JSON de páginas liberadas para esta edição")
    parser.add_argument("--base", default="./")
    args = parser.parse_args(argv)
    project_catalog(args.source, args.edition, args.destination, base=args.base, before=args.before,
                    approval=read_json(args.approval.read_bytes()) if args.approval else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    demo = modes.add_parser("exemplo", help="reproduzir as capturas de Sergipe sem rede")
    demo.add_argument("folder", metavar="pasta", type=Path, nargs="?", help="padrão: exemplo instalado")
    demo.add_argument("destination", metavar="destino", type=Path)
    for name, help_text in (
        ("comparar", "comparar um aviso entre duas edições"),
        ("dossie", "consultar o histórico de um aviso até uma edição"),
        ("verificar", "conferir um dossiê ou uma comparação com o acervo"),
    ):
        command = modes.add_parser(name, help=help_text)
        command.add_argument("archive", metavar="acervo", type=Path)
        if name == "verificar":
            command.add_argument("comparison", metavar="comparacao", type=Path)
        else:
            command.add_argument("notice", metavar="aviso", help="número de controle completo da compra")
            if name == "comparar":
                command.add_argument("before", metavar="de", help="SHA-256 do manifesto ancestral")
            command.add_argument("after", metavar="ate", help="SHA-256 do manifesto de destino")
    from .edicoes.comandos import main as editions
    commands = {}
    for name, command, help_text in (
        ("edicoes", editions, "aplicar lotes, verificar e restaurar edições"),
        ("catalogo", catalog, "gerar ou atualizar o catálogo estático"),
    ):
        commands[name] = command
        modes.add_parser(name, add_help=False, help=help_text)
    try:
        if len(sys.argv) > 1 and sys.argv[1] in commands:
            return commands[sys.argv[1]](sys.argv[2:])
        args = parser.parse_args()
        if args.mode == "exemplo":
            output = example(args.destination, args.folder)
        elif args.mode == "verificar":
            data = read_json(args.comparison.read_bytes())
            verificar(data, Edicoes(args.archive))
            output = dict(verificada=True, aviso=data["dossie"]["aviso"], **data["contexto"])
        else:
            with Edicoes(args.archive).leitura_verificada(args.after) as reader:
                output = comparar(args.notice, args.before, reader) if args.mode == "comparar" else dossie(args.notice, reader)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"Não foi possível confirmar: {error}\n")
    print(canonical_json(output))
