"""Edital Aberto: ingira e consulte o histórico do PNCP em SQLite."""
import argparse
import sqlite3
import sys
from importlib.resources import files
from pathlib import Path

from .catalog.history import Snapshot
from .catalog.projection import generate
from .model.database import connect
from .pncp.identifiers import canonical_json, read_json, require
from .pipeline.replay import replay
from .pipeline.run import DEFAULT_CALL_LIMIT, freeze, ingest, rebuild


def project_catalog(source, edition, destination, **options):
    with connect(source, readonly=True) as db:
        db.execute("BEGIN")
        return generate(Snapshot(db, edition), destination, **options)


def example(destination, folder=None):
    folder = folder or files("edital_aberto.examples") / "sergipe"
    destination.mkdir(parents=True, exist_ok=True)
    database = destination / "acervo.sqlite3"
    require(not database.exists(), "use um destino sem acervo.sqlite3 para repetir o exemplo")
    before, after = replay(database, folder)
    order = read_json((folder / "order.json").read_bytes())
    page = read_json((folder / "award_page.json").read_bytes())
    notice = order["aviso_pagina"]
    with connect(database, readonly=True) as db:
        snapshot = Snapshot(db)
        de, ate = snapshot.editions[before], snapshot.editions[after]
        [citation] = snapshot.comparison(notice)["dossie"]["paginas"]
    approved = dict(citation, aviso=notice, origem="orgao", dados=page)
    site = destination / "site"
    project_catalog(database, ate, site, before=de, approval=dict(edicao=ate, paginas=[approved]))
    return dict(de=de, ate=ate, banco=str(database), site=str(site))


def documents(args):
    from hashlib import sha256

    try:
        import pyarrow.parquet as parquet
        from .documents.run import run
    except ImportError as error:
        raise ValueError("instale o extra edital-aberto[documents] e a libarchive") from error

    def responses():
        for path in args.responses:
            with parquet.ParquetFile(path) as source:
                for batch in source.iter_batches(columns=["route", "url", "seen_at", "status", "body"]):
                    yield from batch.to_pylist()

    if args.offline_files:
        def transport(url, method="GET"):
            path = args.offline_files / sha256(url.encode()).hexdigest()
            if not path.is_file():
                return 503, {}, b""
            return 200, {}, path.read_bytes() if method == "GET" else b""
    else:
        from .pncp.client import fetch as transport
    return run(responses(), args.destination, args.private, transport=transport,
               reread=args.reread, seconds=args.seconds)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    demo = modes.add_parser("exemplo", help="reproduzir as capturas de Sergipe sem rede")
    demo.add_argument("folder", metavar="pasta", type=Path, nargs="?", help="padrão: exemplo instalado")
    demo.add_argument("destination", metavar="destino", type=Path)
    live = modes.add_parser("ingerir", help="consultar a API pública e guardar as respostas em SQLite")
    live.add_argument("source", metavar="banco", type=Path)
    live.add_argument("controls", metavar="controle", nargs="+")
    live.add_argument("--limite", type=int, default=DEFAULT_CALL_LIMIT, help="teto de chamadas incluindo novas tentativas")
    capture = modes.add_parser("congelar", help="gravar um fluxo JSONL de capturas brutas na saída padrão")
    capture.add_argument("source", metavar="banco", type=Path)
    recreate = modes.add_parser("reconstruir", help="materializar um novo banco a partir das capturas brutas")
    recreate.add_argument("source", metavar="origem", type=Path)
    recreate.add_argument("destination", metavar="destino", type=Path)
    recreate.add_argument("--capturas", action="store_true", help="ler a origem como JSONL de capturas")
    catalog = modes.add_parser("catalogo", help="gerar o catálogo estático a partir do SQLite")
    catalog.add_argument("source", metavar="banco", type=Path)
    catalog.add_argument("destination", metavar="destino", type=Path)
    catalog.add_argument("--ate", help="edição de destino; por padrão, a mais recente")
    catalog.add_argument("--de", help="edição de partida para a comparação")
    catalog.add_argument("--aprovacao", type=Path, help="JSON de páginas liberadas para esta edição")
    catalog.add_argument("--base", default="./")
    compare = modes.add_parser("comparar", help="comparar o histórico de um aviso em SQLite")
    compare.add_argument("source", metavar="banco", type=Path)
    compare.add_argument("control", metavar="controle")
    compare.add_argument("before", metavar="de")
    compare.add_argument("after", metavar="ate")
    docs = modes.add_parser("documents", help="acrescentar ao registro o texto dos documentos publicados")
    docs.add_argument("destination", type=Path, metavar="registro")
    docs.add_argument("private", type=Path, metavar="área-privada")
    docs.add_argument("responses", type=Path, nargs="*", metavar="respostas.parquet")
    source = docs.add_mutually_exclusive_group(required=True)
    source.add_argument("--pncp", action="store_true", help="permitir chamadas ao PNCP")
    source.add_argument("--offline-files", type=Path, help="ler cópias locais, sem rede")
    docs.add_argument("--reread", action="store_true", help="acrescentar uma leitura dos arquivos fracos")
    docs.add_argument("--seconds", type=int, help="tempo para iniciar leituras, em segundos")
    args = parser.parse_args(argv)
    try:
        if args.mode == "exemplo":
            output = example(args.destination, args.folder)
        elif args.mode == "documents":
            output = documents(args)
        elif args.mode == "ingerir":
            output = ingest(args.source, args.controls, budget=args.limite)
        elif args.mode == "congelar":
            freeze(args.source, sys.stdout)
            return 0
        elif args.mode == "reconstruir":
            rebuild(args.source, args.destination, fixture=args.capturas)
            output = dict(banco=str(args.destination))
        elif args.mode == "catalogo":
            output = project_catalog(args.source, args.ate, args.destination, before=args.de, base=args.base,
                approval=read_json(args.aprovacao.read_bytes()) if args.aprovacao else None)
        else:
            with connect(args.source, readonly=True) as db:
                output = Snapshot(db, args.after).comparison(args.control, args.before)
    except KeyboardInterrupt:
        parser.exit(130, "Consulta interrompida. As respostas já gravadas permanecem no banco.\n")
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
        parser.exit(1, f"Não foi possível concluir: {error}\n")
    print(canonical_json(output))
    if args.mode == "ingerir" and set(output["respostas"]) - {"ok", "empty"}:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
