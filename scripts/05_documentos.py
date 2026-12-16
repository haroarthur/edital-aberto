"""Baixa uma amostra de documentos do recorte e mede: formato, páginas,
texto nativo x escaneado e presença de tabelas.

Uso: python3 05_documentos.py UF-FILTRO [N=20] [SEMENTE=7]
Requer pymupdf (scripts/requirements.txt).
Saída: samples/documentos/<arquivos baixados> e samples/documentos/analise.json.

Critérios por página (heurísticos, documentados em docs/data-discovery.md):
- nativa: >= 100 caracteres de texto e imagens cobrindo < 50% da página
- escaneada sem OCR: < 100 caracteres e imagens cobrindo >= 50%
- escaneada com OCR: >= 100 caracteres e imagens cobrindo >= 50%
- vazia/outra: o resto
Tabelas: pymupdf Page.find_tables() (detecta tabelas com linhas desenhadas).
"""
import io
import json
import random
import sys
import zipfile
from collections import Counter, defaultdict

import pymupdf

import pncp

nome = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 20
random.seed(int(sys.argv[3]) if len(sys.argv) > 3 else 7)
DEST = pncp.ROOT / "samples/documentos"
MAX_PAGINAS_TABELA = 60


def formato(b):
    if b[:4] == b"%PDF":
        return "pdf"
    if b[:2] == b"PK":
        return "zip"
    if b[:4] == b"Rar!":
        return "rar"
    if b[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if b[:4] == b"\xd0\xcf\x11\xe0":
        return "ole (doc/xls)"
    if b[:5] == b"{\\rtf":
        return "rtf"
    if b[:3] == b"\xff\xd8\xff" or b[:8] == b"\x89PNG\r\n\x1a\n":
        return "imagem"
    return "desconhecido"


def pagina(p, tabelas):
    area = abs(p.rect) or 1
    img = 0.0
    for info in p.get_image_info():
        r = pymupdf.Rect(info["bbox"]) & p.rect
        img += abs(r)
    cobertura = min(img / area, 1.0)
    chars = len(p.get_text().strip())
    if chars >= 100 and cobertura < 0.5:
        cls = "nativa"
    elif chars < 100 and cobertura >= 0.5:
        cls = "escaneada_sem_ocr"
    elif chars >= 100:
        cls = "escaneada_com_ocr"
    else:
        cls = "vazia_ou_outra"
    nt = len(p.find_tables().tables) if tabelas else None
    return cls, chars, nt


def analisa_pdf(b):
    try:
        d = pymupdf.open(stream=b, filetype="pdf")
    except Exception as e:
        return {"erro": str(e)}
    classes, chars, tabs = Counter(), 0, 0
    for i, p in enumerate(d):
        cls, c, nt = pagina(p, i < MAX_PAGINAS_TABELA)
        classes[cls] += 1
        chars += c
        tabs += nt or 0
    paginas = d.page_count
    dominante = classes.most_common(1)[0][0] if classes else None
    return {"paginas": paginas, "classes_paginas": dict(classes), "classe_dominante": dominante,
            "caracteres": chars, "tabelas_detectadas": tabs,
            "paginas_com_tabela_verificadas": min(paginas, MAX_PAGINAS_TABELA)}


def analisa(b):
    f = formato(b)
    r = {"formato": f, "bytes": len(b)}
    if f == "pdf":
        r.update(analisa_pdf(b))
    elif f == "zip":
        z = zipfile.ZipFile(io.BytesIO(b))
        nomes = z.namelist()
        if "[Content_Types].xml" in nomes:
            r["formato"] = next((o for pre, o in (("word/", "docx"), ("xl/", "xlsx/xlsm"), ("ppt/", "pptx")) if any(n.startswith(pre) for n in nomes)), "ooxml")
            return r
        membros = []
        for m in z.infolist():
            if m.is_dir():
                continue
            mb = z.read(m)
            sub = analisa(mb) if formato(mb) in ("pdf", "zip") else {"formato": formato(mb), "bytes": len(mb)}
            membros.append({"nome": m.filename, **sub})
        r["membros"] = membros
    return r


linhas = [json.loads(l) for l in (pncp.ROOT / "data/recorte" / nome / "detalhes.jsonl").open()]
docs = []
for l in linhas:
    for a in l["arquivos"]:
        docs.append({"origem": "contratacao", "numeroControlePNCP": l["numeroControlePNCP"], **a})
    for ata in l["atas"]:
        for a in ata.get("_arquivos", []):
            docs.append({"origem": "ata", "numeroControlePNCP": ata.get("numeroControlePNCPAta") or ata.get("numeroControlePNCP"), **a})
    for ct in l["contratos"]:
        for a in ct.get("_arquivos", []):
            docs.append({"origem": "contrato", "numeroControlePNCP": ct.get("numeroControlePNCP"), **a})

por_tipo = defaultdict(list)
for d in docs:
    if d.get("statusAtivo", True):
        por_tipo[d.get("tipoDocumentoNome") or d.get("tipoDocumentoDescricao")].append(d)
total = sum(len(v) for v in por_tipo.values())
# Uma vaga por tipo presente, o resto proporcional ao volume de cada tipo.
cotas = {t: 1 for t in por_tipo}
restante = N - len(cotas)
for t, v in sorted(por_tipo.items(), key=lambda x: -len(x[1])):
    extra = round(restante * len(v) / total)
    cotas[t] += extra
amostra = []
for t, v in por_tipo.items():
    amostra += random.sample(v, min(cotas[t], len(v)))
amostra = amostra[:max(N, len(por_tipo))]

DEST.mkdir(parents=True, exist_ok=True)
resultado = []
for d in amostra:
    st, h, b = pncp.fetch(d["url"])
    arquivo = d["_head"].get("arquivo") or f"doc_{d['sequencialDocumento']}"
    nome_local = f"{d['numeroControlePNCP'].replace('/', '_')}__{d['sequencialDocumento']}__{arquivo}"
    (DEST / nome_local).write_bytes(b)
    r = {"arquivo_local": nome_local, "origem": d["origem"], "tipo": d.get("tipoDocumentoNome"),
         "titulo": d.get("titulo"), "url": d["url"], "status_download": st, **analisa(b)}
    resultado.append(r)
    print(json.dumps({k: r.get(k) for k in ("tipo", "formato", "bytes", "paginas", "classe_dominante", "tabelas_detectadas")}, ensure_ascii=False), flush=True)


def pdfs(r, dentro_de_zip=False):
    if r.get("formato") == "pdf" and "paginas" in r:
        yield r, dentro_de_zip
    for m in r.get("membros", []):
        yield from pdfs(m, True)


todos = [(x, z) for r in resultado for x, z in pdfs(r)]
classes = Counter()
for x, _ in todos:
    classes.update(x["classes_paginas"])
resumo = {
    "documentos": len(resultado),
    "formatos_baixados": dict(Counter(r["formato"] for r in resultado)),
    "bytes_baixados": sum(r["bytes"] for r in resultado),
    "pdfs_analisados_incluindo_dentro_de_zip": len(todos),
    "pdfs_dentro_de_zip": sum(1 for _, z in todos if z),
    "formatos_dentro_de_zip": dict(Counter(m["formato"] for r in resultado for m in r.get("membros", []))),
    "pdf_por_classe_dominante": dict(Counter(x["classe_dominante"] for x, _ in todos)),
    "paginas_por_classe": dict(classes),
    "paginas_total": sum(x["paginas"] for x, _ in todos),
    "paginas_por_pdf": sorted(x["paginas"] for x, _ in todos),
    "pdfs_com_tabela_detectada": sum(1 for x, _ in todos if x["tabelas_detectadas"]),
    "tabelas_detectadas_total": sum(x["tabelas_detectadas"] for x, _ in todos),
}
pncp.save("samples/documentos/analise.json", {"criterios": __doc__, "resumo": resumo, "documentos": resultado})
print(json.dumps(resumo, ensure_ascii=False, indent=1))
