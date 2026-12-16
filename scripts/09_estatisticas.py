"""Estatísticas do recorte a partir de detalhes.jsonl: volume, tipos de documento,
tamanhos, histórico (retificações/exclusões), situação, atas e contratos.

Uso: python3 09_estatisticas.py UF-FILTRO
Saída: samples/recorte/<UF-FILTRO>/estatisticas.json
"""
import json
import os
import sys
from collections import Counter

import pncp

nome = sys.argv[1]
linhas = [json.loads(l) for l in (pncp.ROOT / "data/recorte" / nome / "detalhes.jsonl").open()]


def ext(a):
    arq = (a.get("_head") or {}).get("arquivo") or ""
    return os.path.splitext(arq)[1].lower() or "(sem extensão)"


def docs_de(l):
    yield from (("contratacao", a) for a in l["arquivos"])
    for ata in l["atas"]:
        yield from (("ata", a) for a in ata.get("_arquivos", []))
    for ct in l["contratos"]:
        yield from (("contrato", a) for a in ct.get("_arquivos", []))


docs = [(o, a) for l in linhas for o, a in docs_de(l)]
ativos = [(o, a) for o, a in docs if a.get("statusAtivo", True)]
tam = [a["_head"]["bytes"] for _, a in ativos if a["_head"].get("bytes") is not None]
tipo = Counter(a.get("tipoDocumentoNome") for _, a in ativos)
bytes_tipo = Counter()
for _, a in ativos:
    bytes_tipo[a.get("tipoDocumentoNome")] += a["_head"].get("bytes") or 0
por_contratacao = [len(l["arquivos"]) for l in linhas]
hist = [h for l in linhas for h in l["historico"]]
tam_ord = sorted(tam)


def pct(p):
    return tam_ord[min(len(tam_ord) - 1, int(p * len(tam_ord)))] if tam_ord else None


est = {
    "contratacoes": len(linhas),
    "contratacoes_sem_documento": sum(1 for n in por_contratacao if n == 0),
    "documentos_listados": len(docs),
    "documentos_ativos": len(ativos),
    "documentos_inativos": len(docs) - len(ativos),
    "documentos_por_origem": dict(Counter(o for o, _ in ativos)),
    "documentos_por_contratacao": {"media": round(sum(por_contratacao) / len(linhas), 2),
                                   "max": max(por_contratacao), "distribuicao": dict(sorted(Counter(por_contratacao).items()))},
    "tamanho_total_bytes": sum(tam),
    "tamanho_total_GB": round(sum(tam) / 1e9, 3),
    "tamanho_por_doc_bytes": {"mediana": pct(0.5), "p90": pct(0.9), "max": max(tam) if tam else None},
    "tipos_documento": {t: {"n": n, "pct": round(100 * n / len(ativos), 1), "MB": round(bytes_tipo[t] / 1e6, 1)}
                        for t, n in tipo.most_common()},
    "extensoes": dict(Counter(ext(a) for _, a in ativos).most_common()),
    "content_type_head": dict(Counter((a["_head"].get("content_type")) for _, a in ativos)),
    "extensao_por_plataforma_tipo_edital": {f"{u} | {e}": n for (u, e), n in Counter(
        (l["contratacao"]["usuarioNome"], ext(a)) for l in linhas for a in l["arquivos"]
        if a.get("tipoDocumentoNome") == "Edital").most_common()},
    "contratacoes_por_qtd_docs_tipo_edital": dict(sorted(Counter(
        sum(1 for a in l["arquivos"] if a.get("tipoDocumentoNome") == "Edital") for l in linhas).items())),
    "contratacoes_por_plataforma": dict(Counter(l["contratacao"]["usuarioNome"] for l in linhas).most_common()),
    "situacao_contratacao": dict(Counter(l["contratacao"]["situacaoCompraNome"] for l in linhas)),
    "historico_eventos": dict(Counter(f"{h['categoriaLogManutencaoNome']} / {h['tipoLogManutencaoNome']}" for h in hist).most_common()),
    "contratacoes_com_retificacao": sum(1 for l in linhas if any(h["tipoLogManutencaoNome"] == "Retificação" for h in l["historico"])),
    "contratacoes_com_exclusao": sum(1 for l in linhas if any(h["tipoLogManutencaoNome"] == "Exclusão" for h in l["historico"])),
    "historico_com_justificativa": sum(1 for h in hist if h.get("justificativa")),
    "justificativas_exemplo": [h["justificativa"] for h in hist if h.get("justificativa")][:15],
    "contratacoes_com_ata": sum(1 for l in linhas if l["atas"]),
    "atas": sum(len(l["atas"]) for l in linhas),
    "atas_canceladas": sum(1 for l in linhas for a in l["atas"] if a.get("cancelado")),
    "contratacoes_com_contrato": sum(1 for l in linhas if l["contratos"]),
    "contratos": sum(len(l["contratos"]) for l in linhas),
    "contratos_tipo": dict(Counter((c.get("tipoContrato") or {}).get("nome") for l in linhas for c in l["contratos"])),
    "contratos_com_retificacao": sum(1 for l in linhas for c in l["contratos"] if (c.get("numeroRetificacao") or 0) > 0),
    "termos_de_contrato": sum(len(c.get("_termos", [])) for l in linhas for c in l["contratos"]),
    "status_endpoints": {k: dict(Counter(l["status"][k] for l in linhas)) for k in linhas[0]["status"]},
}
pncp.save(f"samples/recorte/{nome}/estatisticas.json", est)
print(json.dumps(est, ensure_ascii=False, indent=1))
pncp.save(f"samples/recorte/{nome}/detalhes_amostra.json",
          [l for l in linhas if l["atas"] or l["contratos"]][:3] + [l for l in linhas if not l["atas"] and not l["contratos"]][:2])
