"""Para cada contratação filtrada do recorte: documentos (com HEAD para tamanho),
histórico, atas e contratos ligados.

Uso: python3 04_detalhes.py UF-FILTRO
Saída: data/recorte/<UF-FILTRO>/detalhes.jsonl (uma linha por contratação).
Retoma de onde parou: contratações já gravadas são puladas.
"""
import json
import re
import sys
import pncp

nome = sys.argv[1]
base = pncp.ROOT / "data/recorte" / nome
filtradas = json.loads((base / "filtradas.json").read_text())
saida = base / "detalhes.jsonl"
feitos = set()
if saida.exists():
    feitos = {json.loads(l)["numeroControlePNCP"] for l in saida.open()}
P = pncp.PNCP + "/v1"


def lista(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return data["data"]
    return []


def head(url):
    st, h, _ = pncp.fetch(url, method="HEAD")
    h = {k.lower(): v for k, v in h.items()}
    m = re.search(r'filename="?([^";]+)', h.get("content-disposition", ""))
    return {"status": st, "bytes": int(h["content-length"]) if "content-length" in h else None,
            "arquivo": m.group(1) if m else None, "content_type": h.get("content-type")}


with saida.open("a") as f:
    for i, c in enumerate(filtradas):
        if c["numeroControlePNCP"] in feitos:
            continue
        cnpj, ano, seq = c["orgaoEntidade"]["cnpj"], c["anoCompra"], c["sequencialCompra"]
        compra = f"{P}/orgaos/{cnpj}/compras/{ano}/{seq}"
        st_a, arqs = pncp.get_json(f"{compra}/arquivos")
        docs = []
        for a in lista(arqs):
            docs.append({**a, "_head": head(a["url"])})
        st_h, hist = pncp.get_json(f"{compra}/historico")
        st_at, atas = pncp.get_json(f"{compra}/atas")
        atas_l = lista(atas)
        for ata in atas_l:
            sa = ata["sequencialAta"]
            _, aa = pncp.get_json(f"{compra}/atas/{sa}/arquivos")
            ata["_arquivos"] = [{**x, "_head": head(x["url"])} for x in lista(aa)]
        st_c, cts = pncp.get_json(f"{P}/orgaos/{cnpj}/contratos/contratacao/{ano}/{seq}", {"pagina": 1, "tamanhoPagina": 50})
        cts_l = lista(cts)
        for ct in cts_l:
            _, ca = pncp.get_json(f"{P}/orgaos/{cnpj}/contratos/{ct['anoContrato']}/{ct['sequencialContrato']}/arquivos")
            ct["_arquivos"] = [{**x, "_head": head(x["url"])} for x in lista(ca)]
            _, tt = pncp.get_json(f"{P}/orgaos/{cnpj}/contratos/{ct['anoContrato']}/{ct['sequencialContrato']}/termos")
            ct["_termos"] = lista(tt)
        f.write(json.dumps({"numeroControlePNCP": c["numeroControlePNCP"], "contratacao": c,
                            "status": {"arquivos": st_a, "historico": st_h, "atas": st_at, "contratos": st_c},
                            "arquivos": docs, "historico": lista(hist), "atas": atas_l, "contratos": cts_l},
                           ensure_ascii=False) + "\n")
        f.flush()
        print(i + 1, len(filtradas), c["numeroControlePNCP"], len(docs), len(atas_l), len(cts_l), flush=True)
