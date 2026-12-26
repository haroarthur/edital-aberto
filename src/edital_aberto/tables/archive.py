"""The published DuckLake archive: layout, attachment, metadata inspection, selective month staging and row reconciliation."""
import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import duckdb

CATALOG = 'edital.ducklake'
DATA_DIR = 'data'
# Keep old snapshots long enough that open MCP sessions never lose files mid-session.
SNAPSHOT_RETENTION_DAYS = 7
PARTITION_MONTH_RE = re.compile(r'year=(\d{4})/month=(\d{1,2})/')

# An answer is the whole of its address: the newest one replaces what the address brought before, and a page
# that is not full also ends the pages after it. A record stands alone, whatever list brought it. A history only
# grows, so its events add up, each one once; each reading leaves a row without data, which also ends an earlier
# failure. A tender keeps its last facts after it leaves PNCP; a contract or a price record leaves with its own.
CURRENT_ROWS = r"""CREATE MACRO current_rows(source) AS TABLE
WITH pages AS (
    SELECT *, split_part(url, '?', 1) AS path,
           CASE WHEN NOT ends_with(path, '/partesenvolvidas') THEN
               coalesce(try_cast(regexp_extract(url, '[?&]pagina=([0-9]+)', 1) AS INTEGER), 1) ELSE 1 END AS page,
           CASE WHEN NOT ends_with(path, '/partesenvolvidas') THEN
               coalesce(try_cast(regexp_extract(url, '[?&]tamanhoPagina=([0-9]+)', 1) AS INTEGER), 2147483647) ELSE 2147483647 END AS size
    FROM query_table(source) WHERE kind NOT IN ('purchase', 'contract', 'price_record')
), readings AS (
    SELECT path, page, max(seen_at) AS seen_at, arg_max(amount < size, seen_at) AS ends
    FROM (SELECT path, page, seen_at, any_value(size) AS size, count(data) AS amount
          FROM pages WHERE kind <> 'gap' GROUP BY path, page, seen_at)
    GROUP BY path, page
)
SELECT kind, purchase, entity, url, seen_at, data FROM query_table(source)
WHERE kind IN ('contract', 'price_record') OR kind = 'purchase' AND data IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY kind, entity ORDER BY seen_at DESC, data IS NOT NULL) = 1 AND data IS NOT NULL
UNION ALL
SELECT kind, purchase, arg_min(entity, seen_at), arg_min(url, seen_at), min(seen_at), data FROM pages
WHERE kind = 'event' AND data IS NOT NULL GROUP BY kind, purchase, path, data
UNION ALL
SELECT kind, purchase, entity, url, p.seen_at, data FROM pages p JOIN readings r USING (path, page)
WHERE data IS NOT NULL AND kind NOT IN ('event', 'gap') AND r.seen_at = p.seen_at AND NOT EXISTS (
    FROM readings e WHERE e.path = p.path AND e.page < p.page AND e.ends AND e.seen_at > p.seen_at)
UNION ALL
SELECT kind, purchase, entity, url, p.seen_at, data FROM pages p LEFT JOIN readings r USING (path, page)
WHERE kind = 'gap' AND p.seen_at > coalesce(r.seen_at, '-infinity') AND NOT EXISTS (
    FROM readings e WHERE e.path = p.path AND e.page < p.page AND e.ends AND e.seen_at > p.seen_at)
QUALIFY row_number() OVER (PARTITION BY url ORDER BY p.seen_at DESC, data IS NOT NULL) = 1 AND data IS NOT NULL"""


def cache_folder():
    """Where this system keeps what a program can download again."""
    home = Path.home()
    base = dict(darwin=home / 'Library/Caches', win32=os.environ.get('LOCALAPPDATA') or home / 'AppData/Local').get(
        sys.platform, os.environ.get('XDG_CACHE_HOME') or home / '.cache')
    return Path(base) / 'edital-aberto'


def extension_folder():
    """Where DuckDB extensions (ducklake, httpfs) are kept so each session loads them without redownloading."""
    return os.environ.get('EDITAL_ABERTO_EXTENSIONS') or str(cache_folder() / 'extensions')


def load_extensions(db, *, remote=False):
    """Load ducklake (and httpfs for remote URLs), honoring SSL_CERT_FILE for custom CA bundles."""
    db.execute('SET extension_directory = ?', [extension_folder()])
    for name in (('ducklake', 'httpfs') if remote else ('ducklake',)):
        try:
            db.execute(f'LOAD {name}')
        except duckdb.IOException:
            db.execute(f'INSTALL {name}')
            db.execute(f'LOAD {name}')
    if remote and (ca := os.environ.get('SSL_CERT_FILE')):
        db.execute('SET GLOBAL ca_cert_file = ?', [ca])


def parse_source(source, *, allow_http=False):
    """Return (is_remote, normalized_source). Remote addresses must be HTTPS unless allow_http is set for local tests."""
    text = str(source)
    if not text:
        raise ValueError('informe um endereço HTTPS ou uma pasta local do acervo')
    address = None if PureWindowsPath(text).is_absolute() else urlsplit(text)
    if address and address.scheme:
        allowed = ('https', 'http') if allow_http else ('https',)
        if address.scheme not in allowed or not address.netloc or address.query or address.fragment:
            raise ValueError('use um endereço HTTPS sem parâmetros ou uma pasta local do acervo')
        return True, text.rstrip('/')
    return False, str(Path(text).resolve())


def catalog_exists(source, *, allow_http=False):
    """Return True if edital.ducklake exists, False only on missing file / HTTP 404; propagate any other error."""
    remote, normalized = parse_source(source, allow_http=allow_http)
    if not remote:
        return (Path(normalized) / CATALOG).exists()
    url = f'{normalized}/{CATALOG}'
    try:
        with urlopen(Request(url, method='HEAD'), timeout=30) as response:
            scheme = urlsplit(response.url).scheme
            if scheme != 'https' and not (allow_http and scheme == 'http'):
                raise ValueError('o acervo redirecionou para um endereço sem HTTPS')
            return True
    except HTTPError as error:
        if error.code == 404:
            return False
        raise


def sql_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def month_span(months):
    """Return every 'YYYY-MM' month from min(months) through max(months) inclusive."""
    parsed = sorted({(int(m[:4]), int(m[5:7])) for m in months if m and len(m) >= 7})
    if not parsed:
        return []
    (sy, sm), (ey, em) = parsed[0], parsed[-1]
    out = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        out.append(f'{y:04d}-{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def month_ranges_sql(months, column='seen_at', *, date_type=False):
    """Build one contiguous range predicate [min_month, max_month+1) so DuckDB pushes it down to DuckLake."""
    parsed = sorted({(int(m[:4]), int(m[5:7])) for m in months if m and len(m) >= 7})
    if not parsed:
        return 'false'
    (sy, sm), (ey, em) = parsed[0], parsed[-1]
    ny, nm = (ey + 1, 1) if em == 12 else (ey, em + 1)
    if date_type:
        return f"{column} >= DATE '{sy:04d}-{sm:02d}-01' AND {column} < DATE '{ny:04d}-{nm:02d}-01'"
    return (
        f"{column} >= TIMESTAMPTZ '{sy:04d}-{sm:02d}-01 00:00:00+00' "
        f"AND {column} < TIMESTAMPTZ '{ny:04d}-{nm:02d}-01 00:00:00+00'"
    )


def safe_relative_path(base, *parts):
    """Verify catalog-supplied relative path parts stay strictly inside base (no traversal, backslashes or absolute paths)."""
    for part in parts:
        text = part or ''
        if text.startswith('/') or '\\' in text or '..' in PurePosixPath(text).parts:
            raise ValueError(f'o catálogo do acervo traz um nome de arquivo inválido: {text}')
    rel = ''.join(p or '' for p in parts)
    if not rel:
        raise ValueError('o catálogo do acervo traz um nome de arquivo inválido: ')
    base_resolved = Path(base).resolve()
    target = (base_resolved / rel).resolve()
    if not target.is_relative_to(base_resolved) or target == base_resolved:
        raise ValueError(f'o catálogo do acervo traz um nome de arquivo inválido: {rel}')
    return target


def attach_lake(db, source, *, alias='lake', read_only=True, allow_http=False):
    """Attach a DuckLake catalog by HTTPS URL or local folder, overriding its data path to match source."""
    remote, normalized = parse_source(source, allow_http=allow_http)
    if remote:
        cat = f'{normalized}/{CATALOG}'
        data = f'{normalized}/{DATA_DIR}/'
    else:
        root = Path(normalized)
        cat_path = root / CATALOG
        data_path = root / DATA_DIR
        if read_only and not cat_path.exists():
            raise FileNotFoundError(str(cat_path))
        if not read_only:
            root.mkdir(parents=True, exist_ok=True)
            data_path.mkdir(parents=True, exist_ok=True)
        cat = cat_path.as_posix()
        data = data_path.as_posix() + '/'
    opts = f"{'READ_ONLY, ' if read_only else ''}DATA_PATH {sql_quote(data)}, OVERRIDE_DATA_PATH true"
    try:
        db.execute(f"ATTACH {sql_quote('ducklake:' + cat)} AS {alias} ({opts})")
    except duckdb.IOException as error:
        if remote and 'database does not exist' in str(error):
            # DuckDB's httpfs returns no file on any read-only open error (404, 5xx, TLS), producing "database does not exist";
            # probe size via read_blob so the real HTTP status or certificate error surfaces without downloading the catalog.
            db.execute(f'SELECT size FROM read_blob({sql_quote(cat)})').fetchall()
        raise
    return remote, normalized


def catalog_info(db, alias='lake'):
    """Read archive metadata (build, first_day, last_day, days, gaps, differences) from the attached lake."""
    row = db.execute(f"""SELECT build, first_day::VARCHAR, last_day::VARCHAR,
        list_transform(days, d -> d::VARCHAR), gaps, differences FROM {alias}.archive""").fetchone()
    if row is None:
        return None
    build, first_day, last_day, days, gaps, differences = row
    return dict(build=build, first_day=first_day, last_day=last_day, days=days or [],
                gaps=json.loads(gaps) if gaps else [], differences=json.loads(differences) if differences else None)


def _file_month(rel_path):
    m = PARTITION_MONTH_RE.search(rel_path)
    return f'{m[1]}-{int(m[2]):02d}' if m else None


def referenced_files_with_sizes(catalog_path, *, active_only=False, tables=None, months=None, db=None, catalog_alias='__ducklake_metadata_lake'):
    """Map relative paths under data/ to their expected file_size_bytes in a local DuckLake catalog.

    If tables is given, keep only those table names. If months is given, keep files whose partition month is in
    months, unpartitioned files, files with active delete files, and any partition with two or more active files
    (which ducklake_merge_adjacent_files opens during compaction).
    """
    where = 'WHERE f.end_snapshot IS NULL' if active_only else ''
    prefix = f'{catalog_alias}.' if db is not None else ''

    def query(conn):
        data_rows = conn.execute(f"""
            SELECT f.data_file_id, t.table_name, s.path, t.path, f.path, f.file_size_bytes
            FROM {prefix}ducklake_data_file f
            JOIN {prefix}ducklake_table t USING (table_id)
            JOIN {prefix}ducklake_schema s USING (schema_id) {where}""").fetchall()
        del_where = 'WHERE f.end_snapshot IS NULL AND df.end_snapshot IS NULL' if active_only else ''
        del_rows = conn.execute(f"""
            SELECT f.data_file_id, t.table_name, s.path, t.path, f.path, f.file_size_bytes
            FROM {prefix}ducklake_delete_file f
            JOIN {prefix}ducklake_data_file df ON df.data_file_id = f.data_file_id
            JOIN {prefix}ducklake_table t ON t.table_id = f.table_id
            JOIN {prefix}ducklake_schema s USING (schema_id) {del_where}""").fetchall()
        return data_rows, del_rows

    if db is not None:
        data_rows, del_rows = query(db)
    else:
        with duckdb.connect(str(catalog_path), read_only=True) as meta:
            data_rows, del_rows = query(meta)

    base_dir = Path(catalog_path).parent

    def checked_rel(sp, tp, fp):
        safe_relative_path(base_dir, f'{DATA_DIR}/', sp, tp, fp)
        return f'{DATA_DIR}/{sp or ""}{tp or ""}{fp or ""}'

    deleted_ids = {df_id for df_id, *_ in del_rows}
    part_counts = {}
    for _, tname, sp, tp, fp, _ in data_rows:
        if tables is not None and tname not in tables:
            continue
        fm = _file_month(checked_rel(sp, tp, fp))
        if fm is not None:
            part_counts[(tname, fm)] = part_counts.get((tname, fm), 0) + 1
    selected_ids = set()
    result = {}
    for df_id, tname, sp, tp, fp, sz in data_rows:
        if tables is not None and tname not in tables:
            continue
        rel = checked_rel(sp, tp, fp)
        if months is not None:
            fm = _file_month(rel)
            if fm is not None and fm not in months and df_id not in deleted_ids and part_counts.get((tname, fm), 0) < 2:
                continue
        selected_ids.add(df_id)
        result[rel] = sz
    for df_id, tname, sp, tp, fp, sz in del_rows:
        if tables is not None and tname not in tables:
            continue
        if df_id in selected_ids or months is None:
            rel = checked_rel(sp, tp, fp)
            result[rel] = sz
    return result


def referenced_files(catalog_path, *, active_only=False):
    """Relative paths under data/ referenced by snapshots in a local DuckLake catalog file."""
    return set(referenced_files_with_sizes(catalog_path, active_only=active_only))


def fetch_url(url, *, allow_http=False):
    """Download one file from an HTTPS archive URL."""
    try:
        with urlopen(url, timeout=60) as response:
            scheme = urlsplit(response.url).scheme
            if scheme != 'https' and not (allow_http and scheme == 'http'):
                raise ValueError('o acervo redirecionou para um endereço sem HTTPS')
            return response.read()
    except HTTPError as error:
        if error.code == 404:
            raise FileNotFoundError(url) from error
        raise
    except HTTPException as error:
        raise OSError(f'a conexão com o acervo caiu ao baixar {url}; tente de novo') from error


def _stage_files(published, destination, files_with_sizes, *, allow_http=False):
    """Download or copy selected catalog files directly into destination, validating path, byte size and PAR1 magic."""
    remote, normalized = parse_source(published, allow_http=allow_http)
    dest = Path(destination).resolve()
    if not files_with_sizes:
        return
    if not remote:
        src = Path(normalized)
        for rel in sorted(files_with_sizes):
            src_file = safe_relative_path(src, rel)
            dst_file = safe_relative_path(dest, rel)
            if src_file.exists() and not dst_file.exists():
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
        return

    def bring(item):
        rel, expected_size = item
        target = safe_relative_path(dest, rel)
        if target.exists() and (not expected_size or target.stat().st_size == expected_size):
            return
        data = fetch_url(f'{normalized}/{rel}', allow_http=allow_http)
        if expected_size and len(data) != expected_size:
            raise OSError(f'o acervo não entregou {rel} inteiro ({len(data)} de {expected_size} bytes); tente de novo')
        if rel.endswith('.parquet') and (len(data) < 8 or data[:4] != b'PAR1' or data[-4:] != b'PAR1'):
            raise OSError(f'o acervo não entregou {rel} inteiro; tente de novo')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(bring, sorted(files_with_sizes.items())))


def stage_catalog_and_records(published, destination, *, allow_http=False):
    """Stage edital.ducklake and active files of records and archive into destination so answers.sql can find touched months."""
    remote, normalized = parse_source(published, allow_http=allow_http)
    dest = Path(destination).resolve()
    if not remote:
        src = Path(normalized)
        if not (src / CATALOG).exists():
            raise FileNotFoundError(str(src / CATALOG))
        if src == dest:
            return
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / CATALOG, dest / CATALOG)
    else:
        raw = fetch_url(f'{normalized}/{CATALOG}', allow_http=allow_http)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / CATALOG).write_bytes(raw)
    needed = referenced_files_with_sizes(dest / CATALOG, active_only=True, tables={'records', 'archive'})
    _stage_files(published, dest, needed, allow_http=allow_http)


def stage_months_for_write(published, destination, months, *, allow_http=False, db=None, tables=None):
    """Stage active data and delete files of the named tables (or all tables) for the given YYYY-MM months."""
    dest = Path(destination).resolve()
    if not parse_source(published, allow_http=allow_http)[0] and Path(published).resolve() == dest:
        return
    needed = referenced_files_with_sizes(dest / CATALOG, active_only=True, tables=tables, months=set(months), db=db)
    _stage_files(published, dest, needed, allow_http=allow_http)
