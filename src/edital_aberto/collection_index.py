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

    def registry_references(self, after):
        """Look for disclosed public organizations, not CNPJs that identify suppliers."""
        if not self.days or self.days[-1] == after:
            return after, set(), set()
        refs = self.db.execute("""
            WITH refs AS (
                SELECT unnest([
                    struct_pack(cnpj := coalesce(data->>'$.orgaoEntidade.cnpj', data->>'cnpjOrgao'),
                        code := coalesce(data->>'$.unidadeOrgao.codigoUnidade', data->>'codigoUnidadeOrgao')),
                    struct_pack(cnpj := coalesce(data->>'$.orgaoSubRogado.cnpj', data->>'cnpjOrgaoSubrogado'),
                        code := coalesce(data->>'$.unidadeSubRogada.codigoUnidade', data->>'codigoUnidadeOrgaoSubrogado')),
                    struct_pack(cnpj := coalesce(data->>'$.orgaoSucedido.cnpj', data->>'cnpjOrgaoCompraSucedido'),
                        code := coalesce(data->>'$.unidadeOrgaoSucedido.codigoUnidade', data->>'codigoUnidadeSucedida')),
                    struct_pack(cnpj := data->>'$.orgaoParteEnvolvida.cnpj', code := data->>'$.unidadeOrgaoParteEnvolvida.codigoUnidade')
                ]) AS ref FROM lake.changes
                WHERE day > coalesce(?::DATE, '-infinity') AND kind IN ('purchase', 'price_record', 'contract') AND data IS NOT NULL
            )
            SELECT DISTINCT ref.cnpj, nullif(ref.code, '') FROM refs WHERE regexp_full_match(ref.cnpj, '[A-Z0-9]{12}[0-9]{2}')
            """, [after]).fetchall()
        existing = {name for name, in self.db.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog = 'lake'").fetchall()}
        published = {key for table in ('organization', 'unit') if table in existing
                     for key, in self.db.execute(f'SELECT entity FROM lake.{table}').fetchall()}
        keys = {cnpj for cnpj, _ in refs} | {f'{cnpj}/{unit}' for cnpj, unit in refs if unit}
        return self.days[-1], keys, published

    def digests(self, body):
        return dict(self.db.execute("""
            SELECT coalesce(row->>'numeroControlePNCPAta', row->>'numeroControlePNCP'), md5_number_lower(json(row)::VARCHAR)
            FROM (SELECT unnest(from_json(json(?)->'data', '["JSON"]')) AS row)""", [body.decode()]).fetchall())
