"""Keyword passages, the document search and fetch, from the search task and specs/search.md."""
import io
import json
from pathlib import Path

import duckdb

from edital_aberto.documents.readers import Tesseract, pdf_pages
from edital_aberto.mcp.__main__ import serve
from edital_aberto.search.__main__ import main
from edital_aberto.search.index import METHOD, index_day, read_catalog
from edital_aberto.search.passages import LIMIT, cut
from edital_aberto.search.query import quote_accepted
from test_structured_mcp import FOOD, food, items, listed, publish, reader, site   # noqa: F401

FIXTURES = Path(__file__).parent / 'fixtures/documents'
OTHER = '11270608000152-1-000007/2026'


def page_file(folder, control, text, name='edital.jsonl', method='native', at='2026-12-01T12:00:00-03:00', attempt=1):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    receipt = dict(url=f'https://pncp.gov.br/pncp-api/v1/orgaos/{control.split("-")[0]}/compras/2026/1/arquivos/1',
                   control=control, title='Edital', at=at, attempt=attempt, sha256=None, size=None)
    rows = [receipt, dict(receipt, member=None, page=1, locator=None, text=text, method=method, reader='pdfium', version='1')]
    path.write_text('\n'.join(json.dumps(row, ensure_ascii=False) for row in rows) + '\n', encoding='utf-8')
    return path


def test_a_passage_keeps_an_amount_that_a_fixed_cut_would_split():
    """specs/search.md: a passage ends before an amount that would not fit, and never past 1,000 characters."""
    amount = 'R$ 1.234,56'
    text = ('a' * (LIMIT - 4)) + amount + ' até o fim da cláusula.'
    fixed = text[:LIMIT]
    assert amount not in fixed and amount in text
    slices = [text[start:end] for start, end in cut(text)]
    assert slices and all(len(piece) <= LIMIT for piece in slices)
    assert any(amount in piece for piece in slices)
    clause = 'Art. 5 O objeto segue até o ponto. O valor é R$ 10,00.'
    opened = [clause[start:end] for start, end in cut(clause)]
    assert opened[0].startswith('Art. 5') and opened[0].rstrip().endswith('ponto.')
    assert any('R$ 10,00' in piece for piece in opened)


def test_index_points_at_a_real_page_and_does_not_copy_it(tmp_path):
    """specs/search.md: the passage points at the page text, which stays in the page file."""
    pdf = next(FIXTURES.glob('*DELTA_COMERCIO001.pdf'))
    page = next(page for page in pdf_pages(pdf, tmp_path, Tesseract()) if page.get('text'))
    text = page['text']
    assert page['method'] == 'native' and 'DELTA' in text.upper()
    path = page_file(tmp_path / 'pages', FOOD, text)
    index_day(tmp_path / 'derived', '2026-12-01', [path])
    with duckdb.connect() as db:
        columns = [row[0] for row in db.execute(
            f"""DESCRIBE SELECT * FROM read_parquet('{tmp_path}/derived/search/2026-12-01/passages/*.parquet')""").fetchall()]
        rows = db.execute(
            f"""SELECT start, "end", file FROM read_parquet('{tmp_path}/derived/search/2026-12-01/passages/*.parquet')""").fetchall()
        cells = []
        for stored in (tmp_path / 'derived/search/2026-12-01').rglob('*.parquet'):
            names = [row[0] for row in db.execute('DESCRIBE SELECT * FROM read_parquet(?)', [str(stored)]).fetchall()]
            assert 'text' not in names
            cells.extend(cell for row in db.execute('SELECT * FROM read_parquet(?)', [str(stored)]).fetchall() for cell in row)
    assert 'text' not in columns and rows
    assert all('DELTA' not in str(cell) for cell in cells)
    stored_text = json.loads((tmp_path / 'pages' / rows[0][2]).read_text(encoding='utf-8').splitlines()[1])['text']
    assert any('DELTA' in stored_text[start:end].upper() for start, end, _ in rows)
    assert all(0 <= start < end <= len(text) and end - start <= LIMIT for start, end, _ in rows)


def test_day_command_leaves_the_other_day_and_refuses_a_new_method(tmp_path):
    """specs/search.md: a day indexes only the files it is given, and a new method is refused until rebuild."""
    first = page_file(tmp_path / 'one', FOOD, 'Objeto: aquisição de gêneros alimentícios para a merenda. Valor R$ 10,00.')
    second = page_file(tmp_path / 'two', OTHER, 'Objeto: reforma da escola municipal no lote dois.',
                       at='2026-12-02T12:00:00-03:00')
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-01', str(first)]) == 0
    day_one = sorted((tmp_path / 'derived/search/2026-12-01').rglob('*'))
    snapshot = {path: path.read_bytes() for path in day_one if path.is_file()}
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-02', str(second)]) == 0
    assert {path: path.read_bytes() for path in snapshot} == snapshot
    catalog = read_catalog(tmp_path / 'derived')
    catalog['method'] = 'other-method'
    (tmp_path / 'derived/search/catalog.json').write_text(json.dumps(catalog), encoding='utf-8')
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-01', str(first)]) == 1
    wrong_day = page_file(tmp_path / 'wrong', FOOD, 'Objeto: fora do dia.', at='2026-12-03T12:00:00-03:00')
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-01', str(wrong_day)]) == 1
    record = tmp_path / 'record/pages'
    record.mkdir(parents=True)
    page_file(record, FOOD, 'Objeto: aquisição de gêneros alimentícios para a merenda.', name='a.jsonl')
    page_file(record, OTHER, 'Objeto: reforma da escola municipal no lote dois.', name='b.jsonl',
              at='2026-12-02T12:00:00-03:00')
    from edital_aberto.search.index import begin_rebuild, finish_rebuild, index_day as write_day
    stage = begin_rebuild(tmp_path / 'derived')
    write_day(stage, '2026-12-01', [record / 'a.jsonl'], rebuild=True)
    assert read_catalog(tmp_path / 'derived')['method'] == 'other-method'
    finish_rebuild(tmp_path / 'derived', stage)
    assert main([str(tmp_path / 'derived'), '--rebuild', str(tmp_path / 'record')]) == 0
    assert read_catalog(tmp_path / 'derived')['method'] == METHOD
    assert read_catalog(tmp_path / 'derived')['days'] == ['2026-12-01', '2026-12-02']


def test_search_returns_one_passage_per_tender_and_fetch_checks_the_quote(tmp_path):
    """specs/search.md: 13 phrasings, a list, a filter, and a quote accepted only on the cited page."""
    amount = 'R$ 12,50'
    food = f'Cláusula 4. O valor unitário do patinho é {amount} por quilo, até o fim.'
    other = 'Cláusula 9. A reforma da escola inclui o telhado e a instalação elétrica completa.'
    pages = tmp_path / 'pages'
    food_file = page_file(pages, FOOD, food, name='food.jsonl')
    other_file = page_file(pages, OTHER, other, name='other.jsonl')
    food_url = json.loads(food_file.read_text(encoding='utf-8').splitlines()[0])['url']
    publish(tmp_path, '2026-12-22', listed(), items(1, 13, 23, 51), items(2, 57))
    index_day(tmp_path / 'published', '2026-12-01', [food_file, other_file])
    running = reader(tmp_path / 'published', pages=pages)
    listed_only = running.ask('search', dict(words='patinho', controles=[OTHER], formulacoes=['reforma telhado'] * 13))
    assert [hit['numeroControlePNCP'] for hit in listed_only['trechos']] == [OTHER]
    assert listed_only['trechos_total'] == 1
    filtered = running.ask('search', dict(words='patinho', uf='TO', formulacoes=['patinho quilo']))
    assert [hit['numeroControlePNCP'] for hit in filtered['trechos']] == [FOOD]
    assert amount in filtered['trechos'][0]['trecho']
    outside = running.ask('search', dict(words='patinho', uf='SP', formulacoes=['patinho quilo']))
    assert outside['trechos'] == []
    output = io.StringIO()
    messages = [
        dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name='search', arguments=dict(
            words='patinho', formulacoes=['uma'] * 14))),
        dict(jsonrpc='2.0', id=2, method='tools/call', params=dict(name='fetch', arguments=dict(
            control=FOOD, url=food_url, pagina=1, citacao=f'valor unitário do patinho é {amount}'))),
        dict(jsonrpc='2.0', id=3, method='tools/call', params=dict(name='fetch', arguments=dict(
            control=FOOD, url=food_url, pagina=1, citacao='valor unitário do patinho é R$ 12,51'))),
    ]
    serve(running, io.StringIO('\n'.join(map(json.dumps, messages)) + '\n'), output)
    answers = {json.loads(line)['id']: json.loads(line) for line in output.getvalue().splitlines()}
    assert answers[1]['result']['isError'] is True
    accepted = answers[2]['result']['structuredContent']
    refused = answers[3]['result']['structuredContent']
    assert accepted['citacao_aceita'] is True and amount in accepted['texto']
    assert refused['citacao_aceita'] is False
    assert accepted['enderecoPNCP'].startswith('https://pncp.gov.br/app/editais/')
    assert accepted['ultima_verificacao']
    page = 'O valor é R$ 12.000,00 por mês e R$ 12,50 o quilo.'
    assert quote_accepted(page, '2.000,00 por mês') is False
    assert quote_accepted(page, 'R$ 12,5') is False
    assert quote_accepted(page, '000,00 por mês') is False
    assert quote_accepted(page, 'R$ 12') is False
    assert quote_accepted(page, '   ') is False
    assert quote_accepted(page, 'R$ 12,50') is True


def test_one_tender_keeps_its_best_passage_and_a_repeated_word_still_matches(tmp_path):
    """specs/search.md: each tender returns one passage, and a repeated word does not erase the match."""
    pages = tmp_path / 'pages'
    path = page_file(pages, FOOD, 'Cláusula 1. O patinho custa R$ 10,00.')
    second = json.loads(path.read_text(encoding='utf-8').splitlines()[1])
    second['page'] = 2
    second['text'] = 'Cláusula 2. O patinho custa R$ 12,50 por quilo.'
    path.write_text(path.read_text(encoding='utf-8') + json.dumps(second, ensure_ascii=False) + '\n', encoding='utf-8')
    index_day(tmp_path / 'derived', '2026-12-01', [path])
    from edital_aberto.search.query import Index, excerpts, search_documents
    index = Index(tmp_path / 'derived', tmp_path / 'pages')
    found = search_documents(index, ['patinho patinho quilo'], [FOOD])
    shown = excerpts(index, found['ordenados'])
    assert [hit['trecho'] for hit in shown] == ['Cláusula 2. O patinho custa R$ 12,50 por quilo.']
    with duckdb.connect() as db:
        count = db.execute(f"""SELECT count(*) FROM read_parquet('{tmp_path}/derived/search/2026-12-01/passages/*.parquet')""").fetchone()[0]
    assert count == 2


def test_a_joined_month_returns_the_same_passage_as_the_days(tmp_path):
    """specs/search.md: joining a month does not change the passage a question gets."""
    first = page_file(tmp_path / 'pages', FOOD, 'Cláusula 1. Aquisição de patinho para a merenda.')
    second = page_file(tmp_path / 'pages', OTHER, 'Cláusula 2. Reforma da escola no lote dois.', name='other.jsonl',
                       at='2026-12-02T12:00:00-03:00')
    index_day(tmp_path / 'derived', '2026-12-01', [first])
    index_day(tmp_path / 'derived', '2026-12-02', [second])
    from edital_aberto.search.query import Index, excerpts, search_documents
    index = Index(tmp_path / 'derived', tmp_path / 'pages')
    before = excerpts(index, search_documents(index, ['patinho'], [FOOD, OTHER])['ordenados'])
    assert main([str(tmp_path / 'derived'), '--join', '2026-12']) == 0
    index = Index(tmp_path / 'derived', tmp_path / 'pages')  # one Index is one question; the join came between two
    after = excerpts(index, search_documents(index, ['patinho'], [FOOD, OTHER])['ordenados'])
    assert [hit['trecho'] for hit in before] == [hit['trecho'] for hit in after] == ['Cláusula 1. Aquisição de patinho para a merenda.']


def test_search_keeps_only_the_newest_reading_of_a_file(tmp_path):
    """A reread on a later day replaces the passage search returns, and the old text stays in the record."""
    pages = tmp_path / 'pages'
    first = page_file(pages, FOOD, 'Cláusula 1. O patinho antigo, patinho moído, custa R$ 1,00.', name='a-0.jsonl', attempt=0)
    second = page_file(pages, FOOD, 'Cláusula 1. O patinho novo custa R$ 9,00.', name='a-1.jsonl', attempt=1,
                       at='2026-12-02T12:00:00-03:00')
    index_day(tmp_path / 'derived', '2026-12-01', [first])
    index_day(tmp_path / 'derived', '2026-12-02', [second])
    from edital_aberto.search.query import Index, excerpts, search_documents
    for joined in (False, True):
        if joined:
            assert main([str(tmp_path / 'derived'), '--join', '2026-12']) == 0
        index = Index(tmp_path / 'derived', pages)
        [hit] = excerpts(index, search_documents(index, ['patinho'], [FOOD])['ordenados'])
        assert hit['trecho'] == 'Cláusula 1. O patinho novo custa R$ 9,00.'
        assert search_documents(index, ['moído'], [FOOD])['ordenados'] == []


def test_a_file_name_with_a_tab_and_a_backslash_still_opens_its_page(tmp_path):
    """A name inside a zip may hold any character, and the passage must still find the page it points at."""
    path = page_file(tmp_path / 'pages', FOOD, 'Cláusula 1. O patinho.')
    receipt, row = path.read_text(encoding='utf-8').splitlines()
    member = 'anexos\\termo\tfinal "v2".pdf'
    path.write_text(receipt + '\n' + json.dumps(json.loads(row) | dict(member=member)) + '\n', encoding='utf-8')
    index_day(tmp_path / 'derived', '2026-12-01', [path])
    from edital_aberto.search.query import Index, excerpts, search_documents
    index = Index(tmp_path / 'derived', tmp_path / 'pages')
    [hit] = excerpts(index, search_documents(index, ['patinho'], [FOOD])['ordenados'])
    assert (hit['membro'], hit['localizador'], hit['trecho']) == (member, None, 'Cláusula 1. O patinho.')


def test_search_over_an_https_archive_sees_a_reindexed_day(food, site):
    """specs/mcp.md: the installed program reads an HTTPS archive, and keeps a file only while it still stands."""
    published = food / 'published'
    page = page_file(published / 'pages', FOOD, 'Cláusula 1. O patinho antigo.')
    index_day(published, '2026-12-01', [page])
    ask = dict(words='patinho', controles=[FOOD])
    assert [hit['trecho'] for hit in site.session().ask('search', ask)['trechos']] == ['Cláusula 1. O patinho antigo.']
    page_file(published / 'pages', FOOD, 'Cláusula 1. Agora o patinho novo, com mais palavras.')
    index_day(published, '2026-12-01', [page])
    answer = site.session().ask('search', ask)
    assert [hit['trecho'] for hit in answer['trechos']] == ['Cláusula 1. Agora o patinho novo, com mais palavras.']
    assert answer['baixado_bytes'] > (published / 'pages' / page.name).stat().st_size


def test_the_need_score_counts_a_clear_match_in_the_first_cut():
    """The scoring rule in the evaluation readme: a clear match in the first cut counts, and a miss does not."""
    from edital_aberto.search.measure import score_needs
    score = score_needs([{'id': 'P001'}], {'P001': {'queries': ['patinho']}}, {'P001': ['merenda']},
                        {'P001|0': 2, 'P001|1': 0}, ['a', 'b'],
                        {'a': 'patinho para a merenda', 'b': 'reforma da escola'})
    assert score['corte_10'] == 1
    missed = score_needs([{'id': 'P001'}], {'P001': {'queries': ['telhado']}}, {'P001': ['escola']},
                         {'P001|0': 2, 'P001|1': 0}, ['a', 'b'],
                         {'a': 'patinho para a merenda', 'b': 'reforma da escola'})
    assert missed['corte_10'] == 0


def test_the_measure_says_how_much_of_a_tender_was_read_and_what_a_question_downloads(tmp_path):
    """specs/search.md: the measure reports the share read of each tender and the bytes of each question."""
    from edital_aberto.search.measure import measure
    sets = tmp_path / 'sets/tests/acceptance'
    text = 'Cláusula 1. O patinho custa R$ 10,00.'
    pages = sets / 'sergipe-questions/page-texts/S1'
    pages.mkdir(parents=True)
    (pages / 'doc.txt').write_text(f'=== doc PAGE 1 ===\n{text}\n', encoding='utf-8')
    benchmark = dict(tenders=dict(S1=dict(k=FOOD, docs=[dict(pages=2, chars=2 * len(text))])),
                     questions=[dict(id='S1-1', tender='S1', question='patinho', pages=[[['doc', 1]]])])
    (sets / 'sergipe-questions/benchmark-202-questions.json').write_text(json.dumps(benchmark), encoding='utf-8')
    (sets / 'search').mkdir()
    (sets / 'search/needs.json').write_text('[]', encoding='utf-8')
    (sets / 'ten-state-questions').mkdir()
    (sets / 'ten-state-questions/sources.json').write_text('{}', encoding='utf-8')
    report = measure(tmp_path / 'sets', tmp_path / 'index', tmp_path / 'pages')
    [tender] = report['contratacoes']
    [question] = report['perguntas_bytes']
    assert tender['parcela_lida'] == 0.5 and question['trecho'] is True
    assert question['baixado_bytes'] > question['pagina_citada_bytes'] >= 0 and report['recall'] is None


def test_a_volume_sample_builds_many_files_and_answers(tmp_path):
    """specs/architecture.md: a day is many files and tenders, and a question runs after the join."""
    import os
    import subprocess
    import sys
    fixture = tmp_path / 'page.txt'
    fixture.write_text('Cláusula 1. Aquisição de gêneros alimentícios para a merenda.\n', encoding='utf-8')
    completed = subprocess.run([sys.executable, 'scripts/search_volume.py', str(tmp_path / 'out'), str(fixture)],
                               cwd=Path(__file__).parents[1], env=os.environ | {'SEARCH_VOLUME_COUNTS': '4'},
                               capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    report = json.loads((tmp_path / 'out' / 'volume.json').read_text(encoding='utf-8'))
    assert report[0]['paginas'] == 4 and report[0]['arquivos'] == 4
    assert report[-1]['dia'] == 'pergunta-estado' and report[-2]['dia'] == 'pergunta-nacional'
