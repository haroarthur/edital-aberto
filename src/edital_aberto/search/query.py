"""Answer a document search from the keyword index, reading the word files first."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from pathlib import Path

import duckdb

from edital_aberto.search.passages import BRASILIA, json_lines, prefix, suffix, words
from edital_aberto.tables.archive import Archive

# The measured ranking: BM25 over passages that share any word, then reciprocal rank fusion of the phrasings.
# k1 = 1.2 and b = 0.75 are the weights of that measurement; RRF keeps the first 300 tenders of each phrasing.
K1, B, RRF_K, RRF_KEEP = 1.2, 0.75, 60, 300


def normalize(text):
    return ' '.join(text.split()).casefold()


def quote_accepted(page, quote):
    """A quote counts only as the words of this page, at a word or number boundary. A blank quote does not."""
    folded = normalize(quote or '')
    if not folded or not page:
        return False
    # '000,00' is not on a page that says '12.000,00': a separator between digits is inside the number.
    return re.search(r'(?<!\w)(?<!\d[.,])' + re.escape(folded) + r'(?!\w)(?![.,]\d)', normalize(page)) is not None


class Index:
    """Local or HTTPS search files, as one question sees them. `opened` holds the size of every file the question
    read, which is what a computer without them downloads; `downloaded` holds only what this one fetched now."""

    def __init__(self, source, pages=None, archive=None):
        self.archive = archive
        self.remote = bool(archive and archive.remote)
        self.folder = Path(archive.folder if self.remote else source)
        # --pages is the pages folder itself, at an address or on this computer.
        pages = str(pages) if pages else (f'{archive.source}/pages' if self.remote else str(self.folder / 'pages'))
        self.pages = Archive(pages, self.folder if self.remote else None)
        self.opened, self.downloaded = {}, {}
        self.kept = None

    def clear(self):
        self.opened.clear()
        self.downloaded.clear()

    def catalog(self):
        """Fetched once a question and never from the cache: it says which cached files still stand."""
        if self.kept is None:
            data = (self.archive.fetch if self.remote else lambda path: (self.folder / path).read_bytes())(
                'search/catalog.json')
            catalog = json.loads(data)
            if self.remote:
                # These names come from the network and become folders of this computer.
                names = [*catalog['days'], *catalog.get('joined', []), *catalog['stamps'].values()]
                if not all(re.fullmatch(r'[0-9a-f]{32}|[0-9]{4}-[0-9]{2}(-[0-9]{2})?', str(name)) for name in names):
                    raise ValueError('o catálogo da busca traz um nome de pasta inválido')
            self.kept, self.size = catalog, len(data)
        self.opened['search/catalog.json'] = self.size
        if self.remote:
            self.downloaded['search/catalog.json'] = self.size
        return self.kept

    def files(self, kind, names, catalog, days=None):
        """Daily files, or the month's joined file once that month has been joined. A missing part is skipped.
        `days` asks only for the files that hold those days."""
        joined = set(catalog.get('joined', []))
        stamps = catalog.get('stamps', {})
        days = catalog['days'] if days is None else days
        wanted = [(f'search/{day}/{kind}/{name}', stamps.get(day)) for name in names
                  for day in days if day[:7] not in joined]
        wanted += [(f'search/{kind}/{month}/{name}', stamps.get(month))
                   for name in names for month in sorted(joined & {day[:7] for day in days})]

        def held(item):
            relative, stamp = item
            try:
                return self._held(self.folder, self.archive, relative, relative, stamp)
            except FileNotFoundError:
                return None

        with ThreadPoolExecutor(8) as pool:
            return [path for path in pool.map(held, wanted) if path]

    def _held(self, folder, archive, path, label, stamp):
        """The file on this computer, downloaded first when this stamp of it is not here yet."""
        if archive and archive.remote:
            # Under the cache of the archive the file comes from: a local data folder may be the published one.
            local = archive.folder / 'search-files' / stamp / label
            fetched = not local.exists()
            archive.file(path, local)
        else:
            local, fetched = folder / path, False
            if not local.is_file():
                raise FileNotFoundError(label)
        self.opened[label] = local.stat().st_size
        if fetched:
            self.downloaded[label] = self.opened[label]
        return str(local)

    def parquet(self, paths):
        listed = '[' + ', '.join("'" + path.replace("'", "''") + "'" for path in paths) + ']'
        return f'read_parquet({listed})'

    def page_file(self, name, read_at):
        """The JSONL the index points at, held on this computer. `read_at` places it in a day of the index."""
        # The name comes from the index, which may come from the network, and becomes a path and an address.
        if not re.fullmatch(r'[A-Za-z0-9._-]+\.jsonl', name):
            raise ValueError('o índice de busca traz um nome de página inválido')
        catalog = self.catalog()
        moment = datetime.fromisoformat(read_at)
        day = (moment.astimezone(BRASILIA) if moment.tzinfo else moment).date().isoformat()
        stamp = catalog.get('stamps', {}).get(day[:7] if day[:7] in catalog.get('joined', []) else day)
        return self._held(self.pages.folder, self.pages, name, f'pages/{name}', stamp)

    def page_text(self, name, read_at, page, member=None, locator=None):
        for line in json_lines(Path(self.page_file(name, read_at)).read_text(encoding='utf-8'))[1:]:
            row = json.loads(line)
            if row.get('page') == page and row.get('member') == member and (locator is None or row.get('locator') == locator):
                return row.get('text') or ''
        return ''


def search_documents(index, phrasings, controls):
    """Best passage of each tender, ranked before any passage file is opened."""
    index.clear()
    catalog = index.catalog()
    asked, warnings = [], []
    for phrase in phrasings:
        tokens = list(dict.fromkeys(words(phrase)))
        if tokens:
            asked.append((phrase, tokens))
        else:
            warnings.append(f'a formulação não tem palavra indexada: {phrase}')
    meta = dict(indice_ate=max(catalog['days']) if catalog.get('days') else None, avisos=warnings, lista_cortada=False,
                licitacoes_sem_texto=_without_text(index, catalog, controls))
    if not asked or not controls and controls is not None:
        return dict(ordenados=[], **meta)
    prefixes = sorted({prefix(token) for _, tokens in asked for token in tokens})
    posting_files = index.files('postings', [f'{part}.parquet' for part in prefixes], catalog)
    if not posting_files:
        warnings.append('nenhuma das palavras está no índice')
        return dict(ordenados=[], **meta)
    stats = [catalog.get('stats', {}).get(day, {}) for day in catalog['days']]
    total = sum(item.get('passages', 0) for item in stats) or 1
    average = max(sum(item.get('tokens', 0) for item in stats) / total, 1)
    fused, chosen, cut = {}, {}, False
    with duckdb.connect() as db:
        db.execute("SET memory_limit = '1GB'")
        db.execute("SET temp_directory = ''")
        listed = index.parquet(posting_files)
        replaced = index.files('replaced', ['all.parquet'], catalog)
        if replaced:
            listed = f"""(SELECT * FROM {listed} AS p WHERE NOT EXISTS (SELECT 1 FROM {index.parquet(replaced)} AS r
                       WHERE r.document = p.document AND r.attempt > p.attempt))"""
        for _, tokens in asked:
            rows = _rank(db, listed, tokens, controls, total, average)
            if len(rows) > RRF_KEEP:
                cut = True
            for place, (day, passage, control, score) in enumerate(rows[:RRF_KEEP]):
                fused[control] = fused.get(control, 0) + 1 / (RRF_K + place + 1)
                current = chosen.get(control)
                if current is None or score > current[0]:
                    chosen[control] = (score, day, passage)
    meta['lista_cortada'] = cut
    ordered = [dict(numeroControlePNCP=control, dia=day, trecho_id=passage, pontos=fused[control])
               for control, (score, day, passage) in sorted(chosen.items(), key=lambda item: -fused[item[0]])]
    return dict(ordenados=ordered, **meta)


def _rank(db, listed, tokens, controls, total, average):
    scope = '' if controls is None else 'WHERE control IN (SELECT unnest(?))'
    params = [tokens, total, average]
    if controls is not None:
        params.append(list(controls))
    return db.execute(f"""WITH raw AS (
            SELECT word, day, passage, n, control, tokens FROM {listed} WHERE word IN (SELECT unnest(?))),
        rarity AS (SELECT word, count(*) AS df FROM raw GROUP BY word),
        scored AS (
            SELECT day, passage, control, sum(ln(1 + (? - rarity.df + 0.5) / (rarity.df + 0.5)) * n * {K1 + 1}
                / (n + {K1} * ({1 - B} + {B} * tokens / ?))) AS score
            FROM raw JOIN rarity USING (word) {scope}
            GROUP BY day, passage, control, tokens)
        SELECT day, passage, control, score FROM scored
        QUALIFY row_number() OVER (PARTITION BY control ORDER BY score DESC, day, passage) = 1
        ORDER BY score DESC, day, passage""", params).fetchall()


def _without_text(index, catalog, controls):
    if controls is None:
        return None
    if not controls:
        return 0
    files = index.files('with-text', ['all.parquet'], catalog)
    if not files:
        return None
    with duckdb.connect() as db:
        found = {row[0] for row in db.execute(f'SELECT DISTINCT control FROM {index.parquet(files)}').fetchall()}
    return sum(control not in found for control in controls)


def excerpts(index, ranked):
    """Open passage pointers, page text and coverage only for the hits this answer will show."""
    if not ranked:
        return []
    catalog = index.catalog()
    grouped = {}
    for hit in ranked:
        grouped.setdefault(suffix(hit['numeroControlePNCP']), []).append(hit)
    # One call, so the coverage files of the shown tenders download together.
    index.files('coverage', [f'{part}.parquet' for part in grouped], catalog)
    with ThreadPoolExecutor(8) as pool:
        pointers = pool.map(lambda item: index.files('passages', [f'{item[0]}.parquet'], catalog,
                                                     sorted({hit['dia'] for hit in item[1]})), grouped.items())
    located = {}
    for hits, files in zip(grouped.values(), pointers):
        if not files:
            continue
        wanted = [(hit['dia'], hit['trecho_id']) for hit in hits]
        with duckdb.connect() as db:
            rows = db.execute(f"""SELECT id, day, control, url, member, page, locator, start, "end", method, file, read_at
                FROM {index.parquet(files)} WHERE (day, id) IN (SELECT * FROM (VALUES {', '.join('(?, ?)' for _ in wanted)}))""",
                              [value for pair in wanted for value in pair]).fetchall()
        for row in rows:
            located[(row[1], row[0])] = row

    def hold(page):
        with suppress(FileNotFoundError):  # the hit says which page is missing when it reads it
            index.page_file(*page)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(hold, {(row[10], row[11]) for row in located.values()}))
    shown = []
    for hit in ranked:
        row = located.get((hit['dia'], hit['trecho_id']))
        if row is None:
            hit['pagina_ausente'] = None
            shown.append(hit)
            continue
        _, _, control, url, member, page, locator, start, end, method, file, read_at = row
        hit.update(numeroControlePNCP=control, documento=url, membro=member, pagina=page, localizador=locator,
                   inicio=start, fim=end, leitura=method, arquivo=file, lido_em=read_at)
        try:
            text = index.page_text(file, read_at, page, member, locator)
            hit['trecho'] = text[start:end]
        except FileNotFoundError:
            hit['pagina_ausente'] = file
            hit['trecho'] = None
        hit.update(_files(index, catalog, control))
        shown.append(hit)
    return shown


def _files(index, catalog, control):
    files = index.files('coverage', [f'{suffix(control)}.parquet'], catalog)
    if not files:
        return dict(arquivos_lidos=None, arquivos_no_indice=None)
    with duckdb.connect() as db:
        read, total, chars, urls = db.execute(f"""SELECT count(DISTINCT url) FILTER (method <> 'unread'),
            count(DISTINCT url), coalesce(sum(chars), 0), list(DISTINCT url) FILTER (method <> 'unread')
            FROM (SELECT * FROM {index.parquet(files)} WHERE control = ?
                  QUALIFY attempt = max(attempt) OVER (PARTITION BY url))""", [control]).fetchone()
    return dict(arquivos_lidos=read, arquivos_no_indice=total, caracteres_lidos=chars, arquivos=urls or [])


def open_page(index, control, url, page, member=None, quote=None):
    index.clear()
    catalog = index.catalog()
    files = index.files('coverage', [f'{suffix(control)}.parquet'], catalog)
    if not files:
        raise ValueError('esta contratação não está no índice de busca')
    with duckdb.connect() as db:
        found = db.execute(f"""SELECT file, member, locator, method, attempt, read_at FROM {index.parquet(files)}
            WHERE control = ? AND url = ? AND page IS NOT DISTINCT FROM ? AND member IS NOT DISTINCT FROM ?
            ORDER BY attempt DESC LIMIT 1""", [control, url, page, member]).fetchone()
    if not found:
        raise ValueError('essa página não está no índice')
    file, member, locator, method, _, read_at = found
    text = index.page_text(file, read_at, page, member, locator)
    answer = dict(numeroControlePNCP=control, documento=url, membro=member, pagina=page, localizador=locator,
                  leitura=method, lido_em=read_at, texto=text, **_files(index, catalog, control))
    answer['baixado_bytes'] = sum(index.downloaded.values())
    if quote is not None:
        answer['citacao_aceita'] = quote_accepted(text, quote)
    return answer


def file_share(indexed, listed):
    """Indexed files over the files the tables list. A second reading of a file counts once."""
    listed = {item for item in listed if item}
    if not listed:
        return None
    return round(len(set(indexed or []) & listed) / len(listed), 4)
