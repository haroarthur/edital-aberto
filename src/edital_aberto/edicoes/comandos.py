"""Publicação local de observações PNCP e cópia independente de edições Parquet."""
import argparse
import sqlite3
from pathlib import Path

import pyarrow as pa

from ..historico import HistoricoInvalido, exigir, json_canonico, ler_json
from .parquet import Edicoes, MAX_ENTRADA


def main(argv=None):
    parser = argparse.ArgumentParser(prog="edital-aberto edicoes", description=__doc__)
    parser.add_argument("raiz", type=Path)
    modos = parser.add_subparsers(dest="modo", required=True)
    modos.add_parser("aplicar").add_argument("lote", type=Path)
    modos.add_parser("verificar").add_argument("--edicao")
    modos.add_parser("recibo")
    modos.add_parser("conteudo").add_argument("sha256")
    exportar = modos.add_parser("exportar", help="copiar uma edição verificada com seus metadados")
    exportar.add_argument("destino", type=Path)
    exportar.add_argument("--edicao", help="SHA-256 do manifesto (padrão: edição atual)")
    modos.add_parser("restaurar").add_argument("destino", type=Path)
    rollback = modos.add_parser("recuar")
    rollback.add_argument("esperada")
    rollback.add_argument("destino")
    inspecao = modos.add_parser("inspecionar")
    inspecao.add_argument("tabela", choices=("catalogo", "entidade", "pagina", "cobertura", "varredura", "indice", "pendente"))
    inspecao.add_argument("--grupo")
    args = parser.parse_args(argv)
    edicoes = Edicoes(args.raiz)
    try:
        if args.modo == "aplicar":
            exigir(args.lote.stat().st_size <= MAX_ENTRADA, "arquivo de entrada excede o limite do lote")
            saida = edicoes.publicar(ler_json(args.lote.read_bytes()))
        elif args.modo == "verificar":
            saida = edicoes.verificar(args.edicao)
        elif args.modo == "recibo":
            ponta = edicoes._ponta()
            saida = {**edicoes._manifesto(ponta)["recibo"], "edicao": ponta} if ponta else None
        elif args.modo == "recuar":
            saida = edicoes.restaurar_ponteiro(args.esperada, args.destino)
        elif args.modo == "inspecionar":
            saida = edicoes.inspecionar(args.tabela, args.grupo)
        elif args.modo == "conteudo":
            saida = edicoes.conteudo(args.sha256)
        elif args.modo == "exportar":
            saida = edicoes.exportar(args.destino, edicao=args.edicao)
        else:
            saida = edicoes.exportar(args.destino, restaurar=True)
    except (OSError, ValueError, TypeError, KeyError, pa.ArrowException, sqlite3.Error) as exc:
        parser.exit(1, f"edição não confirmada: {exc if isinstance(exc, HistoricoInvalido) else type(exc).__name__}\n")
    print(json_canonico(saida))
