"""Verifica se a paginação da API de consulta é estável: lê a mesma consulta
duas vezes, página a página, e compara os IDs recebidos com totalRegistros."""
import pncp

P = {"dataInicial": "20260916", "dataFinal": "20260930", "codigoModalidadeContratacao": 6, "uf": "SE", "tamanhoPagina": 50}
rodadas = []
for r in range(2):
    ids, total, pagina = [], None, 1
    while True:
        st, d = pncp.get_json(f"{pncp.CONSULTA}/v1/contratacoes/publicacao", {**P, "pagina": pagina}, cache=False)
        if st != 200 or not d or not d.get("data"):
            break
        total = d["totalRegistros"]
        ids += [c["numeroControlePNCP"] for c in d["data"]]
        if d["paginasRestantes"] == 0:
            break
        pagina += 1
    rodadas.append(ids)
    print(f"rodada {r + 1}: totalRegistros={total} recebidos={len(ids)} unicos={len(set(ids))} repetidos={len(ids) - len(set(ids))}")
a, b = rodadas
print("mesma ordem:", a == b, "| mesmo conjunto:", set(a) == set(b),
      "| uniao:", len(set(a) | set(b)))
pncp.save("samples/limites/paginacao.json", {"params": P, "rodada1": a, "rodada2": b})
