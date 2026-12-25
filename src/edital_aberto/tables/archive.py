"""The published DuckLake archive: layout, attachment, metadata inspection and row reconciliation."""
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen

import duckdb

CATALOG = 'edital.ducklake'
DATA_DIR = 'data'
# Keep old snapshots long enough that open MCP sessions never lose files mid-session.
SNAPSHOT_RETENTION_DAYS = 7

# An answer is the whole of its address: the newest one replaces what the address brought before, and a page
# that is not full also ends the pages after it. A record stands alone, whatever list brought it. A history only
# grows, so its events add up, each one once; each reading leaves a row without data, which also ends an earlier
# failure. A tender keeps its last facts after it leaves PNCP; a contract or a price record leaves with its own.
CURRENT_ROWS = r"""CREATE MACRO current_rows(source) AS TABLE
WITH pages AS (
    SELECT *, split_part(url, '?', 1) AS path,
           coalesce(try_cast(regexp_extract(url, '[?&]pagina=([0-9]+)', 1) AS INTEGER), 1) AS page,
           coalesce(try_cast(regexp_extract(url, '[?&]tamanhoPagina=([0-9]+)', 1) AS INTEGER), 2147483647) AS size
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
    """Load ducklake (and httpfs for remote URLs), installing once into the cache folder if absent."""
    db.execute('SET extension_directory = ?', [extension_folder()])
    for name in (('ducklake', 'httpfs') if remote else ('ducklake',)):
        try:
            db.execute(f'LOAD {name}')
        except duckdb.IOException:
            db.execute(f'INSTALL {name}')
            db.execute(f'LOAD {name}')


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


def sql_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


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
    db.execute(f"ATTACH {sql_quote('ducklake:' + cat)} AS {alias} ({opts})")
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


def referenced_files(catalog_path, *, active_only=False):
    """Relative paths under data/ referenced by snapshots in a local DuckLake catalog file."""
    where = 'WHERE f.end_snapshot IS NULL' if active_only else ''
    with duckdb.connect(str(catalog_path), read_only=True) as meta:
        rows = meta.execute(f"""
            SELECT coalesce(s.path, '') || coalesce(t.path, '') || f.path
            FROM ducklake_data_file f
            JOIN ducklake_table t USING (table_id)
            JOIN ducklake_schema s USING (schema_id) {where}
            UNION
            SELECT coalesce(s.path, '') || coalesce(t.path, '') || f.path
            FROM ducklake_delete_file f
            JOIN ducklake_table t USING (table_id)
            JOIN ducklake_schema s USING (schema_id) {where}""").fetchall()
    return {f'{DATA_DIR}/{rel.lstrip("/")}' for (rel,) in rows}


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


def copy_lake_for_write(published, destination, *, cache=None, allow_http=False):
    """Stage an existing published DuckLake (local folder or HTTPS URL) into destination for an incremental write."""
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
        src_data = src / DATA_DIR
        if src_data.exists():
            for path in src_data.rglob('*'):
                if path.is_file():
                    target = dest / path.relative_to(src)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
        return

    dest.mkdir(parents=True, exist_ok=True)
    cat_bytes = fetch_url(f'{normalized}/{CATALOG}', allow_http=allow_http)
    (dest / CATALOG).write_bytes(cat_bytes)
    files = sorted(referenced_files(dest / CATALOG, active_only=True))
    if not files:
        return
    cache_root = Path(cache or cache_folder()) / 'writer-cache'
    cache_root.mkdir(parents=True, exist_ok=True)

    def bring(rel):
        cached = cache_root / rel
        if not cached.exists():
            data = fetch_url(f'{normalized}/{rel}', allow_http=allow_http)
            cached.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=cached.parent, suffix='.part', delete=False) as stream:
                partial = Path(stream.name)
                stream.write(data)
            try:
                partial.replace(cached)
            except FileExistsError:
                partial.unlink(missing_ok=True)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cached, target)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(bring, files))
