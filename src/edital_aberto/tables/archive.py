"""The published tables: where each file lives and how its rows become a tender's current state."""
import json
import os
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from http.client import HTTPException
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen

CATALOG = 'catalog.json'
KEPT_DAYS = 30
# The index of each edition is split by the last two digits of the CNPJ, the 13th and 14th of a control number.
PARTS = [f'{n:02}' for n in range(100)]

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


def read_files(paths, by_name=False):
    """SQL that reads these files. A file's path says its edition and its state. DuckDB guesses the rows of a set of files
    from the first one, often the smallest state, and holds the smaller side of a join in memory: the number keeps it
    from ever choosing the files. The files of different kinds have different columns, which are then matched by name."""
    return ("read_parquet([" + ', '.join("'" + path.replace("'", "''") + "'" for path in paths)
            + f"], filename = true, explicit_cardinality = 1000000000{', union_by_name = true' if by_name else ''})")


def table_file(day, kind, uf):
    return f'tables/{day}/{kind}/{uf}.parquet'


def open_folder(day):
    return f'open/{day}'


def open_file(day, kind, uf):
    return f'{open_folder(day)}/{kind}/{uf}.parquet'


def index_file(folder, part):
    return f'{folder}/{part}.parquet'


def cache_folder():
    """Where this system keeps what a program can download again."""
    home = Path.home()
    base = dict(darwin=home / 'Library/Caches', win32=os.environ.get('LOCALAPPDATA') or home / 'AppData/Local').get(
        sys.platform, os.environ.get('XDG_CACHE_HOME') or home / '.cache')
    return Path(base) / 'edital-aberto'


class Archive:
    """Published files as local paths. Within one build only catalog.json is ever rewritten, so any other file is
    downloaded once and kept for the next sessions."""

    def __init__(self, source, cache=None):
        address = None if PureWindowsPath(source).is_absolute() else urlsplit(str(source))
        self.remote = bool(address and address.scheme)
        if self.remote and (address.scheme != 'https' or not address.netloc or address.query or address.fragment):
            raise ValueError('use um endereço HTTPS sem parâmetros ou uma pasta local de derivados')
        self.source = str(source).rstrip('/') if self.remote else str(source)
        self.folder = Path((cache or cache_folder()) if self.remote else source).resolve()
        self.build, self.current = self.folder, None
        self.lock = Lock()
        self.downloaded = 0  # bytes brought over the network since this was last zeroed

    def fetch(self, path):
        try:
            with urlopen(f'{self.source}/{path}', timeout=30) as response:
                if urlsplit(response.url).scheme != 'https':
                    raise ValueError('o acervo redirecionou para um endereço sem HTTPS')
                content = response.read()
                with self.lock:  # files are fetched by several threads
                    self.downloaded += len(content)
                return content
        except HTTPError as error:
            if error.code == 404:
                raise FileNotFoundError(path) from error
            raise
        except HTTPException as error:
            raise OSError(f'a conexão com o acervo caiu ao baixar {path}; tente de novo') from error

    def catalog(self):
        catalog = json.loads(self.fetch(CATALOG) if self.remote else (self.folder / CATALOG).read_bytes())
        if self.remote and catalog != self.current:
            # These names come from the network and become folders of this computer.
            names = catalog['build'], catalog['last_day'], *catalog['days'], *catalog['index']
            if not all(re.fullmatch(r'[0-9a-f]{32}|(index/)?[0-9]{4}-[0-9]{2}-[0-9]{2}', str(name)) for name in names):
                raise ValueError('o catálogo do acervo traz um nome de pasta inválido')
            self.build, self.current = self.folder / catalog['build'], catalog
            self.clean()
        return catalog

    def clean(self):
        """Drop the editions a newer one has replaced, and anything downloaded more than a month ago."""
        named = {open_folder(self.current['last_day']), *self.current['index']}
        for folder in [*self.build.glob('open/*'), *self.build.glob('index/*')]:
            if folder.relative_to(self.build).as_posix() not in named:
                shutil.rmtree(folder, ignore_errors=True)
        for path in self.folder.rglob('*.*'):
            with suppress(OSError):  # another session may be reading it, or have just dropped it
                if path.is_file() and path.stat().st_mtime < time.time() - KEPT_DAYS * 86400:
                    path.unlink()

    def file(self, path):
        local = self.build / path
        if not local.exists():
            if not self.remote:
                raise FileNotFoundError(path)
            content = self.fetch(path)
            if content[:4] != b'PAR1' or content[-4:] != b'PAR1':
                raise OSError(f'o acervo não entregou {path} inteiro; tente de novo')
            local.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=local.parent, suffix='.part', delete=False) as stream:
                partial = Path(stream.name)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                partial.rename(local)
            except FileExistsError:  # on Windows, when another session has just finished the same file
                partial.unlink()
        return str(local)

    def files(self, paths):
        with ThreadPoolExecutor(8) as pool:
            return list(pool.map(self.file, paths))
