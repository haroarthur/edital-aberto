"""Tests for scripts/healthcare_leads.py (PNR-197 focused healthcare DuckDB + native PDF/XLSX + B2B leads)."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path

import duckdb
import openpyxl

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "healthcare_leads.py"
_SPEC = importlib.util.spec_from_file_location("healthcare_leads", SCRIPT_PATH)
assert _SPEC and _SPEC.loader
hl = importlib.util.module_from_spec(_SPEC)
sys.modules["healthcare_leads"] = hl
_SPEC.loader.exec_module(hl)


def _minimal_native_pdf(text: str) -> bytes:
    """Build a valid single-page native-text PDF readable by pypdfium2 without OCR."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 50 750 Td ({escaped}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        b"5 0 obj << /Length " + str(len(stream)).encode() + b" >> stream\n" + stream + b"\nendstream endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


def _minimal_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Planilha"
    ws.append(["Cargo", "Turno", "Valor"])
    ws.append(["Tecnico de Enfermagem", "12h", 312.10])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_sync_from_pncp_filters_noise_and_catches_hidden_health_organ_items(tmp_path):
    """PNR-197: hybrid /api/search/ + health-organ open-proposal item scan excludes military OCS and meals."""
    def fake_fetch(url, params=None):
        params = params or {}
        if url == hl.SEARCH_URL:
            doc_type = params.get("tipos_documento")
            q = params.get("q")
            if doc_type == "edital" and q == "home care":
                payload = {
                    "items": [
                        {
                            "numero_controle_pncp": "48344014000159-1-000157/2026",
                            "orgao_cnpj": "48344014000159",
                            "orgao_nome": "Municipio de Guaira",
                            "municipio_nome": "Guaira",
                            "uf": "SP",
                            "modalidade_licitacao_nome": "Credenciamento",
                            "description": "Credenciamento de home care tecnico de enfermagem 12h e 24h",
                            "valor_global": 1890000.0,
                        },
                        {
                            "numero_controle_pncp": "00394452000103-1-000001/2026",
                            "orgao_cnpj": "00394452000103",
                            "orgao_nome": "Comando do Exercito",
                            "uf": "SP",
                            "description": "Home care militar OCS",
                        },
                        {
                            "numero_controle_pncp": "11314873000195-1-000004/2026",
                            "orgao_cnpj": "11314873000195",
                            "orgao_nome": "Municipio Exemplo",
                            "uf": "MG",
                            "description": "Fornecimento de marmitex para enfermeiros",
                        },
                    ]
                }
                return 200, {}, json.dumps(payload).encode()
            if doc_type == "contrato" and q == "home care":
                payload = {
                    "items": [
                        {
                            "numero_controle_pncp": "87958658000199-2-000010/2026",
                            "numero_controle_pncp_compra": "87958658000199-1-001153/2026",
                            "orgao_cnpj": "87958658000199",
                            "orgao_nome": "Estado do Rio Grande do Sul",
                            "municipio_nome": "Porto Alegre",
                            "uf": "RS",
                            "ni_fornecedor": "36646027000101",
                            "nome_razao_social_fornecedor": "Renascer Servicos de Home Care Ltda",
                            "description": "Internacao domiciliar home care 24h",
                            "valor_global": 182138.64,
                            "data_assinatura": "2026-06-01",
                        }
                    ]
                }
                return 200, {}, json.dumps(payload).encode()
            return 200, {}, json.dumps({"items": []}).encode()

        if "/contratacoes/proposta" in url:
            payload = {
                "data": [
                    {
                        "numeroControlePNCP": "02655907000114-1-000024/2026",
                        "orgaoEntidade": {"cnpj": "02655907000114", "razaoSocial": "CISNAP Consorcio de Saude"},
                        "unidadeOrgao": {"nomeUnidade": "CISNAP", "municipioNome": "Dracena", "ufSigla": "SP"},
                        "modalidadeNome": "Credenciamento",
                        "objetoCompra": "SOLICITACAO GERADA PARA COTACAO DE VARIAS SOLICITACOES",
                        "valorTotalEstimado": 552600.0,
                    }
                ],
                "paginasRestantes": 0,
            }
            return 200, {}, json.dumps(payload).encode()

        if "/48344014000159/compras/2026/157/itens/1/resultados" in url:
            rows = [
                {
                    "niFornecedor": "36646027000101",
                    "nomeRazaoSocialFornecedor": "Renascer Servicos de Home Care Ltda",
                    "tipoPessoa": "PJ",
                    "quantidadeHomologada": 100,
                    "valorUnitarioHomologado": 312.10,
                    "valorTotalHomologado": 31210.0,
                },
                {
                    "niFornecedor": "12345678901",
                    "nomeRazaoSocialFornecedor": "Enfermeira PF",
                    "tipoPessoa": "PF",
                    "quantidadeHomologada": 10,
                    "valorUnitarioHomologado": 250.0,
                },
            ]
            return 200, {}, json.dumps(rows).encode()

        if "/48344014000159/compras/2026/157/itens" in url:
            rows = [
                {
                    "numeroItem": 1,
                    "descricao": "Plantao 12h tecnico de enfermagem home care",
                    "unidadeMedida": "PLANTAO",
                    "quantidade": 100,
                    "valorUnitarioEstimado": 312.10,
                    "valorTotal": 31210.0,
                    "materialOuServico": "M",
                    "temResultado": True,
                }
            ]
            return 200, {}, json.dumps(rows).encode()

        if "/02655907000114/compras/2026/24/itens" in url:
            rows = [
                {
                    "numeroItem": 1,
                    "descricao": "Plantao de enfermeiro 12h",
                    "unidadeMedida": "HORA",
                    "quantidade": 200,
                    "valorUnitarioEstimado": 37.89,
                    "valorTotal": 7578.0,
                    "materialOuServico": "S",
                    "temResultado": False,
                }
            ]
            return 200, {}, json.dumps(rows).encode()

        if "/arquivos" in url:
            rows = [
                {
                    "sequencialDocumento": 1,
                    "titulo": "Edital-157.pdf",
                    "tipoDocumentoNome": "Edital",
                    "url": "https://pncp.gov.br/files/edital-157.pdf",
                }
            ]
            return 200, {}, json.dumps(rows).encode()

        return 204, {}, b""

    db = hl.open_db(tmp_path / "hc.duckdb")
    try:
        counts = hl.sync_from_pncp(db, max_pages=1, fetch=fake_fetch)
        assert counts["tenders"] == 2  # Guaira from search + Dracena hidden item from open_proposals
        assert counts["contracts"] == 1
        assert counts["items"] == 2
        assert counts["results"] == 2

        leads = hl.query_b2b_leads(db, ufs=("SP", "RS"))
        assert len(leads) == 1
        assert leads[0].cnpj == "36646027000101"
        assert leads[0].tenders_won == 1
        assert leads[0].contracts_signed == 1
        assert leads[0].median_unit_brl == 312.10
        assert leads[0].contracts_brl == 182138.64
    finally:
        db.close()


def test_read_tender_documents_parses_native_pdf_and_xlsx_without_ocr(tmp_path):
    """PNR-197: on-demand reader parses native PDF and XLSX via readers.py and extracts clauses."""
    pdf_bytes = _minimal_native_pdf(
        "Vedada a subcontratacao. Registro no COREN-SP. Pagamento em 30 dias uteis. Portal www.bll.org.br"
    )
    xlsx_bytes = _minimal_xlsx()

    def fake_fetch(url):
        if url.endswith(".pdf"):
            return 200, {}, pdf_bytes
        if url.endswith(".xlsx"):
            return 200, {}, xlsx_bytes
        return 404, {}, b""

    db = hl.open_db(tmp_path / "hc.duckdb")
    try:
        db.execute(
            """INSERT INTO documents (purchase, seq, title, doc_type, url, fetched_at) VALUES
               ('46482832000192-1-001075/2026', 1, 'Edital-102.pdf', 'Edital', 'https://pncp.gov.br/edital.pdf', NULL),
               ('46482832000192-1-001075/2026', 2, 'Planilha.xlsx', 'Anexo', 'https://pncp.gov.br/planilha.xlsx', NULL)"""
        )
        summary = hl.read_tender_documents(db, "46482832000192-1-001075/2026", fetch=fake_fetch)
        assert summary["documents_checked"] == 2
        assert summary["pages_saved"] >= 2
        assert "subcontracting" in summary["clauses"]
        assert "coren" in summary["clauses"]
        assert "payment_term" in summary["clauses"]
        assert "portal" in summary["clauses"]

        pages = db.execute("SELECT doc_seq, method, text FROM document_pages ORDER BY doc_seq, page").fetchall()
        assert len(pages) == summary["pages_saved"]
        assert all(method == "native" for _, method, _ in pages)
        xlsx_text = "\n".join(text for doc_seq, _, text in pages if doc_seq == 2)
        assert "Tecnico de Enfermagem" in xlsx_text
    finally:
        db.close()


def test_import_from_local_duckdb_filters_healthcare_only(tmp_path):
    """PNR-197: importing from a full edital-aberto DuckDB keeps only civil healthcare shift tenders."""
    src_path = tmp_path / "full.duckdb"
    with duckdb.connect(str(src_path)) as src:
        src.execute(
            """CREATE TABLE purchase (
                purchase VARCHAR, orgaoEntidade_cnpj VARCHAR, anoCompra INTEGER, sequencialCompra INTEGER,
                orgaoEntidade_razaoSocial VARCHAR, unidadeOrgao_nomeUnidade VARCHAR,
                unidadeOrgao_municipioNome VARCHAR, unidadeOrgao_ufSigla VARCHAR,
                modalidadeNome VARCHAR, situacaoCompraNome VARCHAR, objetoCompra VARCHAR,
                valorTotalEstimado DOUBLE, dataEncerramentoProposta VARCHAR,
                dataPublicacaoPncp VARCHAR, linkSistemaOrigem VARCHAR
            );
            CREATE TABLE item (
                purchase VARCHAR, numeroItem INTEGER, descricao VARCHAR, unidadeMedida VARCHAR,
                quantidade DOUBLE, valorUnitarioEstimado DOUBLE, valorTotal DOUBLE, materialOuServico VARCHAR
            );
            CREATE TABLE result (
                purchase VARCHAR, numeroItem INTEGER, niFornecedor VARCHAR, nomeRazaoSocialFornecedor VARCHAR,
                tipoPessoa VARCHAR, quantidadeHomologada DOUBLE, valorUnitarioHomologado DOUBLE,
                valorTotalHomologado DOUBLE, dataCancelamento VARCHAR
            );
            CREATE TABLE document (
                purchase VARCHAR, sequencialDocumento INTEGER, titulo VARCHAR, tipoDocumentoNome VARCHAR,
                url VARCHAR, uri VARCHAR
            );
            INSERT INTO purchase VALUES
                ('48344014000159-1-000157/2026', '48344014000159', 2026, 157, 'Guaira', 'Saude', 'Guaira', 'SP', 'Credenciamento', 'Aberta', 'Home care enfermagem', 1890000, NULL, NULL, NULL),
                ('99999999000199-1-000001/2026', '99999999000199', 2026, 1, 'Obras', 'Obras', 'Sao Paulo', 'SP', 'Pregao', 'Aberta', 'Pavimentacao asfaltica', 500000, NULL, NULL, NULL);
            INSERT INTO item VALUES
                ('48344014000159-1-000157/2026', 1, 'Tecnico de enfermagem 12h', 'PLANTAO', 100, 312.1, 31210, 'M'),
                ('99999999000199-1-000001/2026', 1, 'Asfalto CBUQ', 'TON', 50, 1000, 50000, 'M');
            INSERT INTO result VALUES
                ('48344014000159-1-000157/2026', 1, '36646027000101', 'Renascer Home Care', 'PJ', 100, 312.1, 31210, NULL);
            INSERT INTO document VALUES
                ('48344014000159-1-000157/2026', 1, 'Edital.pdf', 'Edital', 'https://pncp.gov.br/e.pdf', NULL);"""
        )

    db = hl.open_db(tmp_path / "slim.duckdb")
    try:
        summary = hl.import_from_local_duckdb(db, src_path)
        assert summary["tenders"] == 1
        assert summary["items"] == 1
        assert summary["results"] == 1
        assert summary["documents"] == 1
    finally:
        db.close()
