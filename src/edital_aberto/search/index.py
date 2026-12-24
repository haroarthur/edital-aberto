"""Build one day's keyword index from that day's page files, and nothing older."""
import csv
import json
import os
import shutil
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import duckdb

from edital_aberto.search.passages import METHOD, cut, document, suffix, words

BRASILIA = ZoneInfo('America/Sao_Paulo')
# Same ceiling the tables use on the free machine: 4 processors, and spill before the 14 GB disk is full.
LIMITS = dict(threads=4, memory_limit=os.environ.get('SEARCH_MEMORY_LIMIT', '4GB'),
              max_temp_directory_size=os.environ.get('SEARCH_TEMP_LIMIT', '8GB'), preserve_insertion_order=False)
COPY = 'FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9, ROW_GROUP_SIZE 20480'
STAGE = '.search-stage'


def catalog_path(dest):
    return Path(dest) / 'search' / 'catalog.json'


def read_catalog(dest):
    path = catalog_path(dest)
    return json.loads(path.read_bytes()) if path.exists() else dict(method=METHOD, days=[], joined=[], stats={})


def stamp(catalog, part):
    """A reader keeps a downloaded file of this day or month until the stamp changes."""
    catalog.setdefault('stamps', {})[part] = uuid.uuid4().hex


def write_catalog(dest, catalog):
    path = catalog_path(dest)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(catalog, ensure_ascii=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def header_of(path):
    """The receipt only. A rebuild groups days without parsing every page twice."""
    with Path(path).open(encoding='utf-8') as handle:
        line = handle.readline()
    if not line.strip():
        raise ValueError(f'{path} está vazio')
    return json.loads(line)


def pages_of(path):
    """The receipt and each page line of one documents JSONL file."""
    lines = Path(path).read_text(encoding='utf-8').splitlines()
    if not lines:
        raise ValueError(f'{path} está vazio')
    return json.loads(lines[0]), [json.loads(line) for line in lines[1:]]


def day_of(receipt):
    moment = datetime.fromisoformat(receipt['at'])
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BRASILIA)
    return moment.astimezone(BRASILIA).date().isoformat()


def newest(paths):
    """One reading per file. A later attempt replaces the earlier one; the old text stays in the record."""
    chosen = {}
    for path in paths:
        receipt = header_of(path)
        key = (receipt.get('control'), receipt.get('url'))
        attempt = receipt.get('attempt', 0)
        current = chosen.get(key)
        if current is None or attempt >= current[0]:
            chosen[key] = (attempt, Path(path))
    return [item[1] for item in chosen.values()]


def index_day(dest, day, page_files, *, rebuild=False, work=None):
    """Index only these page files as this day. A stored method that differs is refused, except by rebuild."""
    dest = Path(dest)
    catalog = read_catalog(dest)
    if catalog['days'] and catalog['method'] != METHOD and not rebuild:
        raise ValueError(f"o método gravado é {catalog['method']}, não {METHOD}; rode search --rebuild")
    chosen = newest(page_files)
    for path in chosen:
        found = day_of(header_of(path))
        if found != day:
            raise ValueError(f'{path.name} é de {found}, não de {day}')
    with TemporaryDirectory(dir=work) as temporary:
        built = Path(temporary) / day
        built.mkdir()
        stats = _write_day(built, day, chosen, temporary)
        final = dest / 'search' / day
        if final.exists():
            shutil.rmtree(final)
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(built, final)
    catalog['method'] = METHOD
    catalog['days'] = sorted(set(catalog['days']) | {day})
    catalog['joined'] = [month for month in catalog.get('joined', []) if not day.startswith(month)]
    catalog.setdefault('stats', {})[day] = stats
    stamp(catalog, day)
    write_catalog(dest, catalog)
    return catalog


def _write_day(built, day, page_files, work):
    work = Path(work)
    paths = [work / f'{name}.tsv' for name in ('postings', 'passages', 'coverage', 'replaced')]
    postings, passages, coverage, replaced = paths
    identifier = passages_n = tokens_n = 0
    seen = set()
    with postings.open('w', encoding='utf-8', newline='') as words_file, \
            passages.open('w', encoding='utf-8', newline='') as passage_file, \
            coverage.open('w', encoding='utf-8', newline='') as coverage_file, \
            replaced.open('w', encoding='utf-8', newline='') as replaced_file:
        words_out, passage_out, coverage_out, replaced_out = map(
            _writer, (words_file, passage_file, coverage_file, replaced_file))
        for path in page_files:
            receipt, rows = pages_of(path)
            relative = path.name
            attempt = receipt.get('attempt', 0)
            read_at = receipt.get('at')
            identity = document(receipt['url'])
            if attempt:
                replaced_out.writerow((identity, attempt))
            if any(row.get('method') not in (None, 'unread') and row.get('text') for row in rows):
                seen.add(receipt['control'])
            for row in rows:
                page = row.get('page')
                text = row.get('text') or ''
                method = row.get('method') or 'unread'
                coverage_out.writerow((receipt['control'], receipt['url'], row.get('member'), page, row.get('locator'),
                                       method, len(text) if method != 'unread' else 0, relative, attempt, read_at))
                if method == 'unread' or not text:
                    continue
                for start, end in cut(text):
                    tokens = words(text[start:end])
                    counts = Counter(tokens)
                    for word, count in counts.items():
                        words_out.writerow((word, day, identifier, count, receipt['control'], len(tokens), identity, attempt))
                    passage_out.writerow((identifier, day, receipt['control'], receipt['url'], row.get('member'), page,
                                          row.get('locator'), start, end, method, relative, read_at))
                    passages_n += 1
                    tokens_n += len(tokens)
                    identifier += 1
    with duckdb.connect(str(work / 'day.duckdb')) as db:
        for name, value in LIMITS.items():
            db.execute(f'SET {name} = ?', [value])
        _load(db, 'postings', 'word VARCHAR, day VARCHAR, passage INTEGER, n UINTEGER, control VARCHAR, tokens UINTEGER, '
              'document BIGINT, attempt INTEGER', postings)
        _load(db, 'replaced', 'document BIGINT, attempt INTEGER', replaced)
        _load(db, 'passages', 'id INTEGER, day VARCHAR, control VARCHAR, url VARCHAR, member VARCHAR, page INTEGER, '
              'locator VARCHAR, start INTEGER, "end" INTEGER, method VARCHAR, file VARCHAR, read_at VARCHAR', passages)
        _load(db, 'coverage', 'control VARCHAR, url VARCHAR, member VARCHAR, page INTEGER, locator VARCHAR, method VARCHAR, '
              'chars INTEGER, file VARCHAR, attempt INTEGER, read_at VARCHAR', coverage)
        _by_suffix(db, built / 'passages', 'passages')
        _by_suffix(db, built / 'coverage', 'coverage')
        for (part,) in db.execute("SELECT DISTINCT substr(word, 1, 2) FROM postings").fetchall():
            _export(db, 'SELECT * FROM postings WHERE substr(word, 1, 2) = ? ORDER BY word, passage', [part],
                    built / 'postings' / f'{part}.parquet')
        _export(db, 'SELECT DISTINCT control FROM passages', [], built / 'with-text' / 'all.parquet')
        _export(db, 'SELECT * FROM replaced', [], built / 'replaced' / 'all.parquet')
    for path in paths:
        path.unlink(missing_ok=True)
    return dict(passages=passages_n, tokens=tokens_n, with_text=len(seen))


def _writer(handle):
    """A missing value is an empty field and an empty text is "", so a tab or line break in a file name survives."""
    return csv.writer(handle, delimiter='\t', quoting=csv.QUOTE_STRINGS, lineterminator='\n')


def _load(db, table, columns, path):
    db.execute(f'CREATE OR REPLACE TABLE {table} ({columns})')
    if path.stat().st_size:
        quoted = str(path).replace("'", "''")
        db.execute(f"""COPY {table} FROM '{quoted}' (FORMAT CSV, DELIMITER '\\t', QUOTE '"', ESCAPE '"', HEADER false,
                   NULL '', ALLOW_QUOTED_NULLS false, AUTO_DETECT false)""")


def _by_suffix(db, folder, table):
    """One file per CNPJ suffix, so a shown tender does not download every other tender's pointers."""
    folder.mkdir(parents=True, exist_ok=True)
    parts = db.execute(f"""SELECT DISTINCT CASE WHEN length(control) >= 14 AND substr(control, 13, 2) ~ '^[0-9]{{2}}$'
        THEN substr(control, 13, 2) ELSE 'xx' END FROM {table}""").fetchall()
    for (part,) in parts:
        where = "substr(control, 13, 2) = ?" if part != 'xx' else "length(control) < 14 OR substr(control, 13, 2) !~ '^[0-9]{2}$'"
        params = [] if part == 'xx' else [part]
        _export(db, f'SELECT * FROM {table} WHERE {where}', params, folder / f'{part}.parquet')


def _export(db, query, params, path):
    """COPY ignores a path parameter when the statement also has a query parameter, and writes nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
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


def begin_rebuild(dest):
    """A new method is written only in the stage. An interrupted rebuild leaves the published index as it was."""
    stage = Path(dest) / STAGE
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    return stage


def finish_rebuild(dest, stage):
    final = Path(dest) / 'search'
    if final.exists():
        shutil.rmtree(final)
    shutil.move(Path(stage) / 'search', final)
    shutil.rmtree(stage, ignore_errors=True)
    return read_catalog(dest)


def rebuild(dest, record, *, work=None):
    """Reindex every day of page files, one day at a time. This is the only full rebuild."""
    groups = {}
    for path in page_files(record):
        groups.setdefault(day_of(header_of(path)), []).append(path)
    stage = begin_rebuild(dest)
    for day in sorted(groups):
        index_day(stage, day, groups[day], rebuild=True, work=work)
    catalog = read_catalog(stage)
    catalog['stats'] = {day: catalog.get('stats', {}).get(day, {}) for day in catalog['days']}
    write_catalog(stage, catalog)
    return finish_rebuild(dest, stage)


def join_month(dest, month, *, work=None):
    """Replace that month's daily files with one ordered file per part. Other months stay as days."""
    if len(month) != 7 or month[4] != '-':
        raise ValueError('informe o mês como AAAA-MM')
    dest = Path(dest)
    catalog = read_catalog(dest)
    days = [day for day in catalog['days'] if day.startswith(month)]
    if not days:
        raise ValueError(f'nenhum dia de {month} no índice')
    root = dest / 'search'
    with TemporaryDirectory(dir=work) as temporary, duckdb.connect() as db:
        for name, value in LIMITS.items():
            db.execute(f'SET {name} = ?', [value])
        for kind in ('postings', 'passages', 'coverage', 'with-text', 'replaced'):
            built = Path(temporary) / kind
            _join(db, built, [path for day in days for path in (root / day / kind).glob('*.parquet')],
                  'ORDER BY word, day, passage' if kind == 'postings' else '')
            if not built.exists():
                continue
            final = root / kind / month
            if final.exists():
                shutil.rmtree(final)
            final.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(built, final)
    catalog['joined'] = sorted(set(catalog.get('joined', [])) | {month})
    stamp(catalog, month)
    write_catalog(dest, catalog)
    return catalog


def _join(db, folder, files, order):
    for name in sorted({path.name for path in files}):
        sources = [str(path).replace("'", "''") for path in files if path.name == name]
        listed = '[' + ', '.join(f"'{path}'" for path in sources) + ']'
        _export(db, f'SELECT * FROM read_parquet({listed}) {order}', [], folder / name)
