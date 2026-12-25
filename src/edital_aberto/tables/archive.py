"""The published DuckLake archive: layout, attachment, metadata inspection, selective staging and row reconciliation."""
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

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
    """Load ducklake (and httpfs for remote URLs), honoring SSL_CERT_FILE for custom CA bundles."""
    db.execute('SET extension_directory = ?', [extension_folder()])
    for name in (('ducklake', 'httpfs') if remote else ('ducklake',)):
        try:
            db.execute(f'LOAD {name}')
        except duckdb.IOException:
            db.execute(f'INSTALL {name}')
            db.execute(f'LOAD {name}')
    if remote and (ca := os.environ.get('SSL_CERT_FILE')):
        db.execute('SET ca_cert_file = ?', [ca])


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


def safe_relative_path(base, rel):
    """Verify a catalog-supplied relative path stays strictly inside base (no traversal or absolute paths)."""
    posix = PurePosixPath(rel)
    if not rel or posix.is_absolute() or '..' in posix.parts or rel.startswith('/') or '\\' in rel:
        raise ValueError(f'o catálogo do acervo traz um nome de arquivo inválido: {rel}')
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


def _join_rel(schema_path, table_path, file_path):
    for part in (schema_path or '', table_path or '', file_path or ''):
        if part.startswith('/') or '..' in PurePosixPath(part).parts or '\\' in part:
            raise ValueError(f'o catálogo do acervo traz um nome de arquivo inválido: {part}')
    return f'{DATA_DIR}/{(schema_path or "")}{(table_path or "")}{(file_path or "")}'


def referenced_files_with_sizes(catalog_path, *, active_only=False, purchases=None, current_month=None):
    """Map relative paths under data/ to their expected file_size_bytes in a local DuckLake catalog.

    When purchases is given, entity tables keep only active files whose purchase min/max overlaps purchases,
    files that have active delete files, or files in current_month (for compaction).
    """
    where = 'WHERE f.end_snapshot IS NULL' if active_only else ''
    with duckdb.connect(str(catalog_path), read_only=True) as meta:
        data_rows = meta.execute(f"""
            SELECT f.data_file_id, t.table_id, t.table_name, s.path, t.path, f.path, f.file_size_bytes
            FROM ducklake_data_file f
            JOIN ducklake_table t USING (table_id)
            JOIN ducklake_schema s USING (schema_id) {where}""").fetchall()
        del_rows = meta.execute(f"""
            SELECT f.data_file_id, t.table_name, s.path, t.path, f.path, f.file_size_bytes
            FROM ducklake_delete_file f
            JOIN ducklake_table t USING (table_id)
            JOIN ducklake_schema s USING (schema_id) {where}""").fetchall()
        if purchases is None:
            result = {_join_rel(sp, tp, fp): sz for _, _, _, sp, tp, fp, sz in data_rows}
            result |= {_join_rel(sp, tp, fp): sz for _, _, sp, tp, fp, sz in del_rows}
            return result

        # Selective mode: always include records, archive, and files with active deletes.
        deleted_ids = {df_id for df_id, *_ in del_rows}
        stats = {}
        for df_id, col_name, min_v, max_v in meta.execute("""
                SELECT st.data_file_id, c.column_name, st.min_value, st.max_value
                FROM ducklake_file_column_stats st
                JOIN ducklake_column c ON c.table_id = st.table_id AND c.column_id = st.column_id
                WHERE c.column_name IN ('purchase', 'seen_at')""").fetchall():
            stats.setdefault(df_id, {})[col_name] = (min_v, max_v)

        always_tables = {'records', 'archive'}
        sorted_p = sorted(purchases)
        p_min, p_max = (sorted_p[0], sorted_p[-1]) if sorted_p else (None, None)
        selected_ids = set()
        result = {}
        for df_id, _, tname, sp, tp, fp, sz in data_rows:
            keep = tname in always_tables or df_id in deleted_ids
            if not keep and tname not in ('changes', 'event'):
                st = stats.get(df_id, {})
                if 'purchase' in st and p_min is not None:
                    fmin, fmax = st['purchase']
                    if fmin is None or fmax is None or (fmin <= p_max and fmax >= p_min):
                        keep = True
                elif 'purchase' not in st:
                    keep = True
                if not keep and current_month and 'seen_at' in st:
                    _, smax = st['seen_at']
                    if smax and str(smax).startswith(current_month):
                        keep = True
            if keep:
                selected_ids.add(df_id)
                result[_join_rel(sp, tp, fp)] = sz
        for df_id, tname, sp, tp, fp, sz in del_rows:
            if df_id in selected_ids or tname in always_tables:
                result[_join_rel(sp, tp, fp)] = sz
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


def _link_or_copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def copy_lake_for_write(published, destination, *, cache=None, allow_http=False, purchases=None, current_month=None):
    """Stage an existing published DuckLake into destination for an incremental write.

    Validates every path and file size against the catalog, hardlinks from cache so only one copy sits on disk,
    and prunes superseded files from the cache.
    """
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
        needed = referenced_files_with_sizes(dest / CATALOG, active_only=True, purchases=purchases, current_month=current_month)
        for rel in sorted(needed):
            src_file = safe_relative_path(src, rel)
            dst_file = safe_relative_path(dest, rel)
            if src_file.exists():
                _link_or_copy(src_file, dst_file)
        return

    dest.mkdir(parents=True, exist_ok=True)
    cat_bytes = fetch_url(f'{normalized}/{CATALOG}', allow_http=allow_http)
    (dest / CATALOG).write_bytes(cat_bytes)
    all_active = referenced_files_with_sizes(dest / CATALOG, active_only=True)
    needed = referenced_files_with_sizes(dest / CATALOG, active_only=True, purchases=purchases, current_month=current_month)
    cache_root = (Path(cache or cache_folder()) / 'writer-cache').resolve()
    cache_root.mkdir(parents=True, exist_ok=True)

    # Prune superseded files no longer referenced by active snapshots.
    for existing in list(cache_root.rglob('*')):
        if existing.is_file():
            rel = existing.relative_to(cache_root).as_posix()
            if rel not in all_active:
                existing.unlink(missing_ok=True)

    if not needed:
        return

    def bring(item):
        rel, expected_size = item
        cached = safe_relative_path(cache_root, rel)
        target = safe_relative_path(dest, rel)
        if not cached.exists() or (expected_size and cached.stat().st_size != expected_size):
            data = fetch_url(f'{normalized}/{rel}', allow_http=allow_http)
            if expected_size and len(data) != expected_size:
                raise OSError(f'o acervo não entregou {rel} inteiro ({len(data)} de {expected_size} bytes); tente de novo')
            if rel.endswith('.parquet') and (len(data) < 8 or data[:4] != b'PAR1' or data[-4:] != b'PAR1'):
                raise OSError(f'o acervo não entregou {rel} inteiro; tente de novo')
            cached.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=cached.parent, suffix='.part', delete=False) as stream:
                partial = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                partial.replace(cached)
            except FileExistsError:
                partial.unlink(missing_ok=True)
        _link_or_copy(cached, target)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(bring, sorted(needed.items())))
