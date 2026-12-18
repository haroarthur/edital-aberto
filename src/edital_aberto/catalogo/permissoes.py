"""A autorização pertence à edição, nunca ao objeto reutilizável do aviso."""
from itertools import groupby

from ..dossie import dossie
from ..historico import SHA, exigir, hash_json
from .objetos import arquivo, fatias, ler


def liberar(edicao, aprovacao, dados, textos):
    if aprovacao is None:
        return [], set()
    exigir(aprovacao["edicao"] == edicao.edicao, "aprovação de páginas aponta para outra edição")
    atuais = set()

    def paginas():
        for aviso, grupo in groupby(sorted(aprovacao["paginas"], key=lambda p: p["aviso"]), lambda p: p["aviso"]):
            leituras = {(p["revisao_documento"], p["revisao_compra"], p["leitura"]): p
                        for p in dossie(aviso, edicao)["dossie"]["paginas"]}
            for p in grupo:
                exigir(p.get("origem") == "orgao", "apenas registros liberados de documentos do órgão")
                chave = (p["revisao_documento"], p["revisao_compra"], p["leitura"])
                exigir(all(SHA.fullmatch(sha) for sha in chave), "aprovação sem revisão e leitura exatas")
                exigir(hash_json(p["dados"]) == chave[-1], "conteúdo autorizado difere da leitura registrada")
                leitura = leituras.pop(chave, None)
                if not leitura:
                    exigir(any(k[:2] == chave[:2] for k in leituras), "autorização de outro documento ou compra")
                    continue
                if leitura["estado"] != "disponivel":
                    continue
                texto = p["dados"]["texto"]
                exigir(isinstance(texto, str) and texto.strip(), "página liberada sem texto")
                identidade = dict(aviso=aviso, revisao_documento=chave[0], revisao_compra=chave[1], leitura=chave[2])
                ref = arquivo(textos, dict(edicao=edicao.edicao, **identidade, texto=texto))
                atuais.add(ref["sha256"])
                yield dict(**identidade, arquivo=ref, parte=p["dados"]["parte"], localizador=p["dados"]["localizador"],
                           fonte=p["dados"]["fonte_original"], sha256_original=p["dados"]["sha256_original"])

    refs = []
    for ref in fatias(dados, dict(edicao=edicao.edicao), paginas()):
        linhas = ler(dados, ref)["linhas"]
        refs.append(dict(ref, inicio=linhas[0]["aviso"], fim=linhas[-1]["aviso"]))
    return refs, atuais
