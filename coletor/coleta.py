"""Coletor de metadados do PNCP: carga inicial e rodada diária D+1 para Parquet.

Uso: python3 coleta.py --saida DIR --estado estado.json [--uf SE] [--modalidade 6,8]
                       [--de AAAAMMDD] [--ate AAAAMMDD] [--processos 4]

Listagem por /contratacoes/atualizacao (publicação sozinha perde retificações), no
ritmo da API de consulta; detalhes de cada contratação mudada em até N processos,
cada um a ~1 req/s em /api/pncp. Sem --de, retoma de `proxima_data` em estado.json.

Quedas do PNCP: pncp.py repete 429, 5xx e falhas de rede por ~6 min. Se ainda assim uma
unidade (uma janela de uma modalidade) falha, uma chamada de teste em cada API decide:
API fora do ar -> a rodada para, com o estado gravado, e a próxima execução agendada
retoma dali; API no ar -> só aquela unidade falha, vai para `pendentes` e é refeita
primeiro na rodada seguinte.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from multiprocessing import Pool
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pncp  # noqa: E402
import esquema as es  # noqa: E402
from armazem import Armazem  # noqa: E402
from lotes import horizonte_propostas  # noqa: E402

P = pncp.PNCP + "/v1"
MODALIDADES = [m["id"] for m in json.loads((pncp.ROOT / "samples/dominios/modalidades.json").read_text())]


def lista(d):
    if isinstance(d, list):
        return d
    return d["data"] if isinstance(d, dict) and isinstance(d.get("data"), list) else []


def paginas(url, params, base=pncp.PNCP, tamanho=50):
    """Percorre uma resposta paginada; 204 e 404 são ausência de dados."""
    pagina = 1
    while True:
        st, d = pncp.get_json(url, {**params, "pagina": pagina, "tamanhoPagina": tamanho}, cache=False)
        if st in (204, 404) or not d:
            return
        if st != 200:
            raise RuntimeError(f"{url} -> {st}")
        yield from lista(d)
        if d.get("paginasRestantes", 0) <= 0:
            return
        pagina += 1


def tamanho_head(url):
    st, h, _ = pncp.fetch(url, method="HEAD", cache=False)
    h = {k.lower(): v for k, v in h.items()}
    return int(h["content-length"]) if st == 200 and "content-length" in h else None


def get_lista(url):
    """Lista inteira numa chamada sem parâmetros: assim respondem /historico, /arquivos, /termos e
    /resultados. /resultados ignora pagina e tamanhoPagina e devolve tudo em toda página."""
    st, d = pncp.get_json(url, cache=False)
    if st in (204, 404):
        return []
    if st != 200:
        raise RuntimeError(f"{url} -> {st}")
    return lista(d)


def get_itens(url, tamanho=500):
    """/itens é a única lista que pagina sem pedir: sem parâmetros devolve só os 10 primeiros."""
    saida, pagina = [], 1
    while True:
        st, d = pncp.get_json(url, {"pagina": pagina, "tamanhoPagina": tamanho}, cache=False)
        if st in (204, 404):
            return saida
        if st != 200:
            raise RuntimeError(f"{url} -> {st}")
        saida += lista(d)
        if len(lista(d)) < tamanho:
            return saida
        pagina += 1


def api_no_ar():
    """Uma chamada barata em cada API: falso se alguma não responde ou responde 429 ou 5xx."""
    ontem = (hoje_brasilia() - dt.timedelta(days=1)).strftime("%Y%m%d")
    testes = [(f"{pncp.CONSULTA}/v1/contratacoes/publicacao", {"dataInicial": ontem, "dataFinal": ontem,
               "codigoModalidadeContratacao": 1, "pagina": 1, "tamanhoPagina": 10}), (f"{pncp.PNCP}/v1/modalidades", None)]
    for url, params in testes:
        st = pncp.fetch(url, params, cache=False, max_retries=1)[0]
        if st == -1 or st == 429 or st >= 500:
            return False
    return True


def hoje_brasilia():
    return dt.datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def docs(url_base, dono, conhecidos):
    """Documentos de um dono; o tamanho por HEAD só é pedido para URLs ainda sem tamanho."""
    saida = []
    for d in get_lista(url_base + "/arquivos"):
        u = d["url"]
        saida.append((dono, d, conhecidos[u] if conhecidos.get(u) is not None else tamanho_head(u)))
    return saida


def detalhar(tarefa):
    """Roda em processo filho: baixa o que pertence a uma contratação. Sem `completo`, só /historico e
    /arquivos: é a recoleta diária de uma aberta cujo payload não mudou."""
    c, conhecidos, completo = tarefa
    cnpj, ano, seq = c["orgaoEntidade"]["cnpj"], c["anoCompra"], c["sequencialCompra"]
    compra = f"{P}/orgaos/{cnpj}/compras/{ano}/{seq}"
    r = {"c": c, "completo": completo, "historico": get_lista(compra + "/historico"),
         "docs": docs(compra, "contratacao", conhecidos)}
    if not completo:
        return r
    r.update(itens=get_itens(compra + "/itens"), resultados=[], atas=[], contratos=[])
    for i in r["itens"]:
        if i.get("temResultado"):
            r["resultados"] += get_lista(f"{compra}/itens/{i['numeroItem']}/resultados")
    for a in paginas(compra + "/atas", {}):
        r["atas"].append(a)
        r["docs"] += docs(f"{compra}/atas/{a['sequencialAta']}", f"ata:{a['sequencialAta']}", conhecidos)
    for ct in paginas(f"{P}/orgaos/{cnpj}/contratos/contratacao/{ano}/{seq}", {}):
        base = f"{P}/orgaos/{cnpj}/contratos/{ct['anoContrato']}/{ct['sequencialContrato']}"
        dono = f"contrato:{ct['anoContrato']}/{ct['sequencialContrato']}"
        termos = get_lista(base + "/termos")
        r["contratos"].append((ct, termos))
        r["docs"] += docs(base, dono, conhecidos)
        for t in termos:
            r["docs"] += docs(f"{base}/termos/{t['sequencialTermoContrato']}", f"termo:{dono[9:]}/{t['sequencialTermoContrato']}", conhecidos)
    return r


def listar(rota, params, modalidades, uf):
    achados = {}
    for m in modalidades:
        p = {**params, "codigoModalidadeContratacao": m}
        if uf:
            p["uf"] = uf
        for c in paginas(f"{pncp.CONSULTA}/v1/contratacoes/{rota}", p):
            achados[c["numeroControlePNCP"]] = c
    return achados


def janelas(de, ate, dias=7):
    ini = dt.datetime.strptime(de, "%Y%m%d").date()
    fim = dt.datetime.strptime(ate, "%Y%m%d").date()
    while ini <= fim:
        f = min(ini + dt.timedelta(days=dias - 1), fim)
        yield ini.strftime("%Y%m%d"), f.strftime("%Y%m%d")
        ini = f + dt.timedelta(days=1)


def aplicar(armazem, r, aberta, agora):
    """Grava o resultado da coleta de uma contratação; só o que difere do que já existe.
    `aberta` None mantém o valor gravado: só a listagem de /proposta decide se está aberta."""
    c = r["c"]
    nc, m = c["numeroControlePNCP"], es.mes(c.get("dataPublicacaoPncp"))
    antiga = armazem.existente("contratacao", m, (nc,))
    if aberta is None:
        aberta = bool(antiga and antiga["aberta"])
    nova = es.linha_contratacao(c, aberta, agora)
    if antiga and antiga["payload_sha256"] == nova["payload_sha256"]:
        nova["coletado_em"] = antiga["coletado_em"]
    armazem.gravar("contratacao", m, [nova])
    armazem.gravar("contratacao_versao", m, [es.linha_versao(c, nova["coletado_em"])])
    armazem.trocar("evento_historico", m, nc, [es.linha_evento(nc, i, e) for i, e in enumerate(
        sorted(r["historico"], key=lambda e: (e.get("logManutencaoDataInclusao") or "", dumps(e))))])
    mesclar_documentos(armazem, m, nc, r["docs"], agora, None if r["completo"] else {"contratacao"})
    if not r["completo"]:
        return
    armazem.trocar("item", m, nc, [es.linha_item(nc, i) for i in r["itens"]])
    armazem.trocar("resultado", m, nc, [es.linha_resultado(nc, x) for x in r["resultados"]])
    armazem.trocar("ata", m, nc, [es.linha_ata(nc, a) for a in r["atas"]])
    armazem.trocar("contrato", m, nc, [es.linha_contrato(nc, ct, ts) for ct, ts in r["contratos"]])
    armazem.trocar("termo", m, nc, [es.linha_termo(nc, ct["numeroControlePNCP"], t) for ct, ts in r["contratos"] for t in ts])


def dumps(o):
    return es.dump(o)


def mesclar_documentos(armazem, m, nc, vistos, agora, donos=None):
    """Documento que some de /arquivos vira inativo com sumiu_em; nunca é apagado.
    `donos` limita a comparação aos donos cujos /arquivos foram consultados agora."""
    existentes = {(l["dono"], l["sequencial"]): l for l in armazem.linhas("documento", m, nc)
                  if donos is None or l["dono"] in donos}
    novas, agora_vistos = [], set()
    for dono, d, tamanho in vistos:
        nova = es.linha_documento(nc, dono, d, tamanho, agora)
        antiga = existentes.get((dono, nova["sequencial"]))
        agora_vistos.add((dono, nova["sequencial"]))
        if antiga:
            nova["visto_em"] = antiga["visto_em"] if antiga["ativo"] else agora
        novas.append(nova)
    for k, antiga in existentes.items():
        if k not in agora_vistos:
            novas.append({**antiga, "ativo": False, "sumiu_em": antiga["sumiu_em"] or agora})
    armazem.gravar("documento", m, novas)


def conhecidos_do_mes(armazem, m, nc):
    return {l["url"]: l["tamanho"] for l in armazem.linhas("documento", m, nc)}


class ApiFora(Exception):
    pass


def plano(a):
    """O que falta: (estado, de, ate, abertas_feitas, em_dia). Não chama a API."""
    estado = json.loads(Path(a.estado).read_text()) if Path(a.estado).exists() else {}
    ate = a.ate or (hoje_brasilia() - dt.timedelta(days=1)).strftime("%Y%m%d")
    de = a.de or estado.get("proxima_data") or ate
    abertas_feitas = not a.abertas or estado.get("abertas_ate") == ate
    return estado, de, ate, abertas_feitas, de > ate and not estado.get("pendentes") and abertas_feitas


def rodada(a, agora=None):
    agora = agora or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    estado_arq = Path(a.estado)
    estado, de, ate, abertas_feitas, em_dia = plano(a)
    if em_dia:
        return {**estado, "situacao": "em dia"}
    modalidades = [int(x) for x in a.modalidade.split(",")] if a.modalidade else MODALIDADES
    pendentes = [tuple(u) for u in estado.get("pendentes", [])]
    armazem = Armazem(a.saida)
    totais = {"listadas": 0, "detalhadas": 0}

    def gravar_estado(**mudancas):
        estado.update(mudancas, ultima_rodada=agora, pendentes=[list(u) for u in pendentes])
        estado_arq.write_text(json.dumps(estado, indent=1, sort_keys=True) + "\n")

    def processar(listadas, abertas):
        """`abertas`: a listagem é a de /proposta; recoleta todas (as sem mudança só em /historico e
        /arquivos) e marca aberta. Senão, detalha só as novas ou com payload mudado."""
        tarefas = []
        for n, c in listadas.items():
            m = es.mes(c.get("dataPublicacaoPncp"))
            antiga = armazem.existente("contratacao", m, (n,))
            mudou = not antiga or antiga["payload_sha256"] != es.sha256(c)
            if mudou or abertas:
                tarefas.append((c, conhecidos_do_mes(armazem, m, n), mudou))
        with Pool(max(1, min(a.processos, 4))) as pool:
            for r in pool.imap_unordered(detalhar, tarefas):
                aplicar(armazem, r, True if abertas else None, agora)
        totais["listadas"] += len(listadas)
        totais["detalhadas"] += len(tarefas)
        armazem.salvar()

    def unidade(rota, ini, fim, m):
        """Uma janela de uma modalidade. Repetir é seguro: o hash pula o que não mudou."""
        try:
            if rota == "proposta":
                achadas = listar("proposta", {"dataFinal": horizonte_propostas(hoje_brasilia())}, [m], a.uf)
                processar(achadas, True)
                armazem.fechar_abertas(m, a.uf, set(achadas))
                armazem.salvar()
            else:
                processar(listar(rota, {"dataInicial": ini, "dataFinal": fim}, [m], a.uf), False)
            return True
        except RuntimeError as e:
            armazem.salvar()
            if not api_no_ar():
                raise ApiFora(str(e)) from e
            print(f"unidade pendente {(rota, ini, fim, m)}: {e}", file=sys.stderr, flush=True)
            return False

    try:
        pendentes = [u for u in pendentes if not unidade(*u)]
        # Carga inicial por publicação: /atualizacao de dias antigos estoura o tempo do servidor (500 em ~50 s).
        for ini, fim in janelas(de, ate):
            pendentes += [u for u in ((a.rota, ini, fim, m) for m in modalidades) if not unidade(*u)]
            proxima = dt.datetime.strptime(fim, "%Y%m%d").date() + dt.timedelta(days=1)
            gravar_estado(proxima_data=proxima.strftime("%Y%m%d"))
        if not abertas_feitas:
            pendentes += [u for u in (("proposta", None, None, m) for m in modalidades) if not unidade(*u)]
            gravar_estado(abertas_ate=ate)
        situacao = "concluida"
    except ApiFora as e:
        situacao = f"parada: PNCP fora do ar ({e}); a próxima execução retoma"
        print(situacao, file=sys.stderr, flush=True)
    gravar_estado(proxima_data=estado.get("proxima_data", de), arquivos_gravados=len(armazem.gravados), **totais)
    return {**estado, "situacao": situacao}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida", required=True)
    p.add_argument("--estado", required=True)
    p.add_argument("--uf")
    p.add_argument("--modalidade", help="ids separados por vírgula; padrão: as 20")
    p.add_argument("--de")
    p.add_argument("--ate")
    p.add_argument("--rota", choices=["atualizacao", "publicacao"], default="atualizacao",
                   help="publicacao só para a carga inicial")
    p.add_argument("--processos", type=int, default=4)
    p.add_argument("--sem-abertas", dest="abertas", action="store_false")
    p.add_argument("--verificar", action="store_true",
                   help="só diz se há trabalho (rodar=true|false), sem chamar a API; vai para $GITHUB_OUTPUT")
    a = p.parse_args()
    for v in (a.de, a.ate):
        if v and not re.fullmatch(r"\d{8}", v):
            p.error("datas no formato AAAAMMDD")
    if a.verificar:
        linha = f"rodar={'false' if plano(a)[4] else 'true'}"
        print(linha)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(linha + "\n")
        return
    print(json.dumps(rodada(a), indent=1))


if __name__ == "__main__":
    main()
