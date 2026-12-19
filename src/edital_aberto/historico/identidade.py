"""Vocabulário do histórico Parquet, mantido até a migração do acervo."""
from ..pncp.identifiers import (
    PROCUREMENT_CONTROL as AVISO,
    SHA,
    UFS,
    InvalidObservation as HistoricoInvalido,
    canonical_json as json_canonico,
    control_parts,
    entity_control as controle_entidade,
    entity_key as chave_entidade,
    hash_json,
    is_older as mais_antigo,
    linked_procurement as compra_vinculada,
    read_json as ler_json,
    require as exigir,
    source_timestamp as instante_fonte,
    timestamp as instante,
    validate_procurement as aviso_valido,
)

ETAPAS = frozenset({"listas", "compras", "atas", "contratos", "detalhes", "texto", "indices"})
TIPOS = {
    "compras": {"compra"}, "atas": {"ata"}, "contratos": {"contrato"},
    "detalhes": {"compra", "item", "resultado", "ata", "contrato", "termo", "evento", "documento"},
}
CONJUNTOS = frozenset({"item", "resultado", "ata", "contrato", "termo", "documento"})
FEEDS = {"compras": "compra", "atas": "ata", "contratos": "contrato"}


def partes_controle(tipo, numero, *, aviso=None):
    return control_parts(tipo, numero, procurement=aviso)


def elegibilidade(registro, corte):
    situacao = registro.get("situacaoCompraId")
    if situacao in {2, 3, 4}:
        return {2: "revogada", 3: "anulada", 4: "suspensa"}[situacao]
    inicio, fim = registro.get("dataAberturaProposta"), registro.get("dataEncerramentoProposta")
    if situacao != 1 or not inicio or not fim:
        return "desconhecida"
    try:
        agora, inicio, fim = map(instante, (corte, inicio, fim))
    except ValueError:
        return "desconhecida"
    if fim < inicio:
        return "desconhecida"
    return "futura" if agora < inicio else "encerrada" if agora >= fim else "elegivel"
