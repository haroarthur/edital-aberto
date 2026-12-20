"""Materialize the relational model from the recorded bytes, in capture order."""
from dataclasses import replace
from functools import cache

from ..pncp.endpoints import REGISTRY, payload_rows
from ..pncp.identifiers import canonical_json, control_parts, hash_json, linked_procurement, read_json, require
from ..raw.store import read_capture
from .fields import columns, normalize, paths, quote, resolve, sql_value


@cache
def insert_statement(table):
    names = ("revision_id", "raw_response_id", "json_path", "source_json", *(f.column for f in columns(table)))
    return f"INSERT INTO {table} ({','.join(map(quote, names))}) VALUES ({','.join('?' for _ in names)})"


def identity(db, table, key, control, *, owner=(), parent=None):
    scope = canonical_json(owner)
    if control:
        control_parts("compra", control)
        db.execute("INSERT OR IGNORE INTO procurement_identity VALUES (?)", (control,))
    key = str(key)
    slot = (table, scope, key)
    existing = db.execute("SELECT id FROM entity WHERE kind=? AND scope=? AND source_key=? AND procurement_control IS ?",
                          (*slot, control)).fetchone()
    if existing:
        return existing["id"]
    return db.execute("INSERT INTO entity(kind,scope,source_key,procurement_control,parent_id) VALUES (?,?,?,?,?)",
                      (*slot, control, parent)).lastrowid


def save_version(db, batch, raw_id, table, entity_id, representation, record, path, url):
    digest = hash_json(record)
    version = db.execute("""SELECT id, version, content_sha256 FROM revision
        WHERE entity_id=? AND representation=? ORDER BY version DESC LIMIT 1""",
        (entity_id, representation)).fetchone()
    if version and version["content_sha256"] == digest:
        revision = version["id"]
    else:
        previous, step = (version["id"], version["version"] + 1) if version else (None, 1)
        revision = hash_json([entity_id, representation, step, digest])
        db.execute("INSERT INTO revision VALUES (?,?,?,?,?,?,?)",
                   (revision, entity_id, representation, step, previous, digest, batch))
        db.execute(insert_statement(table), (revision, raw_id, path, canonical_json(record),
                                             *(sql_value(field, record) for field in columns(table))))
    db.execute("INSERT OR IGNORE INTO record_observation VALUES (?,?,?,?)", (raw_id, path, revision, url))
    return revision


def parent_id(db, control, owner):
    if not owner:
        return identity(db, "procurement", control, control) if control else None
    table, key = owner[-2:]
    prefix = owner[:-2]
    parent = parent_id(db, control, prefix)
    return identity(db, table, key, control, owner=prefix, parent=parent)


def key_for(table, record, control):
    if table == "procurement":
        key = record.get("numeroControlePNCP") or control
        require(not control or key == control, "detalhe de outra compra")
        return key
    if table in {"price_record", "contract"}:
        key = record.get("numeroControlePNCP") or record.get("numeroControlePNCPAta") or record.get("numeroControle")
        if key:
            linked = linked_procurement(record)
            require(not linked or linked == control, "vínculo com outra compra")
            control_parts("ata" if table == "price_record" else "contrato", key, procurement=control)
        return key
    if table == "event":
        return record.get("id") or hash_json(record)
    if table == "domain_code":
        return record.get("id", record.get("codigo", record.get("sigla")))
    if table == "page_excerpt":
        return record.get("localizador")
    return record.get({"organization": "cnpj", "unit": "codigoUnidade", "item": "numeroItem",
                       "item_result": "sequencialResultado", "contract_amendment": "sequencialTermoContrato",
                       "document": "sequencialDocumento"}[table])


def add_record(db, batch, raw_id, table, record, path, *, control=None, owner=(), endpoint="", url=None,
               representation="detail"):
    key = key_for(table, record, control)
    require(key is not None and key != "", f"registro PNCP sem identificador: {endpoint}/{table}")
    if table == "item_result":
        require(not linked_procurement(record) or linked_procurement(record) == control, "resultado de outra compra")
    if table == "procurement":
        control = key
    price_record = None
    if table == "contract":
        price_record = record.get("numeroControlePncpAta") or (owner[-1] if owner else None)
        owner = ()
    if table == "domain_code":
        owner = (endpoint,)
    parent = parent_id(db, control, owner) if control and table != "procurement" else None
    entity = identity(db, table, key, control, owner=owner, parent=parent)
    revision = save_version(db, batch, raw_id, table, entity, representation, record, path, url)
    if price_record:
        control_parts("ata", price_record, procurement=control)
        target = parent_id(db, control, ("price_record", price_record))
        link(db, revision, "price_record", target)
    return table, record, path, revision


def link(db, revision, relation, target):
    db.execute("INSERT OR IGNORE INTO entity_link VALUES (?,?,?)", (revision, relation, target))


def related_records(db, batch, raw_id, table, record, path, endpoint, url, revision):
    organization = record.get("orgaoEntidade")
    if table == "unit":
        organization = record.get("orgao")
    organization_id = None
    if isinstance(organization, dict) and (cnpj := organization.get("cnpj")):
        field = "/orgao" if table == "unit" else "/orgaoEntidade"
        organization_id = identity(db, "organization", cnpj, None)
        link(db, revision, "organization", organization_id)
        yield add_record(db, batch, raw_id, "organization", organization, path + field, endpoint=endpoint,
                         url=url, representation="reference")
    field = "unidade" if table == "contract_amendment" else "unidadeOrgao"
    unit = record.get(field)
    if isinstance(unit, dict) and unit.get("codigoUnidade") and organization_id:
        unit_path = path + "/" + field
        entity = identity(db, "unit", unit["codigoUnidade"], None, owner=(organization["cnpj"],), parent=organization_id)
        unit_revision = save_version(db, batch, raw_id, "unit", entity, "reference", unit, unit_path, url)
        link(db, revision, "unit", entity)
        yield "unit", unit, unit_path, unit_revision


def state(db, raw_id, root, endpoint, control, status, reason=None):
    db.execute("""INSERT INTO response_state(raw_response_id,json_path,endpoint,procurement_control,state,reason)
        VALUES (?,?,?,?,?,?)""", (raw_id, root, endpoint, control, status, reason))


def project(db, row, capture):
    raw_id, batch = row["id"], row["batch_id"]
    if capture.origin == "not_made":
        state(db, raw_id, "", capture.endpoint, capture.control, "not_made", capture.hints["reason"])
        return
    transport_error = capture.hints.get("transport_error", ())
    reason = "; ".join(f"{error['type']}: {error['message']}" for error in transport_error) or None
    try:
        payload = read_json(capture.body) if capture.body or capture.status == 200 else None
    except (ValueError, UnicodeError):
        status = "failed" if capture.status is not None and capture.status != 200 else "invalid"
        state(db, raw_id, "", capture.endpoint, capture.control, status,
              reason or "O corpo não é JSON; os bytes originais estão disponíveis.")
        return
    default = {"endpoint": capture.endpoint, "path": "", "control": capture.control, "status": capture.status,
               "url": capture.url, "owner": capture.hints.get("owner", ()),
               "representation": capture.hints.get("representation", "detail")}
    observations = capture.hints.get("observations", [default])
    locations = {}
    for hint in observations:
        obs = default | hint
        root, control, url = obs["path"], obs["control"], obs["url"]
        try:
            data = resolve(payload, root)
            if "select_fields" in obs:
                data = {key: data[key] for key in obs["select_fields"]}
        except (TypeError, IndexError, KeyError) as error:
            raise ValueError(f"Fragmento não encontrado em {root}") from error
        name = obs["endpoint"]
        if name:
            route = REGISTRY[name]
            if "shape" in obs:
                route = replace(route, shape=obs["shape"])
            result, records, _ = payload_rows(route, obs["status"], data)
            state(db, raw_id, root, route.name, control, result, reason if result == "failed" else None)
            table = obs.get("table", route.table)
        else:
            table, records = obs["table"], (("", data),)
        if not table:
            continue
        for subpath, record in records:
            path = root + subpath
            if table == "organization":
                control = None
            if table == "unit":
                cnpj = capture.route.get("cnpj")
                unit = record.get("codigoUnidade")
                require(cnpj and unit, "unidade PNCP sem CNPJ de origem ou codigoUnidade")
                organization_id = identity(db, "organization", cnpj, None)
                entity = identity(db, "unit", unit, None, owner=(cnpj,), parent=organization_id)
                revision = save_version(db, batch, raw_id, table, entity, obs["representation"], record, path, url)
                models = [(table, record, path, revision)]
            else:
                models = [add_record(db, batch, raw_id, table, record, path, control=control, owner=tuple(obs["owner"]),
                                     endpoint=name or "", url=url, representation=obs["representation"])]
            revision = models[0][-1]
            models.extend(related_records(db, batch, raw_id, table, record, path, name or "", url, revision))
            for target, item, pointer, _ in models:
                for relative, kind in paths(item):
                    locations.setdefault((normalize(pointer) + relative, kind), set()).add((target, relative))
    if capture.body:
        inventory(db, capture, payload, locations)


def inventory(db, capture, payload, locations):
    endpoint = capture.endpoint or capture.hints.get("source", "saved_fragment")
    db.executemany("INSERT OR IGNORE INTO observed_path VALUES (?,?,?,?,?,?)",
                   ((endpoint, capture.origin, pointer, kind, target, relative) for pointer, kind in paths(payload)
                    for target, relative in sorted(locations.get((pointer, kind), {("", "")}))))


def materialize(db):
    if not db.in_transaction:
        db.execute("BEGIN")
    ids = [row[0] for row in db.execute("""SELECT r.id FROM raw_response r
        LEFT JOIN projected_capture p ON p.raw_response_id=r.id
        WHERE p.raw_response_id IS NULL ORDER BY r.batch_id,r.id""")]
    for raw_id in ids:
        row = db.execute("SELECT * FROM raw_response WHERE id=?", (raw_id,)).fetchone()
        capture = read_capture(row)
        db.execute("SAVEPOINT response_projection")
        try:
            project(db, row, capture)
        except ValueError as error:
            db.execute("ROLLBACK TO response_projection")
            state(db, raw_id, "", capture.endpoint, capture.control, "invalid", str(error))
            if capture.body:
                inventory(db, capture, read_json(capture.body), {})
        finally:
            db.execute("RELEASE response_projection")
        db.execute("INSERT INTO projected_capture VALUES (?)", (raw_id,))
