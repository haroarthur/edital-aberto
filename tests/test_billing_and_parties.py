"""Invoices and ata parties: replay the captured PNCP answers through collection and the published tables."""
import base64
import gzip
import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import duckdb
import pytest

from edital_aberto import collect as collection
from edital_aberto import collection_record as record
from edital_aberto.mcp.service import Reader
from edital_aberto.pncp import endpoints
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
HISTORICAL_CONTRACT = '33781055000135-2-006899/2026'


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


def saved_notice(folder, captures):
    """An archive from before invoices were collected, with a contract history that already cites category 15."""
    historic_read = datetime(2026, 12, 25, 15, tzinfo=UTC)
    publish(folder, DAY - timedelta(days=1), observation(captures, 'k_f10', 'contract', historic_read))
    with archive(folder, read_only=False) as db:
        admit(db, (BILLED, HISTORICAL))
    publish(folder, DAY, observation(captures, 'k_f10', 'contract', historic_read),
            observation(captures, 'h_f10', 'contract_history', historic_read + timedelta(seconds=1)))


def quiet_state(folder, pending):
    """Every list is closed and compared, so a run reads only what is pending."""
    state = collection.new_state(DAY)
    state.update(closed=dict.fromkeys([f'updates:{m}' for m in collection.MODALITIES] + list(collection.LINKED_SCOPES),
                                      str(DAY + timedelta(days=1))),
                 month={'month': '2026-12-01', 'done': True}, open={'checked': (NOW + timedelta(days=1)).date().isoformat()},
                 pending=pending)
    record.save_state(folder / 'state.json', state)


def run(folder, captures, *names):
    """One collection over the captured answers, an empty answer for every other address. Returns the paths asked for."""
    urls = {urlsplit(captures[name][0]).path: captures[name][1:] for name in names}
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

    result = collection.collect(folder, DAY + timedelta(days=1), 20, transport=transport, now=lambda: current_time)
    return calls, result


def test_category_15_reads_new_and_already_archived_contracts_once(tmp_path, captures):
    """One call for an invoice notice; saved histories also trigger it without a new list entry."""
    saved_notice(tmp_path, captures)
    current = json.loads(captures['k4_contrato'][2])['numeroControlePNCP']
    quiet_state(tmp_path, {current: dict(since=NOW.isoformat(), after='', deadline='', parts={'contract_history': [0, None]})})
    calls, result = run(tmp_path, captures, 'h_k1', 'nf_F_03', 'nf_F_10')
    calls += run(tmp_path, captures, 'h_k1', 'nf_F_03', 'nf_F_10')[0]

    invoice_reads = sorted(path for path in calls if path.endswith('/instrumentocobranca'))
    assert invoice_reads == [
        '/api/pncp/v1/orgaos/00396895000125/contratos/2026/1382/instrumentocobranca',
        '/api/pncp/v1/orgaos/33781055000135/contratos/2026/6899/instrumentocobranca',
    ]
    assert result['gaps']['unread_events'] == []
    assert not any('33781055000135' in path and path.endswith('/historico') for path in calls)
    print('Category 15, one current and one historical contract:', invoice_reads)


@pytest.mark.parametrize('state_lost', [False, True])
@pytest.mark.parametrize('deleted', [False, True])
def test_a_saved_notice_asks_for_invoices_unless_the_contract_was_deleted(tmp_path, captures, deleted, state_lost):
    """specs/collection.md: a saved history asks for the invoices, even after the state is lost, but nothing
    more is read of a deleted contract."""
    saved_notice(tmp_path, captures)
    if deleted:
        # PNCP answers 404 at the address of a contract it removed.
        url = captures['k_f10'][0]
        publish(tmp_path, DAY + timedelta(days=1), ('contract', url, NOW, 404, b''))
    if not state_lost:
        quiet_state(tmp_path, {})
    calls, _ = run(tmp_path, captures, 'nf_F_10')
    invoices = urlsplit(captures['nf_F_10'][0]).path
    assert [path for path in calls if path.endswith('/instrumentocobranca')] == ([] if deleted else [invoices])


def test_a_saved_notice_leaves_a_pending_history_at_the_day_it_was_read(tmp_path, captures):
    """The invoices of a saved history cost one call; they do not make a history already pending ask for
    documents and commitments it brought before."""
    saved_notice(tmp_path, captures)
    # Every event of the captured history is older than this day, so reading it again asks for no part.
    quiet_state(tmp_path, {HISTORICAL_CONTRACT: dict(since=NOW.isoformat(), after='2026-12-25', deadline='',
                                                     parts={'contract_history': [0, None]})})
    calls, _ = run(tmp_path, captures, 'h_f10', 'nf_F_10')
    assert sorted(calls) == [urlsplit(captures[name][0]).path for name in ('h_f10', 'nf_F_10')]


def test_published_archive_gains_tables_and_billed_price(tmp_path, captures):
    """The upgrade direction: old data stays usable; billed price retains its own provenance."""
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
    # A reader can ask fields what each column of a note's line holds.
    reader = Reader(tmp_path / 'public', 'BR', now=lambda: NOW)
    # The join brings the view's columns even when no open tender has a line.
    columns_of_a_line = 'SELECT invoice_item.* FROM (SELECT 1) AS one LEFT JOIN invoice_item ON true'
    shown = set(reader.ask('query', dict(sql=columns_of_a_line))['linhas'][0])
    explained = {row['column'] for row in reader.ask('fields', dict(entity='invoice_item'))['resultados']}
    assert shown - explained == {'purchase', 'entity', 'url', 'seen_at', 'data'}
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
    """Missing, empty and HTML NFe bodies are not zero-valued products."""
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
    """Replay real UFMS rows in two pages; a missing page retains the earlier answer."""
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


@pytest.mark.parametrize(('second_total', 'read'), [(13, True), (12, False)])
def test_a_party_total_that_changes_between_pages_is_asked_again(tmp_path, captures, monkeypatch, second_total, read):
    """The tables refuse to join pages that report different totals, so the collector must keep the ata pending."""
    # The captured ata has 13 parties and PNCP pages them by 50; pages of 10 make the same rows take two.
    small = replace(endpoints.PRICE_RECORD_PARTIES, pagination=replace(endpoints.PRICE_RECORD_PARTIES.pagination, page_size=10))
    monkeypatch.setattr(endpoints, 'PRICE_RECORD_PARTIES', small)
    monkeypatch.setitem(endpoints.REGISTRY, small.name, small)
    ata = f'{UFMS}-000001'
    quiet_state(tmp_path, {ata: dict(since=NOW.isoformat(), after='', deadline='', parts={small.name: [0, None]})})
    rows = json.loads(captures['a32'][2])['data']

    def transport(url, params, *, on_attempt, **_):
        page = params['pagina']
        total = 13 if page == 1 else second_total  # one party removed between the two readings
        body = json.dumps(dict(data=rows[(page - 1) * 10:min(page * 10, total)], totalRegistros=total, totalPaginas=2,
                               numeroPagina=page, paginasRestantes=2 - page)).encode()
        on_attempt(request_url(url, params), 200, {}, body, None)
        return 200, {}, body

    collection.collect(tmp_path, DAY + timedelta(days=1), 20, transport=transport,
                       now=lambda: NOW + timedelta(days=1))
    pending = json.loads((tmp_path / 'state.json').read_text())['pending']
    assert pending.get(ata, {}).get('parts', {}).get(small.name, [None])[0] == (None if read else 1)
