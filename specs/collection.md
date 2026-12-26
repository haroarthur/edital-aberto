# Coleta e registro

A coleta traz o que o PNCP publicou ou mudou e declara o que não conseguiu trazer.

## Registro

`responses/AAAA/MM/DD.parquet` tem uma linha por leitura: `route`, `url`, `seen_at` (UTC), `status` (nulo sem resposta) e `body`, como veio.

- Um arquivo publicado nunca é reescrito nem apagado.
- Uma falha também é uma linha: é ela que declara a lacuna.
- Uma página lida só para comparar, ou para saber quantas são, entra sem o corpo quando não traz nada a ler.

## O que a coleta faz

1. Depois da meia-noite, lê as listas de atualização do dia que fechou: contratações, contratos e atas. São três porque a data da contratação não muda quando muda um contrato ou uma ata dela.
2. Lê o histórico de cada registro que mudou e busca só as partes que ele cita.
3. Segue a ordem: contratações abertas, pelo prazo mais próximo; encerradas; resultados, contratos e atas.
4. Compara as listas com o acervo: as abertas toda semana; as contratações e os contratos do último ano todo mês.
5. Grava as respostas, depois o estado, e sai quando o tempo acaba. A execução seguinte continua. Cada execução anota o que gastou, e é daí que sai o [orçamento](architecture.md#orçamento).

Entra a contratação cujo prazo de proposta termina depois da publicação e do início do acervo. Ela é seguida depois de encerrar. Contratos e atas só entram com a contratação deles.

O estado guarda só o que falta ler e o que as tabelas ainda não mostram. Perdido, ele se refaz do registro e das tabelas, sem chamar o PNCP. Se um dos dois não tem um dia que o outro tem, a coleta para e pede que seja completado.

## Execução agendada

`.github/workflows/coleta.yml` roda `edital_aberto.daily` de hora em hora, uma execução por vez.

- Nenhuma chamada é feita das 4h às 5h de Brasília, a manutenção do PNCP (pedido de acesso à informação 18002.015781/2026-20).
- Se o PNCP recusar a primeira execução com 401, 403 ou 429, nenhuma outra o chama até alguém apagar `refused.json` do estado.
- Um dia fechado é publicado nesta ordem: registro, arquivos novos de `data/`, catálogo `edital.ducklake`, e só então a remoção dos arquivos que nenhuma versão retida cita. Cada passo pode ser repetido.
- O estado é gravado como um conjunto: uma gravação cortada deixa o anterior inteiro. Um estado mais antigo que o registro é descartado.

| Área no Hugging Face | Guarda |
| --- | --- |
| `edital-aberto`, conjunto de dados público | `responses` e `pages` |
| `edital-aberto-publico`, bucket público | as tabelas |
| `edital-aberto-estado`, bucket privado | o estado |
| `edital-aberto-originais`, bucket privado | os originais à espera de leitor melhor |

## O que uma lista prova

`traversed` diz que cada página trouxe as linhas que anuncia. `verified` diz que os registros distintos cobrem o total informado pelo PNCP.

- Uma página com menos linhas do que anuncia não vale: a leitura recomeça dali.
- Uma lista a que falta registro é relida até cobrir o total. Se uma volta não chega mais perto, a coleta segue e declara a diferença em `gaps.differences`.
- A lista de abertas muda durante a leitura. Por isso ninguém é dado como ausente antes de uma segunda volta.
- Uma linha sem número de controle legível fica fora das tabelas e é declarada. Um ano fora do padrão, como `20226`, é guardado como veio.

## O que poderia escapar

| Caso | Como se pega |
| --- | --- |
| Contratação excluída | A comparação nota a falta em até 7 dias, se aberta, ou cerca de 36. O histórico dá a data e o motivo |
| Contrato que some da lista | Sem exclusão no histórico, o acervo escreve "fora da lista desde", nunca "excluído" |
| Correção que não move a data | A comparação mensal confere a linha inteira |
| Valor anterior à primeira leitura | Aparece como "mudou", sem valor antigo |
| Ata excluída, e exclusão ou correção sem data depois de um ano da publicação | Não é procurada: é uma lacuna declarada |

Cancelamento, erro ou falta em uma lista não provam exclusão.

## Ritmo

O intervalo de cada rota está em `pncp/endpoints.py` e vale para o projeto inteiro, com até quatro conexões. Um 429 pede 60 segundos de espera e corta o ritmo pela metade.

| Rota | Ritmo | Por quê |
| --- | --- | --- |
| Históricos, itens, resultados e arquivos | 2,8 por segundo | sem recusa em 49 minutos seguidos |
| Listas de contratações | uma por 3,1 s | a uma por 1,05 s, o PNCP recusou depois de 7 chamadas |
| Listas de contratos e de atas | uma por 1,05 s | sem recusa no que um dia pede |

A coleta usa uma conexão. As primeiras 37 execuções no GitHub fizeram 68.718 chamadas sem recusa.

## Como a fonte se comporta

| Situação | O que o PNCP devolve |
| --- | --- |
| Contratação excluída | 410, fora das listas; o histórico continua público |
| Número que nunca existiu | 404 |
| Documento excluído | 422, fora da lista; o histórico guarda título, data e motivo |
| Órgão novo em uma ata | a data muda, mas o histórico não diz por quê |
| Histórico longo e empenhos | páginas; as outras partes vêm em listas simples |

## Falhas

| Acontece | A coleta |
| --- | --- |
| Queda, 429 ou 5xx | tenta de novo com espera crescente, registra a falha e segue. Uma contratação aberta segura o dia até a quarta falha, nove horas depois da primeira |
| Execução morta | a seguinte parte do último estado inteiro, sem perder resposta nem pôr uma antiga depois de uma nova |
| Duas execuções em máquinas diferentes | podem fazer as tabelas voltarem a um valor antigo; por isso o projeto roda uma por vez |
| Dia que não cabe no tempo | abertas em dia; o resto aparece como atraso |
| Certificado inválido | para e avisa |
| Duas execuções seguidas sem nenhuma resposta do PNCP, ou lista parada na mesma página duas vezes | a execução aparece como falha no GitHub; o que foi lido é gravado |

## Aceite

- Para um dia fechado, os totais do acervo são iguais aos das listas do PNCP, ou cada diferença está listada.
- Uma lista que muda durante a leitura não perde registro.
- Interrompida em qualquer ponto, a coleta retoma sem perder registro.
- Uma leitura que falha ou vem pela metade não altera o que estava guardado nem vira exclusão.
- Apagados as tabelas e o estado, o registro sozinho traz as mesmas respostas.
