"""What the collector needs to know about the archive, read from the DuckLake records table."""
from functools import cached_property
from typing import NamedTuple

import duckdb

from .tables.archive import attach_lake, catalog_exists, catalog_info, load_extensions, parse_source


class Entry(NamedTuple):
    history_at: str
    deadline: str
    digest: int | None


ENTRY = """control, coalesce(strftime(timezone('UTC', history_at), '%Y-%m-%dT%H:%M:%S.%f+00:00'), ''),
    coalesce(strftime(deadline, '%Y-%m-%dT%H:%M:%S'), ''), CASE WHEN gone IS NULL THEN digest END"""
CONTROLS = {"compra": "%-1-______/____", "contrato": "%-2-______/____"}


class Index:
    def __init__(self, source, spill):
        self.db = duckdb.connect(config={"threads": 2, "memory_limit": "4GB", "temp_directory": str(spill)})
        self.first_day, self.days = None, []
        remote, _ = parse_source(source)
        # Only a missing catalog (local absent or HTTP 404) means an empty archive; any read failure stops the run.
        if not catalog_exists(source):
            self.db.execute("""CREATE TABLE sightings (control VARCHAR, seen_at TIMESTAMPTZ, digest UBIGINT, publication TIMESTAMP,
                opening TIMESTAMP, deadline TIMESTAMP, mode UTINYINT, status UTINYINT, gone TIMESTAMPTZ, gone_by VARCHAR, history_at TIMESTAMPTZ)""")
            return
        load_extensions(self.db, remote=remote)
        attach_lake(self.db, source, alias="lake", read_only=True)
        catalog = catalog_info(self.db, "lake")
        if catalog is None:
            raise ValueError("o catálogo do acervo está vazio ou corrompido")
        self.first_day, self.days = catalog["first_day"], catalog["days"]
        self.db.execute("CREATE VIEW sightings AS SELECT * FROM lake.records")

    def invoice_contracts(self):
        if not self.days:
            return []
        return self.db.execute("""SELECT DISTINCT control FROM lake.event e JOIN sightings s
            ON s.control = e.contratoOrgaoCnpj || '-2-' || lpad(e.contratoSequencial::VARCHAR, 6, '0') || '/' || e.contratoAno
            WHERE e.categoriaLogManutencao = 15 AND (s.gone IS NULL OR s.gone_by = 'list')""").fetchall()

    def newest(self):
        return self.db.execute("SELECT strftime(timezone('UTC', max(seen_at)), '%Y-%m-%dT%H:%M:%S.%f+00:00') FROM sightings").fetchone()[0] or ""

    def oldest(self):
        return self.db.execute(f"SELECT min(publication)::DATE::VARCHAR FROM sightings WHERE control LIKE '{CONTROLS['compra']}'").fetchone()[0]

    def current(self, among, *args, still="true"):
        """The rows meeting the filter and still-active condition from the merged lake.records table."""
        return {control: Entry(*entry) for control, *entry in self.db.execute(f"""
            SELECT {ENTRY} FROM sightings WHERE ({among}) AND ({still})""", list(args)).fetchall()}

    def known(self, controls):
        return self.current("control IN (SELECT unnest(?))", list(controls)) if controls else {}

    @cached_property
    def tender_hashes(self):
        self.db.execute(f"CREATE TEMP TABLE tender_hashes AS SELECT DISTINCT hash(control) AS hash FROM sightings WHERE control LIKE '{CONTROLS['compra']}'")
        return "tender_hashes"

    def tenders(self, controls):
        """Which of these tenders are in the archive. Most contracts are of none, and a set in memory says so without a scan."""
        return {control for control, in self.db.execute(
            f"SELECT control FROM (SELECT unnest(?) AS control) WHERE hash(control) IN (SELECT hash FROM {self.tender_hashes})",
            [list(controls)]).fetchall()} if controls else set()

    def open_at(self, moment, end):
        """The tenders that the list of open proposals must show at a moment."""
        return self.current(f"control LIKE '{CONTROLS['compra']}' AND deadline > ?::TIMESTAMP AND deadline < ?::TIMESTAMP AND opening <= ?::TIMESTAMP",
                            moment, end, moment, still="status = 1 AND (gone IS NULL OR gone_by = 'list')")

    def published(self, kind, mode, start, stop):
        """The records that a list by publication must show. One whose own address still answers may yet be deleted."""
        return self.current(f"control LIKE '{CONTROLS[kind]}' AND publication >= ? AND publication < ? AND (?::INT IS NULL OR mode = ?)",
                            start, stop, mode, mode, still="(gone IS NULL OR gone_by = 'list')")

    def digests(self, body):
        return dict(self.db.execute("""
            SELECT coalesce(row->>'numeroControlePNCPAta', row->>'numeroControlePNCP'), md5_number_lower(json(row)::VARCHAR)
            FROM (SELECT unnest(from_json(json(?)->'data', '["JSON"]')) AS row)""", [body.decode()]).fetchall())
