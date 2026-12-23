"""PNCP daily tables and the structured MCP acceptance on recorded answers."""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from sqlite3 import connect
from zoneinfo import ZoneInfo

import duckdb
import pytest

from edital_aberto.mcp.service import Catalog
from edital_aberto.pipeline.run import rebuild
from edital_aberto.tables.__main__ import build
from scripts.replay_tables import prepare

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'tests/fixtures/pncp/live'
SERGIPE = LIVE / 'sergipe-five.jsonl'
BOQUIM = '11270608000152-1-000007/2026'
RECIFE = '11294386000108-1-000206/2026'


@pytest.fixture(scope='module')
def replay(tmp_path_factory):
    root = tmp_path_factory.mktemp('mcp')
    [first] = prepare(SERGIPE, root)
    second = root / 'responses/2026/12/22.parquet'
    with duckdb.connect() as db:
        db.execute('CREATE TABLE responses (route VARCHAR, url VARCHAR, seen_at TIMESTAMPTZ, status INTEGER, body BLOB)')
        for name in ('pe-open-update.json', 'mixed-update.json'):
            capture = json.loads((LIVE / name).read_bytes())
            seen = datetime.fromisoformat(capture['_seen_at']).replace(tzinfo=ZoneInfo('America/Sao_Paulo'))
            db.execute('INSERT INTO responses VALUES (?, ?, ?, ?, ?)',
                       ['updates', capture['_url'], seen, capture['_status'], capture['body'].encode()])
        db.execute('COPY responses TO ?', [str(second)])
    incremental = root / 'incremental'
    build(incremental, [first])
    held = first.with_suffix('.held')
    first.rename(held)
    try:
        build(incremental, [second])
    finally:
        held.rename(first)
    return root, first, second, incremental


def test_daily_tables_without_prior_responses_equal_full_rebuild_and_current_counts(replay):
    """Approved daily tables: an earlier day's input is absent during append."""
    root, first, second, incremental = replay
    rebuilt = root / 'rebuilt'
    build(rebuilt, [first, second])
    for area in ('daily', 'public'):
        one, two = incremental / area, rebuilt / area
        paths = {x.relative_to(one) for x in one.rglob('*.parquet')}
        assert paths == {x.relative_to(two) for x in two.rglob('*.parquet')}
        with duckdb.connect() as db:
            for path in paths:
                assert db.execute('SELECT * REPLACE (seen_at::VARCHAR AS seen_at) FROM read_parquet(?)', [str(one / path)]).fetchall() == db.execute(
                    'SELECT * REPLACE (seen_at::VARCHAR AS seen_at) FROM read_parquet(?)', [str(two / path)]).fetchall(), path
    legacy = root / 'legacy.sqlite3'
    rebuild(SERGIPE, legacy, fixture=True)
    mapping = dict(purchase='procurement', item='item', result='item_result', document='document', event='event',
                   contract='contract', price_record='price_record', amendment='contract_amendment')
    with connect(legacy) as old, duckdb.connect() as new:
        for kind, legacy_table in mapping.items():
            expected = old.execute(f'SELECT count(*) FROM current_{legacy_table}').fetchone()[0]
            actual = new.execute('SELECT count(*) FROM read_parquet(?)',
                                 [str(incremental / 'daily' / '2026-12-19' / f'{kind}.parquet')]).fetchone()[0]
            assert actual == expected, kind
        assert new.execute('SELECT purchase FROM read_parquet(?) ORDER BY purchase',
                           [str(incremental / 'daily/2026-12-22/purchase.parquet')]).fetchall() == [
            ('06928790000156-1-000051/2026',), (RECIFE,)]


def call(identifier, name, **arguments):
    return dict(jsonrpc='2.0', id=identifier, method='tools/call', params=dict(name=name, arguments=arguments))


def test_recorded_mcp_contract_uses_one_state_and_cites_older_tender(replay):
    """Approved install reach and four structured stdio tools on real PNCP data."""
    _, _, _, incremental = replay
    public = incremental / 'public'
    (public / 'open' / 'SE.parquet').unlink()
    messages = [dict(jsonrpc='2.0', id=1, method='initialize', params={'protocolVersion': '2025-06-18'}),
                dict(jsonrpc='2.0', method='notifications/initialized'),
                dict(jsonrpc='2.0', id=2, method='tools/list'),
                call(3, 'search', words='utensílios cozinha', uf='PE', valor_maximo=254000),
                call(4, 'get_tender', control=BOQUIM),
                call(5, 'list_changes', since='2026-12-22'),
                call(6, 'query', sql="SELECT purchase, json_extract(data, '$.valorTotalEstimado') AS valor FROM purchase"),
                call(7, 'query', sql='PRAGMA database_list')]
    payload = '\n'.join(map(json.dumps, messages)) + '\n'
    result = subprocess.run([sys.executable, '-m', 'edital_aberto.mcp', '--data', str(public), '--states', 'PE'],
                            input=payload, encoding='utf-8', capture_output=True, timeout=20, check=True)
    answers = {r['id']: r['result'] for line in result.stdout.splitlines() if (r := json.loads(line))}
    assert list(answers) == [1, 2, 3, 4, 5, 6, 7]
    assert answers[1]['protocolVersion'] == '2025-06-18'
    assert {tool['name'] for tool in answers[2]['tools']} == {'search', 'get_tender', 'list_changes', 'query'}
    [hit] = answers[3]['structuredContent']['resultados']
    assert hit['numeroControlePNCP'] == RECIFE
    assert hit['enderecoPNCP'] == 'https://pncp.gov.br/app/editais/11294386000108/2026/206'
    assert hit['ultima_verificacao'].startswith('2026-12-23 04:09:18')
    assert hit['lacunas'] == []
    tender = answers[4]['structuredContent']
    assert tender['numeroControlePNCP'] == BOQUIM
    assert tender['enderecoPNCP'] == 'https://pncp.gov.br/app/editais/11270608000152/2026/7'
    assert any('fornecimento de medicamentos' in row['campo']['objetoCompra']
               for row in tender['dados'] if row['tabela'] == 'purchase')
    [change] = answers[5]['structuredContent']['resultados']
    assert change['numeroControlePNCP'] == RECIFE and change['dados'][0]['antes'] is None
    [sql_row] = answers[6]['structuredContent']['resultados']
    assert sql_row['dados'] == {'purchase': RECIFE, 'valor': 253644.9}
    assert answers[7]['isError'] is True


def test_catalog_accepts_windows_absolute_folder_and_requires_https_for_urls():
    """Desktop package acceptance: drive letters are paths, but URLs require HTTPS."""
    folder = r'C:\Users\Public\Edital Aberto\derived\public'
    local = Catalog(folder, ['SE'])
    assert local.source == folder and not local.remote
    assert Catalog('https://example.org/derived/public', ['SE']).remote
    for address in ('http://example.org/derived/public', 'ftp://example.org/derived/public', 'file:/derived/public'):
        with pytest.raises(ValueError, match='HTTPS'):
            Catalog(address, ['SE'])
