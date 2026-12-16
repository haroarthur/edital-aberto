"""Baixa as tabelas de domínio (códigos -> nomes) da API /api/pncp/v1."""
import pncp

TABELAS = ["tipos-documentos", "modalidades", "modos-disputas", "amparos-legais",
           "criterios-julgamentos", "tipos-contratos", "tipos-instrumentos-convocatorios",
           "situacoes-compra-item-resultado", "catalogos", "categoriaItemPcas",
           "fontes-orcamentarias", "tipos-parte-envolvida", "portes-empresa", "naturezas-juridicas"]
for t in TABELAS:
    st, data = pncp.get_json(f"{pncp.PNCP}/v1/{t}")
    pncp.save(f"samples/dominios/{t}.json", data)
    print(t, st, len(data) if isinstance(data, list) else type(data).__name__)
