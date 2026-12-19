"""Field dictionary, SQL value types and exact JSON Pointer provenance."""
import csv
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from importlib.resources import files


@dataclass(frozen=True)
class Field:
    scope: str
    path: str
    types: str
    column: str
    sql_type: str
    unit: str
    domain: str
    nullable: str
    meaning: str


@cache
def dictionary():
    with (files(__package__) / "fields.csv").open(encoding="utf-8", newline="") as stream:
        return tuple(Field(**row) for row in csv.DictReader(stream))


@cache
def columns(table):
    return tuple(field for field in dictionary() if field.scope == table and field.column)


@cache
def field_index():
    return {(field.scope, field.path): field for field in dictionary()}


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def pointer_piece(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def resolve(data, path):
    for piece in path.split("/")[1:]:
        key = piece.replace("~1", "/").replace("~0", "~")
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def normalize(path):
    return "/".join("*" if part.isascii() and part.isdecimal() else part for part in path.split("/"))


def paths(data, path=""):
    yield path, json_type(data)
    if isinstance(data, dict):
        for key, value in data.items():
            yield from paths(value, path + "/" + pointer_piece(key))
    elif isinstance(data, list):
        for row in data:
            yield from paths(row, path + "/*")


def json_type(value):
    return {type(None): "null", dict: "object", list: "array", str: "string", int: "integer",
            Decimal: "decimal", bool: "boolean"}[type(value)]


def sql_value(field, record):
    try:
        value = resolve(record, field.path)
    except (KeyError, TypeError, IndexError):
        return None
    if value is None or json_type(value) not in field.types.split("|"):
        return None
    if field.unit == "centavo":
        numerator, denominator = Decimal(value).as_integer_ratio()
        cents, remainder = divmod(numerator * 100, denominator)
        if remainder or not -(2**63) <= cents < 2**63:
            raise ValueError(f"{field.column}: preço não cabe em centavos SQLite sem arredondar")
        return cents
    if isinstance(value, Decimal):
        return str(value)
    return value


def unclassified(db):
    known = field_index()
    for row in db.execute("SELECT * FROM observed_path ORDER BY endpoint,origin,json_path,json_type,model_table,field_path"):
        endpoint, origin, path, kind, table, field_path = row
        mapped = known.get((table, field_path)) or known.get((f"{endpoint}@{origin}", path))
        if mapped is None or kind not in mapped.types.split("|"):
            yield row
