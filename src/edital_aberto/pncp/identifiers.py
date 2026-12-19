"""Identifiers and canonical representation of PNCP observations."""
import hashlib
import json
import re
from decimal import Decimal

UFS = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
CONTROL_PATTERN = r"([A-Z0-9]{12}[0-9]{2})-%d-([0-9]{6})/([0-9]{4})"
PROCUREMENT_CONTROL = re.compile(CONTROL_PATTERN % 1)
CONTROL_PATTERNS = {
    "compra": PROCUREMENT_CONTROL,
    "ata": re.compile(PROCUREMENT_CONTROL.pattern + r"-([0-9]{6})"),
    "contrato": re.compile(CONTROL_PATTERN % 2),
}
SHA = re.compile(r"[0-9a-f]{64}")


class InvalidObservation(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise InvalidObservation(message)


def read_json(text):
    return json.loads(text, parse_float=Decimal)


def canonical_json(value):
    if isinstance(value, dict):
        require(all(isinstance(k, str) for k in value), "uma chave JSON não é texto")
        return "{" + ",".join(canonical_json(k) + ":" + canonical_json(v) for k, v in sorted(value.items())) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(map(canonical_json, value)) + "]"
    if isinstance(value, Decimal):
        require(value.is_finite(), "número JSON não finito")
        return str(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def hash_json(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def source_timestamp(record):
    return next((record[k] for k in ("dataAtualizacaoGlobal", "dataAtualizacao", "logManutencaoDataInclusao",
                                       "dataPublicacaoPncp", "dataInclusao") if isinstance(record.get(k), str)), None)


def control_parts(kind, number, *, procurement=None):
    match = isinstance(number, str) and CONTROL_PATTERNS[kind].fullmatch(number)
    require(match, "use o número de controle completo da compra" if kind == "compra" else f"controle PNCP inválido: {kind}")
    if kind == "ata" and procurement:
        require(number.rpartition("-")[0] == procurement, "ata de outra compra")
    return match.groups()


def validate_procurement(procurement):
    control_parts("compra", procurement)
    return procurement


def linked_procurement(data):
    integration = data.get("numeroControlePncpCompra")
    consultation = data.get("numeroControlePNCPCompra")
    require(not integration or not consultation or integration == consultation, "vínculos PNCP divergentes na entidade")
    return integration or consultation
