# Uma cadeia de edições, dois clientes

A unidade de consulta é uma compra pelo número de controle completo. O comprador pode publicar um contrato sem alterar a compra. Por isso o histórico acompanha também as entidades vinculadas, e a comparação não é uma diferença entre duas linhas da compra.

O [modelo de dados e metadados](modelo-de-dados.md) define as chaves, os dois instantes de cada mudança e os critérios de partição.

## Limites do pacote

| Módulo em `src/edital_aberto` | Responsabilidade | Contrato |
| --- | --- | --- |
| `coleta` | Rotas, paginação, limites, repetição, capturas e reprodução | `Resposta.salva` lê a captura e `Resposta.http` recebe uma resposta já obtida dentro do orçamento de coleta. Ambas produzem as mesmas observações. `lote` prepara o envelope. Nunca grava Parquet. |
| `historico` | Chaves, vínculos, cobertura, revisões e pendências | `Lote` e protocolo `Estado`. As regras não conhecem a rede, o catálogo ou o banco. |
| `edicoes` | Único gravador do histórico verificado, manifesto, recibo, restauração e leitura por hash | Aplica as regras à edição anterior. A leitura fixada recompõe índices temporários por aviso e geração, sem confiar no cache de escrita. |
| `dossie` | Evidência por revisão, cálculo, lacunas e comparação | O protocolo `Edicao` não exige caminhos, SQL ou chamadas ao portal. |
| `catalogo` | Partições, árvore estática e permissões de texto | Recebe os resumos, o dossiê e o contexto da edição. Não consulta tabelas. |
| `mensal` | Tabelas e pontos de retomada do formato mensal | Usa as rotas de coleta. A saída mensal não é entrada do histórico verificado. |

`cli.py` liga o leitor aos clientes. Os testes importam as camadas instaladas e conferem a direção das dependências. A distribuição associa os diretórios `samples` e `exemplos` aos recursos `edital_aberto.capturas` e `edital_aberto.exemplos`. As modalidades e os arquivos do navegador também vão na distribuição. Não é necessário alterar o caminho de importação.

## Contrato JSON 1

Abra `Edicoes(raiz).leitura_verificada(hash)` em um bloco `with`. `dossie(aviso, edicao)` mostra a trajetória completa. `comparar(aviso, de, ate)` usa o hash ancestral `de` e a leitura aberta em `ate`. `verificar(documento, acervo)` confere tanto o dossiê completo quanto a comparação. Abre uma leitura nova na edição declarada, resolve os registros e refaz todos os cálculos. Confira também os hashes de partida e chegada com os que esperava receber. A verificação não assina a escolha dessas edições.

- `contexto`: versão `schema`, `de` (nulo no dossiê completo), `ate`, cobertura e lacunas por etapa. A falta de uma varredura não significa que um município não teve outras compras.
- `dossie.registros`: revisões na ordem de geração e de evento. `chave` distingue tipo, dono e chave de origem. Por exemplo, o resultado pertence a `item:8026031`, e o documento 1 de uma ata não é o documento 1 de um contrato. A revisão identifica o registro, sua edição, fonte, SHA-256, observação e campos. Datas de publicação, assinatura e atualização permanecem no registro. A leitura de página não incorpora o texto ou um caminho interno não autorizado.
- `mudancas`: referências às revisões no intervalo aberto na origem e fechado no destino. A primeira observação não prova a data de criação. Um sinal do feed não substitui o detalhe. Uma alteração e sua reversão aparecem separadamente. Os caminhos de campo seguem JSON Pointer: `antes` e `depois` indicam a presença do campo, não seu valor. Consulte a revisão e sua anterior para recuperar ambos, inclusive nulos.
- `informados` referencia um campo. `calculados` traz regra e entradas, cada uma com revisão e campo. O cálculo dos termos parte de `valorInicial` e soma `valorAcrescido` com sinal. O cálculo dos itens inclui só os resultados capturados com valor. O programa usa decimais; ao consumir o JSON em Python, use `json.loads(texto, parse_float=Decimal)`.
- `lacunas`, `pendentes` e `paginas` distinguem falta de detalhe, evento sem valores conhecidos e estado da leitura. Um evento de retificação não fornece por si só duas versões comparáveis. Uma retirada exige prova ou um conjunto completo. Um intervalo sem mudança observada não exclui mudanças entre visitas.

## Replay de Sergipe

`exemplos/sergipe/ordem.json` fixa a ordem das observações. Um lote de preparação admite referências avulsas com `acao: referencia` em `detalhes`, sem afirmar que estavam abertas. A primeira edição inclui a citação local de Aracaju. A segunda acrescenta os contratos e documentos de Boquim, os termos de Pedrinhas e os históricos de obras. Essas edições não são fotografias históricas do PNCP. Os dados do acervo continuam no [formato Parquet 1](historico.md); o [formato do catálogo](catalogo.md) evolui separadamente.
