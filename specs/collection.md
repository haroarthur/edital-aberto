# Coleta

A coleta lê o que o PNCP publicou ou mudou, guarda cada resposta como veio e declara o que não conseguiu ler.

## Regras

### O que entra

- Entra a contratação cujo prazo de proposta termina depois da publicação dela e depois do início do acervo. Ela continua a ser lida depois de encerrar.
- Contratos e atas entram só quando a contratação deles está no acervo.
- Cada resposta que a coleta usa é uma linha do registro, com a rota, o endereço, a hora em UTC, o código HTTP e o corpo como veio. Uma falha também é uma linha, porque é ela que prova a lacuna.
- Uma página sem novidade, ou que será lida de novo, entra sem o corpo.

### O que conta como completo

- Uma lista é verificada quando os registros distintos lidos cobrem o total que o PNCP informa. Se uma nova volta não chega mais perto do total, a coleta segue e declara a diferença.
- Uma lista que muda durante a leitura não perde registro. A de contratações abertas muda o dia todo, e ninguém é dado como ausente dela antes de uma segunda volta.
- Uma página com menos linhas do que anuncia não vale e é lida de novo. Uma leitura pela metade não altera o que estava guardado.
- Um dia fecha quando as listas dele foram lidas e as contratações abertas estão em dia. Quando uma parte de uma aberta falha, o dia espera por ela cerca de nove horas; depois, ela vira lacuna.
- Faltar em uma lista não prova exclusão. O que prova está em [quando algo sai](mcp.md#quando-algo-sai).
- Uma linha sem número de controle legível fica fora das tabelas e é declarada.

### Quando algo falha

- Uma parte é uma lista de uma contratação, ata ou contrato: itens, resultados, arquivos, histórico. A que falha não para as outras e volta à fila, com espera cada vez maior.
- Uma execução interrompida deixa inteiro o último estado gravado, e a seguinte continua dali.
- Uma resposta antiga nunca entra no registro depois de uma mais nova. Por isso roda uma só coleta por vez em todo o projeto.
- Sem o estado, a coleta o refaz do registro e das tabelas, sem chamar o PNCP. Se um dos dois não tem um dia que o outro tem, ela para e pede que o dia seja completado.
- Quem lê durante uma publicação encontra sempre um acervo inteiro.
- A execução termina com código de saída diferente de zero quando o PNCP não responde a duas execuções seguidas, quando uma lista para duas vezes na mesma página ou quando o certificado é inválido. Na comparação de contratos, uma página que parou deixa de causar falha assim que uma janela menor traz uma página válida. O que foi lido é gravado.

### Respeito ao PNCP

- A coleta não passa do ritmo que cada rota aguentou sem recusa. Abrir outra conexão não aumenta esse ritmo.
- Depois de um 429, a coleta espera 60 segundos e segue na metade do ritmo.
- A execução agendada não chama o PNCP das 4h às 5h de Brasília, a hora de manutenção do PNCP (pedido de acesso à informação 18002.015781/2026-20).
- Se o PNCP recusa a primeira execução com 401, 403 ou 429, nenhuma outra o chama até alguém apagar `refused.json` do estado.

## Escolhas atuais

A coleta usa uma conexão. A leitura de documentos roda ao lado, com outra e até uma chamada por segundo. A ordem da coleta é:

1. As listas do que mudou no dia que fechou: contratações, contratos e atas. São três porque a data da contratação não muda quando muda um contrato ou uma ata dela.
2. As contratações abertas, pelo prazo mais próximo. De cada registro que mudou, lê o histórico e só as partes que ele cita.
3. A comparação das listas com o acervo: as abertas toda semana; as contratações e os contratos do último ano todo mês.
4. As contratações encerradas e, por último, resultados, contratos e atas.

Na comparação mensal dos contratos, se a mesma página falha em duas execuções, a coleta tenta duas janelas de publicação menores. As datas são inclusivas: uma janela termina na véspera do início da outra. Se nenhuma responde com uma página válida, a coleta ainda tenta retomar a janela original na próxima execução. Quando uma janela menor responde, a coleta continua pelas janelas menores, cada uma com seu próprio ponto de retomada. Uma janela que continua falhando pode ser dividida de novo, até o limite de um dia.

Uma janela menor lida até o fim fica guardada e não é lida de novo enquanto outra janela da mesma divisão ainda está pendente. Quando todas foram lidas até o fim, a comparação termina, declara a diferença e as linhas ilegíveis, e o ponto de retomada original sai, mesmo que uma janela tenha ficado aquém do total. A comparação junta os contratos pelo número de controle PNCP; a soma dos totais informados pelas janelas pode incluir o mesmo contrato se o PNCP mudar sua data entre leituras. Uma comparação de contratos que termina aquém do total, ou que ainda tem página por ler, não procura contratos ausentes. Se uma janela que não foi dividida termina de ser lida mas fica aquém do total, a coleta declara a diferença e segue. Uma página que continua falhando fica visível no relatório, com as datas da janela; o fechamento e a publicação do dia não esperam pela comparação mensal.

Em cada tentativa de leitura dessa lista, `contract_page` registra as datas, a página pedida, o status HTTP ou o tipo de falha de transporte e os bytes recebidos. Se a resposta traz os campos de paginação ou uma lista de linhas, o relatório inclui a página informada, os totais e a quantidade de linhas, sem o conteúdo delas.

O comando `python -m edital_aberto.daily` roda isso de forma agendada (uma vez por dia, fora do GitHub Actions) e guarda os arquivos em quatro áreas do Hugging Face:

| Área | Guarda | Acesso |
| --- | --- | --- |
| `edital-aberto` | o registro: `responses` e `pages` | público |
| `edital-aberto-publico` | as tabelas | público |
| `edital-aberto-estado` | o estado | privado |
| `edital-aberto-originais` | os originais à espera de um leitor melhor | privado |

## O que o PNCP faz

### Ritmo testado

O ritmo em uso está em `src/edital_aberto/pncp/endpoints.py`.

| Rota | Ritmo testado | O que aconteceu |
| --- | --- | --- |
| Listas de contratações | uma chamada a cada 1,05 s | recusou depois de sete chamadas |
| Listas de contratações | uma a cada 3,1 s | sem recusa |
| Listas de contratos e de atas | uma a cada 1,05 s | sem recusa no que um dia pede |
| Históricos, itens, resultados e arquivos | 2,8 por segundo | sem recusa em 49 minutos seguidos |

### Exclusões e correções

| Caso | O que o PNCP mostra | Quando a coleta nota |
| --- | --- | --- |
| Contratação excluída | sai das listas, e o endereço responde 410; o histórico continua público, com data e motivo | em até 7 dias, se aberta; em até cerca de 36, nas outras |
| Contrato que some da lista | o endereço ainda responde, e o histórico não fala em exclusão | na comparação mensal |
| Documento excluído | sai da lista, e o endereço responde 422; o histórico guarda título, data e motivo | quando o histórico muda |
| Correção que não muda a data do registro | só a linha da lista muda | na comparação mensal |
| Ata excluída, ou exclusão e correção sem data depois de um ano da publicação | a ata só faltaria na lista por vigência, que a coleta não lê; no resto, nenhuma lista permite achar | não nota; é uma lacuna conhecida |

Um número que nunca existiu responde 404. Um órgão novo em uma ata muda a data dela, e o histórico não diz por quê.

## Aceite

- Para um dia fechado, os registros lidos de cada lista cobrem o total do PNCP, ou a diferença está declarada.
- Interrompida em qualquer ponto, a coleta retoma sem perder registro.
- Apagados as tabelas e o estado, o registro sozinho traz as mesmas respostas.
