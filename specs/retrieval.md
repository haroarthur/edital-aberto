# Busca

O módulo `index` constrói, a partir do registro, o que a busca precisa. Tudo aqui é derivado: apaga-se e refaz-se.
A busca não responde perguntas. Ela entrega ao agente de quem lê as contratações e os trechos certos, cada um com sua origem.

## Responsabilidade

- Achar contratações no país inteiro por uma necessidade descrita em palavras, inclusive por exigência que só os documentos dizem (C1).
- Achar o trecho certo dentro de uma contratação, e entregar a contratação inteira quando ela cabe (C2).
- Conferir se uma citação está na página que ela nomeia (C5).

## O que foi medido

**Exigências que só os documentos dizem.** Um modelo pequeno escreveu 52 necessidades a partir de frases enterradas em 1.336 editais reais; elas têm 14% das palavras em comum com o texto de origem. Outro modelo, que nunca viu a frase, escreveu as buscas. Um modelo médio julgou às cegas 3.093 pares de necessidade e contratação e achou 845 correspondências, 15 por necessidade na mediana. Nenhuma pessoa conferiu os juízes. Os textos são só os digitados, de um único conjunto público, cortados em 50 mil caracteres, com 1,3 arquivo por contratação.

Parcela das correspondências conhecidas entre os primeiros resultados, de 1.336 contratações:

| Jeito de buscar | 20 primeiros | 50 primeiros | 100 primeiros |
| --- | --- | --- | --- |
| Palavras por trecho, 13 formas de escrever | 72% | 81% | 92% |
| Palavras por trecho, 5 formas de escrever | 59% | 74% | 86% |
| Palavras por contratação, 5 formas | 48% | 61% | 77% |
| Vetor por contratação mais palavras por contratação (o arranjo anterior) | 37% | 49% | 69% |
| Palavras por trecho, com a frase como a pessoa digita | 24% | 35% | 45% |
| Vetor pequeno por contratação e por item, sozinho | 12% | 18% | 27% |

- Trechos ganham do arranjo anterior por 25 pontos nos 50 primeiros (de 17 a 34) e das palavras por contratação por 14 (de 6 a 22).
- Juntar vetores leves às palavras piorou o resultado em 10 pontos (de 4 a 17).
- Trechos de 2.000 caracteres empatam nos 100 primeiros; páginas de 5.000 perdem 3 pontos nos 100 e 6 nos 50.
- Ler a mesma parcela acha o mesmo: os 100 primeiros de todas, os 50 de metade e os 25 de um quarto acham de 84% a 86%. É preciso ler 7,5% do conjunto filtrado; em 29.786 contratações abertas seriam 2.230 linhas, então a pergunta nacional pede um filtro antes.
- 14% dos trechos se repetem exatamente e 47% quase.
- Todo anexo conta: em 123 perguntas de Sergipe sobre contratações com vários arquivos, 55 só têm resposta fora do edital principal; em 40 perguntas de dez outros estados, 24 pedem um fato fora dele.

**Modelos mais fortes, sem conclusão.** Em metade das contratações (668), nem vetores mais fortes (59% nos 50 primeiros) nem palavras acrescentadas por um modelo (71%) acharam mais correspondências conhecidas que as palavras com 13 formas (89%); juntos às palavras, 85% e 88%. Mas as correspondências conhecidas vêm dos arranjos julgados antes, e 65% dos 8 primeiros resultados dos vetores mais fortes nunca foram lidos por um juiz. Se eles acham outras correspondências verdadeiras, ninguém sabe.

**Busca por assunto.** Em um teste publicado, com 1.000 buscas em 3,24 milhões de textos do PNCP, as palavras fazem 0,755 (nDCG nas 20 primeiras), palavras com vetores 0,826 e a reordenação por um modelo 0,869. Nas nossas 48 buscas entre 923 contratações, a certa ficou nas 10 primeiras em 54% só com palavras e em 62% com vetores, dentro do ruído. Por isso o vetor por contratação continua em teste, fora da primeira construção.

**Dentro de uma contratação.**

| Fato | Origem |
| --- | --- |
| Página certa nas 10 primeiras: palavras da pergunta 66%; palavras escolhidas pelo agente 83%; com vetores, 87% a 89%. | medido, 155 perguntas de Sergipe |
| Respostas inteiras certas, modelo maior: lendo a contratação inteira 100%; com palavras e vetores 96%; só palavras 92%. | medido, 67 a 72 perguntas, correção cega |
| 67% das contratações cabem em 50 mil tokens e 92,5% em 200 mil. | medido |
| A conferência de citação aceitou 124 de 124 verdadeiras e nenhuma de 80 com um dígito trocado. | medido |

## Comportamento esperado

**O trecho é a unidade.** Todo arquivo de toda contratação, com anexos e documentos de licitantes, é cortado em trechos de até 1.000 caracteres: uma cláusula, ou um pedaço de uma. Cada trecho traz contratação, documento, página, posição no texto, o título da cláusula e a marca de redação padrão, quando muitos órgãos repetem as mesmas palavras. A tabela de trechos é um derivado, descrito em [data.md](data.md).

**Índice de palavras.** Um índice nacional de palavras sobre os trechos. Os trechos de cada dia são indexados e juntados ao índice nacional na execução diária.

**Várias formas de escrever.** A busca recebe uma lista de formas de escrever a mesma necessidade, de 5 a 13, que o agente de quem lê redige com as palavras que um edital usaria. Para cada forma, ordena os trechos por palavras; junta as ordens pela soma dos inversos das posições; agrupa por contratação; e devolve, de cada contratação, o melhor trecho. Os filtros (estado, modalidade, datas, valor, situação) vêm dos dados estruturados e são aplicados antes.

**O recorte termina onde a cláusula termina.** O texto devolvido de um trecho nunca corta uma cláusula ou um número no meio. No ensaio de uso, dois valores se perderam porque o recorte tinha tamanho fixo.

**Conferir uma lista.** A mesma ordenação, limitada às contratações nomeadas, serve à conferência de condições ([facts.md](facts.md)).

**Leitura inteira.** Quando a contratação cabe, o agente pode pedir o texto todo. É o que mais acerta.

**Nenhum vetor e nenhum modelo.** A primeira construção não calcula vetor algum, nem no projeto nem no computador de quem lê. O único modelo da cadeia é o agente de quem lê.

**Medição.** O [conjunto de busca](../tests/acceptance/search/README.md) traz as 52 necessidades, suas formulações, as correspondências julgadas e a regra de pontuação. Ele é a medida desta especificação. Para a busca dentro de uma contratação, os [dados de aceite](../tests/acceptance/README.md) trazem 196 perguntas sobre doze contratações de Sergipe (47 documentos, 1.410 páginas) e 40 perguntas sobre dez contratações de dez outros estados (78 documentos, 898 páginas ou blocos de texto). Toda mudança de índice roda os conjuntos e escreve o resultado aqui.

O conjunto de Sergipe tem 202 perguntas. Seis ficam marcadas como não rodadas, porque o texto das suas seis contratações (158 documentos) não foi guardado. Nenhum conjunto guardado tem contratação com mais de 12 arquivos; a busca dentro de uma contratação com mais de cem arquivos é medida no acervo nacional ([roadmap.md](roadmap.md)).

## Falhas e recuperação

| O que acontece | O que a busca faz |
| --- | --- |
| Índice atrás do registro | O manifesto diz a edição de cada um; a resposta diz até que dia a busca enxerga. |
| Contratação lida só em parte | Aparece com a parcela lida; exigência não achada ali é desconhecida, não ausente. |
| Página sem texto | A contratação aparece, com a página nomeada como não lida. |
| Busca com uma forma só | Responde, e diz que várias formas acham mais. |
| Índice corrompido | Refaz-se do registro. |

## Aceite

- Os conjuntos rodam do início ao fim, cada um com um comando, e os números ficam escritos nesta especificação.
- As cinco perguntas reais de [product.md](product.md) chegam à página certa no acervo nacional, na validação de ponta a ponta.
- Todo trecho devolvido traz contratação, documento e página.
- Uma citação com um dígito trocado é recusada.

## Em aberto

Nenhuma destas perguntas segura a construção do índice.

| Pergunta | Quem resolve | O que ela segura |
| --- | --- | --- |
| A busca por trechos se sustenta em dados nacionais, com arquivos inteiros, anexos e digitalizações | `search-check`, depois de `first-load` | Nada |
| Um modelo de significado mais forte, por trecho, acha correspondências que as palavras perdem. Há 641 pares preparados para julgamento, nunca julgados | `search-check` | Só vetores de trechos |
| O vetor por contratação e por item ajuda a busca por assunto escrita com outras palavras | `search-check`, também no conjunto público de buscas do PNCP | Só esses vetores, que saíram da primeira construção |
| Dentro de uma contratação, vetores de trechos calculados no computador de quem lê somam às palavras com várias formas | `search-check` | Só esses vetores |
| Tempo, memória e tamanho do índice nacional: cerca de 15 milhões de trechos e 2,6 GB para as abertas (estimado); a junção chegou a 3,3 GB de memória (medido) | `search-index`, depois `first-load` | Nada |
| Tempo de uma busca sobre os arquivos nacionais: de 3 a 6 segundos (estimado) | `mcp-local`, depois `acceptance-run` | Nada |
| Vínculos entre arquivos: retificação, qual texto prevalece, resposta do órgão | item futuro; as três respostas erradas do melhor arranjo dependiam disso | Nada |

Ficam adiados: vetores para todos os trechos (de 20 a 56 horas de processador por dia com um modelo pequeno, estimado) e uma ordem feita por modelo do projeto.
