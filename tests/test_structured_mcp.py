"""The published tables and the four structured MCP tools, on answers recorded from PNCP.

The intents are the approved acceptance of the tables and of the local program, and the faults the owner
reported in the first version of both.
"""
import io
import json
import os
import shutil
import time
from base64 import b64decode
from datetime import datetime
from http.client import HTTPResponse
from pathlib import Path
from sqlite3 import connect
from string import ascii_lowercase
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import duckdb
import pytest

from edital_aberto.mcp import service
from edital_aberto.mcp.__main__ import serve
from edital_aberto.mcp.service import ANSWER, Reader
from edital_aberto.pipeline.run import rebuild
from edital_aberto.tables import __main__ as tables
from edital_aberto.tables.__main__ import build
from edital_aberto.tables.archive import CURRENT_ROWS, Archive
from scripts.replay_tables import prepare

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'tests/fixtures/pncp/live'
SERGIPE = LIVE / 'sergipe-five.jsonl'
BOQUIM = '11270608000152-1-000007/2026'
RECIFE = '11294386000108-1-000206/2026'
FORTALEZA = '06928790000156-1-000051/2026'
FOOD = '00918900000112-1-000001/2027'  # proposals from 2026-12-23 08:30 to 2027-01-21 08:30
SAVED = json.loads((LIVE / 'school-food.json').read_bytes())
ITEMS = json.loads(SAVED['items']['body'])  # 13 has no benefit; 23, 51 and 57 are only for small companies
PURCHASE = 'https://pncp.gov.br/api/pncp/v1/orgaos/00918900000112/compras/2027/1'
ITEMS_URL = PURCHASE + '/itens?pagina={}&tamanhoPagina=3'
ADDRESS = 'https://acervo.example/publico'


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
        return db.execute(f"""SELECT digest, history_at::VARCHAR, gone_by FROM read_parquet('{folder}/index/*/*.parquet')
            WHERE control = ?""", [control]).fetchone()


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
    """Five complete tenders of December 19, then two list pages of December 22."""
    root = tmp_path_factory.mktemp('sergipe')
    [first] = prepare(SERGIPE, root)
    second = write_day(root, '2026-12-22', [recorded('pe-open-update.json'), recorded('mixed-update.json')])
    build(root / 'published', [first])
    held = first.rename(first.with_suffix('.held'))
    build(root / 'published', [second])
    held.rename(first)
    return root, [first, second]


@pytest.fixture
def food(tmp_path):
    """The school food tender, its four items in two pages, on the day before proposals open."""
    publish(tmp_path, '2026-12-22', listed(), items(1, 13, 23, 51), items(2, 57))
    return tmp_path


class Site:
    """A published folder behind an address, read through Python's own HTTP answers, and what was asked of it."""

    def __init__(self, folder, kept):
        self.folder, self.kept, self.asked, self.cut = folder, kept, [], None

    def __call__(self, address, timeout):
        path = address.removeprefix(ADDRESS + '/')
        self.asked.append(path)
        if not (self.folder / path).exists():
            raise HTTPError(address, 404, 'Not Found', {}, None)
        content = (self.folder / path).read_bytes()
        self.stream = io.BytesIO(b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n' % len(content) + content[:self.cut and len(content) // self.cut])
        response = HTTPResponse(self)
        response.begin()
        response.url = address
        return response

    def makefile(self, mode):
        return self.stream

    def session(self, *when, **options):
        """A program that has just started, with what earlier ones kept in this computer."""
        self.asked.clear()
        return reader(ADDRESS, *when, states='TO', cache=self.kept, **options)


@pytest.fixture
def site(food, monkeypatch):
    site = Site(food / 'published', food / 'kept')
    monkeypatch.setattr('edital_aberto.tables.archive.urlopen', site)
    return site


def test_tables_grown_by_day_without_earlier_answers_equal_a_rebuild(sergipe):
    root, days = sergipe
    build(root / 'rebuilt', days)
    grown, rebuilt = root / 'published', root / 'rebuilt'
    paths = sorted(p.relative_to(grown) for p in grown.rglob('*') if p.is_file())
    assert paths == sorted(p.relative_to(rebuilt) for p in rebuilt.rglob('*') if p.is_file())
    one, two = (json.loads((side / 'catalog.json').read_text()) for side in (grown, rebuilt))
    assert one.pop('build') != two.pop('build') and one == two
    with duckdb.connect() as db:
        for path in paths:
            if path.suffix == '.parquet':
                one, two = (db.execute('SELECT columns(*)::VARCHAR FROM read_parquet(?)', [str(side / path)]).fetchall()
                            for side in (grown, rebuilt))
                assert one == two, path


def test_full_pages_do_not_multiply_the_answer(tmp_path, monkeypatch):
    """PNCP gives up to 500 items in a page. One version kept the whole page beside each of its records, and the first
    national day wrote 237 GB of temporary files without finishing. Another read, checked and listed the pages in one
    step, and that day ran out of memory."""
    monkeypatch.setattr(tables, 'LIMITS', tables.LIMITS | dict(memory_limit='512MB', max_temp_directory_size='512MB'))
    pages = [('items', f'{PURCHASE}/itens?pagina={page + 1}&tamanhoPagina=500', 200, json.dumps(
        [ITEMS[n % len(ITEMS)] | dict(numeroItem=page * 500 + n + 1) for n in range(500)])) for page in range(40)]
    folder = publish(tmp_path, '2026-12-22', listed(), *pages)
    assert reader(folder).ask('query', dict(sql='SELECT count(*) AS n FROM item'))['linhas'] == [dict(n=20000)]


def test_a_question_does_not_hold_every_item_in_memory(food, monkeypatch):
    """The owner asked for the first question to be tried at national size. There a search kept the content of every item
    with a common word, and DuckDB, guessing the country from its small first state, held all the items to join them."""
    path = food / 'published/open/2026-12-22/TO.parquet'
    with duckdb.connect() as db:
        db.execute(f"CREATE TABLE rows AS FROM '{path}'")
        db.execute(f"""COPY (SELECT rows.* REPLACE (printf('00918900000112-1-%06d/2027', n) AS purchase)
            FROM rows, range(1, 5001) r(n) WHERE kind = 'purchase'
            UNION ALL SELECT kind, purchase, n::VARCHAR, url, seen_at, json_merge_patch(data, json_object('numeroItem', n))::VARCHAR
            FROM (SELECT *, row_number() OVER () AS place FROM rows WHERE kind = 'item') JOIN range(1, 80001) r(n) ON n % 4 + 1 = place)
            TO '{path}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 20480)""")
    monkeypatch.setattr(service, 'SETTINGS', service.SETTINGS | dict(memory_limit='200MB', threads=1))
    small = reader(food / 'published')
    [hit] = small.ask('search', dict(words='tipo'))['resultados']
    assert (hit['itens_com_as_palavras'], [item['numeroItem'] for item in hit['primeiros_itens']]) == (80000, [1, 2, 3, 4, 5])
    sql = "SELECT count(i.data->>'descricao') AS n FROM purchase p JOIN item i USING (purchase)"
    assert small.ask('query', dict(sql=sql))['linhas'] == [dict(n=80000)]


def test_current_rows_match_the_current_model(sergipe):
    root, [first, _] = sergipe
    rebuild(SERGIPE, root / 'model.sqlite3', fixture=True)
    names = dict(purchase='procurement', item='item', result='item_result', document='document', event='event',
                 contract='contract', price_record='price_record', amendment='contract_amendment')
    with connect(root / 'model.sqlite3') as model, duckdb.connect() as db:
        db.execute(CURRENT_ROWS)
        db.execute(f"CREATE TABLE day AS FROM read_parquet('{root}/published/tables/2026-12-19/*.parquet')")
        counts = dict(db.execute("SELECT kind, count(*) FROM current_rows('day') WHERE kind <> 'gap' GROUP BY kind").fetchall())
        assert counts == {kind: model.execute(f'SELECT count(*) FROM current_{table}').fetchone()[0] for kind, table in names.items()}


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
    assert [tool['name'] for tool in answers['tools']['tools']] == ['search', 'get_tender', 'list_changes', 'query']
    search, tender, changes, query = (answers[n]['structuredContent'] for n in range(4))
    [hit] = search['resultados']
    assert (hit['numeroControlePNCP'], hit['enderecoPNCP']) == (RECIFE, 'https://pncp.gov.br/app/editais/11294386000108/2026/206')
    assert (hit['valorTotalEstimado'], hit['ultima_verificacao']) == (253644.9, '2026-12-22 23:00:00-03')
    assert tender['enderecoPNCP'] == 'https://pncp.gov.br/app/editais/11270608000152/2026/7'
    assert 'fornecimento de medicamentos' in tender['objetoCompra'] and tender['ultima_verificacao'].startswith('2026-12-19')
    assert [change['numeroControlePNCP'] for change in changes['resultados']] == [FORTALEZA, RECIFE]
    assert query['linhas'] == [dict(purchase=RECIFE)] and query['enderecos'] == {RECIFE: hit['enderecoPNCP']}
    assert answers[4]['isError'] and 'words' in answers[4]['content'][0]['text']


def test_closed_tender_is_answered_from_its_index_part_and_days(sergipe, tmp_path):
    """The first version read every open file of the chosen states before an older tender."""
    root, _ = sergipe
    for path in ('catalog.json', 'index/2026-12-22/00.parquet', 'index/2026-12-22/52.parquet', 'tables/2026-12-19/SE.parquet'):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / 'published' / path, tmp_path / path)
    tender = reader(tmp_path, states='SP').ask('get_tender', dict(control=BOQUIM))
    assert tender['encontrada'] and not tender['aberta'] and tender['linhas_por_tabela']['contract'] == 2


@pytest.mark.parametrize('control', ['00918900000112-1-000099/2027', '00918900000112-1-000001/2019', '00918900000112-1-000001/2029'])
def test_number_not_in_the_archive_is_answered_without_claiming_it_does_not_exist(food, control):
    answer = reader(food / 'published').ask('get_tender', dict(control=control))
    assert not answer['encontrada'] and 'não prova' in answer['aviso'] and answer['cobertura']['ultimo_dia'] == '2026-12-22'


def test_words_and_benefit_meet_in_one_item(food):
    """The first version matched the benefit in one item and the words in another."""
    folder = food / 'published'
    assert found(folder, words='patinho', beneficio=1) == []
    assert found(folder, words='patinho', beneficio=5) == [(FOOD, [13])]
    assert found(folder, words='sal patinho') == []
    assert found(folder, words='gêneros SAL', beneficio=1) == [(FOOD, [57])]
    assert found(folder, words='gêneros alimentícios', beneficio=1) == [(FOOD, [])]
    assert found(folder, words='gêneros alimentícios', beneficio=2) == []


def test_total_over_many_tenders_is_not_given_one_address(food):
    """The first version cited the sum of every tender as if it were one tender's."""
    answer = reader(food / 'published').ask('query', dict(sql='SELECT count(*) AS n FROM item'))
    assert answer['linhas'] == [dict(n=4)] and answer['enderecos'] == {} and answer['cobertura']['licitacoes'] == 1


def test_query_returns_every_column_whatever_its_name(food):
    """A column called t came back alone, without the others, because the program had given that name to the question."""
    one = reader(food / 'published')
    for name in (*ascii_lowercase, 'T', 'unnamed_subquery', 'COLUMNS', 'a.b', '*'):
        answer = one.ask('query', dict(sql=f'SELECT purchase, count(*) AS "{name}" FROM item GROUP BY purchase'))
        assert answer['linhas'] == [{'purchase': FOOD, name: 4}] and list(answer['enderecos']) == [FOOD]


def test_changes_keep_the_limit_and_pages_cover_each_once(food):
    """The first version returned a whole day whatever the limit. A revocation comes before new tenders."""
    folder = publish(food, '2026-12-23', recorded('pe-open-update.json'), recorded('mixed-update.json'),
                     listed(situacaoCompraId=2, situacaoCompraNome='Revogada'))
    pages, offset = [], 0
    while offset is not None:
        answer = reader(folder).ask('list_changes', dict(since='2026-12-23', limit=1, offset=offset))
        pages.append(answer['resultados'])
        offset = answer['proximo_offset']
    assert [[change['numeroControlePNCP'] for change in page] for page in pages] == [[FOOD], [FORTALEZA], [RECIFE]]
    [revoked] = pages[0][0]['primeiras_mudancas']
    assert revoked['mudou'] == dict(situacaoCompraId=dict(antes=1, depois=2), situacaoCompraNome=dict(antes='Divulgada no PNCP', depois='Revogada'))


def test_days_without_a_collection_do_not_count_towards_the_limit(sergipe, monkeypatch):
    """A question from the 19th to the 22nd was refused as four days of files, and only two of them exist."""
    monkeypatch.setattr(service, 'FILES', 2 * 27)
    answer = reader(sergipe[0] / 'published').ask('list_changes', dict(since='2026-12-19'))
    assert {change['dia'] for change in answer['resultados']} == {'2026-12-19', '2026-12-22'}


def test_open_is_judged_at_the_question_and_a_late_edition_says_so(food):
    """The first version hid tenders that open tomorrow and kept expired ones."""
    folder = food / 'published'
    [hit] = reader(folder, '2026-12-23T07:00').ask('search', dict(words='alimentícios'))['resultados']
    assert hit['dataAberturaProposta'] == '2026-12-23T08:30:00'
    assert found(folder, '2027-01-21T08:29', words='alimentícios') and not found(folder, '2027-01-21T08:30', words='alimentícios')
    assert reader(folder, '2027-01-21T08:30').ask('search', dict(words='alimentícios'))['cobertura']['dias_de_atraso'] == 29


def test_running_program_sees_a_new_edition(food):
    """The first version kept the morning's edition until midnight. A tender that reopens brings its items back."""
    folder = food / 'published'
    running = reader(folder)
    totals = [running.ask('search', dict(words='patinho'))['total']]
    for day, status in (('2026-12-23', 3), ('2026-12-24', 1)):
        publish(food, day, listed(situacaoCompraId=status))
        totals.append(running.ask('search', dict(words='patinho'))['total'])
    assert totals == [1, 0, 1]


def test_a_new_session_downloads_only_what_changed(food, site):
    """The owner's challenge: the program deleted every download when it closed, and each session began again."""
    assert site.session().ask('search', dict(words='patinho'))['total'] == 1
    assert site.asked == ['catalog.json', 'open/2026-12-22/TO.parquet']
    again = site.session()
    assert again.ask('search', dict(words='patinho'))['total'] == 1 and again.ask('get_tender', dict(control=FOOD))['encontrada']
    assert site.asked == ['catalog.json', 'catalog.json', 'index/2026-12-22/12.parquet', 'tables/2026-12-22/TO.parquet']
    publish(food, '2026-12-23', items(1, 23, 51))
    later = site.session()
    assert later.ask('get_tender', dict(control=FOOD))['linhas_por_tabela']['mudanca'] == 2
    assert site.asked == ['catalog.json', 'index/2026-12-23/12.parquet', 'tables/2026-12-23/TO.parquet']
    kept = {path.relative_to(site.kept).as_posix().split('/', 1)[1] for path in site.kept.rglob('*.parquet')}
    assert kept == {'index/2026-12-23/12.parquet', 'tables/2026-12-22/TO.parquet', 'tables/2026-12-23/TO.parquet'}


def test_what_was_kept_leaves_a_month_after_its_download(food, site):
    """A program that keeps files must not fill the computer of who uses it."""
    site.session().ask('get_tender', dict(control=FOOD))
    [old] = site.kept.rglob('tables/2026-12-22/TO.parquet')
    os.utime(old, (time.time() - 31 * 86400,) * 2)
    site.session().ask('search', dict(words='patinho'))
    assert not old.exists() and [*site.kept.rglob('index/2026-12-22/12.parquet')]


def test_a_rebuilt_archive_is_not_read_from_what_was_kept(food, site):
    """A rebuild publishes other content under the same names."""
    assert site.session().ask('search', dict(words='patinho'))['total'] == 1
    shutil.rmtree(site.folder)
    publish(food, '2026-12-22', listed(), items(1, 23, 51))
    assert site.session().ask('search', dict(words='patinho'))['total'] == 0


def test_a_question_goes_on_when_another_session_drops_its_edition(food, site):
    """Two programs share what was kept. One sees the new edition while the other is halfway through a question."""
    slow, now, moments = site.session(), reader(food).now, []

    def moment():
        moments.append(now())
        if len(moments) == 2:  # the files are at hand, and the search has not read them yet
            publish(food, '2026-12-23', items(1, 13, 23))
            assert site.session().ask('search', dict(words='patinho'))['total'] == 1
        return now()

    slow.now = moment
    answer = slow.ask('search', dict(words='patinho'))
    assert (answer['total'], answer['cobertura']['ultimo_dia']) == (1, '2026-12-23') and len(moments) > 2


def test_a_download_cut_halfway_is_said_and_not_kept(site):
    """What stays for the next session must be whole. A cut connection also ended the program."""
    one, output = site.session(), io.StringIO()
    question = json.dumps(dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name='get_tender', arguments=dict(control=FOOD))))
    one.archive.catalog()
    site.cut = 2
    one.archive.catalog = lambda: json.loads((site.folder / 'catalog.json').read_bytes())
    serve(one, io.StringIO(question), output)
    assert json.loads(output.getvalue())['result']['isError'] and not [*site.kept.rglob('*.*')]
    site.cut = None
    assert one.ask('get_tender', dict(control=FOOD))['encontrada']


@pytest.mark.parametrize('name', ['../../2026-12-22', '/2026-12-22', 'index/../../2026-12-22'])
def test_names_in_the_catalog_stay_inside_the_folder(food, site, name):
    """The program writes and deletes under these names, and they come from the network."""
    catalog = json.loads((site.folder / 'catalog.json').read_bytes())
    (site.folder / 'catalog.json').write_text(json.dumps(catalog | dict(index=[name])))
    with pytest.raises(ValueError, match='nome'):
        site.session().ask('get_tender', dict(control=FOOD))
    assert [path.name for path in food.iterdir() if path.is_dir()].count('2026-12-22') == 0


def test_removed_items_leave_the_open_set_and_stay_in_the_history(food):
    """The first version kept what PNCP had removed. A shorter first page also ends the second one."""
    folder = publish(food, '2026-12-23', items(1, 23, 51))
    assert reader(folder).ask('query', dict(sql='SELECT entity FROM item ORDER BY entity'))['linhas'] == [dict(entity='23'), dict(entity='51')]
    removed = [change['campo'] for change in reader(folder).ask('get_tender', dict(control=FOOD, tabela='mudanca'))['dados']]
    assert [(change['registro'], change['retirado']['numeroItem']) for change in removed] == [('13', 13), ('57', 57)]


def test_deleted_tender_is_not_offered_and_says_when_it_left(food):
    """The first version kept offering it. The deletion is another tender's real history, under this one's address."""
    history = 'procurement_history', ITEMS_URL.split('/itens')[0] + '/historico', 200, SAVED['deleted_history']['body']
    folder = publish(food, '2026-12-23', history)
    assert found(folder, words='alimentícios') == []
    tender = reader(folder).ask('get_tender', dict(control=FOOD))
    assert not tender['aberta'] and tender['fora_do_pncp']['desde'] == '2026-09-23 13:22:13-03'


@pytest.mark.parametrize('news', [{}, dict(dataEncerramentoProposta='2027-01-22T08:30:00')])
def test_reading_the_own_address_after_the_list_keeps_what_the_list_said(food, news):
    """The collector reads both on one day and compares the next list with the digest kept here. The tables took the
    second reading as proof that the tender had left the lists, and lost what the list had shown."""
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
    assert answer['linhas_por_tabela'] == dict(purchase=1, item=4)
    assert [gap['url'] for gap in answer['cobertura']['listas_sem_resposta']['primeiras']] == [page + '&estranha']


def test_history_counts_only_when_read_to_its_last_page(food):
    """The collector asks a history for what came after the moment kept here. PNCP does not give it in order of time."""
    events = json.loads(SAVED['deleted_history']['body'])
    page = PURCHASE + '/historico?pagina={}&tamanhoPagina=' + str(len(events))
    first = 'procurement_history', page.format(1), 200, json.dumps(events)
    folder = publish(food, '2026-12-23', first, ('procurement_history', page.format(2), 503, None))
    assert indexed(folder, FOOD)[1:] == (None, None)
    publish(food, '2026-12-24', first, ('procurement_history', page.format(2), 200, '[]'))
    assert indexed(folder, FOOD)[1:] == ('2026-12-24 23:00:00-03', 'history')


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


def test_answers_name_the_gaps_they_touch_until_they_are_read(tmp_path):
    folder = publish(tmp_path, '2026-12-22', listed(), items(1, status=500), ('updates', SAVED['updates']['_url'] + '&falhou', 503, None))
    answer = reader(folder).ask('search', dict(words='alimentícios'))
    assert [(gap['tabela'], gap['status']) for gap in answer['resultados'][0]['lacunas']] == [('item', 500)]
    assert answer['cobertura']['sem_itens_lidos'] == 1 and answer['cobertura']['listas_sem_resposta']['total'] == 1
    publish(tmp_path, '2026-12-23', items(1, 13, 23), ('updates', SAVED['updates']['_url'] + '&falhou', 200, '{"data": []}'))
    answer = reader(folder).ask('search', dict(words='alimentícios'))
    assert answer['resultados'][0]['lacunas'] == [] and answer['cobertura']['listas_sem_resposta']['total'] == 0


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
    'SET enable_external_access = true', "SET allowed_directories = ['/']"])
def test_sql_reaches_no_other_file_network_or_extension(food, sql):
    outside, folder = food / 'outside.csv', food / 'published'
    outside.write_text('a\n1\n')
    with pytest.raises(duckdb.Error, match='disabled (by|through) configuration|has been locked'):
        reader(folder).db.execute(sql.format(outside=outside, folder=folder))
    assert outside.read_text() == 'a\n1\n'


@pytest.mark.parametrize('sql', [
    'DROP TABLE purchase', 'SELECT 1; SELECT 2', 'SELECT 1) t; DROP TABLE purchase; SELECT * FROM (SELECT 1',
    "COPY (SELECT 1) TO '{folder}/new.csv'"])
def test_query_takes_a_single_select(food, sql):
    one = reader(food / 'published')
    with pytest.raises((ValueError, duckdb.Error)):
        one.ask('query', dict(sql=sql.format(folder=food / 'published')))
    assert one.db.execute('SELECT count(*) FROM purchase').fetchone() == (1,) and not (food / 'published/new.csv').exists()


def test_archive_accepts_windows_absolute_folder_and_requires_https_for_urls():
    """Desktop package acceptance: drive letters are paths, but URLs require HTTPS."""
    folder = r'C:\Users\Public\Edital Aberto\derived\public'
    local = Archive(folder)
    assert local.source == folder and not local.remote
    assert Archive('https://example.org/derived/public').remote
    for address in ('http://example.org/derived/public', 'ftp://example.org/derived/public', 'file:/derived/public'):
        with pytest.raises(ValueError, match='HTTPS'):
            Archive(address)
