"""Salva exemplos reais de eventos posteriores à publicação: revogação,
suspensão, documento excluído, termos de contrato (aditivo/apostilamento) e ata.

Uso: python3 10_eventos.py UF-FILTRO
Saída: samples/eventos/*.json
"""
import json
import sys

import pncp

nome = sys.argv[1]
L = [json.loads(l) for l in (pncp.ROOT / "data/recorte" / nome / "detalhes.jsonl").open()]
P = pncp.PNCP + "/v1"


def sem_head(xs):
    return [{k: v for k, v in x.items() if k != "_head"} for x in xs]


def contratacao(l):
    return {"contratacao": l["contratacao"], "historico": l["historico"], "arquivos": sem_head(l["arquivos"])}


for situacao in ("Revogada", "Suspensa"):
    l = next((l for l in L if l["contratacao"]["situacaoCompraNome"] == situacao), None)
    if l:
        pncp.save(f"samples/eventos/contratacao_{situacao.lower()}.json", contratacao(l))

for l in L:
    ex = next((h for h in l["historico"] if h["tipoLogManutencaoNome"] == "Exclusão"), None)
    if ex:
        c = l["contratacao"]
        url = f"{P}/orgaos/{c['orgaoEntidade']['cnpj']}/compras/{c['anoCompra']}/{c['sequencialCompra']}/arquivos/excluidos/{ex['documentoSequencial']}"
        st, h, _ = pncp.fetch(url, method="HEAD")
        st_ativo, _, _ = pncp.fetch(url.replace("/excluidos", ""), method="HEAD")
        pncp.save("samples/eventos/documento_excluido.json", {
            "evento_historico": ex, "arquivos_ativos_listados": [a["sequencialDocumento"] for a in l["arquivos"]],
            "HEAD_arquivos_excluidos": {"url": url, "status": st, "headers": {k: v for k, v in h.items() if k.lower().startswith("content")}},
            "HEAD_mesmo_documento_como_ativo": st_ativo})
        break

for l in L:
    ct = next((c for c in l["contratos"] if len(c.get("_termos", [])) >= 3), None)
    if ct:
        cb = f"{P}/orgaos/{ct['orgaoEntidade']['cnpj']}/contratos/{ct['anoContrato']}/{ct['sequencialContrato']}"
        termos = ct["_termos"]
        _, arq = pncp.get_json(f"{cb}/termos/{termos[0]['sequencialTermoContrato']}/arquivos")
        _, hist = pncp.get_json(f"{cb}/historico")
        pncp.save("samples/eventos/contrato_com_termos.json", {
            "contratacao_numeroControlePNCP": l["numeroControlePNCP"],
            "contratacao_dataPublicacaoPncp": l["contratacao"]["dataPublicacaoPncp"],
            "contrato": {k: v for k, v in ct.items() if not k.startswith("_")}, "termos": termos,
            "arquivos_do_primeiro_termo": arq, "contrato_arquivos": sem_head(ct["_arquivos"]), "contrato_historico": hist})
        break

l = next(l for l in L if l["atas"])
c = l["contratacao"]
ata = l["atas"][0]
cb = f"{P}/orgaos/{c['orgaoEntidade']['cnpj']}/compras/{c['anoCompra']}/{c['sequencialCompra']}/atas/{ata['sequencialAta']}"
_, hist = pncp.get_json(f"{cb}/historico")
_, cts = pncp.get_json(f"{cb}/contratos", {"pagina": 1, "tamanhoPagina": 10})
pncp.save("samples/eventos/ata_registro_precos.json", {"contratacao_numeroControlePNCP": l["numeroControlePNCP"],
                                                        "ata": {k: v for k, v in ata.items() if k != "_arquivos"},
                                                        "arquivos": sem_head(ata["_arquivos"]), "historico": hist,
                                                        "contratos_da_ata": cts})
print("ok")
