# Coleta

A coleta traz para o acervo o que o PNCP publicou e mudou, dentro do ritmo que a fonte aguenta, e declara o que não conseguiu trazer.
Módulos: `pncp` (rotas, ritmo, identificadores) e `collect` (filas). As rotas moram em `pncp/endpoints.py`; este arquivo não as copia.

## Responsabilidade

- Descobrir o que abriu e o que mudou, sem reler o que não mudou.
- Buscar só as partes que mudaram, guardar cada resposta, e passar cada documento ao módulo `documents`.
- Manter as filas do que falta e publicar as lacunas.
- Nunca passar do ritmo da fonte nem contornar o limite dela.

## A fonte, em fatos

| Fato | Origem |
| --- | --- |
| Não há download em massa. Janelas de consulta têm no máximo 365 dias. Manutenção das 4h às 5h. | resposta do ministério, 10 de dezembro de 2026 |
| Limite por endereço: 5 chamadas em 15 s nas listas de publicação e na compra (bloqueio de 40 s); 5 em 5 s em propostas abertas, listas de atualização, contratos e atas (bloqueio de 20 s). | mesma resposta |
| `dataAtualizacaoGlobal` da compra cobre itens, resultados e documentos: nunca é mais antiga que o evento mais novo, em 627 de 627 compras. | medido em Sergipe |
| Ela não cobre ata nem contrato: 163 de 216 compras com contrato e 68 de 78 com ata receberam um depois da data da compra. | medido |
| O histórico da compra reconstrói a lista exata de documentos ativos (627 de 627) e nomeia todo item com resultado (4.218 de 4.218). | medido |
| A lista de itens aceita 500 por página. O código atual pede 10. | medido |
| 69% dos dias com mudança, nas compras que abriram, vieram depois do encerramento. | medido |
| O certificado da origem sem `www` não cobre `pncp.gov.br`; usa-se `www.pncp.gov.br`. | medido |

## Comportamento esperado

1. **Listar.** A cada quatro horas, a coleta lê as listas de atualização de contratações (por modalidade), de atas e de contratos, para os dias ainda não fechados. Confere o total da primeira e da última página.
2. **Planejar.** Para cada compra que mudou, uma chamada ao histórico diz quais itens, resultados e documentos mudaram. Cada parte vira um item de uma das duas filas.
3. **Buscar.** A primeira fila guarda o que toca contratações abertas (edital, itens, documentos) e é esvaziada antes. A segunda guarda atas, contratos, termos e compras encerradas e, por último, os resultados de item, sem data prometida.
4. **Gravar.** Cada resposta entra no registro pelo `store`. De cada documento ficam de imediato o nome, o tamanho e o endereço.
5. **Ler os arquivos.** O mesmo processo lê os arquivos enquanto as chamadas esperam: baixa cada arquivo ainda não lido, guarda o resumo criptográfico e o passa ao `documents`, que lê o texto de cada página e, nas páginas sem nenhuma camada de texto, faz a leitura rápida. Gravadas as páginas, o original é apagado: nada que dependa dele fica para depois. A leitura pode ficar para trás sem segurar os registros: o que falta ler fica publicado, e arquivo que sair da fonte antes de ser lido vira lacuna com o motivo. Em ensaio, um processo só manteve o ritmo lento inteiro lendo arquivos nas esperas, com menos de 1% de um processador; no ritmo rápido, com uma conexão, fez 109 de 125 chamadas, então ali são precisas duas ou mais (medido).
6. **Fechar o dia.** Um dia fecha quando suas listas foram lidas por inteiro. O que ficou nas filas continua lá, publicado como pendência.
7. **Conferir.** Uma vez por semana, a lista completa de contratações abertas confere se alguma escapou das listas de atualização.

**Entrada no acervo (D5).** Entra a contratação vista aberta para propostas. A primeira carga cobre as abertas no dia em que roda. Atas, contratos e termos entram quando pertencem a uma contratação do acervo.

**Um comando, qualquer máquina (D6).** A coleta é um comando que não sabe onde roda. Ele pega a trava, relê as listas quando a última leitura tem quatro horas, esvazia as filas na ordem, grava as filas e o manifesto, solta a trava e sai quando acaba o tempo que a máquina dá: 50 minutos em um serviço de CI. Com as filas vazias, termina em minutos. Não existe "rodada diária".

A máquina-alvo é qualquer computador com 2 processadores e 4 GB de memória; 8 GB dão folga (estimado). Uma máquina trabalha por vez, e nada coordena várias.

- **Trava.** Um arquivo no próprio acervo, gravado com a condição de que ninguém gravou depois da leitura (o Hugging Face recusa o commit se a revisão mudou). Duas máquinas nunca escrevem juntas, e uma trava velha expira.
- **Duas filas.** A das abertas vem primeiro: edital, itens e documentos de contratações abertas, 11.700 das 42.900 chamadas do dia (estimado). A outra traz atas, contratos e compras encerradas e, por último, resultados de item, sem data prometida: em 627 compras de Sergipe, nenhum chegou antes do encerramento (conferido). Cada item guarda a fila e a máquina que o pegou.
- **Sem agrupar.** Juntar chamadas por semana pouparia 0,8% e por mês 5% (estimado): não vale o atraso.
- **Onde começa.** No GitHub Actions, um fluxo agendado começa de hora em hora, fora do minuto zero, que é o mais carregado; o grupo de concorrência é só conveniência. Um agendamento atrasado ou descartado é absorvido pelo próximo. O CircleCI gratuito é um segundo lugar para começar. Nenhum dos dois é o desenho: os termos de ambos restringem este uso (D6).
- **Onde fica.** Nenhum computador gratuito fora dos serviços de CI está garantido: é o maior risco em aberto do plano. Mudar de máquina é simples, porque as filas e a trava estão nos arquivos abertos.

O que os dois documentam, lido em 22 de dezembro de 2026. GitHub: cada trabalho dura no máximo 6 horas; o agendamento pode atrasar ou ser descartado em hora de carga alta; um repositório público sem atividade por 60 dias tem os fluxos agendados desativados. CircleCI gratuito: 1 hora por trabalho; 400.000 créditos por mês para projetos públicos, 333 horas com 4 processadores ou 667 com 2; ao acabar a cota, para sem cobrar. Os termos de uso dos dois e o risco que trazem estão em D6.

**Ritmo (D7).** Um valor por rota, com no máximo quatro conexões, para o projeto inteiro. Com 429 ou erro 5xx, espera crescente e redução. Durante a manutenção da fonte, espera.

## Carga (estimada, de Sergipe para o país)

| | Chamadas | Horas a 2,8 por segundo | Horas a uma chamada por 1,1 s |
| --- | --- | --- | --- |
| Dia médio | 42.900 | 4,3 | 13,1 |
| do qual, com a contratação aberta | 11.700 | 1,2 | 3,6 |
| do qual, depois do encerramento | 31.300 | 3,1 | 9,6 |
| Dia útil comum | 60.000 | 6,0 | 18,3 |
| Dia mais cheio | 70.600 | 7,1 | 21,6 |
| Primeira carga, uma vez | 173.000 a 353.000 | 17 a 35 | 53 a 108 |

Do dia médio, cerca de 20.400 chamadas são de resultado de item, 11.100 são downloads, 4.700 históricos, 4.400 listas de itens e 2.100 de contratos e atas; o resto são as leituras de listas. Ler as listas de hora em hora, em vez de uma vez por dia, soma 2% às chamadas de detalhe. No mês, a coleta pede 129 horas de chamadas no ritmo medido e 398 no mais lento: o ritmo é a maior incógnita. A primeira carga só das abertas pede cerca de 150.000 chamadas, de 15 a 46 horas. A primeira carga traz cerca de 90.000 documentos, perto de 175 GB, lidos e apagados em sequência porque o executor tem 14 GB de disco.

**Um dia em uma máquina (estimado).** No ritmo lento, o dia médio pede 13,1 horas de chamadas, mais 2,6 de um crescimento de 20% e 0,5 de novas tentativas: sobram 7,8 das 24. O dia mais cheio pede 21,6 horas: cabe em máquina sempre ligada e, em CI, com execuções de 50 minutos por hora (20 horas por dia), transborda para o dia seguinte. No ritmo medido, 4,3 e 7 horas.

O processamento pede de 1,9 a 13,2 horas de processador por dia, das 48 que dois processadores dão: texto dos arquivos novos, de 0,2 a 0,5; leitura rápida de digitalizações, de 1,2 a 10,9; índice de palavras do dia e junção ao nacional, de 0,1 a 0,4; regras e conferência de citação, de 0,1 a 0,5; gravar e publicar, de 0,2 a 0,7.

| O que se perde | Ritmo lento | Ritmo medido |
| --- | --- | --- |
| Um dia: abertas em dia de novo; tudo em dia | 5 horas; 1,9 dia | 1 hora; 0,3 dia |
| Uma semana: abertas em dia de novo; tudo em dia | 37 horas; 13,3 dias | 10 horas; 1,9 dia |

Reprocessar o texto de todas as abertas pede cerca de 14 horas de processador, e um ano fechado, cerca de 274. Nenhum dos dois chama o PNCP.

## Falhas e recuperação

| O que acontece | O que a coleta faz |
| --- | --- |
| 429, 5xx, queda de conexão | Falha passageira: novas tentativas com espera crescente e limite. Esgotadas, o item volta à fila com o motivo. |
| Resposta inválida ou parcial | Guarda como veio, marca o estado, não cria versão nem ausência. |
| Erro de certificado | Para o trabalho sem novas chamadas e registra. Pede gente. |
| Trabalho morto no meio | O seguinte lê o manifesto e a fila, confere o que foi gravado e continua. Repetir uma etapa não duplica. |
| Agendamento perdido ou atrasado | O próximo trabalho lê os dias em aberto de uma vez. |
| Agendamento desativado pelo GitHub depois de 60 dias sem atividade no repositório | O fluxo reativa a si mesmo pela API do GitHub a cada execução. Se parar mesmo assim, toda resposta mostra a idade do último dia completo. |
| Dia que não cabe no tempo da máquina (20 horas por dia em CI) | Abertas primeiro; o resto fica na segunda fila, passa para o dia seguinte e aparece no manifesto com a idade. |
| Duas máquinas ao mesmo tempo | A segunda não consegue a trava e sai sem chamar o PNCP. |
| O serviço onde a coleta roda a restringe | O mesmo comando passa a rodar em outra máquina, a partir das filas publicadas. Enquanto não houver outra, toda resposta mostra a idade do último dia completo. |
| Documento que não baixa ou não se lê | Fica nomeado como não lido, com o motivo; não trava a contratação. |
| Fonte fora do ar por dias | A coleta espera. O acervo mostra a idade do último dia completo; ao voltar, as filas leem as janelas perdidas, abertas primeiro. |
| Campo novo ou formato mudado | Vai para `unmapped` e para a resposta guardada; um teste aponta o caminho novo. |

Cada erro de coleta corrigido ganha um teste automático com respostas reais do PNCP.

## Aceite

- Para um dia fechado, o número de contratações abertas naquele dia no acervo é igual ao total que o PNCP informa, ou a diferença está toda listada como lacuna.
- Um trabalho interrompido em qualquer ponto é retomado sem registro duplicado nem perdido (teste com respostas gravadas).
- Uma leitura que falha não apaga nem altera nada do que já estava guardado.
- Depois de um dia de coleta falho, uma consulta que toca aquele dia diz isso.
- A coleta de uma semana roda inteira em máquina gratuita, sem nenhum computador do mantenedor.
- O mesmo comando, com as mesmas páginas gravadas, deixa o mesmo acervo no GitHub Actions e em um contêiner limitado a 2 processadores e 4 GB.
- Duas execuções ao mesmo tempo: uma grava, a outra sai sem gravar.

## Em aberto

| Pergunta | Quem resolve |
| --- | --- |
| Qual ritmo o PNCP aceita? | `source-probe` mede, dentro dos limites que quem mantém autoriza; `first-load` mede de novo em escala. Nada se pergunta ao PNCP por escrito. Nada espera: o plano funciona no ritmo lento |
| Onde a coleta nacional fica: um computador gratuito fora dos serviços de CI | `daily-run` lê os termos de cada candidato. O Open Source Lab da Oregon State University dá máquinas virtuais gratuitas a projetos abertos, por candidatura, e pede comunidade ativa, que o projeto ainda não tem; nenhuma universidade brasileira foi consultada. Toda candidatura só sai com o sim de quem mantém. Segura só a casa duradoura da coleta |
| A máquina gratuita sustenta o ritmo do PNCP todo dia, sem bloqueio? | `first-load` |
| A coleta nacional pode rodar no GitHub Actions, e uma organização só do projeto protege a conta de quem mantém? | pergunta por escrito ao GitHub, enviada por quem mantém; onde a coleta começa é escolhido ao aprovar `daily-run`, com a resposta ou sem ela |
| Tempo e pico de memória de cada etapa, no fluxo e no contêiner de 2 processadores e 4 GB, com páginas gravadas | `daily-run` |
| Totais nacionais reais de um dia (hoje tudo vem de Sergipe) | `source-probe`, 23 chamadas de lista |
| Como aparece uma compra excluída; requisições condicionais; rotas de plano, intenção e empenho sem login | `source-probe` |
| Velocidade real de download em escala nacional | `first-load` |
| Com que atraso real o GitHub inicia o fluxo de hora em hora, e quantas retificações ficam como estados separados (88% de hora em hora, 84% uma vez por dia, medido em Sergipe) | `first-load` |
| Quantos documentos o PNCP exclui por semana; a parcela de editais sem nenhum texto; a parcela real de arquivos repetidos (cerca de 5%, estimado) | `first-load` |
| O fluxo agendado continua ativo sem nenhum ato do mantenedor, passados os 60 dias | `daily-run`; se a reativação pela API não bastar, o dia fechado passa a ser registrado no repositório |
