"""Identidades e representação canônica das observações do PNCP."""
import datetime as dt
import hashlib
import json
import re
from decimal import Decimal
from zoneinfo import ZoneInfo

BRASILIA = ZoneInfo("America/Sao_Paulo")
UFS = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
CONTROLE = r"([A-Z0-9]{12}[0-9]{2})-%d-([0-9]{6})/([0-9]{4})"
AVISO = re.compile(CONTROLE % 1)
CONTROLES = {
    "compra": AVISO,
    "ata": re.compile(AVISO.pattern + r"-([0-9]{6})"),
    "contrato": re.compile(CONTROLE % 2),
}
SHA = re.compile(r"[0-9a-f]{64}")
ETAPAS = frozenset({"listas", "compras", "atas", "contratos", "detalhes", "texto", "indices"})
TIPOS = {
    "compras": {"compra"}, "atas": {"ata"}, "contratos": {"contrato"},
    "detalhes": {"compra", "item", "resultado", "ata", "contrato", "termo", "evento", "documento"},
}
CONJUNTOS = frozenset({"item", "resultado", "ata", "contrato", "termo", "documento"})
FEEDS = {"compras": "compra", "atas": "ata", "contratos": "contrato"}


class HistoricoInvalido(ValueError):
    pass


def exigir(condicao, mensagem):
    if not condicao:
        raise HistoricoInvalido(mensagem)


def ler_json(texto):
    return json.loads(texto, parse_float=Decimal)


def json_canonico(valor):
    if isinstance(valor, dict):
        exigir(all(isinstance(k, str) for k in valor), "uma chave JSON não é texto")
        return "{" + ",".join(json_canonico(k) + ":" + json_canonico(v) for k, v in sorted(valor.items())) + "}"
    if isinstance(valor, (list, tuple)):
        return "[" + ",".join(map(json_canonico, valor)) + "]"
    if isinstance(valor, Decimal):
        exigir(valor.is_finite(), "número JSON não finito")
        return str(valor)
    return json.dumps(valor, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def hash_json(valor):
    return hashlib.sha256(json_canonico(valor).encode()).hexdigest()


def instante(valor):
    exigir(isinstance(valor, str) and "T" in valor, "instante deve incluir data e hora ISO 8601")
    data = dt.datetime.fromisoformat(valor)
    return data if data.tzinfo else data.replace(tzinfo=BRASILIA)


def instante_fonte(registro):
    return next((registro[k] for k in ("dataAtualizacaoGlobal", "dataAtualizacao", "logManutencaoDataInclusao",
                                       "dataPublicacaoPncp", "dataInclusao") if isinstance(registro.get(k), str)), None)


def mais_antigo(a, b):
    if a and b:
        try:
            return instante(a) < instante(b)
        except ValueError:
            pass
    return False


def partes_controle(tipo, numero, *, aviso=None):
    grupo = isinstance(numero, str) and CONTROLES[tipo].fullmatch(numero)
    exigir(grupo, "use o número de controle completo da compra" if tipo == "compra" else f"controle PNCP inválido: {tipo}")
    if tipo == "ata" and aviso:
        exigir(numero.rpartition("-")[0] == aviso, "ata de outra compra")
    return grupo.groups()


def aviso_valido(aviso):
    partes_controle("compra", aviso)
    return aviso


def compra_vinculada(dados):
    integracao = dados.get("numeroControlePncpCompra")
    consulta = dados.get("numeroControlePNCPCompra")
    exigir(not integracao or not consulta or integracao == consulta, "vínculos PNCP divergentes na entidade")
    return integracao or consulta


def controle_entidade(tipo, dados):
    principal = dados.get("numeroControlePNCP")
    consulta = dados.get("numeroControlePNCPAta") if tipo == "ata" else None
    exigir(not principal or not consulta or principal == consulta, "controles PNCP divergentes na entidade")
    chave = principal or consulta
    partes_controle(tipo, chave, aviso=compra_vinculada(dados) if tipo == "ata" else None)
    return chave


def chave_entidade(tipo, dono, dados, id_evento=None):
    if tipo in {"compra", "ata", "contrato"}:
        chave = controle_entidade(tipo, dados)
    elif tipo == "evento":
        # Alguns históricos do PNCP não fornecem um ID para a linha de manutenção.
        chave = id_evento or hash_json(dados)
    else:
        campo = {"item": "numeroItem", "resultado": "sequencialResultado", "termo": "sequencialTermoContrato",
                 "documento": "sequencialDocumento"}[tipo]
        chave = dados[campo]
        exigir(type(chave) is int and chave > 0, "sequencial ausente ou inválido")
    return [tipo, dono, chave]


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
