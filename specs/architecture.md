# Arquitetura

O Edital Aberto lê o PNCP, guarda o que a fonte não devolve depois e deixa cada pessoa consultar o acervo no próprio computador.

```
PNCP ─┬─▶ collect ───▶ REGISTRO ───▶ tables ───▶ mcp ─▶ assistente
      └─▶ documents ──▶    │                  no computador de quem lê
                           └─▶ busca nos documentos (ainda não existe)
```

## Três tipos de dado

| | Registro | Derivados | Estado |
| --- | --- | --- | --- |
| O que é | O que o PNCP respondeu e o texto lido dos documentos | Tabelas, mudanças e índice | O que falta ler e os originais à espera de leitor melhor |
| Regra | Só recebe arquivos novos; o formato é estável | Refaz-se do registro com um comando | Sobrescrito a cada execução |
| Se for perdido | Não volta | Refaz-se sem chamar o PNCP | Refaz-se do registro e das tabelas; os originais, com novas leituras, se o PNCP ainda os servir |
| Acesso | Público | Público | Privado |

Para saber onde um dado novo fica, pergunte: **se for apagado hoje, dá para obtê-lo amanhã?** Se dá, não é registro. O texto das páginas é registro, porque o PNCP pode retirar o original.

## Partes

- `collect` ([coleta](collection.md)), `documents` ([documentos](documents.md)), `tables` e `mcp` ([tabelas e consulta](mcp.md)) só se encontram nos arquivos. Nenhuma chama outra, e cada arquivo tem um só autor.
- `daily` as chama na ordem e leva os arquivos de uma máquina à seguinte. Só ele conhece onde são guardados.
- Uma parte nova lê o registro e acrescenta os próprios derivados. A pasta, as tabelas e a especificação dela nascem no pull request que a constrói.
- O trabalho diário segue o que mudou. Refazer tudo serve para recuperar, corrigir ou acrescentar uma coluna, e tem de dar as mesmas tabelas.
- O repositório guarda código, especificações e testes com respostas reais do PNCP. Estudos e conjuntos de avaliação ficam fora.

## Orçamento

Só recursos gratuitos. Carga de um dia médio com o acervo completo, em cerca de dois anos e meio. É projetada, salvo onde diz medido; a primeira semana nacional substitui estes números.

| Recurso | Oferece | O acervo completo pede |
| --- | --- | --- |
| Processador do GitHub | 80 horas por dia | 5 a 11 |
| Memória e disco da máquina | 16 e 14 GB | até 7,1 e 6,2 GB nas tabelas (medido em um ano simulado) |
| Chamadas ao PNCP | nenhum limite publicado | 63.600, ou 91.700 em um dia útil |
| Espaço público do Hugging Face | nenhum número prometido | 57 a 66 GB por ano, sem as tabelas ainda não medidas |

- Só as listas e as licitações abertas têm hora: cerca de 4 horas de chamadas em um dia útil. O resto espera na fila.
- Uma conexão recupera um dia parado em cerca de dois dias, e uma semana, em cerca de 16.
- O passo diário lê quase o banco inteiro e só reescreve um arquivo quando 10% das linhas dele foram excluídas. Sem esse limite, um dia chegou a 34 GB de disco temporário.
- Refazer o banco tem de caber nas 6 horas de uma execução do GitHub. Ainda não foi medido com anos de respostas reais.
- Se faltar recurso, esperam primeiro os arquivos de contratos e atas; depois encolhe a área de originais. O registro nunca encolhe.

## Prova em volume nacional

A mudança que coleta, monta, lê ou consulta o volume do país roda antes, do começo ao fim e sem chamar o PNCP, com o primeiro dia nacional e um dia comum, montados com respostas gravadas, na memória e no disco da máquina gratuita. O pull request traz tempo, pico de memória, disco e volume baixado e publicado, e diz primeiro o que não rodou. Uma amostra menor serve para falhar antes, não para aprovar.

## Decisões

| Decisão | Por quê | O que a faria mudar |
| --- | --- | --- |
| Registro com a resposta como veio | Um campo ou uma rota nova não muda o formato | - |
| Banco DuckLake lido com DuckDB, sem servidor | Formato aberto, com transações e versões, lido por HTTPS sem conta | Consultas lentas demais em escala nacional |
| Hugging Face como host | Gratuito para dados públicos; mudar de host é copiar os arquivos e trocar o endereço | Um limite de espaço. A reserva é o Cloudflare R2, cerca de US$ 1 por mês após um ano |
| Coleta pelo GitHub Actions, de hora em hora | Gratuito e com cada execução à vista; o mesmo comando roda em qualquer Linux | Uma restrição do GitHub |
| MCP só leitura, sem modelo de IA do projeto | O custo não cresce com os leitores | - |
| Busca por palavras, com formulações escritas pelo assistente | Em 1.336 editais, achou 86% das correspondências conhecidas com 5 formulações; a frase do usuário achou 45%. Ninguém conferiu o gabarito | A comparação das formas de levar os PDFs a tabelas, ou ganho de vetores provado em dados nacionais |
| Nenhum serviço que possa cobrar | Custo zero é obrigatório | - |

**Risco em aberto.** Os termos do GitHub restringem o Actions a desenvolver e testar o projeto do repositório. Se a coleta for barrada, o acervo continua legível e o comando recomeça em outra máquina a partir do registro.
