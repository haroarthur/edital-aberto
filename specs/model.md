# Modelo

O que cada entidade do PNCP é no acervo, como se ligam e o que um preço quer dizer. Cada linha guarda o registro do PNCP inteiro em `data`; o modelo só dá nome a partes dele.

| Entidade | O que é | Pertence a |
| --- | --- | --- |
| `purchase` | a contratação (o edital) | |
| `item` | um item, com o valor estimado | contratação |
| `result` | quem venceu um item, e por quanto | item |
| `price_record` | uma ata de registro de preço | contratação |
| `contract` | um contrato ou empenho publicado como contrato | contratação |
| `amendment` | um termo de contrato | contrato |
| `commitment` | um empenho | contrato |
| `document` | um arquivo publicado, sem o texto | contratação, ata, contrato ou termo |
| `event` | uma linha do histórico do PNCP | contratação, ata ou contrato |

## Campos

`src/edital_aberto/model/fields.csv` é a única definição das colunas: nome no PNCP, tipo, significado e página do manual de integração 2.6. Onde o manual não define, a linha diz isso e marca a leitura do projeto.

- A coluna leva o nome do PNCP, com `_` no lugar do ponto. Uma lista fica em uma coluna `JSON`.
- A lista de atas e o endereço da ata dão nomes diferentes aos mesmos dados. As colunas usam os do endereço.
- Um campo novo já está em `data` e ganha coluna com uma linha no dicionário. Os dias antigos o recebem quando as tabelas são refeitas.

## Ligações

O PNCP declara as ligações de contrato e ata com a contratação e, quando há, de contrato com ata. Ele não diz a que item um contrato se refere.

`contract_item_deduced` deduz isso: liga o contrato aos itens que o fornecedor venceu na mesma contratação, com a regra em `regraDeducao`. Um fornecedor com mais de um contrato na contratação liga cada um a todos os itens que venceu. A tabela `contract` não tem coluna de item.

## Preços

`price` junta os três preços sem somar nem comparar um com o outro.

| `tipo` | De onde | Unidade e quantidade | `dataPreco` |
| --- | --- | --- | --- |
| `estimado` | item | do item | `dataAtualizacao` do item |
| `vencedor` | resultado não cancelado | unidade do item, quantidade homologada | `dataResultado` |
| `contratado` | contrato, `valorGlobal` | o PNCP não informa | `dataAssinatura` |

- `situacaoValor` diz por que falta um número: `sigiloso`, `não informado` ou `simbólico` (contrato de até R$ 1).
- Termos ficam em `termos` e nunca são somados ao contrato: o PNCP não diz se o valor global já os inclui.
- `governoRecebe` marca o contrato em que o governo recebe o dinheiro.
