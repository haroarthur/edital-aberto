# Modelo

O modelo diz o que cada dado do PNCP é no acervo, como os dados se ligam e o que um preço quer dizer.

## Entidades

| Tabela | O que é uma linha | Pertence a |
| --- | --- | --- |
| `purchase` | uma contratação (o edital) | |
| `item` | um item, com o valor estimado | contratação |
| `result` | quem venceu um item, e por quanto | item |
| `price_record` | uma ata de registro de preço | contratação |
| `contract` | um contrato, ou um empenho publicado como contrato | contratação |
| `amendment` | um termo de contrato | contrato |
| `commitment` | um empenho | contrato |
| `document` | um arquivo publicado, sem o texto | contratação, ata, contrato ou termo |
| `event` | uma linha do histórico do PNCP | contratação, ata ou contrato |

## Regras

### Campos

- Cada linha guarda em `data` o registro do PNCP inteiro. As colunas só dão nome e tipo a partes dele.
- `src/edital_aberto/model/fields.csv` é a única definição das colunas: nome no PNCP, tipo, significado e página do manual de integração 2.6.
- Onde o manual não define um campo, o dicionário diz isso e marca o significado como leitura do projeto.
- A coluna leva o nome do PNCP, com `_` no lugar do ponto. Quando a lista de atas e o endereço da ata dão nomes diferentes ao mesmo dado, vale o do endereço.
- Um campo novo é uma linha no dicionário. A coluna aparece quando as tabelas são refeitas; até lá, o valor já está em `data`.

### Ligações

- O PNCP declara a contratação de cada contrato e ata e, quando há, a ata de um contrato.
- O PNCP não diz a que item um contrato se refere, e a tabela `contract` não finge que diz.
- `contract_item_deduced` deduz essa ligação: une o contrato aos itens que o mesmo fornecedor venceu na contratação. Se o fornecedor tem mais de um contrato ali, cada um fica ligado a todos esses itens. Cada linha traz a regra em `regraDeducao`.

### Preços

`price` junta três tipos de preço. Ela nunca soma nem compara um tipo com outro.

| `tipo` | De onde vem | Unidade e quantidade | Data |
| --- | --- | --- | --- |
| `estimado` | item | as do item | última atualização do item |
| `vencedor` | resultado não cancelado | unidade do item e quantidade homologada | data do resultado |
| `contratado` | valor global do contrato | o PNCP não informa | assinatura |

- Quando falta o número, `situacaoValor` diz por quê: `sigiloso`, `não informado` ou `simbólico` (contrato de até R$ 1).
- Os termos aparecem ao lado do contrato e nunca são somados a ele, porque o PNCP não diz se o valor global já os inclui.
- `governoRecebe` marca o contrato em que o governo recebe o dinheiro.
