"""PNR-133 part 2: replay the captured PNCP answers through collection and the published tables."""
import base64
import gzip
import json
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import duckdb
import pytest

from edital_aberto import collect as collection
from edital_aberto import collection_record as record
from edital_aberto.mcp.service import Reader
from edital_aberto.pncp.client import request_url
from edital_aberto.tables.__main__ import build
from edital_aberto.tables.archive import attach_lake, load_extensions

DAY = date(2026, 12, 26)
NOW = datetime(2026, 12, 27, 3, tzinfo=UTC) + timedelta(minutes=1)
FIXTURE = Path(__file__).parent / 'fixtures/pncp/collection/invoices-and-ata-parties.json.gz'
BILLED = '00396895000125-1-000210/2026'
HISTORICAL = '33781055000135-1-000907/2026'
UFMS = '15461510000133-1-000181/2024'
EMPTY_ATA = '08309239000150-1-000079/2024'


@pytest.fixture(scope='module')
def captures():
    with gzip.open(FIXTURE, 'rt') as capture:
        return {name: (entry['url'], entry['status'], base64.b64decode(entry['body']))
                for name, entry in json.load(capture).items()}


def observation(captures, name, route, seen):
    url, status, body = captures[name]
    return route, url, seen, status, body


@contextmanager
def archive(folder, *, read_only=True):
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder / 'public', alias='lake', read_only=read_only)
        yield db


def publish(folder, day, *answers):
    with record.staging(folder) as staged:
        (staged / f'{day}.jsonl').write_bytes(b''.join(map(record.encode, answers)))
    return append(folder, day)


def append(folder, day):
    path = record.join_day(folder, day)
    build(folder / 'public', [path], compact=False)
    return path


def admit(db, controls):
    # These are index keys, not copies of unrecorded purchase responses. Use the exact controls named by the captures.
    db.executemany('INSERT INTO lake.records (control) VALUES (?)', [(c,) for c in controls])


def get(folder, control, table):
    return Reader(folder / 'public', 'BR', now=lambda: NOW).ask('get_tender', dict(control=control, tabela=table))


def test_category_15_reads_new_and_already_archived_contracts_once(tmp_path, captures):
    """PNR-133: one call for an invoice notice; saved histories also trigger it without a new list entry."""
    previous = DAY - timedelta(days=1)
    historic_read = datetime(2026, 12, 25, 15, tzinfo=UTC)
    publish(tmp_path, previous, observation(captures, 'k_f10', 'contract', historic_read))
    with archive(tmp_path, read_only=False) as db:
        admit(db, (BILLED, HISTORICAL))
    # Replay the archive as it was before invoices were supported, but category 15 was already saved as history.
    publish(tmp_path, DAY, observation(captures, 'k_f10', 'contract', historic_read),
            observation(captures, 'h_f10', 'contract_history', historic_read + timedelta(seconds=1)))
    next_day = DAY + timedelta(days=1)
    urls = {urlsplit(captures[name][0]).path: captures[name][1:] for name in ('h_k1', 'nf_F_03', 'nf_F_10')}
    calls = []
    current_time = NOW + timedelta(days=1)

    def transport(url, params, *, on_attempt, **_):
        nonlocal current_time
        current_time += timedelta(milliseconds=1)
        path = urlsplit(url).path
        calls.append(path)
        status, body = urls.get(path, (204, b''))
        on_attempt(request_url(url, params), status, {}, body, None)
        return status, {}, body

    state = collection.new_state(DAY)
    state.update(closed=dict.fromkeys([f'updates:{m}' for m in collection.MODALITIES] + list(collection.LINKED_SCOPES), str(next_day)),
                 month={'month': '2026-12-01', 'done': True}, open={'checked': current_time.date().isoformat()})
    current = json.loads(captures['k4_contrato'][2])['numeroControlePNCP']
    state['pending'][current] = dict(since=current_time.isoformat(), after='', deadline='', parts={'contract_history': [0, None]})
    record.save_state(tmp_path / 'state.json', state)
    result = collection.collect(tmp_path, next_day, 20, transport=transport, now=lambda: current_time)
    collection.collect(tmp_path, next_day, 20, transport=transport, now=lambda: current_time)

    invoice_reads = sorted(path for path in calls if path.endswith('/instrumentocobranca'))
    assert invoice_reads == [
        '/api/pncp/v1/orgaos/00396895000125/contratos/2026/1382/instrumentocobranca',
        '/api/pncp/v1/orgaos/33781055000135/contratos/2026/6899/instrumentocobranca',
    ]
    assert result['gaps']['unread_events'] == []
    assert not any('33781055000135' in path and path.endswith('/historico') for path in calls)
    print('Category 15, one current and one historical contract:', invoice_reads)


def test_published_archive_gains_tables_and_billed_price(tmp_path, captures):
    """PNR-133 and the upgrade direction: old data stays usable; billed price retains its own provenance."""
    previous = DAY - timedelta(days=1)
    historic_read = datetime(2026, 12, 25, 15, tzinfo=UTC)
    publish(tmp_path, previous, observation(captures, 'k4_contrato', 'contract', historic_read))
    with archive(tmp_path, read_only=False) as db:
        admit(db, (BILLED, UFMS, EMPTY_ATA))
        db.execute('DROP TABLE lake.invoice; DROP TABLE lake.price_record_party')
    publish(tmp_path, DAY, observation(captures, 'k4_contrato', 'contract', NOW))
    with archive(tmp_path, read_only=False) as db:
        db.execute('DROP TABLE lake.invoice; DROP TABLE lake.price_record_party')
    before = [r['campo'] for r in get(tmp_path, BILLED, 'price')['dados']]
    assert [r['tipo'] for r in before] == ['contratado']
    append_day = DAY + timedelta(days=1)
    publish(tmp_path, append_day, observation(captures, 'nf_F_03', 'contract_invoices', NOW + timedelta(days=1)),
            observation(captures, 'a32', 'price_record_parties', NOW + timedelta(days=1, seconds=1)),
            observation(captures, 'a01', 'price_record_parties', NOW + timedelta(days=1, seconds=2)))
    prices = get(tmp_path, BILLED, 'price')['dados']
    billed, contracted = prices
    line = billed['campo']
    assert (line['tipo'], line['valorUnitario'], line['valorTotal'], line['unidadeMedida'], line['quantidade'], line['dataPreco']) == (
        'cobrado', 9333, 9333, 'CX', 1, '2026-12-10')
    assert (line['numeroItem'], line['numeroProduto'], line['descricaoProdutoServico']) == (
        None, '1', 'KIT ELISA INFLUENZA MULTI COMPETITIVO - 5P')
    assert contracted['campo'] == before[0]
    with archive(tmp_path) as db:
        assert db.execute('SELECT list_transform(days, d -> d::VARCHAR) FROM lake.archive').fetchone()[0] == [
            '2026-12-25', '2026-12-26', '2026-12-27']
        assert db.execute('SELECT tipoInstrumentoCobranca_id, situacaoItensNotaFiscal FROM lake.invoice').fetchall() == [(1, 'informados')]
        groups = db.execute('''SELECT purchase, count(*), count(DISTINCT unidade_localidade_nomeMunicipio)
                               FROM lake.price_record_party GROUP BY ALL''').fetchall()
        assert groups == [(UFMS, 13, 10)]
        assert db.execute('''SELECT orgao_cnpj, unidade_codigo, tipoParteEnvolvida_nome FROM lake.price_record_party
                             WHERE unidade_localidade_nomeMunicipio = 'Rio de Janeiro' ''').fetchall() == [
                                 ('00394544000185', '250103', 'Não Participante')]
    print('Published archive:', previous, 'through', append_day, 'with the original contract price and a new billed price')
    print('Billed price:', json.dumps(line, ensure_ascii=False))
    print('Typed ata parties (purchase, rows, cities):', groups, '; captured 204 left no rows')


@pytest.mark.parametrize(('name', 'is_html'), [('nf_F_00', False), ('nf_E_02', False), ('nf_F2_06', True)])
def test_unreported_items_keep_the_source_without_a_price(tmp_path, captures, name, is_html):
    """PNR-133: missing, empty and HTML NFe bodies are not zero-valued products."""
    from edital_aberto.model import empty_entity, shaped, views

    raw = next(row for row in json.loads(captures[name][2]) if (
        (row['jsonResponseNFe'] or '').startswith('<!DOCTYPE') if is_html else
        row['jsonResponseNFe'] is None if name == 'nf_E_02' else True))
    with duckdb.connect() as db:
        db.execute('CREATE TABLE answers (kind VARCHAR, purchase VARCHAR, entity VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, data VARCHAR)')
        db.execute("INSERT INTO answers VALUES ('invoice', NULL, ?, ?, ?, ?)",
                   [str(raw['sequencialInstrumentoCobranca']), captures[name][0], NOW, json.dumps(raw)])
        db.execute(f'CREATE VIEW invoice AS {shaped("invoice", "answers")}')
        assert db.execute('SELECT jsonResponseNFe, situacaoItensNotaFiscal, itensNotaFiscal FROM invoice').fetchone() == (
            raw['jsonResponseNFe'], 'não informados', None)
        for kind in ('item', 'result', 'contract', 'amendment'):
            db.execute(f'CREATE VIEW {kind} AS {empty_entity(kind)}')
        db.execute(views())
        assert db.execute("SELECT quantidade, valorUnitario FROM price WHERE tipo = 'cobrado'").fetchall() == []
    print(name, 'kept exactly, items not reported, no billed row')


def test_ata_parties_replace_only_on_a_complete_read(tmp_path, captures):
    """PNR-133: replay real UFMS rows in two pages; a missing page retains the earlier answer."""
    route = 'price_record_parties'
    original = observation(captures, 'a32', route, NOW)
    publish(tmp_path, DAY - timedelta(days=1), original)
    with archive(tmp_path, read_only=False) as db:
        admit(db, (UFMS,))
    publish(tmp_path, DAY, original)
    before = get(tmp_path, UFMS, 'price_record_party')['dados']
    url, _, body = captures['a32']
    full = json.loads(body)
    size = 10

    def page(number, when):
        return (route, f'{url.split("?")[0]}?pagina={number}&tamanhoPagina={size}', when, 200,
                json.dumps(full | dict(data=full['data'][(number - 1) * size:number * size],
                                       totalPaginas=2, numeroPagina=number, paginasRestantes=2 - number)).encode())

    tomorrow = NOW + timedelta(days=1)
    publish(tmp_path, DAY + timedelta(days=1), page(1, tomorrow))
    incomplete = get(tmp_path, UFMS, 'price_record_party')
    assert incomplete['dados'] == before
    assert [gap['tabela'] for gap in incomplete['lacunas']] == ['price_record_party']

    following = tomorrow + timedelta(days=1)
    publish(tmp_path, DAY + timedelta(days=2), page(1, following), page(2, following + timedelta(seconds=1)))
    complete = get(tmp_path, UFMS, 'price_record_party')
    assert sorted(json.dumps(row['campo'], sort_keys=True) for row in complete['dados']) == sorted(
        json.dumps(row['campo'], sort_keys=True) for row in before)
    assert not complete['lacunas']

    publish(tmp_path, DAY + timedelta(days=3), (route, url, following + timedelta(days=1), *captures['a01'][1:]))
    assert get(tmp_path, UFMS, 'price_record_party')['dados'] == []
    print('UFMS replay:', len(before), 'rows retained after a missing page and republished across two pages; 204 then cleared them')
