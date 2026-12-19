"""Projeção por recorte a partir da mesma leitura fixada da linha de comando."""
import datetime as dt
import tempfile
from importlib.resources import files
from itertools import chain, groupby
from pathlib import Path
from typing import Protocol

from ..dossie import Edicao, comparar, contexto, dossie
from ..dossie.listagem import listar
from ..historico import AVISO, UFS, exigir, json_canonico, ler_json
from .objetos import abrir, arquivo, fatias, ler, objeto, trocar
from .permissoes import liberar


def detalhe(dados, edicao, aviso, de):
    resultado = comparar(aviso, de, edicao) if de else dossie(aviso, edicao)
    d = resultado["dossie"]
    paginas = []
    for p in d["paginas"]:
        pagina = {k: p[k] for k in ("documento", "dono", "revisao_compra", "revisao_documento", "estado", "leitura")}
        if p["estado"] == "disponivel":
            pagina["estado"] = "retida"
        if p["localizador"]:
            pagina["localizador"] = p["localizador"]
        paginas.append(pagina)
    return objeto(dados, dict(schema=2, aviso=aviso, revisoes=d["revisoes"], paginas=paginas,
        pendentes=d["pendentes"], observado_em=d["observado_em"], evidencia=objeto(dados, d)))


def anterior(destino, edicao, de):
    if not destino.exists():
        return {}, 0
    p = ler_json((destino / "atual-catalogo.json").read_bytes())
    exigir(p["schema"] == 2, "use um diretório novo para migrar o catálogo")
    dados = destino / "dados"
    m, resumo = ler(dados, p["manifesto"]), ler(dados, p["resumo"])
    origem = p["manifesto"]["sha256"]
    exigir(resumo["schema"] == 2 and resumo["edicao"] == origem == resumo["contexto"]["ate"] and
           edicao.geracao(origem) == m["geracao"], "raiz do catálogo incompatível")
    if resumo["contexto"]["de"] != de:
        return {}, 0
    return resumo["regioes"], m["geracao"]


def linhas_anteriores(dados, escopo, refs):
    for ref in refs:
        parte = ler(dados, ref)
        exigir(parte["schema"] == 2 and all(parte[k] == v for k, v in escopo.items()) and
               len(parte["linhas"]) == ref["linhas"], "escopo de partição divergente")
        yield from parte["linhas"]


def linhas(dados, edicao, de, geracao, grupo, velhas):
    anterior = next(velhas, None)
    for item in grupo:
        aviso = item.id
        while anterior and anterior["id"] < aviso:
            anterior = next(velhas, None)
        if item.ultima <= geracao:
            exigir(anterior and all(anterior[k] == v for k, v in item.resumo.items()), "aviso divergente na partição")
            d = abrir(dados, anterior["detalhe"])
            exigir(d["schema"] == 2 and d["aviso"] == aviso and abrir(dados, d["evidencia"])["aviso"] == aviso,
                   "evidência de outro aviso")
            yield anterior
        else:
            yield dict(item.resumo, detalhe=detalhe(dados, edicao, aviso, de))


def atualizar(dados, edicao, de, geracao, chave, grupo, refs):
    primeiro = next(grupo)
    velhas = linhas_anteriores(dados, chave, refs)
    fluxo = linhas(dados, edicao, de, geracao, chain([primeiro], grupo), velhas)
    # Uma mudança de UF pode tirar um aviso do grupo sem tocar os demais.
    if primeiro.alteracao <= geracao and sum(r["linhas"] for r in refs) == primeiro.tamanho:
        for _ in fluxo:
            pass
        return refs
    return list(fatias(dados, chave, fluxo))


class EdicaoCatalogo(Edicao, Protocol):
    def descritores(self) -> dict[str, bytes]: ...


def gerar(edicao: EdicaoCatalogo, destino, *, de=None, aprovacao=None, base="./"):
    ctx = contexto(edicao, de)
    anteriores, geracao = anterior(destino, edicao, de)
    # Uma geração interrompida não deve deixar um site novo sem a raiz.
    with tempfile.TemporaryDirectory(dir=destino.parent) as pasta:
        site = destino if destino.exists() else Path(pasta) / "site"
        p = construir(edicao, site, de, aprovacao, base, ctx, anteriores, geracao)
        if site != destino:
            site.rename(destino)
        return p


def construir(edicao, destino, de, aprovacao, base, ctx, anteriores, geracao):
    dados, textos = destino / "dados", destino / "textos"
    dados.mkdir(parents=True, exist_ok=True)
    textos.mkdir(exist_ok=True)
    manifesto = arquivo(dados, edicao.manifesto)
    exigir(manifesto["sha256"] == edicao.edicao, "manifesto mudou durante a leitura")
    permissoes, atuais = liberar(edicao, aprovacao, dados, textos)
    regioes = {uf: dict(total=0, periodos=None) for uf in UFS}
    for uf, grupo in groupby(listar(edicao), lambda item: item.uf):
        meses = {}
        ref = anteriores.get(uf, {}).get("periodos")
        anteriores_uf = abrir(dados, ref) if ref else None
        if anteriores_uf:
            exigir(anteriores_uf["schema"] == 2 and anteriores_uf["uf"] == uf, "diretório de outra UF")
        for mes, conjunto in groupby(grupo, lambda item: item.mes):
            chave = dict(uf=uf, mes=mes)
            refs = anteriores_uf["periodos"].get(mes, []) if anteriores_uf else []
            meses[mes] = atualizar(dados, edicao, de, geracao, chave, conjunto, refs)
        total = sum(r["linhas"] for refs in meses.values() for r in refs)
        if anteriores_uf and meses == anteriores_uf["periodos"]:
            regioes[uf] = anteriores[uf]
        else:
            regioes[uf] = dict(total=total, periodos=objeto(dados, dict(schema=2, uf=uf, periodos=meses)))
    resumo = arquivo(dados, dict(schema=2, edicao=edicao.edicao, contexto=ctx, regioes=regioes,
        permissoes=permissoes, total=sum(r["total"] for r in regioes.values())))
    web = files(__package__) / "web"
    padrao = json_canonico(f"^{AVISO.pattern}$")
    recursos = edicao.descritores()
    recursos["identidade.mjs"] = f"export const AVISO = new RegExp({padrao});\n".encode()
    for nome in ("index.html", "catalogo.css", "app.mjs", "dados.mjs", "historico.mjs"):
        recursos[nome] = (web / nome).read_bytes()
    # O analisador HTML reconhece </script> até dentro de uma string JSON.
    seguro = recursos["dataset.jsonld"].replace(b"<", b"\\u003c")
    recursos["index.html"] = recursos["index.html"].replace(b"<!-- dataset -->", seguro)
    for nome, conteudo in recursos.items():
        caminho = destino / nome
        if not caminho.exists() or caminho.read_bytes() != conteudo:
            trocar(caminho, conteudo)
    p = dict(schema=2, base=base, manifesto=manifesto, resumo=resumo,
             gerado_em=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"))
    for caminho in textos.glob("*.json"):
        if caminho.stem not in atuais:
            caminho.unlink()
    trocar(destino / "atual-catalogo.json", json_canonico(p).encode())
    return p
