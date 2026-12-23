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

O [teste hospedado no GitHub](https://github.com/haroarthur/edital-aberto/actions/runs/51268690860) abriu o pacote com o `PATH` vazio e consultou uma contratação de medicamentos gravada. No Windows, usou um caminho relativo e outro absoluto com letra de unidade.

| Ambiente hospedado | Pacote (bytes) | Arquivos instalados (bytes) | Extração (ms) | Resposta (ms) | Memória (bytes) |
| --- | ---: | ---: | ---: | ---: | ---: |
| macOS ARM64 | 31.284.539 | 84.295.667 | 299 | 179 | 53.313.536 |
| Windows x64 | 23.726.173 | 60.815.894 | 379 a 398 | 707 a 736 | 43.913.216 a 44.859.392 |

A memória é uma amostra residente por chamada, não o pico. O tamanho do pacote indica os bytes da transferência do instalador, não o volume da primeira consulta ao acervo publicado. O teste não mediu a instalação dentro do Claude Desktop, uma chamada em sessão autenticada ou o desempenho em um PC Windows físico.
