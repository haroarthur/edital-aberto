"""Edital Aberto: consulte e verifique o histórico do PNCP."""
import argparse
import sys
from importlib.resources import files
from pathlib import Path

from .coleta.replay import LACUNA, PAGINA, sergipe
from .coleta.respostas import lote
from .dossie import comparar, dossie, verificar
from .edicoes import Edicoes
from .historico import json_canonico, ler_json


def projetar(origem, edicao, destino, **opcoes):
    from .catalogo.projecao import gerar
    with Edicoes(origem).leitura_verificada(edicao) as leitura:
        return gerar(leitura, destino, **opcoes)


def exemplo(destino, pasta=None):
    ordem, inicio, depois, pagina = sergipe(pasta or files("edital_aberto.exemplos") / "sergipe")
    acervo = Edicoes(destino / "acervo")
    base = acervo.publicar(lote("detalhes", ordem["referencias"], inicio, lacunas=[LACUNA]))
    aviso = ordem["aviso_pagina"]
    with acervo.leitura_verificada(base["edicao"]) as leitura:
        ficha = dossie(aviso, leitura)["dossie"]
        [doc] = ficha["pendentes"]
        citacao = dict(aviso=aviso, revisao_compra=ficha["revisao_compra"],
                       revisao_documento=doc["revisao_documento"], dados=pagina)
    de = acervo.publicar(lote("texto", ordem["primeira"], [dict(acao="pagina", **citacao)],
                              anterior=base["edicao"]))["edicao"]
    ate = acervo.publicar(lote("detalhes", ordem["segunda"], depois, anterior=de,
                               cursor_anterior=base["cursor"], lacunas=[LACUNA]))["edicao"]
    aprovacao = dict(edicao=ate, paginas=[dict(citacao, leitura=PAGINA, origem="orgao")])
    projetar(acervo.raiz, ate, destino / "site", de=de, aprovacao=aprovacao)
    return dict(de=de, ate=ate, site=str(destino / "site"))


def catalogo(argv=None):
    parser = argparse.ArgumentParser(prog="edital-aberto catalogo",
                                     description="Gere ou atualize um catálogo estático verificado.")
    parser.add_argument("origem", type=Path)
    parser.add_argument("edicao", help="SHA-256 do manifesto de destino")
    parser.add_argument("destino", type=Path)
    parser.add_argument("--de", help="SHA-256 do manifesto ancestral para comparação")
    parser.add_argument("--aprovacao", type=Path, help="JSON de páginas liberadas para esta edição")
    parser.add_argument("--base", default="./")
    args = parser.parse_args(argv)
    projetar(args.origem, args.edicao, args.destino, base=args.base, de=args.de,
             aprovacao=ler_json(args.aprovacao.read_bytes()) if args.aprovacao else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_subparsers(dest="modo", required=True)
    demo = modos.add_parser("exemplo", help="reproduzir as capturas de Sergipe sem rede")
    demo.add_argument("pasta", type=Path, nargs="?", help="padrão: exemplo instalado")
    demo.add_argument("destino", type=Path)
    for nome, ajuda in (
        ("comparar", "comparar um aviso entre duas edições"),
        ("dossie", "consultar o histórico de um aviso até uma edição"),
        ("verificar", "conferir um dossiê ou uma comparação com o acervo"),
    ):
        p = modos.add_parser(nome, help=ajuda)
        p.add_argument("acervo", type=Path)
        if nome == "verificar":
            p.add_argument("comparacao", type=Path)
        else:
            p.add_argument("aviso", help="número de controle completo da compra")
            if nome == "comparar":
                p.add_argument("de", help="SHA-256 do manifesto ancestral")
            p.add_argument("ate", help="SHA-256 do manifesto de destino")
    from .edicoes.comandos import main as edicoes
    from .mensal.coleta import main as mensal
    comandos = {}
    for nome, executar, ajuda in (
        ("mensal", mensal, "coletar os dados mensais em Parquet"),
        ("edicoes", edicoes, "aplicar lotes, verificar e restaurar edições"),
        ("catalogo", catalogo, "gerar ou atualizar o catálogo estático"),
    ):
        comandos[nome] = executar
        modos.add_parser(nome, add_help=False, help=ajuda)
    try:
        if len(sys.argv) > 1 and sys.argv[1] in comandos:
            return comandos[sys.argv[1]](sys.argv[2:])
        args = parser.parse_args()
        if args.modo == "exemplo":
            saida = exemplo(args.destino, args.pasta)
        elif args.modo == "verificar":
            dados = ler_json(args.comparacao.read_bytes())
            verificar(dados, Edicoes(args.acervo))
            saida = dict(verificada=True, aviso=dados["dossie"]["aviso"], **dados["contexto"])
        else:
            with Edicoes(args.acervo).leitura_verificada(args.ate) as leitura:
                saida = comparar(args.aviso, args.de, leitura) if args.modo == "comparar" else dossie(args.aviso, leitura)
    except (ValueError, OSError, KeyError, TypeError) as erro:
        parser.exit(1, f"Não foi possível confirmar: {erro}\n")
    print(json_canonico(saida))
