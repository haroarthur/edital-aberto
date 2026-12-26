# Modelo

O que cada entidade do PNCP é no acervo, como se ligam e o que um preço quer dizer. Serve às [tabelas e à consulta](mcp.md). A linha guarda sempre o registro do PNCP inteiro, em `data`; o modelo só dá nome a partes dele.

## Entidades

| Entidade | O que é | Pertence a |
| --- | --- | --- |
| `purchase` | a contratação (o edital) | |
| `item` | um item dela, com o valor estimado | contratação |
| `result` | quem venceu um item, e por quanto | item |
| `price_record` | uma ata de registro de preço | contratação |
| `contract` | um contrato ou empenho publicado como contrato | contratação |
| `amendment` | um termo de um contrato | contrato |
| `commitment` | um empenho ligado a um contrato | contrato |
| `invoice` | um instrumento de cobrança, com a resposta fiscal que o PNCP guardou | contrato |
| `invoice_item` | um produto ou serviço informado na nota | nota fiscal |
| `price_record_party` | um órgão e sua unidade, com município e papel na ata | ata |
| `document` | um arquivo publicado, sem o texto | contratação, ata, contrato ou termo |
| `event` | uma linha do histórico do PNCP | contratação, ata ou contrato |

## Campos

`src/edital_aberto/model/fields.csv` é o dicionário e a única definição das colunas. Cada linha diz a entidade, o nome do campo no PNCP, a coluna, o tipo, o significado e a página do manual de integração 2.6 de onde ele veio. Onde o manual não define, a linha diz `Sem definição oficial no manual 2.6.`; uma "Leitura do projeto" depois disso é interpretação nossa. O arquivo vai no programa, que o mostra pela ferramenta `fields`, e na raiz do acervo publicado.

- A coluna leva o nome do PNCP, com `_` no lugar do ponto: `orgaoEntidade.cnpj` é `orgaoEntidade_cnpj`. `url` já é o endereço da resposta, por isso o campo `url` de um arquivo é `url_documento`.
- Uma lista dentro do registro fica em uma coluna `JSON`. Os campos de dentro dela têm linha no dicionário e não têm coluna.
- Um campo novo do PNCP já está em `data`. O dicionário dá nome e tipo. Para abrir em colunas o conteúdo de dias já publicados, refazem-se as tabelas a partir do registro de respostas.

## A ata tem um nome só

A lista diária de atas e o endereço de uma ata chamam os mesmos dados por nomes diferentes (`vigenciaFim` e `dataVigenciaFim`, `objetoContratacao` e `objetoCompra`). As colunas e as respostas do programa usam os do endereço da ata. `data` guarda os nomes que o PNCP mandou.

## Ligações

| Ligação | Origem |
| --- | --- |
| contrato → contratação | declarada pelo PNCP, em `numeroControlePncpCompra` |
| ata → contratação | declarada pelo PNCP: na lista de atas, em `numeroControlePNCPCompra` (coluna `numeroControlePncpCompra`); no endereço da ata, no próprio caminho |
| contrato → ata | declarada pelo PNCP, em `numeroControlePncpAta`, quando há |
| contrato → item | **dedução do projeto**: o PNCP não diz |
| nota fiscal → contrato; parte envolvida → ata | declaradas pelo PNCP, no endereço da resposta |
| produto da nota → item da contratação | não há ligação: `numeroProduto` pertence só à nota |

Toda linha traz em `purchase` a contratação a que pertence.

A dedução está só em `contract_item_deduced`, uma forma que o programa calcula: liga o contrato aos itens que o fornecedor dele venceu na contratação que o contrato informa. Cada linha traz `numeroItemDeduzido` e `regraDeducao`. A tabela `contract` não tem coluna de item. Um fornecedor com mais de um contrato na mesma contratação liga cada um deles a todos os itens que venceu.

## Preços

`price`, também calculada pelo programa, reúne quatro tipos de preço sem somar nem comparar um com o outro.

| `tipo` | De onde | Unidade e quantidade | `dataPreco` |
| --- | --- | --- | --- |
| `estimado` | item | do item | `dataAtualizacao` do item |
| `vencedor` | resultado não cancelado | unidade do item, quantidade homologada | `dataResultado` |
| `contratado` | contrato, `valorGlobal` | o PNCP não informa | `dataAssinatura` |
| `cobrado` | produto ou serviço na nota, `valorUnitario` e `valor` | `unidade` e `quantidade` da nota | `dataEmissaoDocumento` ou `notaFiscalDTO.dataEmissao` |

- `situacaoValor` diz por que falta um número: `sigiloso`, `não informado` ou `simbólico` (contrato de até R$ 1).
- Termos e apostilamentos ficam em `termos`, ao lado do valor do contrato. Nunca são somados a ele: o campo não diz se o valor global já os inclui.
- `governoRecebe` marca o contrato de receita, em que o governo recebe o dinheiro. `get_tender` o marca também no contrato, em `governo_recebe`.

## Notas fiscais e órgãos das atas

`invoice.jsonResponseNFe` preserva o texto original, inclusive nulo e HTML de erro. Quando o texto é JSON, `notaFiscalDTO`, `itensNotaFiscal` e `eventosNotaFiscal` ficam disponíveis separadamente. Sem uma lista válida com produtos, `situacaoItensNotaFiscal` diz `não informados`. Isso não cria um preço de R$ 0. A visão `invoice_item` lê, por exemplo, `9.333,00` como 9.333 reais, não como 9,333 reais. Cobrança não prova pagamento.

`price_record_party` guarda o órgão, a unidade, o lugar e o papel de cada linha. A ata vem do endereço da resposta; a posição na lista identifica a linha porque o PNCP não dá um identificador próprio à parte.

## O que não é coletado

Planos, intenções, órgãos da ata e notas fiscais têm decisão de entrar na coleta, na ordem de [decidido, ainda não pronto](product.md#decidido-ainda-não-pronto). O quadro diz por que cada dado ainda está fora.

| Dado | Por que não |
| --- | --- |
| Planos de contratações (PCA) | são planejamento, sem proposta a receber, e o PNCP não os liga à contratação de forma utilizável |
| Intenções de registro de preço | acontecem entre órgãos, antes da contratação; o manual 2.6 não traz consulta delas entre as páginas usadas aqui |

Um dado novo entra como uma rota nova na [coleta](collection.md), sem mudar o formato do registro.
