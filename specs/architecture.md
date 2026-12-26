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

A coluna da direita é um dia médio com o acervo completo, daqui a cerca de dois anos e meio. É projeção, salvo onde diz medido, e a primeira semana nacional vai substituí-la. Atualize-a quando uma medição ou um dado novo mudar a conta de forma visível.

| Recurso gratuito | Oferece | O acervo pede |
| --- | --- | --- |
| Processador da máquina de coleta | até 23 horas por dia (fora da manutenção das 4h às 5h) | 5 a 11 (ou cerca de 15 em dia útil) |
| Memória e disco da máquina | 16 GB e 14 GB (referência de máquina gratuita) | até 7,1 GB e 6,2 GB nas tabelas (medido em um ano simulado) |
| Chamadas ao PNCP | nenhum limite publicado | 63.600, ou 91.700 em um dia útil |
| Espaço público do Hugging Face | nenhum número prometido | 57 a 66 GB por ano, sem as tabelas ainda não medidas |

`python scripts/record_counts.py REGISTRO` repete do registro as contagens por dia. Tempo, processador, memória e disco estão nos logs das execuções.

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
