# Uma cadeia de edições, dois clientes

A unidade de consulta é uma compra pelo número de controle completo. O comprador pode publicar um contrato sem alterar a compra. Por isso o histórico acompanha também as entidades vinculadas, e a comparação não é uma diferença entre duas linhas da compra.

O [modelo de dados e metadados](data-model.md) define as chaves, os dois instantes de cada mudança e os critérios de partição.

## Limites do pacote

| Módulo em `src/edital_aberto` | Responsabilidade atual |
| --- | --- |
| `pncp` | Cliente HTTP com espera e repetição; declarações das rotas e da paginação; identificadores, JSON canônico e SHA-256. Não grava dados. |
| `raw` | Lê o envelope das capturas congeladas ou de uma resposta HTTP já obtida. Não converte respostas em observações do acervo, nem grava novas capturas. |
| `model` | Reserva a fronteira do modelo relacional. A distribuição ainda não inclui tabelas SQLite de ingestão nem dicionário de campos. |
| `pipeline` | Converte respostas salvas em observações e monta os lotes do recorte de Sergipe para a edição Parquet. Também mantém os limites de execução da coleta. |
| `catalog` | Monta partições, histórico, evidências e lacunas da mesma edição verificada que a linha de comando lê. O navegador consulta só os arquivos estáticos. |
| `historico`, `edicoes` e `dossie` | Mantêm o histórico Parquet, sua leitura verificada e os contratos públicos existentes. A camada de histórico usa os identificadores do PNCP em vez de duplicá-los. |

A ordem de dependências do núcleo é `pncp`, `raw`, `model`, `documents`, `pipeline`.
Cada módulo do núcleo só pode importar módulos anteriores. Um teste confere essa regra,
inclusive quando `documents` for adicionado. Enquanto o catálogo e o replay usam Parquet,
as dependências para `historico` e `dossie` são explícitas.

`cli.py` liga o replay ao acervo e ao catálogo. Os comandos `exemplo`, `catalogo`,
`dossie`, `comparar`, `edicoes` e `verificar` continuam locais. A distribuição inclui os
recursos de `edital_aberto.examples` e os arquivos do navegador. As capturas não usadas
pelo exemplo ficam em `tests/fixtures/pncp/` e os anexos, em `tests/fixtures/documents/`,
ambos fora do pacote instalado.

## Contrato JSON 1

Abra `Edicoes(raiz).leitura_verificada(hash)` em um bloco `with`. `dossie(aviso, edicao)` mostra a trajetória completa. `comparar(aviso, de, ate)` usa o hash ancestral `de` e a leitura aberta em `ate`. `verificar(documento, acervo)` confere tanto o dossiê completo quanto a comparação. Abre uma leitura nova na edição declarada, resolve os registros e refaz todos os cálculos. Confira também os hashes de partida e chegada com os que esperava receber. A verificação não assina a escolha dessas edições.

- `contexto`: versão `schema`, `de` (nulo no dossiê completo), `ate`, cobertura e lacunas por etapa. A falta de uma varredura não significa que um município não teve outras compras.
- `dossie.registros`: revisões na ordem de geração e de evento. `chave` distingue tipo, dono e chave de origem. Por exemplo, o resultado pertence a `item:8026031`, e o documento 1 de uma ata não é o documento 1 de um contrato. A revisão identifica o registro, sua edição, fonte, SHA-256, observação e campos. Datas de publicação, assinatura e atualização permanecem no registro. A leitura de página não incorpora o texto ou um caminho interno não autorizado.
- `mudancas`: referências às revisões no intervalo aberto na origem e fechado no destino. A primeira observação não prova a data de criação. Um sinal do feed não substitui o detalhe. Uma alteração e sua reversão aparecem separadamente. Os caminhos de campo seguem JSON Pointer: `antes` e `depois` indicam a presença do campo, não seu valor. Consulte a revisão e sua anterior para recuperar ambos, inclusive nulos.
- `informados` referencia um campo. `calculados` traz regra e entradas, cada uma com revisão e campo. O cálculo dos termos parte de `valorInicial` e soma `valorAcrescido` com sinal. O cálculo dos itens inclui só os resultados capturados com valor. O programa usa decimais; ao consumir o JSON em Python, use `json.loads(texto, parse_float=Decimal)`.
- `lacunas`, `pendentes` e `paginas` distinguem falta de detalhe, evento sem valores conhecidos e estado da leitura. Um evento de retificação não fornece por si só duas versões comparáveis. Uma retirada exige prova ou um conjunto completo. Um intervalo sem mudança observada não exclui mudanças entre visitas.

## Replay de Sergipe

`examples/sergipe/order.json` fixa a ordem das observações. Um lote de preparação admite referências avulsas com `acao: referencia` em `detalhes`, sem afirmar que estavam abertas. A primeira edição inclui a citação local de Aracaju. A segunda acrescenta os contratos e documentos de Boquim, os termos de Pedrinhas e os históricos de obras. Essas edições não são fotografias históricas do PNCP. Os dados do acervo continuam no [formato Parquet 1](history.md); o [formato do catálogo](catalog.md) evolui separadamente.
