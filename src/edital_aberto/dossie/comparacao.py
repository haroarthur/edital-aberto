"""Uma comparação é uma vista reproduzível da cadeia, não outra fonte de dados."""
import re
from collections.abc import Iterator
from typing import Protocol

from ..historico import aviso_valido, exigir, instante, json_canonico, ler_json
from .evidencias import apurar, diferencas


class Edicao(Protocol):
    edicao: str
    manifesto: dict

    def geracao(self, edicao: str) -> int: ...
    def ficha(self, aviso: str) -> dict: ...
    def registro(self, sha: str) -> dict: ...
    def eventos(self, aviso: str) -> Iterator[dict]: ...
    def listar(self, escopo) -> Iterator[tuple[str, dict, int, int, int]]: ...


ACOES = {"incluida": "primeira_observacao", "alterada": "correcao", "retirada": "retirada",
         "reativada": "retorno", "entrou": "entrada_na_lista", "voltou": "entrada_na_lista",
         "saiu": "saida_da_lista", "detalhar": "sinal"}


def contexto(edicao: Edicao, de):
    if de is not None:
        exigir(edicao.geracao(de) < edicao.manifesto["geracao"], "a origem deve ser ancestral estrita")
    m = edicao.manifesto
    return dict(schema=1, de=de, ate=edicao.edicao, cobertura=m["cobertura"],
                lacunas={k: e["lacunas"] for k, e in m["etapas"].items() if e["lacunas"]})


def _paginas(leituras, documentos, ativos):
    paginas, observados = [], set()
    for (_, doc, compra, parte, local), leitura in leituras.items():
        original = documentos[doc]
        atual = ativos.get(tuple(original["chave"]))
        estado = leitura["acao"]
        if not atual or estado == "retirada":
            estado = "retirada"
        elif atual["revisao"] != doc:
            estado = "substituida"
        observados.add(doc)
        paginas.append(dict(documento=original["chave"][-1], dono=original["chave"][1], revisao_documento=doc,
            revisao_compra=compra, revisao=leitura["id"], estado=estado, parte="" if not parte else None,
            localizador=local if re.fullmatch(r"(?:página|bloco) [1-9][0-9]*", local) else None,
            leitura=leitura["conteudo_sha256"], fonte=original["dados"].get("url"),
            sha256_original=leitura["original"]))
    pendentes = [dict(documento=c[2], dono=c[1], revisao_documento=r["revisao"]) for c, r in ativos.items()
                 if c[0] == "documento" and r["revisao"] not in observados]
    return paginas, pendentes


def historico(aviso, edicao: Edicao, corte):
    ficha = edicao.ficha(aviso_valido(aviso))
    mudancas, registros, revisoes = [], [], []
    ativos, ultima, documentos, leituras = {}, {}, {}, {}
    observado = ficha["observado_em"]
    for e in edicao.eventos(aviso):
        tipo, acao = e["tipo"], e["acao"]
        observado = max(observado, e["observado_em"], key=instante)
        if tipo == "membro" or acao == "sobreposicao_antiga":
            continue
        chave = ler_json(e["chave"])
        sha = e["conteudo_sha256"] or e["prova_sha256"]
        dados = edicao.registro(sha) if sha else None
        if tipo == "pagina":
            leituras[tuple(chave)] = dict(e, original=dados.get("sha256_original"))
            # Partes e localizadores livres podem identificar um arquivo interno não liberado.
            chave[3] = "" if not chave[3] else None
            if not re.fullmatch(r"(?:página|bloco) [1-9][0-9]*", chave[4]):
                chave[4] = None
            dados = None
        r = dict(edicao=e["edicao"], tipo=tipo, chave=chave, revisao=e["id"], anterior=e["anterior"],
                 observado_em=e["observado_em"], instante_pncp=e["instante_pncp"], fonte=e["fonte"],
                 sha256=sha, dados=dados, acao=acao, geracao=e["geracao"], ordem=e["ordem"],
                 sha256_original=e["artefato_sha256"])
        registros.append(r)
        if tipo == "pagina":
            if e["geracao"] > corte:
                mudancas.append(dict(classe="pagina", revisao=e["id"], campos=[]))
            continue
        campos = []
        if tipo not in {"lista", "referencia", "participacao", "sinal_feed"}:
            pk = tuple(chave)
            exigir(ultima.get(pk) == e["anterior"], "revisão anterior de outro registro")
            ultima[pk] = e["id"]
            if acao == "alterada":
                campos = list(diferencas(ativos[pk]["dados"], dados))
            if acao == "retirada":
                ativos.pop(pk)
            else:
                ativos[pk] = r
                if tipo == "documento":
                    documentos[e["id"]] = r
                elif tipo == "compra":
                    revisoes.append(dict(id=e["id"], observado_em=e["observado_em"],
                        objeto=dados.get("objetoCompra"), encerramento=dados.get("dataEncerramentoProposta"),
                        orgao=(dados.get("orgaoEntidade") or {}).get("razaoSocial"),
                        municipio=(dados.get("unidadeOrgao") or {}).get("municipioNome"),
                        uf=(dados.get("unidadeOrgao") or {}).get("ufSigla")))
        if e["geracao"] > corte and acao in ACOES:
            classe = ACOES[acao]
            if tipo == "evento" and dados.get("tipoLogManutencaoNome") == "Retificação":
                classe = "retificacao_informada"
            mudancas.append(dict(classe=classe, revisao=e["id"], campos=campos))
    paginas, pendentes = _paginas(leituras, documentos, ativos)
    informados, calculados, lacunas = apurar(ativos)
    if ficha["detalhes_pendentes"]:
        lacunas.append(dict(motivo="O acervo não confirma que todos os detalhes foram consultados."))
    if not revisoes:
        lacunas.append(dict(motivo="Sem revisão de detalhe da compra. A referência não substitui a compra."))
    if pendentes:
        lacunas.append(dict(motivo=f"Documentos sem leitura registrada: {len(pendentes)}."))
    for pagina in paginas:
        if pagina["estado"] != "disponivel":
            lacunas.append(dict(motivo=f"Documento {pagina['documento']}: leitura {pagina['estado']}.",
                                revisao=pagina["revisao"]))
    return dict(aviso=aviso, observado_em=observado, revisao_compra=ficha["revisao_compra"],
                revisoes=revisoes[::-1], registros=registros, mudancas=mudancas, paginas=paginas,
                pendentes=pendentes, informados=informados, calculados=calculados, lacunas=lacunas)


def dossie(aviso, edicao: Edicao):
    return {"contexto": contexto(edicao, None), "dossie": historico(aviso, edicao, 0)}


def comparar(aviso, de: str, ate: Edicao):
    exigir(de, "informe a edição de origem")
    return {"contexto": contexto(ate, de), "dossie": historico(aviso, ate, ate.geracao(de))}


def verificar(comparacao, acervo):
    aviso, ctx = comparacao["dossie"]["aviso"], comparacao["contexto"]
    with acervo.leitura_verificada(ctx["ate"]) as edicao:
        esperado = dossie(aviso, edicao) if ctx["de"] is None else comparar(aviso, ctx["de"], edicao)
        exigir(json_canonico(esperado) == json_canonico(comparacao), "comparação diverge do acervo verificado")
    return True
