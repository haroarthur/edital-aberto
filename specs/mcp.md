# Tabelas e consulta local

Atende à busca e à consulta estruturada de [produto.md](product.md#capacidades). Não lê texto de documentos nem chama o PNCP. A publicação dos derivados continua a cargo da coleta diária.

## Tabelas

`tables destino --day responses/AAAA/MM/DD.parquet` lê só a resposta do dia. Usa o número de controle da compra no corpo, o endereço da rota ou o vínculo conhecido do contrato. O registro continua com as cinco colunas de [collection.md](collection.md#registro). `tables destino-novo --rebuild responses` aplica o mesmo SQL a cada dia, em ordem. Os oito tipos de registro, e as lacunas, saem em arquivos Parquet separados por dia. Só entram compras com janela de proposta válida a partir do primeiro dia do registro; uma compra já observada continua no acervo. Cada linha mantém o conteúdo e a origem PNCP. O banco de trabalho é derivado e não é publicado.

`public/` contém um arquivo de abertas por UF, mudanças por dia e UF e um arquivo por contratação, endereçado pelo controle. Uma repetição atualiza a verificação sem aparecer como retificação quando o conteúdo permanece igual. Uma falha não substitui o último conteúdo observado. O primeiro valor observado não prova qual era o anterior.

## Consulta

O programa MCP usa stdio e oferece `search` (palavras no objeto e nos itens, com filtros de UF, município, órgão, modalidade, prazo, valor e benefício), `get_tender` (número de controle), `list_changes` (desde uma data, por UF configurada) e `query` (SQL sobre as abertas). A resposta traz controle, endereço PNCP, última verificação e lacunas conhecidas. Um resultado vazio não prova ausência no PNCP. A leitura inicial das abertas baixa apenas os arquivos das UFs escolhidas; uma contratação antiga tem endereço direto. Mudanças baixam somente os dias e estados pedidos.

`query` aceita consultas de leitura sobre tabelas em memória e exige uma coluna `purchase` para citar cada linha. O SQL não recebe acesso a arquivos, rede, extensões ou anexação de bancos. A transferência dos arquivos escolhidos ocorre fora da execução do SQL.

## Instalação e medição

O `.mcpb` já inclui o executável e seu runtime. Para construir em macOS ou Windows, com Python 3.13 no ambiente de **build**: `python -m pip install ".[pack]"` e `python scripts/build_mcpb.py edital-aberto.mcpb`. Abra o arquivo no Claude Desktop e informe o endereço dos derivados e as siglas dos estados. O endereço público definitivo depende da publicação dos derivados.

| Ambiente | Instalação | Primeira consulta | Disco e memória |
| --- | --- | --- | --- |
| Runners hospedados macOS e Windows | Medição automatizada pendente | Medição pendente | Medição pendente |
| Claude Desktop em macOS e PC Windows, sem Python | Abertura do arquivo e chamada autenticada ainda não verificadas | Medição pendente | Medição pendente |
