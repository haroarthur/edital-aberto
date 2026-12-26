# Coleta e registro

A coleta traz o que o PNCP publicou ou mudou e declara o que não conseguiu trazer. Serve a C1, C3, C4, C5 e C6.

## Registro

`responses/AAAA/MM/DD.parquet`, uma linha por leitura:

| Coluna | Conteúdo |
| --- | --- |
| `route` | nome da rota em `pncp/endpoints.py` |
| `url` | endereço completo, com os parâmetros |
| `seen_at` | quando foi lida, em UTC |
| `status` | código HTTP, ou nulo quando não houve resposta |
| `body` | corpo como veio |

- Um arquivo publicado nunca é reescrito nem apagado.
- As linhas ficam em grupos de 4.096, para que juntar um dia não o guarde inteiro na memória. Juntar o dia útil do acervo completo, 91.700 respostas, leva 3 segundos e 1,6 GB (medido com corpos gravados, fora do GitHub).
- Uma falha também é uma linha. É ela que declara a lacuna.
- Uma resposta repetida não atrapalha: as tabelas usam a mais recente de cada endereço e só veem mudança quando o conteúdo muda.
- Uma página lida só para comparar entra sem o corpo quando não traz nada a ler: cada linha é igual à do acervo, já foi vista depois das tabelas, não entra no acervo ou mudou depois do dia fechado. Guardá-las inteiras quase dobraria o registro.
- A primeira olhada na página 1 de uma lista com mais de uma página, que só diz quantas são, também entra sem o corpo. A página é lida de novo no fim, e o corpo entra então.
- Uma rota nova do PNCP é um valor novo em `route`.

## O que a coleta faz

1. Depois da meia-noite, lê as três listas de atualização do dia que fechou: contratações, contratos e atas. Lê da última página para a primeira. Não lê a lista de inexigibilidades, que não abrem para propostas.
2. Lê o histórico de cada contratação do acervo que mudou e busca só as partes que ele cita. De uma ata nova ou mudada, lê também o endereço dela, que traz o que a [lista não traz](model.md#o-que-vem-de-outro-lugar).
3. Trabalha em ordem: contratações abertas, pelo prazo mais próximo; depois as encerradas; por último, resultados de item, contratos e atas. Só as listas e as abertas têm hora: cerca de 13.200 chamadas em um dia útil, em qualquer idade do acervo.
4. Compara as listas com o acervo: as contratações abertas toda semana; as contratações e os contratos do último ano todo mês, um pedaço por dia, do mais novo para o mais antigo. Quem falta ou tem outra linha volta à lista do que ler. De quem sumiu, lê o histórico e, se ele não explicar a falta, o endereço do próprio registro. A volta mensal só começa depois da primeira lista de abertas inteira. A dos contratos recua então até a publicação da contratação mais antiga que entrou, porque uma contratação já aberta pode ter contratos anteriores à primeira carga.
5. Dos [cadastros](model.md#cadastros), as listas de códigos e a de países são lidas depois das abertas e das comparações e antes do resto da fila, de novo a cada semana; o órgão e a unidade que o acervo cita e ainda não guarda, uma vez, com o tempo que sobrar. O que falha volta a ser pedido com a espera de uma parte, e uma lista que vem vazia conta como falha.
6. Grava as respostas, depois o estado, e sai quando acaba o tempo que recebeu. A execução seguinte continua. Uma vez por dia, as respostas do dia entram no registro como um arquivo.
7. Anota o que gastou: chamadas e ritmo por rota, recusas, GB, segundos, processador, memória e disco.

Entra a contratação cujo prazo de proposta termina depois da publicação e depois do início do acervo, mesmo que já tenha encerrado quando a lista é lida. Ela é seguida depois de encerrar. A primeira carga é a mesma coleta com o registro vazio, a partir da lista de abertas.

O estado é um arquivo só: o que falta ler, o último dia fechado de cada lista, onde parou a comparação e o que foi visto depois do último dia das tabelas. O que o acervo já tem não se repete nele: a coleta consulta a tabela `records` do banco DuckLake ([tabelas](mcp.md#tabelas)) quando lê uma lista, e o banco uma vez por dia para procurar órgãos e unidades novos. Uma execução sem nada a fazer não chama o PNCP, não abre o banco e grava 1 KB.

Sem o estado, o registro diz quais dias estão fechados e quais partes um histórico cita sem que alguém as tenha lido, e `records` no banco DuckLake diz o que está no acervo. Nada disso chama o PNCP. O registro e as tabelas têm de ter os mesmos dias; se falta um dia a qualquer dos dois, a coleta para e pede que seja completado, em vez de recomeçar o acervo. Uma resposta que a coleta tinha recusado, por malformada, não conta como lida: a parte volta à fila. Com 44 mil respostas por dia, leva 22 segundos e 3,5 GB de memória para um mês de registro, 4,5 minutos e 5,6 GB para um ano e 15 minutos e 6,7 GB para três (medido em dados sintéticos, fora do GitHub).

## Execução agendada

`.github/workflows/coleta.yml` começa de hora em hora, no minuto 17, uma execução por vez, e roda `python -m edital_aberto.daily PASTA --store hf:CONTA`. Sem `hf:`, `--store` é uma pasta, e tudo roda sem a conta.

- A máquina começa vazia. A execução traz o estado gravado pela anterior, coleta por 45 minutos, lê documentos ao lado e grava o estado no fim. O resto dos 50 minutos é para publicar.
- Como a coleta, a leitura e a publicação anotam o que gastaram, e é daí que sai o [orçamento](architecture.md#orçamento): a leitura, o que baixou e em quanto tempo, as páginas lidas como texto, como imagem ou não lidas, processador, memória e disco temporário; a publicação, o histórico que trouxe, o que enviou, o tempo, o processador e a memória. O atraso do agendamento está no registro de execuções do GitHub.
- O PNCP tem manutenção das 4h às 5h de Brasília (resposta do ministério de 10 de dezembro de 2026, pedido de acesso à informação 18002.015781/2026-20). O tempo de coleta de uma execução acaba às 4h, e nessa hora nenhuma chamada é feita. Uma execução que começa nos 5 minutos anteriores também não coleta. Publicar um dia já juntado não chama o PNCP e não espera.
- A primeira execução faz algumas chamadas de cada rota. Se o PNCP recusar alguma com 401, 403 ou 429, ela grava `refused.json` no estado e nenhuma execução chama o PNCP até alguém apagar o arquivo.
- Quando o dia fechado está pronto, a execução o junta, grava o estado e só então publica, nesta ordem: o arquivo do registro, os arquivos Parquet novos em `data/`, o catálogo `edital.ducklake` (e `fields.csv`) por último, e a remoção dos arquivos em `data/` que nenhuma versão retida cita mais. Um dia publicado nunca é reescrito no registro. Cada passo pode ser repetido: a execução seguinte termina o que ficou pela metade.
- No primeiro dia útil, a lista de atualização da modalidade 6 do dia fechado é lida uma segunda vez, da primeira página em diante, e o que só uma das leituras trouxe fica em `second_reading.json`, no estado. Se essa leitura não couber antes da manutenção, o dia é juntado em uma execução posterior.
- `--rebuild` refaz as tabelas do registro inteiro e as publica. No GitHub, é a opção `rebuild` ao iniciar o `coleta.yml` à mão, com até 6 horas. Se outra execução agendada entrar na fila enquanto essa espera, o GitHub cancela a que espera, e ela é pedida de novo.

| Área | Com `hf:CONTA` | Guarda |
| --- | --- | --- |
| Registro | conjunto de dados público `CONTA/edital-aberto` | `responses` e `pages` |
| Tabelas | bucket público `CONTA/edital-aberto-publico` | o que o programa MCP lê |
| Estado | bucket privado `CONTA/edital-aberto-estado` | o que só a próxima execução pode ter |
| Originais | bucket privado `CONTA/edital-aberto-originais` | os arquivos à espera de leitor melhor |

O estado é gravado como um conjunto: cada arquivo leva o nome do seu conteúdo, e `manifest.json`, que os cita, vai por último. Uma gravação cortada deixa o conjunto anterior inteiro. Uma execução morta antes de gravar perde o que leu, e a seguinte pede de novo. Os originais retidos saem da máquina antes do estado que conta com eles, e os que deram lugar a outros só são apagados depois dele. Um estado mais antigo que o último dia do registro é descartado como um estado perdido, para que respostas antigas não entrem depois de dias mais novos.

O fluxo reativa a si mesmo pela API do GitHub a cada execução, para que o agendamento não pare depois de 60 dias sem atividade no repositório. Que isso reinicie a contagem não foi verificado. A coleta roda com uma conta real desde 25 de dezembro de 2026 e guarda nela o estado; até o dia 26, nenhum dia tinha sido publicado no registro nem nas tabelas.

## O que uma lista prova

Ler todas as páginas e ter todos os registros são duas coisas, e a coleta responde às duas em cada lista:

| Campo | Quer dizer |
| --- | --- |
| `traversed` | cada página até a primeira trouxe as linhas que o próprio cabeçalho anuncia |
| `verified` | os registros distintos cobrem o último total informado. Na lista de abertas, os que estavam abertos no começo da volta cobrem o total daquele momento |

- Uma página com menos linhas do que anuncia não vale: a lista para nela, e a execução seguinte recomeça dali.
- Uma linha sem número de controle legível fica fora da coleta e das tabelas, e o resto da lista segue. A lista sai como não verificada, com o número que a linha traz em `gaps.differences`, e a página inteira fica no registro. Uma página com várias linhas e nenhuma legível é outro formato de resposta e não vale.
- O ano no número de controle pode não ter quatro dígitos: o PNCP publicou `.../20226`, um erro de digitação, e os endereços do registro respondem com esse ano. Ele é guardado como veio.
- Uma lista percorrida a que ainda falta registro é percorrida outra vez, até cobrir o total. Se uma volta inteira não chega mais perto dele, a coleta segue e declara a diferença em `gaps.differences`. A execução declara cada dia que fechou com falta, mesmo que feche vários. Depois dela, só a última leitura de cada lista continua declarada, até a seguinte. O registro guarda cada página lida, e com elas a diferença de cada dia.
- Na lista de abertas também entram linhas durante a leitura, e elas empurram outras para páginas já lidas sem que o total acuse. Por isso ninguém é dado como ausente antes de uma segunda volta. Em horário de expediente sempre entra alguma, então cada volta responde pelo total do momento em que começou; quem entra depois vem na lista do dia ou na comparação semanal. A primeira lista não tem acervo que mostre o que uma volta escondeu: ela sempre dá as duas, uma vez. A segunda custa de 28 minutos a 1,6 hora, conforme a página demore 3,1 segundos, a média das listas, ou 10,9, a única de abertas medida.
- Com 26.765 abertas simuladas, as duas voltas não perdem nenhuma à noite e perdem 2 em horário de expediente, que aparecem na comparação semanal. Nela, uma falta apontada por engano custa a leitura do histórico e do endereço, que mostra a contratação no lugar.
- As listas de contratos e de atas esperam a primeira lista de abertas e as listas de contratações do dia, porque só entram com a contratação delas.

## Chamadas necessárias

| Chamada | Quando | Por que não dá para poupar |
| --- | --- | --- |
| O registro em si, de contratação e de contrato | só de quem sumiu de uma lista sem que o histórico explique | a lista traz o registro inteiro, e o sigilo do orçamento vem nos itens. Mas só o endereço do registro diz se ele ainda existe e data a falta |
| Endereço da ata | uma por ata nova ou mudada | a lista não traz o município, a modalidade nem o número sequencial. Se o PNCP não a servir ali, nada muda: a lista acabou de mostrá-la |
| Listas de códigos e de países | 15 por semana | nenhuma outra resposta traz as descrições |
| Órgão e unidade | uma vez cada, quando o acervo os cita | o registro traz o nome, não o cadastro |
| Histórico | uma por contratação que mudou | só ele diz quais partes mudaram. Pulá-lo quando a data da própria contratação é a mais recente perderia mudanças em 12 de 32 casos |
| Itens | contratação nova, ou histórico que cita um item | uma chamada traz até 500 |
| Resultado | uma por item com resultado novo ou corrigido | não se conhece rota que traga todos. Esperar sete dias para juntar correções pouparia no máximo 7% |
| Arquivo | uma por documento novo | em 200 históricos, documentos foram incluídos e excluídos, nunca alterados: nenhum é baixado duas vezes |
| Lista de arquivos da contratação ou da ata | quando o histórico cita um arquivo | `documents` e as tabelas partem dela, que traz o endereço, o tipo e a situação de cada um |
| Contrato e ata | um histórico por registro que mudou, só de contratação do acervo; do contrato, também os arquivos ou os termos quando mudam | o histórico cita o que mudou, mas só a lista de arquivos do contrato diz o tipo de cada um |

Um evento de exclusão também manda ler a parte: só a resposta nova do mesmo endereço mostra que a linha saiu. De uma contratação, de um contrato ou de uma ata excluídos, nada mais se lê.

## O que poderia escapar

| Caso | Como se pega |
| --- | --- |
| Página que anda durante a leitura | A lista vem em ordem de atualização. Um registro que muda sai do dia fechado e puxa os seguintes para trás, para páginas ainda não lidas. No fim, os registros distintos não podem ser menos que o último total informado |
| Contratação excluída, aberta ou encerrada | Some das listas. A comparação semanal nota a falta de uma aberta em até 7 dias; a mensal, a das outras em até cerca de 36. O histórico dá a data e o motivo |
| Contrato ou ata excluídos | A comparação mensal nota a falta. O manual do PNCP diz que o histórico guarda a exclusão, o que ainda não foi visto. Se o histórico não a mostrar, a resposta do endereço do contrato data a falta, e o acervo escreve "fora da lista desde" e a data, nunca "excluído". A ata só tem lista por vigência, ainda não testada: até lá, é uma lacuna declarada |
| Correção antiga | Aparece na lista de atualização no dia em que é feita, qualquer que seja a idade. Se não mover a data, a comparação mensal confere a linha inteira |
| Mudança entre a última leitura do histórico e uma aparição em outra lista | O histórico é lido desde a última vez que ele mesmo foi lido, nunca desde a última aparição |
| Registro excluído que volta | A linha volta a uma lista, e a coleta guarda a página e lê o histórico, que decide. Nenhum caso foi visto ainda |
| Arquivo ou contratação que nasce e é excluído no mesmo dia | Não chega a ser lido. O histórico da contratação guarda o título do arquivo, a data e o motivo |
| Duas mudanças no mesmo dia | O acervo guarda o valor do fim do dia, e o histórico lista as duas |
| Valor anterior à primeira leitura | Não volta. Aparece como "mudou", sem valor antigo |
| Exclusão ou correção sem data depois de um ano da publicação | Não é procurada. É uma lacuna declarada |

## O que pesa

Medido: em 22 de dezembro de 2026 mudaram 11.448 contratações, 11.008 contratos e 3.011 atas. No último ano o PNCP publicou 2.079.565 contratos, 5.697 por dia, e cerca de 1.445.000 contratações.

Projetado para o acervo completo, em chamadas no dia médio: resultados de item, 22.400; arquivos, 17.900; contratos e atas, 13.400; históricos, 5.100; itens, 3.100; listas e comparações, 1.700. Total: 63.600, com base em 200 contratações, 20 contratos e 10 atas. Essa conta não tem as listas de arquivos das contratações e das atas, cerca de 4.800 por dia (projetado de 231 históricos de contratação e 10 de ata). A incerteza é grande: 22 de dezembro pediria 78.000, entre 60.000 e 101.000.

O endereço das atas acrescenta até uma chamada por ata mudada, 3.011 no dia medido (projetado), no fim da fila, junto das outras partes de contratos e atas. As listas de códigos são 15 chamadas por semana, antes do resto da fila. O órgão e a unidade usam o tempo que sobra, uma chamada para cada um que é novo, um total que ainda não foi medido.

O orçamento por idade do acervo e tipo de dia, da chamada à recuperação, está em [architecture.md](architecture.md#orçamento).

## Ritmo

Cada rota tem um intervalo, escrito em `pncp/endpoints.py`, para o projeto inteiro, com até quatro conexões. Uma recusa (429) pede espera de 60 segundos e corta o ritmo pela metade.

| Rota | O projeto usa | O que foi medido |
| --- | --- | --- |
| Históricos, itens e resultados | 2,8 por segundo | 8.091 chamadas em 47 minutos, 4.100 em 24 e 8.782 em 49, no mesmo dia, entre 2,8 e 3,0 por segundo, sem recusa. Em trechos de cinco minutos, caiu a 1,1 |
| Arquivos | dentro do mesmo ritmo | 1.999 arquivos, 3,05 GB, a 0,97 MB por segundo em cada conexão. Quatro conexões não passam de cerca de 2,5 arquivos por segundo |
| Listas de contratações | uma por 3,1 s | 225 seguidas em 16 minutos; a uma por 1,05 s, recusou depois de 7 e de 9 |
| Listas de contratos e de atas | uma por 1,05 s | 23 e 7 seguidas, o que um dia pede |

Uma rajada de 365 chamadas em 77 segundos chegou a 4,7 por segundo e não serve de base.

**Nenhum ritmo foi provado por horas.** Dos computadores do GitHub, as primeiras 37 execuções que coletaram, em 25 e 26 de dezembro de 2026, fizeram 68.718 chamadas sem nenhuma recusa; em três delas o PNCP não respondeu. Uma chamada a cada 1,1 s dá 65.500 em 20 horas: cobre qualquer dia até os três meses, deixa de cobrir um dia útil aos seis e ainda cobre o dia médio do acervo completo, sem folga. A primeira semana nacional mede o que se sustenta.

## Como a fonte se comporta

| Situação | O que o PNCP devolve |
| --- | --- |
| Contratação excluída | 410; o histórico continua público, com data e motivo; não aparece nas listas |
| Número que nunca existiu | 404 |
| Documento excluído | sai da lista; o endereço devolve 422; o histórico guarda título, data e motivo |
| Contrato ou ata que mudou | a data da contratação não muda; por isso são três listas |
| Órgão novo em uma ata | a data da ata muda, mas o histórico não diz por quê |
| Histórico longo | páginas de 500 eventos; a coleta lê todas |
| Empenhos de um contrato | páginas que dizem quantas faltam; as outras partes de um registro vêm em listas simples |
| Pedido "só se mudou" | não existe: o conteúdo volta inteiro |

## Falhas

| Acontece | A coleta |
| --- | --- |
| Queda, 429 ou 5xx | tenta de novo com espera crescente; esgotadas as tentativas, registra a falha e segue. A parte volta a ser pedida 1, 4, 9 e 16 horas depois da primeira falha, e assim por diante. De uma contratação aberta, ela segura o dia até a quarta falha, nove horas depois da primeira. Assim uma queda curta não solta o dia com abertas por ler, e um endereço que não responde vira lacuna sem deixar as outras contratações fora das tabelas |
| Execução morta antes de gravar o estado | as respostas ficam em um arquivo `.partial`, que não entra no registro. A seguinte devolve à fila o que ele mostra, relê o que faltou confirmar e só então o libera, do mais antigo para o mais novo; nada se perde, e nenhuma resposta entra no registro depois de uma mais nova |
| Execução agendada morta | a seguinte parte do último estado gravado inteiro; um dia já juntado não é juntado de novo |
| Duas execuções ao mesmo tempo | na mesma pasta, a segunda é recusada. Em máquinas diferentes, gastam chamadas repetidas, e uma resposta que entra no registro depois de uma mais nova faz as tabelas voltarem ao valor antigo. O projeto roda uma coleta por vez |
| Dia que não cabe no tempo | abertas em dia; o resto espera e aparece como atraso |
| Certificado inválido | para e avisa |
| Nenhuma chamada da execução é respondida | a execução aparece como falha no GitHub. Vale como resposta um 200, 204, 404, 410 ou 422; as repetições de uma parte que já virou lacuna não contam |
| Uma lista para na mesma página em que uma execução anterior parou | a execução aparece como falha no GitHub e nomeia a lista e a página. O que ela leu é gravado e publicado como nas outras, e a seguinte continua |

## Aceite

- Para um dia fechado, os totais do acervo são iguais aos das listas do PNCP, ou cada diferença está listada.
- Uma lista que muda durante a leitura não perde registro (teste com páginas gravadas).
- Uma contratação que some das listas ganha a data e o motivo da exclusão.
- Interrompida em qualquer ponto, a coleta retoma sem perder registro (teste com respostas gravadas).
- Uma leitura que falha ou vem pela metade não altera o que já estava guardado nem vira exclusão.
- Apagados as tabelas e o estado, o registro sozinho traz as mesmas respostas.

## Limites da implementação

- A comparação mensal de atas permanece sem cobertura. Uma ata alterada antes de a contratação dela entrar no acervo só tem o histórico lido quando muda de novo. Cancelamento, erro e falta em uma lista não provam exclusão.
- Se um dia fechado também ganhasse registros durante a leitura, o que nunca foi visto, uma lista poderia cobrir o total sem um deles. A comparação semanal ou mensal o acharia.
- A conta da lista de abertas supõe que o PNCP só mostra nela contratações cujo prazo de proposta já começou. Nenhuma resposta gravada prova isso: a única página guardada dessa lista traz as mais antigas. Se ela também mostrar as que ainda vão abrir, nenhuma se perde e nada fica parado, mas toda leitura dela dará uma volta a mais e declarará em `gaps.differences` uma falta do tamanho delas. A primeira lista de abertas lida do PNCP tira a dúvida.
- Uma volta que atravessa duas execuções não é uma leitura contínua. A diferença que ela declara pode ser só o movimento da lista entre as duas.
- `collect` usa uma conexão por vez, e quatro são o teto do projeto, não uma exigência. No acervo completo, sem os arquivos, que são de `documents`, um dia útil pede 15 horas de trabalho, e 17 quando há comparação semanal (medido em um dia simulado do começo ao fim, com as demoras gravadas do PNCP). As listas do dia e as licitações abertas ficam prontas nas três primeiras execuções. Vinte execuções de 50 minutos dão 16,7 horas: o dia da comparação passa um pouco disso, e o fim de semana absorve, porque a semana inteira pede 82 das 117 horas. Ela ainda cabe se um histórico demorar em média 2,8 s, em vez do 1,2 gravado (projetado do dia simulado).
- O que uma conexão só deixa de ter é a recuperação rápida: uma semana parada leva cerca de 16 dias para sumir da fila com vinte execuções por dia, ou 10 com 24, em vez dos cerca de três do ritmo de quatro conexões ([orçamento](architecture.md#orçamento)). As abertas vão na frente e ficam em dia em até dois dias (projetado). `documents` roda ao lado, com a própria conexão. O ritmo por horas e o uso em produção continuam sem medida.
