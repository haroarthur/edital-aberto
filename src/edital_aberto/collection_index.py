"""What the collector needs to know about the archive, read from the index of the published tables."""
from functools import cached_property
from typing import NamedTuple

import duckdb

from .tables.archive import PARTS, Archive, index_file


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
        archive = Archive(source)
        try:
            catalog = archive.catalog()
        except FileNotFoundError:
            self.db.execute("""CREATE TABLE sightings (control VARCHAR, seen_at TIMESTAMPTZ, digest UBIGINT, publication TIMESTAMP,
                opening TIMESTAMP, deadline TIMESTAMP, mode UTINYINT, status UTINYINT, gone TIMESTAMPTZ, gone_by VARCHAR, history_at TIMESTAMPTZ, filename VARCHAR)""")
        else:
            self.first_day, self.days = catalog["first_day"], catalog["days"]
            # A record has one whole row in the edition of each month that touched it, so the last file name has the newest.
            paths = archive.files(index_file(folder, part) for folder in catalog["index"] for part in PARTS)
            self.db.read_parquet(paths, filename=True).create_view("sightings")

    def newest(self):
        return self.db.execute("SELECT strftime(timezone('UTC', max(seen_at)), '%Y-%m-%dT%H:%M:%S.%f+00:00') FROM sightings").fetchone()[0] or ""

    def oldest(self):
        return self.db.execute(f"SELECT min(publication)::DATE::VARCHAR FROM sightings WHERE control LIKE '{CONTROLS['compra']}'").fetchone()[0]

    def current(self, among, *args, still="true"):
        """The newest row of each record that has any row in a condition, when that row also meets it."""
        return {control: Entry(*entry) for control, *entry in self.db.execute(f"""
            SELECT {ENTRY} FROM (
                SELECT control, unnest(arg_max(struct_pack(history_at, deadline, digest, publication, opening, mode, status, gone, gone_by), filename))
                FROM sightings WHERE control IN (SELECT control FROM sightings WHERE {among}) GROUP BY control)
            WHERE {among} AND {still}""", args * 2).fetchall()}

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
