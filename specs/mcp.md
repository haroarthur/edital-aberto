# Tabelas e consulta local

Atende à busca e à consulta estruturada de [produto](product.md#capacidades). Não lê texto de documentos nem chama o PNCP. A coleta diária publica os arquivos.

## Tabelas

`tables destino --day responses/AAAA/MM/DD.parquet` lê as respostas de um dia e mescla por chave no banco DuckLake (`edital.ducklake` + arquivos Parquet em `data/`). Nunca lê respostas de dias anteriores. `--published` diz onde está o banco publicado até a véspera, quando não está no destino, e recusa um lugar sem `edital.ducklake`; `--report` traz o resultado da coleta do dia. `tables destino-novo --rebuild responses` aplica o mesmo SQL a cada dia, em ordem, e gera um banco com as mesmas tabelas.

A primeira publicação diária com as tabelas de notas e partes da ata cria ambas no catálogo anterior. A consulta continua funcionando antes disso, sem essas linhas. Se uma atualização também exigir refazer colunas dos dias antigos, quem opera a publicação do acervo roda uma só reconstrução a partir de `responses`, com todas as mudanças já no mesmo código, antes de trocar o catálogo publicado. Uma reconstrução não lê o PNCP e não cria dados de rotas nunca consultadas.

| Arquivo | Conteúdo | Vida |
| --- | --- | --- |
| `edital.ducklake` | catálogo SQL do DuckLake (transações, versões, metadados `archive`, `records`, `changes` e tabelas por entidade) | reescrito por último a cada dia |
| `data/main/<entidade>/.../*.parquet` | arquivos Parquet particionados por ano e mês de `part_date` (prazo de encerramento nas nove tabelas de estado atual), de `seen_at` em `event` e de `day` em `changes`, com as colunas tipadas de `model/fields.csv` | mesclados por chave; as nove tabelas de estado atual são ordenadas por `(part_date, purchase, entity)` na compactação; arquivos antigos limpos após retenção de 7 dias |
| `fields.csv` | o [dicionário de campos](model.md#campos) | reescrito a cada dia |

- Quem lê anexa `edital.ducklake` em modo somente leitura pelo endereço HTTPS (sem conta nem chave) ou pela pasta local, com `DATA_PATH` apontando para `data/` no mesmo endereço. Mover o acervo para outro host é copiar `edital.ducklake` e `data/` e trocar o endereço em `--data`.
- Publicar é enviar os arquivos novos em `data/`, depois `fields.csv` e `edital.ducklake` por último, e só então apagar de `data/` os arquivos que nenhuma versão retida cita mais. As versões anteriores ficam retidas por 7 dias para não interromper sessões abertas. Refazer tudo cria outra construção, com outro `build`.
- `days` (em `archive`) e a pasta `responses` têm os mesmos dias. Um dia do calendário sem arquivo não é erro: as respostas dele estão no arquivo seguinte.
- Em `records`, há uma linha mesclada por número de controle (`control`). `seen_at` é a última resposta guardada em que uma lista, o endereço do registro ou uma parte dele respondeu, ou em que o endereço disse que ele não existe. `digest` resume a linha da última lista que o mostrou. `history_at` é a última vez que o histórico foi lido até a última página, com a hora da primeira.
- Um registro fora do PNCP volta quando uma lista o mostra, mesmo com a linha de antes. Se o histórico lido nesse dia ou depois ainda termina em exclusão, ele continua excluído.
- Um dia só entra depois do último publicado, com todas as respostas do arquivo, qualquer que seja a data delas. Nenhuma pode ser mais velha que as dos dias já publicados.
- Há uma tabela por entidade do [modelo](model.md#entidades) e uma de `gap` (lacunas), além de `records`, `changes` e `archive`, com uma coluna tipada para cada campo do dicionário.
- Cada linha guarda o registro do PNCP inteiro, o endereço e a hora da resposta. A resposta mais nova de um endereço substitui a anterior: o que saiu dela sai da tabela atual e fica em `changes` como retirado.
- Só o PNCP tira um registro ou uma linha, e a tabela abaixo diz como. Qualquer outra resposta é falha: vira lacuna e não apaga nada, mesmo com código 200, se a forma não é a do endereço. Os empenhos e as partes envolvidas de uma ata vêm em páginas. Uma lista incompleta não substitui o que já está publicado.
- Uma falha é lacuna só até o mesmo endereço responder, ainda que com nada.
- Uma repetição sem diferença não é mudança. O primeiro valor lido não prova qual era o anterior. Um evento do histórico é mudança uma vez, quando o histórico é lido até a última página.
- Como o banco DuckLake guarda o estado atual de todas as contratações (abertas e encerradas), `list_changes` e `get_tender` trazem o valor anterior real de cada campo alterado em `changes`. O histórico completo de eventos fica em `event`, e versões anteriores das tabelas ficam acessíveis por snapshot durante a janela de retenção de 7 dias.
- Entram as compras com prazo de proposta depois do primeiro dia do registro. O que já entrou continua.

| O PNCP respondeu | O que sai |
| --- | --- |
| Histórico lido inteiro, com a exclusão do próprio registro no fim | o registro, na data do evento (`gone_by` = `history`) |
| 404, 410 ou 422 no endereço do registro | o registro, na hora da resposta (`address`) |
| O endereço do registro responde, e nenhuma lista o mostrou nesse dia | nada: a licitação continua aberta. O índice anota que saiu das listas (`list`), e `get_tender` diz isso em `fora_das_listas` |
| Lista de itens, arquivos, resultados, termos, empenhos, notas ou partes da ata sem uma linha que tinha, ou 204, 404, 410 ou 422 no início da leitura | a linha, como retirada |

## Consulta

O programa MCP responde por stdio, com DuckDB (extensões `ducklake` e `httpfs`), anexando `edital.ducklake` em modo somente leitura direto pelo endereço HTTPS (sem conta nem chave) ou por pasta local. Em seguida fecha o acesso externo (`enable_external_access = false`) e tranca a configuração (`lock_configuration = true`) antes de qualquer consulta.

As extensões do DuckDB ficam guardadas em `~/Library/Caches/edital-aberto/extensions` no macOS, `%LOCALAPPDATA%\edital-aberto\extensions` no Windows e `~/.cache/edital-aberto/extensions` no Linux. A pasta pode ser apagada a qualquer momento. Sem rede, o programa não responde a um acervo remoto.

| Ferramenta | Lê |
| --- | --- |
| `search`: palavras e filtros de lugar, órgão, modalidade, prazo, valor e benefício, e quem venceu cada item encontrado | `records`, `purchase`, `item`, `result` e `gap` do banco DuckLake |
| `get_tender`: número de controle, de qualquer estado e época | `records`, tabelas da contratação e `changes` |
| `list_changes`: desde uma data | `changes` nos dias e estados pedidos, até 200 dias de estados por vez (200 dias de um estado ou 7 do país) |
| `query`: um `SELECT` sobre as abertas ou um período | visões tipadas sobre o banco DuckLake |
| `fields`: os campos de uma entidade e o significado de cada um | nada: o dicionário vai no programa |

`query` alcança as tabelas do [modelo](model.md), com as colunas tipadas, e as visões `invoice_item`, `price` e `contract_item_deduced`. `get_tender` devolve as mesmas, cada linha com o nome da sua.

- Aberta quer dizer divulgada e com prazo que não venceu na hora da pergunta, mesmo que as propostas ainda não tenham começado.
- As palavras estão no objeto, ou em um mesmo item que o objeto completa. O filtro de benefício vale para esse mesmo item.
- Toda resposta diz os estados, os dias, o atraso da edição, as listas sem resposta ou incompletas, as lacunas e quantos bytes baixou. Cada contratação traz número de controle, endereço no PNCP e última verificação. Um total de `query` não recebe endereço de contratação.
- Uma resposta tem até 40.000 caracteres e diz de onde continuar.
- O SQL alcança apenas o banco DuckLake anexado em modo somente leitura. O DuckDB fecha outros arquivos, rede e extensões (`enable_external_access = false`) e tranca a própria configuração (`lock_configuration = true`) antes da primeira pergunta. Limites: 1 GB de memória do DuckDB, nenhum arquivo temporário e 20 segundos.

## Período

Sem período, `search` e `query` leem só as abertas. Com `since`, e `until` se não for até hoje, alcançam toda contratação cujo fim das propostas está no período, aberta ou encerrada, para saber quem venceu, por quanto, em que item, órgão e lugar.

- As linhas vêm das tabelas dos dias que mudaram cada contratação, não só dos dias do período: os itens foram lidos antes do prazo e os resultados saem depois. `dias_lidos` diz quais.
- As visões por período e de abertas filtram `part_date` do primeiro ao último dia de encerramento (`deadline::DATE`) das licitações em escopo, pulando meses fora desse intervalo e grupos de linhas fora das datas nos meses de borda (apenas `get_tender` e o escritor diário usam `records.months`). Como todas as tabelas atuais de uma licitação ficam na partição do mês do seu prazo, licitações abertas ou no período que foram vistas meses antes não abrem partições de meses já encerrados. Contratações encerradas antes do primeiro dia do acervo não entram (e a resposta avisa em `fora`). As excluídas do PNCP não entram.
- A resposta diz ainda quantas contratações não têm resultado publicado, quantas não têm itens lidos e quantas têm lacuna.
- As visões trazem as tabelas de estado atual (`purchase`, `item`, `result`, `document`, `contract`, `price_record`, `amendment`, `commitment`, `invoice`, `price_record_party`, `gap`), sem o histórico (`event`).
- `search` põe em cada item encontrado até cinco vencedores, com preço unitário, unidade, quantidade, data e `tipo`. Para procurar por vencedor, use `query`.
- O programa não soma nem tira média de preços. A descrição de `query` manda o assistente agrupar por `tipo` e `unidadeMedida`; o SQL que ele escreve não é conferido.

**Limite.** Uma pergunta por período lê até 120 dias. Um período maior é recusado antes de ler os arquivos de dados, informando o `since` mais antigo que cabe. O limite vem das medições em escala nacional abaixo (limite de 1 GB de memória do leitor e 0,1 s por pedido HTTP): em um acervo de um ano com descrições e objetos recombinados, 120 dias respondem em 8,69 s (`query`) e 14,81 s (`search`), enquanto 365 dias estouram 1 GB de memória.

## Instalação

O `.mcpb` usa o formato 0.4 com o runtime `uv`: um único arquivo serve para macOS (Intel e Apple silicon), Windows e Linux. Ele carrega o manifesto, `pyproject.toml` (Python 3.13, DuckDB e `tzdata`), o código do servidor MCP e o dicionário de campos. Na primeira instalação, o runtime `uv` do assistente baixa o Python 3.13 e as dependências em um ambiente isolado, sem exigir Python pré-instalado. Para gerar o arquivo em qualquer sistema com Python 3.13: `python scripts/build_mcpb.py edital-aberto.mcpb`. Abra o arquivo no Claude Desktop e informe o endereço do acervo e as siglas dos estados, ou `BR`. O endereço público depende da primeira publicação.

## Medidas

O orçamento do acervo está em [arquitetura](architecture.md#orçamento). Cada linha abaixo é uma pergunta de uma sessão nova do `Reader` (limite de 1 GB de memória, 8 linhas de execução, acesso externo fechado), por HTTP com 0,1 s de latência simulada por pedido. As linhas sem observação de escritas diárias foram medidas sobre um acervo DuckLake carregado em bloco com descrições e objetos recombinados a partir de textos reais do PNCP (`item.descricao` a 40,9 bytes comprimidos/linha e `purchase.objetoCompra` a 17,1 bytes/linha aqui, contra 50 a 58 bytes e 73 a 86 bytes nas amostras reais; 147 mil compras, 1,7 milhão de itens e 994 mil resultados em 47 dias; 1,14 milhão de compras, 13,4 milhões de itens e 7,72 milhões de resultados em 365 dias). As três últimas linhas foram medidas sobre o acervo de 365 dias com coluna `data` reconstruída (2,74 GB) após 12 escritas diárias consecutivas sob a regra de 10% de exclusões; como cada dia simulado adicionou apenas 500 licitações novas, a busca de abertas nessas linhas cobre apenas 5.373 licitações abertas (contra 31.334 antes dessas 12 escritas) e subestima um dia nacional comum. A linha de prazos reais usa os dois dias nacionais gravados (27,5 mil abertas em 41 meses futuros até 2099, com descrições repetidas). O acervo em produção ainda não foi medido.

| Pergunta | Acervo | Licitações | Baixa | Pedidos HTTP | Tempo (0,1 s/pedido) |
| --- | --- | ---: | ---: | ---: | ---: |
| `search` abertas nacional | 47 dias (125,7 MB) | 31.202 | 33,33 MB | 92 | 7,31 s |
| `query` nacional, 30 dias | 47 dias (125,7 MB) | 93.516 | 13,03 MB | 115 | 5,11 s |
| `search` nacional, 30 dias | 47 dias (125,7 MB) | 93.516 | 68,21 MB | 126 | 8,48 s |
| `search` abertas (prazos reais, 41 meses futuros; texto repetido) | 2 dias nacionais (184,2 MB) | 22.558 | 17,16 MB | 600 | 13,64 s |
| `search` abertas nacional | 365 dias (983,0 MB) | 31.250 | 30,19 MB | 102 | 8,66 s |
| `query` nacional, 30 dias | 365 dias (983,0 MB) | 94.076 | 27,92 MB | 152 | 6,06 s |
| `search` nacional, 30 dias | 365 dias (983,0 MB) | 94.076 | 88,91 MB | 163 | 9,39 s |
| `query` nacional, 90 dias | 365 dias (983,0 MB) | 281.933 | 36,51 MB | 305 | 7,70 s |
| `query` nacional, 120 dias | 365 dias (983,0 MB) | 376.032 | 40,77 MB | 380 | 8,69 s |
| `search` nacional, 120 dias | 365 dias (983,0 MB) | 376.032 | 247,66 MB | 369 | 14,81 s |
| `query` nacional, 365 dias | 365 dias (983,0 MB) | 1.144.275 | 44,28 MB | 418 | estourou 1 GB de memória |
| `search` abertas nacional (após 12 dias diários, regra de 10%) | 365 dias (2,74 GB, 178 arquivos / 59 exclusões) | 5.373 | 16,74 MB | 156 | 9,75 s |
| `query` nacional, 30 dias (após 12 dias diários, regra de 10%) | 365 dias (2,74 GB, 178 arquivos / 59 exclusões) | 87.937 | 32,39 MB | 291 | 8,34 s |
| `search` nacional, 30 dias (após 12 dias diários, regra de 10%) | 365 dias (2,74 GB, 178 arquivos / 59 exclusões) | 87.937 | 79,83 MB | 343 | 12,16 s |

O pacote `.mcpb` único tem cerca de 35 KB. Cada frase a seguir é uma execução nas máquinas do GitHub, sem Python no caminho: no Mac Intel baixou 38,5 MB (21,5 MiB de Python e 15,2 MiB de DuckDB), gravou 109 MB de Python e ambiente em disco, mais 91 MB de cache, e usou 129 MB de memória ao responder, em 4,8 s; no Mac Apple silicon baixou 37,2 MB (21,9 MiB e 13,6 MiB), gravou 106 MB de Python e ambiente, mais 83 MB de cache, e usou 138 MB de memória, em 1,7 s; no Windows baixou 35,4 MB (21,4 MiB de Python e 12,4 MiB de DuckDB), gravou 103 MB de Python e ambiente, mais 78 MB de cache, e usou 125 MB de memória, em 6,0 s. Na primeira consulta, o DuckDB baixa ainda as extensões `ducklake` e `httpfs` para a pasta de cache local.

