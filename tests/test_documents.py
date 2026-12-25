"""Vision and approved document acceptance: cite original pages and preserve rereads."""
import io
import json
import re
import subprocess
import zipfile
from hashlib import sha256
from pathlib import Path

import openpyxl
import pyarrow as pa
import pyarrow.parquet as parquet
import pytest

from edital_aberto.cli import main
from edital_aberto.documents.archives import finais
from edital_aberto.documents.readers import Tesseract, pdf_pages
from edital_aberto.documents.office import read as office_pages
from edital_aberto.documents.run import evict, run

FIXTURES = Path(__file__).parent / 'fixtures/documents'


def recorded_file(pattern):
    path = next(FIXTURES.glob(pattern))
    doc = next(item for item in json.loads((FIXTURES / 'analysis.json').read_bytes())['documentos']
               if item['arquivo_local'] == path.name)
    return path, doc


def capture(doc, route):
    return dict(route=route, url=doc['url'].rsplit('/', 1)[0], status=200, seen_at='2026-12-22T12:00:00Z',
                body=json.dumps([{'url': doc['url'], 'titulo': doc['titulo']}]))


def published(folder):
    return [list(map(json.loads, path.read_text().splitlines()))
            for path in sorted((folder / 'pages').glob('*.jsonl'))]


def test_documents_preserves_the_budget_header_and_rows(tmp_path):
    path, doc = recorded_file('*Planilhas_orcamento.zip')
    members = list(finais(path, '', tmp_path))
    budget_pdf = next(p for p in members if p.caminho.endswith('PLANILHA CANAL (2) (1).pdf'))
    budget = list(pdf_pages(budget_pdf.disco, tmp_path, Tesseract()))
    assert [p['page'] for p in budget] == list(range(1, 30))
    for p in budget:
        assert p['method'] == 'native' and p['reader'] == 'pdfium' and p['version']
        assert any('23,54%' in line for line in p['text'].splitlines())
    with zipfile.ZipFile(path) as package:
        workbook_name = next(name for name in package.namelist() if 'Planilha_Multipla' in name)
        reference = openpyxl.load_workbook(io.BytesIO(package.read(workbook_name)), read_only=True, data_only=True)
        try:
            gold = list(reference['ORÇAMENTO'].values)
        finally:
            reference.close()
    lines = [line for p in budget for line in p['text'].splitlines()]
    total = whole = 0
    for row in gold:
        items = [str(value).strip().rstrip('.') for value in row
                 if isinstance(value, str) and re.fullmatch(r'\d+(\.\d+){3,}\.?', value.strip())]
        numbers = {f'{value:,.2f}'.translate(str.maketrans(',.', '.,')) for value in row
                   if type(value) in (int, float) and value}
        if not items or len(numbers) < 3:
            continue
        total += 1
        item = re.compile(r'(?<![\d.])' + re.escape(items[0]) + r'(?!\d)')
        whole += any(item.search(line) and sum(value in line for value in numbers) >= 3 for line in lines)
    assert (whole, total) == (517, 519)
    nested = next(p for p in members if p.caminho.endswith(workbook_name))
    assert nested.formato == 'xlsx'
    assert any(locator.startswith('ORÇAMENTO!') and '103689' in text
               for _, _, locator, text in office_pages(nested.disco, nested.formato))



def test_price_record_is_read_once(tmp_path):
    path, doc = recorded_file('*DELTA_COMERCIO001.pdf')
    input_file = tmp_path / 'responses.parquet'
    parquet.write_table(pa.Table.from_pylist([capture(doc, 'price_record_documents')]), input_file)
    offline = tmp_path / 'offline'
    offline.mkdir()
    original = offline / sha256(doc['url'].encode()).hexdigest()
    original.write_bytes(path.read_bytes())
    dest, private = tmp_path / 'record', tmp_path / 'private'
    args = ['documents', str(dest), str(private), str(input_file), '--offline-files', str(offline)]
    assert main(args) == 0
    original.unlink()
    assert main(args) == 0
    [rows] = published(dest)
    assert rows[0]['sha256'] == sha256(path.read_bytes()).hexdigest()
    assert rows[0]['retained'] is False and not list(dest.glob('*.download'))
    assert 'DELTA' in '\n'.join(p['text'] for p in rows[1:] if p.get('text'))


class ScanRereader:
    name = 'tesseract-sparse'
    @property
    def version(self):
        return Tesseract().version + '-psm12'

    def __call__(self, image):
        return subprocess.check_output(['tesseract', str(image), 'stdout', '-l', 'por', '--psm', '12'], encoding='utf-8', errors='replace', timeout=60)


def test_scan_retains_both_readings_and_rejects_a_changed_original(tmp_path):
    path = next(FIXTURES.glob('*proposal-page-1.pdf'))
    doc = dict(url='https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos/16',
               titulo='49_PROPOSTA_INICIAIS__LUCKY_7_CONSTRUTORA_E_SERVICOS_LTDA.pdf')
    dest, private = tmp_path / 'record', tmp_path / 'private'
    run([capture(doc, 'procurement_documents')], dest, private, transport=lambda url: (200, {}, path.read_bytes()))
    [first] = published(dest)
    assert first[0]['retained'] and first[1]['method'] == 'image'
    assert 'PROPOSTA' in first[1]['text'].upper() and 'LUCKY' in first[1]['text'].upper()
    retained = private / sha256(doc['url'].encode()).hexdigest()
    original = retained.read_bytes()
    retained.unlink()
    other, _ = recorded_file('*93%2F2026.pdf')
    run([], dest, private, reread=True, ocr=ScanRereader(), transport=lambda url: (200, {}, other.read_bytes()))
    assert published(dest) == [first]
    retained.write_bytes(original)
    run([], dest, private, reread=True, ocr=ScanRereader(),
        transport=lambda url: pytest.fail("original retido não deve pedir a rede"))
    before, after = published(dest)
    assert before == first
    assert after[0]['sha256'] == before[0]['sha256']
    assert after[1]['method'] == 'image' and after[1]['reader'] == 'tesseract-sparse'
    assert 'PROPOSTA' in after[1]['text'].upper()


def test_retention_evicts_the_oldest_available_original(tmp_path):
    first, removed = recorded_file('*edital76_2025.pdf')
    second, available = recorded_file('*DELTA_COMERCIO001.pdf')
    third, newer = recorded_file('*TR.PDF')
    files = [(first, removed, '2026-09-01'), (second, available, '2026-10-01'), (third, newer, '2026-11-01')]
    completed = {}
    for fixture, metadata, at in files:
        (tmp_path / fixture.name).write_bytes(fixture.read_bytes())
        completed[metadata['url']] = dict(file=fixture.name, at=at, size=fixture.stat().st_size)
    checks = []

    def transport(url, *, method):
        checks.append((url, method))
        return (422 if url == removed['url'] else 200), {}, b''

    limit = sum(fixture.stat().st_size for fixture, _, _ in files)
    assert evict(tmp_path, completed, second.stat().st_size, transport, limit)
    assert checks == [(removed['url'], 'HEAD'), (available['url'], 'HEAD')]
    assert sorted(x.name for x in tmp_path.iterdir()) == sorted((first.name, third.name))
