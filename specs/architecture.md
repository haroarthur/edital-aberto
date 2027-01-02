# Arquitetura

O Edital Aberto lê o PNCP, guarda o que a fonte pode não devolver depois e deixa cada pessoa consultar o acervo no próprio computador.

```
PNCP ─┬─▶ collect ───▶ REGISTRO ───▶ tables ───▶ mcp ─▶ assistente
      └─▶ documents ──────▲                no computador de quem lê
```

## Regras

- O registro só recebe arquivos novos. O que foi publicado nele nunca é reescrito nem apagado.
- As tabelas e o estado se refazem do registro, sem chamar o PNCP, com o mesmo resultado do trabalho diário.
- `collect`, `documents`, `tables` e `mcp` só se encontram nos arquivos: um programa lê o que o outro gravou e nunca o executa. Cada arquivo tem um só autor.
- Na execução agendada, só `daily` chama os outros programas e conhece o lugar onde os arquivos ficam.
- O projeto usa só recursos gratuitos e nenhum serviço que possa cobrar. A coleta roda fora do GitHub Actions (hoje em um computador local, com migração prevista para uma máquina virtual gratuita) e pode recomeçar em qualquer máquina a partir do registro.
- O servidor MCP só lê, e o projeto não paga modelo de IA. Assim o custo não cresce com o número de leitores.

## Onde fica um dado novo

Pergunte: **se ele for apagado hoje, dá para obtê-lo amanhã?**

| Resposta | O dado é | Exemplos | Acesso |
| --- | --- | --- | --- |
| Não | registro | o que o PNCP respondeu; o texto das páginas, porque o original pode ser retirado | público |
| Sim, a partir do registro | derivado | as tabelas e o que mudou | público |
| Sim, do registro ou do PNCP, e só a próxima execução usa | estado | o que falta ler; os originais à espera de um leitor melhor, que saem só se o PNCP ainda os serve | privado |

## Recursos

A primeira semana nacional fechou de 26/12/2026 a 1/1/2027. As medições abaixo descrevem essa operação, não um dia típico em escala plena. O primeiro arquivo inclui a carga inicial; a leitura de documentos foi pausada na migração para macOS.

| Recurso | Uso medido |
| --- | --- |
| Chamadas ao PNCP | 156.073 respostas guardadas: 102.571 na carga inicial e 2.405 a 17.003 por dia do registro depois dela. O registro não inclui toda tentativa nem toda página de comparação sem mudança. |
| Coleta agendada em macOS | Em 30/12: 14.499 chamadas e 406 MB baixados em seis rodadas. As rodadas somaram 4 h 23 min, 96 s de CPU e 576 MB de escrita; pico informado de 1,28 GB com a junção. A coleta começou no horário agendado. |
| Leitura de documentos | De 26 a 28/12: 21.707 arquivos e 35,8 GB de originais lidos. Foram 3,07 a 3,29 arquivos e 4,63 a 6,84 MB por edital com leitura. Em cada dia, 10,6% a 26,6% dos arquivos tinham leitura fraca. A entrada desses originais ocuparia os 90 GB da área privada em 9 a 68 dias nesse ritmo, sem remoções. |
| Publicação diária | Para 29/12, as tabelas levaram 83 s, 14 s de CPU e pico de 3,64 GB. A etapa baixou 98 MB e publicou 124 MB em 20 s. |
| Recuperação das tabelas | No primeiro dia, a cópia local do registro gerou as mesmas linhas, exceto os metadados da montagem. Foram 15,5 s, 38 s de CPU, pico de 5,58 GB e 187 MB gravados, sem rede. Sem o estado, a coleta refez a fila a partir do registro, sem chamar o PNCP. |
| Espaço público | Os arquivos do registro somaram 613 MB na semana, dos quais 450 MB na carga inicial. Depois dela, entraram 5 a 76 MB por dia, sem contar as tabelas. O Hugging Face não promete um limite público fixo. |

O corte da recuperação da lista de contratos é a primeira execução agendada da revisão `eafa517`, em 28/12. Pelo horário de cada resposta, ficaram 119.595 respostas antes do corte, 608 no GitHub depois dele e 35.870 após o início da coleta em macOS. O primeiro processamento com a correção ainda saiu com falha; o novo código divide a janela incompleta e preserva o que já leu. Os volumes não medem efeito causal: mudaram também a fila, o dia e o executor.

A comparação das listas de documentos encontrou **352 endereços** que deixaram de aparecer como ativos. Em 348 casos a lista seguinte respondeu 200 e em quatro respondeu 204. Isso mede o que as listas mostraram, não se cada endereço individual passou a falhar nem quantos arquivos nunca foram vistos.

`python scripts/record_counts.py REGISTRO` repete do registro as contagens por dia, inclusive chamadas por rota e a hora com mais respostas. Um pico por hora não mede ritmo sustentado. Tempo, processador, memória e disco vêm dos logs das execuções. Ainda faltam séries completas do ritmo sustentado por rota e da idade da fila em todos os dias; não se extrapola a capacidade anual desta semana.

- Refazer todas as tabelas precisa caber na memória e no disco da máquina de coleta. Isso ainda não foi medido com anos de respostas reais.
- Se faltar recurso, esperam primeiro os arquivos de contratos e atas. Depois encolhe a área de originais. O registro nunca encolhe.

## Prova em volume nacional

Ela vale para a mudança que altera como o volume do país é coletado, montado, lido ou consultado. Uma amostra menor serve para achar o erro antes, não para aprovar.

1. Rode a mudança do começo ao fim com respostas gravadas, sem chamar o PNCP, na memória e no disco da máquina gratuita.
2. Use dois dias: o primeiro dia nacional e um dia comum.
3. No pull request, diga primeiro o que não rodou. Depois informe tempo, pico de memória, disco e volume baixado e publicado.

## Escolhas atuais

| Escolha | Por quê | O que a faria mudar |
| --- | --- | --- |
| Banco DuckLake lido com DuckDB, sem servidor | é aberto, tem transações e versões, e se lê por HTTPS sem conta | consultas lentas demais em escala nacional |
| Hugging Face como host | é gratuito para dados públicos; mudar de host é copiar os arquivos e trocar o endereço | um limite de espaço. A reserva, o Cloudflare R2, custaria cerca de US$ 1 por mês após um ano e exigiria mudar a regra de custo zero |
| Coleta agendada fora do GitHub Actions, uma vez por dia | evita usar o GitHub Actions fora do escopo de desenvolvimento e testes; o mesmo comando roda em macOS ou Linux e guarda o estado no Hugging Face | disponibilidade de uma máquina virtual gratuita estável |
| Busca por palavras, com várias formulações escritas pelo assistente | em 1.336 editais, cinco formulações acharam 86% das correspondências conhecidas, e a frase do usuário, 45%; ninguém conferiu o gabarito | ganho provado de outra forma de busca em dados nacionais |

**Risco em aberto.** Enquanto a coleta agendada roda em um computador local, fechar a tampa na bateria pausa a execução até a máquina acordar. O acervo continua legível, e o mesmo comando recomeça em outra máquina (como uma VM gratuita) a partir do registro.
