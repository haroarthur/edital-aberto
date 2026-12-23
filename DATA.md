# Fonte e termos dos dados

Fonte: Portal Nacional de Contratações Públicas (PNCP), APIs de consulta e do portal. O Edital Aberto não é um serviço oficial do PNCP.

| Amostra | Origem |
| --- | --- |
| `tests/fixtures/pncp/domains/procurement-methods.json` | [Domínio de modalidades do PNCP](https://pncp.gov.br/api/pncp/v1/modalidades); referência da exploração. |
| `examples/sergipe/captures/boquim/` e `tests/fixtures/pncp/entities/11270608000152-2026-7/` | [Contratação 11270608000152-1-000007/2026, Boquim (SE)](https://pncp.gov.br/app/editais/11270608000152/2026/7). Cada captura indica seu endpoint em `_url`. Os JSONs de arquivos contêm referências e metadados, não os anexos. |
| `examples/sergipe/captures/contract_with_amendments.json` | [Contrato 13098736000196-2-000072/2025](https://pncp.gov.br/api/pncp/v1/orgaos/13098736000196/contratos/2025/72) e seus termos. |
| `examples/sergipe/captures/detail_sample.json` e `tests/fixtures/pncp/scopes/se-engineering/` | Cinco compras em Sergipe na listagem por publicação, seus históricos e referências de arquivos, além da descrição dos campos. |
| `tests/fixtures/pncp/limits/`, `tests/fixtures/pncp/events/revoked_procurement.json` e `tests/fixtures/pncp/events/deleted_document.json` | Respostas de consulta de atas e contratos, revogação e evento de exclusão usados para conferir o histórico. |
| `tests/fixtures/pncp/live/sergipe-five.jsonl` | Lote de 19 de dezembro de 2026 com cinco contratações de Sergipe. Inclui 102 respostas HTTP e uma consulta de resultado não feita porque o PNCP informou `temResultado=false`. O lote preserva os metadados, os corpos HTTP em Base64 e o SHA-256 de cada corpo. As listas de arquivos não incluem o conteúdo dos documentos. |
| `examples/sergipe/award_page.json` | Trecho de homologação, [documento 26 de Aracaju](https://pncp.gov.br/pncp-api/v1/orgaos/13118245000160/compras/2026/29/arquivos/26), página 1. A referência inclui o SHA-256 do original, não o PDF. |
| `tests/fixtures/documents/07705817000104-1-000123_2026__16__proposal-page-1.pdf` | Primeira página digitalizada da [proposta publicada no PNCP](https://pncp.gov.br/pncp-api/v1/orgaos/07705817000104/compras/2026/123/arquivos/16), capturada em 22 de dezembro de 2026. A amostra só contém a página usada no teste. SHA-256 do original: `9d1d6bb06b85f3c9aff388e9f182591d74fa264e42d568d5ac3893941c496dc2`. |

A distribuição Python inclui as capturas de `examples/sergipe/captures/`, necessárias ao exemplo sem rede. As demais capturas ficam em `tests/fixtures/pncp/` e não vão na distribuição. Os anexos de teste mantêm os nomes de origem em `tests/fixtures/documents/`, também fora da distribuição. Por exemplo, `data` nas capturas de Boquim mantém os campos publicados pelo PNCP, inclusive o objeto e os nomes de fornecedores. Os exemplos têm a data e a cobertura da captura, não substituem a consulta oficial e não representam todo o PNCP.

A licença MIT deste repositório cobre o código original, não as capturas de dados ou os documentos referenciados. Ao reutilizar os exemplos, indique o PNCP como fonte, mantenha os identificadores e links de origem e consulte as condições aplicáveis na fonte. O Ministério da Gestão [descreve a disponibilização em formato aberto de informações divulgadas sem restrições de uso](https://www.gov.br/pncp/pt-br/central-de-conteudo/noticias/gestao-torna-dados-sobre-compras-publicas-mais-acessiveis-a-toda-sociedade). Consulte a [página de dados abertos do PNCP](https://www.gov.br/pncp/pt-br/acesso-a-informacao/copy_of_dados-abertos). A licença editorial no rodapé do site não é uma licença declarada para estes JSONs da API.

Em Boquim, a captura consultou resultados de apenas três itens. O histórico informa um quarto evento. Não se conhece o valor do item 8026034 nem seu fornecedor a partir desta amostra. Os instantes em `order.json` indicam somente o replay.
