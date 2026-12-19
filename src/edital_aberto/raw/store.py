"""Immutable capture bytes and the request metadata needed to replay them."""
import base64
import hashlib
from dataclasses import asdict, dataclass, field

from ..pncp.identifiers import canonical_json, read_json, require

SCHEMA = """
CREATE TABLE IF NOT EXISTS endpoint (
    name TEXT PRIMARY KEY,
    api_base TEXT NOT NULL,
    path TEXT NOT NULL,
    parameters_json TEXT NOT NULL CHECK (json_valid(parameters_json)),
    paging_json TEXT CHECK (paging_json IS NULL OR json_valid(paging_json)),
    shape TEXT NOT NULL,
    model_table TEXT,
    empty_statuses_json TEXT NOT NULL CHECK (json_valid(empty_statuses_json)),
    not_found_message TEXT,
    empty_meaning TEXT NOT NULL,
    horizon_years INTEGER
) STRICT;
CREATE TABLE IF NOT EXISTS observation_batch (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL UNIQUE,
    observed_at TEXT NOT NULL,
    note TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0,1))
) STRICT;
CREATE TABLE IF NOT EXISTS raw_response (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES observation_batch(id),
    endpoint TEXT REFERENCES endpoint(name),
    procurement_control TEXT,
    url TEXT,
    parameters_json TEXT NOT NULL CHECK (json_valid(parameters_json)),
    route_json TEXT NOT NULL CHECK (json_valid(route_json)),
    headers_json TEXT NOT NULL CHECK (json_valid(headers_json)),
    status INTEGER,
    observed_at TEXT NOT NULL,
    sha256 TEXT CHECK (length(sha256) = 64),
    body BLOB,
    origin TEXT NOT NULL CHECK (origin IN ('http', 'saved', 'not_made')),
    hints_json TEXT NOT NULL CHECK (json_valid(hints_json)),
    CHECK ((origin = 'not_made' AND status IS NULL AND body IS NULL AND sha256 IS NULL) OR
           (origin = 'saved' AND body IS NOT NULL AND sha256 IS NOT NULL) OR
           (origin = 'http' AND status IS NOT NULL AND body IS NOT NULL AND sha256 IS NOT NULL AND endpoint IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS raw_by_procurement ON raw_response(procurement_control, endpoint, id);
"""


@dataclass(frozen=True)
class Capture:
    endpoint: str | None
    observed_at: str
    origin: str
    body: bytes | None
    status: int | None = None
    control: str | None = None
    url: str | None = None
    parameters: dict = field(default_factory=dict)
    route: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)
    hints: dict = field(default_factory=dict)

    @property
    def sha256(self):
        return None if self.body is None else hashlib.sha256(self.body).hexdigest()

    def fixture(self):
        row = asdict(self)
        row["body"] = None if self.body is None else base64.b64encode(self.body).decode("ascii")
        return {"capture": row, "sha256": self.sha256}

    @classmethod
    def from_fixture(cls, line):
        row = line["capture"]
        body = row["body"]
        capture = cls(**(row | {"body": None if body is None else base64.b64decode(body, validate=True)}))
        require(capture.sha256 == line["sha256"], "SHA-256 da captura não confere")
        return capture


def add_batch(db, label, observed_at, note="", completed=0, *, batch_id=None):
    return db.execute("INSERT INTO observation_batch(id, label, observed_at, note, completed) VALUES (?,?,?,?,?)",
                      (batch_id, label, observed_at, note, completed)).lastrowid


def finish_batch(db, batch):
    db.execute("UPDATE observation_batch SET completed=1 WHERE id=?", (batch,))


def add_capture(db, batch, capture, *, capture_id=None):
    return db.execute("""INSERT INTO raw_response(id,batch_id,endpoint,procurement_control,url,parameters_json,
        route_json,headers_json,status,observed_at,sha256,body,origin,hints_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (capture_id, batch, capture.endpoint, capture.control, capture.url, canonical_json(capture.parameters),
         canonical_json(capture.route), canonical_json(capture.headers), capture.status, capture.observed_at,
         capture.sha256, capture.body, capture.origin, canonical_json(capture.hints))).lastrowid


def read_capture(row):
    capture = Capture(row["endpoint"], row["observed_at"], row["origin"], row["body"], row["status"],
                      row["procurement_control"], row["url"], *(read_json(row[k]) for k in (
                          "parameters_json", "route_json", "headers_json", "hints_json")))
    require(capture.sha256 == row["sha256"], f"SHA-256 bruto divergente na resposta {row['id']}")
    return capture


def export_fixture(db, stream):
    for batch in db.execute("SELECT * FROM observation_batch ORDER BY id"):
        print(canonical_json({"batch": dict(batch)}), file=stream)
        for row in db.execute("SELECT * FROM raw_response WHERE batch_id=? ORDER BY id", (batch["id"],)):
            print(canonical_json(read_capture(row).fixture() | {"id": row["id"]}), file=stream)


def import_fixture(db, stream):
    batch = None
    for line in stream:
        row = read_json(line)
        if "batch" in row:
            metadata = row["batch"]
            batch = add_batch(db, metadata["label"], metadata["observed_at"], metadata.get("note", ""),
                              metadata.get("completed", 0), batch_id=metadata.get("id"))
        else:
            require(batch is not None, "captura sem lote de observação")
            add_capture(db, batch, Capture.from_fixture(row), capture_id=row.get("id"))
