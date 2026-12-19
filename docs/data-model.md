# Modelo SQLite e dicionário de campos

## Tabelas e chaves

O banco usa tabelas `STRICT` e ativa chaves estrangeiras em cada conexão do pacote. Consultas externas que escrevem no banco devem ativar `PRAGMA foreign_keys = ON`. O fluxo normal grava respostas por meio da CLI, não por escritas SQL manuais.

| Tabela | Uma linha representa |
| --- | --- |
| `endpoint` | O contrato de uma rota HTTP: base, caminho, parâmetros, paginação, formato e significado de resposta vazia. A mesma declaração alimenta o cliente. |
| `observation_batch`, `raw_response` | Um lote de observação e cada tentativa, amostra salva ou chamada não feita. `observation_batch.completed` vale `1` quando a sequência prevista terminou e `0` quando ficou incompleta. A captura inclui URL, parâmetros, status, data de observação, SHA-256 e bytes. |
| `procurement_identity`, `entity`, `entity_link` | Um controle PNCP mesmo quando falta o detalhe, a identidade estável de um registro e seus vínculos, com chaves estrangeiras. A chave de origem é local ao dono e ao controle. |
| `revision`, `record_observation` | Uma versão de conteúdo por identidade e representação, e cada posição de captura que dá evidência a ela. Uma observação idêntica não cria outra versão; uma reversão após uma mudança cria. |
| `organization`, `unit`, `procurement`, `item`, `item_result`, `price_record`, `contract`, `contract_amendment`, `document`, `event`, `domain_code` | Uma revisão tipada de cada registro do PNCP. Cada revisão aponta para os bytes e o ponteiro JSON que a originaram. |
| `page_excerpt` | Uma leitura já salva no exemplo. A ingestão não abre anexos para preencher esta tabela. |
| `response_state`, `observed_path`, `field_dictionary` | O estado de cada consulta, os caminhos e tipos presentes no conteúdo e o dicionário distribuído no pacote. |

Use `current_*` para a última revisão de cada identidade. Detalhe prevalece sobre referência ou resumo vinculado, sem apagar as outras representações. Consulte `revision` para ver as versões e `record_observation` para ver as repetições. Por exemplo, documentos com sequencial 1 pertencem a vários registros: junte `current_document.parent_id` com a entidade do contrato ou da ata, não só o número do documento.

## Campos e proveniência

O [dicionário de campos](../src/edital_aberto/model/fields.csv) informa tabela ou origem, caminho, tipos JSON, coluna e tipo SQLite, unidade, domínio, nulabilidade e significado. `*` representa uma posição de lista no dicionário. Na captura de uma linha, o ponteiro JSON usa o índice real. Campo sem coluna ou com significado pendente precisa de classificação adicional. A leitura original continua no JSON bruto. `não observado` indica que as capturas classificadas não contêm nulo. `não` indica um campo exigido para identificar a linha. Caminhos que aparecem em uma captura futura sem entrada ainda exigem classificação, não descarte.

| Padrão | Representação |
| --- | --- |
| Coluna PNCP | Mesmo nome da fonte. Campo aninhado concatena os nomes com `_`, como `orgaoEntidade_cnpj`. |
| Valores e demais números decimais | `TEXT` decimal preserva a precisão de valores em reais, quantidades e percentuais. As colunas não armazenam centavos inteiros. |
| Data e booleano | Data ou instante ISO conforme publicado (sem forçar fuso para o horário de origem); booleanos em `INTEGER` como 0 ou 1. |

Uma coluna SQL `NULL` não distingue campo ausente de valor JSON nulo. Em `source_json`, `json_type(source_json,'$.campo')` devolve SQL `NULL` para ausente e o texto `null` para um valor JSON nulo. Uma lista `[]` ainda tem tipo `array`. `response_state` separa sucesso, vazio confirmado, campo estrutural ausente, nulo, falha, resposta inválida e chamada não feita. O status HTTP e o motivo continuam separados. Sem resposta HTTP completa, o status `-1` pode incluir bytes parciais e a cadeia de exceções em `hints_json.transport_error`. Um 404 só significa lista vazia em uma rota que declara a mensagem específica; ausência ou erro em outro contexto não implica exclusão.

Consulte os exemplos de SQL em [`stage-one.sql`](stage-one.sql). `SUM()` do SQLite pode converter texto decimal em ponto flutuante. Por isso os exemplos chamam essas somas de aproximadas. `WHERE`, `ORDER BY`, `MIN()` e `MAX()` comparam essas colunas como texto: para comparar ou ordenar por valor, use `CAST(coluna AS REAL)` para uma aproximação ou aritmética decimal fora do SQL para um resultado exato. Para somar com exatidão, leia os valores em texto e use aritmética decimal, como o catálogo faz nas comparações.

No inventário, `unrecorded` indica que não há captura para o controle no último lote. Isso não confirma uma lista vazia nem equivale a `not_made`, que tem uma captura com o motivo. O término do lote não garante que todas as chamadas deram certo. O catálogo e o modelo são locais. A origem e os [termos dos dados](../DATA.md) não mudam com o formato.
