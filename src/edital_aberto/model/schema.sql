CREATE TABLE IF NOT EXISTS procurement_identity (
    control TEXT PRIMARY KEY
) STRICT;
CREATE TABLE IF NOT EXISTS entity (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL,
    source_key TEXT NOT NULL,
    procurement_control TEXT REFERENCES procurement_identity(control),
    parent_id INTEGER REFERENCES entity(id)
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS entity_scope ON entity(kind, scope, source_key, COALESCE(procurement_control,''));
CREATE INDEX IF NOT EXISTS entities_by_procurement ON entity(procurement_control, kind);
CREATE TABLE IF NOT EXISTS revision (
    id TEXT PRIMARY KEY CHECK (length(id) = 64),
    entity_id INTEGER NOT NULL REFERENCES entity(id),
    representation TEXT NOT NULL CHECK (representation IN ('detail', 'reference', 'linked', 'excerpt')),
    version INTEGER NOT NULL CHECK (version > 0),
    previous_id TEXT REFERENCES revision(id),
    content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64),
    batch_id INTEGER NOT NULL REFERENCES observation_batch(id),
    UNIQUE (entity_id, representation, version)
) STRICT;
CREATE TABLE IF NOT EXISTS entity_link (
    revision_id TEXT NOT NULL REFERENCES revision(id),
    relation TEXT NOT NULL,
    target_id INTEGER NOT NULL REFERENCES entity(id),
    PRIMARY KEY (revision_id, relation, target_id)
) STRICT;
CREATE TABLE IF NOT EXISTS record_observation (
    raw_response_id INTEGER NOT NULL REFERENCES raw_response(id),
    json_path TEXT NOT NULL,
    revision_id TEXT NOT NULL REFERENCES revision(id),
    source_url TEXT,
    PRIMARY KEY (raw_response_id, json_path, revision_id)
) STRICT;
CREATE TABLE IF NOT EXISTS response_state (
    id INTEGER PRIMARY KEY,
    raw_response_id INTEGER NOT NULL REFERENCES raw_response(id),
    json_path TEXT NOT NULL,
    endpoint TEXT REFERENCES endpoint(name),
    procurement_control TEXT,
    state TEXT NOT NULL CHECK (state IN ('ok', 'empty', 'failed', 'invalid', 'absent', 'null', 'not_made')),
    reason TEXT
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS state_scope ON response_state(raw_response_id, json_path, COALESCE(endpoint,''));
CREATE TABLE IF NOT EXISTS projected_capture (
    raw_response_id INTEGER PRIMARY KEY REFERENCES raw_response(id)
) STRICT;
CREATE TABLE IF NOT EXISTS observed_path (
    endpoint TEXT NOT NULL,
    origin TEXT NOT NULL,
    json_path TEXT NOT NULL,
    json_type TEXT NOT NULL,
    model_table TEXT NOT NULL,
    field_path TEXT NOT NULL,
    PRIMARY KEY (endpoint, origin, json_path, json_type, model_table, field_path)
) STRICT;
CREATE TABLE IF NOT EXISTS field_dictionary (
    scope TEXT NOT NULL,
    json_path TEXT NOT NULL,
    json_types TEXT NOT NULL,
    column_name TEXT,
    sqlite_type TEXT,
    unit TEXT,
    domain TEXT,
    nullable TEXT NOT NULL,
    meaning TEXT NOT NULL,
    PRIMARY KEY (scope, json_path)
) STRICT;
