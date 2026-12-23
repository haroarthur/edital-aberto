# Medida de busca

Este conjunto mede se a busca encontra contratações que atendem a uma necessidade, como uma exigência de habilitação escrita nos anexos. Veja o [comportamento esperado](../../../specs/retrieval.md) e os [termos, a origem e as limitações dos textos](../README.md).

| Arquivo | Conteúdo |
| --- | --- |
| [needs.json](needs.json) | As 52 necessidades (`id`), com a frase da pessoa (`need`), o assunto (`need_subject`) e o critério que define a correspondência (`criterion`). |
| [agentq.json](agentq.json) | Cinco consultas alternativas (`queries`) e uma formulação como cláusula de edital (`clause`), por necessidade. |
| [agentq2.json](agentq2.json) | Oito outras consultas por necessidade. Com as cinco primeiras, formam o conjunto de 13 formulações. |
| [judged.json](judged.json) | Julgamento por `id_da_necessidade\|posição_da_contratação`: `2` é correspondência clara, `1` é parcial e `0` não corresponde. Sem chave significa não julgado. |
| [source-ids.json](source-ids.json) | Lista ordenada dos 1.336 `source_id` da base, que resolve as posições das contratações sem consultar a fonte. |

Use a posição a partir de zero em `source-ids.json` para ligar cada julgamento à contratação. A ordem vem da primeira ocorrência de cada `source_id` em `test.jsonl`, `validation.jsonl` e `train.jsonl`, nessa sequência, na [revisão usada da base Licitei](https://huggingface.co/datasets/Licitei/Brazilian-Public-Procurement-Notices/tree/3a35b77c9f776b035da82b4bae82ce3a1db72109). Os três arquivos com o corpus completo não estão no repositório. Para repetir a busca histórica, use essa revisão e os mesmos identificadores. As posições não são números de controle do PNCP.

## Regra de pontuação

1. Para cada necessidade, reúna as contratações julgadas com `2`. O conjunto tem 845 correspondências claras. Calcule as médias só sobre as necessidades com pelo menos uma correspondência clara. Nesta amostra, são as 52.
2. A entrada de cada método é uma lista ordenada de contratações distintas por necessidade. Se a busca retorna trechos, conte só a melhor posição de cada contratação. Use a mesma ordem nos cortes 10, 20, 50 e 100.
3. Para um corte `k`, conte as correspondências claras nas primeiras `k` posições e divida pelo menor valor entre `k` e o total de correspondências claras conhecidas para aquela necessidade. Faça a média das frações por necessidade, sem juntar os numeradores. Repita a medida para o subconjunto com até 15 correspondências claras (28 necessidades).
4. Informe também a média de acertos claros entre os dez primeiros resultados (quantidade de acertos, não porcentagem). Informe separadamente a proporção de posições não julgadas nesses dez: divida o total de resultados sem julgamento por dez vezes o número de necessidades avaliadas. Uma posição sem resultado não é um resultado não julgado.

Julgamentos `0` e `1` não contam como acerto. Resultado não julgado também não conta no numerador, mas não equivale a um `0`: continua sem julgamento. A medida usa as correspondências conhecidas, não todas as que existem.

Para comparar dois métodos, calcule a diferença por necessidade e faça a média. O ensaio compara os cortes 20 e 50 e usa 4.000 reamostragens pareadas de necessidades, com reposição e semente 0. Os percentis 2,5 e 97,5 dão o intervalo da diferença. A comparação histórica usou texto digitado de 1.336 editais, limitado a 50.000 caracteres por edital. Ela não prova a mesma qualidade com anexos completos e digitalizações no acervo nacional.
