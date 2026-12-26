"""Edital Aberto: ferramentas de linha de comando."""
import argparse
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

from .collect import collect
from .collection_record import join_day
from .collection_source import BRAZIL
from .pncp.identifiers import canonical_json


def documents(args):
    from hashlib import sha256

    try:
        import pyarrow.parquet as parquet
        from .documents.run import run
    except ImportError as error:
        raise ValueError("instale o extra edital-aberto[documents] e a libarchive") from error

    def rows(columns):
        for path in args.responses:
            with parquet.ParquetFile(path) as source:
                for batch in source.iter_batches(columns=columns):
                    yield from batch.to_pylist()

    # A reread starts from the record's pages, which name each weak reading; the other runs from its answers.
    responses = () if args.reread else rows(["route", "url", "seen_at", "status", "body"])
    receipts = rows(["url", "control", "title", "sha256", "attempt", "weak"]) if args.reread else ()

    if args.offline_files:
        def transport(url, method="GET"):
            path = args.offline_files / sha256(url.encode()).hexdigest()
            if not path.is_file():
                return 503, {}, b""
            return 200, {}, path.read_bytes() if method == "GET" else b""
    else:
        from .pncp.client import fetch as transport
    return run(responses, args.destination, args.private, transport=transport,
               reread=args.reread, seconds=args.seconds, receipts=receipts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    docs = modes.add_parser("documents", help="acrescentar ao registro o texto dos documentos publicados")
    docs.add_argument("destination", type=Path, metavar="registro")
    docs.add_argument("private", type=Path, metavar="área-privada")
    docs.add_argument("responses", type=Path, nargs="*", metavar="respostas.parquet")
    source = docs.add_mutually_exclusive_group(required=True)
    source.add_argument("--pncp", action="store_true", help="permitir chamadas ao PNCP")
    source.add_argument("--offline-files", type=Path, help="ler cópias locais, sem rede")
    docs.add_argument("--reread", action="store_true", help="acrescentar uma leitura dos arquivos fracos; os Parquet dados são então os de pages")
    docs.add_argument("--seconds", type=int, help="tempo da leitura, em segundos")
    collection = modes.add_parser("collect", help="coletar listas fechadas e alterações do PNCP")
    collection.add_argument("directory", type=Path, metavar="pasta")
    collection.add_argument("--day", type=date.fromisoformat, help="último dia fechado a coletar; na primeira execução, o início do acervo (padrão: ontem em Brasília)")
    collection.add_argument("--seconds", type=int, required=True, help="tempo disponível, em segundos")
    collection.add_argument("--published", help="endereço ou pasta das tabelas publicadas (padrão: a pasta public dentro da pasta)")
    join = modes.add_parser("join-day", help="juntar as respostas de um dia fechado em Parquet")
    join.add_argument("directory", type=Path, metavar="pasta")
    join.add_argument("day", type=date.fromisoformat, metavar="dia")
    args = parser.parse_args(argv)
    try:
        if args.mode == "collect":
            day = args.day or datetime.now(BRAZIL).date() - timedelta(days=1)
            output = collect(args.directory, day, args.seconds, published=args.published)
        elif args.mode == "join-day":
            if args.day >= datetime.now(BRAZIL).date():
                raise ValueError("só é possível juntar um dia fechado")
            output = {"arquivo": str(join_day(args.directory, args.day))}
        else:
            output = documents(args)
    except KeyboardInterrupt:
        parser.exit(130, "Consulta interrompida.\n")
    except (ValueError, OSError, KeyError, TypeError, duckdb.Error) as error:
        parser.exit(1, f"Não foi possível concluir: {error}\n")
    print(canonical_json(output))
    if args.mode == "collect":
        if output["certificate"]:
            return 1
        if output["stop"] == "keyboard_interrupt":
            return 130
    return int(bool(output.get('reader_failed')))


if __name__ == "__main__":
    raise SystemExit(main())
