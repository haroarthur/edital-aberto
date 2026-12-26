# Tabelas e consulta

`tables` transforma o registro em um banco DuckLake. O programa MCP lê esse banco por HTTPS ou de uma cópia local e responde ao assistente. Ele ainda não lê o texto dos documentos.

## Regras das tabelas

- Há uma tabela por [entidade](model.md#entidades). Outras quatro contam a história do acervo: `gap` (lacunas), `changes` (o que mudou), `records` (um resumo de cada registro) e `archive` (os dias publicados).
- A resposta mais nova de um endereço substitui a anterior. O que mudou ou saiu fica em `changes`, com o valor antigo e o novo.
- Uma repetição sem diferença não é mudança. O primeiro valor lido não prova qual era o anterior.
- Cada dia entra inteiro ou não entra, sempre depois do último publicado.
- A publicação de um dia não interrompe uma pergunta em curso.

### Quando algo sai

A contratação excluída continua nas tabelas, com a marca de excluída. As outras linhas que saem ficam só em `changes`. Só uma resposta do PNCP faz algo sair:

| O PNCP respondeu | O que sai |
| --- | --- |
| histórico inteiro que termina na exclusão do próprio registro | o registro, na data do evento |
| 404, 410 ou 422 no endereço do registro | o registro, na hora da resposta |
| lista de partes sem uma linha que ela tinha, ou 204, 404, 410 ou 422 no endereço dessa lista | a linha |
| o endereço do registro responde, mas nenhuma lista o mostra | nada; `get_tender` avisa em `fora_das_listas` |
| qualquer outra coisa | nada; é uma falha e vira lacuna até o mesmo endereço responder |

Um registro excluído volta quando uma lista o mostra de novo, a menos que o histórico ainda termine em exclusão.

## Regras da consulta

| Ferramenta | Responde |
| --- | --- |
| `search` | contratações por palavras e filtros, e quem venceu cada item encontrado |
| `get_tender` | uma contratação de qualquer estado e época, pelo número de controle |
| `list_changes` | o que mudou desde uma data |
| `query` | um `SELECT` sobre as tabelas do modelo |
| `fields` | o significado de cada campo |

### O que uma pergunta alcança

- Aberta é a contratação divulgada cujo prazo não venceu na hora da pergunta, mesmo que as propostas ainda não tenham começado.
- Sem período, `search` e `query` leem só as abertas. Com `since` e `until`, leem toda contratação cujo prazo termina no período.
- Excluídas não entram em `search` nem em `query`. `get_tender` ainda as abre.
- As palavras procuradas estão todas no objeto, ou em um mesmo item junto com o objeto. O filtro de benefício vale para esse mesmo item.
- Um período maior do que uma pergunta aguenta é recusado, com o `since` mais antigo que cabe.

### O que uma resposta diz

- Os estados e os dias que cobriu, o atraso, as lacunas e quantos bytes baixou.
- O número de controle, o endereço no PNCP e a última verificação de cada contratação.
- De onde continuar, quando a resposta não coube inteira.
- Em `query`, as linhas são as que o SQL pediu: a resposta só acrescenta os endereços e avisa se foi cortada.

### Limites

- O SQL do assistente só lê o banco. Arquivos, rede e extensões ficam fechados antes da primeira pergunta.
- O programa não soma preços nem tira média, e não confere se o SQL do assistente faz isso.
- Toda pergunta tem limite de memória e de tamanho da resposta. `query` tem também limite de tempo.

## Escolhas atuais

- Os limites estão em `src/edital_aberto/mcp/service.py`. O período vai até 120 dias porque, em um ano nacional simulado com 0,1 s por pedido HTTP, 120 dias responderam em até 15 segundos e 365 passaram de 1 GB de memória.
- As versões anteriores do banco ficam por 7 dias, para as perguntas em curso.
- Um arquivo do banco só é reescrito quando 10% das linhas dele foram excluídas. Sem esse limite, um dia chegou a 34 GB de disco temporário, mais do que a máquina gratuita tem.
- O programa é um só arquivo `.mcpb` para macOS, Windows e Linux, sem Python instalado. `python scripts/build_mcpb.py edital-aberto.mcpb` o gera. Quem instala informa o endereço do acervo e as siglas dos estados, ou `BR`.
