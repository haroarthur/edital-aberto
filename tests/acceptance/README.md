# Dados de aceite

Estes dados registram o que deve ser possível conferir no acervo e pela consulta. Não são testes que o produto roda hoje. Os [arquivos reais de teste](../fixtures/) ficam separados e não mudam.

| Conjunto | O que contém | Onde usar |
| --- | --- | --- |
| [Perguntas de Sergipe](sergipe-questions/benchmark-202-questions.json) e [textos por página](sergipe-questions/page-texts/) | 202 perguntas de 18 contratações. Há texto para 196 perguntas de 12 contratações: 47 documentos, 1.410 páginas e 484 referências às páginas. | [Busca](../../specs/retrieval.md) e [documentos](../../specs/documents.md) |
| [Perguntas de dez estados](ten-state-questions/questions-and-answers/), [segundo leitor](ten-state-questions/second-reader/), [textos](ten-state-questions/page-texts/) e [fontes](ten-state-questions/sources.json) | 40 perguntas de dez contratações de dez estados fora de Sergipe: 78 documentos e 898 páginas ou blocos de texto. | [Busca](../../specs/retrieval.md) e [documentos](../../specs/documents.md) |
| [Editais de referência](notices/picks.json), [textos](notices/texts/), [fontes](notices/sources.json), [respostas](notices/references.json) e [ajustes](notices/reference-adjustments.json) | 100 editais: 60 usados para ajustar as regras (`N01` a `N60`) e 40 do conjunto novo (`H01` a `H40`). | [Fatos](../../specs/facts.md) |
| [Necessidades de busca](search/README.md) | 52 necessidades, as formas de escrevê-las, os julgamentos e a regra de pontuação. | [Busca](../../specs/retrieval.md) |
| [Ensaio de ferramentas](mcp/README.md) | 14 perguntas e respostas sobre uma amostra de cinco contratações e documentos adicionais. | [MCP](../../specs/mcp.md) |
| [Mapa de campos](pncp-field-map.csv) e [amostra de Sergipe](sergipe-sample/) | O mapa registrado na pesquisa e 627 compras em Parquet, por entidade e mês (setembro e outubro de 2026). | [Contrato de dados](../../specs/data.md) |

## Citações e lacunas

Os textos de Sergipe e dos dez estados foram reconstruídos a partir de conversas salvas. A contratação e o identificador de documento (`D01`, por exemplo) localizam o arquivo. Em um edital de Sergipe (`T01/D01`), os códigos de acesso de teste impressos no documento foram substituídos por `[código omitido]`.

Um cabeçalho como `=== D01 PAGE 12 ===` normalmente marca uma página. Nos arquivos `U01/D01`, `U01/D03`, `U01/D04`, `U05/D01` e `U05/D02`, os cabeçalhos marcam blocos de 3.500 caracteres de documentos de escritório, não páginas do original. Confira essas referências pelo trecho citado, não pelo número do bloco.

Cada grupo de referências corresponde a um fato necessário à resposta. As páginas dentro de um grupo são alternativas: basta a que sustenta o fato. Nem toda página sugerida no conjunto de dez estados contém a citação literal. Em Sergipe, 22 perguntas reais e 24 casos de informação ausente não têm uma página de referência; não entram na pontuação de localização por página.

Seis perguntas de Sergipe têm `status: not_run` porque os textos das contratações `S1` a `S6` não foram guardados. Mantenha essas perguntas no inventário e fora da pontuação. Não conte a falta de texto como erro de busca.

Em Sergipe, `k` é o número de controle PNCP, e `s`, no registro de cada documento, é o resumo criptográfico do arquivo. As dez contratações fora de Sergipe foram selecionadas na base Licitei. Os [endereços registrados](ten-state-questions/sources.json) vêm dessa base, que fornece o `source_id` usado aqui. Para esse conjunto, não foram guardados o número de controle PNCP nem o resumo criptográfico dos arquivos.

## Origem dos editais de referência

Os textos extraídos dos 100 editais e a base do ensaio das 52 necessidades vêm de [Editais Brasileiros de Licitação - Pergunte ao Edital QA Gold v0.2](https://huggingface.co/datasets/Licitei/Brazilian-Public-Procurement-Notices), da Licitei, sob [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), conforme a ficha do conjunto. Mantemos a seleção, o texto dividido em blocos e os endereços de origem registrados. Não incluímos os arquivos originais dos editais nem o corpus completo da Licitei. A [página de origem e termos](../../DATA.md) descreve as capturas do PNCP no restante do repositório.

Em `notices/picks.json`, cada identificador local aponta para um `source_id` da Licitei. Consulte esse identificador em `notices/sources.json` para achar os endereços registrados. As referências guardam os valores e os trechos usados pelos leitores. As referências dos editais e os julgamentos de busca são de modelos e não foram validados por pessoas. Não são pareceres nem uma lista completa de contratações que atendem às condições.

### Quais valores contam como caso

Aplique as substituições de `reference-adjustments.json` antes de contar e desconsidere os pares excluídos. Ignore maiúsculas e minúsculas. Para o prazo de pagamento, use o primeiro número inteiro; sem número, não conte. Os demais valores só contam se corresponderem à tabela. Com essa regra, as referências registram 64 casos no conjunto `N` e 36 no conjunto `H`.

| Condição | Valor que conta |
| --- | --- |
| `garantia_proposta` | `exigida` |
| `garantia_contrato` | `exigida` |
| `visita` | `facultativa` |
| `consorcio` | `permitido` |
| `capital_minimo` | `exigido`, `condicional` ou `facultada ou condicional` |
| `quantidade_atestado` | `exigida` |
| `amostra` | `exigida` ou `pode ser pedida` |
| `me_epp` | `toda exclusiva` ou `toda` |
| `pagamento_dias` | Menos de 30 dias |
