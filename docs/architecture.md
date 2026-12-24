# Respostas brutas, observações e catálogo

A unidade de consulta é o controle completo de uma contratação. Um novo contrato ou termo não muda, por si só, a versão da compra. O histórico guarda as entidades vinculadas e o catálogo mostra a evidência de cada revisão.

| Módulo em `src/edital_aberto` | Responsabilidade |
| --- | --- |
| `pncp` | Declara as rotas públicas e a paginação, aplica os intervalos de consulta e identifica registros da fonte. Não grava dados. |
| `raw` | Guarda bytes, metadados de tentativa e recibos de cada observação. Exporta e lê o fluxo congelado. |
| `model` | Carrega respostas em tabelas SQLite estritas. Define os vínculos, o dicionário e os cortes do histórico. |
| `pipeline` | Percorre vínculos por controle, controla o limite de tentativas, reproduz as amostras salvas e reconstrói o modelo. |
| `catalog` | Gera o site estático a partir de um corte SQLite. Exibe as mudanças, a fonte, os cálculos e as lacunas, sem fazer consultas ao PNCP. |
| `documents` | Lê o texto dos documentos publicados e acrescenta as páginas ao registro ([especificação](../specs/documents.md)). |
| `tables` | Transforma cada dia de respostas do registro nas tabelas públicas, em Parquet ([especificação](../specs/mcp.md#tabelas)). |
| `mcp` | Responde a um assistente, no computador de quem pergunta, direto das tabelas públicas ([especificação](../specs/mcp.md#consulta)). |

A ordem do núcleo é `pncp`, `raw`, `model`, `documents`, `pipeline`. Cada camada do núcleo só pode importar as anteriores. `tables` só importa `pncp`, e `mcp` só importa `pncp` e `tables`. `cli.py` liga o modelo, o catálogo e os documentos ao processamento; `tables` e `mcp` são comandos próprios.

A [linha de comando](../README.md) funciona com um banco local e com as amostras incluídas no pacote. Capturas de pesquisa e testes ficam em `tests/fixtures`, fora da distribuição. As tabelas e a consulta usam Parquet com DuckDB, instalado com o pacote; a leitura de documentos, opcional, usa também PyArrow.

## Contrato da comparação JSON

- `contexto`: as versões de origem (`de`) e destino (`ate`) identificam cortes das observações. A cobertura de controles não equivale à cobertura de uma UF.
- `dossie.registros`: tipo, dono, chave da fonte, versão, campos, captura de origem e ponteiro JSON. Datas declaradas pelo PNCP não substituem o instante em que a captura foi observada.
- `mudancas`: referências às revisões dentro do intervalo aberto na origem e fechado no destino. Uma primeira observação não prova a data de criação. Retificação não fornece, por si só, valores anterior e posterior.
- `informados`, `calculados`: registros da fonte e cálculos com as entradas explícitas. Um total capturado parcialmente não é o total da compra. Um termo com acréscimo não reescreve o valor publicado no contrato.
- `lacunas`, `pendentes`, `paginas`: falhas e dados ausentes permanecem visíveis. O catálogo não trata ausência como retirada nem libera o texto da amostra sem fixar o par de revisões da citação.
