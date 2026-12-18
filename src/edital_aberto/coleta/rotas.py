import datetime as dt
import json
from importlib.resources import files
from zoneinfo import ZoneInfo

from . import pncp

P = pncp.PNCP + "/v1"
MODALIDADES = [m["id"] for m in json.loads((files("edital_aberto.capturas") / "dominios/modalidades.json").read_text())]


def lista(d):
    if isinstance(d, list):
        return d
    return d["data"] if isinstance(d, dict) and isinstance(d.get("data"), list) else []


def paginas(url, params, tamanho=50):
    """Percorre uma resposta paginada; 204 e 404 são ausência de dados."""
    pagina = 1
    while True:
        st, d = pncp.get_json(url, {**params, "pagina": pagina, "tamanhoPagina": tamanho})
        if st in (204, 404) or not d:
            return
        if st != 200:
            raise RuntimeError(f"{url} -> {st}")
        yield from lista(d)
        if d.get("paginasRestantes", 0) <= 0:
            return
        pagina += 1


def tamanho_head(url):
    st, h, _ = pncp.fetch(url, method="HEAD")
    h = {k.lower(): v for k, v in h.items()}
    return int(h["content-length"]) if st == 200 and "content-length" in h else None


def get_lista(url):
    """Lista inteira numa chamada sem parâmetros: assim respondem /historico, /arquivos, /termos e
    /resultados. /resultados ignora pagina e tamanhoPagina e devolve tudo em toda página."""
    st, d = pncp.get_json(url)
    if st in (204, 404):
        return []
    if st != 200:
        raise RuntimeError(f"{url} -> {st}")
    return lista(d)


def get_itens(url, tamanho=500):
    """/itens é a única lista que pagina sem pedir: sem parâmetros devolve só os 10 primeiros."""
    saida, pagina = [], 1
    while True:
        st, d = pncp.get_json(url, {"pagina": pagina, "tamanhoPagina": tamanho})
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
        st = pncp.fetch(url, params, max_retries=1)[0]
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
