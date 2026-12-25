# Tabelas e consulta local

Atende à busca e à consulta estruturada de [produto](product.md#capacidades). Não lê texto de documentos nem chama o PNCP. A coleta diária publica os arquivos.

## Tabelas

`tables destino --day responses/AAAA/MM/DD.parquet` lê as respostas de um dia e mescla por chave no banco DuckLake (`edital.ducklake` + arquivos Parquet em `data/`). Nunca lê respostas de dias anteriores. `--published` diz onde está o banco publicado até a véspera, quando não está no destino, e recusa um lugar sem `edital.ducklake`; `--report` traz o resultado da coleta do dia. `tables destino-novo --rebuild responses` aplica o mesmo SQL a cada dia, em ordem, e gera um banco com as mesmas tabelas.

| Arquivo | Conteúdo | Vida |
| --- | --- | --- |
| `edital.ducklake` | catálogo SQL do DuckLake (transações, versões, metadados `archive`, `records`, `changes` e tabelas por entidade) | reescrito por último a cada dia |
| `data/main/<entidade>/.../*.parquet` | arquivos Parquet particionados por ano e mês de `seen_at` (e `day` em `changes`), com as colunas tipadas de `model/fields.csv` | mesclados por chave, compactados e limpos após retenção de 7 dias |
| `fields.csv` | o [dicionário de campos](model.md#campos) | reescrito a cada dia |

- Quem lê anexa `edital.ducklake` em modo somente leitura pelo endereço HTTPS (sem conta nem chave) ou pela pasta local, com `DATA_PATH` apontando para `data/` no mesmo endereço. Mover o acervo para outro host é copiar `edital.ducklake` e `data/` e trocar o endereço em `--data`.
- Publicar é enviar os arquivos novos em `data/`, depois `fields.csv` e `edital.ducklake` por último, e só então apagar de `data/` os arquivos que nenhuma versão retida cita mais. As versões anteriores ficam retidas por 7 dias para não interromper sessões abertas. Refazer tudo cria outra construção, com outro `build`.
- `days` (em `archive`) e a pasta `responses` têm os mesmos dias. Um dia do calendário sem arquivo não é erro: as respostas dele estão no arquivo seguinte.
- Em `records`, há uma linha mesclada por número de controle (`control`). `seen_at` é a última resposta guardada em que uma lista, o endereço do registro ou uma parte dele respondeu, ou em que o endereço disse que ele não existe. `digest` resume a linha da última lista que o mostrou. `history_at` é a última vez que o histórico foi lido até a última página, com a hora da primeira.
- Um registro fora do PNCP volta quando uma lista o mostra, mesmo com a linha de antes. Se o histórico lido nesse dia ou depois ainda termina em exclusão, ele continua excluído.
- Um dia só entra depois do último publicado, com todas as respostas do arquivo, qualquer que seja a data delas. Nenhuma pode ser mais velha que as dos dias já publicados.
- Há uma tabela por entidade do [modelo](model.md#entidades) e uma de `gap` (lacunas), além de `records`, `changes` e `archive`, com uma coluna tipada para cada campo do dicionário.
- Cada linha guarda o registro do PNCP inteiro, o endereço e a hora da resposta. A resposta mais nova de um endereço substitui a anterior: o que saiu dela sai da tabela atual e fica em `changes` como retirado.
- Só o PNCP tira um registro ou uma linha, e a tabela abaixo diz como. Qualquer outra resposta é falha: vira lacuna e não apaga nada, mesmo com código 200, se a forma não é a do endereço. Os empenhos vêm em páginas que dizem quantas faltam, e a lista só conta depois de lida a última.
- Uma falha é lacuna só até o mesmo endereço responder, ainda que com nada.
- Uma repetição sem diferença não é mudança. O primeiro valor lido não prova qual era o anterior. Um evento do histórico é mudança uma vez, quando o histórico é lido até a última página.
- O dia não relê os anteriores, e por isso não tem os valores antigos de uma licitação encerrada. Se a compra, um contrato ou uma ata mudou, a linha diz que mudou e só traz de antes o prazo e a situação da compra, que o índice guarda. O que mudou nos itens, arquivos, resultados, termos e empenhos está nos eventos do histórico. `get_tender` compara os dias da licitação e diz de quê para quê, e o que saiu.
- Entram as compras com prazo de proposta depois do primeiro dia do registro. O que já entrou continua.

| O PNCP respondeu | O que sai |
| --- | --- |
| Histórico lido inteiro, com a exclusão do próprio registro no fim | o registro, na data do evento (`gone_by` = `history`) |
| 404, 410 ou 422 no endereço do registro | o registro, na hora da resposta (`address`) |
| O endereço do registro responde, e nenhuma lista o mostrou nesse dia | nada: a licitação continua aberta. O índice anota que saiu das listas (`list`), e `get_tender` diz isso em `fora_das_listas` |
| Lista de itens, arquivos, resultados, termos ou empenhos sem uma linha que tinha, ou 204, 404, 410 ou 422 nesse endereço | a linha, como retirada |

## Consulta

O programa MCP responde por stdio, com DuckDB (extensões `ducklake` e `httpfs`), anexando `edital.ducklake` em modo somente leitura direto pelo endereço HTTPS (sem conta nem chave) ou por pasta local. Em seguida fecha o acesso externo (`enable_external_access = false`) e tranca a configuração (`lock_configuration = true`) antes de qualquer consulta.

As extensões do DuckDB ficam guardadas em `~/Library/Caches/edital-aberto/extensions` no macOS, `%LOCALAPPDATA%\edital-aberto\extensions` no Windows e `~/.cache/edital-aberto/extensions` no Linux. A pasta pode ser apagada a qualquer momento. Sem rede, o programa não responde a um acervo remoto.

| Ferramenta | Lê |
| --- | --- |
| `search`: palavras e filtros de lugar, órgão, modalidade, prazo, valor e benefício, e quem venceu cada item encontrado | `records`, `purchase`, `item`, `result` e `gap` do banco DuckLake |
| `get_tender`: número de controle, de qualquer estado e época | `records`, tabelas da contratação e `changes` |
| `list_changes`: desde uma data | `changes` nos dias e estados pedidos, até 31 dias por vez |
| `query`: um `SELECT` sobre as abertas ou um período | visões tipadas sobre o banco DuckLake |
| `fields`: os campos de uma entidade e o significado de cada um | nada: o dicionário vai no programa |

`query` alcança as tabelas do [modelo](model.md), com as colunas tipadas, e as duas formas calculadas, `price` e `contract_item_deduced`. `get_tender` devolve as mesmas, cada linha com o nome da sua.

- Aberta quer dizer divulgada e com prazo que não venceu na hora da pergunta, mesmo que as propostas ainda não tenham começado.
- As palavras estão no objeto, ou em um mesmo item que o objeto completa. O filtro de benefício vale para esse mesmo item.
- Toda resposta diz os estados, os dias, o atraso da edição, as listas sem resposta ou incompletas, as lacunas e quantos bytes baixou. Cada contratação traz número de controle, endereço no PNCP e última verificação. Um total de `query` não recebe endereço de contratação.
- Uma resposta tem até 40.000 caracteres e diz de onde continuar.
- O SQL alcança só os arquivos baixados. O DuckDB fecha outros arquivos, rede e extensões, e tranca a própria configuração antes da primeira pergunta. Limites: 1 GB de memória do DuckDB, nenhum arquivo temporário e 20 segundos.

## Período

Sem período, `search` e `query` leem só as abertas. Com `since`, e `until` se não for até hoje, alcançam toda contratação cujo fim das propostas está no período, aberta ou encerrada, para saber quem venceu, por quanto, em que item, órgão e lugar.

- As linhas vêm das tabelas dos dias que mudaram cada contratação, não só dos dias do período: os itens foram lidos antes do prazo e os resultados saem depois. `dias_lidos` diz quais.
- O índice é lido a partir do mês de `since`, ou do último mês publicado. Fica de fora a contratação em que nada mudou desde antes desse mês: o acervo não viu resultado dela. A resposta diz isso em `fora`, e também que encerradas antes do primeiro dia do acervo não entram. As excluídas do PNCP não entram.
- A resposta diz ainda quantas contratações não têm resultado publicado, quantas não têm itens lidos e quantas têm lacuna.
- As tabelas são as das abertas, sem o histórico.
- `search` põe em cada item encontrado até cinco vencedores, com preço unitário, unidade, quantidade, data e `tipo`. Para procurar por vencedor, use `query`.
- O programa não soma nem tira média de preços. A descrição de `query` manda o assistente agrupar por `tipo` e `unidadeMedida`; o SQL que ele escreve não é conferido.

**Limite.** Uma pergunta por período lê até 180 dias (elevado do limite anterior de 48 dias do país inteiro após a migração para DuckLake). Um período maior é recusado antes de ler os arquivos de dados, informando o `since` mais antigo que cabe. O limite vem das medições em escala nacional com limite de 1 GB de memória do leitor.

## Instalação

O `.mcpb` usa o formato 0.4 com o runtime `uv`: um único arquivo serve para macOS (Intel e Apple silicon), Windows e Linux. Ele carrega o manifesto, `pyproject.toml` (Python 3.13, DuckDB e `tzdata`), o código do servidor MCP e o dicionário de campos. Na primeira instalação, o runtime `uv` do assistente baixa o Python 3.13 e as dependências em um ambiente isolado, sem exigir Python pré-instalado. Para gerar o arquivo em qualquer sistema com Python 3.13: `python scripts/build_mcpb.py edital-aberto.mcpb`. Abra o arquivo no Claude Desktop e informe o endereço do acervo e as siglas dos estados, ou `BR`. O endereço público depende da primeira publicação.

## Medidas

O que montar as tabelas pede, e quanto elas crescem, está no [orçamento](architecture.md#orçamento). As perguntas abaixo foram feitas ao programa aberto como o assistente o abre, por HTTPS no mesmo computador, a um acervo montado com respostas gravadas em dezembro de 2026: o primeiro dia nacional, um dia médio e um dia útil, com três anos de índice. O computador é um Apple com quatro linhas de execução. O acervo real ainda não foi medido.

| | Sergipe | São Paulo | País inteiro |
| --- | ---: | ---: | ---: |
| Licitações abertas | 244 | 4.635 | 22.662 |
| A primeira pergunta baixa | 0,8 MB | 17 MB | 80 MB |
| A primeira resposta, sem contar a rede | 0,1 s | 0,3 a 0,6 s | 1 a 3 s |
| Outra sessão no mesmo dia baixa | só o catálogo, 1 KB | só o catálogo | só o catálogo |
| No dia seguinte, a primeira pergunta baixa | 0,8 MB | 16 MB | 77 MB |
| Mudanças de um dia útil baixam | 0,3 MB | 4,7 MB | 25 MB |
| Pico de memória | 0,2 GB | 0,6 GB | 0,9 GB |
| Fica no computador, com a busca, as mudanças e três contratações | 2 MB | 45 MB | 137 MB |

### Medidas com período

Cada linha é uma pergunta de uma sessão nova, sem nada guardado, por HTTPS no mesmo computador (Apple com 18 linhas de execução e 64 GB). O acervo tem o primeiro dia nacional e 46 dias comuns, montados das respostas gravadas, sem chamar o PNCP. O tempo não inclui a rede: uma pergunta do país pede mais de 11 mil arquivos.

| Pergunta | Encerradas no período | Baixa | Tempo | Pico de memória |
| --- | ---: | ---: | ---: | ---: |
| `search`, Sergipe, 30 dias | 17 | 14 MB | 0,9 s | 0,2 GB |
| `search`, São Paulo, 30 dias | 326 | 69 MB | 1,4 s | 0,7 GB |
| `search`, país, 30 dias | 1.422 | 494 MB | 21 s | 2,3 GB |
| `query`, país, 47 dias | 18.085 | 500 MB | 19 s | 1,9 GB |

Com 121 dias no acervo, São Paulo sozinho, o estado maior, baixou 162 MB, respondeu em 4 s e usou 0,8 GB: é o limite de dias de um estado. O país, com os 121 dias, chegou a 1,1 GB baixados, 67 s e 3,9 GB, e por isso o limite total para antes. Os dias comuns do acervo montado repetem as mesmas contratações: o acervo real ainda não foi medido, e o índice dele, com mais meses e mais contratações, pesará mais.

`get_tender` baixa as tabelas do estado em cada dia em que a contratação mudou: por dia, cerca de 0,5 MB no estado mediano e até 4,7 MB em São Paulo. O primeiro dia nacional pesa mais, 2,3 e 21 MB. Um número antigo pede também a parte dele no índice de cada mês, até 6 MB em três anos. Na segunda vez, não baixa nada e responde em 0,1 s. Juntar os dias de um mês em um arquivo por estado faria cada pergunta baixar o mês inteiro.

O pacote `.mcpb` único tem 35 KB. Cada frase é uma execução nas máquinas do GitHub, sem Python no caminho. O que o `uv` baixou, o que ficou em disco e a memória da resposta são medidas distintas. No Mac Intel baixou 38,5 MB (21,5 MiB de Python e 15,2 MiB de DuckDB), gravou 109 MB de Python e ambiente em disco, mais 91 MB de cache, e usou 129 MB de memória ao responder, em 4,8 s. No Mac Apple silicon baixou 37,2 MB (21,9 MiB e 13,6 MiB), gravou 106 MB de Python e ambiente, mais 83 MB de cache, e usou 138 MB de memória, em 1,7 s. No Windows baixou 35,4 MB (21,4 MiB de Python e 12,4 MiB de DuckDB), gravou 103 MB de Python e ambiente, mais 78 MB de cache, e usou 125 MB de memória, em 6,0 s. Depois de instalado, abre e responde em 0,36 s com 69 MB de memória no Mac Intel, 0,20 s com 93 MB no Mac Apple silicon e 0,45 s com 79 MB no Windows; no computador Apple local, em 0,1 s.

Um arquivo por entidade, com as colunas do dicionário ao lado de `data`, pesa mais que um arquivo por estado só com `data`. Os dois formatos foram montados e consultados com o primeiro dia nacional e um dia comum, de respostas gravadas, no mesmo computador:

| | Só `data` | Um por entidade, com colunas |
| --- | ---: | ---: |
| `tables`, primeiro dia: tempo, memória, disco temporário | 25 s, 4,9 GB, 4,3 GB | 34 s, 5,6 GB, 4,4 GB |
| `tables`, dia comum: tempo, memória, disco temporário | 10 s, 5,0 GB, 3,3 GB | 16 s, 5,3 GB, 2,9 GB |
| Publica no primeiro dia e no dia comum | 58 e 30 MB, em 155 arquivos | 95 e 51 MB, em 615 arquivos |
| Primeira busca no país: baixa e pedidos | 22 MB, 28 | 37 MB, 244 |
| Primeira busca em São Paulo: baixa | 4,9 MB | 8,0 MB |
| Mudanças desde o dia comum, no país | 6,6 MB | 13 MB |
| Pico de memória da consulta no país | 0,75 GB | 0,99 GB |

Os volumes publicados do [orçamento](architecture.md#orçamento) foram medidos com só `data` e sobem na mesma proporção, de 1,6 a 1,7 vez.

