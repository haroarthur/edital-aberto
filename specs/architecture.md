# Arquitetura

Um registro aberto e cinco camadas sobre ele: guardar, ler, entender, buscar e perguntar.
Este arquivo responde a duas perguntas, uma de cada vez: qual é a melhor arquitetura para o problema, sem limite de custo, e qual se constrói a custo zero. Custo recorrente zero é obrigatório: a primeira é a referência contra a qual se mede a perda, a segunda é a que se constrói. Depois diz o que separa as duas e como cada perda pode ser fechada sem custo.
As razões de cada escolha estão em [decisions.md](decisions.md), citadas aqui como D1 a D17.

## A melhor arquitetura, sem limite de custo (referência)

```
PNCP ──▶ GUARDAR ──▶ LER ──▶ ENTENDER ──▶ BUSCAR ──▶ PERGUNTAR ──▶ agente de IA de quem disputa
            │          │         │            │            │
            ▼          ▼         ▼            ▼            ▼
        ┌──────────────────────────────────────────────────────┐
        │  um registro: arquivos abertos, versionados, que só   │
        │  crescem, e que qualquer um copia                     │
        └──────────────────────────────────────────────────────┘
```

| Camada | O que faz | Decisão |
| --- | --- | --- |
| **Guardar** | Um coletor sempre ligado, em computador pago e com reserva, lê as listas de atualização do PNCP de hora em hora ou mais, em ritmo combinado com a fonte. Cada resposta é guardada uma vez; cada entidade tem tabela versionada; cada versão de cada arquivo fica, e o original também. | D5 a D9 |
| **Ler** | O texto do próprio arquivo onde ele existe. Um modelo de visão aberto, em placa gráfica, para digitalizações, páginas de texto quebrado e desenhos. | D10 |
| **Entender** | Um modelo pequeno preenche, por contratação, fatos citados e um dossiê: o que é cada arquivo, o que substituiu o quê, onde os arquivos discordam. Cada entrada tem citação conferida por programa e nome de dedução. | D11 |
| **Buscar** | Um serviço sempre ligado: filtros, palavras e um modelo de significado forte sobre trechos de cada arquivo de cada ano, e uma segunda ordenação por modelo. SQL sobre registros e fatos. | D12 |
| **Perguntar** | As seis ferramentas somente leitura em um servidor MCP hospedado, sem limite. O agente de quem lê raciocina e escreve. | D13, D14 |

Três coisas valem mesmo sem limite de custo, por evidência e não por preço:
- **O registro são os arquivos abertos.** Servidores e modelos leem dele. É o que deixa o acervo ser copiado e sobreviver ao projeto (D1).
- **Nenhum modelo do projeto responde a quem lê** (D13), e **grafo não entra** (D11).
- **Dinheiro não compra velocidade além do ritmo do PNCP** (D7).

## A arquitetura a custo zero, a que se constrói

O mesmo registro e as mesmas cinco camadas. O que muda é quem executa cada uma, e quando.

| Camada | A custo zero | O que se perde | Decisão |
| --- | --- | --- | --- |
| **Guardar** | Um comando de coleta que não sabe onde roda, para qualquer computador com 2 processadores e 4 GB, um por vez. Duas filas, abertas primeiro. Filas, trava e estado nos arquivos abertos. Do documento ficam o texto, o endereço e o resumo criptográfico. | A promessa de que a máquina fica: nenhum computador gratuito fora dos serviços de CI está garantido. Abertas em dia em cerca de 4 horas, resultados depois. Arquivo excluído na fonte não pode ser relido. | D6, D9 |
| **Ler** | O texto do próprio arquivo e, nas páginas sem nenhuma camada de texto, uma leitura rápida, tudo na mesma passagem, antes de o original ser apagado. Cada página diz qual leitor a leu. | A leitura rápida serve para achar a página, não para confiar no número: de 72% a 77% dos números certos em tabelas gastas, contra 99% (medido). De um desenho fica só o texto que ele traz. | D10 |
| **Entender** | Na tabela de fatos: campos que o PNCP já declara e seis regras precisas, cada fato com a citação. Para uma lista de contratações e de condições, a conferência devolve os trechos mais próximos, que o agente de quem lê julga. O dossiê fica com o agente. | A lista do país inteiro por condição só existe para o que tem campo ou regra: 49 de 64 casos. Para o resto, o agente julga uma lista já filtrada, devagar em listas longas. | D11 |
| **Buscar** | Índice nacional de palavras sobre trechos de até 1.000 caracteres, de todo arquivo de cada contratação, lido pelo DuckDB. A busca recebe de 5 a 13 formas de escrever, redigidas pelo agente de quem lê, e devolve o melhor trecho de cada contratação. Nenhum vetor na primeira construção. | De 8% a 14% das correspondências conhecidas nos 100 primeiros resultados, e o uso sem um agente (medido, sem conferência de pessoa). | D3, D12 |
| **Perguntar** | O mesmo programa no computador de quem lê, sem limite. O endereço web fica adiado. | Celulares e agentes na web esperam o endereço web. | D14 |

```
PNCP ──▶ coleta (filas) ─▶ leitura ──▶ acervo publicado ──▶ programa MCP ──▶ agente de IA de quem disputa
          máquina gratuita   texto por    arquivos Parquet     no computador de quem lê
          um escritor        página       registro, derivados
                                          deduções, manifesto
                                               │
                                               └──▶ segunda cópia, em outro provedor
```

## O que se processa antes, e o que fica para quem lê

Duas regras separam as etapas (D17). Toda etapa é um trabalho separado, que lê o registro e acrescenta arquivos; onde ela roda pode mudar sem redesenho. E só se processa antes, sempre, o que é leve, repetível ou perecível; o que só vale para a pergunta de uma pessoa fica com o agente dela.

| Etapa | Quando | Por dia (estimado) | Por quê |
| --- | --- | --- | --- |
| Registros, versões e log de mudanças; resumo, tamanho e endereço de cada arquivo | Sempre, na coleta | de 4,3 a 13,1 horas de chamadas, quase tudo espera pelo ritmo do PNCP | Perecível: o PNCP sobrescreve, e o arquivo pode sair da fonte. |
| Texto dos arquivos novos | Sempre, enquanto as chamadas esperam | de 0,2 a 0,5 hora de processador | Leve: 4,3 ms por página (medido). |
| Leitura rápida das páginas sem nenhuma camada de texto | Sempre, na mesma passagem | de 1,2 a 10,9 horas de processador | Perecível: o original é apagado depois da leitura. |
| Trechos e índice de palavras: os do dia, e a junção ao índice nacional | Sempre, depois da leitura | de 0,1 a 0,4 hora de processador | Leve e repetível: refaz-se do registro. |
| Fatos de campos do PNCP e de regras; conferência de citação | Sempre, depois da leitura | de 0,1 a 0,5 hora de processador | Leve e repetível. |
| Gravar e publicar | Sempre | de 0,2 a 0,7 hora de processador | - |
| Candidatos de um modelo aberto, uma pergunta estreita por condição | Desligada até ser medida e escolhida | de 264 a 901 horas de executor por mês | Pesada: sozinha, perto de tudo o que um serviço gratuito dá. |
| Vetores: por contratação e por item, ou por trecho | Fora da primeira construção, em teste | por trecho, de 20 a 56 horas de processador | Não acharam mais correspondências conhecidas que as palavras; o teste em dados nacionais decide (D12). |
| Escrever as formas da busca, julgar um trecho, ler o número exato de uma digitalização, montar um dossiê | Sob pedido, por quem lê | nenhuma | O agente de quem lê é o modelo mais forte da cadeia e não custa nada ao projeto. |

O dia inteiro pede de 1,9 a 13,2 horas de processador, das 48 que dois processadores dão, e cerca de 4 GB de memória (estimado, volumes escalados de Sergipe). As horas de chamadas são espera, e o processamento acontece dentro delas. As três etapas pesadas do primeiro desenho a custo zero (leitura exata de digitalizações, modelo aberto em uma passada e vetores de trechos) pediriam de 1.640 a 6.510 horas de executor por mês.

## O que separa as duas, e como fechar sem custo

A arquitetura sem limite de custo é referência, não plano: nenhum marco do [roadmap.md](roadmap.md) tem passo pago (D16). Inteira, ela custaria de 1.008 a 2.372 dólares por mês (estimado, com preços lidos em 22 de dezembro de 2026 e volumes escalados de Sergipe).
Cada perda tem um caminho sem custo e uma investigação que decide. As investigações estão no [roadmap.md](roadmap.md), cada uma com a parte que ela segura.

| Camada | Perda | Caminho sem custo | Investigação que decide |
| --- | --- | --- | --- |
| Guardar | Nenhuma máquina gratuita garantida fora dos serviços de CI, que podem restringir a coleta: o maior risco em aberto | Um comando que roda em qualquer máquina pequena; um computador gratuito por candidatura | A parte que liga a coleta lê os termos de cada candidato; pergunta por escrito ao GitHub |
| Guardar | Dez anos de armazenamento não estão prometidos | Endereços no manifesto; segunda cópia em outro provedor | Pergunta por escrito ao Hugging Face, com o tamanho medido |
| Guardar | Frescor: abertas em cerca de 4 horas, resultados depois | Um ritmo mais rápido, se o PNCP aceitar | Medição do ritmo, com poucas chamadas e depois na primeira carga |
| Guardar | Arquivo excluído na fonte não pode ser relido | Não se fecha sem mudar a visão | Primeira carga conta as exclusões; pergunta por escrito ao Internet Archive, se quem mantém quiser |
| Ler | Número exato em digitalização | Leitura rápida para achar a página; o agente lê o original pelo endereço | Medição dos leitores rápidos, antes da primeira carga |
| Entender | Lista do país inteiro só por campos e regras | Conferência de uma lista filtrada pelo agente; modelo aberto com pergunta estreita, se couber | Medição em cerca de 200 contratações novas |
| Buscar | De 8% a 14% das correspondências nos 100 primeiros resultados, e o uso sem um agente | Mais formas de escrever; um modelo de significado, se o teste mostrar ganho | Medição da busca em dados nacionais, com arquivos inteiros, anexos e digitalizações |
| Perguntar | Sem endereço web: celulares ficam de fora | Um índice diário pequeno no GitHub, que o Claude no celular talvez leia; função gratuita que para em vez de cobrar, adiada | Leitura direta dos arquivos por um assistente na web e no celular; ensaio de um dia, quando o endereço for pedido |

## Componentes

Um pacote Python, `edital_aberto`. Cada módulo importa só os que aparecem antes dele nesta tabela.

| Módulo | Responsabilidade | Usa | Especificação |
| --- | --- | --- | --- |
| `pncp` | Declara as rotas públicas e a paginação, aplica o ritmo, identifica registros. Não grava nada. | - | [collection.md](collection.md) |
| `documents` | Recebe bytes de um arquivo e devolve páginas de texto com origem. Não conhece o PNCP nem o acervo. | - | [documents.md](documents.md) |
| `store` | Escreve e lê o acervo: registro, derivados e manifesto. É o único que conhece o formato dos arquivos. | - | [data.md](data.md) |
| `index` | Corta o texto em trechos, constrói e consulta o índice de palavras sobre eles, e confere citações. Tudo derivado. | `store` | [retrieval.md](retrieval.md) |
| `facts` | Preenche a tabela de fatos (campos do PNCP, regras e, se ligados, candidatos de modelo), cada um com citação e método, e confere condições em uma lista de contratações. | `store`, `index` | [facts.md](facts.md) |
| `collect` | Mantém as duas filas e a trava: lê as listas, decide o que buscar, lê os arquivos nas esperas, registra tentativas e lacunas. | `pncp`, `documents`, `store` | [collection.md](collection.md) |
| `mcp` | Responde às seis ferramentas por stdio, com citação em toda resposta. O acesso por HTTP fica adiado. | `store`, `index`, `facts` | [mcp.md](mcp.md) |
| `cli` | Liga os módulos em comandos: coletar, reconstruir, indexar, servir. | todos | - |

Os fluxos de trabalho em `.github/workflows` só chamam comandos da `cli`. Qualquer máquina com Python roda os mesmos comandos.

## Onde cada coisa roda

| O quê | Onde | Limite que importa | Se o provedor sair |
| --- | --- | --- | --- |
| Coleta, leitura, trechos, índice de palavras e fatos | Começa no GitHub Actions, repositório público. A casa duradoura está em aberto: qualquer computador com 2 processadores e 4 GB | GitHub: 6 horas por trabalho, agendamento que pode atrasar e que para após 60 dias sem atividade, termos que restringem o Actions a desenvolver e testar o projeto. Nenhum computador gratuito fora dos serviços de CI está garantido | As filas, a trava e o estado estão nos arquivos publicados: o mesmo comando continua em outra máquina (D6). |
| Candidatos de modelo, se ligados | Máquina gratuita, depois da medição | De 264 a 901 horas de executor por mês (estimado) | A etapa para, e o acervo diz o que não foi feito. Nada do que já existe depende dela (D17). |
| Registro e derivados | Hugging Face, conjunto de dados público | Espaço gratuito sem promessa além dos primeiros gigabytes; 3.000 leituras de arquivo a cada 5 minutos por endereço anônimo | São arquivos Parquet, e o manifesto traz todos os endereços: qualquer hospedagem estática serve. A segunda cópia restaura (D4). |
| Segunda cópia | Outro provedor, por período fechado | Zenodo: 50 GB e 100 arquivos por registro | - |
| Consulta | Computador de quem lê | Nenhum do projeto | - |

Nenhum serviço usado pode emitir cobrança: ou é ilimitado para repositório público, ou para de responder quando a cota acaba (D16).
O endereço web fica adiado; quando vier, é o mesmo programa como função sem estado, em hospedagem gratuita que para em vez de cobrar (D14).

## Falhas e recuperação, para o sistema inteiro

Estas regras valem em todos os componentes; cada arquivo de componente detalha as suas.

- **Todo trabalho pode morrer a qualquer momento.** O estado está nos arquivos publicados, nunca na máquina. O trabalho seguinte lê o manifesto, confere o que de fato foi gravado e continua.
- **Gravar duas vezes não duplica.** Respostas e textos são identificados pelo conteúdo. Repetir uma etapa cujo resultado é incerto é seguro.
- **Falha não vira ausência.** Uma leitura que falhou ou veio pela metade não cria versão nem apaga nada. Fica como pendência, e toda resposta que toca aquele período ou lugar avisa.
- **Falha confirmada, passageira e resultado incerto são coisas diferentes.** A passageira tem novas tentativas com espera crescente e limite. O resultado incerto é conferido antes de repetir. O que não se recupera sozinho para e aparece no estado da coleta.
- **Uma pendência não trava o resto.** Um documento ilegível ou uma contratação com erro fica na fila; as outras seguem.
- **Derivado se joga fora.** Estado atual, trechos e índices se refazem do registro. Erro em derivado nunca é perda de dado.
- **Atraso avisado vale mais que bloqueio.** Quando o PNCP limita ou cai, a coleta espera. O acervo mostra a idade do último dia completo.

## Rastreio: da visão às partes

Uma linha por capacidade. As partes são as do [roadmap.md](roadmap.md).

| Visão | Capacidade ou qualidade | Decisões | Componentes | Partes |
| --- | --- | --- | --- | --- |
| Não perder licitação por não saber dela | C1 Encontrar | D5, D6, D11, D12 | `collect`, `index`, `facts`, `mcp` | `collector`, `daily-run`, `search-index`, `facts`, `mcp-local` |
| Toda resposta aponta para a página | C2 Entender, C5 Conferir | D9, D10, D12, D13 | `documents`, `index`, `mcp` | `documents`, `search-index`, `mcp-local` |
| Não ser surpreendido por retificação | C3 Acompanhar | D6, D8 | `collect`, `store`, `mcp` | `archive-store`, `collector`, `mcp-local` |
| A fonte esquece, o acervo lembra | C4 Aprender com o passado | D5, D8, D11 | `collect`, `store` | `collector`, `daily-run`, `first-load` |
| O acervo inteiro pode ser copiado | C6 Levar o acervo | D1, D2, D3, D4 | `store` | `archive-store`, `daily-run`, `second-copy` |
| O país inteiro, ou a lacuna declarada | Q1 Completo, Q2 Atual, Q6 Respeita a fonte | D6, D7 | `pncp`, `collect` | `source-probe`, `collector`, `daily-run`, `first-load` |
| De graça para quem lê | Q3 Gratuito, Q4 Independente, Q5 Permanente | D1, D4, D14, D16, D17 | fluxos de trabalho, `store` | `daily-run`, `first-load`, `second-copy`, `candidate-stage`, `search-check` |
| O acervo guarda os fatos, a inteligência trabalha sobre eles | Q7 Seguro de ler, Q8 Claro | D11, D13, D14 | `mcp` | `mcp-local`, `acceptance-run` |

## Em aberto

O que o conjunto ainda não provou está em [roadmap.md](roadmap.md), seção "Investigações", cada uma com a parte que ela segura.
