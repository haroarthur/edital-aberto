# Fatos

O módulo `facts` preenche a tabela `fact`: o que cada contratação exige ou oferece, tirado dos documentos, com a citação que sustenta cada valor.
Um fato é uma dedução. O acervo continua inteiro e utilizável sem ele, e ele nunca se mistura ao que a fonte declarou.

## Responsabilidade

- Deixar uma pessoa listar as contratações do país por condição que só existe nos documentos, como "exige visita" ou "pede garantia de proposta" (C1, C4).
- Dar a cada valor a citação exata, o documento, a página, o método e a versão do método (C5).
- Dizer, em cada linha, se é campo da fonte, regra ou candidato de modelo.
- Conferir, para uma lista de contratações, as condições que nenhum deles cobre, entregando os trechos que o agente de quem lê julga.

## O que foi medido

Dois testes com 9 condições: 60 editais de 25 estados, com 64 casos verdadeiros, onde as perguntas foram ajustadas; e 40 editais novos, com 36 casos, sem ajuste. São 100 casos em 100 editais, um arquivo por edital, cortado em 50 mil caracteres. A referência é um modelo maior, com divergências resolvidas à mão; nenhuma pessoa a conferiu. Cada célula traz os casos achados e, depois, quantas das contratações listadas estão certas.

| Quem julga, e o que lê | 60 editais, 64 casos | 40 editais novos, 36 casos |
| --- | --- | --- |
| Modelo pequeno pago, edital inteiro | 64 de 64; 64 de 78 (82%) | 36 de 36; 36 de 39 (92%) |
| Modelo pequeno pago, trechos escolhidos | 62 de 64; 62 de 73 (85%) | - |
| Modelo aberto pequeno (Qwen3.5 de 4 bilhões, 4 bits), edital inteiro | 61 de 64; 61 de 96 (64%) | - |
| Modelo aberto pequeno, os mesmos trechos, uma passada | 63 de 64; 63 de 113 (56%) | 27 de 36; 27 de 38 (71%) |
| Modelo aberto pequeno, uma pergunta estreita por condição | 57 de 64; 57 de 71 (80%) | 31 de 36; 31 de 38 (82%) |
| Regras escritas, ajustadas em Sergipe | 49 de 64; 49 de 89 (55%) | 25 de 36; 25 de 37 (68%) |
| As seis regras precisas, sozinhas | 37 achados; 37 de 40 | - |
| Modelo pequeno pago no papel do agente de quem lê, só com os trechos publicados | - | 34 de 36; 34 de 40 (85%) |
| Pergunta estreita do modelo aberto, depois confirmada por esse agente | - | 31 de 36; 31 de 33 (94%) |

- **Os dois enganos.** Dos 50 falsos do modelo aberto em uma passada, 23 vêm de "ao menos 1 atestado" lido como quantidade (12) e da frase padrão do portal sobre itens exclusivos para pequenas empresas (11), presente em 273 de 1.336 editais de 22 estados. Perguntas estreitas que nomeiam cada engano baixam os 23 para 5, e para nenhum nos editais novos, onde também perderam 3 dos 8 casos de pequenas empresas.
- **Os trechos sozinhos.** Dos 62 casos com citação literal, 58 estão dentro dos trechos escolhidos e 57 dentro dos trechos curtos. Nos editais novos, os trechos curtos não perderam nenhum dos 28 casos das oito condições fora pequenas empresas.
- **O título da cláusula.** Nos editais novos, quatro dos sete falsos vieram de trechos cortados abaixo do título. Os trechos passam a ser cortados por cláusula; que isso os conserte não foi medido.
- **A conferência em uso.** Dois agentes, um pequeno e um médio, compararam quatro contratações em quatro pontos com a conferência: os dois preencheram as 16 células. O pequeno perdeu dois valores, porque o recorte do trecho os cortou; por isso o recorte termina onde a cláusula termina ([mcp.md](mcp.md)).
- **O campo do PNCP.** `tipoBeneficio` está preenchido em 7.343 de 7.343 itens de Sergipe. Se ele concorda com o texto do edital não foi medido.
- **Copiar a frase.** Deixar o modelo responder com o número da frase, em vez de copiar a citação, é mais rápido e erra mais: 60 de 107 e 34 de 60 listadas certas. Fica de fora.
- **Velocidade.** No computador do teste, o modelo aberto leu 93 tokens por segundo em 4 fios de processador. Com uma pergunta estreita por condição, de 35 a 71 segundos por contratação e de 264 a 901 horas de executor por mês (estimado); em executor gratuito a velocidade nunca foi medida.

## Comportamento esperado

A tabela recebe linhas de métodos diferentes, e cada linha diz qual é o seu.

1. **Campo do PNCP.** O que a fonte já declara em campo próprio entra como veio. As listas de pequenas empresas saem do `tipoBeneficio` de cada item.
2. **Regra.** As seis regras precisas: garantia de proposta, garantia de contrato, visita, capital mínimo, quantidade em atestado e prazo de pagamento. Consórcio e amostra ficam de fora, porque as regras listaram mais falsos que verdadeiros.
3. **Conferência por trecho.** Para uma lista de contratações e de condições, o módulo devolve, de cada contratação, os trechos mais próximos de cada condição, tirados da tabela de trechos ([retrieval.md](retrieval.md)). Cada trecho leva o título da cláusula, o documento, a página, a posição no texto e a marca de redação padrão, quando muitos órgãos repetem as mesmas palavras. As nove condições medidas têm formas de escrever fixas, guardadas como dado com versão; para qualquer outra condição, quem chama dá as formas. Os trechos são ordenados na hora do pedido e não ficam em tabela própria. O trecho não é fato e não entra na tabela `fact`: é a evidência que o agente de quem lê julga. Achar contratações por exigência não é papel desta conferência; é da busca.
4. **Candidato de modelo.** Um modelo aberto pequeno leria esses trechos, com uma pergunta estreita por condição, e proporia valores. É uma etapa pesada, desligada até ser medida e escolhida por quem mantém ([roadmap.md](roadmap.md)). Candidato nunca é fato confirmado: a resposta diz que é candidato e traz a citação.

Toda lista e toda conferência dizem a parcela lida de cada contratação: "não achado" nunca passa por "não lido".
Campos e regras são leves e rodam sempre, depois da coleta, contratações abertas primeiro.
Toda linha passa pela conferência de citação: valor sem citação encontrada na página não entra.
Um método melhor acrescenta linhas com a sua versão; as antigas ficam.

## Falhas e recuperação

| O que acontece | O que o módulo faz |
| --- | --- |
| A etapa de candidatos está desligada ou atrasada | Ficam os campos do PNCP, as regras e a conferência por trecho. A resposta diz que candidatos não foram preenchidos, ou até que dia foram. |
| Citação que não está na página | A linha não entra, e a recusa fica registrada. |
| Documento ainda sem texto | A contratação fica marcada como não lida para fatos, e entra quando o texto chegar. |
| Regra ou modelo trocado | Linhas novas com a versão nova. Nada é apagado. |

## Aceite

- Nos 60 [editais de referência](../tests/acceptance/notices/picks.json) usados para ajustar as regras, cada método reproduz os números desta especificação.
- Em editais novos, que nenhuma regra viu, as seis regras são medidas de novo e o resultado fica escrito aqui.
- Toda linha tem citação conferida, documento, página, método e versão.
- Uma lista nacional por condição diz, em cada linha, se veio de campo, de regra ou de candidato, e o que não foi lido.
- Todo trecho da conferência traz o título da cláusula, o documento e a página, e a frase padrão do portal sobre pequenas empresas aparece marcada.
- Uma condição pedida em contratação não lida volta como "desconhecido", nunca como "nenhum trecho".

## Em aberto

| Pergunta | Quem resolve |
| --- | --- |
| O corte por cláusula conserta os falsos que vieram de trechos cortados abaixo do título | `facts`, nos 100 editais de referência |
| O `tipoBeneficio` concorda com o texto do edital | `candidate-stage`, no acervo nacional, onde campo e texto existem para a mesma contratação |
| O modelo aberto com uma pergunta estreita por condição, em cerca de 200 contratações novas com todos os arquivos; a confirmação pelo agente de quem lê; uma segunda conferência pelo próprio modelo; a velocidade em executor gratuito | `candidate-stage`; decide se candidatos são publicados |
| As seis regras em editais novos | `candidate-stage`; decide que regras são publicadas como fato |
| Dossiê por contratação é a referência sem limite de custo: 7 pontos para agentes pequenos em 12 contratações de Sergipe, nada para os maiores | fora do roteiro: o agente de quem lê monta o dossiê |
