# Tabelas e consulta local

`tables` transforma o registro em um banco DuckLake: o catálogo `edital.ducklake` e arquivos Parquet em `data/`. O programa MCP o lê por HTTPS, sem conta nem chave, ou de uma cópia local. Não lê texto de documentos nem chama o PNCP.

## Tabelas

Há uma tabela por entidade do [modelo](model.md) e mais quatro: `gap` (lacunas), `changes` (o que mudou, de quê para quê), `records` (uma linha por número de controle) e `archive` (os dias publicados).

- Cada dia é mesclado por chave, depois do último publicado. A resposta mais nova de um endereço substitui a anterior, e o que saiu dela fica em `changes` como retirado.
- As versões anteriores ficam por 7 dias, para não interromper sessões abertas.
- Uma repetição sem diferença não é mudança. O primeiro valor lido não prova qual era o anterior.
- Um dia sem arquivo não é erro: as respostas dele estão no arquivo seguinte.

Só o PNCP tira um registro ou uma linha:

| O PNCP respondeu | O que sai |
| --- | --- |
| Histórico inteiro, com a exclusão do próprio registro no fim | o registro, na data do evento |
| 404, 410 ou 422 no endereço do registro | o registro, na hora da resposta |
| O endereço responde, mas nenhuma lista o mostra | nada: `get_tender` avisa em `fora_das_listas` |
| Lista de partes sem uma linha que tinha, ou 204, 404, 410 ou 422 nesse endereço | a linha, como retirada |

Qualquer outra resposta é falha: vira lacuna, até o mesmo endereço responder, e não apaga nada. Um registro excluído volta quando uma lista o mostra, salvo se o histórico ainda termina em exclusão.

## Consulta

| Ferramenta | Responde |
| --- | --- |
| `search` | contratações por palavras e filtros, e quem venceu cada item encontrado |
| `get_tender` | uma contratação de qualquer estado e época, pelo número de controle |
| `list_changes` | o que mudou desde uma data |
| `query` | um `SELECT` sobre as tabelas do modelo, `price` e `contract_item_deduced` |
| `fields` | os campos de uma entidade e o significado de cada um |

- Aberta quer dizer divulgada e com prazo que não venceu na hora da pergunta, mesmo que as propostas ainda não tenham começado.
- As palavras estão no objeto ou em um mesmo item que o objeto completa. O filtro de benefício vale para esse mesmo item.
- Toda resposta diz os estados e os dias que cobriu, o atraso, as lacunas e quantos bytes baixou. Cada contratação traz número de controle, endereço no PNCP e última verificação.
- O programa não soma nem tira média de preços. O SQL que o assistente escreve não é conferido.
- O SQL alcança só o banco, em modo de leitura: arquivos, rede e extensões ficam fechados antes da primeira pergunta. Limites: 1 GB de memória, 20 segundos e 40.000 caracteres por resposta, que diz de onde continuar.

## Período

Sem período, `search` e `query` leem só as abertas. Com `since` e `until`, alcançam toda contratação cujo fim das propostas está no período. A resposta diz quantas não têm resultado, itens lidos ou têm lacuna. Contratações encerradas antes do início do acervo e as excluídas não entram.

Uma pergunta lê até 120 dias. Um período maior é recusado com o `since` mais antigo que cabe. Em um ano nacional simulado, com 0,1 s por pedido HTTP, 120 dias responderam em até 15 segundos e 365 dias passaram de 1 GB de memória.

## Instalação

Um só arquivo `.mcpb` serve para macOS, Windows e Linux, sem Python instalado. `python scripts/build_mcpb.py edital-aberto.mcpb` o gera. Quem instala informa o endereço do acervo e as siglas dos estados, ou `BR`.
