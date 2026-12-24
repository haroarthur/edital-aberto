"""Answer a document search from the keyword index, reading the word files first."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import duckdb

from edital_aberto.search.passages import prefix, suffix, words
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
    """Local or HTTPS search files, as one question sees them. Each file opened is counted once, at its full size."""

    def __init__(self, source, pages=None, archive=None):
        self.archive = archive
        self.remote = bool(archive and archive.remote)
        self.folder = Path(archive.folder if self.remote else source)
        self.pages = None if pages and '://' in str(pages) else (Path(pages) if pages else None)
        self.pages_url = str(pages).rstrip('/') if pages and '://' in str(pages) else None
        self.read = {}
        self.kept = None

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
        self.read['search/catalog.json'] = self.size
        return self.kept

    def files(self, kind, name, catalog):
        """Daily files, or the month's joined file once that month has been joined. A missing part is skipped."""
        joined = set(catalog.get('joined', []))
        found = [(day, f'search/{day}/{kind}/{name}') for day in catalog['days'] if day[:7] not in joined]
        found += [(month, f'search/{kind}/{month}/{name}') for month in sorted(joined)]
        kept = []
        for part, path in found:
            try:
                kept.append(self._local(path, catalog.get('stamps', {}).get(part)))
            except FileNotFoundError:
                continue
        return kept

    def parquet(self, paths):
        listed = '[' + ', '.join("'" + path.replace("'", "''") + "'" for path in paths) + ']'
        return f'read_parquet({listed})'

    def page_text(self, relative, page, member=None, locator=None):
        """The text of one page, from the JSONL the index points at."""
        raw = self._page_bytes(relative)
        for line in raw.decode().splitlines()[1:]:
            row = json.loads(line)
            if row.get('page') == page and row.get('member') == member and (locator is None or row.get('locator') == locator):
                return row.get('text') or '', row.get('method')
        return '', None

    def _page_bytes(self, name):
        relative = f'pages/{name}'
        if self.pages_url:
            data = _https(self.pages_url, relative)
            self.read[relative] = len(data)
            return data
        if self.remote and self.pages is None:
            data = self.archive.fetch(relative)
            self.read[relative] = len(data)
            return data
        path = (self.pages or self.folder / 'pages') / name
        if not path.is_file():
            raise FileNotFoundError(relative)
        data = path.read_bytes()
        self.read.setdefault(relative, len(data))
        return data

    def _local(self, relative, stamp):
        if self.remote:
            path = Path(self.archive.file(relative, self.folder / 'search-files' / stamp / relative))
        else:
            path = self.folder / relative
            if not path.is_file():
                raise FileNotFoundError(relative)
        self.read.setdefault(relative, path.stat().st_size)
        return str(path)


def _https(root, relative):
    address = urlsplit(root)
    if address.scheme != 'https' or not address.netloc:
        raise ValueError('use um endereço HTTPS sem parâmetros ou uma pasta local')
    return Archive(root).fetch(relative)


def search_documents(index, phrasings, controls):
    """Best passage of each tender, ranked before any passage file is opened. Bytes are the files this call opened."""
    index.read.clear()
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
        return dict(ordenados=[], **meta, baixado_bytes=sum(index.read.values()))
    prefixes = sorted({prefix(token) for _, tokens in asked for token in tokens})
    posting_files = [path for part in prefixes for path in index.files('postings', f'{part}.parquet', catalog)]
    if not posting_files:
        warnings.append('nenhuma das palavras está no índice')
        return dict(ordenados=[], **meta, baixado_bytes=sum(index.read.values()))
    stats = [catalog.get('stats', {}).get(day, {}) for day in catalog['days']]
    total = sum(item.get('passages', 0) for item in stats) or 1
    average = max(sum(item.get('tokens', 0) for item in stats) / total, 1)
    fused, chosen, cut = {}, {}, False
    with duckdb.connect() as db:
        db.execute("SET memory_limit = '1GB'")
        db.execute("SET temp_directory = ''")
        listed = index.parquet(posting_files)
        replaced = index.files('replaced', 'all.parquet', catalog)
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
    return dict(ordenados=ordered, **meta, baixado_bytes=sum(index.read.values()))


def _rank(db, listed, tokens, controls, total, average):
    scope = '' if controls is None else 'AND control IN (SELECT unnest(?))'
    params = [tokens, total, average, tokens]
    if controls is not None:
        params.append(list(controls))
    return db.execute(f"""WITH raw AS (
            SELECT word, day, passage, n, control, tokens FROM {listed} WHERE word IN (SELECT unnest(?))),
        rarity AS (SELECT word, count(DISTINCT day || ':' || passage::VARCHAR) AS df FROM raw GROUP BY word),
        scored AS (
            SELECT day, passage, control, sum(ln(1 + (? - rarity.df + 0.5) / (rarity.df + 0.5)) * n * {K1 + 1}
                / (n + {K1} * ({1 - B} + {B} * tokens / ?))) AS score
            FROM raw JOIN rarity USING (word) WHERE word IN (SELECT unnest(?)) {scope}
            GROUP BY day, passage, control, tokens)
        SELECT day, passage, control, score FROM scored
        QUALIFY row_number() OVER (PARTITION BY control ORDER BY score DESC, day, passage) = 1
        ORDER BY score DESC, day, passage""", params).fetchall()


def _without_text(index, catalog, controls):
    if controls is None:
        return None
    if not controls:
        return 0
    files = index.files('with-text', 'all.parquet', catalog)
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
    located = {}
    for part, hits in grouped.items():
        files = index.files('passages', f'{part}.parquet', catalog)
        if not files:
            for hit in hits:
                hit['pagina_ausente'] = None
            continue
        wanted = [(hit['dia'], hit['trecho_id']) for hit in hits]
        with duckdb.connect() as db:
            rows = db.execute(f"""SELECT id, day, control, url, member, page, locator, start, "end", method, file, read_at
                FROM {index.parquet(files)} WHERE (day, id) IN (SELECT * FROM (VALUES {', '.join('(?, ?)' for _ in wanted)}))""",
                              [value for pair in wanted for value in pair]).fetchall()
        for row in rows:
            located[(row[1], row[0])] = row
    shown = []
    for hit in ranked:
        row = located.get((hit['dia'], hit['trecho_id']))
        if row is None:
            hit['pagina_ausente'] = hit.get('pagina_ausente')
            shown.append(hit)
            continue
        _, _, control, url, member, page, locator, start, end, method, file, read_at = row
        hit.update(numeroControlePNCP=control, documento=url, membro=member, pagina=page, localizador=locator,
                   inicio=start, fim=end, leitura=method, arquivo=file, lido_em=read_at)
        try:
            text, _ = index.page_text(file, page, member, locator)
            hit['trecho'] = text[start:end]
        except FileNotFoundError:
            hit['pagina_ausente'] = file
            hit['trecho'] = None
        hit.update(_files(index, catalog, control))
        shown.append(hit)
    return shown


def _files(index, catalog, control):
    files = index.files('coverage', f'{suffix(control)}.parquet', catalog)
    if not files:
        return dict(arquivos_lidos=None, arquivos_no_indice=None)
    with duckdb.connect() as db:
        read, total, chars, urls = db.execute(f"""SELECT count(DISTINCT url) FILTER (method <> 'unread'),
            count(DISTINCT url), coalesce(sum(chars), 0), list(DISTINCT url) FILTER (method <> 'unread')
            FROM (SELECT * FROM {index.parquet(files)} WHERE control = ?
                  QUALIFY attempt = max(attempt) OVER (PARTITION BY url))""", [control]).fetchone()
    return dict(arquivos_lidos=read, arquivos_no_indice=total, caracteres_lidos=chars, arquivos=urls or [])


def open_page(index, control, url, page, member=None, quote=None):
    catalog = index.catalog()
    index.read.clear()
    files = index.files('coverage', f'{suffix(control)}.parquet', catalog)
    if not files:
        raise ValueError('esta contratação não está no índice de busca')
    with duckdb.connect() as db:
        found = db.execute(f"""SELECT file, member, locator, method, attempt, read_at FROM {index.parquet(files)}
            WHERE control = ? AND url = ? AND page IS NOT DISTINCT FROM ? AND member IS NOT DISTINCT FROM ?
            ORDER BY attempt DESC LIMIT 1""", [control, url, page, member]).fetchone()
    if not found:
        raise ValueError('essa página não está no índice')
    file, member, locator, method, _, read_at = found
    text, _ = index.page_text(file, page, member, locator)
    answer = dict(numeroControlePNCP=control, documento=url, membro=member, pagina=page, localizador=locator,
                  leitura=method, lido_em=read_at, texto=text, **_files(index, catalog, control),
                  baixado_bytes=sum(index.read.values()))
    if quote is not None:
        answer['citacao_aceita'] = quote_accepted(text, quote)
    return answer


def file_share(indexed, listed):
    """Indexed files over the files the tables list. A second reading of a file counts once."""
    listed = {item for item in listed if item}
    if not listed:
        return None
    return round(len(set(indexed or []) & listed) / len(listed), 4)
