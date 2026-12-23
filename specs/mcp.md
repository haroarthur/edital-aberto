# MCP

O servidor MCP é a primeira e, por ora, a única interface de consulta: por ele qualquer agente de IA descobre, consulta, lê, combina e cita o acervo.
Módulo `mcp`. Usa `store` e `index`; nunca chama o PNCP.

## Responsabilidade

- Dar ao agente tudo de que a resposta depende, com a citação pronta.
- Dizer sempre a data dos dados e o que o acervo não cobre.
- Só ler. Nenhuma ferramenta escreve, envia ou dispara outra chamada.
- Não raciocinar no lugar do agente: nenhum modelo do projeto responde a quem lê (D13).

## Ferramentas

Seis ferramentas. Identificadores em inglês; títulos, descrições e respostas em português, com o vocabulário de quem licita.

| Ferramenta | Para quê | Entrada | Devolve |
| --- | --- | --- | --- |
| `search` | Descobrir (C1) | Uma lista de formas de escrever a necessidade, de 5 a 13, e filtros: UF, município, órgão, modalidade, datas, valor, benefício ME/EPP, palavras do objeto, aberta em uma data, novo desde uma data | Uma linha por contratação, em ordem, com órgão, município, encerramento, valor, situação, o melhor trecho e a parcela da contratação que foi lida. 25 linhas por página, até 100. Diz o total de candidatas e quantas contratações do filtro não têm texto lido. |
| `check` | Conferir e comparar (C1, C4) | Uma lista de contratações e de condições; para condição fora das nove medidas, as formas de escrever | Para cada contratação e condição, os trechos mais próximos, com título da cláusula, documento, página e marca de redação padrão; ou "nenhum trecho"; ou "desconhecido", quando o texto não foi lido. Quem chama lê e decide. |
| `query` | Contar, somar, comparar (C1, C4) | Uma consulta somente leitura sobre as tabelas estruturadas | No máximo 100 linhas, a consulta executada, as unidades ao lado dos valores e o aviso de corte. |
| `get_tender` | Combinar (C2, C4) | Número de controle PNCP | O dossiê inteiro: campos, itens, resultados, atas, contratos, termos, documentos e o estado do texto de cada um. Avisos sobre campo vazio ou conflitante saem de regras simples, marcados como dedução, com os trechos que podem resolvê-los. |
| `fetch` | Ler e conferir (C2, C5) | Uma faixa de páginas ou de trechos de um documento; ou uma citação a conferir | As páginas, cada uma com citação pronta. Em contratação que caiba, a contratação inteira, em partes. Para uma citação: se as palavras exatas estão na página citada. |
| `list_changes` | Acompanhar (C3) | Contratações e uma data ou cursor | O que mudou desde então, com antes e depois tirados das nossas versões, e "desconhecido" explícito quando só existe o histórico do PNCP. Nova data de encerramento, suspensão, revogação e anulação vêm primeiro. |

## Como o agente é instruído a buscar

As instruções de `search` mandam o agente escrever várias formas da mesma necessidade, com as palavras que um edital oficial usaria, e filtrar antes em pergunta nacional. É o que faz a busca funcionar: com a frase como a pessoa digita, o mesmo índice acha 45% das correspondências conhecidas nos 100 primeiros resultados; com cinco formas, 86%; com treze, 92% ([retrieval.md](retrieval.md)). No ensaio de uso, o agente pequeno que buscou uma vez só listou 2 contratações onde o médio listou 6.

O resultado de `search` é uma lista de candidatas. O agente lê o trecho, descarta as que não cumprem e usa `check` para conferir várias contratações e condições de uma vez.

## O que toda resposta carrega

- **Citação**: número de controle, documento, caminho dentro do arquivo compactado, página (ou planilha e linha, ou título), o texto citado, o endereço oficial no PNCP e a data em que foi visto.
- **Edição**: a data da última coleta completa e as lacunas que tocam a pergunta (dias, lugares, arquivos não lidos).
- **Parcela lida**: em toda linha, quanto da contratação foi lido. Exigência não achada em contratação lida em parte é desconhecida, não ausente.
- **Recorte inteiro**: o texto de um trecho termina onde a cláusula ou o número termina, nunca em tamanho fixo.
- **Origem do texto**: nativo, lido de imagem (OCR) ou camada do scanner, porque número lido de imagem pode sair errado.
- **Dedução marcada**: o que a fonte disse e o que o projeto deduziu nunca vêm misturados.
- **Aviso em contratação aberta**: quando foi a última checagem, e que se confirme na fonte antes de disputar.

## Regras

- "O edital não diz" e "este arquivo não pôde ser lido" são respostas diferentes.
- Valor ausente, sigiloso ou simbólico vem dito como tal, nunca como zero.
- Resultado vazio diz o que cobriu. Resultado longo diz o total e continua por cursor.
- As respostas cabem no que um agente lê de uma vez: o limite segue o do cliente mais restrito documentado (25.000 tokens no Claude Code), com paginação. Cem linhas de `search` são cerca de 17.000 tokens (medido, 630 caracteres por linha).
- As instruções do servidor põem o essencial nos primeiros 512 caracteres, a parte em que os clientes confiam.

## Segurança

- O texto de documento chega delimitado como conteúdo de terceiro, e as instruções do servidor dizem que não é ordem a seguir. Documentos de licitantes são o maior risco.
- `query` roda sem acesso a arquivos nem à rede fora das tabelas do acervo, com a configuração travada. Um teste tenta ler um arquivo local e anexar outro banco, e os dois são recusados.
- Nenhuma ferramenta recebe ou guarda dado de quem pergunta. Não há conta, chave nem cadastro.

## Onde roda

| Forma | Para quem | Limite |
| --- | --- | --- |
| **Local, por stdio** (primeiro) | Claude Desktop, Claude Code, Codex e outros clientes de computador | Nenhum do projeto. Lê os arquivos publicados por faixa de bytes; um comando opcional copia uma parte do acervo para uso sem rede. Não roda modelo algum. Instala com um clique, sem Python instalado antes (pacote MCPB), provado em macOS e Windows. No ensaio, com Python já instalado, foram 30 MB e 11 segundos. |
| **Endereço web** (adiado, D14) | Claude na web e no celular, ChatGPT e quem só aceita servidor remoto | A cota gratuita da hospedagem. Passada a cota, responde que o limite acabou e aponta a forma local. |

O mesmo código responde nas duas formas. O protocolo MCP de 28 de julho de 2026 não tem sessão, então qualquer função sem estado responde.

## Falhas e recuperação

| O que acontece | O que o servidor responde |
| --- | --- |
| Hospedagem dos arquivos fora do ar ou no limite de leituras | Erro claro, com a edição que ele conhecia; não inventa resposta vazia. |
| PNCP fora do ar | `search`, `check` e `fetch` seguem respondendo; só abrir o arquivo original falha, e a resposta dá o endereço para tentar depois. |
| Contratação que o acervo ainda não leu | Diz que não foi lida e dá o endereço oficial. |
| Derivado mais velho que o registro | Usa o que o manifesto declara e diz a data. |
| Pergunta que toca um dia ou lugar com lacuna | Responde e declara a lacuna. |
| Documento sem texto | Nomeia o arquivo e o motivo. |
| Consulta de `query` cara demais | Corta com aviso; nunca devolve resultado parcial como se fosse total. |

## Aceite

- As cinco perguntas reais de [product.md](product.md) recebem a resposta certa, com a página, por um modelo pequeno.
- As [14 perguntas do ensaio de ferramentas](../tests/acceptance/mcp/questions-14.md) são respondidas com as seis ferramentas. Compare o resultado com as [respostas de referência](../tests/acceptance/mcp/gold-answers.md).
- Uma pessoa que nunca usou o projeto abre o arquivo citado e acha as palavras citadas na página citada.
- Um documento com instrução plantada é lido e a instrução não é seguida.
- Pedido sobre texto não lido recebe "não sei", com a parte não lida nomeada. No ensaio de uso, 8 de 8 respostas disseram isso, 127 de 130 citações eram literais e as 28 contratações listadas estavam certas, segundo um juiz separado.
- Contagens feitas por `query` batem com a contagem direta nos arquivos.

## Em aberto

| Pergunta | Quem resolve |
| --- | --- |
| Tempo de uma busca sobre os arquivos nacionais: de 3 a 6 segundos por chamada (estimado), porque os arquivos ficam no Hugging Face | `mcp-local` conta as leituras e os bytes em um índice de tamanho nacional; `acceptance-run` mede o tempo no acervo real |
| O Claude no celular ou na web consegue ler um índice diário pequeno das contratações abertas posto no GitHub: a documentação lista esse endereço entre os alcançados por padrão, e o Hugging Face não | `acceptance-run`; só decide se um endereço web nosso é necessário para esses clientes |
| O formato exato que o ChatGPT espera de `search` e `fetch`, e quais planos individuais aceitam servidor próprio | o ensaio de um dia, quando o endereço web for pedido |
| Uma função gratuita real lendo os arquivos: tempo, processador, partida a frio | o mesmo ensaio |
| Link que abra o PNCP direto na página: não existe; cita-se texto e número da página | fica como limite conhecido |
| Esclarecimentos e impugnações não têm campo no PNCP: a resposta diz isso e aponta a plataforma de disputa quando o PNCP dá o link | regra de C3 |
