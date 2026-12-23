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
- Uma falha também é uma linha. É ela que declara a lacuna.
- Uma resposta repetida não atrapalha: as tabelas usam a mais recente de cada endereço e só veem mudança quando o conteúdo muda.
- Uma página lida só para comparar entra sem o corpo quando nenhuma linha difere do acervo. Guardá-las inteiras quase dobraria o registro.
- Uma rota nova do PNCP é um valor novo em `route`.

## O que a coleta faz

1. Depois da meia-noite, lê as três listas de atualização do dia que fechou: contratações, contratos e atas. Lê da última página para a primeira. Não lê a lista de inexigibilidades, que não abrem para propostas.
2. Lê o histórico de cada contratação do acervo que mudou e busca só as partes que ele cita.
3. Trabalha em ordem: contratações abertas, pelo prazo mais próximo; depois as encerradas; por último, resultados de item, contratos e atas. Só as listas e as abertas têm hora: cerca de 13.200 chamadas em um dia útil, em qualquer idade do acervo.
4. Compara as listas com o acervo: as contratações abertas toda semana; as contratações, contratos e atas do último ano todo mês, um pedaço por dia. De quem sumiu, lê o histórico. Quem falta ou tem outra data volta à lista do que ler. A primeira volta recua até a publicação da contratação mais antiga do acervo, porque uma contratação já aberta pode ter contratos e atas anteriores à primeira carga.
5. Grava as respostas, depois o estado, e sai quando acaba o tempo que recebeu. A execução seguinte continua. Uma vez por dia, as respostas do dia entram no registro como um arquivo.
6. Anota o que gastou: chamadas e ritmo por rota, recusas, GB, segundos, processador, memória e disco.

Entra a contratação cujo prazo de proposta termina depois da publicação e depois do início do acervo, mesmo que já tenha encerrado quando a lista é lida. Ela é seguida depois de encerrar. A primeira carga é a mesma coleta com o registro vazio, a partir da lista de abertas.

O estado é um arquivo só: o que falta ler, o último dia fechado de cada lista e onde parou a comparação. Sem ele, a coleta relê as listas desde o último dia que o registro mostra fechado.

## Chamadas necessárias

| Chamada | Quando | Por que não dá para poupar |
| --- | --- | --- |
| A contratação em si | nunca | a lista traz o registro inteiro; o sigilo do orçamento vem nos itens |
| Histórico | uma por contratação que mudou | só ele diz quais partes mudaram. Pulá-lo quando a data da própria contratação é a mais recente perderia mudanças em 12 de 32 casos |
| Itens | contratação nova, ou histórico que cita um item | uma chamada traz até 500 |
| Resultado | uma por item com resultado novo ou corrigido | não se conhece rota que traga todos. Esperar sete dias para juntar correções pouparia no máximo 7% |
| Arquivo | uma por documento novo | em 200 históricos, documentos foram incluídos e excluídos, nunca alterados: nenhum é baixado duas vezes |
| Contrato e ata | um histórico por registro que mudou, só de contratação do acervo; do contrato, também os arquivos ou os termos quando mudam | o histórico cita o que mudou, mas só a lista de arquivos do contrato diz o tipo de cada um |

Resultado ou arquivo cujo último evento é a exclusão não é lido.

## O que poderia escapar

| Caso | Como se pega |
| --- | --- |
| Página que anda durante a leitura | A lista vem em ordem de atualização. Um registro que muda sai do dia fechado e puxa os seguintes para trás, para páginas ainda não lidas. No fim, os registros distintos não podem ser menos que o último total informado |
| Contratação excluída, aberta ou encerrada | Some das listas. A comparação semanal ou a mensal nota a falta, e o histórico dá a data e o motivo |
| Contrato ou ata excluídos | A comparação mensal nota a falta. O manual do PNCP diz que o histórico guarda a exclusão, o que ainda não foi visto. Se o histórico não a mostrar, o acervo escreve "fora da lista desde" e a data, nunca "excluído". A ata só tem lista por vigência, ainda não testada: até lá, é uma lacuna declarada |
| Correção antiga | Aparece na lista de atualização no dia em que é feita, qualquer que seja a idade. Se não mover a data, a comparação mensal confere a linha inteira |
| Arquivo ou contratação que nasce e é excluído no mesmo dia | Não chega a ser lido. O histórico da contratação guarda o título do arquivo, a data e o motivo |
| Duas mudanças no mesmo dia | O acervo guarda o valor do fim do dia, e o histórico lista as duas |
| Valor anterior à primeira leitura | Não volta. Aparece como "mudou", sem valor antigo |
| Exclusão ou correção sem data depois de um ano da publicação | Não é procurada. É uma lacuna declarada |

## O que pesa

Medido: em 22 de dezembro de 2026 mudaram 11.448 contratações, 11.008 contratos e 3.011 atas. No último ano o PNCP publicou 2.079.565 contratos, 5.697 por dia, e cerca de 1.445.000 contratações.

Projetado para o acervo completo, em chamadas no dia médio: resultados de item, 22.400; arquivos, 17.900; contratos e atas, 13.400; históricos, 5.100; itens, 3.100; listas e comparações, 1.700. Total: 63.600, com base em 200 contratações, 20 contratos e 10 atas. A incerteza é grande: 22 de dezembro pediria 78.000, entre 60.000 e 101.000.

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

**Nenhum ritmo foi provado por horas, e nenhuma chamada foi medida dos computadores do GitHub.** Uma chamada a cada 1,1 s dá 65.500 em 20 horas: cobre qualquer dia até os três meses, deixa de cobrir um dia útil aos seis e ainda cobre o dia médio do acervo completo, sem folga. A primeira semana nacional mede o que se sustenta.

## Como a fonte se comporta

| Situação | O que o PNCP devolve |
| --- | --- |
| Contratação excluída | 410; o histórico continua público, com data e motivo; não aparece nas listas |
| Número que nunca existiu | 404 |
| Documento excluído | sai da lista; o endereço devolve 422; o histórico guarda título, data e motivo |
| Contrato ou ata que mudou | a data da contratação não muda; por isso são três listas |
| Órgão novo em uma ata | a data da ata muda, mas o histórico não diz por quê |
| Histórico longo | páginas de 500 eventos; a coleta lê todas |
| Pedido "só se mudou" | não existe: o conteúdo volta inteiro |

## Falhas

| Acontece | A coleta |
| --- | --- |
| Queda, 429 ou 5xx | tenta de novo com espera crescente; esgotadas as tentativas, registra a falha e segue |
| Execução morta antes de gravar o estado | a seguinte relê o que faltou confirmar; nada se perde |
| Duas execuções ao mesmo tempo | gastam chamadas repetidas; o registro continua correto |
| Dia que não cabe no tempo | abertas em dia; o resto espera e aparece como atraso |
| Certificado inválido | para e avisa |

## Aceite

- Para um dia fechado, os totais do acervo são iguais aos das listas do PNCP, ou cada diferença está listada.
- Uma lista que muda durante a leitura não perde registro (teste com páginas gravadas).
- Uma contratação que some das listas ganha a data e o motivo da exclusão.
- Interrompida em qualquer ponto, a coleta retoma sem perder registro (teste com respostas gravadas).
- Uma leitura que falha ou vem pela metade não altera o que já estava guardado nem vira exclusão.
- Apagados as tabelas e o estado, o registro sozinho traz as mesmas respostas.

## Limites da implementação

- Enquanto as tabelas derivadas não ficam disponíveis, a coleta mantém no estado um resumo das linhas comparadas. Sem o estado, recompõe o resumo lendo Parquet. Não grava uma tabela própria.
- A comparação mensal de atas permanece sem cobertura. Cancelamento, erro e falta em uma lista não provam exclusão.
- `collect` usa uma conexão por vez. Os números de ritmo sustentado e de uso em produção continuam sem medida.
