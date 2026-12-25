"""Keyword passages, the document search and fetch, from the search task and specs/search.md."""
import io
import json
import threading
from pathlib import Path

import duckdb

from edital_aberto.documents.readers import Tesseract, pdf_pages
from edital_aberto.mcp.__main__ import serve
from edital_aberto.search.__main__ import main
from edital_aberto.search.index import METHOD, index_day, read_catalog
from edital_aberto.search.passages import LIMIT, cut
from edital_aberto.search.query import quote_accepted
from test_structured_mcp import ADDRESS, FOOD, food, items, listed, publish, reader, site   # noqa: F401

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
    clause = 'Art. 5 O objeto segue até o ponto. ' + 'O prazo corre. ' * 80 + 'O valor é R$ 10,00.'
    opened = [clause[start:end] for start, end in cut(clause)]
    assert opened[0].startswith('Art. 5') and opened[0].endswith('corre.')
    assert any('R$ 10,00' in piece for piece in opened)


def test_the_rest_of_a_page_that_fits_stays_together_and_a_table_row_stays_whole():
    """specs/search.md: a passage keeps the amount beside its words, and breaks a table at a line."""
    sentence = 'Fornecimento de patinho bovino. O valor unitário é R$ 12,50.'
    assert [sentence[start:end] for start, end in cut(sentence)] == [sentence]
    rows = [f'item {number:03d} carne bovina patinho moido R$ {number},00' for number in range(60)]
    table = '\n'.join(rows)
    pieces = [table[start:end] for start, end in cut(table)]
    assert len(pieces) > 1 and [line for piece in pieces for line in piece.split('\n')] == rows


def test_a_period_after_an_abbreviation_does_not_end_a_passage():
    """The search task: a search excerpt ends where the clause ends."""
    first = 'O objeto é a compra de carne. '
    for clause in ('A dispensa segue nos termos do art. 75 da Lei', 'O endereço é na Av. Brasil, sala do Dr. Silva, n. A',
                   'As amostras vão em envelope fechado, conf. anexo'):
        cited = clause + ' ' + 'que rege a contratação ' * 50
        start, end = cut(first + cited)[0]
        assert (first + cited)[start:end] == first.strip(), clause


def test_a_page_holding_a_line_separator_is_indexed_and_opened(tmp_path):
    """A Word file may hold U+2028 or U+0085, and one such page must not stop the day."""
    text = 'Cláusula 1.\u2028O patinho\u0085custa R$ 10,00.'
    index_day(tmp_path / 'derived', '2026-12-01', [page_file(tmp_path / 'pages', FOOD, text)])
    from edital_aberto.search.query import Index, excerpts, search_documents
    index = Index(tmp_path / 'derived', tmp_path / 'pages')
    [hit] = excerpts(index, search_documents(index, ['patinho'], [FOOD])['ordenados'])
    assert hit['trecho'] == text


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
    assert not list((tmp_path / 'derived/search').glob('2026-12-*'))
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-01', str(first)]) == 1
    assert main([str(tmp_path / 'derived'), '--join', '2026-12']) == 1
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
    size = (published / 'pages' / page.name).stat().st_size
    assert answer['baixado_bytes'] > size
    again = site.session().ask('search', ask)
    assert [asked for asked in site.asked if asked.startswith(('search/', 'pages/'))] == ['search/catalog.json']
    assert again['baixado_bytes'] == (published / 'search/catalog.json').stat().st_size
    opened = site.session().ask('fetch', dict(control=FOOD, url=again['trechos'][0]['documento'], pagina=1))
    assert opened['texto'].startswith('Cláusula 1. Agora')
    assert [asked for asked in site.asked if asked.startswith(('search/', 'pages/'))] == ['search/catalog.json']


def test_many_titles_leave_room_for_passages_and_a_broken_index_keeps_the_titles(tmp_path):
    """specs/mcp.md: one answer of 40,000 characters says where to continue, and documents never drop the titles."""
    kind, url, status, body = listed()
    answer = json.loads(body)
    answer['data'] = [answer['data'][0] | dict(numeroControlePNCP=f'00918900000112-1-{number:06d}/2027',
                                               sequencialCompra=number) for number in range(1, 101)]
    publish(tmp_path, '2026-12-22', (kind, url, status, json.dumps(answer)))
    published = tmp_path / 'published'
    controls = [f'00918900000112-1-{number:06d}/2027' for number in range(1, 101)]
    files = [page_file(published / 'pages', control, 'Cláusula 1. Gêneros alimentícios custam R$ 10,00. ' * 20, name=f'{number}.jsonl')
             for number, control in enumerate(controls)]
    index_day(published, '2026-12-01', files)
    ask = dict(words='alimentícios', limit=100)
    answer = reader(published).ask('search', ask)
    assert answer['total'] == 100 and len(json.dumps(answer['resultados'], ensure_ascii=False)) <= 20_000
    assert len(answer['trechos']) > 5 and answer['trechos_proximo_offset'] == len(answer['trechos'])
    for stored in (published / 'search/2026-12-01/postings').glob('*.parquet'):
        stored.write_bytes(b'broken')
    broken = reader(published).ask('search', ask)
    assert broken['resultados'] and 'trechos' not in broken and 'documentos não puderam' in broken['avisos'][0]


def test_a_page_name_from_the_index_cannot_leave_the_cache(food, site):
    """specs/mcp.md: a name that came over the network never becomes a path outside the program's own folder."""
    published = food / 'published'
    index_day(published, '2026-12-01', [page_file(published / 'pages', FOOD, 'Cláusula 1. O patinho.')])
    for stored in (published / 'search/2026-12-01/passages').glob('*.parquet'):
        with duckdb.connect() as db:
            db.execute(f"COPY (SELECT * REPLACE ('../../../escaped.jsonl' AS file) FROM read_parquet('{stored}')) "
                       f"TO '{stored}.new' (FORMAT parquet)")
        Path(f'{stored}.new').replace(stored)
    answer = site.session().ask('search', dict(words='patinho', controles=[FOOD]))
    assert 'nome de página inválido' in answer['avisos'][-1] and 'trechos' not in answer
    assert not [asked for asked in site.asked if 'escaped' in asked]


def test_pages_from_an_address_stay_in_the_cache_folder_not_in_the_data(food, site, monkeypatch):
    """specs/mcp.md: downloads stay in the system's cache folder, also when only the pages are at an address."""
    published = food / 'published'
    index_day(published, '2026-12-01', [page_file(published / 'pages', FOOD, 'Cláusula 1. O patinho.')])
    monkeypatch.setattr('edital_aberto.tables.archive.cache_folder', lambda: food / 'cache')
    from edital_aberto.search.query import Index, excerpts, search_documents
    index = Index(published, f'{ADDRESS}/pages')
    [hit] = excerpts(index, search_documents(index, ['patinho'], [FOOD])['ordenados'])
    assert hit['trecho'] == 'Cláusula 1. O patinho.' and site.asked == ['pages/edital.jsonl']
    assert not (published / 'search-files').exists()
    assert [path.name for path in (food / 'cache/search-files').rglob('*.jsonl')] == ['edital.jsonl']


def test_a_passage_downloads_only_the_pointers_of_its_own_month(food, site):
    """specs/mcp.md: a file is downloaded only when a question needs it."""
    published = food / 'published'
    other = FOOD.replace('000001/', '000002/')
    index_day(published, '2026-11-30', [page_file(published / 'pages', other, 'Cláusula 1. O arroz.',
                                                  name='arroz.jsonl', at='2026-11-30T12:00:00-03:00')])
    index_day(published, '2026-12-01', [page_file(published / 'pages', FOOD, 'Cláusula 1. O patinho.')])
    answer = site.session().ask('search', dict(words='patinho', controles=[FOOD, other]))
    assert [hit['numeroControlePNCP'] for hit in answer['trechos']] == [FOOD]
    assert [asked for asked in site.asked if '/passages/' in asked] == ['search/2026-12-01/passages/12.parquet']


def test_the_pages_of_the_shown_passages_download_together(food, site, monkeypatch):
    """specs/search.md: page files download in parallel."""
    published = food / 'published'
    controls = [FOOD, FOOD.replace('000001/', '000002/')]
    index_day(published, '2026-12-01', [page_file(published / 'pages', control, 'Cláusula 1. O patinho.',
                                                  name=f'{number}.jsonl') for number, control in enumerate(controls)])
    together = threading.Barrier(2)

    def both(address, timeout):
        if '/pages/' in address:
            together.wait(5)  # one download after another never gets two here
        return site(address, timeout)

    monkeypatch.setattr('edital_aberto.tables.archive.urlopen', both)
    answer = site.session().ask('search', dict(words='patinho', controles=controls))
    assert [hit['trecho'] for hit in answer['trechos']] == ['Cláusula 1. O patinho.'] * 2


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
    for name in ('doc', 'anexo'):
        (pages / f'{name}.txt').write_text(f'=== {name} PAGE 1 ===\n{text}\n', encoding='utf-8')
    benchmark = dict(tenders=dict(S1=dict(k=FOOD, docs=[dict(pages=4, chars=4 * len(text))])),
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
    national, state = report[-2:]
    assert (national['dia'], national['trechos'], national['com_texto']) == ('pergunta-nacional', 4, 4)
    assert (state['dia'], state['trechos'], state['com_texto']) == ('pergunta-estado', 1, 1)
