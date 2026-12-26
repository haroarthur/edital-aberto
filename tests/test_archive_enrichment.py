"""The fields the daily lists leave empty, and the registries, from real PNCP answers to the built archive (task goal)."""
import json
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

import duckdb

from edital_aberto import collect as collection
from edital_aberto import collection_record as record
from edital_aberto.pncp import endpoints as e
from edital_aberto.tables.__main__ import build
from edital_aberto.tables.archive import attach_lake, load_extensions

from test_collect import (ATA_UPDATES, DAY, EVE, ORIGIN, READ, Pncp, address, at_rest, captures,  # noqa: F401
                          listed, run, tables, told)
from test_structured_mcp import LIVE, reader

FIXTURES = Path(__file__).parent / 'fixtures' / 'pncp'
BOQUIM = Path(__file__).parents[1] / 'examples' / 'sergipe' / 'captures' / 'boquim'
# What the code at 96f8aa5 published, without these columns, from the captured ata, purchase and contract.
PUBLISHED = Path(__file__).parent / 'fixtures' / 'published' / '96f8aa5.zip'
NEXT = DAY + timedelta(days=1)


def saved(path, part=None):
    value = json.loads(path.read_bytes())
    return value[part] if part else value


def listed_rows(part):
    return json.loads(saved(LIVE / 'ata-list.json', part)['body'])['data']


def query(folder, statement):
    with duckdb.connect() as db:
        load_extensions(db)
        attach_lake(db, folder / 'public', alias='lake', read_only=True)
        return db.execute(statement).fetchall()


def publish_day(folder, day):
    build(folder / 'public', [record.join_day(folder, day)])


def ata_world(tmp_path, captures, page_status=200):
    """A tender of the archive, and the ata PNCP's list of the day shows for it, with its own page and history."""
    [tender], [ata] = listed_rows('tender'), listed_rows('atas')
    control = ata['numeroControlePNCPAta']
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    tables(tmp_path, *told([tender]), day=EVE)
    pncp.show(ATA_UPDATES, [ata])
    for part, key in (('', 'page'), ('historico?pagina=1&tamanhoPagina=500', 'history')):
        capture = saved(LIVE / 'ata-page.json', key)
        pncp.answers[address(control, part)] = capture['_status'], capture['body'].encode()
    pncp.answers[address(control)] = page_status, pncp.answers[address(control)][1]
    return pncp, control, ata


def pages_asked(pncp, control):
    page = address(control).removeprefix('/api/pncp/v1/')
    return [path for path in pncp.paths(details=True) if path == page]


def test_an_ata_page_read_later_fills_the_nine_fields_and_keeps_the_list_record(tmp_path, captures):
    """Task goal, item 1: the daily list leaves these nine fields empty; the ata's own page fills them when it changes."""
    pncp, control, ata = ata_world(tmp_path, captures, page_status=500)
    run(tmp_path, pncp)
    publish_day(tmp_path, DAY)
    assert query(tmp_path, 'SELECT modalidadeNome, sequencialAta FROM lake.price_record') == [(None, None)]

    pncp.show(ATA_UPDATES, [])
    pncp.answers[address(control)] = 200, saved(LIVE / 'ata-page.json', 'page')['body'].encode()
    pncp.now += timedelta(days=1)
    run(tmp_path, pncp, day=NEXT)
    publish_day(tmp_path, NEXT)

    assert query(tmp_path, '''SELECT unidadeOrgao_codigoIbge, unidadeOrgao_municipioNome, unidadeOrgao_ufSigla,
        unidadeOrgao_ufNome, orgaoEntidade_esferaId, orgaoEntidade_poderId, modalidadeNome,
        informacaoComplementarCompra, sequencialAta FROM lake.price_record''') == [
        ('4101705', 'Araruna', 'PR', 'Paraná', 'M', 'N', 'Pregão - Eletrônico', None, 1)]
    # What only the list said stays, and the stored record is still the list's row.
    [(stored, url)] = query(tmp_path, 'SELECT data::VARCHAR, url FROM lake.price_record')
    assert json.loads(stored) == ata and '/atas/atualizacao' in url
    assert query(tmp_path, f"SELECT count(*) FROM lake.changes WHERE kind = 'price_record' AND day = DATE '{NEXT}'") == [(0,)]
    [row] = reader(tmp_path / 'public').ask('get_tender', dict(control=ata['numeroControlePNCPCompra'],
                                                               tabela='price_record'))['dados']
    assert (row['campo']['unidadeOrgao']['municipioNome'], row['campo']['modalidadeNome'], row['campo']['dataVigenciaFim']) == (
        'Araruna', 'Pregão - Eletrônico', '2027-06-22')


def test_an_unchanged_ata_is_not_read_again(tmp_path, captures):
    """Task goal, item 1: read the ata's own page when the ata changes."""
    pncp, control, _ = ata_world(tmp_path, captures)
    run(tmp_path, pncp)
    assert pages_asked(pncp, control) == ['orgaos/75359760000199/compras/2026/142/atas/1']
    publish_day(tmp_path, DAY)
    pncp.calls.clear()
    pncp.now += timedelta(days=1)
    run(tmp_path, pncp, day=NEXT)
    assert pages_asked(pncp, control) == []


def test_an_ata_whose_page_pncp_no_longer_serves_stays(tmp_path, captures):
    """Task goal, item 1: the page only completes what the list said, so its 404 neither removes the ata nor leaves a gap."""
    pncp, control, ata = ata_world(tmp_path, captures, page_status=500)
    run(tmp_path, pncp)
    publish_day(tmp_path, DAY)
    pncp.show(ATA_UPDATES, [])
    pncp.answers[address(control)] = 404, pncp.answers[address(control)][1]
    pncp.now += timedelta(days=1)
    run(tmp_path, pncp, day=NEXT)
    publish_day(tmp_path, NEXT)
    assert query(tmp_path, f"SELECT gone_by FROM lake.records WHERE control = '{control}'") == [(None,)]
    assert query(tmp_path, f"SELECT has_gap FROM lake.records WHERE control = '{ata['numeroControlePNCPCompra']}'") == [(False,)]


def test_an_item_that_says_it_has_a_picture_keeps_the_address_of_its_image_list(tmp_path):
    """Task goal, item 5: the address kept is the one PNCP answered with the pictures of a real item that says it has one."""
    real = saved(LIVE / 'item-image.json')
    _, page = listed([real['row']], 1, 1, 50)
    tables(tmp_path, ('open_proposals', f'{ORIGIN}/api/consulta/v1/contratacoes/proposta', READ, 200, page),
           ('items', real['items']['_url'], READ + timedelta(minutes=1), 200, real['items']['body'].encode()), day=DAY)
    [(address_kept,)] = query(tmp_path, 'SELECT urlImagem FROM lake.item WHERE numeroItem = 1')
    assert address_kept == real['images']['_url']


def test_a_purchase_marks_what_its_items_tell_only_after_the_whole_item_list(tmp_path):
    """Task goal, item 3: existeResultado and the budget secrecy are deduced from stored items and marked as deduced."""
    saved_day = saved(LIVE / 'school-food.json')
    tender = json.loads(saved_day['updates']['body'])['data'][0]
    items = saved_day['items']
    partial = items['_url'].replace('tamanhoPagina=500', 'tamanhoPagina=4')
    tables(tmp_path, ('updates', saved_day['updates']['_url'], READ, 200, saved_day['updates']['body'].encode()),
           ('items', partial, READ + timedelta(minutes=1), 200, items['body'].encode()), day=DAY)
    assert query(tmp_path, 'SELECT existeResultado, orcamentoSigilosoCodigo, deducoes FROM lake.purchase') == [(None, None, None)]

    tables(tmp_path, ('items', items['_url'], READ + timedelta(days=1), 200, items['body'].encode()), day=NEXT)
    deduced = dict(existeResultado=False, orcamentoSigilosoCodigo=1, orcamentoSigilosoDescricao='Compra sem sigilo')
    [(result, budget, label, marked, raw_result, raw_budget)] = query(tmp_path, '''SELECT existeResultado,
        orcamentoSigilosoCodigo, orcamentoSigilosoDescricao, deducoes::VARCHAR, data->>'existeResultado',
        data->>'orcamentoSigilosoCodigo' FROM lake.purchase''')
    assert (result, budget, label, json.loads(marked), raw_result, raw_budget) == (False, 1, 'Compra sem sigilo', deduced, None, None)
    answer = reader(tmp_path / 'public', '2026-12-24T09:00').ask('get_tender', dict(control=tender['numeroControlePNCP']))
    purchase = next(row['campo'] for row in answer['dados'] if row['tabela'] == 'purchase')
    assert purchase['deducoes'] == deduced and purchase['existeResultado'] is False
    assert query(tmp_path, 'SELECT DISTINCT urlImagem FROM lake.item') == [(None,)]

    # specs/collection.md: a failed or half read changes nothing already kept.
    for later, url, status, body in ((2, items['_url'], 500, b''), (3, partial, 200, items['body'].encode())):
        tables(tmp_path, ('items', url, READ + timedelta(days=later), status, body), day=DAY + timedelta(days=later))
        [(result, budget, label, marked)] = query(tmp_path, '''SELECT existeResultado, orcamentoSigilosoCodigo,
            orcamentoSigilosoDescricao, deducoes::VARCHAR FROM lake.purchase''')
        assert (result, budget, label, json.loads(marked)) == (False, 1, 'Compra sem sigilo', deduced)

    # specs/mcp.md: a whole list without the rows it had withdraws them, and nothing is left to deduce from.
    tables(tmp_path, ('items', items['_url'], READ + timedelta(days=4), 204, b''), day=DAY + timedelta(days=4))
    assert query(tmp_path, 'SELECT count(*) FROM lake.item') == [(0,)]
    assert query(tmp_path, '''SELECT existeResultado, orcamentoSigilosoCodigo, orcamentoSigilosoDescricao, deducoes
        FROM lake.purchase''') == [(None, None, None, None)]


def test_a_contract_takes_its_type_text_from_the_type_list_whenever_that_is_read(tmp_path, captures):
    """Task goal, item 2: tipoContrato.descricao and statusAtivo come from the list of contract types, with no
    request to the contract's own address."""
    contract = saved(FIXTURES / 'collection' / 'enrichment-contract.json')
    tender = saved(BOQUIM / 'procurement.json')
    control = tender['data']['numeroControlePNCP']
    listed = contract | dict(numeroControlePncpCompra=control)
    tables(tmp_path, ('procurement', tender['_url'], READ, 200, json.dumps(tender['data']).encode()),
           ('contract_updates', f'{ORIGIN}/api/consulta/v1/contratos/atualizacao?pagina=1', READ, 200,
            json.dumps(dict(data=[listed])).encode()), day=DAY)
    assert query(tmp_path, 'SELECT tipoContrato_descricao, tipoContrato_statusAtivo FROM lake.contract') == [(None, None)]

    types = (FIXTURES / 'domains' / 'contract-types.json').read_bytes()
    tables(tmp_path, ('contract_types', e.REGISTRY['contract_types'].url(), READ + timedelta(days=1), 200, types), day=NEXT)
    [(description, active, raw)] = query(tmp_path, '''SELECT tipoContrato_descricao, tipoContrato_statusAtivo,
        data->>'$.tipoContrato.descricao' FROM lake.contract''')
    assert description.startswith('Instrumento formal que estabelece o vínculo jurídico inicial') and active is True and raw is None
    [row] = reader(tmp_path / 'public', '2026-12-24T09:00').ask('get_tender', dict(control=control, tabela='contract'))['dados']
    assert row['campo']['tipoContrato']['descricao'] == description

    # pncp/registries.py: an unreadable list must not replace the stored one, and no PNCP list is empty.
    tables(tmp_path, ('contract_types', e.REGISTRY['contract_types'].url(), READ + timedelta(days=2), 200, b'[]'),
           day=DAY + timedelta(days=2))
    assert query(tmp_path, 'SELECT tipoContrato_descricao, tipoContrato_statusAtivo FROM lake.contract') == [(description, True)]
    assert query(tmp_path, "SELECT count(*) FROM lake.domain_code WHERE route = 'contract_types'") == [(len(json.loads(types)),)]


def test_a_long_queue_does_not_keep_the_code_lists_waiting(tmp_path, captures):
    """Task goal, items 2 and 4: a queue that outlasts the run does not leave the code lists unread, and a list that
    comes empty is asked for again."""
    pncp, _, _ = ata_world(tmp_path, captures)
    pncp.answers[urlsplit(e.REGISTRY['contract_types'].url()).path] = 200, b'[]'

    def out_of_time(path):
        if '/atas/' in path:
            raise collection.TimeBudget

    pncp.stop = out_of_time
    for _ in range(2):
        pncp.calls.clear()
        assert run(tmp_path, pncp)['stop'] == 'time_budget'
        assert 'tipos-contratos' in pncp.paths()
        pncp.now += timedelta(hours=1)


def test_registries_are_read_once_for_the_bodies_of_the_archive_and_every_list_is_kept(tmp_path, captures):
    """Task goal, item 4: the 14 domain lists, the countries, and the agencies and units the archive names, in their own
    tables."""
    tender = saved(BOQUIM / 'procurement.json')
    pncp = Pncp(captures)
    at_rest(tmp_path, pncp)
    tables(tmp_path, ('procurement', tender['_url'], READ, 200, json.dumps(tender['data']).encode()), day=EVE)
    names = dict(zip((route.name for route in e.DOMAIN_LISTS), (
        'procurement-methods', 'bidding-modes', 'budget-sources', 'award-criteria', 'catalogs', 'company-sizes',
        'contract-types', 'document-types', 'legal-bases', 'legal-forms', 'notice-types', 'party-types',
        'procurement-item-result-statuses', 'procurement-plan-item-categories', 'countries'), strict=True))
    registry = {urlsplit(route.url()).path: (FIXTURES / 'domains' / f'{names[route.name]}.json').read_bytes()
                for route in e.DOMAIN_LISTS}
    for filename in ('organization', 'unit'):
        capture = saved(FIXTURES / 'entities' / '11270608000152-2026-7' / f'{filename}.json')
        registry[urlsplit(capture['_url']).path] = json.dumps(capture['data']).encode()
    pncp.answers.update({path: (200, body) for path, body in registry.items()})
    run(tmp_path, pncp)
    publish_day(tmp_path, DAY)

    def looked_up():
        return [path for path, _ in pncp.calls if f'/api/pncp/v1/{path}' in registry]

    assert len(looked_up()) == len(registry) == 17
    assert query(tmp_path, 'SELECT cnpj, codigoNaturezaJuridica FROM lake.organization') == [('11270608000152', '1333')]
    assert query(tmp_path, 'SELECT orgao_cnpj, codigoUnidade, municipio_nome, municipio_uf_siglaUF FROM lake.unit') == [
        ('11270608000152', '616', 'Boquim', 'SE')]
    assert query(tmp_path, 'SELECT orgaoEntidade_cnpj, unidadeOrgao_municipioNome FROM lake.purchase') == [
        ('11270608000152', 'Boquim')]
    assert query(tmp_path, 'SELECT count(DISTINCT route) FROM lake.domain_code') == [(15,)]
    assert query(tmp_path, "SELECT nome, codigoPaisBcb FROM lake.domain_code WHERE route = 'countries' AND id = 'ABW'") == [
        ('Aruba', 655)]

    pncp.calls.clear()
    pncp.now += timedelta(days=1)
    run(tmp_path, pncp, day=NEXT)
    assert looked_up() == []


def test_a_day_added_to_an_archive_published_before_these_columns_keeps_it_and_compacts(tmp_path):
    """The captain's clarification: the new columns and tables reach an archive that is already published."""
    with ZipFile(PUBLISHED) as archive:
        archive.extractall(tmp_path / 'public')
    page = saved(LIVE / 'ata-page.json', 'page')
    types = (FIXTURES / 'domains' / 'contract-types.json').read_bytes()
    tables(tmp_path, ('price_record', page['_url'], READ + timedelta(days=1), page['_status'], page['body'].encode()),
           ('contract_types', e.REGISTRY['contract_types'].url(), READ + timedelta(days=1), 200, types), day=NEXT)
    assert query(tmp_path, 'SELECT days::VARCHAR FROM lake.archive') == [('[2026-12-22, 2026-12-23]',)]
    assert query(tmp_path, 'SELECT modalidadeNome, sequencialAta, dataVigenciaFim::VARCHAR FROM lake.price_record') == [
        ('Pregão - Eletrônico', 1, '2027-06-22')]
    assert query(tmp_path, 'SELECT tipoContrato_statusAtivo FROM lake.contract') == [(True,)]
    assert query(tmp_path, 'SELECT count(*) FROM lake.purchase') == [(2,)]
