"""The published tables and the four structured MCP tools, on answers recorded from PNCP.

The intents are the rules of specs/mcp.md, the capabilities of specs/product.md and the national proof of
specs/architecture.md.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from zipfile import ZipFile
from base64 import b64decode
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import ascii_lowercase
from threading import Thread
from zoneinfo import ZoneInfo

import duckdb
import pytest

from edital_aberto.mcp import service
from edital_aberto.mcp.__main__ import serve
from edital_aberto.mcp.service import ANSWER, Reader
from edital_aberto.model import DAY_KINDS, FIELDS, KINDS, OPEN_KINDS
from edital_aberto.tables import __main__ as tables
from edital_aberto.tables.__main__ import build
from edital_aberto.tables.archive import (
    CATALOG,
    CURRENT_ROWS,
    attach_lake,
    catalog_info,
    load_extensions,
    parse_source,
    referenced_files,
)
from scripts.build_mcpb import build_bundle
from scripts.replay_tables import prepare

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'tests/fixtures/pncp/live'
SERGIPE = LIVE / 'sergipe-five.jsonl'
BOQUIM = '11270608000152-1-000007/2026'
IPOJUCA = '11294386000108-1-000206/2026'
FORTALEZA = '06928790000156-1-000051/2026'
FOOD = '00918900000112-1-000001/2027'  # proposals from 2026-12-23 08:30 to 2027-01-21 08:30
SAVED = json.loads((LIVE / 'school-food.json').read_bytes())
ITEMS = json.loads(SAVED['items']['body'])  # 13 has no benefit; 23, 51 and 57 are only for small companies
PURCHASE = 'https://pncp.gov.br/api/pncp/v1/orgaos/00918900000112/compras/2027/1'
ITEMS_URL = PURCHASE + '/itens?pagina={}&tamanhoPagina=3'
ADDRESS_OF_FOOD = PURCHASE.replace('/api/pncp/', '/api/consulta/')
ROW = json.dumps(json.loads(SAVED['updates']['body'])['data'][0])
ADDRESS = 'https://acervo.example/publico'
# Which entity each route of PNCP brings, as the tables read it.
ROUTES = dict(re.findall(r"\('(\w+)', '(\w+)', '(?:list|own|linked|part)'\)", tables.sql('answers.sql')))


def write_day(root, day, answers):
    path = (root / 'responses' / day.replace('-', '/')).with_suffix('.parquet')
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as db:
        db.execute('CREATE TABLE responses (route VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, status INTEGER, body BLOB)')
        db.executemany('INSERT INTO responses VALUES (?, ?, ?, ?, ?)', [
            (route, url, f'{day} 23:{minute:02}:00-03:00', status, body if body is None else body.encode())
            for minute, (route, url, status, body) in enumerate(answers)])
        db.execute('COPY responses TO ?', [str(path)])
    return path


def publish(root, day, *answers, **options):
    build(root / 'published', [write_day(root, day, answers)], **options)
    return root / 'published'


def indexed(folder, control):
    """What the collector reads about a record."""
    with duckdb.connect() as db:
        db.execute("SET TimeZone = 'America/Sao_Paulo'")
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        return db.execute('SELECT digest, history_at::VARCHAR, gone_by FROM lake.records WHERE control = ?', [control]).fetchone()


def recorded(name):
    saved = json.loads((LIVE / name).read_bytes())
    return 'updates', saved['_url'], saved['_status'], saved['body']


def listed(**changed):
    body = json.loads(SAVED['updates']['body'])
    return 'updates', SAVED['updates']['_url'], 200, json.dumps(body | dict(data=[body['data'][0] | changed]))


def items(page, *numbers, status=200):
    return 'items', ITEMS_URL.format(page), status, json.dumps([i for i in ITEMS if i['numeroItem'] in numbers]) if status == 200 else None


def reader(folder, at='2026-12-23T09:00', states='BR', **options):
    return Reader(str(folder), states, lambda: datetime.fromisoformat(at).replace(tzinfo=ZoneInfo('America/Sao_Paulo')), **options)


def found(folder, *when, **arguments):
    return [(hit['numeroControlePNCP'], [item['numeroItem'] for item in hit['primeiros_itens']])
            for hit in reader(folder, *when).ask('search', arguments)['resultados']]


@pytest.fixture(scope='module')
def sergipe(tmp_path_factory):
    """Five complete tenders on December 19, then two list pages on December 22."""
    root = tmp_path_factory.mktemp('sergipe')
    [first] = prepare(SERGIPE, root)
    second = write_day(root, '2026-12-22', [recorded('pe-open-update.json'), recorded('mixed-update.json')])
    build(root / 'published', [first])
    held = first.rename(first.with_suffix('.held'))
    build(root / 'published', [second])
    held.rename(first)
    return root, [first, second]


@pytest.fixture(scope='module')
def food_day(tmp_path_factory):
    root = tmp_path_factory.mktemp('food')
    publish(root, '2026-12-22', listed(), items(1, 13, 23, 51), items(2, 57))
    return root


@pytest.fixture
def food(food_day, tmp_path):
    """The school food tender, its four items in two pages, on the day before proposals open. Each test changes its own copy."""
    return shutil.copytree(food_day, tmp_path, dirs_exist_ok=True)


class Site:
    """A published DuckLake folder served over local HTTP with byte-range (206) support and byte accounting."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.asked = []
        self.bytes_served = 0
        self.ranges_served = 0
        self.cut = None
        site = self

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(site.folder), **kwargs)

            def do_HEAD(self):
                p = Path(self.translate_path(self.path))
                if not p.is_file():
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(p.stat().st_size))
                self.send_header('Accept-Ranges', 'bytes')
                self.end_headers()

            def do_GET(self):
                rel = self.path.lstrip('/')
                site.asked.append(rel)
                p = Path(self.translate_path(self.path))
                if not p.is_file():
                    self.send_error(404)
                    return
                size = p.stat().st_size
                rng = self.headers.get('Range')
                if rng and rng.startswith('bytes='):
                    a, b = rng[6:].split('-', 1)
                    start = int(a) if a else 0
                    end = min(int(b) if b else size - 1, size - 1)
                    length = end - start + 1
                    with p.open('rb') as f:
                        f.seek(start)
                        data = f.read(length)
                    self.send_response(206)
                    self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
                    self.send_header('Content-Length', str(len(data)))
                    self.send_header('Accept-Ranges', 'bytes')
                    self.end_headers()
                    self.wfile.write(data)
                    site.bytes_served += len(data)
                    site.ranges_served += 1
                else:
                    data = p.read_bytes()
                    if site.cut and rel.startswith('data/'):
                        data = data[:len(data) // site.cut]
                    self.send_response(200)
                    self.send_header('Content-Length', str(len(data)))
                    self.send_header('Accept-Ranges', 'bytes')
                    self.end_headers()
                    self.wfile.write(data)
                    site.bytes_served += len(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def session(self, *when, **options):
        self.asked.clear()
        self.bytes_served = 0
        self.ranges_served = 0
        return reader(self.url, *when, states='TO', allow_http=True, **options)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def site(food):
    srv = Site(food / 'published')
    try:
        yield srv
    finally:
        srv.close()


def test_tables_grown_by_day_without_earlier_answers_equal_a_rebuild(sergipe):
    root, days = sergipe
    build(root / 'rebuilt', days)
    grown, rebuilt = root / 'published', root / 'rebuilt'
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, grown, alias='grown', read_only=True)
        attach_lake(db, rebuilt, alias='rebuilt', read_only=True)
        one, two = catalog_info(db, 'grown'), catalog_info(db, 'rebuilt')
        assert one.pop('build') != two.pop('build') and one == two
        for table in (*DAY_KINDS, 'records', 'changes'):
            a = db.execute(f'SELECT columns(*)::VARCHAR FROM grown.{table} ORDER BY ALL').fetchall()
            b = db.execute(f'SELECT columns(*)::VARCHAR FROM rebuilt.{table} ORDER BY ALL').fetchall()
            assert a == b, table


def test_full_pages_do_not_multiply_the_answer(tmp_path, monkeypatch):
    """PNCP gives up to 500 items in a page. A day needs memory and disk for its answers, never for a whole page beside
    each of its records."""
    monkeypatch.setattr(tables, 'LIMITS', tables.LIMITS | dict(memory_limit='512MB', max_temp_directory_size='512MB'))
    pages = [('items', f'{PURCHASE}/itens?pagina={page + 1}&tamanhoPagina=500', 200, json.dumps(
        [ITEMS[n % len(ITEMS)] | dict(numeroItem=page * 500 + n + 1) for n in range(500)])) for page in range(40)]
    folder = publish(tmp_path, '2026-12-22', listed(), *pages)
    assert reader(folder).ask('query', dict(sql='SELECT count(*) AS n FROM item'))['linhas'] == [dict(n=20000)]


def test_a_question_does_not_hold_every_item_in_memory(food, monkeypatch):
    """A question about the whole country fits in the memory of the program: neither a common word nor a small first
    state makes it hold the content of all the items."""
    folder = food / 'published'
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=False)
        db.execute('CREATE TEMP TABLE p_one AS SELECT * FROM lake.purchase LIMIT 1')
        db.execute('CREATE TEMP TABLE r_one AS SELECT * FROM lake.records WHERE purchase IS NULL LIMIT 1')
        db.execute('CREATE TEMP TABLE i_src AS SELECT *, row_number() OVER () AS place FROM lake.item')
        db.execute('DELETE FROM lake.purchase; DELETE FROM lake.records; DELETE FROM lake.item;')
        db.execute("""INSERT INTO lake.purchase
            SELECT p.* REPLACE (printf('00918900000112-1-%06d/2027', n) AS purchase, printf('00918900000112-1-%06d/2027', n) AS entity)
            FROM p_one p, range(1, 5001) r(n)""")
        db.execute("""INSERT INTO lake.records
            SELECT r.* REPLACE (printf('00918900000112-1-%06d/2027', n) AS control)
            FROM r_one r, range(1, 5001) g(n)""")
        db.execute("""INSERT INTO lake.item
            SELECT i.* EXCLUDE (place) REPLACE (n::VARCHAR AS entity, n AS "numeroItem",
                json_merge_patch(data, json_object('numeroItem', n))::VARCHAR AS data)
            FROM i_src i JOIN range(1, 80001) r(n) ON n % 4 + 1 = i.place""")
        db.execute('DETACH lake')
    monkeypatch.setattr(service, 'SETTINGS', service.SETTINGS | dict(memory_limit='200MB', threads=1))
    small = reader(folder)
    [hit] = small.ask('search', dict(words='tipo'))['resultados']
    assert (hit['itens_com_as_palavras'], [item['numeroItem'] for item in hit['primeiros_itens']]) == (80000, [1, 2, 3, 4, 5])
    sql = "SELECT count(i.data->>'descricao') AS n FROM purchase p JOIN item i USING (purchase)"
    assert small.ask('query', dict(sql=sql))['linhas'] == [dict(n=80000)]


def test_current_rows_count_each_record_once(sergipe):
    """specs/mcp.md: one row for each record. The counts are those the retired SQLite model gave for these captures."""
    root, _ = sergipe
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, root / 'published', alias='lake', read_only=True)
        counts = {kind: db.execute(f"SELECT count(*) FROM lake.{kind} WHERE timezone('America/Sao_Paulo', seen_at)::DATE = DATE '2026-12-19'").fetchone()[0]
                  for kind in KINDS}
        counts.pop('commitment', None)
    assert counts == dict(purchase=5, item=9, result=8, document=107, event=158, contract=4, price_record=2, amendment=7)


def test_stdio_answers_carry_control_address_and_last_check(sergipe):
    root, _ = sergipe
    calls = [('search', dict(words='utensílios cozinha', uf='PE', valor_maximo=254000)), ('get_tender', dict(control=BOQUIM)),
             ('list_changes', dict(since='2026-12-22')), ('query', dict(sql="SELECT purchase FROM purchase WHERE (data->>'modalidadeId') = '6'")),
             ('search', dict(palavras='cozinha'))]
    messages = [dict(jsonrpc='2.0', id='start', method='initialize', params=dict(protocolVersion='2025-06-18')),
                dict(jsonrpc='2.0', method='notifications/initialized'), dict(jsonrpc='2.0', id='tools', method='tools/list')]
    messages += [dict(jsonrpc='2.0', id=n, method='tools/call', params=dict(name=name, arguments=arguments))
                 for n, (name, arguments) in enumerate(calls)]
    output = io.StringIO()
    serve(reader(root / 'published', states='PE, ce'), io.StringIO('\n'.join(map(json.dumps, messages))), output)
    answers = {answer['id']: answer['result'] for answer in map(json.loads, output.getvalue().splitlines())}
    assert answers['start']['protocolVersion'] == '2025-06-18'
    assert [tool['name'] for tool in answers['tools']['tools']] == ['search', 'get_tender', 'list_changes', 'query', 'fields']
    search, tender, changes, query = (answers[n]['structuredContent'] for n in range(4))
    [hit] = search['resultados']
    assert (hit['numeroControlePNCP'], hit['enderecoPNCP']) == (IPOJUCA, 'https://pncp.gov.br/app/editais/11294386000108/2026/206')
    assert (hit['valorTotalEstimado'], hit['ultima_verificacao']) == (253644.9, '2026-12-22 23:00:00-03')
    assert tender['enderecoPNCP'] == 'https://pncp.gov.br/app/editais/11270608000152/2026/7'
    assert 'fornecimento de medicamentos' in tender['objetoCompra'] and tender['ultima_verificacao'].startswith('2026-12-19')
    assert [change['numeroControlePNCP'] for change in changes['resultados']] == [FORTALEZA, IPOJUCA]
    assert query['linhas'] == [dict(purchase=IPOJUCA)] and query['enderecos'] == {IPOJUCA: hit['enderecoPNCP']}
    assert answers[4]['isError'] and 'words' in answers[4]['content'][0]['text']


def test_closed_tender_is_answered_from_its_index_part_and_days(sergipe, tmp_path):
    """An older tender is answered from the DuckLake database whatever states were chosen."""
    root, _ = sergipe
    tender = reader(root / 'published', states='SP').ask('get_tender', dict(control=BOQUIM))
    assert tender['encontrada'] and not tender['aberta'] and tender['linhas_por_tabela']['contract'] == 2


def test_a_period_reaches_closed_tenders_and_says_who_won(sergipe):
    """C4 of specs/product.md: who won, at what price and unit, by item, agency and place. The tender and its results
    are recorded ones: its proposals ended on October 2."""
    one = reader(sergipe[0] / 'published', states='SE,PE')
    period = dict(since='2026-10-01', until='2026-10-02', uf='SE')
    assert one.ask('search', dict(words='genéricos', uf='SE'))['resultados'] == []
    answer = one.ask('search', dict(period, words='genéricos'))
    [hit] = answer['resultados']
    assert (hit['numeroControlePNCP'], hit['aberta']) == (BOQUIM, False)
    [winner] = hit['primeiros_itens'][0]['vencedores']
    assert (winner['nomeRazaoSocialFornecedor'], winner['valorUnitario'], winner['unidadeMedida'], winner['tipo']) == (
        'FARMACIA DO SERTAO LTDA', 49.0, 'P%', 'vencedor')
    covered = answer['cobertura']
    assert (covered['estados'], covered['periodo_do_fim_das_propostas'], covered['dias_lidos']) == (
        ['SE'], dict(de='2026-10-01', ate='2026-10-02'), dict(total=1, primeiro='2026-12-19', ultimo='2026-12-19'))
    assert covered['fora'] and covered['sem_resultado_publicado'] == 0 and covered['baixado_bytes'] == 0
    sql = """SELECT i.numeroItem, r.nomeRazaoSocialFornecedor AS vencedor FROM item i JOIN result r USING (purchase, numeroItem)
        WHERE r.nomeRazaoSocialFornecedor LIKE '%CARVALHO%' ORDER BY 1"""
    assert one.ask('query', dict(period, sql=sql))['linhas'] == [
        dict(numeroItem=8026031, vencedor='FARMACIA CARVALHO LTDA'), dict(numeroItem=8026034, vencedor='FARMACIA CARVALHO LTDA')]
    assert one.ask('query', dict(sql=sql))['linhas'] == []
    assert one.ask('search', dict(period, words='genéricos', until='2026-10-01'))['resultados'] == []


def test_a_period_too_long_is_refused_before_anything_is_downloaded(food, site, monkeypatch):
    """The task: state the limits and refuse a period past them with a clear message."""
    publish(food, '2026-12-23', items(1, 23, 51))
    monkeypatch.setattr(service, 'PERIOD_DAYS', 10)
    one = site.session('2027-02-01T09:00')
    with pytest.raises(ValueError, match='até 10 dias'):
        one.ask('search', dict(words='patinho', since='2026-12-01', until='2027-01-31'))
    assert not [path for path in site.asked if path.startswith('data/')]
    with pytest.raises(ValueError, match='informe since'):
        one.ask('search', dict(words='patinho', until='2027-01-31'))


def test_a_period_says_how_much_it_downloaded(food, site):
    """The task: each answer says how much it downloaded over HTTP via byte-range requests."""
    question = dict(words='patinho', since='2027-01-01', until='2027-01-31')
    for at, open_then in (('2026-12-23T09:00', True), ('2027-02-01T09:00', False)):
        answer = site.session(at).ask('search', question)
        assert [hit['aberta'] for hit in answer['resultados']] == [open_then]
        assert answer['cobertura']['baixado_bytes'] == site.bytes_served > 0
        assert site.ranges_served > 0


def test_a_period_leaves_out_what_pncp_deleted_and_keeps_no_gap_of_a_history_since_read(food):
    """specs/mcp.md: only PNCP takes a tender out, and a failure is a gap only until the same address answers."""
    events = SAVED['deleted_history']['body']
    page = PURCHASE + '/historico'
    publish(food, '2026-12-23', ('procurement_history', page, 503, None))
    alive = json.dumps([event for event in json.loads(events) if event['tipoLogManutencao'] != 2])
    folder = publish(food, '2026-12-24', ('procurement_history', page, 200, alive))
    question = dict(sql='SELECT count(*) AS n FROM gap WHERE data IS NOT NULL', since='2027-01-01', until='2027-01-31')
    answer = reader(folder, '2027-02-01T09:00').ask('query', question)
    assert answer['linhas'] == [dict(n=0)] and answer['cobertura']['licitacoes'] == 1
    publish(food, '2026-12-25', ('procurement_history', page, 200, events))
    assert reader(folder, '2027-02-01T09:00').ask('query', question)['cobertura']['licitacoes'] == 0


@pytest.mark.parametrize('control', ['00918900000112-1-000099/2027', '00918900000112-1-000001/2019', '00918900000112-1-000001/2029'])
def test_number_not_in_the_archive_is_answered_without_claiming_it_does_not_exist(food, control):
    answer = reader(food / 'published').ask('get_tender', dict(control=control))
    assert not answer['encontrada'] and 'não prova' in answer['aviso'] and answer['cobertura']['ultimo_dia'] == '2026-12-22'


def test_words_and_benefit_meet_in_one_item(food):
    """The benefit is asked of the item that has the words."""
    folder = food / 'published'
    assert found(folder, words='patinho', beneficio=1) == []
    assert found(folder, words='patinho', beneficio=5) == [(FOOD, [13])]
    assert found(folder, words='sal patinho') == []
    assert found(folder, words='gêneros SAL', beneficio=1) == [(FOOD, [57])]
    assert found(folder, words='gêneros alimentícios', beneficio=1) == [(FOOD, [])]
    assert found(folder, words='gêneros alimentícios', beneficio=2) == []


def test_total_over_many_tenders_is_not_given_one_address(food):
    """A number that comes from many tenders belongs to none of them."""
    answer = reader(food / 'published').ask('query', dict(sql='SELECT count(*) AS n FROM item'))
    assert answer['linhas'] == [dict(n=4)] and answer['enderecos'] == {} and answer['cobertura']['licitacoes'] == 1


def test_query_returns_every_column_whatever_its_name(food):
    """The names that the program gives inside the question never meet those of who asks."""
    one = reader(food / 'published')
    for name in (*ascii_lowercase, 'T', 'unnamed_subquery', 'COLUMNS', 'a.b', '*'):
        answer = one.ask('query', dict(sql=f'SELECT purchase, count(*) AS "{name}" FROM item GROUP BY purchase'))
        assert answer['linhas'] == [{'purchase': FOOD, name: 4}] and list(answer['enderecos']) == [FOOD]


def test_changes_keep_the_limit_and_pages_cover_each_once(food):
    """A page has at most the tenders asked for. A revocation comes before new tenders."""
    folder = publish(food, '2026-12-23', recorded('pe-open-update.json'), recorded('mixed-update.json'),
                     listed(situacaoCompraId=2, situacaoCompraNome='Revogada'))
    pages, offset = [], 0
    while offset is not None:
        answer = reader(folder).ask('list_changes', dict(since='2026-12-23', limit=1, offset=offset))
        pages.append(answer['resultados'])
        offset = answer['proximo_offset']
    assert [[change['numeroControlePNCP'] for change in page] for page in pages] == [[FOOD], [FORTALEZA], [IPOJUCA]]
    [revoked] = pages[0][0]['primeiras_mudancas']
    assert revoked['mudou'] == dict(situacaoCompraId=dict(antes=1, depois=2), situacaoCompraNome=dict(antes='Divulgada no PNCP', depois='Revogada'))


def test_national_list_changes_stays_within_memory_limit(food, monkeypatch):
    """PNR-147: list_changes without uf must not exhaust DuckDB memory when ranking lake.changes across all states."""
    folder = food / 'published'
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=False)
        db.execute('DELETE FROM lake.changes')
        db.execute("""INSERT INTO lake.changes
            SELECT DATE '2026-12-22' AS day,
                   (['AC','AL','AM','AP','BA','CE','DF','ES','GO','MA','MG','MS','MT',
                     'PA','PB','PE','PI','PR','RJ','RN','RO','RR','RS','SC','SE','SP','TO'])[1 + ((n // 10) % 27)] AS uf,
                   CASE WHEN n % 10 = 0 THEN 'purchase' ELSE 'item' END AS kind,
                   printf('00918900000112-1-%06d/2027', n // 10) AS purchase,
                   (n % 10)::VARCHAR AS entity,
                   'https://pncp.gov.br/test' AS url,
                   TIMESTAMPTZ '2026-12-22 12:00:00-03' AS seen_at,
                   '{"situacaoCompraId":1,"dataEncerramentoProposta":"2027-01-20T09:00:00","id":' || n::VARCHAR
                       || ',"descricao":"' || repeat(md5(n::VARCHAR), 40) || '"}' AS data,
                   NULL::VARCHAR AS previous
            FROM range(0, 270000) t(n)
            ORDER BY 2, 4, 7, 3, 5""")
        db.execute('DETACH lake')
    monkeypatch.setattr(service, 'SETTINGS', service.SETTINGS | dict(memory_limit='400MB', threads=8))
    answer = reader(folder).ask('list_changes', dict(since='2026-12-22', limit=5))
    assert answer['total'] == 27000
    assert len(answer['resultados']) == 5
    assert answer['resultados'][0]['mudancas_por_tabela']['item'] == 9


def test_days_without_a_collection_do_not_count_towards_the_limit(sergipe, monkeypatch):
    """The limit is on state-days of collected days, and a day without a collection does not count."""
    monkeypatch.setattr(service, 'CHANGES_STATE_DAYS', 2 * 27)
    answer = reader(sergipe[0] / 'published').ask('list_changes', dict(since='2026-12-19'))
    assert {change['dia'] for change in answer['resultados']} == {'2026-12-19', '2026-12-22'}


def test_open_is_judged_at_the_question_and_a_late_edition_says_so(food):
    """Open means published and with a deadline still ahead at the moment of the question, even before proposals begin."""
    folder = food / 'published'
    [hit] = reader(folder, '2026-12-23T07:00').ask('search', dict(words='alimentícios'))['resultados']
    assert hit['dataAberturaProposta'] == '2026-12-23T08:30:00'
    assert found(folder, '2027-01-21T08:29', words='alimentícios') and not found(folder, '2027-01-21T08:30', words='alimentícios')
    assert reader(folder, '2027-01-21T08:30').ask('search', dict(words='alimentícios'))['cobertura']['dias_de_atraso'] == 29


def test_running_program_sees_a_new_edition(food):
    """Each question reads the edition published now. A tender that reopens brings its items back."""
    folder = food / 'published'
    running = reader(folder)
    totals = [running.ask('search', dict(words='patinho'))['total']]
    for day, status in (('2026-12-23', 3), ('2026-12-24', 1)):
        publish(food, day, listed(situacaoCompraId=status))
        totals.append(running.ask('search', dict(words='patinho'))['total'])
    assert totals == [1, 0, 1]


def test_a_new_session_reads_only_from_the_ducklake_address(food, site):
    """Readers attach the DuckLake catalog over HTTP with no account or key and see updates on the next question."""
    assert site.session().ask('search', dict(words='patinho'))['total'] == 1
    assert any(CATALOG in path for path in site.asked)
    publish(food, '2026-12-23', items(1, 23, 51))
    later = site.session()
    assert later.ask('get_tender', dict(control=FOOD))['linhas_por_tabela']['mudanca'] == 2


def test_a_rebuilt_archive_is_read_fresh(food, site):
    """A rebuild publishes new content under the same address and a reader sees it immediately."""
    assert site.session().ask('search', dict(words='patinho'))['total'] == 1
    shutil.rmtree(site.folder)
    publish(food, '2026-12-22', listed(), items(1, 23, 51))
    assert site.session().ask('search', dict(words='patinho'))['total'] == 0


def test_ducklake_keeps_versions_compacts_files_and_retains_snapshots(food):
    """Merge each day by key, keep snapshot versions, rewrite files at >= 10% deletes (skipping < 10%), and expire old snapshots."""
    folder = food / 'published'
    # Put 140 untouched items on FOOD, 11 on OTHER, and 11 on THIRD in the same month (162 total):
    # updating OTHER alone (11/162 = 6.8% < 10%) leaves a small delete file instead of rewriting the base file;
    # updating THIRD on the next day brings deletes on the base file to 22/162 (13.6% >= 10%), triggering rewrite and merge.
    other = '00918900000112-1-000099/2027'
    third = '00918900000112-1-000098/2027'
    other_items_url = ITEMS_URL.replace('/2027/1/', '/2027/99/')
    third_items_url = ITEMS_URL.replace('/2027/1/', '/2027/98/')
    many = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(140)]
    other_items = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(11)]
    third_items = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(11)]
    day0 = write_day(food, '2026-12-23', [
        listed(numeroControlePNCP=other, anoCompra=2027, sequencialCompra=99),
        listed(numeroControlePNCP=third, anoCompra=2027, sequencialCompra=98),
        ('items', ITEMS_URL.format(1), 200, json.dumps(many)),
        ('items', ITEMS_URL.format(2), 204, None),
        ('items', other_items_url.format(1), 200, json.dumps(other_items)),
        ('items', third_items_url.format(1), 200, json.dumps(third_items)),
    ])
    build(folder, [day0])
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=False)
        db.execute("CALL ducklake_flush_inlined_data('lake')")
        v1 = db.execute('SELECT max(snapshot_id) FROM lake.snapshots()').fetchone()[0]
        before_count = db.execute('SELECT count(*) FROM lake.item').fetchone()[0]
        db.execute('DETACH lake')
    assert before_count == 162
    # Day 1: update only OTHER (11/162 = 6.8% < 10%) -> small delete file stays, avoiding full-file rewrite.
    publish(food, '2026-12-24', ('items', other_items_url.format(1), 200, json.dumps([row | dict(valorTotal=2.0) for row in other_items])))
    active_d1 = [f for f in referenced_files(folder / CATALOG, active_only=True) if '/item/' in f]
    assert [f for f in active_d1 if '-delete.parquet' in f], active_d1
    # Day 2: update THIRD (cumulative 22/162 = 13.6% >= 10% on base file) -> per-table rewrite clears delete files and merges adjacent files.
    publish(food, '2026-12-25', ('items', third_items_url.format(1), 200, json.dumps([row | dict(valorTotal=3.0) for row in third_items])))
    active_d2 = [f for f in referenced_files(folder / CATALOG, active_only=True) if '/item/' in f]
    assert not [f for f in active_d2 if '-delete.parquet' in f], active_d2
    for offset in range(3, 8):
        day = f'2026-12-{23 + offset:02d}'
        publish(
            food,
            day,
            ('items', other_items_url.format(1), 200, json.dumps([row | dict(valorTotal=offset + 1.0) for row in other_items])),
            ('items', third_items_url.format(1), 200, json.dumps([row | dict(valorTotal=offset + 1.0) for row in third_items])),
        )
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        snaps = db.execute('SELECT snapshot_id FROM lake.snapshots() ORDER BY 1').fetchall()
        assert len(snaps) >= 3 and snaps[0][0] <= v1
        assert db.execute(f'SELECT count(*) FROM lake.item AT (VERSION => {v1})').fetchone()[0] == 162
        assert db.execute('SELECT count(*) FROM lake.item').fetchone()[0] == 162
        active_files = referenced_files(folder / CATALOG, active_only=True)
        item_files = [f for f in active_files if '/item/' in f]
        assert len(item_files) <= 2, item_files
        assert not [f for f in item_files if '-delete.parquet' in f], item_files
    # Passing retention_days=0 expires older snapshots and removes unreferenced files.
    publish(food, '2026-12-31', ('items', other_items_url.format(1), 200, json.dumps([row | dict(valorTotal=99.0) for row in other_items])), retention_days=0)
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        after_snaps = db.execute('SELECT snapshot_id FROM lake.snapshots() ORDER BY 1').fetchall()
        assert after_snaps[0][0] > v1


def test_compaction_rewrites_inlined_deletions_above_threshold(food):
    """Repeated updates of <= 10 rows create catalog-inlined deletions that must still trigger rewrite and merge at >= 10%."""
    folder = food / 'published'
    # 30 items total in one month (20 untouched on FOOD, 5 on SMALL_A, 5 on SMALL_B):
    # each update touches 5 rows (<= 10, so DuckLake stores deletions inlined in the catalog with no delete file),
    # yet 5/30 = 16.7% >= 10%, so compaction must rewrite and merge down to 1 active item Parquet file.
    small_a = '00918900000112-1-000097/2027'
    small_b = '00918900000112-1-000096/2027'
    url_a = ITEMS_URL.replace('/2027/1/', '/2027/97/')
    url_b = ITEMS_URL.replace('/2027/1/', '/2027/96/')
    base = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(20)]
    items_a = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(5)]
    items_b = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(5)]
    day0 = write_day(food, '2026-12-23', [
        listed(numeroControlePNCP=small_a, anoCompra=2027, sequencialCompra=97),
        listed(numeroControlePNCP=small_b, anoCompra=2027, sequencialCompra=96),
        ('items', ITEMS_URL.format(1), 200, json.dumps(base)),
        ('items', ITEMS_URL.format(2), 204, None),
        ('items', url_a.format(1), 200, json.dumps(items_a)),
        ('items', url_b.format(1), 200, json.dumps(items_b)),
    ])
    build(folder, [day0])
    # Update 5 rows on each of 4 consecutive days (each <= 10 -> inlined deletions, 16.7% >= 10%).
    for offset in range(1, 5):
        day = f'2026-12-{23 + offset:02d}'
        target_url, target_items = (url_a, items_a) if offset % 2 else (url_b, items_b)
        publish(food, day, ('items', target_url.format(1), 200, json.dumps([r | dict(valorTotal=offset + 10.0) for r in target_items])))
    item_files = [f for f in referenced_files(folder / CATALOG, active_only=True) if '/item/' in f]
    assert len(item_files) == 1, item_files


def test_relisted_unchanged_tender_in_later_month_stays_readable(food):
    """An unchanged tender relisted in a later month stays readable, and events from an earlier month with no other row stay visible."""
    events = [e for e in json.loads(SAVED['deleted_history']['body']) if e['tipoLogManutencao'] != 2]
    publish(food, '2027-02-15', ('procurement_history', PURCHASE + '/historico', 200, json.dumps(events)))
    folder = food / 'published'
    before = reader(folder, '2027-02-16T09:00').ask('get_tender', dict(control=FOOD))
    assert before['linhas_por_tabela']['event'] == len(events)
    publish(food, '2027-03-15', listed(), ('procurement_history', PURCHASE + '/historico', 200, json.dumps(events)))
    tender = reader(folder, '2027-03-16T09:00').ask('get_tender', dict(control=FOOD))
    assert tender['encontrada'] and tender['objetoCompra'] and tender['linhas_por_tabela']['purchase'] == 1
    assert tender['linhas_por_tabela']['event'] == len(events)
    found_hits = reader(folder, '2027-03-16T09:00').ask('search', dict(words='patinho', since='2027-01-01', until='2027-01-31'))['resultados']
    assert [h['numeroControlePNCP'] for h in found_hits] == [FOOD]
    rows = reader(folder, '2027-03-16T09:00').ask('query', dict(sql='SELECT purchase FROM purchase', since='2027-01-01', until='2027-01-31'))['linhas']
    assert rows == [dict(purchase=FOOD)]


def test_tables_published_over_http_stages_selectively_and_validates_files(food, site, tmp_path):
    """Consecutive --published days over HTTP with events, > 15 changed rows, and an untouched middle month succeed; cut downloads fail."""
    # Day 1 (2026-12-23) with events and 20 items (forces Parquet files in event, item, and changes).
    many = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(20)]
    events = json.loads(SAVED['deleted_history']['body'])
    alive_events = [e for e in events if e['tipoLogManutencao'] != 2]
    day1 = write_day(tmp_path, '2026-12-23', [
        ('items', ITEMS_URL.format(1), 200, json.dumps(many)),
        ('items', ITEMS_URL.format(2), 204, None),
        ('procurement_history', PURCHASE + '/historico', 200, json.dumps(alive_events)),
    ])
    # Add an untouched month before (2026-10) and an untouched middle deadline month (2027-02) with real Parquet files.
    other_mid = '00918900000112-1-000088/2027'
    mid_items_url = ITEMS_URL.replace('/2027/1/', '/2027/88/')
    day_mid = write_day(tmp_path, '2027-01-15', [
        listed(numeroControlePNCP=other_mid, anoCompra=2027, sequencialCompra=88, dataEncerramentoProposta='2027-02-15T08:30:00'),
        ('items', mid_items_url.format(1), 200, json.dumps(many)),
    ])
    build(food / 'published', [day1, day_mid])
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, food / 'published', alias='lake', read_only=False)
        db.execute("""INSERT INTO lake.purchase
            SELECT * REPLACE ('00918900000112-1-000077/2026' AS purchase, '00918900000112-1-000077/2026' AS entity,
                              TIMESTAMPTZ '2026-10-15 12:00:00+00' AS seen_at, DATE '2026-10-15' AS part_date)
            FROM lake.purchase LIMIT 1""")
        db.execute("CALL ducklake_flush_inlined_data('lake')")
        db.execute('DETACH lake')

    # Day 2 (2027-02-10) over HTTP --published moves FOOD's deadline to 2027-03 (spanning untouched 2027-02, skipping 2026-10).
    updated = [row | dict(valorTotal=row['valorTotal'] + 10) for row in many]
    extra_event = [alive_events[0] | dict(logManutencaoDataInclusao='2027-02-10T10:00:00', tipoLogManutencaoNome='Alteração')]
    day2 = write_day(tmp_path, '2027-02-10', [
        listed(dataEncerramentoProposta='2027-03-15T08:30:00'),
        ('items', ITEMS_URL.format(1), 200, json.dumps(updated)),
        ('procurement_history', PURCHASE + '/historico', 200, json.dumps(alive_events + extra_event)),
    ])

    # Cut download through build(..., published=...) must fail and not leave a partial archive.
    site.cut = 2
    with pytest.raises(OSError, match='inteiro'):
        build(tmp_path / 'cut_out', [day2], published=site.url, allow_http=True)
    site.cut = None

    site.asked.clear()
    out = tmp_path / 'out'
    build(out, [day2], published=site.url, allow_http=True)
    assert any('year=2027/month=2' in p for p in site.asked), site.asked
    assert not any('year=2026/month=10' in p for p in site.asked), site.asked
    assert reader(out).ask('query', dict(sql=f"SELECT count(*) AS n FROM item WHERE purchase = '{FOOD}'"))['linhas'] == [dict(n=20)]
    assert reader(out).ask('get_tender', dict(control=FOOD))['linhas_por_tabela']['event'] >= len(alive_events)


@pytest.mark.parametrize('bad_path', ['../../evil.parquet', '/etc/passwd', 'data/../../evil.parquet'])
def test_names_in_the_catalog_stay_inside_the_folder(food, tmp_path, bad_path):
    """Catalog file paths must never escape the destination directory."""
    src = tmp_path / 'bad_lake'
    shutil.copytree(food / 'published', src)
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, src, alias='lake', read_only=False)
        db.execute("CALL ducklake_flush_inlined_data('lake')")
        db.execute('DETACH lake')
    with duckdb.connect(str(src / CATALOG)) as meta:
        meta.execute('UPDATE ducklake_data_file SET path = ?', [bad_path])
    day = write_day(tmp_path, '2026-12-23', [listed()])
    with pytest.raises(ValueError, match='nome de arquivo inválido'):
        build(tmp_path / 'staged', [day], published=src)


def test_question_retries_when_edition_is_replaced_mid_read(food, monkeypatch):
    """Reader.ask() retries once on transient IOException (e.g. edition replaced mid-read)."""
    one = reader(food / 'published')
    orig_connect = one._connect
    calls = []

    def flaky_connect():
        calls.append(1)
        if len(calls) == 1:
            raise duckdb.IOException('simulated replaced file')
        return orig_connect()

    monkeypatch.setattr(one, '_connect', flaky_connect)
    assert one.ask('search', dict(words='patinho'))['total'] == 1
    assert len(calls) == 2


def test_portable_copy_at_another_address_answers_the_same_question(sergipe, tmp_path):
    """Goal item 5: keep the host in one setting and prove a copy at another address answers the same question."""
    src = sergipe[0] / 'published'
    copy = tmp_path / 'mirror'
    shutil.copytree(src, copy)
    first, second = Site(src), Site(copy)
    try:
        r1 = reader(first.url, states='BR', allow_http=True)
        r2 = reader(second.url, states='BR', allow_http=True)
        for tool, args in (
            ('search', dict(words='utensílios cozinha', uf='PE')),
            ('query', dict(sql='SELECT purchase, count(*) AS n FROM item GROUP BY purchase ORDER BY purchase')),
            ('get_tender', dict(control=BOQUIM)),
            ('list_changes', dict(since='2026-12-22')),
        ):
            a1, a2 = r1.ask(tool, args), r2.ask(tool, args)
            a1.get('cobertura', {}).pop('baixado_bytes', None)
            a2.get('cobertura', {}).pop('baixado_bytes', None)
            assert a1 == a2, tool
    finally:
        first.close()
        second.close()


def test_removed_items_leave_the_open_set_and_stay_in_the_history(food):
    """What PNCP removed leaves the open tenders and stays as removed. A shorter first page also ends the second one."""
    folder = publish(food, '2026-12-23', items(1, 23, 51))
    assert reader(folder).ask('query', dict(sql='SELECT entity FROM item ORDER BY entity'))['linhas'] == [dict(entity='23'), dict(entity='51')]
    removed = [change['campo'] for change in reader(folder).ask('get_tender', dict(control=FOOD, tabela='mudanca'))['dados']]
    assert [(change['registro'], change['retirado']['numeroItem']) for change in removed] == [('13', 13), ('57', 57)]


def test_a_row_added_after_the_first_day_is_a_change(food):
    """A row that was not in the tender the day before is a change, not only a row that left or was edited."""
    added = dict(next(item for item in ITEMS if item['numeroItem'] == 51), numeroItem=99, descricao='item novo')
    kept = next(item for item in ITEMS if item['numeroItem'] == 57)
    document = dict(sequencialDocumento=1, titulo='Edital', url=PURCHASE + '/arquivos/1')
    folder = publish(
        food, '2026-12-23',
        ('items', ITEMS_URL.format(2), 200, json.dumps([kept, added])),
        ('procurement_documents', PURCHASE + '/arquivos', 200, json.dumps([document])))
    names = {(change['tabela'], change['registro'])
             for tender in reader(folder).ask('list_changes', dict(since='2026-12-23'))['resultados']
             for change in tender['primeiras_mudancas']}
    assert ('item', '99') in names and ('document', 'orgaos/00918900000112/compras/2027/1/arquivos/1') in names
    found = {(row['campo']['tabela'], row['campo']['registro']): row['campo']
              for row in reader(folder).ask('get_tender', dict(control=FOOD, tabela='mudanca'))['dados']}
    assert found[('item', '99')]['novo']['numeroItem'] == 99
    assert found[('document', 'orgaos/00918900000112/compras/2027/1/arquivos/1')]['novo']['titulo'] == 'Edital'


def test_deleted_tender_is_not_offered_and_says_when_it_left(food):
    """The deletion is another tender's real history, under this one's address."""
    history = 'procurement_history', ITEMS_URL.split('/itens')[0] + '/historico', 200, SAVED['deleted_history']['body']
    folder = publish(food, '2026-12-23', history)
    assert found(folder, words='alimentícios') == []
    tender = reader(folder).ask('get_tender', dict(control=FOOD))
    assert not tender['aberta'] and tender['fora_do_pncp']['desde'] == '2026-09-23 13:22:13-03'


@pytest.mark.parametrize('news', [{}, dict(dataEncerramentoProposta='2027-01-22T08:30:00')])
def test_reading_the_own_address_after_the_list_keeps_what_the_list_said(food, news):
    """The collector reads both on one day and compares the next list with the digest kept here. The second reading does
    not prove that the tender left the lists."""
    address = PURCHASE.replace('/api/pncp/', '/api/consulta/')
    row = json.dumps(json.loads(listed(**news)[3])['data'][0])
    shutil.copytree(food / 'published', food / 'listed_only/published')
    sides = (publish(food / 'listed_only', '2026-12-23', listed(**news)),
             publish(food, '2026-12-23', listed(**news), ('procurement', address, 200, row)))
    expected, both = ((indexed(side, FOOD), reader(side).ask('list_changes', dict(since='2026-12-23'))['total']) for side in sides)
    assert both == expected and both[0][2] is None and both[1] == len(news)


@pytest.mark.parametrize('status', [404, 410, 422])
def test_part_that_pncp_no_longer_serves_leaves_without_a_gap(food, status):
    """The collector takes these answers as final and never asks again, so a gap would stay for good."""
    folder = publish(food, '2026-12-23', ('items', ITEMS_URL.format(1), status, '{}'))
    tender = reader(folder).ask('get_tender', dict(control=FOOD))
    assert tender['lacunas'] == [] and 'item' not in tender['linhas_por_tabela'] and tender['linhas_por_tabela']['mudanca'] == 4


def test_answer_in_another_shape_is_a_gap_and_removes_nothing(food):
    """The collector asks again for what it cannot read. A list page without its body only brought no news."""
    page = SAVED['updates']['_url']
    folder = publish(food, '2026-12-23', ('items', ITEMS_URL.format(1), 200, '{"message": "Serviço em manutenção"}'),
                     ('updates', page + '&estranha', 200, '{"data": null}'), ('updates', page + '&sem_corpo', 200, None))
    answer = reader(folder).ask('get_tender', dict(control=FOOD))
    assert [(gap['tabela'], gap['status']) for gap in answer['lacunas']] == [('item', 200)]
    assert answer['linhas_por_tabela'] == dict(purchase=1, item=4, price=4)
    assert [gap['url'] for gap in answer['cobertura']['listas_sem_resposta']['primeiras']] == [page + '&estranha']


def test_history_counts_only_when_read_to_its_last_page(food):
    """The collector asks a history for what came after the moment kept here. PNCP does not give it in order of time.
    Until the last page is read its events are shown, and then each one is a change once, however often it was read."""
    events = json.loads(SAVED['deleted_history']['body'])
    page = PURCHASE + '/historico?pagina={}&tamanhoPagina=' + str(len(events))
    first = 'procurement_history', page.format(1), 200, json.dumps(events)
    folder = publish(food, '2026-12-23', first, ('procurement_history', page.format(2), 503, None))
    assert indexed(folder, FOOD)[1:] == (None, None)
    assert reader(folder).ask('get_tender', dict(control=FOOD))['linhas_por_tabela']['event'] == len(events)
    assert reader(folder).ask('list_changes', dict(since='2026-12-23'))['resultados'] == []
    publish(food, '2026-12-24', first, first, ('procurement_history', page.format(2), 200, '[]'))
    assert indexed(folder, FOOD)[1:] == ('2026-12-24 23:01:00-03', 'history')
    assert reader(folder).ask('get_tender', dict(control=FOOD))['linhas_por_tabela']['event'] == len(events)
    [changed] = reader(folder).ask('list_changes', dict(since='2026-12-23'))['resultados']
    assert changed['mudancas_por_tabela'] == dict(event=len(events), purchase=1)


def test_a_tender_that_only_left_the_lists_is_open_and_says_so(food):
    """Its own address still answers, so it did not leave PNCP, and a field only that address has is no change."""
    own = json.dumps(json.loads(ROW) | dict(existeResultado=False))
    folder = publish(food, '2026-12-23', ('procurement', ADDRESS_OF_FOOD, 200, own))
    tender = reader(folder).ask('get_tender', dict(control=FOOD))
    assert tender['aberta'] and 'fora_do_pncp' not in tender and tender['fora_das_listas']['desde'] == '2026-12-23 23:00:00-03'
    assert found(folder, words='patinho') == [(FOOD, [13])]
    assert reader(folder).ask('list_changes', dict(since='2026-12-23'))['resultados'] == []


def test_a_closed_tender_says_what_changed_from_what_to_what(sergipe, tmp_path):
    """Its day does not hold the earlier values, and building it reads no older day. The day calls nothing new that the
    archive already had, and the tender compares its own days. A deleted contract leaves it."""
    captures = [json.loads(line).get('capture') or {} for line in SERGIPE.read_text().splitlines()]

    def again(end, edit):
        [saved] = [capture for capture in captures if capture.get('url', '').endswith(end)]
        return saved['endpoint'], saved['url'], 200, json.dumps(edit(json.loads(b64decode(saved['body']))))

    def in_list(route, end, **corrected):
        return route, 'https://pncp.gov.br/api/consulta/v1/lista?pagina=1', 200, again(end, lambda row: dict(data=[row | corrected]))[3]

    def deleted(events):
        [own] = [event for event in events if event['categoriaLogManutencao'] == 3]
        return [*events, own | dict(tipoLogManutencao=2, tipoLogManutencaoNome='Exclusão', logManutencaoDataInclusao='2026-12-22T10:00:00')]

    shutil.copytree(sergipe[0] / 'published', tmp_path / 'published')
    folder = publish(
        tmp_path, '2026-12-23', in_list('contract_updates', '/contratos/2025/72', valorGlobal=1.5),
        in_list('price_record_updates', '/compras/2026/7/atas/1', cancelado=True),
        again('/compras/2025/136/itens/1/resultados', lambda rows: [rows[0] | dict(valorTotalHomologado=2.5)]),
        again('/contratos/2025/72/termos', lambda rows: rows[:-1]), again('/contratos/2026/14/historico', deleted))
    listed_changes = [change for tender in reader(folder).ask('list_changes', dict(since='2026-12-23'))['resultados']
                      for change in tender['primeiras_mudancas']]
    assert sorted((change['tabela'], *(word for word in ('novo', 'mudou', 'retirado') if word in change)) for change in listed_changes) == [
        ('amendment', 'retirado'), ('contract', 'mudou'), ('contract', 'retirado'),
        ('event', 'novo'), ('price_record', 'mudou'), ('result', 'mudou')]
    told = {}
    for control in (BOQUIM, '13098736000196-1-000136/2025'):
        tender = reader(folder).ask('get_tender', dict(control=control, tabela='mudanca'))
        told |= {(row['campo']['tabela'], row['campo']['registro']): row['campo'] for row in tender['dados']}
        assert tender['linhas_por_tabela']['contract'] == 1
    assert {key: change['mudou'] for key, change in told.items() if 'mudou' in change} == {
        ('contract', '13098736000196-2-000072/2025'): dict(valorGlobal=dict(antes=2323648.64, depois=1.5)),
        ('price_record', '11270608000152-1-000007/2026-000001'): dict(cancelado=dict(antes=False, depois=True)),
        ('result', '1/1'): dict(valorTotalHomologado=dict(antes=1912356.0, depois=2.5))}
    assert sorted(key for key, change in told.items() if 'retirado' in change) == [
        ('amendment', '13098736000196-2-000072/2025/7'), ('contract', '11270608000152-2-000014/2026')]


@pytest.mark.parametrize('end, edit', [
    ('/contratos/2025/72', lambda row: row | dict(valorGlobal=1.5)),
    ('contratacao/2025/136?pagina=1&tamanhoPagina=50',
     lambda page: page | dict(data=[page['data'][0] | dict(valorGlobal=1.5)])),
])
def test_a_closed_contract_read_at_its_address_is_a_change(sergipe, tmp_path, end, edit):
    """A closed contract's own address and its contract list have no earlier fields, and a missing field is not the same value."""
    captures = [json.loads(line).get('capture') or {} for line in SERGIPE.read_text().splitlines()]

    def again(suffix, change):
        [saved] = [capture for capture in captures if capture.get('url', '').endswith(suffix)]
        return saved['endpoint'], saved['url'], 200, json.dumps(change(json.loads(b64decode(saved['body']))))

    shutil.copytree(sergipe[0] / 'published', tmp_path / 'published')
    folder = publish(tmp_path, '2026-12-23', again(end, edit))
    changes = [change for tender in reader(folder).ask('list_changes', dict(since='2026-12-23'))['resultados']
               for change in tender['primeiras_mudancas']
               if change['tabela'] == 'contract' and change['registro'] == '13098736000196-2-000072/2025']
    assert changes and changes[0]['mudou']['valorGlobal'] == dict(antes=2323648.64, depois=1.5)
    told = reader(folder).ask('get_tender', dict(control='13098736000196-1-000136/2025', tabela='mudanca'))
    contract = next(row['campo'] for row in told['dados'] if row['campo']['registro'] == '13098736000196-2-000072/2025')
    assert contract['mudou']['valorGlobal'] == dict(antes=2323648.64, depois=1.5)


def test_a_published_folder_without_a_catalog_is_refused(food):
    """The first day has no published edition and names none. A mistyped folder, or a name left empty, must not start
    another archive with a single day."""
    day = write_day(food, '2026-12-23', [items(1, 13)])
    for published in (food / 'publised', ''):
        with pytest.raises((FileNotFoundError, ValueError)):
            build(food / 'new', [day], published)
    assert not (food / 'new').exists()


def test_commitments_of_a_contract_are_followed(sergipe, tmp_path):
    """The collector reads this address when a history names it. It comes in pages that say how many are left, and
    a list that was not read to its last page removes nothing."""
    [none] = [capture for line in SERGIPE.read_text().splitlines() for capture in [json.loads(line).get('capture') or {}]
              if capture.get('url', '').endswith('/contratos/2026/13/empenhos')]
    [row] = (saved := json.loads(json.loads((LIVE / 'contract-commitments.json').read_bytes())['body']))['data']

    def page(number, left):
        return none['endpoint'], none['url'] + ('' if number == 1 else f'?pagina={number}'), 200, json.dumps(saved | dict(
            data=[row | dict(sequencialEmpenho=number)], numeroPagina=number, paginasRestantes=left))

    failed = none['endpoint'], none['url'] + '?pagina=2', 503, None
    shutil.copytree(sergipe[0] / 'published', tmp_path / 'published')
    for day, answers, commitments, gaps in (
            ('2026-12-23', [page(1, 1), failed], [], [200, 503]),
            ('2026-12-24', [page(1, 1), page(2, 0)], [1, 2], []),
            ('2026-12-25', [page(1, 1), failed], [1, 2], [200, 503]),
            ('2026-12-26', [page(1, 0)], [1], []),
            ('2026-12-27', [(none['endpoint'], none['url'], none['status'], b64decode(none['body']).decode())], [], [])):
        folder = publish(tmp_path, day, *answers)
        tender = reader(folder).ask('get_tender', dict(control=BOQUIM))
        assert [r['campo']['sequencialEmpenho'] for r in tender['dados'] if r['tabela'] == 'commitment'] == commitments, day
        assert sorted(gap['status'] for gap in tender['lacunas'] if gap['tabela'] == 'commitment') == gaps, day


def test_lists_read_short_are_named_in_every_answer(food, monkeypatch):
    """The collector knows when a list gave fewer records than PNCP announced, and only the answer can tell the reader."""
    short = dict(list='updates:6', day='2026-12-23', total=1043, distinct=1041, difference=-2, traversed=True, verified=False, error=None)
    day, report = write_day(food, '2026-12-23', [items(1, 13, 23, 51)]), food / 'report.json'
    report.write_text(json.dumps(dict(gaps=dict(differences=[short]))))
    assert reader(food / 'published').ask('search', dict(words='patinho'))['cobertura']['listas_incompletas'] is None
    monkeypatch.setattr('sys.argv', ['tables', str(food / 'published'), '--day', str(day), '--report', str(report)])
    tables.main()
    assert reader(food / 'published').ask('search', dict(words='patinho'))['cobertura']['listas_incompletas'] == dict(
        total=1, primeiras=[dict(lista='updates:6', informados=1043, lidos=1041)])


def test_a_later_day_keeps_an_unresolved_incomplete_list(food, monkeypatch):
    """A day without a report, and a report that names no list, leave an earlier incomplete list in every answer."""
    short = dict(list='updates:6', day='2026-12-23', total=1043, distinct=1041, difference=-2, traversed=True, verified=False, error=None)
    expected = dict(total=1, primeiras=[dict(lista='updates:6', informados=1043, lidos=1041)])
    first, report = write_day(food, '2026-12-23', [items(1, 13, 23, 51)]), food / 'report.json'
    report.write_text(json.dumps(dict(gaps=dict(differences=[short]))))
    monkeypatch.setattr('sys.argv', ['tables', str(food / 'published'), '--day', str(first), '--report', str(report)])
    tables.main()
    second = write_day(food, '2026-12-24', [listed()])
    monkeypatch.setattr('sys.argv', ['tables', str(food / 'published'), '--day', str(second)])
    tables.main()
    assert reader(food / 'published').ask('search', dict(words='patinho'))['cobertura']['listas_incompletas'] == expected
    clean, third = food / 'clean.json', write_day(food, '2026-12-25', [listed()])
    clean.write_text(json.dumps(dict(gaps=dict(differences=[]))))
    monkeypatch.setattr('sys.argv', ['tables', str(food / 'published'), '--day', str(third), '--report', str(clean)])
    tables.main()
    assert reader(food / 'published').ask('search', dict(words='patinho'))['cobertura']['listas_incompletas'] == expected


def test_answers_name_the_gaps_they_touch_until_they_are_read(tmp_path):
    folder = publish(tmp_path, '2026-12-22', listed(), items(1, status=500), ('updates', SAVED['updates']['_url'] + '&falhou', 503, None))
    answer = reader(folder).ask('search', dict(words='alimentícios'))
    assert [(gap['tabela'], gap['status']) for gap in answer['resultados'][0]['lacunas']] == [('item', 500)]
    assert answer['cobertura']['sem_itens_lidos'] == 1 and answer['cobertura']['listas_sem_resposta']['total'] == 1
    publish(tmp_path, '2026-12-23', items(1, 13, 23), ('updates', SAVED['updates']['_url'] + '&falhou', 200, '{"data": []}'))
    answer = reader(folder).ask('search', dict(words='alimentícios'))
    assert answer['resultados'][0]['lacunas'] == [] and answer['cobertura']['listas_sem_resposta']['total'] == 0


@pytest.mark.parametrize('route, url, status, body', [
    ('procurement', ADDRESS_OF_FOOD, 200, ROW), ('procurement', ADDRESS_OF_FOOD, 404, None),
    ('procurement_contracts', PURCHASE.replace('compras', 'contratos/contratacao'), 404,
     '{"message": "Não há contrato publicado no PNCP para esta contratação."}')])
def test_an_address_without_rows_is_a_gap_only_until_it_answers(food, route, url, status, body):
    """The address of a record and the list of its contracts may answer with nothing that stays in the tables."""
    failed, answered = (route, url, 503, None), (route, url, status, body)

    def gaps(day, *answers):
        folder = publish(food, day, *answers)
        hits = reader(folder).ask('search', dict(words='patinho'))['resultados']
        sides = [reader(folder).ask('get_tender', dict(control=FOOD))['lacunas'], *(hit['lacunas'] for hit in hits)]
        return [[gap['status'] for gap in side] for side in sides]

    assert gaps('2026-12-23', failed, answered, listed()) == [[], []]
    assert gaps('2026-12-24', failed) == [[503], [503]]
    assert not any(gaps('2026-12-25', answered))


def test_failed_read_does_not_move_the_last_check(food):
    """Every answer promises the last check: the last reading PNCP answered, even with nothing, and never an attempt that failed."""
    purchase = ITEMS_URL.split('/itens')[0]
    folder = publish(food, '2026-12-23', listed(dataEncerramentoProposta='2027-01-22T08:30:00'),
                     ('procurement_documents', purchase + '/arquivos', 204, None), ('procurement_history', purchase + '/historico', 503, None))
    tender = reader(folder).ask('get_tender', dict(control=FOOD))
    assert [(gap['tabela'], gap['status'], gap['visto_em']) for gap in tender['lacunas']] == [('event', 503, '2026-12-23 23:02:00-03')]
    assert tender['ultima_verificacao'] == '2026-12-23 23:01:00-03'
    [changed] = reader(folder).ask('list_changes', dict(since='2026-12-23'))['resultados']
    assert changed['ultima_verificacao'] == '2026-12-23 23:00:00-03'


def test_long_answers_stop_at_the_size_an_assistant_accepts(sergipe):
    root, _ = sergipe
    one = reader(root / 'published')
    first = one.ask('get_tender', dict(control='13098736000196-1-000136/2025'))
    rows, offset = len(first['dados']), first['proximo_offset']
    assert offset == rows and len(json.dumps(first['dados'], ensure_ascii=False)) < ANSWER + 1000
    while offset is not None:
        page = one.ask('get_tender', dict(control='13098736000196-1-000136/2025', offset=offset))
        rows, offset = rows + len(page['dados']), page['proximo_offset']
    assert rows == sum(first['linhas_por_tabela'].values())


@pytest.mark.parametrize('sql', [
    "SELECT * FROM read_text('{outside}')", "SELECT * FROM read_csv('{outside}')", "SELECT * FROM '{outside}'",
    "SELECT * FROM glob('{outside}')", "SELECT * FROM read_text('{folder}/../outside.csv')", "SELECT * FROM read_text('https://example.org/')",
    "ATTACH '{outside}'", "COPY (SELECT 1) TO '{outside}'", "INSTALL '{outside}'", "LOAD '{outside}'",
    'SET enable_external_access = true', "SET allowed_directories = ['/']",
    'DELETE FROM lake.purchase'])
def test_sql_reaches_no_other_file_network_or_extension(food, sql):
    outside, folder = food / 'outside.csv', food / 'published'
    outside.write_text('a\n1\n')
    db = reader(folder)._connect()
    try:
        with pytest.raises(duckdb.Error, match='disabled (by|through) configuration|has been locked|read-only mode'):
            db.execute(sql.format(outside=outside, folder=folder))
    finally:
        db.close()
    assert outside.read_text() == 'a\n1\n'


@pytest.mark.parametrize('sql', [
    'DROP TABLE purchase', 'SELECT 1; SELECT 2', 'SELECT 1) t; DROP TABLE purchase; SELECT * FROM (SELECT 1',
    "COPY (SELECT 1) TO '{folder}/new.csv'"])
def test_query_takes_a_single_select(food, sql):
    one = reader(food / 'published')
    with pytest.raises((ValueError, duckdb.Error)):
        one.ask('query', dict(sql=sql.format(folder=food / 'published')))
    assert one.ask('query', dict(sql='SELECT count(*) AS n FROM purchase'))['linhas'] == [dict(n=1)]
    assert not (food / 'published/new.csv').exists()


def test_archive_accepts_windows_absolute_folder_and_requires_https_for_urls():
    """Desktop package acceptance: drive letters are paths, but URLs require HTTPS."""
    folder = r'C:\Users\Public\Edital Aberto\derived\public'
    remote, _ = parse_source(folder)
    assert not remote
    assert parse_source('https://example.org/derived/public') == (True, 'https://example.org/derived/public')
    for address in ('http://example.org/derived/public', 'ftp://example.org/derived/public', 'file:/derived/public'):
        with pytest.raises(ValueError, match='HTTPS'):
            parse_source(address)


def test_mcpb_bundle_is_cross_platform_uv_and_runs_isolated(tmp_path, sergipe):
    """Specs/mcp.md: one MCPB 0.4 uv bundle works across macOS (Intel/Apple silicon) and Windows using pyproject.toml."""
    root_project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    first = build_bundle(tmp_path / 'a.mcpb')
    second = build_bundle(tmp_path / 'b.mcpb')
    assert first.read_bytes() == second.read_bytes()

    unpacked = tmp_path / 'unpacked'
    with ZipFile(first) as archive:
        archive.extractall(unpacked)
    manifest = json.loads((unpacked / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['manifest_version'] == '0.4'
    assert manifest['server']['type'] == 'uv'
    assert manifest['server']['entry_point'] == 'server.py'
    assert manifest['server']['mcp_config']['command'] == 'uv'
    assert '--python' in manifest['server']['mcp_config']['args']
    assert set(manifest['compatibility']['platforms']) >= {'darwin', 'win32'}
    assert manifest['compatibility']['runtimes']['python'] == root_project['requires-python']
    assert (unpacked / '.python-version').read_text(encoding='utf-8').strip() == '3.13'

    bundled_project = tomllib.loads((unpacked / 'pyproject.toml').read_text(encoding='utf-8'))
    assert bundled_project['project']['dependencies'] == root_project['dependencies']
    assert bundled_project['project']['requires-python'] == root_project['requires-python']
    assert bundled_project['tool']['uv']['package'] is False

    sergipe_root, _ = sergipe
    site_paths = [p for p in sys.path if 'site-packages' in p]
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    env['PYTHONPATH'] = os.pathsep.join(site_paths)
    calls = '\n'.join(json.dumps(item) for item in [
        dict(jsonrpc='2.0', id=1, method='initialize', params=dict(protocolVersion='2025-11-25')),
        dict(jsonrpc='2.0', id=2, method='tools/list', params={}),
        dict(jsonrpc='2.0', id=3, method='tools/call', params=dict(name='get_tender', arguments=dict(control=BOQUIM))),
    ]) + '\n'
    run = subprocess.run(
        [sys.executable, str(unpacked / 'server.py'), '--data', str(sergipe_root / 'published'), '--states', 'SE'],
        input=calls, text=True, capture_output=True, cwd=tmp_path, env=env, check=True,
    )
    replies = [json.loads(line) for line in run.stdout.splitlines()]
    assert [tool['name'] for tool in replies[1]['result']['tools']] == ['search', 'get_tender', 'list_changes', 'query', 'fields']
    tender = replies[2]['result']['structuredContent']
    assert tender['numeroControlePNCP'] == BOQUIM
    assert tender['enderecoPNCP'] == 'https://pncp.gov.br/app/editais/11270608000152/2026/7'


def test_deadline_change_moves_tender_and_its_parts_to_new_month_partition(food, site):
    """When a tender's deadline moves to a later month, its purchase and previously read items move to the new partition and old months are skipped."""
    folder = food / 'published'
    # Add two January tenders bracketing FOOD's control number so year=2027/month=1 has a Parquet file
    # whose purchase min/max spans FOOD; only part_date can prune it.
    jan_lo, jan_hi = '00000000000001-1-000001/2027', '99999999999999-1-000055/2027'
    jan_lo_url = ITEMS_URL.replace('00918900000112', '00000000000001')
    jan_hi_url = ITEMS_URL.replace('00918900000112', '99999999999999').replace('/2027/1/', '/2027/55/')
    jan_items = [ITEMS[n % len(ITEMS)] | dict(numeroItem=n + 1) for n in range(15)]
    publish(food, '2026-12-23',
            listed(numeroControlePNCP=jan_lo, anoCompra=2027, sequencialCompra=1, dataEncerramentoProposta='2027-01-21T08:30:00'),
            listed(numeroControlePNCP=jan_hi, anoCompra=2027, sequencialCompra=55, dataEncerramentoProposta='2027-01-21T08:30:00'),
            ('items', jan_lo_url.format(1), 200, json.dumps(jan_items)),
            ('items', jan_hi_url.format(1), 200, json.dumps(jan_items)))
    # Move FOOD's deadline from 2027-01-21 to 2027-04-15 without resending FOOD's items.
    publish(food, '2026-12-24', listed(dataEncerramentoProposta='2027-04-15T08:30:00'))
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        [months] = db.execute('SELECT months FROM lake.records WHERE control = ?', [FOOD]).fetchone()
        item_parts = db.execute('SELECT DISTINCT strftime(part_date, \'%Y-%m\') FROM lake.item WHERE purchase = ?', [FOOD]).fetchall()
        db.execute('DETACH lake')
    assert months == ['2027-04'], months
    assert item_parts == [('2027-04',)], item_parts
    site.asked.clear()
    hits = reader(site.url, '2027-04-01T09:00', allow_http=True).ask('search', dict(words='patinho'))['resultados']
    assert [h['numeroControlePNCP'] for h in hits] == [FOOD]
    assert not any('year=2027/month=1' in p for p in site.asked), site.asked


def test_a_day_reads_36_monthly_partitions_within_128_open_files(tmp_path):
    """specs/architecture.md: a normal day stays within a tight 128-file descriptor limit even across 36 monthly partitions."""
    pytest.importorskip('resource')
    row, page = json.loads(ROW), json.loads(SAVED['updates']['body'])

    def pages(numbers):
        return [('updates', f"{SAVED['updates']['_url']}&pagina={start}", 200, json.dumps(page | dict(data=[
            row | dict(numeroControlePNCP=f'00918900000112-1-{number:06}/2027') for number in numbers[start:start + 500]])))
                for start in range(0, len(numbers), 500)]

    folder = publish(tmp_path, '2026-12-21', *pages(range(500)))
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=False)
        for m in range(36):
            y, mo = 2023 + m // 12, m % 12 + 1
            db.execute(f"""INSERT INTO lake.purchase
                SELECT * REPLACE (printf('00918900000112-1-%06d/%04d', 100000 + {m}, {y}) AS purchase,
                                  printf('00918900000112-1-%06d/%04d', 100000 + {m}, {y}) AS entity,
                                  TIMESTAMPTZ '{y:04d}-{mo:02d}-15 12:00:00+00' AS seen_at,
                                  DATE '{y:04d}-{mo:02d}-15' AS part_date)
                FROM lake.purchase LIMIT 1""")
        db.execute("CALL ducklake_flush_inlined_data('lake')")
        db.execute('DETACH lake')
    second = write_day(tmp_path, '2026-12-22', pages(range(500)))
    limited = ('import resource; resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128)); '
               'from edital_aberto.tables.__main__ import main; main()')
    run = subprocess.run([sys.executable, '-c', limited, folder, '--day', second], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-2000:]
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        assert catalog_info(db, 'lake')['last_day'] == '2026-12-22'


def test_both_forms_of_an_ata_fill_the_same_columns(sergipe, tmp_path):
    """The task's acceptance: PNCP's list of atas and an ata's own address name the end date differently, and both reach one
    column. The stored record keeps PNCP's names."""
    saved = json.loads((LIVE / 'ata-list.json').read_bytes())
    listed_tender = json.loads(saved['tender']['body'])['data'][0]['numeroControlePNCP']
    shutil.copytree(sergipe[0] / 'published', tmp_path / 'published')
    folder = publish(tmp_path, '2026-12-23', *((route, saved[part]['_url'], 200, saved[part]['body'])
                     for route, part in (('updates', 'tender'), ('price_record_updates', 'atas'))))
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        ends = db.execute("""SELECT DISTINCT purchase, "dataVigenciaFim"::VARCHAR, (data::JSON->>'vigenciaFim') IS NOT NULL
            FROM lake.price_record ORDER BY ALL""").fetchall()
    assert ends == [(BOQUIM, '2027-11-18', False), (listed_tender, '2027-06-22', True)]
    [ata] = reader(folder).ask('get_tender', dict(control=listed_tender, tabela='price_record'))['dados']
    assert ata['campo']['dataVigenciaFim'] == '2027-06-22' and 'vigenciaFim' not in ata['campo']


def test_a_deduced_link_never_reads_as_stated(sergipe):
    """The task's acceptance: PNCP names no item in a contract, so the item is only in a shape that says it is a deduction.
    Contract 13 is R$ 37,10, the sum of the winning prices of its supplier's two items, and contract 14 is R$ 98,00."""
    one = reader(sergipe[0] / 'published', '2026-12-01T09:00')

    def rows(table):
        return [row['campo'] for row in one.ask('get_tender', dict(control=BOQUIM, tabela=table))['dados']]

    assert not [name for contract in rows('contract') for name in contract if 'numeroItem' in name]
    deduced = rows('contract_item_deduced')
    assert [(row['contrato'][-11:], row['numeroItemDeduzido']) for row in deduced] == [
        ('000013/2026', 8026031), ('000013/2026', 8026034), ('000014/2026', 8026032), ('000014/2026', 8026033)]
    assert all(row['regraDeducao'].startswith('dedução:') and 'numeroItem' not in row for row in deduced)


def test_each_price_says_its_kind_unit_quantity_and_date(sergipe):
    """The task's goal: estimated, winning and contracted prices are told apart, and never added together."""
    rows = reader(sergipe[0] / 'published').ask('get_tender', dict(control=BOQUIM, tabela='price'))['dados']
    prices = {(row['campo']['tipo'], row['campo']['registro'][-11:]): row['campo'] for row in rows}
    assert sorted(kind for kind, _ in prices) == ['contratado'] * 2 + ['estimado'] * 4 + ['vencedor'] * 4
    winning = prices['vencedor', '8026031/1']
    assert [winning[name] for name in ('unidadeMedida', 'quantidade', 'valorUnitario', 'dataPreco')] == ['P%', 1, 12, '2026-11-18']
    contracted = prices['contratado', '000013/2026']
    assert (contracted['valorTotal'], contracted['governoRecebe'], contracted['dataPreco']) == (37.1, False, '2026-11-18')


def test_an_amendment_stays_beside_the_contract_value_and_revenue_is_marked(sergipe, tmp_path):
    """The task's goal: amendments are never added to the contract value, and contracts where the government receives
    money are marked."""
    captures = [json.loads(line).get('capture') or {} for line in SERGIPE.read_text().splitlines()]
    [saved] = [capture for capture in captures if capture.get('url', '').endswith('/contratos/2025/72')]
    contract = json.loads(b64decode(saved['body']))
    shutil.copytree(sergipe[0] / 'published', tmp_path / 'published')
    folder = publish(tmp_path, '2026-12-23', (saved['endpoint'], saved['url'], 200, json.dumps(contract | dict(receita=True))))
    tender = reader(folder).ask('get_tender', dict(control='13098736000196-1-000136/2025', tabela='price'))
    [price] = [row['campo'] for row in tender['dados'] if row['campo']['tipo'] == 'contratado']
    assert (price['valorTotal'], price['governoRecebe']) == (2323648.64, True)
    assert price['termos'] and all('valorAcrescido' in term for term in price['termos'])
    marked = reader(folder).ask('get_tender', dict(control='13098736000196-1-000136/2025', tabela='contract'))['dados']
    assert [row.get('governo_recebe') for row in marked] == [True]


def test_every_field_pncp_sent_has_a_dictionary_row():
    """The task's acceptance: no field seen in the recorded answers lacks a dictionary row."""
    captures = [json.loads(line).get('capture') or {} for line in SERGIPE.read_text().splitlines()]
    answers = [(capture['endpoint'], json.loads(b64decode(capture['body']))) for capture in captures
               if capture.get('body') and capture.get('status') == 200 and capture.get('endpoint') in ROUTES]
    ata = json.loads((LIVE / 'ata-list.json').read_bytes())
    answers += [('price_record_updates', json.loads(ata['atas']['body'])), ('updates', json.loads(ata['tender']['body'])),
                ('items', ITEMS), ('updates', json.loads(SAVED['updates']['body']))]
    # A row of an object's own field stands for the object.
    known = {(row['entity'], '.'.join(path.split('.')[:depth + 1]))
             for row in FIELDS for path in row['field'].split(' | ') for depth in range(path.count('.') + 1)}
    seen = set()
    for route, body in answers:
        for record in body.get('data', [body]) if isinstance(body, dict) else body:
            seen |= {(ROUTES[route], path) for path in paths(record)}
    assert len(seen) > 150 and not seen - known and all(row['meaning'] for row in FIELDS)


def test_typed_columns_hold_every_value_pncp_sent(sergipe):
    """The goal: the published columns answer for the fields. A value that does not fit its column would be silently empty."""
    lost, checked = [], 0
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, sergipe[0] / 'published', alias='lake', read_only=True)
        for kind in KINDS:
            for row in FIELDS:
                if row['entity'] == kind and row['column']:
                    sent = ' OR '.join(f"(data::JSON->>'$.{name}') IS NOT NULL" for name in row['field'].split(' | '))
                    empty, filled = db.execute(f'''SELECT count(*) FILTER ("{row['column']}" IS NULL AND ({sent})),
                        count("{row['column']}") FROM lake.{kind}''').fetchone()
                    checked += filled
                    if empty:
                        lost.append((kind, row['column'], empty))
    assert checked > 1000 and not lost


def test_reader_reuses_connection_and_skips_rereading_remote_catalog(food, site):
    """PNR-147: repeated Reader.ask() calls reuse the DuckDB connection and do not re-read edital.ducklake."""
    one = site.session('2026-12-23T09:00')
    try:
        first = one.ask('search', dict(words='patinho'))
        assert first['total'] == 1
        assert [p for p in site.asked if p == CATALOG]
        assert first['cobertura']['baixado_bytes'] == site.bytes_served > 0

        site.asked.clear()
        site.bytes_served = 0
        second = one.ask('search', dict(words='patinho'))
        assert second['total'] == 1
        assert not [p for p in site.asked if p == CATALOG]
        assert second['cobertura']['baixado_bytes'] == site.bytes_served

        # Mixing search and repeated get_tender on the same Reader reuses the connection without temp-view collisions.
        assert one.ask('get_tender', dict(control=FOOD))['encontrada'] is True
        assert one.ask('get_tender', dict(control=FOOD))['encontrada'] is True
        assert not [p for p in site.asked if p == CATALOG]
    finally:
        one.close()


def test_reader_refreshes_connection_when_remote_edition_changes(food, site):
    """PNR-147: Reader.ask() reconnects when a new remote edition of edital.ducklake is published."""
    one = site.session('2026-12-23T09:00')
    try:
        first = one.ask('search', dict(words='patinho'))
        assert first['cobertura']['ultimo_dia'] == '2026-12-22'

        # Publish a second day into the served folder so edital.ducklake changes on disk.
        publish(food, '2026-12-23', listed())
        site.asked.clear()
        second = one.ask('search', dict(words='patinho'))
        assert second['cobertura']['ultimo_dia'] == '2026-12-23'
        assert [p for p in site.asked if p == CATALOG]
    finally:
        one.close()


def test_first_day_comes_from_snapshot_days_not_update_url_data_inicial(tmp_path):
    """PNR-147: lake.archive.first_day and coverage primeiro_dia must match the first actual snapshot day, not dataInicial."""
    url = re.sub(r'dataInicial=\d{8}', 'dataInicial=20261224', SAVED['updates']['_url'])
    assert 'dataInicial=20261224' in url
    folder = publish(tmp_path, '2026-12-26', ('updates', url, 200, SAVED['updates']['body']))
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        info = catalog_info(db, 'lake')
    assert (info['first_day'], info['last_day'], info['days']) == ('2026-12-26', '2026-12-26', ['2026-12-26'])

    one = reader(folder, at='2026-12-27T09:00')
    period = one.ask('search', dict(words='alimentícios', since='2027-01-01', until='2027-01-31'))['cobertura']
    assert period['primeiro_dia'] == '2026-12-26'
    assert period['dias_lidos'] == dict(total=1, primeiro='2026-12-26', ultimo='2026-12-26')
    assert period['primeiro_dia'] == period['dias_lidos']['primeiro']

    changes = one.ask('list_changes', dict(since='2026-12-26'))['cobertura']
    assert changes['primeiro_dia'] == '2026-12-26'

    publish(tmp_path, '2026-12-27', ('updates', url, 200, SAVED['updates']['body']))
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder, alias='lake', read_only=True)
        info2 = catalog_info(db, 'lake')
    assert (info2['first_day'], info2['last_day'], info2['days']) == (
        '2026-12-26', '2026-12-27', ['2026-12-26', '2026-12-27'])


def paths(record, above=''):
    """Each field of a record by its path, with those of the objects and lists inside it."""
    if isinstance(record, list):
        for item in record:
            yield from paths(item, above)
    elif isinstance(record, dict):
        for name, value in record.items():
            yield above + name
            yield from paths(value, f'{above}{name}.')
