"""Estratégia, etapa 1: cinco respostas SQL, cobertura e repetição das capturas de Sergipe."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from scripts.relacional.__main__ import carregar

RAIZ = Path(__file__).resolve().parents[1]
CONSULTAS = (RAIZ / 'scripts/relacional/consultas.sql').read_text()


@pytest.fixture(scope='module')
def banco():
    with closing(sqlite3.connect(':memory:')) as db:
        carregar(db)
        yield db


def test_cinco_respostas_do_ensaio(banco):
    boquim, pedrinhas, cumbe, aracaju, anexo = [
        banco.execute(sql).fetchall() for sql in CONSULTAS.split(';') if sql.strip()
    ]
    assert boquim == [(4, 3, 11000, 13510, '8026034', 2, '13,14')]
    assert pedrinhas == [('13098736000196-2-000072/2025', 0, 232364864, 232364864, 7, 17265802, 249630666)]
    assert cumbe == [('Contratação', 3), ('Item de Contratação', 5)]
    pagina = json.loads((RAIZ / 'exemplos/sergipe/pagina_adjudicacao.json').read_text())
    assert aracaju == [(26, 'página 1', pagina['texto'], pagina['fonte_original'], pagina['sha256_original'])]
    assert [(numero, origem.split(' / ')[-1], formato, tamanho) for numero, origem, formato, tamanho, _ in anexo] == [
        (9, 'ANEXO IV - Planilhas orçamento/Planilha_Multipla_v3_16 -CANAL 30-09.xlsm', 'xlsm', 2767822),
        (9, 'ANEXO IV - Planilhas orçamento/Referência 06-2026 (3).xlsm', 'xlsm', 4640179),
    ]


def test_origem_do_arquivo_interno_e_do_documento_no_dono(banco):
    assert banco.execute('''SELECT f.detectado, count(*) FROM anexo f JOIN arquivo p ON f.pai=p.id
        WHERE f.revisao=p.revisao AND p.detectado='zip' AND f.pendencia IS NULL GROUP BY f.detectado''').fetchall() == [
        ('pdf', 13), ('xlsm', 2)
    ]
    assert banco.execute('''SELECT e.tipo, e.chave, d.numero FROM documento d JOIN entidade e ON e.id=d.dono
        WHERE d.aviso='13098736000196-1-000136/2025' ORDER BY e.tipo''').fetchall() == [
        ('contrato', '13098736000196-2-000072/2025', 1), ('termo', '1', 1)
    ]
    assert banco.execute('''SELECT a.sequencial, c.sequencial FROM contrato c
        JOIN ata a ON a.aviso=c.aviso AND a.controle=c.ata ORDER BY a.sequencial''').fetchall() == [(1, 13), (2, 14)]


def test_lacunas_nao_viram_fatos(banco):
    assert banco.execute('SELECT sum(detalhe),sum(consta_em_propostas) FROM cobertura').fetchone() == (1, 0)
    assert banco.execute('SELECT numero,estado FROM consulta_resultado WHERE resposta IS NULL').fetchall() == [
        (8026034, 'não consultado')
    ]
    assert banco.execute('''SELECT DISTINCT rota,http,estado FROM resposta
        WHERE rota IN ('fontes','termos','contratos') AND recebidos=0 ORDER BY rota,http''').fetchall() == [
        ('contratos', 404, 'falha'), ('fontes', 200, 'lista vazia'),
        ('termos', None, 'lista sem estado HTTP'), ('termos', 204, 'sem corpo')
    ]
    assert banco.execute('''SELECT json_type(corpo,'$.justificativaPresencial'), json_type(corpo,'$.orgaoSubRogado'),
        json_type(corpo,'$.existeResultado') FROM resposta WHERE rota='publicacao' AND aviso='13112289000182-1-000010/2026'
        ''').fetchone() == ('null', 'null', None)


def test_dicionario_e_rastro_das_respostas(banco):
    assert banco.execute('''SELECT rota, caminho, tipos, tabela, coluna, unidade FROM dicionario
        WHERE caminho LIKE '%.valorTotalHomologado' AND rota IN ('detalhe','resultados') ORDER BY rota''').fetchall() == [
        ('detalhe', '$.valorTotalHomologado', 'decimal', 'valor', 'centavos', 'BRL × 100'),
        ('resultados', '$[].valorTotalHomologado', 'decimal', 'valor', 'centavos', 'BRL × 100'),
    ]
    assert banco.execute('''SELECT u.cnpj,u.codigo,m.nome FROM detalhe d JOIN unidade u
        ON u.cnpj=d.cnpj AND u.codigo=d.unidade JOIN dominio m ON m.rota='modalidades' AND m.codigo=d.modalidade''').fetchall() == [
        ('11270608000152', '616', 'Pregão - Eletrônico')
    ]
    for arquivo, corpo, sha, http, url in banco.execute('''SELECT arquivo,corpo,sha256,http,url FROM resposta
            WHERE origem='captura' '''):
        captura = json.loads((RAIZ / arquivo).read_bytes())
        assert (http, url) == (captura['_status'], captura['_url'])
        if corpo is not None:
            assert json.loads(corpo) == captura['data']
            assert hashlib.sha256(corpo.encode()).hexdigest() == sha
    assert banco.execute('''SELECT count(*),count(DISTINCT revisao) FROM proveniencia
        WHERE tipo='contrato' AND aviso='11270608000152-1-000007/2026' ''').fetchone() == (4, 2)


def test_repeticao_e_reconstrucao_sem_perdas(banco):
    assert banco.execute('PRAGMA foreign_keys').fetchone() == (1,)
    assert banco.execute('PRAGMA foreign_key_check').fetchall() == []
    assert banco.execute('SELECT count(*),sum(gravados),sum(abs(diferenca)) FROM conferencia').fetchone() == (99, 613, 0)
    antes = list(banco.iterdump())
    carregar(banco)
    assert list(banco.iterdump()) == antes
    # Duas sementes expõem inserções em ordem de conjunto que uma segunda carga no mesmo processo esconde.
    reconstruir = """
import sqlite3
from scripts.relacional.__main__ import carregar
novo = sqlite3.connect(':memory:')
carregar(novo)
print('\\n'.join(novo.iterdump()))
"""
    for semente in ('1', '3'):
        copia = subprocess.check_output([sys.executable, '-c', reconstruir], cwd=RAIZ,
                                        env={**os.environ, 'PYTHONHASHSEED': semente})
        assert copia == ('\n'.join(antes) + '\n').encode()
