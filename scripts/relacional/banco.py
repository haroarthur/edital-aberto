from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from edital_aberto.historico import aviso_valido, exigir, hash_json, json_canonico, partes_controle
from edital_aberto.historico.identidade import chave_entidade, instante_fonte
from edital_aberto.historico.vinculos import vinculo

from .metadados import CENTAVOS, TABELAS, campos, colunas, rotas


@dataclass(frozen=True)
class Captura:
    arquivo: str
    ponteiro: str
    corpo: object
    origem: str = 'fragmento'
    http: int | None = None
    parametros: dict | None = None
    observado_em: str | None = None
    url: str | None = None
    binario_sha256: str | None = None

    def linhas(self):
        if self.http is not None and self.http != 200:
            return
        if isinstance(self.corpo, list):
            yield from ((f'/{i}', x) for i, x in enumerate(self.corpo))
        elif isinstance(self.corpo.get('data'), list):
            yield from ((f'/data/{i}', x) for i, x in enumerate(self.corpo['data']))
        else:
            yield '', self.corpo

    def estado(self, linhas):
        if self.http == 204:
            return 'sem corpo'
        if self.http == 301:
            return 'redirecionamento'
        if self.http == 404 and isinstance(self.corpo, dict) and 'Nenhum empenho' in self.corpo.get('message', ''):
            return 'sem empenhos'
        if self.http not in (200, None):
            return 'falha'
        if not linhas:
            return 'lista vazia' if self.http == 200 else 'lista sem estado HTTP'
        return self.origem


def preparar(db, dominios):
    db.executescript(Path(__file__).with_name('modelo.sql').read_text())
    exigir(db.execute('PRAGMA foreign_keys').fetchone()[0], 'chaves estrangeiras desativadas')
    db.executemany('INSERT INTO tabela VALUES (?,?) ON CONFLICT DO NOTHING', TABELAS.items())
    db.executemany('INSERT INTO colunas VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING', colunas(db))
    db.executemany('INSERT INTO rota VALUES (?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING', rotas(dominios))


class Ingestao:
    def __init__(self, db, aviso=None):
        self.db = db
        self.aviso = aviso
        self.params = {}
        if aviso:
            db.execute('INSERT INTO compra VALUES (?) ON CONFLICT DO NOTHING', (aviso_valido(aviso),))
            cnpj, seq, ano = partes_controle('compra', aviso)
            self.params = dict(cnpj=cnpj, seq=int(seq), ano=int(ano))

    def registrar(self, rota, tipo, captura, *, dono=None, **params):
        api, modelo = self.db.execute('SELECT api,endereco FROM rota WHERE nome=?', (rota,)).fetchone()
        parametros = self.params | params
        url = (api + modelo).format(**parametros) if api != 'local' else captura.corpo['fonte_original']
        exigir(not captura.url or captura.url == url, f'URL de outro dono: {captura.url}')
        corpo = captura.corpo
        sha = captura.binario_sha256 or (hash_json(corpo) if corpo is not None else None)
        linhas = list(captura.linhas())
        valores = (rota, self.aviso, captura.arquivo, captura.ponteiro, captura.origem, url,
                   json_canonico(captura.parametros) if captura.parametros is not None else None,
                   captura.http, captura.observado_em, captura.estado(linhas),
                   json_canonico(corpo) if corpo is not None else None, sha, len(linhas), dono)
        chave = hash_json(valores)
        self.db.execute('INSERT INTO resposta VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                        (*valores, chave))
        resposta, = self.db.execute('SELECT id FROM resposta WHERE identidade=?', (chave,)).fetchone()
        if corpo is not None:
            self.db.executemany('INSERT INTO campo VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                                dict.fromkeys(campos(rota, tipo, corpo)))
        registros = []
        for posicao, dados in linhas:
            # O recorte agrega outras chamadas à linha; elas não alteram a revisão do dono.
            if captura.origem == 'recorte':
                dados = {k: v for k, v in dados.items() if k not in ('_head', '_arquivos', '_termos')}
            identificador = self.identificar(tipo, rota, dados, parametros, url)
            id_, revisao = self.observar(tipo, dono, identificador, dados, captura.binario_sha256)
            self.db.execute('INSERT INTO observacao VALUES(?,?,?) ON CONFLICT DO NOTHING', (resposta, posicao, revisao))
            registros.append((id_, revisao, dados))
        return registros

    def identificar(self, tipo, rota, d, p, url):
        if tipo == 'dominio':
            return f"{rota}:{d['id']}"
        if tipo == 'orgao':
            exigir(d['cnpj'] == p['cnpj'], 'órgão de outro CNPJ')
            return d['cnpj']
        if tipo == 'unidade':
            exigir(d['orgao']['cnpj'] == p['cnpj'] and d['codigoUnidade'] == p['codigo'], 'unidade divergente')
            return d['codigoUnidade']
        if tipo == 'referencia':
            exigir(d['contratacao_numeroControlePNCP'] == self.aviso, 'referência de outra compra')
            return self.aviso
        if tipo in ('lista', 'sigilo'):
            exigir(d['numeroControlePNCP'] == self.aviso, 'referência de outra compra')
            return self.aviso
        if tipo == 'cabecalho':
            return url
        if tipo == 'trecho':
            return d['localizador']
        if tipo == 'download':
            exigir(d['url'] == url, 'download de outro documento')
            return p['documento']
        if tipo == 'contrato_ata':
            partes_controle('contrato', d['numeroControle'])
            return d['numeroControle']
        if tipo in ('compra', 'resultado', 'contrato') or rota == 'ata':
            vinculo(tipo, {'aviso': self.aviso}, d)
        if tipo == 'ata':
            partes_controle('ata', d['numeroControlePNCP'], aviso=self.aviso)
            exigir(d['sequencialAta'] == int(d['numeroControlePNCP'][-6:]), 'sequencial de ata divergente')
        if tipo == 'contrato':
            cnpj, seq, ano = partes_controle(tipo, d['numeroControlePNCP'])
            exigir((cnpj, int(seq), int(ano)) == (d['orgaoEntidade']['cnpj'], d['sequencialContrato'], d['anoContrato']),
                   'controle de contrato divergente')
            if d.get('numeroControlePncpAta'):
                partes_controle('ata', d['numeroControlePncpAta'], aviso=self.aviso)
        if tipo == 'resultado':
            exigir(d['numeroItem'] == p['item'], 'resultado de outro item')
        if tipo == 'documento':
            caminho = url.split('/v1/')[1] + '/' + str(d['sequencialDocumento'])
            for campo in ('url', 'uri'):
                if d.get(campo):
                    exigir(d[campo].endswith('/v1/' + caminho), 'documento de outro dono')
        if tipo == 'evento':
            prefixo = 'contrato' if rota == 'historico_contrato' else 'compra'
            exigir((d[prefixo+'OrgaoCnpj'], d[prefixo+'Ano'], d[prefixo+'Sequencial']) ==
                   (p['cnpj'], p['ano'], p['seq']), 'evento de outro dono')
            if rota == 'historico_ata':
                exigir(d['ataSequencial'] == p['ata'], 'evento de outra ata')
        return chave_entidade(tipo, None, d)[2]

    def observar(self, tipo, dono, chave, dados, binario):
        pk = (self.aviso, tipo, dono, str(chave))
        self.db.execute('INSERT INTO entidade VALUES(NULL,?,?,?,?) ON CONFLICT DO NOTHING', pk)
        id_, = self.db.execute('SELECT id FROM entidade WHERE aviso IS ? AND tipo=? AND dono IS ? AND chave=?', pk).fetchone()
        sha = hash_json([dados, binario] if binario else dados)
        self.db.execute('INSERT INTO revisao VALUES(NULL,?,?,?,?) ON CONFLICT DO NOTHING',
                        (id_, instante_fonte(dados), sha, json_canonico(dados)))
        revisao, = self.db.execute('SELECT id FROM revisao WHERE entidade=? AND sha256=?', (id_, sha)).fetchone()
        for campo in sorted(CENTAVOS & dados.keys()):
            if dados[campo] is not None:
                centavos = Decimal(dados[campo]) * 100
                exigir(centavos == int(centavos), 'fração de centavo: rever a escala da soma')
                self.db.execute('INSERT INTO valor VALUES(?,?,?) ON CONFLICT DO NOTHING', (revisao, campo, int(centavos)))
        return id_, revisao
