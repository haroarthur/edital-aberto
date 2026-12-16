"""Mede o preenchimento de cada campo estruturado.

Uso: python3 06_campos.py UF-FILTRO [N_ITENS=30]
- contratações: todas as do recorte (UF inteira, antes do filtro de objeto)
- itens e resultados: N contratações filtradas (amostra com semente fixa)
- documentos, atas e contratos: lidos de detalhes.jsonl
Saída: samples/recorte/<UF-FILTRO>/campos.json
"""
import json
import random
import sys
from collections import Counter

import pncp

nome = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 30
base = pncp.ROOT / "data/recorte" / nome


def vazio(v):
    return v is None or v == "" or v == [] or v == {}


def preenchimento(registros):
    cont, exemplos = Counter(), {}
    for r in registros:
        for k, v in r.items():
            if k.startswith("_"):
                continue
            if not vazio(v):
                cont[k] += 1
                exemplos.setdefault(k, v)
    campos = sorted({k for r in registros for k in r if not k.startswith("_")})
    n = len(registros) or 1
    return {"n": len(registros), "campos": {k: {"preenchido_pct": round(100 * cont[k] / n, 1),
                                                "exemplo": exemplos.get(k)} for k in campos}}


contratacoes = json.loads((base / "contratacoes.json").read_text())
filtradas = json.loads((base / "filtradas.json").read_text())
detalhes = [json.loads(l) for l in (base / "detalhes.jsonl").open()] if (base / "detalhes.jsonl").exists() else []

random.seed(5)
itens, resultados, itens_por_contratacao = [], [], Counter()
for c in random.sample(filtradas, min(N, len(filtradas))):
    url = f"{pncp.PNCP}/v1/orgaos/{c['orgaoEntidade']['cnpj']}/compras/{c['anoCompra']}/{c['sequencialCompra']}/itens"
    st, d = pncp.get_json(url, {"pagina": 1, "tamanhoPagina": 50})
    itens_por_contratacao[len(d) if isinstance(d, list) else 0] += 1
    for it in d if isinstance(d, list) else []:
        itens.append(it)
        if it.get("temResultado") and len(resultados) < 60:
            _, r = pncp.get_json(f"{url}/{it['numeroItem']}/resultados")
            resultados += r if isinstance(r, list) else []

out = {
    "itens_por_contratacao_amostra": dict(sorted(itens_por_contratacao.items())),
    "contratacoes_uf": preenchimento(contratacoes),
    "itens_amostra": preenchimento(itens),
    "resultados_amostra": preenchimento(resultados),
    "documentos": preenchimento([a for d in detalhes for a in d["arquivos"]]),
    "atas": preenchimento([a for d in detalhes for a in d["atas"]]),
    "contratos": preenchimento([c for d in detalhes for c in d["contratos"]]),
    "historico": preenchimento([h for d in detalhes for h in d["historico"]]),
}
pncp.save(f"samples/recorte/{nome}/campos.json", out)
for k, v in out.items():
    print(k, v if "n" not in v else f'{v["n"]} registros, {len(v["campos"])} campos')
