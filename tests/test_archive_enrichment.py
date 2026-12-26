"""Approved payload work: materialize real PNCP fields without changing the raw record."""
import json
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import duckdb

from edital_aberto import collection_record as record
from edital_aberto.collect import Collector
from edital_aberto.mcp.service import Reader
from edital_aberto.pncp import endpoints as e
from edital_aberto.tables import registries
from edital_aberto.tables.__main__ import build, projected
from edital_aberto.tables.archive import attach_lake, load_extensions

FIXTURES = Path(__file__).parent / 'fixtures' / 'pncp'
BOQUIM = Path(__file__).parents[1] / 'examples' / 'sergipe' / 'captures' / 'boquim'
EXAMPLES = FIXTURES / 'entities' / '11270608000152-2026-7'
CONTROL = '11270608000152-1-000007/2026'
FOOD = '00918900000112-1-000001/2027'
START = date(2026, 12, 22)
READ = datetime(2026, 12, 23, 3, tzinfo=UTC)


def read(path):
    return json.loads(path.read_bytes())


def observation(route, capture, at=READ):
    body = capture['body'].encode() if 'body' in capture else json.dumps(capture['data']).encode()
    return route, capture['_url'], at, capture['_status'], body


def close_day(root, day, answers):
    with record.staging(root) as staged:
        (staged / 'capture.jsonl').write_bytes(b''.join(map(record.encode, answers)))
    return record.join_day(root, day)


def query(root, statement):
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, root, read_only=True)
        return db.execute(statement).fetchall()


def test_ata_detail_materializes_the_nine_fields_in_a_published_tender(tmp_path):
    public = tmp_path / 'public'
    first = close_day(tmp_path, START, [observation('procurement', read(BOQUIM / 'procurement.json'))])
    build(public, [first], compact=False)
    detail = observation('price_record', read(BOQUIM / 'price_record_1.json'), READ + timedelta(days=1))
    second = close_day(tmp_path, START + timedelta(days=1), [detail])
    build(public, [second], compact=False)
    assert query(public, '''SELECT purchase, unidadeOrgao_codigoIbge, unidadeOrgao_municipioNome, unidadeOrgao_ufSigla,
        unidadeOrgao_ufNome, orgaoEntidade_esferaId, orgaoEntidade_poderId, modalidadeNome,
        informacaoComplementarCompra, sequencialAta, url FROM lake.price_record''') == [
        (CONTROL, '2800670', 'Boquim', 'SE', 'Sergipe', 'M', 'E', 'Pregão - Eletrônico', '', 1,
         'https://pncp.gov.br/api/pncp/v1/orgaos/11270608000152/compras/2026/7/atas/1')]


def test_purchase_marks_deductions_only_after_a_whole_item_list(tmp_path):
    public = tmp_path / 'public'
    saved = read(FIXTURES / 'live' / 'school-food.json')
    page = observation('items', saved['items'], READ + timedelta(minutes=1))
    partial = (page[0], page[1].replace('tamanhoPagina=500', 'tamanhoPagina=4'), *page[2:])
    first = close_day(tmp_path, START, [observation('updates', saved['updates']), partial])
    build(public, [first], compact=False)
    assert query(public, 'SELECT existeResultado, orcamentoSigilosoCodigo, deducoes FROM lake.purchase') == [(None, None, None)]

    second = close_day(tmp_path, START + timedelta(days=1), [(*page[:2], page[2] + timedelta(days=1), *page[3:])])
    build(public, [second], compact=False)
    rows = query(public, '''SELECT existeResultado, orcamentoSigilosoCodigo, orcamentoSigilosoDescricao,
        deducoes, data->>'existeResultado', data->>'orcamentoSigilosoCodigo' FROM lake.purchase''')
    assert len(rows) == 1
    result, budget, label, source, raw_result, raw_budget = rows[0]
    deductions = dict(existeResultado=False, orcamentoSigilosoCodigo=1, orcamentoSigilosoDescricao='Compra sem sigilo')
    assert (result, budget, label, json.loads(source), raw_result, raw_budget) == (False, 1, 'Compra sem sigilo', deductions, None, None)
    answer = Reader(str(public), 'BR', lambda: READ + timedelta(days=1)).ask('get_tender', dict(control=FOOD))
    purchase = next(row['campo'] for row in answer['dados'] if row['tabela'] == 'purchase')
    assert purchase['deducoes'] == deductions and purchase['existeResultado'] is False
    assert query(public, 'SELECT DISTINCT urlImagem FROM lake.item') == [(None,)]


def test_catalogue_only_reads_referenced_profiles_and_publishes_all_lists(tmp_path):
    public = tmp_path / 'public'
    first = close_day(tmp_path, START, [observation('procurement', read(BOQUIM / 'procurement.json'))])
    build(public, [first], compact=False)
    domains = dict(zip((route.name for route in e.DOMAIN_LISTS), (
        'procurement-methods', 'bidding-modes', 'budget-sources', 'award-criteria', 'catalogs', 'company-sizes',
        'contract-types', 'document-types', 'legal-bases', 'legal-forms', 'notice-types', 'party-types',
        'procurement-item-result-statuses', 'procurement-plan-item-categories', 'countries'), strict=True))
    answers = {route.path: (200, (FIXTURES / 'domains' / f'{domains[route.name]}.json').read_bytes())
               for route in e.DOMAIN_LISTS}
    for filename in ('organization', 'unit'):
        capture = read(EXAMPLES / f'{filename}.json')
        answers[urlsplit(capture['_url']).path.split('/v1')[1]] = (200, json.dumps(capture['data']).encode())
    calls = []

    def transport(url, params, *, on_attempt, **_):
        path = urlsplit(url).path.split('/v1')[1]
        calls.append(path)
        status, body = answers[path]
        on_attempt(url, status, {}, body, None)
        return status, {}, body

    day = START + timedelta(days=1)
    collector = Collector(tmp_path, day, 60, transport, lambda: READ + timedelta(days=1), public)
    with BytesIO() as tape:
        collector.log = tape
        collector.work_registries()
        collector.work_registries()
        captured = list(map(record.decode, tape.getvalue().splitlines()))
    assert len(calls) == 17 and set(calls) == set(answers)
    second = close_day(tmp_path, day, captured)
    build(public, [second], compact=False)
    assert query(public, 'SELECT cnpj, codigoNaturezaJuridica FROM lake.organization') == [('11270608000152', '1333')]
    assert query(public, 'SELECT orgao_cnpj, codigoUnidade, municipio_nome, municipio_uf_siglaUF FROM lake.unit') == [
        ('11270608000152', '616', 'Boquim', 'SE')]
    assert query(public, 'SELECT orgaoEntidade_cnpj, unidadeOrgao_municipioNome FROM lake.purchase') == [('11270608000152', 'Boquim')]
    assert query(public, 'SELECT count(DISTINCT route) FROM lake.domain_code') == [(15,)]
    assert query(public, "SELECT nome, codigoPaisBcb FROM lake.domain_code WHERE route = 'countries' AND id = 'ABW'") == [('Aruba', 655)]


def test_contract_projection_joins_the_type_list_without_altering_the_daily_payload(tmp_path):
    route = e.REGISTRY['contract_types']
    type_list = ('contract_types', route.url(), READ, 200, (FIXTURES / 'domains' / 'contract-types.json').read_bytes())
    path = close_day(tmp_path, START, [type_list])
    contract = (FIXTURES / 'collection' / 'enrichment-contract.json').read_text()
    with duckdb.connect() as db:
        db.execute('CREATE TABLE domain_code (route VARCHAR, entity VARCHAR, data VARCHAR, descricao VARCHAR, statusAtivo BOOLEAN)')
        db.execute("ATTACH ':memory:' AS lake")
        db.execute('CREATE TABLE lake.domain_code AS FROM domain_code')
        registries.prepare(db, path)
        db.execute('''CREATE TABLE real_contract AS SELECT 'contract' AS kind,
            data->>'numeroControlePncpCompra' AS purchase, data->>'numeroControlePNCP' AS entity, ? AS url,
            ?::TIMESTAMPTZ AS seen_at, DATE '2026-05-04' AS part_date, data FROM (SELECT ? AS data)''',
            ['https://pncp.gov.br/api/consulta/v1/contratos/atualizacao', READ, contract])
        assert db.execute(f'''SELECT tipoContrato_descricao, tipoContrato_statusAtivo, data->>'$.tipoContrato.descricao',
            codigoPaisFornecedorSubContratado FROM ({projected(db, 'contract', 'real_contract')})''').fetchall() == [
            ('Instrumento formal que estabelece o vínculo jurídico inicial entre a Administração Pública e o contratado, '
             'definindo direitos, obrigações, prazos e condições de execução.', True, None, None)]
