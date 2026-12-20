"""Read relational snapshots without mixing observations after the selected cut."""
from ..pncp.identifiers import hash_json, require
from .database import TABLES


def revisions(db, control, batch):
    return db.execute("""SELECT e.kind, e.id entity_id, e.scope, e.source_key, e.parent_id, r.id, r.previous_id,
               r.content_sha256, r.representation, r.batch_id, r.version, s.source_json, s.json_path,
               x.id raw_response_id, x.origin, x.sha256 raw_sha256, x.observed_at,
               COALESCE(o.source_url,x.url) url
        FROM entity e JOIN revision r ON r.entity_id=e.id JOIN record_source s ON s.revision_id=r.id
        JOIN raw_response x ON x.id=s.raw_response_id
        JOIN record_observation o ON o.raw_response_id=s.raw_response_id AND o.json_path=s.json_path AND o.revision_id=r.id
        WHERE e.procurement_control=? AND r.batch_id<=? ORDER BY r.batch_id,x.id,r.version,e.id""", (control, batch))


def current(db, table, batch):
    require(table in TABLES, "tabela sem revisões")
    return db.execute(f"""WITH ranked AS (
        SELECT e.procurement_control, e.id entity_id, e.parent_id, r.representation, r.batch_id, t.*,
            ROW_NUMBER() OVER (PARTITION BY e.id ORDER BY
                CASE r.representation WHEN 'detail' THEN 3 WHEN 'linked' THEN 2 ELSE 1 END DESC, r.version DESC) rank
        FROM {table} t JOIN revision r ON r.id=t.revision_id JOIN entity e ON e.id=r.entity_id
        WHERE r.batch_id<=?
    ) SELECT * FROM ranked WHERE rank=1 ORDER BY entity_id""", (batch,))


def gaps(db, control, batch):
    return db.execute("""WITH ranked AS (
        SELECT s.endpoint, s.reason, s.state, r.status, r.origin, r.id, r.sha256, r.url,
            ROW_NUMBER() OVER (PARTITION BY s.endpoint,r.route_json,r.parameters_json,s.procurement_control
                               ORDER BY r.batch_id DESC,r.id DESC) rank
        FROM response_state s JOIN raw_response r ON r.id=s.raw_response_id
        WHERE s.procurement_control=? AND r.batch_id<=?
    ) SELECT * FROM ranked WHERE rank=1 AND state NOT IN ('ok','empty') ORDER BY id""", (control, batch))


def snapshots(db):
    previous = None
    for row in db.execute("SELECT * FROM observation_batch ORDER BY id"):
        batch = row["id"]
        receipts = [tuple(r) for r in db.execute("""SELECT endpoint,procurement_control,url,parameters_json,route_json,
            headers_json,status,observed_at,sha256,origin,hints_json FROM raw_response WHERE batch_id=? ORDER BY id""",
            (batch,))]
        controls = db.execute("""SELECT COUNT(DISTINCT procurement_control) FROM entity e
            JOIN revision r ON r.entity_id=e.id WHERE r.batch_id<=?""", (batch,)).fetchone()[0]
        missing = [row["note"]] if row["note"] else []
        if not row["completed"]:
            missing.append("Lote interrompido: nem todas as consultas previstas foram feitas.")
        manifest = dict(schema=1, geracao=batch, anterior=previous,
                        cobertura=dict(ufs=[], ids=controls, consulta_propostas=[]),
                        etapas={"observações": dict(observado_em=row["observed_at"], lacunas=missing)},
                        dados=dict(tipo="SQLite", capturas_sha256=hash_json(receipts)))
        previous = hash_json(manifest)
        yield previous, manifest
