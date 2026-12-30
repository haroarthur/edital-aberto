"""Vision and approved document acceptance: cite original pages and preserve rereads."""
import io
import json
import os
import re
import struct
import subprocess
import time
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
        # On a busy machine, Tesseract's own threads wait for each other past the timeout.
        return subprocess.check_output(['tesseract', str(image), 'stdout', '-l', 'por', '--psm', '12'], encoding='utf-8',
                                       errors='replace', timeout=60, env={**os.environ, 'OMP_THREAD_LIMIT': '1'})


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


def test_a_reading_says_what_it_took(tmp_path):
    """specs/collection.md: each reading notes its download, pages, processor, memory and disk, for the budget."""
    path = next(FIXTURES.glob('*proposal-page-1.pdf'))
    doc = dict(url='https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos/16',
               titulo='proposta.pdf')

    def transport(url):
        time.sleep(.05)
        return 200, {}, path.read_bytes()

    usage = run([capture(doc, 'procurement_documents')], tmp_path / 'record', tmp_path / 'private',
                transport=transport)['usage']
    assert usage['downloaded_bytes'] == usage['peak_temporary_bytes'] == path.stat().st_size
    assert usage['download_seconds'] >= .05
    assert usage['pages'] == dict(native=0, image=1, unread=0)
    for took in ('seconds', 'read_seconds', 'cpu_seconds', 'peak_memory_bytes'):
        assert usage[took] > 0, took


class Stalled:
    """A reading that outlasts its run, as a long scan does."""
    name, version = 'tesseract', 'stalled'

    def __call__(self, image):
        time.sleep(30)
        return ''


@pytest.mark.parametrize('stalls', ['reading', 'download'])
def test_a_file_longer_than_the_reading_time_neither_overruns_it_nor_holds_the_queue(tmp_path, stalls):
    """specs/documents.md: the reading ends at its time. The cut file goes first once, then keeps what was read, or
    waits behind the others when it could not even be downloaded."""
    base = 'https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos'
    native, scan = next(FIXTURES.glob('*1.DFD.pdf')), next(FIXTURES.glob('*proposal-page-1.pdf'))
    files = {f'{base}/1': native, f'{base}/2': scan, f'{base}/0': native}
    listings = {url: capture(dict(url=url, titulo=path.name), 'procurement_documents') | dict(url=f'{url}?lista')
                for url, path in files.items()}
    folder, private = tmp_path / 'record', tmp_path / 'private'

    def transport(url):
        if stalls == 'download' and url.endswith('/2'):
            time.sleep(30)
        return 200, {}, files[url].read_bytes()

    def reading(responses):
        began = time.monotonic()
        report = run(responses, folder, private, transport=transport, ocr=Stalled(), seconds=1)
        assert time.monotonic() - began < 10
        return report['read'], report['pending']

    assert reading([listings[f'{base}/1'], listings[f'{base}/2']]) == (1, 1)
    assert [rows[0]['url'] for rows in published(folder)] == [f'{base}/1']
    # A file that would sort ahead of the cut one arrives before the next run.
    again = reading([listings[f'{base}/0']])
    late = [rows for rows in published(folder) if rows[0]['url'] == f'{base}/2']
    if stalls == 'download':
        assert again == (0, 2) and not late
        assert reading([]) == (1, 1)
        assert {rows[0]['url'] for rows in published(folder)} == {f'{base}/0', f'{base}/1'}
        return
    assert again == (1, 1)
    [[receipt, *rows]] = late
    assert receipt['retained'] and [(row['method'], row['error']) for row in rows] == [('unread', 'TimeLimit')]
    assert (private / sha256(f'{base}/2'.encode()).hexdigest()).read_bytes() == files[f'{base}/2'].read_bytes()


def test_sleep_past_budget_stops_downloading_next_document(tmp_path, monkeypatch):
    """specs/documents.md: a sleep that exhausts the time budget stops before downloading the next file."""
    base = 'https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos'
    native = next(FIXTURES.glob('*1.DFD.pdf'))
    urls = [f'{base}/1', f'{base}/2']
    listings = [capture(dict(url=url, titulo=native.name), 'procurement_documents') | dict(url=f'{url}?lista')
                for url in urls]
    folder, private = tmp_path / 'record', tmp_path / 'private'
    wall_clock = [1000.0]
    uptime_clock = [500.0]
    requested = []

    monkeypatch.setattr(time, 'monotonic', lambda: uptime_clock[0])
    monkeypatch.setattr(time, 'clock_gettime', lambda _cid: wall_clock[0])

    def transport(url):
        requested.append(url)
        # Simulate 63 minutes of macOS sleep during the first download: monotonic pauses, clock_gettime advances.
        wall_clock[0] += 63 * 60
        return 200, {}, native.read_bytes()

    report = run(listings, folder, private, transport=transport, seconds=43 * 60)
    assert requested == [f'{base}/1']
    assert report['read'] == 1 and report['pending'] == 1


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


def test_broken_xls_is_marked_unread(tmp_path):
    from edital_aberto.documents.readers import read

    # Minimal BIFF8 Workbook stream: BOF (0x0809), SST (0x00FC) claiming 2 unique strings
    # but containing only 1, and EOF (0x000A).
    bof = struct.pack('<2H8H', 0x0809, 16, 0x0600, 0x0005, 0, 0, 0, 0, 0, 0)
    sst_payload = struct.pack('<2I', 2, 2) + b'\x01\x00\x00a'
    sst = struct.pack('<2H', 0x00FC, len(sst_payload)) + sst_payload
    eof = struct.pack('<2H', 0x000A, 0)
    stream = bof + sst + eof

    # Wrap in a minimal 512-byte-sector OLE2 container.
    sector = 512
    # Header (512 bytes): magic, clsid(16), minor/major(2,2), byte_order(2), sector_shift(2),
    # mini_sector_shift(2), reserved(6), total_dir(4), total_fat(4), first_dir(4), tx(4),
    # mini_cutoff(4), first_minifat(4), total_minifat(4), first_difat(4), total_difat(4), difat[109]
    difat = [0] + [0xFFFFFFFF] * 108
    header = (
        b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
        + b'\x00' * 16
        + struct.pack('<HHHHH6sIIIIIIIII', 0x003E, 0x0003, 0xFFFE, 9, 6, b'\x00' * 6, 0, 1, 1, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
        + struct.pack('<109I', *difat)
    )
    # Sector 0: FAT (sector 0 = FATSECT 0xFFFFFFFD, sector 1 = ENDOFCHAIN 0xFFFFFFFE, sector 2 = ENDOFCHAIN 0xFFFFFFFE)
    fat_entries = [0xFFFFFFFD, 0xFFFFFFFE, 0xFFFFFFFE] + [0xFFFFFFFF] * 125
    fat = struct.pack('<128I', *fat_entries)

    # Sector 1: Directory (Root Entry + Workbook)
    def dir_entry(name, obj_type, start_sector, size, child=0xFFFFFFFF):
        encoded = name.encode('utf-16-le') + b'\x00\x00'
        return struct.pack(
            '<64sHBBIII16sIQQI',
            encoded.ljust(64, b'\x00'), len(encoded), obj_type, 1,
            0xFFFFFFFF, 0xFFFFFFFF, child, b'\x00' * 16, 0, 0, 0, start_sector,
        ) + struct.pack('<QI', size, 0)[:8]

    # Use simpler 128-byte directory entry packing
    def make_dir(name, obj_type, start_sector, size, child=0xFFFFFFFF):
        encoded = name.encode('utf-16-le') + b'\x00\x00'
        return (
            encoded.ljust(64, b'\x00')
            + struct.pack('<HBBIII', len(encoded), obj_type, 1, 0xFFFFFFFF, 0xFFFFFFFF, child)
            + b'\x00' * 16
            + struct.pack('<IQQIIQ', 0, 0, 0, start_sector, size, 0)[:28]
        )

    root_dir = make_dir('Root Entry', 5, 0xFFFFFFFE, 0, child=1)
    wb_dir = make_dir('Workbook', 2, 2, len(stream))
    directory = (root_dir + wb_dir).ljust(sector, b'\x00')
    wb_sector = stream.ljust(sector, b'\x00')

    broken = tmp_path / 'broken.xls'
    broken.write_bytes(header + fat + directory + wb_sector)

    rows = list(read(broken, tmp_path / 'work', ocr=False))
    assert len(rows) == 1
    assert rows[0]['method'] == 'unread'
    assert rows[0]['error'] in ('AssertionError', 'XLRDError')


def readable_word():
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as package:
        package.writestr('[Content_Types].xml', '<Types/>')
        package.writestr('word/document.xml',
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:body><w:p><w:r><w:t>Texto legível</w:t></w:r></w:p></w:body></w:document>')
    return data.getvalue()


@pytest.mark.parametrize('fixture', ['protected-member.docx', 'protected-member.xlsx',
                                     'strong-zip-protected-member.xlsx'])
@pytest.mark.parametrize('space_available', [True, False])
def test_protected_office_member_does_not_stop_the_reader(tmp_path, fixture, space_available):
    protected = (FIXTURES / fixture).read_bytes()
    listing = 'https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos'
    locked_url, readable_url = f'{listing}/1', f'{listing}/2'
    files = {locked_url: protected, readable_url: readable_word()}
    response = capture(dict(url=locked_url, titulo='Protegido'), 'procurement_documents')
    response['body'] = json.dumps([{'url': url} for url in files])
    downloads = []

    def transport(url):
        downloads.append(url)
        return 200, {}, files[url]

    dest, private = tmp_path / 'record', tmp_path / 'private'
    result = run([response], dest, private, transport=transport,
                 limit=len(protected) if space_available else len(protected) - 1)
    assert downloads == [locked_url, readable_url]
    assert {name: result[name] for name in ('read', 'pending', 'gaps')} == dict(read=2, pending=0, gaps=1)
    records = {receipt['url']: (receipt, page) for receipt, page in published(dest)}
    receipt, page = records[locked_url]
    assert receipt['unread'] == 1 and receipt['retained'] is space_available
    assert page['method'] == 'unread' and page['error'] == 'PasswordProtectedOfficeMember'
    original = private / sha256(locked_url.encode()).hexdigest()
    if space_available:
        assert original.read_bytes() == protected
    else:
        assert not original.exists()
    _, page = records[readable_url]
    assert page['method'] == 'native' and page['text'] == 'Texto legível'


def test_unused_protected_entry_does_not_hide_readable_text(tmp_path):
    from edital_aberto.documents.readers import read

    rows = list(read(FIXTURES / 'unused-encrypted-member.docx', tmp_path, ocr=False))
    assert [(row['method'], row['text']) for row in rows] == [('native', 'Texto legível')]


@pytest.mark.parametrize('extension', ['docx', 'xlsx'])
def test_unrelated_office_runtime_error_propagates(tmp_path, monkeypatch, extension):
    from edital_aberto.documents import office
    from edital_aberto.documents.readers import read

    message = "File 'word/document.xml' is encrypted, password required for extraction"

    def fail(*args, **kwargs):
        raise RuntimeError(message)

    path = tmp_path / f'readable.{extension}'
    if extension == 'docx':
        path.write_bytes(readable_word())
        monkeypatch.setattr(office.ElementTree, 'fromstring', fail)
    else:
        openpyxl.Workbook().save(path)
        monkeypatch.setattr(office.openpyxl, 'load_workbook', fail)
    with pytest.raises(RuntimeError) as raised:
        list(read(path, tmp_path / 'work', ocr=False))
    assert str(raised.value) == message


def test_invalid_responses_do_not_replace_the_last_valid_file_listing(tmp_path):
    url = 'https://pncp.gov.br/pncp-api/v1/orgaos/77778819000109/compras/2026/43/arquivos/1'
    listing = capture(dict(url=url, titulo='proposta.pdf'), 'procurement_documents')
    later = '2026-12-22T13:00:00Z'
    invalid = dict(listing, body='{}', seen_at=later)
    metadata = dict(listing, route='updates', body='{"data": [null]}')
    deadline = '2026-12-23T15:00:00'
    valid_metadata = dict(metadata, body=json.dumps(dict(data=[dict(numeroControlePNCP='77778819000109-1-000043/2026',
                                                                    dataEncerramentoProposta=deadline)],
                                                          totalRegistros=1, totalPaginas=1, numeroPagina=1)))
    omitted = dict(metadata, body=None)
    folder, private = tmp_path / 'documents', tmp_path / 'private'

    report = run([listing, invalid, metadata, omitted, valid_metadata], folder, private, transport=None, seconds=0)
    assert report['invalid_responses'] == {'procurement_documents': 1, 'updates': 1}
    assert json.loads((private / 'documents.json').read_bytes())['pending'][url]['deadline'] == deadline

    report = run([dict(invalid, body='[]')], folder, private, transport=None, seconds=0)
    assert report['pending'] == 0 and 'invalid_responses' not in report


def damaged_workbook():
    """The recorded budget workbook with the first bytes of one compressed sheet overwritten."""
    path, _ = recorded_file('*Planilhas_orcamento.zip')
    with zipfile.ZipFile(path) as package:
        data = bytearray(package.read(next(name for name in package.namelist() if 'Planilha_Multipla' in name)))
    with zipfile.ZipFile(io.BytesIO(data)) as workbook:
        start = workbook.getinfo('xl/worksheets/sheet1.xml').header_offset
    name_length, extra_length = struct.unpack_from('<HH', data, start + 26)
    start += 30 + name_length + extra_length
    data[start:start + 4] = b'\xff' * 4
    return bytes(data)


def documents_command(tmp_path, *contents):
    """The real command over one listing of these files; calling it again is the next run."""
    listing = 'https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos'
    offline = tmp_path / 'offline'
    offline.mkdir()
    urls = [f'{listing}/{number}' for number in range(1, len(contents) + 1)]
    for url, content in zip(urls, contents):
        (offline / sha256(url.encode()).hexdigest()).write_bytes(content)
    response = capture(dict(url=urls[0], titulo='anexo'), 'procurement_documents')
    response['body'] = json.dumps([{'url': url} for url in urls])
    responses = tmp_path / 'responses.parquet'
    parquet.write_table(pa.Table.from_pylist([response]), responses)
    args = ['documents', str(tmp_path / 'record'), str(tmp_path / 'private'), str(responses),
            '--offline-files', str(offline)]
    return urls, lambda: main(args)


def test_a_file_that_breaks_the_reader_is_marked_and_the_next_ones_are_read(tmp_path, capsys):
    """specs/documents.md: any error from one file marks only it, and the run goes on."""
    first, _ = recorded_file('*1.DFD.pdf')
    last, _ = recorded_file('*DELTA_COMERCIO001.pdf')
    damaged = damaged_workbook()
    urls, command = documents_command(tmp_path, first.read_bytes(), damaged, last.read_bytes())
    assert command() == 0
    *warnings, report = capsys.readouterr().out.splitlines()
    assert warnings == [f'::warning::a leitura de um arquivo falhou com zlib.error: {urls[1]}']
    report = json.loads(report)
    assert report['read_errors'] == {'zlib.error': 1}
    assert (report['read'], report['pending'], report['gaps']) == (3, 0, 1)
    records = {receipt['url']: (receipt, rows) for receipt, *rows in published(tmp_path / 'record')}
    assert sorted(records) == urls
    receipt, rows = records[urls[1]]
    assert receipt['retained'] and [(row['method'], row['error']) for row in rows] == [('unread', 'zlib.error')]
    assert (tmp_path / 'private' / sha256(urls[1].encode()).hexdigest()).read_bytes() == damaged
    for url in (urls[0], urls[2]):
        assert {row['method'] for row in records[url][1]} == {'native'}


@pytest.mark.parametrize('read_in_part', [False, True])
def test_the_run_fails_only_when_no_file_in_it_could_be_read(tmp_path, capsys, read_in_part):
    """specs/documents.md: an error with nothing read points at the reader; a package read up to the error does not."""
    content = damaged_workbook()
    if read_in_part:
        pdf, _ = recorded_file('*1.DFD.pdf')
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as package:
            package.write(pdf, 'DFD.pdf')
            package.writestr('planilha.xlsx', content)
        content = data.getvalue()
    _, command = documents_command(tmp_path, content)
    assert command() == (0 if read_in_part else 1)
    assert ('::error::' in capsys.readouterr().out) is not read_in_part
    [[_, *rows]] = published(tmp_path / 'record')
    assert (rows[-1]['method'], rows[-1]['error']) == ('unread', 'zlib.error')
    assert ('native' in {row['method'] for row in rows[:-1]}) is read_in_part
    # The file is recorded, so the next run does not try it again.
    assert command() == 0


@pytest.mark.parametrize('interruption', [KeyboardInterrupt, SystemExit])
def test_an_interrupted_reading_is_not_recorded_as_a_bad_file(tmp_path, interruption):
    """specs/documents.md: an interruption is not an error of the file."""
    path = next(FIXTURES.glob('*proposal-page-1.pdf'))
    doc = dict(url='https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos/16',
               titulo='proposta.pdf')

    class Interrupted:
        name = 'tesseract'

        @property
        def version(self):
            raise interruption

    with pytest.raises(interruption):
        run([capture(doc, 'procurement_documents')], tmp_path / 'record', tmp_path / 'private', ocr=Interrupted(),
            transport=lambda url: (200, {}, path.read_bytes()))
    assert published(tmp_path / 'record') == []
