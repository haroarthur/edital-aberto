"""SQLite tables shared by ingestion, raw rebuild and catalog reads."""
import sqlite3
from contextlib import contextmanager
from importlib.resources import files

from ..pncp.endpoints import REGISTRY
from ..pncp.identifiers import canonical_json, hash_json, require
from ..raw.store import SCHEMA as RAW_SCHEMA
from .fields import columns, dictionary, quote

TABLES = ("organization", "unit", "procurement", "item", "item_result", "price_record", "contract",
          "contract_amendment", "document", "event", "domain_code", "page_excerpt")


@contextmanager
def connect(path, *, readonly=False):
    target = path.resolve().as_uri() + "?mode=ro" if readonly else path
    db = sqlite3.connect(target, uri=readonly)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    finally:
        db.close()


def schema_definition():
    package = files(__package__)
    schema = RAW_SCHEMA + package.joinpath("schema.sql").read_text(encoding="utf-8")
    dictionary_source = package.joinpath("fields.csv").read_text(encoding="utf-8")
    version = hash_json([schema, dictionary_source, {name: route.metadata() for name, route in REGISTRY.items()}])
    return schema, version


def require_schema(db, expected=None):
    exists = db.execute("SELECT 1 FROM sqlite_schema WHERE name='model_schema'").fetchone()
    version = db.execute("SELECT version FROM model_schema").fetchone() if exists else None
    require(version and version[0] == (expected or schema_definition()[1]),
            "esquema SQLite diferente desta versão; use edital-aberto reconstruir")


def initialize(db):
    schema, version = schema_definition()
    existing = db.execute("SELECT 1 FROM sqlite_schema WHERE name='raw_response'").fetchone()
    if existing:
        require_schema(db, expected=version)
        return
    db.executescript("BEGIN;\n" + schema)
    db.execute("CREATE TABLE model_schema(version TEXT PRIMARY KEY) STRICT")
    db.execute("INSERT INTO model_schema VALUES (?)", (version,))
    for endpoint in REGISTRY.values():
        metadata = endpoint.metadata()
        db.execute("INSERT OR IGNORE INTO endpoint VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            endpoint.name, endpoint.api, "/v1" + endpoint.path, canonical_json(metadata["parameters"]),
            canonical_json(metadata["pagination"]) if endpoint.pagination else None, endpoint.shape, endpoint.table,
            canonical_json(endpoint.empty_statuses), endpoint.not_found_message, endpoint.empty_meaning,
            endpoint.horizon_years))
    db.executemany("INSERT OR IGNORE INTO field_dictionary VALUES (?,?,?,?,?,?,?,?,?)",
                   ((f.scope, f.path, f.types, f.column or None, f.sql_type or None, f.unit or None,
                     f.domain or None, f.nullable, f.meaning) for f in dictionary()))
    history = []
    for table in TABLES:
        fields = columns(table)
        source_fields = "".join(f", {quote(field.column)} {field.sql_type}" for field in fields)
        db.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
            revision_id TEXT PRIMARY KEY REFERENCES revision(id),
            raw_response_id INTEGER NOT NULL REFERENCES raw_response(id),
            json_path TEXT NOT NULL,
            source_json TEXT NOT NULL CHECK (json_valid(source_json))
            {source_fields}
        ) STRICT""")
        db.execute(f"""CREATE VIEW IF NOT EXISTS current_{table} AS
            SELECT e.procurement_control, e.scope, e.source_key, e.parent_id, r.entity_id, r.version,
                   r.representation, t.*
            FROM {table} t JOIN revision r ON r.id=t.revision_id JOIN entity e ON e.id=r.entity_id
            WHERE NOT EXISTS (
                SELECT 1 FROM revision successor
                WHERE successor.entity_id=r.entity_id AND (
                    (successor.representation=r.representation AND successor.version>r.version) OR
                    (successor.representation='detail' AND r.representation IN ('reference','linked')) OR
                    (successor.representation='linked' AND r.representation='reference')
                )
            )""")
        history.append(f"SELECT '{table}' kind, revision_id, raw_response_id, json_path, source_json FROM {table}")
    db.execute("CREATE VIEW IF NOT EXISTS record_source AS " + " UNION ALL ".join(history))
    db.commit()
