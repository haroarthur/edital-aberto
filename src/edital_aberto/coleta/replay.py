"""Reprodução local. Os instantes descrevem a ordem do ensaio, não a captura."""
from importlib.resources import files

from ..historico import exigir, hash_json, ler_json
from .pncp import CONSULTA, PNCP
from .respostas import Resposta

PAGINA = "302cb2ca9c7905afcd2b084373174bbd9f4ad4dc759ccb19a5abbde7563a5f60"
LACUNA = "Amostra de Sergipe em replay. Sem varredura completa de propostas ou detalhes."


def sergipe(pasta):
    dados = files("edital_aberto.capturas")
    ordem = ler_json((pasta / "ordem.json").read_bytes())
    pagina = ler_json((pasta / "pagina_adjudicacao.json").read_bytes())
    exigir(hash_json(pagina) == PAGINA, "trecho diferente da página de referência")
    inicio, depois = [], []

    def captura(nome):
        return Resposta.salva(ler_json((dados / f"entidades/11270608000152-2026-7/{nome}.json").read_bytes()))

    def admitir(compra, fonte, recorte):
        inicio.append(dict(acao="referencia", dados=compra, fonte=fonte, recorte=recorte))
        return compra["numeroControlePNCP"]

    compra = captura("contratacao")
    aviso = admitir(compra.dados, compra.fonte, "Medicamentos")
    inicio.extend(compra.observar("compra", aviso))
    for tipo, nome in (("item", "itens"), ("evento", "contratacao_historico"), ("documento", "contratacao_arquivos")):
        inicio.extend(captura(nome).observar(tipo, aviso))
    for item in ordem["resultados"]:
        inicio.extend(captura(f"item_{item}_resultados").observar("resultado", aviso, f"item:{item}"))
    for tipo, nomes, operacoes in (
        ("ata", [f"ata_{i}" for i in ordem["atas"]], inicio),
        ("contrato", [f"contrato_2026_{i}" for i in ordem["contratos"]], depois),
    ):
        for nome in nomes:
            resposta = captura(nome)
            operacoes.extend(resposta.observar(tipo, aviso))
            dono = f"{tipo}:{resposta.dados['numeroControlePNCP']}"
            operacoes.extend(captura(f"{nome}_arquivos").observar("documento", aviso, dono))

    obras = ler_json((dados / "recorte/SE-obras-engenharia/detalhes_amostra.json").read_bytes())
    publicacao = f"{CONSULTA}/v1/contratacoes/publicacao"
    for obra in obras:
        compra = obra["contratacao"]
        aviso = admitir(compra, publicacao, "Obras e engenharia")
        exigir(aviso == obra["numeroControlePNCP"], "obra de outro aviso")
        # A captura de obras guarda a linha da listagem, não uma consulta individual da compra.
        orgao = compra["orgaoEntidade"]["cnpj"]
        base = f"{PNCP}/v1/orgaos/{orgao}/compras/{compra['anoCompra']}/{compra['sequencialCompra']}"
        if aviso == ordem["aviso_pagina"]:
            inicio.extend(Resposta(publicacao, 200, compra).observar("compra", aviso))
            doc = next(d for d in obra["arquivos"] if d["sequencialDocumento"] == ordem["documento"])
            inicio.extend(Resposta(base + "/arquivos", obra["status"]["arquivos"], doc).observar("documento", aviso))
        depois.extend(Resposta(base + "/historico", obra["status"]["historico"], obra["historico"]).observar("evento", aviso))

    pedrinhas = ler_json((dados / "eventos/contrato_com_termos.json").read_bytes())
    contrato = pedrinhas["contrato"]
    aviso = admitir(dict(numeroControlePNCP=pedrinhas["contratacao_numeroControlePNCP"],
                         dataPublicacaoPncp=pedrinhas["contratacao_dataPublicacaoPncp"]), publicacao, "Obras e engenharia")
    orgao = contrato["orgaoEntidade"]["cnpj"]
    base = f"{PNCP}/v1/orgaos/{orgao}/contratos"
    sequencial, ano = aviso.split("-1-")[1].split("/")
    rota = f"{base}/contratacao/{ano}/{int(sequencial)}"
    inicio.extend(Resposta(rota, 200, contrato).observar("contrato", aviso))
    termos = f"{base}/{contrato['anoContrato']}/{contrato['sequencialContrato']}/termos"
    depois.extend(Resposta(termos, 200, pedrinhas["termos"]).observar(
        "termo", aviso, "contrato:" + contrato["numeroControlePNCP"]))
    return ordem, inicio, depois, pagina
