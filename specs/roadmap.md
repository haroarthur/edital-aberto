# Roteiro

Os marcos dizem o que uma pessoa passa a poder fazer; as partes são as tarefas que o constroem. Cada parte nomeia a especificação que implementa e a capacidade a que serve.
A base de dados nacional, confiável e atualizada todo dia, vem primeiro. Coleta, documentos, indexação, consulta e capacidades de IA são frentes paralelas, e cada uma só espera pelo que de fato usa.
Custo recorrente zero é obrigatório: nenhum marco, parte ou dependência tem passo pago ([decisions.md](decisions.md), D16).

## Marcos

| Marco | O que passa a existir | Prova de saída | Partes |
| --- | --- | --- | --- |
| **M0. Especificações** | `specs/` e os casos de aceite no repositório | O pull request das especificações é aprovado | `land-specs` |
| **M1. Acervo vivo** | Toda contratação aberta do país, com itens e o texto por página de cada documento, e, depois que encerra, com atas, contratos e resultados, coletada por uma máquina gratuita e publicada em arquivos abertos, com as lacunas e as páginas não lidas declaradas | Para um dia fechado, o total do acervo bate com o do PNCP ou a diferença está listada; uma execução morta é retomada sem perda; o cabeçalho "BDI 23,54%" está nas 29 páginas do orçamento de teste; o mesmo comando deixa o mesmo acervo em um contêiner de 2 processadores e 4 GB; nada rodou no computador do mantenedor | `source-probe`, `archive-store`, `documents`, `collector`, `daily-run`, `first-load` |
| **M2. Perguntar** | Qualquer agente em computador pergunta ao acervo pelo programa MCP local e recebe respostas com a página | As cinco perguntas reais do produto, cada uma escrita sobre uma contratação do acervo que mostre a mesma situação, e as 14 do ensaio de ferramentas são respondidas com citação por um agente que nunca viu o código; uma lista por exigência que só os documentos dizem traz o trecho de cada contratação e o que não foi lido | `search-index`, `facts`, `mcp-local`, `acceptance-run`, `retire-old-code` |
| **M3. Lembrar e copiar** | Mudanças com antes e depois; histórico de resultados começando a encher; segunda cópia restaurável em outro provedor | Uma contratação cuja data mudou mostra a antiga, a nova e quando cada uma foi vista; alguém só com a cópia chega aos mesmos fatos | `second-copy` e dias de coleta |
| **M4. Fechar as perdas sem custo** | O que a medição sustentar: candidatos de modelo por condição; a busca medida em dados nacionais e a decisão sobre vetores | Cada número medido está na especificação; uma etapa ligada cabe em máquina gratuita, e o acervo mostra o que ela fez e o que falta | `candidate-stage`, `search-check` |

Estimativa, no ritmo de uma tripulação de IA com partes em paralelo: M0 no mesmo dia da aprovação; M1 e M2 em cerca de uma semana, na qual a primeira carga das abertas pede de 15 a 46 horas de chamadas (estimado); M3 pede ao menos uma semana de versões reais; M4 começa quando a primeira carga termina.

## Frentes de trabalho

Seis frentes, quinze partes. Uma parte existe quando começa em outro momento, tem prova própria ou pede consentimento próprio.

| Frente | Partes, em ordem | Espera por |
| --- | --- | --- |
| Especificações | `land-specs` | nada |
| Base de dados (guardar) | `source-probe`; `archive-store` → `collector` → `daily-run` → `first-load` → `second-copy` | `land-specs`; `collector` usa `documents`; `daily-run` espera `source-probe` |
| Documentos (ler) | `documents` | `land-specs` |
| Indexação (buscar) | `search-index` → `search-check` | `archive-store`, `documents`; a medição espera `first-load` |
| Capacidades de IA (entender) | `facts` → `candidate-stage` | `search-index`; a etapa espera `first-load` |
| Consulta (perguntar) | `mcp-local` → `acceptance-run`; `retire-old-code` | `search-index`; o aceite espera `first-load` e `facts` |

O contrato de dados de `archive-store` nasce com tudo o que a visão pede: cada resposta distinta, uma tabela versionada por entidade, eventos, vínculos, fatos com método e citação e as colunas de candidato, o texto em trechos, alcance da leitura, páginas com o leitor que leu cada uma, e o manifesto com todos os endereços. Entidades que ainda não são coletadas entram pelo mesmo padrão, e toda resposta fica guardada: uma tabela nova se refaz do registro. Nenhuma capacidade posterior pede redesenho do acervo.

```
ordem de início      1             2               3              4             5                6
Especificações       land-specs
Base de dados        source-probe  archive-store   collector      daily-run     first-load       second-copy
Documentos                         documents
Indexação                                          search-index                                  search-check
Capacidades de IA                                                 facts                          candidate-stage
Consulta                                                          mcp-local     retire-old-code  acceptance-run
```

Uma parte começa quando as partes de que precisa, todas em colunas anteriores, terminam. Nenhuma medição segura a construção da base de dados.

## Partes

| Parte | Entrega | Precisa de | Especificação | Revisão cuidadosa |
| --- | --- | --- | --- | --- |
| `land-specs` | `specs/` em português e os [casos de aceite](../tests/acceptance/README.md). Cada documento antigo sai na parte que substitui o código que ele descreve; [a exploração de dados](../docs/data-discovery.md) fica. | - | todas | sim |
| `source-probe` (pesquisa) | Respostas às perguntas em aberto sobre a fonte, com poucas chamadas reais; mede o ritmo que o PNCP aceita, dentro dos limites autorizados | consentimento para chamadas ao PNCP | [collection.md](collection.md) | - |
| `archive-store` | Módulo `store`: registro, derivados, deduções, manifesto com endereços, reconstrução | `land-specs` | [data.md](data.md) | sim: fixa o contrato de dados que tudo usa e que é difícil mudar depois de publicado |
| `documents` | Módulo `documents`: desempacotar, ler o texto do arquivo, leitura rápida das digitalizações, marcar desenho; mede os leitores rápidos e escolhe o da primeira passagem | `land-specs` | [documents.md](documents.md) | - |
| `collector` | Módulos `pncp` e `collect`: um comando, trava, duas filas, listas, histórico, ritmo, lacunas, execuções do tamanho que a máquina dá; os arquivos são lidos enquanto as chamadas esperam | `archive-store`, `documents` | [collection.md](collection.md) | sim: perda silenciosa é a falha que a visão mais teme |
| `search-index` | Módulo `index`: o texto de todo arquivo em trechos, o índice nacional de palavras sobre eles, a busca com várias formas de escrever, filtros, conferência de citação e a medição nas 52 necessidades e nos conjuntos de perguntas. Nenhum vetor | `archive-store`, `documents` | [retrieval.md](retrieval.md) | sim |
| `facts` | Módulo `facts`: campos do PNCP e regras na tabela de fatos; a conferência de condições em uma lista de contratações, com o título da cláusula e a parcela lida | `search-index` | [facts.md](facts.md) | sim |
| `mcp-local` | Módulo `mcp` por stdio, com as seis ferramentas, as instruções de busca e a instalação de um clique; conta as leituras de uma busca em índice de tamanho nacional | `search-index` | [mcp.md](mcp.md) | - |
| `daily-run` | O fluxo de hora em hora no GitHub, onde a coleta começa; o mesmo comando provado em um contêiner de 2 processadores e 4 GB, com páginas gravadas; o tempo e a memória de cada etapa; a publicação do acervo; a procura de um computador gratuito fora dos serviços de CI; redige a pergunta ao GitHub | `collector`, `source-probe` | [collection.md](collection.md), [data.md](data.md) | sim: faz chamadas reais em escala nacional e publica dados em nome do projeto |
| `first-load` | A primeira carga acompanhada até o fim e uma semana de números reais corrigidos nas especificações | `daily-run` no ramo principal | [collection.md](collection.md) | - |
| `second-copy` | A cópia periódica do registro em outro provedor, o ensaio de restauração, e a pergunta ao Hugging Face com o tamanho medido | `first-load` | [data.md](data.md) | - |
| `acceptance-run` (pesquisa) | As perguntas reais respondidas pelo MCP local sobre o acervo nacional, com cada citação conferida e o tempo de cada busca; a tentativa de ler os arquivos direto de um assistente na web e no celular, inclusive um arquivo pequeno no GitHub | `first-load`, `mcp-local`, `facts` | [product.md](product.md) | - |
| `candidate-stage` | Mede campos, regras, os trechos da conferência, o modelo aberto com pergunta estreita e a confirmação pelo agente em contratações novas, mostra as opções a quem mantém e constrói a etapa escolhida | `first-load`, `facts` | [facts.md](facts.md) | - |
| `search-check` (pesquisa) | Repete o teste da busca em dados nacionais, com arquivos inteiros, anexos e digitalizações, e mede o que renderiam um modelo de significado mais forte, o vetor por contratação e por item, e vetores de trechos no computador de quem lê | `first-load`, `search-index` | [retrieval.md](retrieval.md) | - |
| `retire-old-code` | Quando o MCP local responder, saem do ramo principal o modelo SQLite, a reprodução, o catálogo de navegador e os testes que só cobrem esse código. | `mcp-local` | [architecture.md](architecture.md) | - |

## Investigações

Toda pergunta em aberto que muda o que se constrói tem dono, e o dono diz o que ela segura. A validação fica dentro da parte que ela decide quando nada mais espera por ela. Nenhuma segura a construção da base de dados.

| Pergunta | Evidência de hoje | Dono | O que ela segura |
| --- | --- | --- | --- |
| Quanto as três listas de atualização trazem em um dia do país; como aparecem compra e arquivo excluídos; pedidos condicionais funcionam | Cerca de 42.900 chamadas por dia: 11.700 das abertas, 10.800 de outros registros depois do encerramento e 20.400 de resultados de item (estimado de Sergipe); nenhuma compra guardada tem duas versões | `source-probe`, com chamadas reais sob consentimento próprio | A ligação de `daily-run`, não a construção |
| Qual ritmo o PNCP aceita: é a maior incógnita da coleta | 129 horas de chamadas por mês no ritmo medido, 398 no mais lento (estimado) | `source-probe` mede, dentro dos limites que quem mantém autoriza; `first-load` mede de novo em escala. Nada se pergunta ao PNCP por escrito | Nada: o plano funciona no ritmo lento, com no máximo quatro conexões, e reduz a cada recusa |
| Onde a coleta nacional fica: é o maior risco em aberto do plano | Nenhum computador gratuito fora dos serviços de CI está garantido. O Open Source Lab da Oregon State University dá máquinas virtuais a projetos abertos, por candidatura, e pede comunidade ativa (lido); nenhuma universidade brasileira foi consultada | `daily-run` lê os termos de cada candidato; toda candidatura só sai com o sim de quem mantém | Só a casa duradoura da coleta. O começo roda em CI |
| A coleta pode começar no GitHub Actions, e uma organização só do projeto protege a conta de quem mantém | Os termos restringem o Actions a desenvolver e testar o projeto; há relatos de restrição e nenhum limite publicado | `daily-run` redige a pergunta; quem mantém a envia depois de ver o texto | Só a escolha de onde a coleta começa. Sem resposta, quem mantém escolhe ao aprovar `daily-run` |
| O mesmo comando cabe em 2 processadores e 4 GB, e quanto tempo e memória cada etapa pede | De 1,9 a 13,2 horas de processador por dia (estimado); a junção do índice chegou a 3,3 GB de memória (medido) | `daily-run`, com páginas gravadas, no fluxo e em um contêiner limitado | Nada |
| Qual leitor rápido lê as digitalizações na primeira passagem, e as páginas com camada do scanner são relidas | Tesseract: de 72% a 77% dos números em 8 páginas gastas; PP-OCRv6 tiny nunca medido | `documents`, nas digitalizações reais guardadas nos testes | A leitura de digitalizações na primeira passagem; sem leitor escolhido, a página fica marcada como não lida |
| Chamadas, horas, páginas, trechos, GB por dia, páginas sem texto, editais sem texto nenhum, arquivos e trechos repetidos, desenhos, arquivos que o PNCP exclui, atraso real do agendamento | 19,4% das páginas de Sergipe sem texto próprio; cerca de 5% dos arquivos repetidos (estimado); desenhos em cerca de 5% das páginas de 64 contratações de outros estados | `first-load`, que mede enquanto roda | O tamanho de cada etapa, o armazenamento ao longo dos anos e a escolha sobre arquivos originais |
| O corte por cláusula conserta os falsos que vieram de trechos cortados abaixo do título | Quatro de sete falsos nos editais novos vieram de trechos sem o título | `facts`, nos 100 editais de referência | Nada |
| O que rende o modelo aberto com uma pergunta estreita por condição, com todos os arquivos; a confirmação pelo agente; o campo do PNCP contra o texto do edital; as regras em editais novos | 100 casos em 100 editais, um arquivo cada, sem conferência de pessoa; pergunta estreita: 31 de 36 achados, 31 de 38 certas; depois de confirmada, 31 de 33 | `candidate-stage`, em cerca de 200 contratações novas do acervo | Só a etapa de candidatos e o conjunto de regras publicado como fato |
| A busca por trechos se sustenta em dados nacionais, com arquivos inteiros, anexos e digitalizações | 86% das correspondências conhecidas nos 100 primeiros resultados com cinco formas de escrever e 92% com treze, em 1.336 editais de texto digitado, cortados em 50 mil caracteres, sem conferência de pessoa | `search-check`, depois de `first-load` | Nada: o índice é construído de qualquer modo |
| Um modelo de significado mais forte, ou o vetor por contratação e por item, acha o que as palavras perdem | Nenhum achou mais correspondências conhecidas; 65% dos melhores resultados dos vetores mais fortes nunca foram julgados | `search-check`, começando pelos 641 pares já preparados para julgamento | Só vetores, que não estão em nenhum marco |
| Quanto tempo leva uma busca sobre os arquivos nacionais | De 3 a 6 segundos por chamada (estimado) | `mcp-local`, depois `acceptance-run` | Nada |
| O acervo responde às perguntas reais, de ponta a ponta, inclusive dentro de uma contratação com mais de cem arquivos | Ensaios em Sergipe, peça por peça; nenhum conjunto guardado tem contratação com mais de 12 arquivos | `acceptance-run` | O fechamento de M2 |
| Um assistente na web ou no celular lê os arquivos abertos direto | A rede padrão do Claude inclui o GitHub e não o Hugging Face (lido na documentação, nunca testado); a do ChatGPT não alcança a web | `acceptance-run`, com um arquivo pequeno no GitHub | Só um endereço web nosso, que está adiado |
| O Hugging Face aceita de 300 a 360 GB em dez anos | Espaço sem promessa além dos primeiros gigabytes (lido) | `second-copy` redige com o tamanho medido; quem mantém envia | Nada agora: decide onde os arquivos moram depois do primeiro ano |
| Guardar os arquivos originais | De 3,3 a 3,6 TB por ano; só parece possível no Internet Archive, com um sim por escrito | `first-load` conta as exclusões; depois `second-copy` redige a pergunta ao Internet Archive. Só envia o texto com autorização de quem mantém. | Só os arquivos originais, que pedem mudança na visão |

## Estado do plano

- **Decidido.** Nenhum passo pago. Um registro aberto e cinco camadas. Um comando de coleta para qualquer máquina pequena, uma por vez, com duas filas, trava e estado nos arquivos, abertas primeiro e resultados de item por último. O contrato de dados, com o texto em trechos, a parcela lida e todos os endereços no manifesto. Texto do próprio arquivo e leitura rápida das digitalizações na mesma passagem. Busca por palavras sobre trechos curtos de todo arquivo, com 5 a 13 formas de escrever vindas do agente de quem lê. Filtros e conferência de citação. Fatos de campos e de regras; pequenas empresas pelo campo do PNCP; conferência de condições em uma lista de contratações. Segunda cópia em outro provedor. Seis ferramentas somente leitura, programa local primeiro. Nenhum modelo do projeto responde a quem lê. Oito módulos.
- **Pede experimento, cada um dentro da parte que o decide.** A busca em dados nacionais, o modelo de significado mais forte e os vetores (`search-check`); o ritmo que o PNCP aceita (`source-probe`, `first-load`); um computador gratuito fora dos serviços de CI (`daily-run`); qual leitor rápido (`documents`); o modelo aberto com pergunta estreita e o campo de pequenas empresas contra o texto (`candidate-stage`); o tempo de uma busca (`mcp-local`); a leitura pelo celular (`acceptance-run`); dez anos de armazenamento (`second-copy`).
- **Segue sozinho.** `land-specs`, `archive-store`, `documents` e `collector`, com respostas gravadas, não esperam por nada. `search-index`, `facts` e `mcp-local` começam depois deles e também não esperam por experimento. `retire-old-code` idem.
- **Adiado.** Todo passo pago, que fica só como referência. Vetores para todos os trechos. O endereço web. Uma ordem de resultados feita por modelo do projeto, e dossiês. Data prometida para resultados de item. Várias máquinas ao mesmo tempo. Arquivos originais, que pedem mudança na visão. Leitura exata de digitalizações pelo projeto. Busca nas imagens de páginas de desenho.
- **O maior risco em aberto.** Nenhum computador gratuito fora dos serviços de CI está garantido para a coleta nacional. A coleta começa em CI, e a parte que a liga procura a casa duradoura.

## Depois, quando o essencial estiver em uso

Cada item entra no roteiro com sua especificação quando chegar a vez. Nenhum pede redesenho do acervo: todos leem o mesmo registro.

- O endereço web, começando pelo ensaio de um dia.
- Vínculos entre arquivos: retificação, qual texto prevalece, respostas do órgão.
- Planos de contratação, intenções de registro de preços, empenhos e instrumentos de cobrança.
- Alertas, análise de concorrentes, interface web.

## O que só o uso prova

| O que falta provar | Evidência de hoje | Onde aparece |
| --- | --- | --- |
| Uma máquina gratuita sustenta o ritmo do PNCP todo dia | Um projeto aberto rodou 4 h 19 min em novembro de 2026 | `first-load` |
| Índice de palavras por trecho em um ano inteiro do país | Cerca de 15 milhões de trechos e 2,6 GB só para as abertas (estimado); medido até 428 milhões de entradas simuladas | `search-index`, `first-load` |
| Volume do texto dos documentos de licitantes | 7% do tamanho baixado em Sergipe; páginas nunca contadas | `first-load` |
| Que fornecedores usam assim | Nenhum fornecedor entrevistado | uso real |
