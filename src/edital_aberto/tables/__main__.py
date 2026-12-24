"""Turn one day of the PNCP record into the published tables, reading only what that day touched."""
import argparse
import json
import shutil
from datetime import date, timedelta
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import duckdb

from edital_aberto.model import DAY_KINDS, OPEN_KINDS, shaped
from edital_aberto.pncp.identifiers import UFS
from edital_aberto.tables.archive import CATALOG, CURRENT_ROWS, PARTS, Archive, index_file, open_file, open_folder, read_files, table_file

EMPTY = dict(build=None, first_day=None, last_day=None, days=[], index=[], gaps=[], differences=None)
INDEX = """control VARCHAR, purchase VARCHAR, uf VARCHAR, seen_at TIMESTAMPTZ, digest UBIGINT, publication TIMESTAMP,
    opening TIMESTAMP, deadline TIMESTAMP, mode UTINYINT, status UTINYINT, gone TIMESTAMPTZ, gone_by VARCHAR,
    history_at TIMESTAMPTZ, days DATE[]"""
ROWS = 'kind VARCHAR, purchase VARCHAR, entity VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, data VARCHAR'
BASE = 'kind, purchase, entity, url, seen_at, data'
# Within the free GitHub machine: 4 processors, 16 GB of memory, 14 GB of disk.
LIMITS = dict(threads=4, memory_limit='4GB', max_temp_directory_size='8GB', preserve_insertion_order=False)


def sql(name):
    return files(__package__).joinpath(name).read_text(encoding='utf-8')


def load(db, kind, name, columns, paths, extra, select='* EXCLUDE (filename)', by_name=False):
    """Name the rows of published files, or an empty table on the first day."""
    db.execute(f'CREATE {kind} {name} AS SELECT {select}, {extra} FROM {read_files(paths, by_name)}' if paths else
               f'CREATE TABLE {name} ({columns})')


def write(db, root, select, path, value):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    # A reader holds one group of rows in memory for each processor; the default of 122,880 takes more than 1 GB.
    db.execute(f'COPY ({select}) TO {'$2' if '$1' in select else '?'} (FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9, ROW_GROUP_SIZE 20480)',
               [value, str(target)] if '$1' in select else [str(target), value])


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
    """List pages with no answer yet. They belong to no tender, so the catalog names them."""
    answered = {url for (url,) in db.execute("SELECT url FROM answers WHERE scope = 'list' AND outcome <> 'failed'").fetchall()}
    failed = db.execute("""SELECT url, max(seen_at)::VARCHAR, arg_max(status, seen_at) FROM answers
        WHERE scope = 'list' AND outcome = 'failed' GROUP BY url ORDER BY url""").fetchall()
    gaps = {gap['url']: gap for gap in before} | {url: dict(url=url, visto_em=at, status=status) for url, at, status in failed}
    return [gap for url, gap in gaps.items() if url not in answered]


def add_day(root, archive, path, differences):
    day = date(int(path.parent.parent.name), int(path.parent.name), int(path.stem))
    before = archive.catalog() if archive.remote or (archive.folder / CATALOG).exists() else EMPTY
    if before['last_day'] and str(day) <= before['last_day']:
        raise ValueError('esse dia, ou um posterior, já está nas tabelas; para refazer, use um destino novo')
    with TemporaryDirectory(dir=root, prefix='.dia-') as scratch, duckdb.connect(f'{scratch}/day.duckdb', config=LIMITS) as db:
        db.execute("SET TimeZone = 'UTC'")
        db.execute(CURRENT_ROWS)
        # Every month of the index is read, and only the rows of the records named today are kept.
        load(db, 'VIEW', 'index_before', INDEX + ', month VARCHAR',
             archive.files(index_file(folder, part) for folder in before['index'] for part in PARTS),
             r"regexp_extract(filename, '([0-9-]{10})[/\\][0-9]{2}\.parquet$', 1) AS month")
        load(db, 'TABLE', 'open_before', ROWS + ', uf VARCHAR',
             archive.files(open_file(before['last_day'], kind, uf) for kind in OPEN_KINDS for uf in sorted(UFS) if before['last_day']),
             r"regexp_extract(filename, '([A-Z]{2})\.parquet$', 1) AS uf", BASE, by_name=True)
        first = before['first_day'] or db.execute("""SELECT coalesce(min(strptime(regexp_extract(url, 'dataInicial=([0-9]{8})', 1), '%Y%m%d')::DATE), ?)::VARCHAR
            FROM read_parquet(?) WHERE route = 'updates'""", [day, str(path)]).fetchone()[0]
        for name, value in dict(answers_file=str(path), first_day=first, day=day, next_day=day + timedelta(days=1)).items():
            db.execute(f'SET VARIABLE {name} = ?', [value])
        db.execute(sql('answers.sql'))
        reopened = db.execute("""SELECT DISTINCT k.uf, unnest(k.days)::VARCHAR FROM known k JOIN records r USING (control)
            WHERE k.purchase IS NULL AND r.status = 1 AND r.deadline > getvariable('next_day')
              AND control NOT IN (SELECT purchase FROM before)""").fetchall()
        if reopened:
            older = archive.files(table_file(d, kind, uf) for uf, d in reopened for kind in DAY_KINDS)
            db.execute(f"""CREATE TABLE older AS SELECT {BASE} FROM {read_files(older, by_name=True)}
                WHERE (kind <> 'event' OR data IS NULL) AND purchase IN (SELECT purchase FROM today) AND purchase NOT IN (SELECT purchase FROM before)""")
            db.execute("INSERT INTO before FROM current_rows('older')")
        db.execute(sql('day.sql'))
        for kind in DAY_KINDS:
            rows = f"(SELECT d.* FROM day_rows d JOIN tenders USING (purchase) WHERE uf = $1 AND kind = '{kind}')"
            for uf in sorted(UFS):
                write(db, root, shaped(kind, rows, ', previous, changed') + ' ORDER BY purchase, url, seen_at, entity',
                      table_file(day, kind, uf), uf)
        for kind in OPEN_KINDS:
            rows = f"(FROM open_rows WHERE uf = $1 AND kind = '{kind}')"
            for uf in sorted(UFS):
                write(db, root, shaped(kind, rows) + ' ORDER BY purchase, url, seen_at, entity', open_file(day, kind, uf), uf)
        folder = f'index/{day}'
        month = [f for f in before['index'] if f[:13] == folder[:13]]
        for part in PARTS:
            earlier = read_files(archive.files(index_file(f, part) for f in month))
            write(db, root, 'SELECT * FROM (FROM index_rows WHERE control[13:14] = ?' + (
                f' UNION ALL SELECT * EXCLUDE (filename) FROM {earlier} ANTI JOIN index_rows USING (control)' if month else '') + ') ORDER BY control',
                  index_file(folder, part), part)
        catalog = dict(build=before['build'] or uuid4().hex, first_day=first, last_day=str(day), days=[*before['days'], str(day)],
                       index=[folder, *(f for f in before['index'] if f not in month)], gaps=list_gaps(db, before['gaps']),
                       differences=kept_differences(before['differences'], differences, str(day)))
    (root / 'fields.csv').write_bytes(files('edital_aberto.model').joinpath('fields.csv').read_bytes())
    draft = root / '.catalog.json'
    draft.write_text(json.dumps(catalog, ensure_ascii=False), encoding='utf-8')
    draft.replace(root / CATALOG)
    for old in [*month, open_folder(before['last_day'])]:
        shutil.rmtree(root / old, ignore_errors=True)


def build(root, paths, published=None, differences=None):
    archive = Archive(root if published is None else published)
    if published is not None:
        archive.catalog()  # a mistyped folder has none, and would start another archive in silence
    root.mkdir(parents=True, exist_ok=True)
    for path in paths:
        add_day(root, archive, path, differences)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--day', type=Path, help='responses/AAAA/MM/DD.parquet')
    source.add_argument('--rebuild', type=Path, help='pasta responses; destino vazio')
    parser.add_argument('--published', help='endereço ou pasta das tabelas até a véspera; sem isso, o próprio destino')
    parser.add_argument('--report', type=Path, help='resultado da coleta desse dia, em JSON')
    args = parser.parse_args()
    if args.rebuild and (args.published or args.report or (args.destination / CATALOG).exists()):
        parser.error('para refazer, use um destino novo e nenhuma tabela publicada nem resultado de coleta')
    paths = [args.day] if args.day else sorted(args.rebuild.glob('*/*/*.parquet'))
    if not paths:
        parser.error('nenhum dia no registro')
    build(args.destination, paths, args.published,
          json.loads(args.report.read_bytes())['gaps']['differences'] if args.report else None)


if __name__ == '__main__':
    main()
