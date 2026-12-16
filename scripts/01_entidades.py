"""Percorre todas as entidades ligadas a uma contratação e salva os JSONs.

Uso: python3 01_entidades.py CNPJ ANO SEQUENCIAL
Saída: samples/entidades/<cnpj>-<ano>-<seq>/*.json
O exemplo padrão foi escolhido por ter itens, resultados, ata e contratos.
"""
import sys
import pncp

cnpj, ano, seq = (sys.argv[1:4] if len(sys.argv) == 4 else ("11270608000152", "2026", "7"))
out = f"samples/entidades/{cnpj}-{ano}-{seq}"
P = pncp.PNCP + "/v1"
compra = f"{P}/orgaos/{cnpj}/compras/{ano}/{seq}"
PAG = {"pagina": 1, "tamanhoPagina": 50}
resumo = []


def pega(nome, url, params=None):
    st, data = pncp.get_json(url, params)
    pncp.save(f"{out}/{nome}.json", {"_url": url, "_params": params, "_status": st, "data": data})
    n = len(data) if isinstance(data, list) else (len(data.get("data", [])) if isinstance(data, dict) and "data" in data else (1 if data else 0))
    resumo.append((nome, st, n))
    return data


def lista(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return data["data"]
    return []


# /api/pncp/.../compras/{ano}/{seq} responde 301 apontando para a API de consulta.
pega("contratacao_endpoint_pncp_301", compra)
c = pega("contratacao", f"{pncp.CONSULTA}/v1/orgaos/{cnpj}/compras/{ano}/{seq}")
pega("orgao", f"{P}/orgaos/{cnpj}")
if c and c.get("unidadeOrgao"):
    pega("unidade", f"{P}/orgaos/{cnpj}/unidades/{c['unidadeOrgao']['codigoUnidade']}")
pega("contratacao_historico", f"{compra}/historico")
pega("contratacao_arquivos", f"{compra}/arquivos")
pega("contratacao_fonte_orcamentaria", f"{compra}/fonte-orcamentaria")
itens = lista(pega("itens", f"{compra}/itens", PAG))
for it in itens[:3]:
    n = it["numeroItem"]
    if it.get("temResultado"):
        pega(f"item_{n}_resultados", f"{compra}/itens/{n}/resultados")
atas = lista(pega("atas", f"{compra}/atas"))
for ata in atas[:2]:
    sa = ata.get("sequencialAta") or ata.get("numeroControlePNCPAta", "").split("-")[-1].split("/")[0]
    base = f"{compra}/atas/{int(sa)}"
    pega(f"ata_{int(sa)}", base)
    pega(f"ata_{int(sa)}_arquivos", f"{base}/arquivos")
    pega(f"ata_{int(sa)}_historico", f"{base}/historico")
    pega(f"ata_{int(sa)}_contratos", f"{base}/contratos", PAG)
contratos = lista(pega("contratos_da_contratacao", f"{P}/orgaos/{cnpj}/contratos/contratacao/{ano}/{seq}", PAG))
for ct in contratos[:2]:
    a, s = ct["anoContrato"], ct["sequencialContrato"]
    cb = f"{P}/orgaos/{cnpj}/contratos/{a}/{s}"
    pega(f"contrato_{a}_{s}", cb)
    pega(f"contrato_{a}_{s}_arquivos", f"{cb}/arquivos")
    pega(f"contrato_{a}_{s}_historico", f"{cb}/historico")
    pega(f"contrato_{a}_{s}_termos", f"{cb}/termos")
    pega(f"contrato_{a}_{s}_empenhos", f"{cb}/empenhos")

for r in resumo:
    print(*r)
