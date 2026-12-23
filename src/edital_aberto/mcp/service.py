"""Structured retrieval from the published Parquet derivatives."""
import json
import re
import sqlite3
import tempfile
import time
import unicodedata
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path, PureWindowsPath
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import duckdb

from edital_aberto.pncp.identifiers import UFS, control_parts

TABLES = ('purchase', 'item', 'result', 'document', 'event', 'contract', 'price_record', 'amendment')
FUNCTIONS = frozenset('abs avg coalesce count date datetime glob ifnull instr json_array_length json_extract json_type length like lower ltrim max min nullif replace round rtrim strftime substr sum total trim typeof upper'.split())


def citation(control):
    cnpj, sequence, year = control_parts('compra', control)
    return f'https://pncp.gov.br/app/editais/{cnpj}/{year}/{int(sequence)}'


def terms(value):
    folded = unicodedata.normalize('NFKD', value or '').casefold()
    return re.findall(r'\w+', ''.join(c for c in folded if not unicodedata.combining(c)))


def tender_path(control):
    cnpj, sequence, year = control_parts('compra', control)
    return f'tender/{cnpj}/{year}/{sequence}.parquet'


def entry(row):
    return dict(tabela=row['kind'], campo=json.loads(row['data']) if row['data'] is not None else None,
                origem=row['url'], visto_em=row['seen_at'])


def group(rows):
    result = {}
    for row in rows:
        if row['purchase'] is not None:
            result.setdefault(row['purchase'], []).append(row)
    return result


def envelope(control, rows, *, answer):
    relevant = [r for r in rows if r['purchase'] in (None, control)]
    return dict(numeroControlePNCP=control, enderecoPNCP=citation(control),
                ultima_verificacao=max((r['seen_at'] for r in relevant if r['kind'] != 'gap'), default=None),
                lacunas=[entry(r) for r in relevant if r['kind'] == 'gap' and r['data'] is not None],
                dados=answer)


def restricted_query(rows, sql):
    with closing(sqlite3.connect(':memory:', autocommit=True)) as db:
        for kind in TABLES:
            db.execute(f'CREATE TABLE {kind} (purchase TEXT, entity TEXT, url TEXT, seen_at TEXT, data TEXT)')
            db.executemany(f'INSERT INTO {kind} VALUES (?, ?, ?, ?, ?)',
                           ((r['purchase'], r['entity'], r['url'], r['seen_at'], r['data'])
                            for r in rows if r['kind'] == kind))
        db.execute('PRAGMA query_only = ON')
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 16_384)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4_000_000)
        deadline = time.monotonic() + 2
        db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)

        def authorize(action, table, arg, database, _trigger):
            ok = (action == sqlite3.SQLITE_SELECT
                  or action == sqlite3.SQLITE_READ and database in (None, 'main') and table in TABLES
                  or action == sqlite3.SQLITE_FUNCTION and arg in FUNCTIONS)
            return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY

        db.set_authorizer(authorize)
        cursor = db.execute(sql)
        names = [r[0] for r in cursor.description]
        if 'purchase' not in names or len(set(names)) != len(names):
            raise ValueError('inclua a coluna purchase e use nomes distintos para as colunas')
        result = cursor.fetchmany(101)
        if len(result) > 100:
            raise ValueError('a consulta devolveu mais de 100 linhas; restrinja o resultado')
        if any(isinstance(value, bytes) for row in result for value in row):
            raise ValueError('a consulta deve devolver valores JSON, não dados binários')
        return [dict(zip(names, r)) for r in result]


class Catalog:
    def __init__(self, source, states):
        invalid = set(states) - UFS
        if not states or invalid:
            raise ValueError('informe siglas de estados do Brasil')
        parsed = None if PureWindowsPath(source).is_absolute() else urlsplit(source)
        self.remote = bool(parsed and parsed.scheme)
        if self.remote and (parsed.scheme != 'https' or not parsed.netloc or parsed.query or parsed.fragment):
            raise ValueError('use um endereço HTTPS sem parâmetros ou uma pasta local de derivados')
        self.source = source.rstrip('/') if self.remote else source
        self.states = sorted(set(states))
        self.loaded = None
        self.open_rows = []

    @staticmethod
    def today():
        return datetime.now(ZoneInfo('America/Sao_Paulo')).date()

    def read(self, path, *, optional=False):
        if not self.remote:
            try:
                return (Path(self.source) / path).read_bytes()
            except FileNotFoundError:
                if optional:
                    return None
                raise
        try:
            with urlopen(f'{self.source}/{path}', timeout=30) as response:
                if urlsplit(response.url).scheme != 'https':
                    raise ValueError('o acervo redirecionou para um endereço sem HTTPS')
                return response.read()
        except HTTPError as error:
            if optional and error.code == 404:
                return None
            raise

    def rows(self, path, *, optional=False):
        content = self.read(path, optional=optional)
        if content is None:
            return None
        with tempfile.TemporaryDirectory() as tmp, duckdb.connect(config={'autoload_known_extensions': False,
                                                                        'autoinstall_known_extensions': False}) as db:
            local = Path(tmp) / 'data.parquet'
            local.write_bytes(content)
            db.execute("SET TimeZone = 'UTC'")
            cursor = db.execute('SELECT * REPLACE (seen_at::VARCHAR AS seen_at) FROM read_parquet(?)', [str(local)])
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row)) for row in cursor.fetchall()]

    def opens(self):
        today = self.today()
        if self.loaded != today:
            self.open_rows = [row for uf in self.states for row in self.rows(f'open/{uf}.parquet')]
            self.loaded = today
        return self.open_rows

    def coverage(self, rows):
        gaps = {r['url']: entry(r) for r in rows if r['kind'] == 'gap' and r['data'] is not None}
        return dict(estados=self.states, escopo='abertas', lacunas=list(gaps.values()),
                    ultima_verificacao=max((r['seen_at'] for r in rows if r['kind'] == 'purchase'), default=None))

    def search(self, words: str, uf: str | None = None, municipio: str | None = None,
               cnpj: str | None = None, modalidade: int | None = None, prazo_ate: str | None = None,
               valor_minimo: float | None = None, valor_maximo: float | None = None,
               beneficio: int | None = None, limit: int = 30):
        needles = set(terms(words))
        if not needles or not 1 <= limit <= 100 or uf is not None and uf not in self.states:
            raise ValueError('informe palavras, um estado escolhido e limite entre 1 e 100')
        deadline = date.fromisoformat(prazo_ate) if prazo_ate else None
        rows = self.opens()
        gaps = [r for r in rows if r['kind'] == 'gap' and r['purchase'] is None]
        hits = []
        for control, records in group(rows).items():
            tender = next((r for r in records if r['kind'] == 'purchase'), None)
            if tender is None:
                continue
            data = json.loads(tender['data'])
            unit = data.get('unidadeOrgao') or {}
            org = data.get('orgaoEntidade') or {}
            value = data.get('valorTotalEstimado')
            if (uf and unit.get('ufSigla') != uf or municipio and terms(municipio) != terms(unit.get('municipioNome'))
                    or cnpj and org.get('cnpj') != cnpj or modalidade is not None and data.get('modalidadeId') != modalidade
                    or deadline and date.fromisoformat(data['dataEncerramentoProposta'][:10]) > deadline
                    or valor_minimo is not None and (value is None or value <= 0 or value < valor_minimo)
                    or valor_maximo is not None and (value is None or value <= 0 or value > valor_maximo)):
                continue
            items = [r for r in records if r['kind'] == 'item']
            if beneficio is not None and not any(json.loads(r['data']).get('tipoBeneficio') == beneficio for r in items):
                continue
            title = data.get('objetoCompra')
            fragments = [dict(campo='objetoCompra', texto=title, origem=tender['url'])]
            fragments.extend(dict(campo='descricao', texto=item.get('descricao'), numeroItem=item.get('numeroItem'),
                                  origem=r['url']) for r in items if (item := json.loads(r['data'])))
            found = [f for f in fragments if needles.intersection(terms(f['texto']))]
            if needles <= {word for f in found for word in terms(f['texto'])}:
                hits.append(envelope(control, records + gaps, answer=dict(objetoCompra=title,
                    dataEncerramentoProposta=data.get('dataEncerramentoProposta'), valorTotalEstimado=value,
                    correspondencias=found)))
        return dict(resultados=hits[:limit], total=len(hits), cobertura=self.coverage(rows))

    def get_tender(self, control: str):
        rows = self.opens()
        records = [r for r in rows if r['purchase'] == control]
        if records:
            records += [r for r in rows if r['kind'] == 'gap' and r['purchase'] is None]
        else:
            records = self.rows(tender_path(control), optional=True)
        if not records:
            return envelope(control, rows, answer=None)
        return envelope(control, records, answer=[entry(r) for r in records if r['kind'] != 'gap'])

    def list_changes(self, since: str, limit: int = 100, until: str | None = None):
        start = date.fromisoformat(since)
        if not 1 <= limit <= 100:
            raise ValueError('limite entre 1 e 100')
        catalog = json.loads(self.read('catalog.json'))
        first = date.fromisoformat(catalog['first_day'])
        end = min(date.fromisoformat(catalog['last_day']), date.fromisoformat(until) if until else date.max)
        hits, gaps, checked = [], [], []
        current = end
        while current >= max(first, start):
            daily = []
            for uf in self.states:
                records = self.rows(f'changes/{current}/{uf}.parquet', optional=True)
                if records is None:
                    gaps.append(dict(estado=uf, dia=str(current), motivo='dia sem arquivo publicado'))
                else:
                    daily.extend(records)
            global_gaps = [r for r in daily if r['kind'] == 'gap' and r['purchase'] is None]
            gaps.extend(entry(r) for r in {r['url']: r for r in global_gaps if r['data'] is not None}.values())
            checked.append(str(current))
            for control, records in group(daily).items():
                changes = [dict(entry(r), antes=json.loads(r['previous']) if r['previous'] else None)
                           for r in records if r['kind'] != 'gap']
                if changes:
                    hits.append(envelope(control, records + global_gaps, answer=changes))
            current -= timedelta(days=1)
            if len(hits) >= limit:
                break
        return dict(resultados=hits, cobertura=dict(estados=self.states, dias=checked, lacunas=gaps,
                    primeiro_dia=catalog['first_day'], ultimo_dia=catalog['last_day']),
                    proximo_ate=str(current) if current >= max(first, start) else None)

    def query(self, sql: str):
        rows = self.opens()
        by_purchase = group(rows)
        gaps = [r for r in rows if r['purchase'] is None]
        found = restricted_query(rows, sql)
        if any(not isinstance(row['purchase'], str) or row['purchase'] not in by_purchase for row in found):
            raise ValueError('purchase deve identificar uma contratação no conjunto consultado')
        return dict(resultados=[envelope(row['purchase'], by_purchase[row['purchase']] + gaps, answer=row)
                                for row in found], cobertura=self.coverage(rows))
