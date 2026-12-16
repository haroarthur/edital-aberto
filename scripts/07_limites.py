"""Testes pontuais de comportamento da API (sem cache), para a seção de limitações.

Cada teste grava a resposta bruta em samples/limites/<nome>.json.
"""
import json
import time
import pncp

C = f"{pncp.CONSULTA}/v1/contratacoes/publicacao"
BASE = {"dataInicial": "20261201", "dataFinal": "20261205", "codigoModalidadeContratacao": 6, "uf": "SE", "pagina": 1}
TESTES = {
    "tamanhoPagina_51": (C, {**BASE, "tamanhoPagina": 51}),
    "tamanhoPagina_500": (C, {**BASE, "tamanhoPagina": 500}),
    "tamanhoPagina_5": (C, {**BASE, "tamanhoPagina": 5}),
    "sem_modalidade": (C, {k: v for k, v in BASE.items() if k != "codigoModalidadeContratacao"}),
    "periodo_400_dias": (C, {**BASE, "dataInicial": "20251101", "dataFinal": "20261205"}),
    "periodo_366_dias": (C, {**BASE, "dataInicial": "20251204", "dataFinal": "20261205"}),
    "data_formato_iso": (C, {**BASE, "dataInicial": "2026-12-01"}),
    "pagina_alem_do_fim": (C, {**BASE, "pagina": 999, "tamanhoPagina": 50}),
    "contratos_por_data_sem_uf": (f"{pncp.CONSULTA}/v1/contratos", {"dataInicial": "20261201", "dataFinal": "20261201", "pagina": 1, "tamanhoPagina": 10}),
    "contratos_por_data_tamanho_500": (f"{pncp.CONSULTA}/v1/contratos", {"dataInicial": "20261201", "dataFinal": "20261201", "pagina": 1, "tamanhoPagina": 500}),
    "atas_por_vigencia": (f"{pncp.CONSULTA}/v1/atas", {"dataInicial": "20261201", "dataFinal": "20261201", "pagina": 1, "tamanhoPagina": 10}),
    "contratos_da_contratacao_sem_paginacao": (f"{pncp.PNCP}/v1/orgaos/11270608000152/contratos/contratacao/2026/7", None),
    "compra_inexistente": (f"{pncp.CONSULTA}/v1/orgaos/11270608000152/compras/2026/99999", None),
}
for nome, (url, params) in TESTES.items():
    t0 = time.monotonic()
    st, h, body = pncp.fetch(url, params, cache=False)
    try:
        data = json.loads(body)
    except ValueError:
        data = body[:400].decode("utf-8", "replace")
    resumo = data
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        resumo = {**{k: v for k, v in data.items() if k != "data"}, "len(data)": len(data["data"]),
                  "primeiro": data["data"][0] if data["data"] else None}
    pncp.save(f"samples/limites/{nome}.json", {"url": url, "params": params, "status": st,
                                               "segundos": round(time.monotonic() - t0, 2), "resposta": resumo})
    print(nome, st, json.dumps(resumo, ensure_ascii=False)[:250])
