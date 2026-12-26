# Arquitetura

O Edital Aberto lê o PNCP, guarda o que a fonte não devolve depois e deixa cada pessoa consultar o acervo no próprio computador.

```
PNCP ─┬─▶ coleta ────▶ REGISTRO ─┬─▶ tabelas ─┬─▶ programa MCP ─▶ assistente
      │                 ▲        │            │   no computador    de quem lê
      └─▶ leitura de ───┘        └─▶ busca ───┘   de quem lê
          documentos
```

## Três tipos de dado, três regras

| | Registro | Derivados | Estado |
| --- | --- | --- | --- |
| O que é | O que o PNCP respondeu e o texto lido dos documentos | Tabelas, mudanças, trechos, índice | O que falta ler, o último dia fechado, o que as tabelas ainda não mostram, os originais à espera de leitor melhor |
| Regra | Só recebe arquivos novos | Cada dia acrescenta o seu; um comando refaz tudo | Sobrescrito a cada execução |
| Se for perdido | Não volta: o PNCP não guarda versões | Refaz-se do registro, sem chamar o PNCP | O da coleta refaz-se do registro e das tabelas, sem chamar o PNCP; os originais, com novas leituras, menos os que ele já retirou |
| Formato | Estável: é a única promessa do projeto | De quem o constrói; muda quando preciso | Privado |
| Onde fica | Conjunto de dados versionado, público | Área sem versões, pública | Área sem versões; os originais, em área privada |

O registro tem dois formatos: `responses` ([collection.md](collection.md)) e `pages`, que entra com a leitura de documentos. O texto das páginas é registro, não derivado: o PNCP pode retirar o original.

Para saber se um dado novo pertence ao registro, basta uma pergunta: **se for apagado hoje, dá para obtê-lo amanhã?** Se dá, é derivado.

## Partes

| Parte | Lê | Escreve |
| --- | --- | --- |
| `collect` | PNCP, estado, tabelas do acervo | `responses`, estado |
| `tables` | `responses` do dia | tabelas para consulta |
| `mcp` | tabelas; depois, páginas e índice | nada |
| `documents` | `responses` do dia, documentos pendentes no estado, arquivos do PNCP | `pages`, originais à espera |
| `search` | `pages` do dia, tabelas | trechos e índice |

- As partes só se encontram nos arquivos. Nenhuma chama outra, e cada arquivo tem um só autor.
- `daily` é o que o agendamento roda ([coleta](collection.md#execução-agendada)): chama `collect`, `documents` e `tables` na ordem e leva os arquivos entre uma máquina e a seguinte. Só ele conhece onde são guardados.
- O estado não repete o acervo: guarda só o que falta ler e o que as tabelas ainda não mostram. O seu tamanho segue o trabalho pendente, não os anos de acervo.
- `search` ainda não existe, nem a leitura de páginas pelo `mcp`: a forma da busca nos documentos [está por escolher](product.md#decidido-ainda-não-pronto).
- Uma parte nova lê o registro e acrescenta os próprios derivados. Não pede mudança às outras.
- A pasta e a especificação de uma parte nascem no pull request que a constrói. Não existe pasta, tabela nem coluna reservada para depois.

## O trabalho segue o que mudou

- **A cada hora**, a execução só coleta e lê documentos. Deixa as respostas e as páginas ao lado do estado.
- **Uma vez por dia**, quando as abertas do dia fechado estão em dia, as respostas viram um arquivo do registro e são mescladas por chave no banco DuckLake (`edital.ducklake` + arquivos Parquet em `data/`). Os arquivos pequenos são compactados, as versões anteriores ficam retidas por sete dias para sessões abertas, e os arquivos antigos só saem depois que o catálogo novo é enviado. As páginas do dia entram no registro e alimentam o índice.
- **Uma vez por mês**, os arquivos diários do índice da busca são unidos em um só, ordenado. O registro fica como está.
- **Refazer tudo** é o mesmo SQL aplicado ao registro inteiro, um dia de cada vez, gerando um novo banco DuckLake. Serve para recuperar, corrigir ou acrescentar uma coluna, nunca para o trabalho diário. As tabelas refeitas têm de ser iguais às do dia a dia.

Em 100 execuções ao longo de cinco dias simulados, com dados montados a partir de respostas reais, a transformação levou em média 0,099 s por execução no primeiro dia e 0,083 s no quinto. Refazer tudo de hora em hora baixaria o registro inteiro 24 vezes por dia: 180 GB por dia depois do primeiro ano (projetado).

## Originais dos documentos

| Como o arquivo foi lido | O original |
| --- | --- |
| Todas as páginas tinham texto | é apagado depois da leitura |
| Alguma página foi lida de imagem, ou não pôde ser lida | vai para uma área privada de 90 GB, dos 100 GB que a conta gratuita oferece |

- Com a área cheia, sai primeiro o mais antigo que o PNCP ainda serve. O que ele retirou e o que ninguém conseguiu ler saem por último.
- De todo arquivo ficam o endereço, o resumo criptográfico, o tamanho, o leitor e o modo de leitura de cada página. Um leitor melhor relê essa lista, da área privada ou do PNCP, e acrescenta o texto novo sem apagar o antigo.
- Guardar só as páginas de imagem não economiza: os arquivos digitalizados são digitalizados inteiros. Reduzir a imagem muda de 23% a 30% dos números lidos (medido em 61 páginas).

## Orçamento

Um só modelo para a cadeia inteira. Os volumes nacionais são **medidos**; as cargas são **projetadas** deles e de amostras pequenas. O acervo só segue o que viu aberto, por isso a carga cresce até ficar completa, em cerca de dois anos e meio.

O dia médio conta fins de semana e feriados: um ano são 365 deles. O dia útil tem 1,44 vez o trabalho do médio, e multiplicá-lo por 365 exagera o ano.

| Idade do acervo | Chamadas, dia médio | Dia útil | Dia mais cheio | GB baixados, dia médio | Páginas lidas | Horas de processador |
| --- | --- | --- | --- | --- | --- | --- |
| Primeiro dia | 9.600 | 13.200 | 14.700 | 8 | 57 mil | 1 a 3 |
| Uma semana | 13.300 | 18.600 | 20.900 | 8 | 64 mil | 1 a 3 |
| Um mês | 23.100 | 32.800 | 36.900 | 12 | 95 mil | 2 a 5 |
| Três meses | 37.100 | 53.100 | 59.900 | 15 | 120 mil | 3 a 6 |
| Seis meses | 48.200 | 69.400 | 78.300 | 20 | 160 mil | 4 a 7 |
| Um ano | 54.200 | 78.100 | 88.100 | 23 | 190 mil | 4 a 9 |
| Completo | 63.600 | 91.700 | 103.600 | 28 | 235 mil | 5 a 11 |

- **Só uma parte tem hora:** as listas e as licitações abertas, 9.600 chamadas no dia médio e 13.200 no dia útil, em qualquer idade do acervo. São 4 horas a uma chamada por 1,1 s. O resto espera na fila, com o atraso à vista.
- **Primeira carga:** 26.765 licitações abertas (medido) pedem cerca de 148.000 chamadas e 94.500 arquivos, 118 a 163 GB: 15 horas a 2,8 por segundo, 46 a uma por 1,1 s. Com uma só conexão, a coleta fecha o primeiro dia na segunda noite, depois de 26 execuções de hora em hora (medido em um dia simulado do começo ao fim). Os arquivos levam, a 0,97 MB por segundo, dois a três dias de `documents` (projetado).
- **Recuperação:** com o acervo completo, um dia parado pede 6 horas de chamadas e uma semana, cerca de três dias, a 2,8 por segundo. Uma só conexão, a que foi medida, faz cerca de uma por segundo: com ela, um dia parado some da fila em cerca de dois dias, e uma semana, em cerca de 16, ou 10 com uma execução por hora o dia todo, com as abertas na frente; os arquivos dessa semana, em cerca de 7 dias de `documents` (projetado). Refazer as tabelas de um ano lê de 9 a 11 GB de respostas; em uma simulação de 365 dias nacionais com texto sintético compacto (1,14 milhão de compras, 4,58 milhões de itens e 5,72 milhões de mudanças, 635 MB de respostas), a reconstrução levou 4,4 minutos, 5,22 GB de memória e 0,23 GB de disco com compactação a cada virada de mês; a reconstrução sobre 9 a 11 GB de respostas reais ainda não foi medida.

O que fica guardado, com o acervo completo:

| | Dia médio | Ano | De onde vem |
| --- | ---: | ---: | --- |
| Texto dos documentos | 80 a 88 MB | 29 a 32 GB | projetado |
| Índice da busca | 47 a 52 MB | 17 a 19 GB | projetado |
| Respostas do PNCP | 23 a 30 MB | 9 a 11 GB | 50.500 respostas, as 63.600 chamadas menos os 17.900 arquivos e mais 4.800 listas de arquivos, a 0,5 a 0,6 KB cada, medido em dias montados |
| Tabelas DuckLake (`purchase`, `item`, `result` e `records`) | mínimo ~2,7 MB (estimado 5,5 a 9,3 MB) | mínimo 983 MB (estimado 2,0 a 3,4 GB) | mínimo medido em 365 dias nacionais com `descricao` e `objetoCompra` recombinados mas coluna `data` repetida ([medidas MCP](mcp.md#medidas)); estimativa a partir do dia nacional gravado (156 B/item) e da amostra de Sergipe; demais tabelas (`document`, `contract`, `price_record`, `amendment`, `commitment`, `gap`, `event`, `changes`) e 7 dias de versões retidas ainda não medidos |
| **Total (com tabelas parciais)** | **0,15 a 0,18 GB** | **57 a 66 GB** | no primeiro ano, cerca de dois terços: 38 a 44 GB; sobe com as tabelas e versões ainda não medidas |

O que se baixa do PNCP não fica, fora os originais à espera. Não há cópia separada de licitações abertas: as consultas leem direto das tabelas atuais do banco DuckLake.

O que cada dia pede ao computador na coleta, com respostas gravadas do PNCP e nenhuma chamada a ele. As contratações são inventadas, nos tamanhos medidos. `collect` seguiu as demoras gravadas do PNCP, com uma conexão e uma execução de 50 minutos por hora; as linhas dele contam até não restar nada a ler, e as horas são de relógio.

| | Primeiro dia nacional | Dia médio completo | Dia útil completo |
| --- | ---: | ---: | ---: |
| **Coletar e fechar o dia, `collect`** | | | |
| Chamadas | 86.749, em 29,5 horas | não medido | 70.928, em 20,5 horas |
| Baixa do PNCP | 1,9 GB | não medido | 0,9 GB |
| Memória, coletando e fechando | 0,2 e 1,4 GB | não medido | 0,6 e 1,4 GB |
| Disco temporário | 1,9 GB | não medido | 1,5 GB |

- O passo diário de `tables` particiona as tabelas atuais (`purchase`, `item`, `result`, `document`, `contract`, `price_record`, `amendment`, `commitment`, `gap`) por mês do prazo de encerramento (`part_date`, com fallback para `seen_at`), ordenadas por `(part_date, purchase, entity)` na compactação, `event` por mês de `seen_at` e `changes` por mês de `day`. Ele lê `edital.ducklake` e `records`, descobre o intervalo contínuo de meses (`records.months` e `records.event_months`) das contratações tocadas no dia e baixa os arquivos Parquet ativos desses intervalos (além de arquivos com exclusões pendentes e de qualquer partição com dois ou mais arquivos ativos, para compactação). Como um dia nacional comum toca contratações com prazos espalhados por anos (76 meses de março de 2022 a janeiro de 2100 no dia comum gravado), esse intervalo contínuo cobre quase todo o banco, então o passo diário lê quase o acervo inteiro e seu volume baixado cresce com a idade do banco. Em cada publicação, grava apenas os arquivos novos de `data/`, depois `edital.ducklake` por último, e só então apaga os arquivos que nenhuma versão retida (7 dias) cita mais.
- `collect` lê `lake.records` diretamente do catálogo `edital.ducklake` e, uma vez por dia, `lake.changes` e os cadastros, para saber que órgãos e unidades faltam.
- O passo diário mescla cada dia por chave em uma única transação DuckLake e compacta uma tabela por vez em passos limitados: `ducklake_rewrite_data_files` desce da maior fração ativa de exclusões até `delete_threshold => 0.1` (reescrevendo poucos arquivos por chamada, mais uma passada final em `0.1` para exclusões mantidas no catálogo), seguido de `ducklake_merge_adjacent_files` com `max_compacted_files => 4` em laço (produzindo no máximo quatro arquivos mesclados por chamada, sem ordenar todos os meses de uma vez). Como o DuckLake não mescla arquivos que ainda têm arquivo de exclusão, arquivos diários que recebem exclusões abaixo de 10% permanecem separados (e aumentam o número de pedidos HTTP nas buscas) até atingirem o limite de 10% e serem reescritos; isso evita reescrever todo o banco a cada dia (sem esse limite, um dia comum em um banco de um ano atingiu 34,05 GB de disco temporário).
- Refazer tudo aplica o mesmo SQL a cada dia do registro em ordem, compactando a cada virada de mês com expiração imediata dos snapshots intermediários (pois um banco novo ainda não tem leitores) para evitar acúmulo de arquivos antigos em disco. Uma execução do GitHub dura no máximo 6 horas, e o comando recomeça do zero se for interrompido (retomada incremental ainda não implementada).
- As medições de consulta sobre o banco DuckLake em volume nacional estão em [consulta local por MCP](mcp.md#medidas).

| Recurso gratuito | Oferece | O dia médio completo pede |
| --- | --- | --- |
| Processador do GitHub, 4 por máquina, 20 horas por dia | 80 horas | 5 a 11 |
| Memória e disco da máquina | 16 e 14 GB | nas tabelas DuckLake, 6,26 GB de memória e 5,61 GB de disco temporário medidos em um banco de um dia (dois dias nacionais gravados, 84 mil e 71 mil respostas); em um banco simulado de um ano com peso cheio (2,74 GB, 155,8 B/item) e 12 dias comuns consecutivos tocando 10.132 contratações (itens de 4.134 com 12 itens cada, `item_results` de 2.318) em todos os 14 meses, o passo diário leu quase todo o banco (2,74 a 2,86 GB baixados), publicou 15,6 a 135,1 MB novos em 8,1 a 9,8 s e usou 4,43 a 4,96 GB de memória e 3,47 a 3,65 GB de disco temporário; no dia em que um mês inteiro de `item` (~160 MB) cruzou 10% de exclusões, levou 12,75 s, 6,67 GB de memória, 5,39 GB de disco e publicou 258,2 MB; quando todos os 14 meses de `item` cruzaram 10% juntos e os 14 meses de `result` foram mesclados na mesma execução, a compactação limitada levou 33,15 s, 7,10 GB de memória e 6,16 GB de pico de disco; nos documentos, um arquivo de cada vez |
| Ritmo do PNCP | nada publicado para detalhes | 0,9 chamada por segundo na média |
| Espaço público do Hugging Face | nenhum número prometido | 0,15 a 0,18 GB (com tabelas parciais) |

**Não verificado:** o ritmo do PNCP por horas, a velocidade dos computadores do GitHub para baixar do PNCP e ler documentos, a publicação do registro e das tabelas no Hugging Face, quanto espaço público a conta gratuita aceita e o custo de reconstrução e escrita diária em um acervo real de vários anos com 9 a 11 GB/ano de respostas reais. A primeira semana nacional valida a operação, e os números dela substituem estes. Ela não mostra a carga completa: resultados, contratos e atas chegam com os meses. As mesmas contagens com um, três e seis meses validam o crescimento.

Se faltar recurso, esperam primeiro os arquivos de contratos e atas, 12 dos 28 GB; depois encolhe a área de originais. O registro nunca encolhe.

## Prova em volume nacional

Vale para a mudança que coleta, monta, lê ou consulta o volume do país. Antes de pedir aprovação, a versão exata do pull request roda, sem chamar o PNCP e do começo ao fim, com:

- o primeiro dia nacional e um dia comum, nos tamanhos medidos do [orçamento](#orçamento), montados com respostas gravadas e com páginas cheias, de até 500 registros;
- memória e disco temporário limitados aos da máquina gratuita, para que uma falha pare cedo.

O pull request traz tempo, pico de memória, disco temporário e volume baixado e publicado. Se um dia não rodou ou não terminou, é a primeira coisa que ele diz. Deixar a medida nas máquinas do GitHub ou a primeira semana nacional para depois não dispensa esta prova.

Uma amostra menor serve para falhar antes, não para aprovar.

## Decisões

| Decisão | Por quê | O que a faria mudar |
| --- | --- | --- |
| Guardar a resposta como veio, sem tabela por entidade no registro | As tabelas refazem-se das respostas; um campo ou uma rota nova não muda o formato | - |
| Banco DuckLake (catálogo `edital.ducklake` + Parquet em `data/`) lido com DuckDB, sem servidor | Substitui os arquivos por dia e por estado, `index/`, `open/` e `catalog.json`. Formato aberto com transações, histórico de versões e leitura por endereço HTTPS sem conta nem chave; reduz em mais de 20 vezes o volume baixado em perguntas nacionais por período | Consultas lentas demais em escala nacional, ou necessidade de múltiplos escritores simultâneos |
| Registro em conjunto de dados do Hugging Face, um arquivo por dia; banco DuckLake e estado em buckets | Gratuito para dados públicos; o endereço do host fica em uma única configuração e mover o banco é copiar `edital.ducklake` e `data/` para outro endereço | Um limite de espaço no Hugging Face. O host de reserva escolhido é o Cloudflare R2 (cerca de US$ 1/mês após um ano, exige domínio próprio; nada é contratado sem nova aprovação) |
| Coleta como um comando comum, iniciado de hora em hora pelo GitHub Actions | Gratuito para repositório público, com cada execução à vista nele; o mesmo comando roda em qualquer Linux | Uma restrição do GitHub, ou uma máquina gratuita melhor |
| MCP local, só leitura, sem modelo de IA do projeto | Custo não cresce com leitores; o assistente de quem lê já raciocina | O pedido veio: um endereço na internet com o mesmo programa, em hospedagem gratuita, está [em construção](product.md#decidido-ainda-não-pronto) |
| Busca por palavras em trechos curtos, com formulações escritas pelo assistente | Em 1.336 editais, achou 86% das correspondências conhecidas com 5 formulações e 92% com 13; a frase do usuário achou 45%. Nenhuma pessoa conferiu o gabarito | A comparação, ainda por fazer, das formas de levar os PDFs a tabelas SQL; ou ganho de vetores provado em dados nacionais |
| Nenhum serviço que possa cobrar | Custo zero é obrigatório | - |

## Risco em aberto

Os termos do GitHub restringem o Actions a desenvolver e testar o projeto do repositório. Nenhuma máquina gratuita fora dos serviços de CI está garantida. Se o GitHub restringir a coleta, o acervo continua legível, mostra a idade do último dia fechado e o comando recomeça em outra máquina a partir do registro.

## O que entra neste repositório

Código, estas especificações e testes de regressão com respostas e arquivos reais do PNCP. Estudos, textos de páginas e conjuntos de avaliação ficam fora; um comando de avaliação baixa a versão de que precisa e confere o resumo criptográfico.
