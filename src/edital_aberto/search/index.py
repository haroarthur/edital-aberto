"""Build one day's keyword index from that day's page files, and nothing older."""
import json
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import duckdb

from edital_aberto.search.passages import METHOD, cut, words

BRASILIA = ZoneInfo('America/Sao_Paulo')
# Same ceiling the tables use on the free machine: 4 processors, and spill before the 14 GB disk is full.
LIMITS = dict(threads=4, memory_limit='4GB', max_temp_directory_size='8GB', preserve_insertion_order=False)
COPY = 'FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9, ROW_GROUP_SIZE 20480'


def catalog_path(dest):
    return Path(dest) / 'search' / 'catalog.json'


def read_catalog(dest):
    path = catalog_path(dest)
    return json.loads(path.read_bytes()) if path.exists() else dict(method=METHOD, days=[], joined=[])


def write_catalog(dest, catalog):
    path = catalog_path(dest)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(catalog, ensure_ascii=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def prefix(word):
    return word[:2]


def suffix(control):
    return control[12:14] if len(control) >= 14 and control[12:14].isdigit() else 'xx'


def pages_of(path):
    """The receipt and each page line of one documents JSONL file."""
    lines = Path(path).read_text(encoding='utf-8').splitlines()
    if not lines:
        raise ValueError(f'{path} está vazio')
    receipt = json.loads(lines[0])
    return receipt, [json.loads(line) for line in lines[1:]]


def day_of(receipt):
    moment = datetime.fromisoformat(receipt['at'])
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BRASILIA)
    return moment.astimezone(BRASILIA).date().isoformat()


def index_day(dest, day, page_files, *, rebuild=False, work=None):
    """Index only these page files as this day. A stored method that differs is refused, except by rebuild."""
    dest = Path(dest)
    catalog = read_catalog(dest)
    if catalog['days'] and catalog['method'] != METHOD and not rebuild:
        raise ValueError(f"o método gravado é {catalog['method']}, não {METHOD}; rode search --rebuild")
    page_files = [Path(path) for path in page_files]
    with TemporaryDirectory(dir=work) as temporary:
        built = Path(temporary) / day
        built.mkdir()
        _write_day(built, day, page_files, temporary)
        final = dest / 'search' / day
        if final.exists():
            shutil.rmtree(final)
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(built, final)
    catalog['method'] = METHOD
    catalog['days'] = sorted(set(catalog['days']) | {day})
    catalog['joined'] = [month for month in catalog.get('joined', []) if not day.startswith(month)]
    write_catalog(dest, catalog)
    return catalog


def _write_day(built, day, page_files, work):
    passages, coverage = [], []
    identifier = 0
    with duckdb.connect(str(Path(work) / 'postings.duckdb')) as db:
        for name, value in LIMITS.items():
            db.execute(f'SET {name} = ?', [value])
        db.execute('CREATE TABLE postings (word VARCHAR, day VARCHAR, passage INTEGER, n UINTEGER)')
        pending = []
        for path in page_files:
            receipt, rows = pages_of(path)
            relative = path.name
            for row in rows:
                page = row.get('page')
                text = row.get('text') or ''
                method = row.get('method') or 'unread'
                coverage.append((receipt['control'], receipt['url'], row.get('member'), page, row.get('locator'),
                                 method, len(text) if method != 'unread' else 0, relative, receipt.get('attempt', 0)))
                if method == 'unread' or not text:
                    continue
                for start, end in cut(text):
                    counts = Counter(words(text[start:end]))
                    pending.extend((word, day, identifier, count) for word, count in counts.items())
                    if len(pending) >= 100_000:
                        db.executemany('INSERT INTO postings VALUES (?, ?, ?, ?)', pending)
                        pending.clear()
                    passages.append((identifier, day, receipt['control'], receipt['url'], row.get('member'), page,
                                     row.get('locator'), start, end, method, relative))
                    identifier += 1
        if pending:
            db.executemany('INSERT INTO postings VALUES (?, ?, ?, ?)', pending)
        _copy(db, None,
              'id INTEGER, day VARCHAR, control VARCHAR, url VARCHAR, member VARCHAR, page INTEGER, locator VARCHAR, '
              'start INTEGER, "end" INTEGER, method VARCHAR, file VARCHAR', passages, table='passages')
        _copy(db, None, 'control VARCHAR, url VARCHAR, member VARCHAR, page INTEGER, locator VARCHAR, method VARCHAR, '
              'chars INTEGER, file VARCHAR, attempt INTEGER', coverage, table='coverage')
        _by_suffix(db, built / 'passages', 'passages')
        for (part,) in db.execute('SELECT DISTINCT substr(word, 1, 2) FROM postings').fetchall():
            target = built / 'postings' / f'{part}.parquet'
            target.parent.mkdir(parents=True, exist_ok=True)
            _export(db, 'SELECT word, day, passage, n FROM postings WHERE substr(word, 1, 2) = ? ORDER BY word, passage',
                    [part], target)
        _by_suffix(db, built / 'coverage', 'coverage')


def _by_suffix(db, folder, table):
    """One file per control suffix, so a question downloads only the tenders it named."""
    folder.mkdir(parents=True, exist_ok=True)
    parts = db.execute(f"""SELECT DISTINCT CASE WHEN length(control) >= 14 AND substr(control, 13, 2) ~ '^[0-9]{{2}}$'
        THEN substr(control, 13, 2) ELSE 'xx' END FROM {table}""").fetchall()
    for (part,) in parts:
        where = "substr(control, 13, 2) = ?" if part != 'xx' else "length(control) < 14 OR substr(control, 13, 2) !~ '^[0-9]{2}$'"
        params = [] if part == 'xx' else [part]
        _export(db, f'SELECT * FROM {table} WHERE {where}', params, folder / f'{part}.parquet')


def _copy(db, path, columns, rows, table='rows'):
    db.execute(f'CREATE OR REPLACE TABLE {table} ({columns})')
    if rows:
        placeholders = ', '.join('?' * len(rows[0]))
        db.executemany(f'INSERT INTO {table} VALUES ({placeholders})', rows)
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        _export(db, f'SELECT * FROM {table}', [], path)


def _export(db, query, params, path):
    """COPY ignores a path parameter when the statement also has a query parameter, and writes nothing."""
    db.execute(f'CREATE OR REPLACE TEMP TABLE export AS {query}', params)
    quoted = str(path).replace("'", "''")
    db.execute(f"COPY export TO '{quoted}' ({COPY})")
    if not Path(path).is_file():
        raise OSError(f'o índice não gravou {path}')


def page_files(record):
    root = Path(record)
    files = sorted(root.glob('pages/**/*.jsonl')) if (root / 'pages').is_dir() else sorted(root.glob('**/*.jsonl'))
    if not files:
        raise ValueError(f'nenhuma página em {record}')
    return files


def rebuild(dest, record, *, work=None):
    """Reindex every day of page files, one day at a time. This is the only full rebuild."""
    groups = {}
    for path in page_files(record):
        receipt, _ = pages_of(path)
        groups.setdefault(day_of(receipt), []).append(path)
    for day in sorted(groups):
        index_day(dest, day, groups[day], rebuild=True, work=work)
    root = Path(dest) / 'search'
    if root.is_dir():
        for path in root.iterdir():
            if path.name not in groups and path.name != 'catalog.json':
                shutil.rmtree(path) if path.is_dir() else path.unlink()
    catalog = read_catalog(dest)
    catalog['method'] = METHOD
    catalog['days'] = sorted(groups)
    catalog['joined'] = []
    write_catalog(dest, catalog)
    return catalog


def join_month(dest, month, *, work=None):
    """Join one month's daily postings and coverage into ordered files, one per word prefix and control suffix."""
    dest = Path(dest)
    catalog = read_catalog(dest)
    days = [day for day in catalog['days'] if day.startswith(month)]
    if not days:
        raise ValueError(f'nenhum dia em {month}')
    root = dest / 'search'
    with TemporaryDirectory(dir=work) as temporary:
        built = Path(temporary)
        with duckdb.connect() as db:
            for name, value in LIMITS.items():
                db.execute(f'SET {name} = ?', [value])
            db.execute(f"SET temp_directory = '{temporary}'")
            _join(db, built / 'index' / month, [root / day / 'postings' / path.name
                                                for day in days for path in (root / day / 'postings').glob('*.parquet')],
                  'word, day, passage, n')
            _join(db, built / 'coverage' / month, [root / day / 'coverage' / path.name
                                                   for day in days for path in (root / day / 'coverage').glob('*.parquet')],
                  '*')
            _join(db, built / 'passages' / month, [root / day / 'passages' / path.name
                                                   for day in days for path in (root / day / 'passages').glob('*.parquet')],
                  '*')
        for kind in ('index', 'coverage', 'passages'):
            source = built / kind / month
            if not source.exists():
                continue
            final = root / kind / month
            if final.exists():
                shutil.rmtree(final)
            final.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(source, final)
    if month not in catalog['joined']:
        catalog['joined'] = sorted(set(catalog.get('joined', [])) | {month})
    write_catalog(dest, catalog)
    return catalog


def _join(db, folder, files, columns):
    if not files:
        return
    folder.mkdir(parents=True, exist_ok=True)
    names = sorted({path.name for path in files})
    for name in names:
        sources = [path for path in files if path.name == name]
        source_list = '[' + ', '.join("'" + str(path).replace("'", "''") + "'" for path in sources) + ']'
        order = 'ORDER BY word, day, passage' if 'word' in columns else ''
        _export(db, f'SELECT {columns} FROM read_parquet({source_list}) {order}', [], folder / name)
    del listed
