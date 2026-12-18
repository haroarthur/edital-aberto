"""Deriva arquivos estáticos de uma edição PNCP verificada, sem rede."""
import argparse
import datetime as dt
import hashlib
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from .edicoes import Edicoes
from .historico import SHA, UFS, exigir, hash_json, json_canonico, ler_json

SITE = Path(__file__).resolve().parents[1] / "catalogo"
LIMITE = 512 * 1024
LINHAS = 500
CAMPOS = ("objeto", "orgao", "municipio", "encerramento", "numero_compra", "elegibilidade", "listada")


def gravar(destino, dados):
    exigir(len(dados) <= LIMITE, "arquivo do catálogo excede 512 KiB")
    sha = hashlib.sha256(dados).hexdigest()
    (destino / f"{sha}.json").write_bytes(dados)
    return {"sha256": sha, "bytes": len(dados)}


def arquivo(destino, valor):
    return gravar(destino, json_canonico(valor).encode())


def detalhe(destino, estado, edicao, aviso, liberadas):
    revisoes = {rev: r for rev, r in estado.iterar("revisao", aviso)}
    compras = sorted((dict(id=rev, observado_em=r["visto_por_ultimo"]) for rev, r in revisoes.items()
                      if r["chave"][0] == "compra"), key=lambda r: (r["observado_em"], r["id"]), reverse=True)
    documentos = {tuple(chave[1:]): r for chave, r in estado.iterar("entidade", aviso) if chave[1] == "documento"}
    paginas, observados, pendentes = [], set(), []
    for (_, _, doc, compra, parte, local), leitura in estado.iterar("pagina", aviso):
        origem = revisoes[doc]
        corrente = documentos[tuple(origem["chave"])]
        status = leitura["estado"]
        chave = (aviso, doc, compra, leitura["conteudo_sha256"])
        observados.add(doc)
        pagina = dict(documento=origem["chave"][-1], revisao_documento=doc, revisao_compra=compra)
        if re.fullmatch(r"(?:página|bloco) [1-9][0-9]*", local):
            pagina["localizador"] = local
        if not corrente["ativo"] or status == "retirada":
            status = "retirada"
        elif corrente["revisao"] != doc:
            status = "substituida"
        elif status == "disponivel":
            if chave not in liberadas:
                status = "retida"
            else:
                dados = liberadas[chave]
                exigir(isinstance(dados.get("texto"), str) and dados["texto"].strip(), "página liberada sem texto")
                pagina.update(parte=parte, localizador=local, fonte=dados["fonte_original"],
                              sha256_original=dados["sha256_original"], leitura=chave[-1])
                pagina["arquivo"] = arquivo(destino, dict(edicao=edicao, aviso=aviso, leitura=chave[-1], texto=dados["texto"]))
        # O caminho interno também pode vir do nome de um arquivo de licitante.
        paginas.append({**pagina, "estado": status})
    for r in documentos.values():
        if r["ativo"] and r["revisao"] not in observados:
            pendentes.append(dict(documento=r["chave"][-1], revisao_documento=r["revisao"]))
    if compras or paginas or pendentes:
        return arquivo(destino, dict(edicao=edicao, aviso=aviso, revisoes=compras, paginas=paginas, pendentes=pendentes))
    return None


def fatias(destino, edicao, linhas):
    inicio = b'{"edicao":"' + edicao.encode() + b'","linhas":['
    buffer, tamanho = [], len(inicio) + 2
    for linha in linhas:
        dados = json_canonico(linha).encode()
        if buffer and (len(buffer) == LINHAS or tamanho + len(dados) + 1 > LIMITE):
            yield {**gravar(destino, inicio + b','.join(buffer) + b']}'), "linhas": len(buffer)}
            buffer, tamanho = [], len(inicio) + 2
        buffer.append(dados)
        tamanho += len(dados) + 1
    if buffer:
        yield {**gravar(destino, inicio + b','.join(buffer) + b']}'), "linhas": len(buffer)}


def projetar(origem, edicao, destino, *, aprovacao=None, base="./"):
    liberadas = {}
    if aprovacao is not None:
        exigir(aprovacao["edicao"] == edicao, "aprovação de páginas aponta para outra edição")
        for p in aprovacao["paginas"]:
            exigir(p.get("origem") == "orgao", "apenas registros liberados de documentos do órgão")
            hashes = tuple(p[k] for k in ("revisao_documento", "revisao_compra", "leitura"))
            exigir(all(SHA.fullmatch(sha) for sha in hashes), "aprovação sem revisão e leitura exatas")
            exigir(hash_json(p["dados"]) == hashes[-1], "conteúdo autorizado difere da leitura registrada")
            liberadas[(p["aviso"], *hashes)] = p["dados"]
    a = Edicoes(origem)
    with a.leitura_verificada(edicao) as (m, estado):
        destino.mkdir()
        dados = destino / "dados"
        dados.mkdir()
        manifesto = gravar(dados, (a.raiz / "manifestos" / f"{edicao}.json").read_bytes())
        exigir(manifesto["sha256"] == edicao, "manifesto mudou durante a leitura")
        contagens, grupos = Counter(), defaultdict(lambda: defaultdict(list))
        for aviso, r in estado.iterar("catalogo"):
            uf = r["uf"] if r["uf"] in UFS else "--"
            data = r["data_publicacao"] or ""
            try:
                mes = dt.date.fromisoformat(data[:10]).isoformat()[:7]
            except ValueError:
                mes = "--"
            contagens[uf] += 1
            linha = {c: r[c] for c in CAMPOS}
            linha.update(id=aviso, uf=uf, publicacao=data, revisao=r["revisao_compra"],
                         detalhes_pendentes=r["detalhes_pendentes"], detalhe=detalhe(dados, estado, edicao, aviso, liberadas))
            grupos[uf][mes].append(linha)
        regioes = {}
        for uf in sorted(UFS | grupos.keys()):
            periodos = {mes: list(fatias(dados, edicao, linhas)) for mes, linhas in sorted(grupos[uf].items())}
            regioes[uf] = {"total": contagens[uf], "periodos": arquivo(dados, dict(edicao=edicao, uf=uf, periodos=periodos)) if periodos else None}
        resumo = arquivo(dados, dict(schema=1, edicao=edicao, regioes=regioes, total=sum(contagens.values())))
        for nome in ("index.html", "catalogo.css", "app.mjs", "dados.mjs"):
            shutil.copyfile(SITE / nome, destino / nome)
        ponteiro = dict(schema=1, base=base, manifesto=manifesto, resumo=resumo,
                        gerado_em=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"))
        (destino / "atual-catalogo.json").write_text(json_canonico(ponteiro), encoding="utf-8")
    return ponteiro


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("origem", type=Path, help="loja Parquet local")
    cli.add_argument("edicao", help="SHA-256 do manifesto fixado")
    cli.add_argument("destino", type=Path, help="diretório novo para o site e arquivos")
    cli.add_argument("--aprovacao", type=Path, help="JSON local das páginas autorizadas para esta edição")
    cli.add_argument("--base", default="./", help="base dos arquivos imutáveis; ./ para ensaio local")
    args = cli.parse_args()
    projetar(args.origem, args.edicao, args.destino, base=args.base,
             aprovacao=ler_json(args.aprovacao.read_bytes()) if args.aprovacao else None)


if __name__ == "__main__":
    main()
