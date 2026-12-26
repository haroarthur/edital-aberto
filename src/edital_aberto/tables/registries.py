"""Materialize public registries separately from tender history."""
from edital_aberto.collection_source import payload
from edital_aberto.model import REGISTRY_KINDS, shaped
from edital_aberto.pncp.endpoints import REGISTRIES
from edital_aberto.pncp.identifiers import canonical_json
from edital_aberto.pncp.registries import registry_rows


def prepare(db, path):
    responses = db.execute('''SELECT route, url, r.seen_at::VARCHAR, body FROM read_parquet(?) r
        WHERE route IN (SELECT unnest(?)) AND status = 200 ORDER BY r.seen_at''', [str(path), list(REGISTRIES)]).fetchall()
    latest = {}
    for route, url, at, body in responses:
        if (rows := registry_rows(route, url, 200, payload(body))) is not None:
            latest[route, url if REGISTRIES[route] != 'domain_code' else None] = (url, at, rows)
    domains = [route for route, key in latest if key is None]
    db.execute('''CREATE TEMP TABLE registry_rows (kind VARCHAR, purchase VARCHAR, entity VARCHAR,
        url VARCHAR, seen_at TIMESTAMPTZ, data VARCHAR, route VARCHAR)''')
    values = [(REGISTRIES[route], None, key, url, at, canonical_json(data), route)
              for (route, _), (url, at, rows) in latest.items() for key, data in rows.items()]
    if values:
        db.execute('''INSERT INTO registry_rows SELECT unnest(?::STRUCT(kind VARCHAR, purchase VARCHAR,
            entity VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, data VARCHAR, route VARCHAR)[], recursive := true)''',
            [[dict(zip(('kind', 'purchase', 'entity', 'url', 'seen_at', 'data', 'route'), row)) for row in values]])
    source = ("SELECT * FROM registry_rows WHERE route = 'contract_types'" if 'contract_types' in domains
              else "SELECT * FROM lake.domain_code WHERE route = 'contract_types'")
    db.execute(f'''CREATE TEMP TABLE contract_types AS SELECT try_cast(entity AS BIGINT) AS id,
        data->>'descricao' AS description, try_cast(data->>'statusAtivo' AS BOOLEAN) AS active FROM ({source})''')
    changed_types = 'contract_types' in domains and db.execute('''SELECT EXISTS (
        (SELECT id, description, active FROM contract_types EXCEPT
         SELECT try_cast(entity AS BIGINT), descricao, statusAtivo FROM lake.domain_code WHERE route = 'contract_types')
        UNION ALL
        (SELECT try_cast(entity AS BIGINT), descricao, statusAtivo FROM lake.domain_code WHERE route = 'contract_types'
         EXCEPT SELECT id, description, active FROM contract_types))''').fetchone()[0]
    return domains, changed_types, {kind for kind, *_ in values}


def apply(db, domains, kinds):
    if domains:
        db.execute('DELETE FROM lake.domain_code WHERE route IN (SELECT unnest(?))', [domains])
    for kind in REGISTRY_KINDS:
        if kind not in kinds:
            continue
        source = f"(SELECT * FROM registry_rows WHERE kind = '{kind}' QUALIFY row_number() OVER (PARTITION BY route, entity ORDER BY seen_at DESC) = 1)"
        rows = shaped(kind, source, derived={'route': 'route'})
        if kind != 'domain_code':
            db.execute(f'DELETE FROM lake.{kind} WHERE entity IN (SELECT entity FROM {source})')
        db.execute(f'INSERT INTO lake.{kind} BY NAME SELECT * EXCLUDE (kind, purchase) FROM ({rows})')
