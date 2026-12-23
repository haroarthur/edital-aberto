# Tabelas e consulta local

Atende à busca e à consulta estruturada de [produto](product.md#capacidades). Não lê texto de documentos nem chama o PNCP. A coleta diária publica os arquivos.

## Tabelas

`tables destino --day responses/AAAA/MM/DD.parquet` lê as respostas de um dia, o índice e as licitações abertas da véspera. Se uma licitação reabre, lê também as tabelas dela. Nunca lê respostas de dias anteriores. `--published` diz onde estão as tabelas da véspera, quando não estão no destino. `tables destino-novo --rebuild responses` aplica o mesmo SQL a cada dia, em ordem, e dá os mesmos arquivos.

| Arquivo | Conteúdo | Vida |
| --- | --- | --- |
| `tables/DIA/UF.parquet` | o que o dia mudou, e o valor anterior de cada linha | fica |
| `open/DIA/UF.parquet` | tudo das licitações que ainda recebem ou vão receber propostas, menos o histórico | só a edição mais nova |
| `index/DIA/00` a `99.parquet` | onde está cada registro: estado, prazo, situação, exclusão e os dias em que mudou | uma edição por mês |
| `catalog.json` | `first_day`, `last_day`, `days`, `index` e `gaps`, as listas sem resposta | escrito por último |

- Quem lê segue o `catalog.json`, nunca uma listagem da pasta. A parte do índice são os dois últimos dígitos do CNPJ no número de controle.
- Em `index`, a linha do mês mais novo vale, qualquer que seja o `seen_at`. `seen_at` é a última resposta guardada em que uma lista ou o endereço do registro o mostrou, ou em que o endereço disse que ele não existe. `history_at` é a última vez que o histórico foi lido inteiro. O histórico não move `seen_at`.
- Um registro fora do PNCP volta quando uma lista o mostra, mesmo com a linha de antes. Se o histórico lido nesse dia ou depois ainda termina em exclusão, ele continua excluído.
- Um dia só entra depois do último publicado, com todas as respostas do arquivo, qualquer que seja a data delas. Nenhuma pode ser mais velha que as dos dias já publicados, porque o índice fica com a do último arquivo.
- Cada linha guarda o registro do PNCP inteiro, o endereço e a hora da resposta. A resposta mais nova de um endereço substitui a anterior: o que saiu dela sai das abertas e fica no dia como retirado. Uma falha não apaga nada.
- Uma repetição sem diferença não é mudança. O primeiro valor lido não prova qual era o anterior.
- Entram as compras com prazo de proposta depois do primeiro dia do registro. O que já entrou continua.

## Consulta

O programa MCP responde por stdio, com DuckDB, direto dos arquivos publicados. Baixa cada arquivo inteiro uma vez, só quando uma pergunta precisa dele, para uma pasta temporária que apaga ao fechar. Relê o `catalog.json` a cada pergunta e assim vê a edição nova.

| Ferramenta | Lê |
| --- | --- |
| `search`: palavras e filtros de lugar, órgão, modalidade, prazo, valor e benefício | as abertas dos estados pedidos |
| `get_tender`: número de controle, de qualquer estado e época | a parte do índice e os dias em que a contratação mudou |
| `list_changes`: desde uma data | os dias e estados pedidos, até 200 arquivos |
| `query`: um `SELECT` sobre as abertas | as abertas dos estados escolhidos |

- Aberta quer dizer divulgada e com prazo que não venceu na hora da pergunta, mesmo que as propostas ainda não tenham começado.
- As palavras estão no objeto, ou em um mesmo item que o objeto completa. O filtro de benefício vale para esse mesmo item.
- Toda resposta diz os estados, os dias, o atraso da edição e as lacunas. Cada contratação traz número de controle, endereço no PNCP e última verificação. Um total de `query` não recebe endereço de contratação.
- Uma resposta tem até 40.000 caracteres e diz de onde continuar.
- O SQL alcança só os arquivos baixados. O DuckDB fecha outros arquivos, rede e extensões, e tranca a própria configuração antes da primeira pergunta. Limites: 1 GB de memória do DuckDB, nenhum arquivo temporário e 20 segundos.

## Instalação

O `.mcpb` inclui o executável e seu runtime. Para construir em macOS ou Windows, em um ambiente limpo com Python 3.13: `python -m pip install ".[pack]"` e `python scripts/build_mcpb.py edital-aberto.mcpb`. Abra o arquivo no Claude Desktop e informe o endereço do acervo e as siglas dos estados, ou `BR`. O endereço público depende da primeira publicação.

## Medidas

Volume nacional sintético: 25 dias montados com respostas reais de dezembro de 2026, 26.765 licitações abertas no primeiro dia e 3.960 novas por dia. Computador Apple com quatro linhas de execução. As máquinas do GitHub e o acervo real ainda não foram medidos.

| Montar | Primeiro dia | Dia seguinte |
| --- | ---: | ---: |
| Tempo | 35 s | 16 a 21 s, sem crescer em 25 dias |
| Pico de memória | 7,1 GB | 4,9 a 6,1 GB |
| Pico de disco | 7,5 GB | 4,6 GB |
| Publicado | 183 MB | 21 MB de tabelas, 86 a 98 de abertas, 1 a 8 de índice |
| Guardado | 183 MB | mais 21 MB e 27 arquivos |

Com o índice de mais 12 meses, 3,3 milhões de linhas, o dia baixa mais 93 MB e leva 1 s a mais. Um ano de tabelas ocupa de 3 a 5 GB (projetado).

| Perguntar | Sergipe | São Paulo | País inteiro |
| --- | ---: | ---: | ---: |
| Primeira busca baixa | 1,2 MB | 20 MB | 99 MB |
| Busca, sem contar a rede | 0,1 s | 0,3 a 0,7 s | 1 a 3 s |
| Mudanças de um dia baixam | 0,2 MB | 4 MB | 21 MB |
| Pico de memória | 0,2 GB | 0,8 GB | 1,1 GB |

`get_tender` baixa 3,4 MB na mediana e até 29 MB em 95% dos casos, e responde em menos de 0,1 s. Juntar os dias de um mês em um arquivo por estado aumentaria muito esse volume: cada pergunta baixaria o mês inteiro.

O pacote macOS tem 31 MB e ocupa 84 MB instalado; o do Windows, 23 e 60 MB, ambos construídos no GitHub. No computador Apple, responde em 0,1 s depois de aberto.
