"""Answer a document search from the keyword index, reading only the files the words touch."""
import json
from pathlib import Path

import duckdb

from edital_aberto.search.index import catalog_path, prefix, suffix
from edital_aberto.search.passages import words

WINDOW = 1000  # passages fused per phrasing: enough for the measured sets, and a bound at national size
QUOTE = 'citacao_aceita'


def normalize(text):
    return ' '.join(text.split()).casefold()


def quote_accepted(page, quote):
    """A quote counts only as the words of this page. A changed digit does not."""
    if not quote or not page:
        return False
    return normalize(quote) in normalize(page)


class Index:
    """Local or HTTPS search files. Each file a question opens is counted once, at its full size."""

    def __init__(self, source, pages=None):
        self.source = str(source).rstrip('/')
        self.remote = '://' in self.source
        self.folder = Path(self.source).resolve()
        self.pages = Path(pages).resolve() if pages else self.folder / 'pages'
        self.read = {}

    def catalog(self):
        return json.loads(self._bytes('search/catalog.json'))

    def files(self, kind, name, catalog):
        """Daily files, or the month's joined file once that month has been joined."""
        found = []
        joined = set(catalog.get('joined', []))
        joined_root = dict(postings='index', coverage='coverage', passages='passages')[kind]
        for day in catalog['days']:
            if day[:7] in joined:
                continue
            found.append(f'search/{day}/{kind}/{name}')
        for month in joined:
            found.append(f'search/{joined_root}/{month}/{name}')
        return [path for path in found if self._exists(path)]

    def parquet(self, paths):
        local = [self._local(path) for path in paths]
        listed = '[' + ', '.join("'" + path.replace("'", "''") + "'" for path in local) + ']'
        return f'read_parquet({listed})'

    def page_text(self, relative, page, member=None, locator=None):
        """The text of one page, from the JSONL the index points at."""
        path = self.pages / relative
        if not path.is_file():
            raise FileNotFoundError(relative)
        raw = path.read_bytes()
        self.read.setdefault(f'pages/{relative}', len(raw))
        for line in raw.decode().splitlines()[1:]:
            row = json.loads(line)
            if row.get('page') == page and row.get('member') == member and (locator is None or row.get('locator') == locator):
                return row.get('text') or '', row.get('method')
        return '', None

    def _exists(self, relative):
        if self.remote:
            return True
        return (self.folder / relative).is_file()

    def _local(self, relative):
        path = self.folder / relative
        if not path.is_file():
            raise FileNotFoundError(relative)
        self.read.setdefault(relative, path.stat().st_size)
        return str(path)

    def _bytes(self, relative):
        path = self.folder / relative
        if not path.is_file():
            raise FileNotFoundError(relative)
        data = path.read_bytes()
        self.read.setdefault(relative, len(data))
        return data


def phrasings_of(words_text, formulacoes):
    if formulacoes is not None:
        return formulacoes
    if words_text:
        return [words_text]
    raise ValueError('informe as palavras ou até 13 formulações')


def search_documents(index, phrasings, controls):
    """One best passage per named tender. Bytes counted are the files this call opened."""
    index.read.clear()
    catalog = index.catalog()
    asked = [(phrase, words(phrase)) for phrase in phrasings]
    if any(not tokens for _, tokens in asked):
        raise ValueError('informe ao menos uma palavra, fora as de ligação')
    if not controls:
        return [], sum(index.read.values())
    prefixes = sorted({prefix(token) for _, tokens in asked for token in tokens})
    posting_files = [path for part in prefixes for path in index.files('postings', f'{part}.parquet', catalog)]
    passage_files = [path for part in sorted({suffix(control) for control in controls})
                     for path in index.files('passages', f'{part}.parquet', catalog)]
    if not posting_files or not passage_files:
        return [], sum(index.read.values())
    with duckdb.connect() as db:
        db.execute("SET memory_limit = '1GB'")
        db.execute("SET temp_directory = ''")
        db.execute(f"""CREATE TEMP TABLE located AS SELECT id, day, control, url, member, page, locator, start, "end",
            method, file FROM {index.parquet(passage_files)} WHERE control IN (SELECT unnest(?))""", [list(controls)])
        ranked = []
        for phrase, tokens in asked:
            hits = db.execute(f"""SELECT p.day, p.passage, sum(p.n) AS score
                FROM {index.parquet(posting_files)} p JOIN located l ON p.day = l.day AND p.passage = l.id
                WHERE p.word IN (SELECT unnest(?)) GROUP BY p.day, p.passage
                HAVING count(DISTINCT p.word) = ? ORDER BY score DESC, p.day, p.passage LIMIT {WINDOW}""",
                              [tokens, len(tokens)]).fetchall()
            ranked.append({(day, passage): 1 / (place + 1) for place, (day, passage, _) in enumerate(hits)})
        fused = {}
        for ranks in ranked:
            for key, score in ranks.items():
                fused[key] = fused.get(key, 0) + score
        rows = db.execute("""SELECT id, day, control, url, member, page, locator, start, "end", method, file
            FROM located""").fetchall() if fused else []
    best = {}
    for identifier, day, control, url, member, page, locator, start, end, method, file in rows:
        score = fused.get((day, identifier))
        if score is None:
            continue
        current = best.get(control)
        if current is None or score > current[0]:
            best[control] = (score, dict(numeroControlePNCP=control, documento=url, membro=member, pagina=page,
                                         localizador=locator, inicio=start, fim=end, leitura=method, arquivo=file,
                                         dia=day))
    results = []
    for _, hit in sorted(best.values(), key=lambda item: -item[0]):
        text, _ = index.page_text(hit['arquivo'], hit['pagina'], hit['membro'], hit['localizador'])
        hit['trecho'] = text[hit['inicio']:hit['fim']]
        hit.update(coverage(index, catalog, hit['numeroControlePNCP']))
        results.append(hit)
    return results, sum(index.read.values())


def coverage(index, catalog, control):
    files = index.files('coverage', f'{suffix(control)}.parquet', catalog)
    if not files:
        return dict(paginas=0, paginas_lidas=0, parcela_lida=None)
    with duckdb.connect() as db:
        read, total, chars = db.execute(f"""SELECT count(*) FILTER (method <> 'unread'), count(*),
            coalesce(sum(chars), 0) FROM {index.parquet(files)} WHERE control = ?""", [control]).fetchone()
    return dict(paginas=total, paginas_lidas=read, caracteres_lidos=chars,
                parcela_lida=None if not total else round(read / total, 4))


def open_page(index, control, url, page, member=None, quote=None):
    catalog = index.catalog()
    index.read.clear()
    files = index.files('coverage', f'{suffix(control)}.parquet', catalog)
    if not files:
        raise ValueError('esta contratação não está no índice de busca')
    with duckdb.connect() as db:
        found = db.execute(f"""SELECT file, member, locator, method, attempt FROM {index.parquet(files)}
            WHERE control = ? AND url = ? AND page IS NOT DISTINCT FROM ? AND member IS NOT DISTINCT FROM ?
            ORDER BY attempt DESC LIMIT 1""", [control, url, page, member]).fetchone()
    if not found:
        raise ValueError('essa página não está no índice')
    file, member, locator, method, _ = found
    text, _ = index.page_text(file, page, member, locator)
    answer = dict(numeroControlePNCP=control, documento=url, membro=member, pagina=page, localizador=locator,
                  leitura=method, texto=text, **coverage(index, catalog, control), baixado_bytes=sum(index.read.values()))
    if quote is not None:
        answer[QUOTE] = quote_accepted(text, quote)
    return answer
