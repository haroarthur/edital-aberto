"""Edital Aberto: ferramentas de linha de comando."""
import argparse
from pathlib import Path

from .pncp.identifiers import canonical_json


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
        output = documents(args)
    except KeyboardInterrupt:
        parser.exit(130, "Consulta interrompida.\n")
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f"Não foi possível concluir: {error}\n")
    print(canonical_json(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
