"""The published tables: where each file lives and how its rows become a tender's current state."""
import json
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PureWindowsPath
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen

CATALOG = 'catalog.json'

# An answer is the whole of its address: the newest one replaces what the address brought before, and a page
# that is not full also ends the pages after it. A record stands alone, whatever list brought it. A history only
# grows, so its events add up; each reading leaves a row without data, which also ends an earlier failure.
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
WHERE kind IN ('purchase', 'contract', 'price_record') AND data IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY kind, entity ORDER BY seen_at DESC) = 1
UNION ALL
SELECT kind, purchase, entity, url, p.seen_at, data FROM pages p JOIN readings r USING (path, page)
WHERE data IS NOT NULL AND (kind = 'event' OR kind <> 'gap' AND r.seen_at = p.seen_at AND NOT EXISTS (
    FROM readings e WHERE e.path = p.path AND e.page < p.page AND e.ends AND e.seen_at > p.seen_at))
UNION ALL
SELECT kind, purchase, entity, url, p.seen_at, data FROM pages p LEFT JOIN readings r USING (path, page)
WHERE kind = 'gap' AND p.seen_at > coalesce(r.seen_at, '-infinity')
QUALIFY row_number() OVER (PARTITION BY url ORDER BY p.seen_at DESC) = 1"""


def read_files(paths):
    """SQL that reads these files. A file's path says its edition and its state."""
    return "read_parquet([" + ', '.join("'" + path.replace("'", "''") + "'" for path in paths) + "], filename = true)"


def table_file(day, uf):
    return f'tables/{day}/{uf}.parquet'


def open_file(day, uf):
    return f'open/{day}/{uf}.parquet'


def index_file(folder, part):
    return f'{folder}/{part}.parquet'


class Archive:
    """Published files as local paths. Only catalog.json is ever rewritten, so any other file is fetched once."""

    def __init__(self, source):
        address = None if PureWindowsPath(source).is_absolute() else urlsplit(str(source))
        self.remote = bool(address and address.scheme)
        if self.remote and (address.scheme != 'https' or not address.netloc or address.query or address.fragment):
            raise ValueError('use um endereço HTTPS sem parâmetros ou uma pasta local de derivados')
        self.source = str(source).rstrip('/') if self.remote else str(source)
        self.scratch = tempfile.TemporaryDirectory(prefix='edital-aberto-') if self.remote else None
        self.folder = Path(self.scratch.name if self.remote else self.source).resolve()

    def fetch(self, path):
        try:
            with urlopen(f'{self.source}/{path}', timeout=30) as response:
                if urlsplit(response.url).scheme != 'https':
                    raise ValueError('o acervo redirecionou para um endereço sem HTTPS')
                return response.read()
        except HTTPError as error:
            if error.code == 404:
                raise FileNotFoundError(path) from error
            raise

    def catalog(self):
        return json.loads(self.fetch(CATALOG) if self.remote else (self.folder / CATALOG).read_bytes())

    def file(self, path):
        local = self.folder / path
        if not local.exists():
            if not self.remote:
                raise FileNotFoundError(path)
            content = self.fetch(path)
            local.parent.mkdir(parents=True, exist_ok=True)
            partial = local.with_suffix('.tmp')
            partial.write_bytes(content)
            partial.replace(local)
        return str(local)

    def files(self, paths):
        with ThreadPoolExecutor(8) as pool:
            return list(pool.map(self.file, paths))

    def forget(self, folder):
        if self.remote:
            shutil.rmtree(self.folder / folder, ignore_errors=True)
