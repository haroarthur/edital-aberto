"""Esquema das tabelas Parquet e a transformação de respostas da API em linhas.

Cada tabela tem chave primária (PK) e é gravada em <saida>/<tabela>/AAAA-MM.parquet,
onde AAAA-MM é o mês de publicação da contratação dona da linha.
"""
import hashlib
import json

TABELAS = {
    "contratacao": ["numero_controle_pncp"],
    "contratacao_versao": ["numero_controle_pncp", "payload_sha256"],
    "item": ["numero_controle_pncp", "numero_item"],
    "resultado": ["numero_controle_pncp", "numero_item", "sequencial_resultado"],
    "ata": ["numero_controle_pncp", "sequencial_ata"],
    "contrato": ["numero_controle_pncp", "numero_controle_pncp_contrato"],
    "termo": ["numero_controle_pncp", "numero_controle_pncp_contrato", "sequencial_termo"],
    "evento_historico": ["numero_controle_pncp", "indice"],
    "documento": ["numero_controle_pncp", "dono", "sequencial"],
}
# Tabelas filhas: substituídas por inteiro quando a contratação é recoletada.
# documento e contratacao_versao têm regra própria (histórico preservado).
FILHAS = ["item", "resultado", "ata", "contrato", "termo", "evento_historico"]


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(obj):
    return hashlib.sha256(dump(obj).encode()).hexdigest()


def mes(data_publicacao):
    return (data_publicacao or "0000-00")[:7]


def numero(v):
    return None if v is None else float(v)


def ficha_md(c):
    """Ficha em Markdown montada só dos metadados da listagem."""
    org, un = c.get("orgaoEntidade") or {}, c.get("unidadeOrgao") or {}
    linhas = [
        f"# {c['modalidadeNome']} {c.get('numeroCompra')}/{c.get('anoCompra')} - {org.get('razaoSocial')}",
        "",
        f"- Controle PNCP: {c['numeroControlePNCP']}",
        f"- Órgão: {org.get('razaoSocial')} (CNPJ {org.get('cnpj')})",
        f"- Local: {un.get('municipioNome')}/{un.get('ufSigla')}",
        f"- Situação: {c.get('situacaoCompraNome')}",
        f"- Valor estimado: {c.get('valorTotalEstimado')}",
        f"- Publicação: {c.get('dataPublicacaoPncp')}",
        f"- Abertura das propostas: {c.get('dataAberturaProposta')}",
        f"- Encerramento das propostas: {c.get('dataEncerramentoProposta')}",
        "",
        "## Objeto",
        "",
        c.get("objetoCompra") or "",
    ]
    return "\n".join(linhas)


def linha_contratacao(c, aberta, agora):
    org, un = c.get("orgaoEntidade") or {}, c.get("unidadeOrgao") or {}
    return {
        "numero_controle_pncp": c["numeroControlePNCP"],
        "uf": un.get("ufSigla"), "municipio": un.get("municipioNome"), "codigo_ibge": un.get("codigoIbge"),
        "orgao_cnpj": org.get("cnpj"), "orgao_razao_social": org.get("razaoSocial"),
        "ano_compra": c.get("anoCompra"), "sequencial_compra": c.get("sequencialCompra"),
        "numero_compra": c.get("numeroCompra"),
        "modalidade_id": c.get("modalidadeId"), "modalidade_nome": c.get("modalidadeNome"),
        "situacao_id": c.get("situacaoCompraId"), "situacao_nome": c.get("situacaoCompraNome"),
        "srp": c.get("srp"),
        "valor_total_estimado": numero(c.get("valorTotalEstimado")),
        "valor_total_homologado": numero(c.get("valorTotalHomologado")),
        "data_publicacao": c.get("dataPublicacaoPncp"),
        "data_abertura_proposta": c.get("dataAberturaProposta"),
        "data_encerramento_proposta": c.get("dataEncerramentoProposta"),
        "data_atualizacao_global": c.get("dataAtualizacaoGlobal"),
        "objeto": c.get("objetoCompra"),
        "aberta": aberta,
        "ficha_md": ficha_md(c),
        "payload_json": dump(c),
        "payload_sha256": sha256(c),
        "coletado_em": agora,
    }


def linha_versao(c, agora):
    return {"numero_controle_pncp": c["numeroControlePNCP"], "payload_sha256": sha256(c),
            "data_atualizacao_global": c.get("dataAtualizacaoGlobal"), "payload_json": dump(c), "coletado_em": agora}


def linha_item(nc, i):
    return {"numero_controle_pncp": nc, "numero_item": i["numeroItem"], "descricao": i.get("descricao"),
            "material_ou_servico": i.get("materialOuServico"), "quantidade": numero(i.get("quantidade")),
            "unidade_medida": i.get("unidadeMedida"), "valor_unitario_estimado": numero(i.get("valorUnitarioEstimado")),
            "valor_total": numero(i.get("valorTotal")), "situacao_nome": i.get("situacaoCompraItemNome"),
            "tem_resultado": i.get("temResultado"), "payload_json": dump(i)}


def linha_resultado(nc, r):
    return {"numero_controle_pncp": nc, "numero_item": r["numeroItem"], "sequencial_resultado": r["sequencialResultado"],
            "ni_fornecedor": r.get("niFornecedor"), "nome_fornecedor": r.get("nomeRazaoSocialFornecedor"),
            "porte_fornecedor": r.get("porteFornecedorNome"),
            "quantidade_homologada": numero(r.get("quantidadeHomologada")),
            "valor_unitario_homologado": numero(r.get("valorUnitarioHomologado")),
            "valor_total_homologado": numero(r.get("valorTotalHomologado")),
            "data_resultado": r.get("dataResultado"), "situacao_nome": r.get("situacaoCompraItemResultadoNome"),
            "payload_json": dump(r)}


def linha_ata(nc, a):
    return {"numero_controle_pncp": nc, "sequencial_ata": a["sequencialAta"],
            "numero_controle_pncp_ata": a.get("numeroControlePNCP"), "numero_ata": a.get("numeroAtaRegistroPreco"),
            "data_vigencia_inicio": a.get("dataVigenciaInicio"), "data_vigencia_fim": a.get("dataVigenciaFim"),
            "cancelado": a.get("cancelado"), "data_publicacao": a.get("dataPublicacaoPncp"), "payload_json": dump(a)}


def valor_atual_derivado(contrato, termos):
    """Valor inicial do contrato mais o valorAcrescido de cada termo (acréscimos e supressões)."""
    base = contrato.get("valorInicial")
    if base is None:
        return None
    return round(float(base) + sum(float(t.get("valorAcrescido") or 0) for t in termos), 2)


def linha_contrato(nc, c, termos):
    return {"numero_controle_pncp": nc, "numero_controle_pncp_contrato": c["numeroControlePNCP"],
            "ano_contrato": c["anoContrato"], "sequencial_contrato": c["sequencialContrato"],
            "numero_controle_pncp_ata": c.get("numeroControlePncpAta"),
            "ni_fornecedor": c.get("niFornecedor"), "nome_fornecedor": c.get("nomeRazaoSocialFornecedor"),
            "data_assinatura": c.get("dataAssinatura"), "data_vigencia_fim": c.get("dataVigenciaFim"),
            "valor_inicial": numero(c.get("valorInicial")), "valor_global": numero(c.get("valorGlobal")),
            "valor_atual_derivado": valor_atual_derivado(c, termos), "payload_json": dump(c)}


def linha_termo(nc, nct, t):
    return {"numero_controle_pncp": nc, "numero_controle_pncp_contrato": nct,
            "sequencial_termo": t["sequencialTermoContrato"], "numero_termo": t.get("numeroTermoContrato"),
            "tipo": t.get("tipoTermoContratoNome"), "valor_acrescido": numero(t.get("valorAcrescido")),
            "prazo_aditado_dias": t.get("prazoAditadoDias"), "data_assinatura": t.get("dataAssinatura"),
            "payload_json": dump(t)}


def linha_evento(nc, indice, e):
    return {"numero_controle_pncp": nc, "indice": indice, "data": e.get("logManutencaoDataInclusao"),
            "categoria": e.get("categoriaLogManutencaoNome"), "tipo": e.get("tipoLogManutencaoNome"),
            "justificativa": e.get("justificativa"), "payload_json": dump(e)}


def linha_documento(nc, dono, d, tamanho, agora):
    return {"numero_controle_pncp": nc, "dono": dono, "sequencial": d["sequencialDocumento"],
            "ativo": True, "tipo_api": d.get("tipoDocumentoNome"), "titulo": d.get("titulo"),
            "url": d.get("url"), "tamanho": tamanho, "visto_em": agora, "sumiu_em": None}
