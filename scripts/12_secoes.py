"""Procura, no texto extraído dos PDFs da amostra (inclusive dentro de zip),
seções típicas de edital e títulos numerados. Só mede presença; não divide nada.

Uso: python3 12_secoes.py
Saída: samples/documentos/secoes.json
"""
import io
import json
import re
import zipfile

import pymupdf

import pncp

DOCS = pncp.ROOT / "samples/documentos"
SECOES = {
    "objeto": r"\bDO OBJETO\b|^\s*\d+(\.\d+)*\.?\s*OBJETO\b",
    "habilitacao_juridica": r"HABILITA[ÇC][ÃA]O JUR[ÍI]DICA",
    "qualificacao_tecnica": r"QUALIFICA[ÇC][ÃA]O T[ÉE]CNICA",
    "pagamento": r"(CONDI[ÇC][ÕO]ES DE |DO )PAGAMENTO",
    "prazo": r"\bDO PRAZO\b|PRAZO DE EXECU[ÇC][ÃA]O|PRAZO DE VIG[ÊE]NCIA",
}
TITULO_NUMERADO = re.compile(r"^\s*\d{1,2}(\.\d{1,2}){0,2}\.?\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-ZÁÉÍÓÚÂÊÔÃÕÇ ,/-]{4,}$", re.M)


def pdfs(nome, b):
    if b[:4] == b"%PDF":
        yield nome, b
    elif b[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(b))
        if "[Content_Types].xml" in z.namelist():
            return
        for m in z.infolist():
            if not m.is_dir():
                yield from pdfs(f"{nome}/{m.filename}", z.read(m))


analise = {d["arquivo_local"]: d["tipo"] for d in json.loads((DOCS / "analise.json").read_text())["documentos"]}
saida = []
for arq, tipo in analise.items():
    for nome, b in pdfs(arq, (DOCS / arq).read_bytes()):
        doc = pymupdf.open(stream=b, filetype="pdf")
        texto = "\n".join(p.get_text() for p in doc)
        if len(texto.strip()) < 200:
            saida.append({"pdf": nome, "tipo": tipo, "paginas": doc.page_count, "sem_texto": True})
            continue
        saida.append({"pdf": nome, "tipo": tipo, "paginas": doc.page_count, "sem_texto": False,
                      "secoes": {k: bool(re.search(rx, texto, re.I | re.M)) for k, rx in SECOES.items()},
                      "titulos_numerados": len(TITULO_NUMERADO.findall(texto)),
                      "exemplos_titulos": [m.group(0).strip() for m in TITULO_NUMERADO.finditer(texto)][:6]})
pncp.save("samples/documentos/secoes.json", saida)
for s in saida:
    print(s["tipo"][:22].ljust(22), s["paginas"], "SEM TEXTO" if s["sem_texto"] else
          (sum(s["secoes"].values()), s["titulos_numerados"], s["exemplos_titulos"][:3]), s["pdf"][-45:])
