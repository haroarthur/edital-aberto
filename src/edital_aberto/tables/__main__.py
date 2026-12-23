"""Compile the PNCP record into Parquet tables and local MCP downloads."""
import argparse
import json
from datetime import date, timedelta
from importlib.resources import files
from pathlib import Path

import duckdb

from edital_aberto.pncp.identifiers import UFS

KINDS = ('purchase', 'item', 'result', 'document', 'event', 'contract', 'price_record', 'amendment', 'gap')
COLUMNS = 'kind VARCHAR, purchase VARCHAR, entity VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, data VARCHAR'
CONTROL = r'[A-Z0-9]{12}[0-9]{2}-1-[0-9]{6}/[0-9]{4}'
ORDER = 'kind, purchase, entity, seen_at, url, data'


def export(db, path, select, args=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix('.tmp')
    db.execute(f'COPY ({select}) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)', [str(scratch), *args])
    scratch.replace(path)


def publish(db, root, day):
    output = root / 'public'
    for kind in KINDS:
        export(db, root / 'daily' / day.isoformat() / f'{kind}.parquet',
               f'SELECT * FROM daily_rows WHERE kind = ? ORDER BY {ORDER}', [kind])
    db.execute("""CREATE TEMP TABLE states AS
        SELECT purchase, upper(json_extract_string(data, '$.unidadeOrgao.ufSigla')) AS uf,
               try_cast(json_extract_string(data, '$.dataEncerramentoProposta') AS TIMESTAMP) AS deadline,
               try_cast(json_extract_string(data, '$.dataAberturaProposta') AS TIMESTAMP) AS opening,
               json_extract_string(data, '$.situacaoCompraId') AS status
        FROM current_rows WHERE kind = 'purchase'""")
    next_day = day + timedelta(days=1)
    for uf in sorted(UFS):
        export(db, output / 'open' / f'{uf}.parquet', f"""
            SELECT r.* FROM current_rows r LEFT JOIN states s USING (purchase)
            WHERE (s.uf = ? AND s.deadline >= ? AND s.opening <= ? AND s.status IS NOT DISTINCT FROM '1')
               OR (r.kind = 'gap' AND r.purchase IS NULL)
            ORDER BY {ORDER}""", [uf, next_day, next_day])
        export(db, output / 'changes' / day.isoformat() / f'{uf}.parquet', f"""
            SELECT c.* FROM daily_rows c LEFT JOIN states s USING (purchase)
            WHERE (s.uf = ? OR (c.kind = 'gap' AND c.purchase IS NULL))
              AND (c.kind = 'gap' OR c.data IS DISTINCT FROM c.previous)
            ORDER BY {ORDER}""", [uf])
    for (purchase,) in db.execute('SELECT DISTINCT purchase FROM daily_rows WHERE purchase IS NOT NULL').fetchall():
        cnpj, _, tail = purchase.split('-')
        sequence, year = tail.split('/')
        export(db, output / 'tender' / cnpj / year / f'{sequence}.parquet',
               f'''SELECT * FROM current_rows WHERE purchase = ?
                   OR (kind = 'gap' AND purchase IS NULL) ORDER BY {ORDER}''', [purchase])
    manifest = output / 'catalog.json'
    scratch = manifest.with_suffix('.tmp')
    scratch.write_text(json.dumps(dict(first_day=db.execute('SELECT min(day)::VARCHAR FROM days').fetchone()[0],
                                      last_day=day.isoformat())))
    scratch.replace(manifest)
    db.execute('DROP TABLE states')


def apply_day(db, root, path):
    day = date(int(path.parent.parent.name), int(path.parent.name), int(path.stem))
    last = db.execute('SELECT max(day) FROM days').fetchone()[0]
    if last is not None and day < last:
        raise ValueError('dias do registro fora de ordem; refaça as tabelas')
    db.execute('BEGIN')
    try:
        db.execute('''CREATE TEMP TABLE daily_rows AS SELECT *, NULL::VARCHAR AS previous FROM current_rows WHERE false''')
        if last == day:
            # The day is immutable. Re-emit the same day after a partial publication.
            db.execute('INSERT INTO daily_rows SELECT kind,purchase,entity,url,seen_at,data,previous FROM daily WHERE day = ?', [day])
        else:
            first = db.execute('SELECT min(day) FROM days').fetchone()[0] or day
            db.execute(files(__package__).joinpath('day.sql').read_text(encoding='utf-8'), [str(path), first])
            db.execute(f"""INSERT INTO daily_rows
                SELECT i.*, r.data AS previous FROM incoming i LEFT JOIN current_rows r
                ON r.kind=i.kind AND r.purchase IS NOT DISTINCT FROM i.purchase AND r.entity=i.entity
                WHERE i.entity IS NOT NULL AND (
                    regexp_full_match(i.purchase, '{CONTROL}') OR (i.kind = 'gap' AND i.purchase IS NULL))
                QUALIFY row_number() OVER (PARTITION BY i.kind, i.purchase, i.entity
                    ORDER BY i.seen_at DESC, i.url DESC, i.data DESC NULLS LAST) = 1""")
            db.execute('DROP TABLE incoming')
            db.execute('DELETE FROM daily')
            db.execute('''INSERT INTO daily SELECT ?, * FROM daily_rows''', [day])
            db.execute('''DELETE FROM current_rows r USING daily_rows d
                WHERE r.kind=d.kind AND r.purchase IS NOT DISTINCT FROM d.purchase AND r.entity=d.entity''')
            db.execute("INSERT INTO current_rows SELECT * EXCLUDE (previous) FROM daily_rows WHERE kind <> 'gap' OR data IS NOT NULL")
            db.execute('INSERT INTO days VALUES (?)', [day])
        publish(db, root, day)
        db.execute('DROP TABLE daily_rows')
        db.execute('COMMIT')
    except BaseException:
        db.execute('ROLLBACK')
        raise


def build(root, paths):
    root.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(root / 'tables.duckdb')) as db:
        db.execute("SET TimeZone = 'UTC'")
        db.execute(f'CREATE TABLE IF NOT EXISTS current_rows ({COLUMNS})')
        db.execute(f'CREATE TABLE IF NOT EXISTS daily (day DATE, {COLUMNS}, previous VARCHAR)')
        db.execute('CREATE TABLE IF NOT EXISTS days (day DATE PRIMARY KEY)')
        for path in paths:
            apply_day(db, root, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--day', type=Path, help='responses/AAAA/MM/DD.parquet')
    source.add_argument('--rebuild', type=Path, help='pasta responses; destino vazio')
    args = parser.parse_args()
    if args.rebuild and (args.destination / 'tables.duckdb').exists():
        parser.error('use um destino novo para refazer')
    paths = [args.day] if args.day else sorted(args.rebuild.glob('*/*/*.parquet'))
    if not paths:
        parser.error('nenhum dia no registro')
    build(args.destination, paths)


if __name__ == '__main__':
    main()
