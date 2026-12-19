"""Contratos das rotas medidas em docs/data-discovery.md e nos scripts 01 a 11."""
from decimal import Decimal

from edital_aberto.coleta.pncp import CONSULTA, PNCP

C = '/v1/orgaos/{cnpj}/compras/{ano}/{seq}'
A = C + '/atas/{ata}'
K = '/v1/orgaos/{cnpj}/contratos/{ano}/{seq}'
T = K + '/termos/{termo}'
PAGINA = 'pagina,tamanhoPagina'
FILTROS = 'dataFinal,codigoModalidadeContratacao,uf,' + PAGINA


def rotas(dominios):
    for nome in ('publicacao', 'atualizacao', 'proposta'):
        filtros = FILTROS if nome == 'proposta' else 'dataInicial,' + FILTROS
        yield nome, CONSULTA, 'GET', '/v1/contratacoes/' + nome, filtros, 'paginasRestantes', 'data[]', 'Sem linhas nesta consulta; não prova retirada.'
    yield 'detalhe', CONSULTA, 'GET', C, '', 'não', 'objeto', 'Detalhe não confirmado.'
    for nome, url in [('orgao', '/v1/orgaos/{cnpj}'), ('unidade', '/v1/orgaos/{cnpj}/unidades/{codigo}'),
                      ('antiga', C), ('ata', A), ('contrato', K)]:
        yield nome, PNCP, 'GET', url, '', 'não', 'objeto', 'Sem detalhe; 301 remete à Consulta.'
    for nome, url in [('atas', C + '/atas'), ('contratos_ata', A + '/contratos'),
                      ('contratos', '/v1/orgaos/{cnpj}/contratos/contratacao/{ano}/{seq}')]:
        yield nome, PNCP, 'GET', url, PAGINA, 'paginasRestantes', 'data[]', 'Página sem vínculos; 404 sem corpo não confirma ausência.'
    yield 'itens', PNCP, 'GET', C + '/itens', PAGINA, 'até página curta', 'lista', 'Fim da paginação de itens.'
    for nome, url in [('resultados', C + '/itens/{item}/resultados'), ('fontes', C + '/fonte-orcamentaria'),
                      ('termos', K + '/termos'), ('empenhos', K + '/empenhos')]:
        yield nome, PNCP, 'GET', url, '', 'não', 'lista', 'Lista sem registros; 204 sem corpo. Conferir a mensagem de 404.'
    for nome, base in [('compra', C), ('ata', A), ('contrato', K), ('termo', T)]:
        if nome != 'termo':
            yield 'historico_' + nome, PNCP, 'GET', base + '/historico', '', 'não', 'lista', 'Nenhum evento devolvido.'
        yield 'arquivos_' + nome, PNCP, 'GET', base + '/arquivos', '', 'não', 'lista', 'Nenhum arquivo listado; não prova exclusão.'
    for nome in dominios:
        yield nome, PNCP, 'GET', '/v1/' + nome, '', 'não', 'lista', 'Nenhum código devolvido.'
    for nome, metodo, formato in [('cabecalho', 'HEAD', 'cabeçalhos'), ('download', 'GET', 'binário')]:
        yield nome, 'https://pncp.gov.br/pncp-api', metodo, C + '/arquivos/{documento}', '', 'não', formato, 'Sem prova de conteúdo.'
    yield 'trecho', 'local', 'leitura', 'fonte_original', '', 'não', 'objeto', 'Sem trecho conferido.'


TABELAS = {
    'rota': 'Operação HTTP ou leitura local, com caminho parametrizado',
    'compra': 'Controle completo citado, mesmo sem detalhe',
    'resposta': 'Captura ou fragmento identificado por arquivo, posição e conteúdo',
    'entidade': 'Tipo e chave no dono e na compra; domínio por tabela e código',
    'revisao': 'Conteúdo canônico distinto de uma entidade; não ordena datas do PNCP',
    'observacao': 'Posição de uma linha na resposta e revisão que ela sustenta',
    'valor': 'Campo monetário da revisão em centavos exatos para soma',
    'arquivo': 'Raiz ou posição dentro do pai na revisão do download; sem os bytes do anexo',
    'tabela': 'Tabela física e significado de uma linha',
    'colunas': 'Uma coluna física com as restrições do esquema',
    'campo': 'Rota, caminho JSON sem índices e tipo efetivamente visto',
}

DOMINIOS = {
    'modalidadeId': 'modalidades', 'modoDisputaId': 'modos-disputas', 'amparoLegal.codigo': 'amparos-legais',
    'tipoDocumentoId': 'tipos-documentos', 'tipoInstrumentoConvocatorioCodigo': 'tipos-instrumentos-convocatorios',
    'tipoContrato.id': 'tipos-contratos', 'criterioJulgamentoId': 'criterios-julgamentos',
    'situacaoCompraItemResultadoId': 'situacoes-compra-item-resultado', 'porteFornecedorId': 'portes-empresa',
    'naturezaJuridicaId': 'naturezas-juridicas', 'codigoNaturezaJuridica': 'naturezas-juridicas',
    'modalidadeNome': 'modalidades', 'modoDisputaNome': 'modos-disputas', 'tipoDocumentoNome': 'tipos-documentos',
    'criterioJulgamentoNome': 'criterios-julgamentos', 'porteFornecedorNome': 'portes-empresa',
    'situacaoCompraItemResultadoNome': 'situacoes-compra-item-resultado', 'naturezaJuridicaNome': 'naturezas-juridicas',
    'tipoInstrumentoConvocatorioNome': 'tipos-instrumentos-convocatorios', 'tipoContrato.nome': 'tipos-contratos',
    'amparoLegal.nome': 'amparos-legais', 'tipoPessoa': 'PF/PJ e outras categorias PNCP',
    'materialOuServico': 'M/S', 'status_download': 'HTTP', '_head.status': 'HTTP', 'status': 'HTTP',
    'sha256_original': 'SHA-256', 'content_type': 'MIME', '_head.content_type': 'MIME',
    'urlCipi': 'URL', 'unidadeMedida': 'unidade declarada pelo órgão',
    'numeroCompra': 'número de exibição, não é chave', 'numeroContratoEmpenho': 'número de exibição, não é chave',
    'numeroAtaRegistroPreco': 'número de exibição, não é chave', 'processo': 'identificação do processo no órgão',
    'numeroTermoContrato': 'número de exibição, não é chave', 'arquivo_local': 'nome da captura de pesquisa',
    'texto': 'trecho conferido, não o documento integral', 'membros[].nome': 'caminho no ZIP',
    'tipoLogManutencao': 'tipoLogManutencaoNome', 'categoriaLogManutencao': 'categoriaLogManutencaoNome',
    'situacaoCompraId': 'situacaoCompraNome', 'situacaoCompraItem': 'situacaoCompraItemNome',
    'tipoBeneficio': 'tipoBeneficioNome', 'itemCategoriaId': 'itemCategoriaNome',
    'orcamentoSigilosoCodigo': 'orcamentoSigilosoDescricao', 'categoriaProcesso.id': 'categoriaProcesso.nome',
    'reservaRemanescente.codigo': 'reservaRemanescente.nome', 'tipoInformacao.codigo': 'tipoInformacao.nome',
    'tipoAmparoLegal.id': 'tipoAmparoLegal.nome', 'normativoBase.id': 'normativoBase.nome',
}
CHAVES = {
    'compra': 'numeroControlePNCP', 'lista': 'numeroControlePNCP', 'referencia': 'contratacao_numeroControlePNCP',
    'sigilo': 'numeroControlePNCP', 'orgao': 'cnpj', 'unidade': 'codigoUnidade',
    'ata': 'numeroControlePNCP', 'contrato': 'numeroControlePNCP', 'contrato_ata': 'numeroControle',
    'item': 'numeroItem', 'resultado': 'sequencialResultado', 'termo': 'sequencialTermoContrato',
    'documento': 'sequencialDocumento', 'dominio': 'id', 'download': 'url', 'trecho': 'localizador',
}
CENTAVOS = {'valorTotalHomologado', 'valorGlobal', 'valorInicial', 'valorAcrescido'}
TIPOS = {dict: 'objeto', list: 'lista', int: 'inteiro', Decimal: 'decimal', str: 'texto', bool: 'booleano', type(None): 'null'}


def campos(rota, entidade, dados, caminho='$', raiz=None):
    if raiz is None:
        if isinstance(dados, list):
            raiz = '$[]'
        elif isinstance(dados, dict) and isinstance(dados.get('data'), list):
            raiz = '$.data[]'
        else:
            raiz = '$'
    tipo = TIPOS[type(dados)]
    relativo = caminho.removeprefix(raiz).lstrip('.')
    nome = relativo.split('.')[-1]
    unidade = chave = None
    tabela, coluna = 'resposta', 'corpo'
    if entidade and caminho.startswith(raiz + '.') and not relativo.startswith('_'):
        tabela, coluna = 'revisao', 'dados'
    if relativo == CHAVES.get(entidade):
        chave = 'identidade no dono'
        if entidade not in ('download', 'dominio'):
            tabela, coluna = 'entidade', 'chave'
    elif nome in ('numeroControlePncpCompra', 'numeroControlePNCPCompra'):
        chave = 'compra vinculada'
        tabela, coluna = 'entidade', 'aviso'
    elif nome.startswith('sequencial') or nome.endswith('Sequencial') or nome in (
            'numeroControlePncpAta', 'numeroItem', 'itemNumero', 'orgaoEntidade', 'codigoUnidade', 'cnpj',
            'compraOrgaoCnpj', 'contratoOrgaoCnpj', 'niFornecedor', 'niFornecedorSubContratado'):
        chave = 'referência de origem'
    if entidade == 'dominio' and relativo == 'id':
        dominio = rota
    else:
        dominio = DOMINIOS.get(relativo)
    if relativo in CENTAVOS:
        tabela, coluna, unidade = 'valor', 'centavos', 'BRL × 100'
    elif nome.startswith('valor') and 'MoedaEstrangeira' not in nome:
        unidade = 'BRL'
    elif nome.startswith('percentual'):
        unidade = '%'
    elif nome in ('bytes', 'prazoAditadoDias', 'quantidade', 'quantidadeHomologada'):
        unidade = {'bytes': 'byte', 'prazoAditadoDias': 'dia'}.get(nome, 'unidadeMedida do item')
    elif (nome.startswith('data') and nome != 'data') or nome in ('logManutencaoDataInclusao', 'timestamp', 'contratacao_dataPublicacaoPncp'):
        dominio = 'data ou instante ISO 8601'
    elif nome in ('uri', 'url', 'linkSistemaOrigem', 'linkProcessoEletronico', 'fonte_original'):
        dominio = 'URL'
    elif nome in ('ufSigla', 'siglaUF', 'codigoIbge', 'codigoPais', 'esferaId', 'poderId'):
        dominio = nome
    elif nome in ('anoAta', 'anoCompra', 'anoContrato', 'compraAno', 'contratoAno'):
        unidade = 'ano'
    elif nome in ('totalPaginas', 'numeroPagina', 'paginasRestantes', 'paginas'):
        unidade = 'página'
    elif nome in ('numeroParcelas', 'totalRegistros', 'caracteres', 'tabelas_detectadas'):
        unidade = 'contagem'
    elif (nome.startswith(('nome', 'descricao', 'titulo', 'justificativa', 'objeto', 'informacaoComplementar'))
          or nome.endswith(('Nome', 'Titulo', 'Descricao'))
          or nome in ('razaoSocial', 'message', 'error', 'motivoCancelamento')):
        dominio = dominio or 'texto da fonte'
    if tipo == 'booleano':
        dominio = 'booleano'
    pendencia = None if chave or unidade or dominio or tipo in ('objeto', 'lista') else 'Sem interpretação adicional; consultar o JSON.'
    yield (rota, caminho, tipo, tabela, coluna, unidade, dominio, chave,
           '0..n' if '[]' in caminho or tipo == 'lista' else '0..1', pendencia)
    if isinstance(dados, dict):
        for k, v in dados.items():
            yield from campos(rota, entidade, v, caminho + '.' + k, raiz)
    elif isinstance(dados, list):
        for v in dados:
            yield from campos(rota, entidade, v, caminho + '[]', raiz)


SIGNIFICADOS = {
    'id': 'Identificador local, na ordem do ensaio', 'aviso': 'Número de controle completo da compra',
    'nome': 'Nome local da tabela ou operação', 'api': 'Base da API ou origem local', 'metodo': 'Verbo HTTP ou leitura local',
    'endereco': 'Modelo do caminho com parâmetros entre chaves', 'rota.parametros': 'Nomes dos filtros de consulta',
    'paginacao': 'Como decidir se há próxima página', 'formato': 'Forma esperada em caso de sucesso',
    'vazio': 'Alcance de uma resposta sem linhas', 'rota': 'Operação de origem', 'arquivo': 'Captura no repositório',
    'ponteiro': 'Posição inicial na captura (ponteiro JSON)', 'origem': 'Forma de conservação da resposta',
    'url': 'Endereço sem a consulta, salvo ou reconstituído', 'resposta.parametros': 'Consulta JSON; ausente se desconhecida',
    'http': 'Código HTTP observado', 'observado_em': 'Instante de captura, não o da reprodução',
    'estado': 'Interpretação da resposta, não da compra', 'corpo': 'JSON conservado, inclusive metadados locais do recorte',
    'resposta.sha256': 'SHA-256 do JSON canônico ou dos bytes do download', 'recebidos': 'Linhas de dados na captura',
    'identidade': 'SHA-256 da observação com proveniência', 'entidade.tipo': 'Classe do registro PNCP ou local',
    'dono': 'Entidade pai; nulo na raiz da compra ou domínio', 'entidade.chave': 'Identificador de origem no dono',
    'entidade': 'Identidade estável entre versões', 'instante_pncp': 'Data de referência escolhida pelo histórico',
    'revisao.sha256': 'SHA-256 do registro canônico, incluindo o hash do binário quando houver',
    'dados': 'JSON canônico do registro sem respostas agregadas', 'resposta': 'Captura que mostrou o registro',
    'observacao.posicao': 'Ponteiro JSON relativo ao corpo', 'revisao': 'Versão do registro de origem',
    'campo': 'Nome do valor na raiz do registro', 'centavos': 'BRL multiplicado por cem sem arredondamento',
    'pai': 'Contêiner da mesma revisão', 'arquivo.posicao': 'Índice no ZIP desde zero; zero também na raiz',
    'arquivo.caminho': 'Nome original no pai ou nome da cópia local na raiz', 'bytes': 'Tamanho descompactado em bytes',
    'arquivo.sha256': 'SHA-256 dos bytes lidos', 'declarado': 'Extensão do nome em minúsculas',
    'detectado': 'Formato reconhecido nos bytes', 'arquivo.pendencia': 'Motivo de leitura incompleta',
    'grao': 'O que distingue uma linha', 'tabela': 'Tabela física de destino', 'coluna': 'Coluna física de destino',
    'campo.caminho': 'Caminho no corpo; [] representa cada elemento', 'campo.tipo': 'Tipo JSON observado',
    'unidade': 'Unidade do valor na coluna', 'dominio': 'Vocabulário aplicável', 'campo.chave': 'Papel na identidade ou vínculo',
    'cardinalidade': 'Multiplicidade do caminho por resposta', 'campo.pendencia': 'Interpretação não confirmada',
    'colunas.tipo': 'Tipo SQLite', 'ordem_chave': 'Posição na chave primária desde um; zero fora dela',
    'aceita_nulo': 'Um se o esquema admite NULL', 'referencia': 'Tabela e coluna referenciadas',
    'significado': 'Papel da coluna no ensaio',
}


def colunas(db):
    for tabela in TABELAS:
        referencias = {r[3]: f'{r[2]}.{r[4] or "PK"}' for r in db.execute('SELECT * FROM pragma_foreign_key_list(?)', (tabela,))}
        for _, nome, tipo, obrigatorio, _, pk in db.execute('SELECT * FROM pragma_table_info(?)', (tabela,)):
            chave = f'{tabela}.{nome}'
            yield (tabela, nome, tipo, pk, not (obrigatorio or pk), referencias.get(nome),
                   SIGNIFICADOS[chave] if chave in SIGNIFICADOS else SIGNIFICADOS[nome])
