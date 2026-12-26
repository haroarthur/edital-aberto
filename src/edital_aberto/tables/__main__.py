"""Turn one day of the PNCP record into the published DuckLake database, merging each day by key."""
import argparse
import json
from datetime import date, timedelta
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import duckdb

from edital_aberto.model import DAY_KINDS, FIELDS, OPEN_KINDS, REGISTRY_KINDS, shaped
from edital_aberto.pncp.endpoints import ITEM_IMAGES, NAMES_A_FILE_SQL
from edital_aberto.tables import registries
from edital_aberto.tables.archive import (
    CATALOG,
    CURRENT_ROWS,
    SNAPSHOT_RETENTION_DAYS,
    attach_lake,
    catalog_info,
    load_extensions,
    month_ranges_sql,
    month_span,
    stage_catalog_and_records,
    stage_months_for_write,
)

EMPTY = dict(build=None, first_day=None, last_day=None, days=[], gaps=[], differences=None)
INDEX = """control VARCHAR, purchase VARCHAR, uf VARCHAR, seen_at TIMESTAMPTZ, digest UBIGINT, publication TIMESTAMP,
    opening TIMESTAMP, deadline TIMESTAMP, mode UTINYINT, status UTINYINT, gone TIMESTAMPTZ, gone_by VARCHAR,
    history_at TIMESTAMPTZ, days DATE[], checked_at TIMESTAMPTZ, months VARCHAR[], event_months VARCHAR[],
    has_item BOOLEAN, has_result BOOLEAN, has_gap BOOLEAN"""
ROWS = 'kind VARCHAR, purchase VARCHAR, entity VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, part_date DATE, data VARCHAR'
# Within the free GitHub machine: 4 processors, 16 GB of memory, 14 GB of disk.
LIMITS = dict(threads=4, memory_limit='4GB', max_temp_directory_size='8GB', preserve_insertion_order=False)


def sql(name):
    return files(__package__).joinpath(name).read_text(encoding='utf-8')


def kept_differences(before, today, day):
    """Keep each day's incomplete lists and only the latest undated comparison readings."""
    if today is None:
        return list(before) if before else None
    replaced = {(row.get('list'), row.get('day')) for row in today if row.get('day')}
    kept = [row for row in (before or [])
            if row.get('day') and row.get('day') != day and (row.get('list'), row.get('day')) not in replaced]
    kept.extend(today)
    return kept or None


def list_gaps(db, before):
    """List pages with no answer yet. They belong to no tender, so archive metadata names them."""
    answered = {url for (url,) in db.execute("SELECT url FROM answers WHERE scope = 'list' AND outcome <> 'failed'").fetchall()}
    failed = db.execute("""SELECT url, max(seen_at)::VARCHAR, arg_max(status, seen_at) FROM answers
        WHERE scope = 'list' AND outcome = 'failed' GROUP BY url ORDER BY url""").fetchall()
    gaps = {gap['url']: gap for gap in before} | {url: dict(url=url, visto_em=at, status=status) for url, at, status in failed}
    return [gap for url, gap in gaps.items() if url not in answered]


def init_lake(db):
    """Create the DuckLake schema on the first day: typed entity tables, records, changes and archive metadata."""
    existing = {name for (name,) in db.execute("SELECT table_name FROM information_schema.tables WHERE table_catalog = 'lake' AND table_schema = 'main'").fetchall()}
    if 'archive' not in existing:
        db.execute("CALL lake.set_option('parquet_compression', 'zstd')")
        db.execute('CREATE TABLE lake.archive (build VARCHAR, first_day DATE, last_day DATE, days DATE[], gaps VARCHAR, differences VARCHAR)')
        db.execute(f'CREATE TABLE lake.records ({INDEX})')
        db.execute("""CREATE TABLE lake.changes (
            day DATE, uf VARCHAR, kind VARCHAR, purchase VARCHAR, entity VARCHAR, url VARCHAR,
            seen_at TIMESTAMPTZ, data VARCHAR, previous VARCHAR)""")
        db.execute('ALTER TABLE lake.changes SET PARTITIONED BY (year(day), month(day))')
    db.execute(f'CREATE TEMP TABLE empty_rows ({ROWS})')
    for kind in REGISTRY_KINDS:
        if kind not in existing:
            db.execute(f'CREATE TABLE lake.{kind} AS SELECT * EXCLUDE (kind, purchase) FROM ({shaped(kind, "empty_rows")}) LIMIT 0')
    for kind in DAY_KINDS:
        if kind in existing:
            columns = set(table_columns(db, kind))
            added = [f for f in FIELDS if f['entity'] == kind and f['column'] and f['column'] not in columns]
            if added:
                # DuckLake cannot compact a table that gains a column while it holds rows of it in the catalog.
                db.execute(f"CALL lake.set_option('data_inlining_row_limit', 0, table_name => '{kind}')")
            for f in added:
                db.execute(f'''ALTER TABLE lake.{kind} ADD COLUMN "{f['column']}" {f['type']}''')
            continue
        if kind in OPEN_KINDS:
            db.execute(f'CREATE TABLE lake.{kind} AS SELECT * EXCLUDE (kind) FROM ({shaped(kind, "empty_rows", extra=", part_date")}) LIMIT 0')
            db.execute(f'ALTER TABLE lake.{kind} SET PARTITIONED BY (year(part_date), month(part_date))')
            db.execute(f'ALTER TABLE lake.{kind} SET SORTED BY (part_date, purchase, entity)')
        else:
            db.execute(f'CREATE TABLE lake.{kind} AS SELECT * EXCLUDE (kind) FROM ({shaped(kind, "empty_rows")}) LIMIT 0')
            db.execute(f'ALTER TABLE lake.{kind} SET PARTITIONED BY (year(seen_at), month(seen_at))')


def table_columns(db, table):
    return [row[0] for row in db.execute(f'DESCRIBE lake.{table}').fetchall()]


def merge_table(db, table, source, keys, month_bound=None):
    """Merge changed/new rows from source into lake.<table> by keys, bounded by month_bound when given."""
    cols = table_columns(db, table)
    quoted = [f'"{col}"' for col in cols]
    on = ' AND '.join(f'target."{k}" = source."{k}"' for k in keys)
    if month_bound:
        on = f'({month_bound}) AND {on}'
    updates = ', '.join(f'"{c}" = source."{c}"' for c in cols if c not in keys)
    insert_cols = ', '.join(quoted)
    insert_vals = ', '.join(f'source."{c}"' for c in cols)
    db.execute(f"""MERGE INTO lake.{table} AS target USING {source} AS source ON {on}
        WHEN MATCHED THEN UPDATE SET {updates}
        WHEN NOT MATCHED THEN INSERT ({insert_cols}) VALUES ({insert_vals})""")


def _pending_delete_ratios(db, table, delete_threshold):
    """Return distinct active delete ratios >= delete_threshold for `table`, highest first."""
    rows = db.execute("""
        SELECT DISTINCT (sum(dl.delete_count)::DOUBLE / df.record_count) AS ratio
        FROM __ducklake_metadata_lake.ducklake_data_file df
        JOIN __ducklake_metadata_lake.ducklake_table t ON t.table_id = df.table_id
        JOIN __ducklake_metadata_lake.ducklake_delete_file dl
          ON dl.data_file_id = df.data_file_id AND dl.end_snapshot IS NULL
        WHERE df.end_snapshot IS NULL AND t.end_snapshot IS NULL
          AND t.table_name = ? AND df.record_count > 0
        GROUP BY df.data_file_id, df.record_count
        HAVING (sum(dl.delete_count)::DOUBLE / df.record_count) >= ?
        ORDER BY ratio DESC
    """, [table, delete_threshold]).fetchall()
    return [r[0] for r in rows]


def compact_lake(db, *, delete_threshold=0.1, retention_days=SNAPSHOT_RETENTION_DAYS, max_compacted_files=4, registry_kinds=()):
    """Compact one table at a time in bounded steps so neither rewrites nor merges process all months at once."""
    for table in (*DAY_KINDS, *registry_kinds, 'records', 'changes'):
        # Step down from the highest active delete ratio to delete_threshold so each call rewrites
        # only the top file(s) instead of rewriting every month of the table at once.
        while True:
            ratios = _pending_delete_ratios(db, table, delete_threshold)
            if not ratios:
                break
            step = max(delete_threshold, ratios[0] - 1e-6)
            if not db.execute(f"CALL ducklake_rewrite_data_files('lake', '{table}', delete_threshold => {step})").fetchall():
                break
            if retention_days == 0:
                db.execute("CALL ducklake_expire_snapshots('lake', older_than => now())")
                db.execute("CALL ducklake_cleanup_old_files('lake', cleanup_all => true)")
        # Let DuckLake also rewrite any file whose catalog-inlined deletions (<= 10 rows/statement) cross delete_threshold.
        if db.execute(f"CALL ducklake_rewrite_data_files('lake', '{table}', delete_threshold => {delete_threshold})").fetchall() and retention_days == 0:
            db.execute("CALL ducklake_expire_snapshots('lake', older_than => now())")
            db.execute("CALL ducklake_cleanup_old_files('lake', cleanup_all => true)")
        # Produce at most max_compacted_files merged files per call (each joining any number of files of one month).
        while db.execute(f"CALL ducklake_merge_adjacent_files('lake', '{table}', max_compacted_files => {int(max_compacted_files)})").fetchall():
            if retention_days == 0:
                db.execute("CALL ducklake_expire_snapshots('lake', older_than => now())")
                db.execute("CALL ducklake_cleanup_old_files('lake', cleanup_all => true)")
    if retention_days is not None:
        if retention_days == 0:
            db.execute("CALL ducklake_expire_snapshots('lake', older_than => now())")
        else:
            db.execute(f"CALL ducklake_expire_snapshots('lake', older_than => now() - INTERVAL '{int(retention_days)} days')")
        db.execute("CALL ducklake_cleanup_old_files('lake', cleanup_all => true)")


PURCHASE_DEDUCTIONS = {
    'existeResultado': ('BOOLEAN', 'result'),
    'orcamentoSigilosoCodigo': ('BIGINT', 'budget'),
    'orcamentoSigilosoDescricao': ('VARCHAR', 'budget_description'),
}
CONTRACT_TYPE = {
    'tipoContrato_descricao': ('descricao', 'description', 'VARCHAR'),
    'tipoContrato_statusAtivo': ('statusAtivo', 'active', 'BOOLEAN'),
}


def projected(kind, rows):
    if kind == 'price_record':
        rows = f"""(SELECT s.*, coalesce(d.detail, b.detalhe::VARCHAR) AS detail FROM {rows} s
            LEFT JOIN details d USING (entity)
            LEFT JOIN (FROM before WHERE kind = 'price_record') b USING (purchase, entity))"""
        return shaped(kind, rows, extra=', part_date', derived={'detalhe': 'detail::JSON'}, completion='detail')
    if kind == 'purchase':
        fields = {name: f"coalesce(try_cast(data->>'{name}' AS {type_}), try_cast(deductions->>'{name}' AS {type_}))"
                  for name, (type_, _) in PURCHASE_DEDUCTIONS.items()}
        entries = ', '.join(f"'{name}', CASE WHEN s.data->>'{name}' IS NULL THEN "
                            f"CASE WHEN runs.owner IS NULL THEN b.deducoes->'{name}' ELSE to_json(f.{fact}) END END"
                            for name, (_, fact) in PURCHASE_DEDUCTIONS.items())
        rows = f"""(SELECT s.*, nullif(json_merge_patch('{{}}', json_object({entries})), '{{}}'::JSON) AS deductions
            FROM {rows} s LEFT JOIN purchase_item_facts f USING (purchase)
            LEFT JOIN (SELECT DISTINCT owner FROM answers WHERE kind = 'item') runs ON runs.owner = s.purchase
            LEFT JOIN (FROM before WHERE kind = 'purchase') b ON b.purchase = s.purchase)"""
        return shaped(kind, rows, extra=', part_date', derived=fields | {'deducoes': 'deductions'})
    if kind == 'contract':
        fields = {column: f"coalesce(t.{list_field}, try_cast(s.data->>'$.tipoContrato.{raw}' AS {type_}))"
                  for column, (raw, list_field, type_) in CONTRACT_TYPE.items()}
        source = f"(SELECT s.*, {', '.join(f'{expr} AS {column}' for column, expr in fields.items())} FROM {rows} s " \
                 "LEFT JOIN contract_types t ON t.id = try_cast(s.data->>'$.tipoContrato.id' AS BIGINT))"
        return shaped(kind, source, extra=', part_date', derived={col: col for col in fields})
    if kind == 'item':
        template = f"{ITEM_IMAGES.api}/v1" + ITEM_IMAGES.path.format(cnpj='{}', year='{}', sequence='{}', item='{}')
        address = f"""CASE WHEN json_type(data, '$.imagem') IN ('UBIGINT', 'BIGINT') AND try_cast(data->>'imagem' AS BIGINT) > 0
            THEN format('{template}', left(purchase, 14), split_part(purchase, '/', 2),
                try_cast(substr(purchase, 18, 6) AS BIGINT), try_cast(entity AS BIGINT)) END"""
        return shaped(kind, rows, extra=', part_date', derived={'urlImagem': address})
    return shaped(kind, rows, extra=', part_date')


def refresh_contract_types(db):
    db.execute('''CREATE TEMP TABLE refreshed_types AS SELECT c.purchase, c.entity,
        coalesce(t.description, c.data->>'$.tipoContrato.descricao') AS description,
        coalesce(t.active, try_cast(c.data->>'$.tipoContrato.statusAtivo' AS BOOLEAN)) AS active
        FROM lake.contract c LEFT JOIN contract_types t ON t.id = c.tipoContrato_id
        WHERE c.tipoContrato_descricao IS DISTINCT FROM description OR c.tipoContrato_statusAtivo IS DISTINCT FROM active''')
    db.execute('''UPDATE lake.contract AS c SET tipoContrato_descricao = r.description, tipoContrato_statusAtivo = r.active
        FROM refreshed_types r WHERE (c.purchase, c.entity) = (r.purchase, r.entity)''')


def add_day(root, path, differences, *, published=None, compact=True, retention_days=SNAPSHOT_RETENTION_DAYS, allow_http=False):
    day = date(int(path.parent.parent.name), int(path.parent.name), int(path.stem))
    if published is not None:
        stage_catalog_and_records(published, root, allow_http=allow_http)
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root, prefix='.dia-') as scratch, duckdb.connect(f'{scratch}/day.duckdb', config=LIMITS) as db:
        db.execute("SET TimeZone = 'UTC'")
        load_extensions(db, remote=False)
        attach_lake(db, root, alias='lake', read_only=False)
        init_lake(db)
        before = catalog_info(db, 'lake') or EMPTY
        if before['last_day'] and str(day) <= before['last_day']:
            raise ValueError('esse dia, ou um posterior, já está nas tabelas; para refazer, use um destino novo')
        db.execute(CURRENT_ROWS)
        first = before['first_day'] or db.execute("""SELECT coalesce(min(strptime(regexp_extract(url, 'dataInicial=([0-9]{8})', 1), '%Y%m%d')::DATE), ?)::VARCHAR
            FROM read_parquet(?) WHERE route = 'updates'""", [day, str(path)]).fetchone()[0]
        for name, value in dict(answers_file=str(path), first_day=first, day=day, next_day=day + timedelta(days=1)).items():
            db.execute(f'SET VARIABLE {name} = ?', [value])
        db.execute(NAMES_A_FILE_SQL)
        db.execute(sql('answers.sql'))
        domains, changed_types, registry_kinds = registries.prepare(db, path)

        # Stage and bound contiguous month spans independently for OPEN_KINDS (by deadline part_date), event (by seen_at), and changes (by day).
        part_months = set()
        for (m,) in db.execute("""SELECT DISTINCT unnest(months) FROM known
                WHERE purchase IS NULL AND months IS NOT NULL
                  AND control IN (SELECT purchase FROM today)""").fetchall():
            if m:
                part_months.add(m)
        for (m,) in db.execute("""SELECT DISTINCT strftime(coalesce(r.deadline::DATE, k.deadline::DATE, timezone('UTC', t.seen_at)::DATE), '%Y-%m')
                FROM (SELECT purchase, min(seen_at) AS seen_at FROM today GROUP BY purchase) t
                LEFT JOIN known k ON k.control = t.purchase
                LEFT JOIN records r ON r.control = t.purchase""").fetchall():
            if m:
                part_months.add(m)
        if not part_months:
            part_months.add(day.strftime('%Y-%m'))
        staged_part_months = month_span(part_months)

        event_months = {day.strftime('%Y-%m'), (day + timedelta(days=1)).strftime('%Y-%m')}
        for (m,) in db.execute("""SELECT DISTINCT unnest(event_months) FROM known
                WHERE purchase IS NULL AND event_months IS NOT NULL
                  AND control IN (SELECT purchase FROM today WHERE kind = 'event')""").fetchall():
            if m:
                event_months.add(m)
        for (m,) in db.execute("SELECT DISTINCT strftime(timezone('UTC', seen_at), '%Y-%m') FROM today WHERE kind = 'event' AND seen_at IS NOT NULL").fetchall():
            if m:
                event_months.add(m)
        staged_event_months = month_span(event_months)
        changes_months = [day.strftime('%Y-%m')]

        if published is not None:
            stage_months_for_write(published, root, staged_part_months, allow_http=allow_http, db=db, tables=set(OPEN_KINDS))
            stage_months_for_write(published, root, staged_event_months, allow_http=allow_http, db=db, tables={'event'})
            stage_months_for_write(published, root, changes_months, allow_http=allow_http, db=db, tables={'changes'})
            if changed_types:
                stage_months_for_write(published, root, None, allow_http=allow_http, db=db, tables={'contract'})

        part_bound = month_ranges_sql(staged_part_months, 'part_date', date_type=True)
        target_bound = month_ranges_sql(staged_part_months, 'target.part_date', date_type=True)
        event_bound = month_ranges_sql(staged_event_months, 'e.seen_at')

        # Load the previous state of every tender touched today, bounded to the contiguous staged_part_months span (months outside it stay unloaded).
        unions = ' UNION ALL '.join(
            f"SELECT '{kind}' AS kind, purchase, entity, url, seen_at, part_date, data, "
            f"{'deducoes' if kind == 'purchase' else 'NULL::JSON'} AS deducoes, "
            f"{'detalhe' if kind == 'price_record' else 'NULL::JSON'} AS detalhe FROM lake.{kind} "
            f"WHERE ({part_bound}) AND purchase IN (SELECT purchase FROM today)" for kind in OPEN_KINDS)
        db.execute(f'CREATE TABLE before AS {unions}')
        db.execute(sql('day.sql'))

        # Stage all entity deltas, events, changes, and metadata in temporary tables before opening the atomic write transaction.
        staged_counts = {}
        delete_counts = {}
        for kind in OPEN_KINDS:
            if kind != 'purchase':
                db.execute(f"""CREATE OR REPLACE TEMP TABLE del_{kind} AS
                    SELECT b.purchase, b.entity FROM before b
                    WHERE b.kind = '{kind}'
                      AND NOT EXISTS (SELECT 1 FROM state s WHERE s.kind = '{kind}' AND s.purchase = b.purchase AND s.entity = b.entity)""")
                delete_counts[kind] = db.execute(f'SELECT count(*) FROM del_{kind}').fetchone()[0]
            # A read that only completes a record changes no data, so it is staged for itself.
            completed = {'purchase': "OR s.purchase IN (SELECT owner FROM answers WHERE kind = 'item')",
                         'price_record': 'OR s.entity IN (SELECT entity FROM details)'}.get(kind, '')
            changed_rows = f"""(SELECT s.* FROM state s
                LEFT JOIN before b ON b.kind = s.kind AND b.purchase = s.purchase AND b.entity = s.entity
                WHERE s.kind = '{kind}' AND (b.purchase IS NULL OR b.data IS DISTINCT FROM s.data OR b.seen_at IS DISTINCT FROM s.seen_at
                    OR b.url IS DISTINCT FROM s.url OR b.part_date IS DISTINCT FROM s.part_date {completed}))"""
            db.execute(f"CREATE OR REPLACE TEMP TABLE staged_{kind} AS SELECT * EXCLUDE (kind) FROM ({projected(kind, changed_rows)})")
            staged_counts[kind] = db.execute(f'SELECT count(*) FROM staged_{kind}').fetchone()[0]

        new_events = f"""(SELECT t.kind, t.purchase, t.entity, t.url, t.seen_at, t.data
            FROM today t
            WHERE t.kind = 'event' AND t.data IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM lake.event e WHERE ({event_bound}) AND e.purchase = t.purchase AND e.data = t.data))"""
        db.execute(f"CREATE OR REPLACE TEMP TABLE staged_events AS SELECT * EXCLUDE (kind) FROM ({shaped('event', new_events)}) ORDER BY purchase, seen_at, entity")
        event_count = db.execute('SELECT count(*) FROM staged_events').fetchone()[0]
        index_count = db.execute('SELECT count(*) FROM index_rows').fetchone()[0]

        catalog = dict(
            build=before['build'] or uuid4().hex,
            first_day=first,
            last_day=str(day),
            days=[*before['days'], str(day)],
            gaps=list_gaps(db, before['gaps']),
            differences=kept_differences(before['differences'], differences, str(day)),
        )

        # Apply the entire day atomically in one DuckLake transaction.
        db.execute('BEGIN TRANSACTION')
        try:
            for kind in OPEN_KINDS:
                if kind != 'purchase' and delete_counts.get(kind):
                    db.execute(f"""DELETE FROM lake.{kind} AS target
                        USING del_{kind} gone
                        WHERE ({target_bound}) AND target.purchase = gone.purchase AND target.entity = gone.entity""")
                if staged_counts[kind]:
                    merge_table(db, kind, f'staged_{kind}', ('purchase', 'entity'), month_bound=target_bound)
            registries.apply(db, domains, registry_kinds)
            if changed_types:
                refresh_contract_types(db)
            if event_count:
                db.execute('INSERT INTO lake.event SELECT * FROM staged_events')
            db.execute("""INSERT INTO lake.changes
                SELECT getvariable('day')::DATE AS day, n.uf, d.kind, d.purchase, d.entity, d.url, d.seen_at, d.data, d.previous
                FROM day_rows d JOIN tenders n USING (purchase)
                WHERE d.changed
                ORDER BY n.uf, d.purchase, d.seen_at, d.kind, d.entity""")
            if index_count:
                merge_table(db, 'records', 'index_rows', ('control',))
            db.execute('DELETE FROM lake.archive')
            db.execute(
                'INSERT INTO lake.archive VALUES (?, ?::DATE, ?::DATE, ?::DATE[], ?, ?)',
                [catalog['build'], catalog['first_day'], catalog['last_day'], catalog['days'],
                 json.dumps(catalog['gaps'], ensure_ascii=False),
                 None if catalog['differences'] is None else json.dumps(catalog['differences'], ensure_ascii=False)],
            )
            db.execute('COMMIT')
        except Exception:
            db.execute('ROLLBACK')
            raise

        if compact:
            compact_lake(db, delete_threshold=0.1, retention_days=retention_days, registry_kinds=sorted(registry_kinds))
        db.execute('DETACH lake')
    (root / 'fields.csv').write_bytes(files('edital_aberto.model').joinpath('fields.csv').read_bytes())


def build(root, paths, published=None, differences=None, *, compact=True, retention_days=SNAPSHOT_RETENTION_DAYS, allow_http=False):
    root = Path(root)
    for i, path in enumerate(paths):
        is_last = i == len(paths) - 1
        # During a multi-day rebuild into a new database (no readers yet), compact at each month turn
        # and expire intermediate snapshots immediately so replaced files do not pile up on disk.
        month_turn = (not is_last) and published is None and path.parent != paths[i + 1].parent
        should_compact = compact and (is_last or month_turn)
        step_retention = 0 if (month_turn and not is_last) else retention_days
        add_day(root, path, differences if is_last else None,
                published=published if i == 0 else None,
                compact=should_compact,
                retention_days=step_retention,
                allow_http=allow_http)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--day', type=Path, help='responses/AAAA/MM/DD.parquet')
    source.add_argument('--rebuild', type=Path, help='pasta responses; destino vazio')
    parser.add_argument('--published', help='endereço ou pasta do acervo até a véspera; sem isso, o próprio destino')
    parser.add_argument('--report', type=Path, help='resultado da coleta desse dia, em JSON')
    args = parser.parse_args()
    if args.rebuild and (args.published or (args.destination / CATALOG).exists()):
        parser.error('para refazer, use um destino novo e nenhuma tabela publicada')
    paths = [args.day] if args.day else sorted(args.rebuild.glob('*/*/*.parquet'))
    if not paths:
        parser.error('nenhum dia no registro')
    build(args.destination, paths, args.published,
          json.loads(args.report.read_bytes())['gaps']['differences'] if args.report else None)


if __name__ == '__main__':
    main()
