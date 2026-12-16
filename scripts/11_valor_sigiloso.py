"""Confere, no detalhe da contratação, por que valorTotalEstimado vem <= 1 em
parte do recorte (hipótese: orçamento sigiloso).

Uso: python3 11_valor_sigiloso.py UF-FILTRO
Saída: samples/recorte/<UF-FILTRO>/valor_estimado_baixo.json
"""
import json
import sys
from collections import Counter

import pncp

nome = sys.argv[1]
f = json.loads((pncp.ROOT / "data/recorte" / nome / "filtradas.json").read_text())
baixos = [c for c in f if c.get("valorTotalEstimado") is not None and c["valorTotalEstimado"] <= 1]
outros = [c for c in f if c not in baixos][:10]
linhas = []
for grupo, cs in (("estimado<=1", baixos), ("estimado>1", outros)):
    for c in cs:
        st, d = pncp.get_json(f"{pncp.CONSULTA}/v1/orgaos/{c['orgaoEntidade']['cnpj']}/compras/{c['anoCompra']}/{c['sequencialCompra']}")
        linhas.append({"grupo": grupo, "numeroControlePNCP": c["numeroControlePNCP"], "valorTotalEstimado": c["valorTotalEstimado"],
                       "orcamentoSigilosoDescricao": (d or {}).get("orcamentoSigilosoDescricao"), "usuarioNome": c["usuarioNome"]})
resumo = Counter((l["grupo"], l["orcamentoSigilosoDescricao"]) for l in linhas)
pncp.save(f"samples/recorte/{nome}/valor_estimado_baixo.json",
          {"resumo": {f"{g} | {s}": n for (g, s), n in resumo.items()}, "linhas": linhas})
print(resumo)
