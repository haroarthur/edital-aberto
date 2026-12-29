"""Focused healthcare-shift DuckDB builder, on-demand native PDF/XLSX reader, and B2B winner lead exporter."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

import duckdb

from edital_aberto.pncp.client import fetch as pncp_fetch
from edital_aberto.pncp.endpoints import (
    ITEM_RESULTS,
    ITEMS,
    OPEN_PROPOSALS,
    PROCUREMENT_DOCUMENTS,
    decode_payload,
    payload_rows,
)

SEARCH_URL = "https://pncp.gov.br/api/search/"

# Military OCS CNPJs excluded from civil healthcare shift leads (PNR-197).
MILITARY_OCS_CNPJS = frozenset({"00394452000103", "00394502000144", "00394429000100"})

HEALTHCARE_RE = re.compile(
    r"(enfermeir|t[eé]cnico\s+(?:de|em)\s+enfermagem|home\s?care|interna[cç][aã]o\s+domiciliar"
    r"|plant[aã]o\s+m[eé]dico|plantonista|cuidados\s+domiciliares)",
    re.IGNORECASE,
)
EXCLUDE_RE = re.compile(
    r"(marmitex|refei[cç]|educa[cç][aã]o|cuidador\s+escolar"
    r"|aquisi[cç][aã]o\s+de\s+(?:materiais|insumos|equipamentos|medicamentos))",
    re.IGNORECASE,
)
HEALTH_ORGAN_RE = re.compile(
    r"(sa[uú]de|hospital|\bcis[a-z]*\b|\bfms\b|ebserh|cons[oó]rcio\s+intermunicipal)",
    re.IGNORECASE,
)
PRIORITY_DOC_RE = re.compile(r"(edital|termo\s+de\s+refer[eê]ncia|\btr\b|\.xlsx?\b)", re.IGNORECASE)

DEFAULT_SEARCH_QUERIES = (
    ("edital", "home care"),
    ("edital", "enfermagem plantao"),
    ("edital", "tecnico de enfermagem"),
    ("contrato", "home care"),
    ("contrato", "enfermagem plantao"),
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tenders (
    purchase VARCHAR PRIMARY KEY,
    cnpj VARCHAR,
    year INTEGER,
    sequence INTEGER,
    organ_name VARCHAR,
    unit_name VARCHAR,
    city VARCHAR,
    uf VARCHAR,
    modality VARCHAR,
    status VARCHAR,
    title VARCHAR,
    estimated_brl DOUBLE,
    closing_at VARCHAR,
    published_at VARCHAR,
    portal_url VARCHAR,
    source VARCHAR
);
CREATE TABLE IF NOT EXISTS items (
    purchase VARCHAR,
    item_number INTEGER,
    description VARCHAR,
    unit VARCHAR,
    quantity DOUBLE,
    estimated_unit_brl DOUBLE,
    estimated_total_brl DOUBLE,
    material_or_service VARCHAR,
    PRIMARY KEY (purchase, item_number)
);
CREATE TABLE IF NOT EXISTS results (
    purchase VARCHAR,
    item_number INTEGER,
    supplier_id VARCHAR,
    supplier_name VARCHAR,
    person_type VARCHAR,
    quantity DOUBLE,
    unit_brl DOUBLE,
    total_brl DOUBLE,
    cancelled_at VARCHAR,
    PRIMARY KEY (purchase, item_number, supplier_id)
);
CREATE TABLE IF NOT EXISTS contracts (
    contract_id VARCHAR PRIMARY KEY,
    purchase VARCHAR,
    cnpj VARCHAR,
    organ_name VARCHAR,
    city VARCHAR,
    uf VARCHAR,
    supplier_id VARCHAR,
    supplier_name VARCHAR,
    person_type VARCHAR,
    object VARCHAR,
    initial_brl DOUBLE,
    global_brl DOUBLE,
    signed_at VARCHAR,
    start_at VARCHAR,
    end_at VARCHAR
);
CREATE TABLE IF NOT EXISTS documents (
    purchase VARCHAR,
    seq INTEGER,
    title VARCHAR,
    doc_type VARCHAR,
    url VARCHAR,
    fetched_at VARCHAR,
    PRIMARY KEY (purchase, seq)
);
CREATE TABLE IF NOT EXISTS document_pages (
    purchase VARCHAR,
    doc_seq INTEGER,
    member VARCHAR,
    page INTEGER,
    locator VARCHAR,
    method VARCHAR,
    text VARCHAR,
    PRIMARY KEY (purchase, doc_seq, member, page)
);
"""

CLAUSE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("subcontracting", re.compile(r"subcontrata[cç][aã]o[^\n]{0,120}", re.IGNORECASE)),
    ("coren", re.compile(r"coren[^\n]{0,100}", re.IGNORECASE)),
    ("payment_term", re.compile(r"(?:pagamento|prazo)[^\n]{0,40}\b\d{1,2}\s*(?:\([^\)]+\)\s*)?dias(?:\s+[uú]teis)?", re.IGNORECASE)),
    ("portal", re.compile(r"(?:www\.)?(?:bll\.org\.br|compras\.gov\.br|licitamaisbrasil\.com\.br|bnc\.org\.br|portaldecompraspublicas\.com\.br)", re.IGNORECASE)),
)


class _NoOcr:
    """Stub OCR reader so native PDF/XLSX extraction never invokes Tesseract."""

    name = "none"
    version = "disabled"

    def __call__(self, image: Any) -> str:
        return ""


@dataclass(frozen=True)
class LeadRow:
    cnpj: str
    company: str
    states: str
    cities: str
    tenders_won: int
    contracts_signed: int
    items_won: int
    median_unit_brl: float | None
    contracts_brl: float


def is_healthcare_match(text: str | None, *, cnpj: str | None = None) -> bool:
    if cnpj and re.sub(r"\D", "", cnpj) in MILITARY_OCS_CNPJS:
        return False
    value = text or ""
    return bool(HEALTHCARE_RE.search(value)) and not bool(EXCLUDE_RE.search(value))


def is_health_organ(organ_name: str | None, unit_name: str | None = None) -> bool:
    return bool(HEALTH_ORGAN_RE.search(f"{organ_name or ''} {unit_name or ''}"))


def open_db(path: Path) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = duckdb.connect(str(path))
    db.execute(SCHEMA_SQL)
    return db


def _parse_control(control: str | None) -> tuple[str, int, int] | None:
    if not control:
        return None
    match = re.match(r"^(\d{14})-\d+-(\d+)/(\d{4})$", control.strip())
    if not match:
        return None
    return match.group(1), int(match.group(3)), int(match.group(2))


def _person_type(supplier_id: str | None, explicit: str | None = None) -> str:
    if explicit in ("PJ", "PF"):
        return explicit
    digits = re.sub(r"\D", "", supplier_id or "")
    return "PJ" if len(digits) == 14 else ("PF" if len(digits) == 11 else "")


def _upsert_tender(db: duckdb.DuckDBPyConnection, row: tuple[Any, ...]) -> None:
    db.execute(
        """INSERT OR REPLACE INTO tenders
           (purchase, cnpj, year, sequence, organ_name, unit_name, city, uf, modality, status,
            title, estimated_brl, closing_at, published_at, portal_url, source)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        row,
    )


def _upsert_contract(db: duckdb.DuckDBPyConnection, row: tuple[Any, ...]) -> None:
    db.execute(
        """INSERT OR REPLACE INTO contracts
           (contract_id, purchase, cnpj, organ_name, city, uf, supplier_id, supplier_name,
            person_type, object, initial_brl, global_brl, signed_at, start_at, end_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        row,
    )


def _fetch_tender_details(
    db: duckdb.DuckDBPyConnection,
    purchase: str,
    cnpj: str,
    year: int,
    sequence: int,
    *,
    fetch: Callable[..., tuple[int, dict[str, str], bytes]],
) -> tuple[int, int, int]:
    item_count = result_count = doc_count = 0
    page = 1
    while True:
        status, _, body = fetch(ITEMS.url(cnpj=cnpj, year=year, sequence=sequence), ITEMS.parameters(page=page))
        state, rows, more = payload_rows(ITEMS, status, decode_payload(body))
        if state != "ok":
            break
        for _, item in rows:
            num = item.get("numeroItem")
            if num is None:
                continue
            db.execute(
                """INSERT OR REPLACE INTO items
                   (purchase, item_number, description, unit, quantity, estimated_unit_brl,
                    estimated_total_brl, material_or_service)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    purchase,
                    int(num),
                    item.get("descricao"),
                    item.get("unidadeMedida"),
                    item.get("quantidade"),
                    item.get("valorUnitarioEstimado"),
                    item.get("valorTotal"),
                    item.get("materialOuServico"),
                ),
            )
            item_count += 1
            if item.get("temResultado"):
                r_status, _, r_body = fetch(
                    ITEM_RESULTS.url(cnpj=cnpj, year=year, sequence=sequence, item=int(num))
                )
                r_state, r_rows, _ = payload_rows(ITEM_RESULTS, r_status, decode_payload(r_body))
                if r_state == "ok":
                    for _, res in r_rows:
                        sup_id = str(res.get("niFornecedor") or "")
                        if not sup_id:
                            continue
                        db.execute(
                            """INSERT OR REPLACE INTO results
                               (purchase, item_number, supplier_id, supplier_name, person_type,
                                quantity, unit_brl, total_brl, cancelled_at)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                purchase,
                                int(num),
                                sup_id,
                                res.get("nomeRazaoSocialFornecedor"),
                                _person_type(sup_id, res.get("tipoPessoa")),
                                res.get("quantidadeHomologada"),
                                res.get("valorUnitarioHomologado"),
                                res.get("valorTotalHomologado"),
                                res.get("dataCancelamento"),
                            ),
                        )
                        result_count += 1
        if not more:
            break
        page += 1

    d_status, _, d_body = fetch(PROCUREMENT_DOCUMENTS.url(cnpj=cnpj, year=year, sequence=sequence))
    d_state, d_rows, _ = payload_rows(PROCUREMENT_DOCUMENTS, d_status, decode_payload(d_body))
    if d_state == "ok":
        for idx, (_, doc) in enumerate(d_rows, start=1):
            seq = int(doc.get("sequencialDocumento") or idx)
            url = doc.get("url") or doc.get("uri")
            if not url:
                continue
            db.execute(
                """INSERT OR REPLACE INTO documents (purchase, seq, title, doc_type, url, fetched_at)
                   VALUES (?, ?, ?, ?, ?, NULL)""",
                (purchase, seq, doc.get("titulo"), doc.get("tipoDocumentoNome"), url),
            )
            doc_count += 1
    return item_count, result_count, doc_count


def sync_from_pncp(
    db: duckdb.DuckDBPyConnection,
    *,
    max_pages: int = 3,
    page_size: int = 50,
    include_open_organs: bool = True,
    open_day: date | None = None,
    fetch: Callable[..., tuple[int, dict[str, str], bytes]] = pncp_fetch,
) -> dict[str, int]:
    """Sync healthcare tenders, items, results, documents, and signed contracts from PNCP."""
    counts = {"tenders": 0, "items": 0, "results": 0, "documents": 0, "contracts": 0}
    matched_tenders: dict[str, tuple[str, int, int]] = {}

    for doc_type, query in DEFAULT_SEARCH_QUERIES:
        for page in range(1, max_pages + 1):
            status, _, body = fetch(
                SEARCH_URL,
                {"q": query, "tipos_documento": doc_type, "ordenacao": "-data", "pagina": page, "tam_pagina": page_size},
            )
            payload = decode_payload(body) if status == 200 else None
            rows = payload.get("items", []) if isinstance(payload, dict) else []
            if not rows:
                break
            for row in rows:
                cnpj = str(row.get("orgao_cnpj") or "")
                title = row.get("description") or row.get("title") or ""
                if not is_healthcare_match(title, cnpj=cnpj):
                    continue
                if doc_type == "contrato":
                    contract_id = str(row.get("numero_controle_pncp") or row.get("id") or "")
                    if not contract_id:
                        continue
                    sup_id = str(row.get("ni_fornecedor") or "")
                    _upsert_contract(
                        db,
                        (
                            contract_id,
                            row.get("numero_controle_pncp_compra"),
                            cnpj,
                            row.get("orgao_nome"),
                            row.get("municipio_nome"),
                            row.get("uf"),
                            sup_id,
                            row.get("nome_razao_social_fornecedor"),
                            _person_type(sup_id),
                            title,
                            row.get("valor_inicial"),
                            row.get("valor_global"),
                            row.get("data_assinatura"),
                            row.get("data_vigencia_inicio"),
                            row.get("data_vigencia_fim"),
                        ),
                    )
                    counts["contracts"] += 1
                else:
                    control = str(row.get("numero_controle_pncp") or "")
                    parsed = _parse_control(control)
                    if not parsed:
                        continue
                    p_cnpj, year, seq = parsed
                    _upsert_tender(
                        db,
                        (
                            control,
                            p_cnpj,
                            year,
                            seq,
                            row.get("orgao_nome"),
                            row.get("unidade_nome"),
                            row.get("municipio_nome"),
                            row.get("uf"),
                            row.get("modalidade_licitacao_nome"),
                            row.get("situacao_nome"),
                            title,
                            row.get("valor_global"),
                            row.get("data_fim_vigencia"),
                            row.get("data_publicacao_pncp"),
                            row.get("link_sistema_origem"),
                            "search",
                        ),
                    )
                    matched_tenders[control] = parsed
                    counts["tenders"] += 1
            if len(rows) < page_size:
                break

    if include_open_organs:
        final_date = (open_day or date.today()).strftime("%Y%m%d")
        for page in range(1, max_pages + 1):
            status, _, body = fetch(OPEN_PROPOSALS.url(), OPEN_PROPOSALS.parameters(page=page, dataFinal=final_date))
            state, rows, more = payload_rows(OPEN_PROPOSALS, status, decode_payload(body))
            if state != "ok":
                break
            for _, row in rows:
                org = row.get("orgaoEntidade") or {}
                unit = row.get("unidadeOrgao") or {}
                cnpj = str(org.get("cnpj") or "")
                control = str(row.get("numeroControlePNCP") or "")
                parsed = _parse_control(control)
                if not parsed or cnpj in MILITARY_OCS_CNPJS:
                    continue
                if not is_health_organ(org.get("razaoSocial"), unit.get("nomeUnidade")):
                    continue
                if control in matched_tenders:
                    continue
                # Inspect items for hidden nursing/home-care roles not in the header.
                i_status, _, i_body = fetch(ITEMS.url(cnpj=parsed[0], year=parsed[1], sequence=parsed[2]), ITEMS.parameters(page=1))
                i_state, i_rows, _ = payload_rows(ITEMS, i_status, decode_payload(i_body))
                combined = (row.get("objetoCompra") or "") + " " + " ".join(
                    str(it.get("descricao") or "") for _, it in (i_rows if i_state == "ok" else ())
                )
                if not is_healthcare_match(combined, cnpj=cnpj):
                    continue
                _upsert_tender(
                    db,
                    (
                        control,
                        parsed[0],
                        parsed[1],
                        parsed[2],
                        org.get("razaoSocial"),
                        unit.get("nomeUnidade"),
                        unit.get("municipioNome"),
                        unit.get("ufSigla"),
                        row.get("modalidadeNome"),
                        row.get("situacaoCompraNome"),
                        row.get("objetoCompra"),
                        row.get("valorTotalEstimado"),
                        row.get("dataEncerramentoProposta"),
                        row.get("dataPublicacaoPncp"),
                        row.get("linkSistemaOrigem"),
                        "open_proposals",
                    ),
                )
                matched_tenders[control] = parsed
                counts["tenders"] += 1
            if not more:
                break

    for control, (cnpj, year, seq) in matched_tenders.items():
        i_cnt, r_cnt, d_cnt = _fetch_tender_details(db, control, cnpj, year, seq, fetch=fetch)
        counts["items"] += i_cnt
        counts["results"] += r_cnt
        counts["documents"] += d_cnt

    return counts


def import_from_local_duckdb(db: duckdb.DuckDBPyConnection, source_path: Path) -> dict[str, int]:
    """Filter an existing full edital-aberto DuckDB into the compact healthcare-only DuckDB."""
    escaped_path = str(source_path).replace("'", "''")
    db.execute(f"ATTACH '{escaped_path}' AS src (READ_ONLY)")
    try:
        db.execute(
            """INSERT OR REPLACE INTO tenders
               SELECT DISTINCT
                   p.purchase,
                   p.orgaoEntidade_cnpj,
                   TRY_CAST(p.anoCompra AS INTEGER),
                   TRY_CAST(p.sequencialCompra AS INTEGER),
                   p.orgaoEntidade_razaoSocial,
                   p.unidadeOrgao_nomeUnidade,
                   p.unidadeOrgao_municipioNome,
                   p.unidadeOrgao_ufSigla,
                   p.modalidadeNome,
                   p.situacaoCompraNome,
                   p.objetoCompra,
                   TRY_CAST(p.valorTotalEstimado AS DOUBLE),
                   CAST(p.dataEncerramentoProposta AS VARCHAR),
                   CAST(p.dataPublicacaoPncp AS VARCHAR),
                   p.linkSistemaOrigem,
                   'local_duckdb'
               FROM src.purchase p
               LEFT JOIN src.item i USING (purchase)
               WHERE p.orgaoEntidade_cnpj NOT IN ('00394452000103', '00394502000144', '00394429000100')
                 AND regexp_matches(lower(coalesce(i.descricao, '') || ' ' || coalesce(p.objetoCompra, '')),
                                    '(enfermeir|t[eé]cnico (de|em) enfermagem|home ?care|interna[cç][aã]o domiciliar|plant[aã]o m[eé]dico|plantonista)')
                 AND NOT regexp_matches(lower(coalesce(p.objetoCompra, '')),
                                        '(marmitex|refei[cç]|educa[cç][aã]o|cuidador escolar|aquisi[cç][aã]o de (materiais|insumos|equipamentos|medicamentos))')"""
        )
        db.execute(
            """INSERT OR REPLACE INTO items
               SELECT i.purchase, TRY_CAST(i.numeroItem AS INTEGER), i.descricao, i.unidadeMedida,
                      TRY_CAST(i.quantidade AS DOUBLE), TRY_CAST(i.valorUnitarioEstimado AS DOUBLE),
                      TRY_CAST(i.valorTotal AS DOUBLE), i.materialOuServico
               FROM src.item i
               JOIN tenders t USING (purchase)"""
        )
        db.execute(
            """INSERT OR REPLACE INTO results
               SELECT r.purchase, TRY_CAST(r.numeroItem AS INTEGER), r.niFornecedor,
                      r.nomeRazaoSocialFornecedor, r.tipoPessoa,
                      TRY_CAST(r.quantidadeHomologada AS DOUBLE),
                      TRY_CAST(r.valorUnitarioHomologado AS DOUBLE),
                      TRY_CAST(r.valorTotalHomologado AS DOUBLE),
                      CAST(r.dataCancelamento AS VARCHAR)
               FROM src.result r
               JOIN tenders t USING (purchase)
               WHERE r.niFornecedor IS NOT NULL"""
        )
        db.execute(
            """INSERT OR REPLACE INTO documents
               SELECT d.purchase, TRY_CAST(d.sequencialDocumento AS INTEGER), d.titulo,
                      d.tipoDocumentoNome, coalesce(nullif(d.url, ''), d.uri), NULL
               FROM src.document d
               JOIN tenders t USING (purchase)
               WHERE coalesce(nullif(d.url, ''), d.uri) IS NOT NULL"""
        )
    finally:
        db.execute("DETACH src")

    return {
        table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("tenders", "items", "results", "documents", "contracts")
    }


def extract_clauses(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for name, pattern in CLAUSE_PATTERNS:
        matches = list(dict.fromkeys(m.group(0).strip() for m in pattern.finditer(text)))
        if matches:
            found[name] = matches[:3]
    return found


def read_tender_documents(
    db: duckdb.DuckDBPyConnection,
    purchase: str,
    *,
    only_priority: bool = True,
    fetch: Callable[..., tuple[int, dict[str, str], bytes]] = pncp_fetch,
) -> dict[str, Any]:
    """Download and natively parse PDF/XLSX documents for one tender on demand (no OCR)."""
    from edital_aberto.documents.readers import read as read_document

    docs = db.execute(
        "SELECT seq, title, doc_type, url FROM documents WHERE purchase = ? ORDER BY seq",
        [purchase],
    ).fetchall()
    if only_priority:
        priority = [d for d in docs if PRIORITY_DOC_RE.search(f"{d[1] or ''} {d[2] or ''}")]
        if priority:
            docs = priority

    pages_saved = 0
    all_text_parts: list[str] = []
    now = datetime.now(timezone.utc).isoformat()
    ocr = _NoOcr()

    with tempfile.TemporaryDirectory(prefix="healthcare-docs-") as tmp:
        root = Path(tmp)
        for seq, title, _doc_type, url in docs:
            status, _, body = fetch(url)
            if status != 200 or not body:
                continue
            ext = Path(title or "").suffix or ".bin"
            file_path = root / f"doc-{seq}{ext}"
            file_path.write_bytes(body)
            work_dir = root / f"work-{seq}"
            work_dir.mkdir(exist_ok=True)
            for page in read_document(file_path, work_dir, ocr):
                text = page.get("text") or ""
                db.execute(
                    """INSERT OR REPLACE INTO document_pages
                       (purchase, doc_seq, member, page, locator, method, text)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        purchase,
                        seq,
                        page.get("member") or "",
                        int(page.get("page") or 0),
                        page.get("locator"),
                        page.get("method"),
                        text,
                    ),
                )
                pages_saved += 1
                if text:
                    all_text_parts.append(text)
            db.execute("UPDATE documents SET fetched_at = ? WHERE purchase = ? AND seq = ?", [now, purchase, seq])

    return {
        "purchase": purchase,
        "documents_checked": len(docs),
        "pages_saved": pages_saved,
        "clauses": extract_clauses("\n".join(all_text_parts)),
    }


def query_b2b_leads(
    db: duckdb.DuckDBPyConnection,
    *,
    ufs: tuple[str, ...] = (),
    limit: int = 40,
) -> list[LeadRow]:
    """List ranked PJ B2B winner leads across tender results and signed contracts."""
    uf_clause = ""
    params: list[Any] = []
    if ufs:
        placeholders = ", ".join("?" for _ in ufs)
        uf_clause = f"AND upper(uf) IN ({placeholders})"
        params.extend(u.upper() for u in ufs)
        params.extend(u.upper() for u in ufs)

    sql = f"""
    WITH result_leads AS (
        SELECT
            r.supplier_id AS cnpj,
            any_value(r.supplier_name) AS company,
            string_agg(DISTINCT t.uf, ', ') AS states,
            string_agg(DISTINCT coalesce(t.city, '') || '/' || coalesce(t.uf, ''), '; ') AS cities,
            count(DISTINCT r.purchase) AS tenders_won,
            count(*) AS items_won,
            round(median(r.unit_brl), 2) AS median_unit_brl
        FROM results r
        JOIN tenders t USING (purchase)
        WHERE r.person_type = 'PJ'
          AND r.cancelled_at IS NULL
          {uf_clause.replace('upper(uf)', 'upper(t.uf)') if uf_clause else ''}
        GROUP BY 1
    ),
    contract_leads AS (
        SELECT
            c.supplier_id AS cnpj,
            any_value(c.supplier_name) AS company,
            string_agg(DISTINCT c.uf, ', ') AS states,
            string_agg(DISTINCT coalesce(c.city, '') || '/' || coalesce(c.uf, ''), '; ') AS cities,
            count(DISTINCT c.contract_id) AS contracts_signed,
            round(coalesce(sum(coalesce(c.global_brl, c.initial_brl)), 0), 2) AS contracts_brl
        FROM contracts c
        WHERE c.person_type = 'PJ'
          {uf_clause.replace('upper(uf)', 'upper(c.uf)') if uf_clause else ''}
        GROUP BY 1
    )
    SELECT
        coalesce(r.cnpj, c.cnpj) AS cnpj,
        coalesce(r.company, c.company) AS company,
        coalesce(r.states, c.states, '') AS states,
        coalesce(r.cities, c.cities, '') AS cities,
        coalesce(r.tenders_won, 0) AS tenders_won,
        coalesce(c.contracts_signed, 0) AS contracts_signed,
        coalesce(r.items_won, 0) AS items_won,
        r.median_unit_brl,
        coalesce(c.contracts_brl, 0.0) AS contracts_brl
    FROM result_leads r
    FULL OUTER JOIN contract_leads c USING (cnpj)
    ORDER BY (coalesce(r.tenders_won, 0) + coalesce(c.contracts_signed, 0)) DESC,
             coalesce(c.contracts_brl, 0.0) DESC,
             coalesce(r.items_won, 0) DESC
    LIMIT ?
    """
    params.append(limit)
    return [LeadRow(*row) for row in db.execute(sql, params).fetchall()]


def format_leads(leads: list[LeadRow], fmt: str = "table") -> str:
    if fmt == "json":
        return json.dumps([lead.__dict__ for lead in leads], ensure_ascii=False, indent=2)
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(LeadRow.__dataclass_fields__.keys()))
        writer.writeheader()
        for lead in leads:
            writer.writerow(lead.__dict__)
        return buf.getvalue()
    lines = ["CNPJ | Company | States | Tenders | Contracts | Items | Median BRL | Contracts BRL"]
    lines.append("-" * 88)
    for lead in leads:
        med = f"{lead.median_unit_brl:.2f}" if lead.median_unit_brl is not None else "-"
        lines.append(
            f"{lead.cnpj} | {lead.company} | {lead.states} | {lead.tenders_won} | "
            f"{lead.contracts_signed} | {lead.items_won} | {med} | {lead.contracts_brl:.2f}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("healthcare-shifts.duckdb"), help="Path to healthcare DuckDB file")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sync = sub.add_parser("sync", help="Sync healthcare tenders and contracts into the DuckDB file")
    p_sync.add_argument("--from-duckdb", type=Path, help="Import and filter from a local edital-aberto DuckDB instead of calling PNCP")
    p_sync.add_argument("--max-pages", type=int, default=3, help="Max pages per PNCP search query")
    p_sync.add_argument("--no-open-organs", action="store_true", help="Skip open-proposal health-organ item scan")

    p_docs = sub.add_parser("read-docs", help="Download and natively parse PDF/XLSX files for a tender")
    p_docs.add_argument("purchase", help="PNCP control number, e.g. 46482832000192-1-001075/2026")
    p_docs.add_argument("--all-docs", action="store_true", help="Parse all listed documents, not only Editais/TR/XLSX")

    p_leads = sub.add_parser("leads", help="List ranked B2B PJ winner leads for ClickNurse Brazil")
    p_leads.add_argument("--uf", help="Comma-separated UF filter, e.g. SP,RJ,BA,PE")
    p_leads.add_argument("--limit", type=int, default=40)
    p_leads.add_argument("--format", choices=("table", "json", "csv"), default="table")

    args = parser.parse_args(argv)
    db = open_db(args.db)
    try:
        if args.cmd == "sync":
            if args.from_duckdb:
                summary = import_from_local_duckdb(db, args.from_duckdb)
            else:
                summary = sync_from_pncp(db, max_pages=args.max_pages, include_open_organs=not args.no_open_organs)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        elif args.cmd == "read-docs":
            summary = read_tender_documents(db, args.purchase, only_priority=not args.all_docs)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        elif args.cmd == "leads":
            ufs = tuple(u.strip() for u in (args.uf or "").split(",") if u.strip())
            leads = query_b2b_leads(db, ufs=ufs, limit=args.limit)
            print(format_leads(leads, args.format))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
