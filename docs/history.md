# Histórico observado

O modelo conserva as respostas originais e seus instantes de observação. A primeira consulta confirma quando o acervo viu o registro, não quando ele começou a existir. Recontar as observações não recupera mudanças que ocorreram entre duas consultas.

## Reconstrução local

```sh
edital-aberto reconstruir origem.sqlite3 destino.sqlite3
edital-aberto congelar origem.sqlite3 > capturas.jsonl
edital-aberto reconstruir capturas.jsonl destino-das-capturas.sqlite3 --capturas
```

O destino não pode existir. Se o esquema mudar, reconstrua o banco antes de usá-lo com a versão nova. A reconstrução usa somente lotes e capturas, valida o SHA-256 dos bytes e materializa as tabelas novamente em ordem. A saída congelada preserva os identificadores dos lotes e das capturas. Ela guarda os bytes em Base64 sem reformatar o corpo JSON. O hash identifica bytes, mas não autentica a origem.

Uma tentativa HTTP com erro não apaga a última revisão válida. Uma resposta inválida fica no bruto sem impedir a projeção de outras respostas. O catálogo informa quando o lote foi interrompido. Um resultado vazio também não prova retirada. Para distinguir uma ausência no corpo de uma chamada que falhou ou não ocorreu, consulte os exemplos no [modelo de dados](data-model.md).

## Replay de Sergipe

`examples/sergipe/order.json` fixa a sequência das observações. O replay mantém os arquivos salvos e indica quais posições deles sustentam os registros. Um fragmento antigo não é o corpo HTTP original. Quando o arquivo não guarda a URL completa, o catálogo mostra a rota à qual o conteúdo se refere, sem inventar parâmetros.

O primeiro corte inclui a citação local de Aracaju. O segundo acrescenta os contratos e documentos de Boquim, os termos de Pedrinhas e os históricos de obras. As datas do ensaio não reconstituem estados históricos do serviço. A exportação de edições e o tratamento de anexos inteiros ficam fora desta versão.
