"""Reproduz as cinco ingestões a partir das capturas do repositório, sem rede."""
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from edital_aberto.coleta.replay import PAGINA
from edital_aberto.historico import exigir, hash_json, ler_json

from .arquivos import gravar
from .banco import Captura, Ingestao, preparar

RAIZ = Path(__file__).resolve().parents[2]
OBRAS = 'samples/recorte/SE-obras-engenharia'
BOQUIM = '11270608000152-1-000007/2026'
PEDRINHAS = '13098736000196-1-000136/2025'
CUMBE = '13112289000182-1-000010/2026'
ARACAJU = '13118245000160-1-000029/2026'
ANEXO = '13128814000158-1-000144/2026'
PAGINACAO = {'pagina': 1, 'tamanhoPagina': 50}


def ler(nome):
    return ler_json((RAIZ / nome).read_bytes())


def contrato(d):
    return dict(cnpj=d['orgaoEntidade']['cnpj'], ano=d['anoContrato'], seq=d['sequencialContrato'])


def boquim(db):
    lote = Ingestao(db, BOQUIM)
    pasta = 'samples/entidades/11270608000152-2026-7'

    def salvar(nome, rota, tipo, **params):
        arquivo = f'{pasta}/{nome}.json'
        x = ler(arquivo)
        captura = Captura(arquivo, '/data', x['data'], 'captura', x['_status'], x['_params'] or {}, url=x['_url'])
        return lote.registrar(rota, tipo, captura, **params)

    salvar('contratacao_endpoint_pncp_301', 'antiga', None)
    [(_, _, compra)] = salvar('contratacao', 'detalhe', 'compra')
    [(orgao, _, _)] = salvar('orgao', 'orgao', 'orgao')
    salvar('unidade', 'unidade', 'unidade', dono=orgao, codigo=compra['unidadeOrgao']['codigoUnidade'])
    salvar('contratacao_historico', 'historico_compra', 'evento')
    salvar('contratacao_arquivos', 'arquivos_compra', 'documento')
    salvar('contratacao_fonte_orcamentaria', 'fontes', None)
    for id_, _, d in salvar('itens', 'itens', 'item'):
        numero = d['numeroItem']
        if (RAIZ / f'{pasta}/item_{numero}_resultados.json').is_file():
            salvar(f'item_{numero}_resultados', 'resultados', 'resultado', dono=id_, item=numero)
    for ata, _, d in salvar('atas', 'atas', 'ata'):
        numero = d['sequencialAta']
        nome = f'ata_{numero}'
        [(detalhe, _, _)] = salvar(nome, 'ata', 'ata', ata=numero)
        exigir(detalhe == ata, 'ata divergente')
        salvar(nome + '_arquivos', 'arquivos_ata', 'documento', dono=ata, ata=numero)
        salvar(nome + '_historico', 'historico_ata', 'evento', dono=ata, ata=numero)
        salvar(nome + '_contratos', 'contratos_ata', 'contrato_ata', dono=ata, ata=numero)
    for id_, _, d in salvar('contratos_da_contratacao', 'contratos', 'contrato'):
        nome = f"contrato_{d['anoContrato']}_{d['sequencialContrato']}"
        [(detalhe, _, _)] = salvar(nome, 'contrato', 'contrato', **contrato(d))
        exigir(detalhe == id_, 'contrato divergente')
        for sufixo, rota, tipo in [('arquivos', 'arquivos_contrato', 'documento'), ('historico', 'historico_contrato', 'evento'),
                                  ('termos', 'termos', 'termo'), ('empenhos', 'empenhos', None)]:
            salvar(f'{nome}_{sufixo}', rota, tipo, dono=id_, **contrato(d))

    arquivo = 'samples/limites/paginacao.json'
    pagina = ler(arquivo)
    for rodada in ('rodada1', 'rodada2'):
        pos = pagina[rodada].index(BOQUIM)
        lote.registrar('publicacao', 'lista', Captura(arquivo, f'/{rodada}/{pos}', {'numeroControlePNCP': BOQUIM},
                                                     parametros=pagina['params']))


def pedrinhas(db):
    lote = Ingestao(db, PEDRINHAS)
    arquivo = 'samples/eventos/contrato_com_termos.json'
    x = ler(arquivo)
    ref = {k: v for k, v in x.items() if k.startswith('contratacao_')}
    lote.registrar('publicacao', 'referencia', Captura(arquivo, '', ref))
    [(id_, _, d)] = lote.registrar('contratos', 'contrato', Captura(arquivo, '/contrato', x['contrato'], parametros=PAGINACAO))
    for campo, rota, tipo in [('contrato_arquivos', 'arquivos_contrato', 'documento'),
                              ('contrato_historico', 'historico_contrato', 'evento')]:
        lote.registrar(rota, tipo, Captura(arquivo, '/' + campo, x[campo]), dono=id_, **contrato(d))
    termos = lote.registrar('termos', 'termo', Captura(arquivo, '/termos', x['termos']), dono=id_, **contrato(d))
    termo, _, t = termos[0]
    lote.registrar('arquivos_termo', 'documento', Captura(arquivo, '/arquivos_do_primeiro_termo', x['arquivos_do_primeiro_termo']),
                   dono=termo, termo=t['sequencialTermoContrato'], **contrato(d))


def obra(db, aviso):
    lote = Ingestao(db, aviso)
    arquivo = OBRAS + '/detalhes_amostra.json'
    [(i, x)] = [(i, x) for i, x in enumerate(ler(arquivo)) if x['numeroControlePNCP'] == aviso]
    resumo = ler(OBRAS + '/resumo_listagem.json')
    filtros = {k: resumo[k] for k in ('uf', 'dataInicial', 'dataFinal')}
    filtros.update(codigoModalidadeContratacao=x['contratacao']['modalidadeId'], tamanhoPagina=50)
    lote.registrar('publicacao', 'lista', Captura(arquivo, f'/{i}/contratacao', x['contratacao'], parametros=filtros))
    for campo, rota, tipo in [('historico', 'historico_compra', 'evento'), ('atas', 'atas', 'ata'),
                              ('arquivos', 'arquivos_compra', 'documento'), ('contratos', 'contratos', 'contrato')]:
        ponteiro = f'/{i}/{campo}'
        c = Captura(arquivo, ponteiro, x[campo], 'recorte', x['status'][campo], PAGINACAO if campo == 'contratos' else {})
        for j, (id_, _, d) in enumerate(lote.registrar(rota, tipo, c)):
            origem = f'{ponteiro}/{j}'
            if tipo == 'documento':
                h = x[campo][j]['_head']
                lote.registrar('cabecalho', 'cabecalho', Captura(arquivo, origem+'/_head', h, 'recorte', h['status'], {}, url=d['url']),
                               dono=id_, documento=d['sequencialDocumento'])
            if tipo == 'contrato':
                for k, r, t in [('_arquivos', 'arquivos_contrato', 'documento'), ('_termos', 'termos', 'termo')]:
                    lote.registrar(r, t, Captura(arquivo, origem+'/'+k, x[campo][j][k], 'recorte'), dono=id_, **contrato(d))
    sigilo = OBRAS + '/valor_estimado_baixo.json'
    for j, linha in enumerate(ler(sigilo)['linhas']):
        if linha['numeroControlePNCP'] == aviso:
            lote.registrar('detalhe', 'sigilo', Captura(sigilo, f'/linhas/{j}', linha))


def anexo(db, aviso, numero):
    lote = Ingestao(db, aviso)
    arquivo = 'samples/documentos/analise.json'
    prefixo = f"{aviso.replace('/', '_')}__{numero}__"
    [(i, d)] = [(i, d) for i, d in enumerate(ler(arquivo)['documentos']) if d['arquivo_local'].startswith(prefixo)]
    nome = d['arquivo_local']
    exigir(Path(nome).name == nome, 'nome de anexo inválido')
    dados = (RAIZ / 'samples/documentos' / nome).read_bytes()
    sha = sha256(dados).hexdigest()
    exigir(len(dados) == d['bytes'] and d['status_download'] == 200, 'download incompleto')
    doc = db.execute('SELECT id FROM documento WHERE aviso=? AND dono IS NULL AND numero=? AND url=?',
                     (aviso, numero, d['url'])).fetchone()
    c = Captura(arquivo, f'/documentos/{i}', d, 'análise local', d['status_download'], {}, url=d['url'], binario_sha256=sha)
    [(id_, revisao, _)] = lote.registrar('download', 'download', c, dono=doc[0] if doc else None, documento=numero)
    gravar(db, revisao, nome, dados)
    if aviso == ARACAJU:
        fonte = 'exemplos/sergipe/pagina_adjudicacao.json'
        pagina = ler(fonte)
        exigir(doc and hash_json(pagina) == PAGINA and pagina['sha256_original'] == sha and pagina['fonte_original'] == d['url'],
               'trecho sem o PDF de referência')
        lote.registrar('trecho', 'trecho', Captura(fonte, '', pagina, 'trecho conferido'), dono=id_)


def carregar(db):
    dominios = sorted((RAIZ / 'samples/dominios').glob('*.json'))
    preparar(db, [p.stem for p in dominios])
    with db:
        for p in dominios:
            nome = str(p.relative_to(RAIZ))
            Ingestao(db).registrar(p.stem, 'dominio', Captura(nome, '', ler(nome), 'corpo salvo', parametros={}))
        boquim(db)
        pedrinhas(db)
        obra(db, CUMBE)
        obra(db, ARACAJU)
        anexo(db, ARACAJU, 26)
        anexo(db, ANEXO, 9)
        exigir(not db.execute('SELECT 1 FROM conferencia WHERE diferenca<>0').fetchone(), 'posição perdida')
        exigir(not db.execute('''SELECT 1 FROM atual x JOIN ata a ON a.id=x.dono
            LEFT JOIN contrato c ON c.controle=x.chave AND c.ata=a.controle AND c.aviso=a.aviso
            WHERE x.tipo='contrato_ata' AND c.id IS NULL''').fetchone(), 'contrato de outra ata')


if __name__ == '__main__':
    destino = RAIZ / 'dados/ensaio.sqlite'
    destino.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(destino)) as conexao:
        carregar(conexao)
