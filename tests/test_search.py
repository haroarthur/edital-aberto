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
from test_structured_mcp import FOOD, items, listed, publish, reader

FIXTURES = Path(__file__).parent / 'fixtures/documents'
OTHER = '11270608000152-1-000007/2026'


def page_file(folder, control, text, name='edital.jsonl', method='native', at='2026-12-01T12:00:00-03:00'):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    receipt = dict(url=f'https://pncp.gov.br/pncp-api/v1/orgaos/{control.split("-")[0]}/compras/2026/1/arquivos/1',
                   control=control, title='Edital', at=at, attempt=1, sha256=None, size=None)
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


def test_index_points_at_a_real_page_and_does_not_copy_it(tmp_path):
    """specs/search.md: the passage points at the page text, which stays in the page file."""
    pdf = next(FIXTURES.glob('*DELTA_COMERCIO001.pdf'))
    page = next(page for page in pdf_pages(pdf, tmp_path, Tesseract()) if page.get('text'))
    text = page['text']
    assert page['method'] == 'native' and 'DELTA' in text.upper()
    path = page_file(tmp_path / 'pages', FOOD, text)
    index_day(tmp_path / 'derived', '2026-12-01', [path])
    with duckdb.connect() as db:
        rows = db.execute(f"""SELECT start, "end", file FROM read_parquet('{tmp_path}/derived/search/2026-12-01/passages/*.parquet')""").fetchall()
    assert rows
    stored = b''.join(path.read_bytes() for path in (tmp_path / 'derived').rglob('*.parquet'))
    decoded = stored.decode('utf-8', 'ignore')
    for start, end, name in rows:
        assert 0 <= start < end <= len(text) and end - start <= LIMIT
        stored_text = json.loads((tmp_path / 'pages' / name).read_text(encoding='utf-8').splitlines()[1])['text']
        assert stored_text[start:end] == text[start:end]
        assert text[start:end] not in decoded


def test_day_command_leaves_the_other_day_and_refuses_a_new_method(tmp_path):
    """specs/search.md: a day indexes only the files it is given, and a new method is refused until rebuild."""
    first = page_file(tmp_path / 'one', FOOD, 'Objeto: aquisição de gêneros alimentícios para a merenda. Valor R$ 10,00.')
    second = page_file(tmp_path / 'two', OTHER, 'Objeto: reforma da escola municipal no lote dois.')
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-01', str(first)]) == 0
    day_one = sorted((tmp_path / 'derived/search/2026-12-01').rglob('*'))
    snapshot = {path: path.read_bytes() for path in day_one if path.is_file()}
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-02', str(second)]) == 0
    assert {path: path.read_bytes() for path in snapshot} == snapshot
    catalog = read_catalog(tmp_path / 'derived')
    catalog['method'] = 'other-method'
    (tmp_path / 'derived/search/catalog.json').write_text(json.dumps(catalog), encoding='utf-8')
    assert main([str(tmp_path / 'derived'), '--day', '2026-12-01', str(first)]) == 1
    record = tmp_path / 'record/pages'
    record.mkdir(parents=True)
    page_file(record, FOOD, 'Objeto: aquisição de gêneros alimentícios para a merenda.', name='a.jsonl')
    page_file(record, OTHER, 'Objeto: reforma da escola municipal no lote dois.', name='b.jsonl',
              at='2026-12-02T12:00:00-03:00')
    assert main([str(tmp_path / 'rebuilt'), '--rebuild', str(tmp_path / 'record')]) == 0
    assert read_catalog(tmp_path / 'rebuilt')['method'] == METHOD
    assert read_catalog(tmp_path / 'rebuilt')['days'] == ['2026-12-01', '2026-12-02']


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
    assert quote_accepted(accepted['texto'], f'valor unitário do patinho é {amount}')
