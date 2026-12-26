# Especificações

Elas dizem o que o Edital Aberto garante e por quê. Como ele faz isso está no código.

| Para entender ou mudar | Leia |
| --- | --- |
| o que o fornecedor consegue perguntar | [Produto](product.md) |
| onde cada dado fica e com que recursos | [Arquitetura](architecture.md) |
| o que se lê do PNCP e o que acontece quando ele falha | [Coleta](collection.md) |
| como um arquivo vira texto que se pode citar | [Documentos](documents.md) |
| o que cada dado quer dizer | [Modelo](model.md) |
| o que entra e sai das tabelas, e como o assistente pergunta | [Tabelas e consulta](mcp.md) |

## Como ler

- **Regra** é uma garantia. Quem precisa mudar uma regra a muda aqui, no mesmo pull request, e diz por quê.
- **Escolha atual** é como o projeto resolve isso hoje. Troque-a por uma melhor quando quiser, desde que as regras continuem valendo.
- **O que o PNCP faz** é observação. Se a fonte mudar, corrija o texto e o código.

## Como escrever

- Cada fato fica em um só lugar, e os outros textos apontam para ele.
- Cada item diz uma coisa, em frase inteira. Uma regra é escrita de modo que um teste possa reprová-la.
- Nomes de colunas, ritmos e tamanhos que o código define ficam no código.
- Um dado novo do PNCP muda o modelo. Só muda o produto se o fornecedor passar a poder perguntar algo novo.
- O que ainda não existe, e a regra que o código ainda não cumpre, aparecem em [Decidido, ainda não pronto](product.md#decidido-ainda-não-pronto). Quem entrega apaga a linha.
