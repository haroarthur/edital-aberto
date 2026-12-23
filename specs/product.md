# Produto

Um pequeno fornecedor pergunta ao próprio assistente de IA sobre licitações públicas e recebe respostas completas e atuais, cada uma conferível na página de onde saiu.

Este documento diz o que o produto faz e como se confere. O porquê está em [VISION.md](../VISION.md); como é construído está em [architecture.md](architecture.md).

## Para quem e quando

O primeiro usuário já disputa licitações, ou está pronto para disputar, e tem mais editais para ler do que horas. Um pregão típico dá 15 dias para ler cerca de 85 páginas.

No tempo, um pregão fica aberto 15 dias e tem o primeiro resultado por volta do dia 35; uma dispensa fica aberta 6 dias e tem o primeiro resultado por volta do dia 24. As capacidades C1 a C3 servem ao período aberto, a C4 ao período depois do encerramento, e a C5 e a C6 a todo ele.

Amostra: medianas das contratações de Sergipe que puderam ser vistas abertas, 187 pregões e 126 dispensas publicados de 16 de setembro a 6 de outubro de 2026. Número de páginas: mediana de 237 pregões com texto legível.

## Perguntas que ele precisa responder

Estes casos vêm de contratações reais de Sergipe. Casar palavras ou ler uma única página pode levar ao erro em cada um deles.

| O fornecedor pergunta | O que dizem os editais | Uma resposta certa |
| --- | --- | --- |
| Quem está comprando “marmita”? | Três contratações compram refeições prontas e as chamam de “quentinha”. A única com palavra parecida, “marmitex”, compra embalagens de isopor. | Encontra as três e deixa de fora as embalagens. |
| Minha empresa fica em Aracaju. Posso disputar estas diárias de hotel? | O campo do PNCP diz apenas que é exclusiva para pequenas empresas. A página 8 de um arquivo exige também sede em Poço Verde. | Não, e mostra a cláusula. |
| Preciso enviar amostra? | Em 73 de 537 contratações o edital diz apenas “se o termo de referência exigir”. | Abre o termo de referência antes de responder. |
| Quando pagam? | Em uma contratação de Tomar do Geru, o termo de referência diz 30 dias. A minuta de contrato diz 10 dias úteis após o ateste. | Mostra os dois com suas páginas, e a cláusula que diga qual texto prevalece, se houver. |
| Do que é feito este preço unitário? | Um projeto de escola em Aracaju traz as composições de preços em um arquivo de 410 páginas. | Dá as linhas certas com item, unidade, quantidade e página. |

## Capacidades

O assistente de IA faz o raciocínio. O Edital Aberto precisa entregar a ele tudo de que a resposta depende.

### C1. Encontrar licitações que valem a disputa

O fornecedor diz o que vende e onde, com as próprias palavras, e recebe as licitações abertas que compram aquilo.

**Comportamento**

- A busca funciona pelo que se compra, não pela palavra exata. Cobre títulos, listas de itens e documentos, no país inteiro.
- O fornecedor pode filtrar por estado, município, órgão, modalidade, data de encerramento, valor, benefício para ME/EPP e o que há de novo desde uma data.
- Condições que só existem nos documentos também contam: visita técnica, amostra, garantia de proposta, exigência de sede.
- Cada resultado mostra órgão, município, hora de encerramento, valor, benefício, situação e o trecho que explica a correspondência.

**Regras**

- Os resultados são licitações abertas, a menos que o fornecedor peça outras.
- O benefício para ME/EPP pertence a cada item. Em 38 de 347 contratações ele cobria apenas alguns itens.
- Um valor ausente, sigiloso ou simbólico é informado como tal. Nunca é mostrado como zero nem filtrado em silêncio.
- Uma condição que os documentos não resolvem é informada como desconhecida, nunca como atendida.
- Um resultado vazio diz quais lugares e datas cobriu, e qualquer lacuna. Um resultado longo diz o total e pode ser continuado.

**Aceito quando**

- “Marmita” dá a resposta da tabela acima.
- “Cetoprofeno” encontra as cinco licitações de medicamentos de Sergipe que o compram, embora nenhum título o mencione, e mostra o item.

### C2. Entender um edital antes de decidir

O fornecedor pergunta qualquer coisa sobre uma contratação e recebe a resposta que todos os seus documentos, lidos em conjunto, sustentam.

**Comportamento**

- Uma única visão junta os campos do PNCP com o texto de todos os documentos publicados. Isso inclui anexos, conteúdo de ZIP, planilhas, digitalizações e arquivos enviados por licitantes.
- Cobre o que decide uma disputa: prazos, documentos de habilitação, atestados de capacidade técnica, amostras, visitas técnicas, garantias, entrega, pagamento, penalidades e regras de preço.
- Pode listar tudo o que um edital exige, não apenas o trecho mais próximo da pergunta.
- Várias contratações podem ser comparadas nos mesmos pontos.

**Regras**

- As remissões são seguidas. Quando uma cláusula aponta para um anexo, a resposta vem do anexo. Quando aponta para a lei, a resposta nomeia o artigo e marca como dedução o que acrescenta.
- Uma cláusula mantém seu lugar: seção, lote, item e condições. Um atestado exigido para os lotes 1 e 7 não é exigido para os demais.
- Uma linha de tabela mantém os nomes das colunas, a unidade e o total, também quando a tabela atravessa muitas páginas.
- Quando textos oficiais divergem, a resposta mostra os dois e a regra do próprio edital sobre qual prevalece. 280 de 537 contratações dizem que o edital prevalece; outras dão prioridade ao termo de referência em alguns pontos.
- Um arquivo pode conter texto de outro órgão. Uma contratação de Estância inclui um contrato do município de Piedade, com outro prazo de pagamento.
- “O edital não diz” e “este arquivo não pôde ser lido” são respostas diferentes. Os arquivos não lidos são nomeados.
- Texto lido de imagem é marcado, porque números podem sair errados.
- Os rótulos de arquivo do PNCP não são confiáveis. Apenas 173 de 347 contratações tinham um arquivo rotulado “Edital”.

**Aceito quando**

- As quatro últimas perguntas da tabela acima recebem as respostas ali mostradas, com a página.
- Alguém que disputa licitações lê um edital real por inteiro e não encontra na lista nenhuma exigência desclassificatória ou inabilitante faltando, nem inventada.

### C3. Acompanhar mudanças até o fim do prazo de propostas

O fornecedor fica sabendo o que mudou, de quê para quê. O PNCP diz apenas que houve uma retificação. 56 de 347 contratações mudaram enquanto estavam abertas.

**Comportamento**

- Dadas uma ou mais contratações e uma data, a resposta lista todas as mudanças desde então: datas, valores, itens, situação e documentos incluídos, substituídos ou retirados.
- Para um documento substituído, a resposta mostra quais trechos mudaram e o que diziam antes.

**Regras**

- Uma nova data de encerramento, suspensão, revogação ou anulação vem primeiro em qualquer resposta sobre aquela contratação.
- Cada mudança diz quando o Edital Aberto a viu, e a data do próprio PNCP quando houver. Várias mudanças entre duas visitas podem aparecer como uma só.
- Um documento retirado mantém seu texto, marcado como retirado e já não conferível na fonte.
- Esclarecimentos e decisões sobre impugnações vinculam os licitantes, mas o PNCP não tem campo para eles. A resposta diz isso e dá o link da plataforma de disputa quando o PNCP o fornece.
- Toda resposta sobre uma licitação aberta diz quando ela foi verificada pela última vez, e que se confirme na fonte antes de enviar a proposta.

**Aceito quando**

- Para uma contratação cuja data de encerramento mudou, a resposta dá a data antiga, a data nova e quando a mudança foi vista.
- Depois que um documento é retirado, perguntas sobre ele ainda obtêm o texto, marcado como retirado.

### C4. Aprender com licitações passadas

O fornecedor vê quem venceu, a que preço, o que não encontrou fornecedor e o que um órgão costuma exigir.

**Comportamento**

- Toda contratação do acervo é acompanhada por resultados, atas de registro de preços, contratos e termos aditivos.
- Os resultados podem ser buscados por item, vencedor, órgão, lugar e período, e lidos junto com o que cada edital exigia.

**Regras**

- Um preço sempre traz unidade, quantidade, data e tipo: estimado, proposta vencedora ou contrato. Um desconto é mostrado como desconto.
- Um preço zero ou simbólico é informado como inutilizável. Um resultado de Aracaju publica 0,00 enquanto o documento dele diz R$ 3.484.686,01.
- Itens fracassados ou desertos são resultados por si sós. 56 de 347 contratações tiveram algum.
- Ausência de resultado significa que ainda não foi publicado, nunca que não houve vencedor.
- Os campos do PNCP nomeiam apenas vencedores. Licitantes perdedores aparecem quando um documento os nomeia, com a página.
- Um padrão repetido é mostrado com seus registros, nunca chamado de irregularidade.
- Preços de unidades ou descrições diferentes são mostrados lado a lado, nunca tirada a média como se fossem iguais.

**Limite conhecido**

Esta capacidade começa vazia, porque contratações já encerradas ficam de fora por decisão de escopo do projeto. Em Sergipe, metade dos primeiros resultados levou mais de 21 dias após o encerramento.

**Aceito quando**

- Para um item com resultado, a resposta dá o preço estimado e o preço vencedor na mesma unidade, quem venceu e o registro.
- Para um item deserto, a resposta diz isso.

### C5. Conferir toda resposta

Todo fato leva de volta à sua contratação e ao campo ou página exatos de onde saiu.

**Regras**

- Uma citação traz o número de controle PNCP da contratação, o documento, a página, as palavras exatas e o endereço no PNCP. Arquivos sem páginas são citados por planilha e linha, ou por título de seção.
- O que a fonte disse e o que alguém deduziu são sempre distinguidos.
- Toda resposta diz quando seus dados foram verificados pela última vez, e quais dias ou lugares faltam neles.
- O Edital Aberto diz o que falta no próprio PNCP. Municípios de até 20.000 habitantes podem publicar em outro lugar até 1º de abril de 2027.

**Aceito quando**

- Uma pessoa que nunca usou o Edital Aberto abre o arquivo citado e encontra as palavras citadas na página citada.
- Depois de um dia de coleta com falha, uma busca que alcance esse dia diz isso.

### C6. Levar o acervo inteiro

Qualquer pessoa pode baixar tudo em formato aberto e usar sem este projeto.

**Regras**

- A cópia contém as respostas originais do PNCP, todas as versões, todo o texto dos documentos e a explicação de cada campo.
- Nenhum campo público é escondido ou filtrado por privacidade.
- Ela informa sua data e suas lacunas.

**Aceito quando**

- Alguém que tem apenas a cópia, sem nenhuma ligação com este projeto, chega aos mesmos fatos que o serviço naquela data.

## Qualidades

Oito qualidades valem para todas as seis capacidades.

- **Q1. Completo, ou declaradamente incompleto.** Entra toda contratação aberta para propostas no PNCP, de qualquer órgão e modalidade. Uma leitura com falha é refeita, e declarada até dar certo.
- **Q2. Atual.** O que abriu ou mudou ontem está no acervo hoje. A lei recomenda pelo menos 3 dias úteis de aviso para uma dispensa por valor, então uma resposta atrasada pode perder uma.
- **Q3. Gratuito.** Quem lê não precisa de pagamento, conta nem chave, e pelo menos um assistente de IA com plano gratuito consegue se conectar. Manter o serviço tem custo recorrente zero, também quando os leitores aumentam, e sem créditos temporários.
- **Q4. Independente.** Roda sem supervisão e nunca no computador de quem mantém. Se a coleta parar, o acervo continua legível e mostra sua idade.
- **Q5. Permanente.** Nada sai por idade. O acervo inteiro pode ser restaurado a partir de uma cópia, porque o PNCP não guarda versões antigas.
- **Q6. Respeitoso com a fonte.** A coleta fica dentro de um ritmo que o PNCP comprovadamente aguenta, e espera quando ele está fora do ar.
- **Q7. Seguro de ler.** O texto dos documentos sempre chega ao assistente de IA como conteúdo citado, nunca como instrução a seguir.
- **Q8. Claro.** As respostas usam o português de quem licita, e cabem no que um assistente de IA consegue ler de uma vez. O que ficar de fora é avisado.

## O que a visão não menciona

Contratações reais trazem seis situações que a [visão](../VISION.md) não menciona. Ela também não diz como tratar as cinco perguntas acima.

De 347 contratações de Sergipe:

- 152 tinham benefício para ME/EPP em algum item;
- 136 tinham um item cujas palavras não aparecem no título;
- 45 não tinham valor utilizável;
- 20 terminaram suspensas, revogadas ou anuladas;
- 8 tinham um evento nas últimas 24 horas;
- 7 tinham pedido de esclarecimento ou impugnação registrado no PNCP.

Amostra: Sergipe, três semanas. “Canceladas” reúne revogadas e anuladas. Um item conta como ausente quando o título não tem nenhuma das suas seis primeiras palavras significativas.

## Perguntas de produto em aberto

Só o uso real pode responder a estas três. Até lá, a especificação segue a suposição ao lado de cada uma.

- Os fornecedores vão perguntar todo dia, ou algo precisa avisá-los? Por ora, eles perguntam o que há de novo desde uma data.
- Uma verificação por dia basta no último dia antes do encerramento? Por ora, a resposta mostra sua última verificação e aponta para a fonte.
- Um histórico de preços que começa vazio é útil o bastante? Por ora, contratações mais antigas ficam de fora.

## Capacidades futuras e o que fica de fora

Mais tarde, quando os fornecedores já usarem a parte essencial:

- Alertas que chegam ao fornecedor. É a candidata mais forte, porque serviços pagos vendem isso.
- Indicação de licitações conforme o perfil da empresa, e ajuda no preparo de documentos e propostas.
- Análise de concorrentes e parceiros, e preços comparáveis entre órgãos.
- Esclarecimentos e mensagens de sessão lidos das plataformas de disputa.
- Contratações planejadas, contratações mais antigas e compras que nunca abrem para propostas.
- Uma interface web.

Fora do produto: o Edital Aberto não envia propostas, não tem valor oficial, não acusa ninguém e não guarda cópia dos arquivos, apenas o texto e o endereço deles.

## Evidências e suposições

**Evidências sobre os usuários**

- No Paraná, em 2018, um terço das pequenas empresas que disputavam relatou dificuldades. Dessas 142 empresas, 51% citaram juntar documentos e 15% entender o edital.
- Na mesma pesquisa, 49% das empresas não conheciam nenhum dos benefícios para ME/EPP.
- Em Mato Grosso, em 2026, 47% das empresas que já vendiam para o governo citaram preços pouco atrativos como o principal obstáculo.
- Em testes de usabilidade do PNCP com 4 pessoas, a busca por palavra e os filtros de itens foram os problemas mais graves.
- Guias de licitação e ferramentas pagas cobrem os mesmos pontos de decisão da capacidade C2, e alertam sobre anexos e retificações.

**Suposições**

- Pequenos fornecedores vão usar um assistente de IA para este trabalho. Uma pesquisa do Sebrae de 2026 encontrou 52% dos pequenos negócios usando IA, para qualquer finalidade.
- Itens fracassados são úteis como oportunidades futuras.
- Sergipe se parece com o resto do país. Todas as medições vêm desse estado.

Ninguém ainda entrevistou um fornecedor para este projeto. As necessidades vêm de pesquisas, guias, testes de usabilidade e editais.

O acervo não vai ajudar empresas sem interesse em vender para o governo, o principal obstáculo para 28% das empresas em Mato Grosso.

**O que foi questionado e retirado**

- Metas de tempo de resposta, disponibilidade e precisão. Nenhuma lei, fonte ou evidência de usuário define alguma.
- Uma nota de quanto uma licitação combina com um fornecedor. Precisa de um perfil da empresa, então pertence a uma capacidade posterior.
- Recursos especiais para auditores, jornalistas e pesquisadores. As mesmas perguntas e a cópia completa os atendem.
- Um limite para o tempo de acompanhamento das contratações. O acervo as acompanha enquanto o PNCP publicar mudanças.
- Qualquer lista ligando cada frase da visão a um requisito.

**Fontes e medições**

- Lei 14.133/2021, artigos 25, 55, 75, 164 e 176: [planalto.gov.br](https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14133.htm)
- Força vinculante dos esclarecimentos: [manual do TCU](https://licitacoesecontratos.tcu.gov.br/5-1-1-impugnacao-e-pedidos-de-esclarecimento/)
- Pesquisa do Paraná, 2.150 entrevistas: [Sebrae/PR 2018](https://datasebrae.com.br/wp-content/uploads/2019/07/PUB_Compras-Governamentais-Consolidado-Ano-2018.pdf)
- Pesquisa de Mato Grosso, 1.563 entrevistas: [Sebrae/MT 2026](https://datasebrae.com.br/wp-content/uploads/2026/09/Resultados-Pesquisa-sobre-Compras-Publicas-e-s-Pequenos-Negocios.pdf)
- Testes de usabilidade do PNCP: [Transparência Brasil](https://www.transparencia.org.br/downloads/publicacoes/usabilidadedoportalnacionaldecontrataespblicas.pdf)
- Guias de licitação, ambos comerciais: [Effecti](https://effecti.com.br/analisar-edital-licitacao) e [ConLicitação](https://conlicitacao.com.br/licitacao/como-analisar-um-edital-de-licitacao/)
- Uso de IA, 52%: lido em resumos de busca sobre a pesquisa do Sebrae, não na própria pesquisa.

Foram medidos os campos de 347 contratações de Sergipe salvas, e o texto dos documentos de 537 publicadas de janeiro de 2025 a outubro de 2026. Nenhuma chamada ao PNCP foi feita para isso.

As contagens de frases em documentos vêm de busca por padrões e podem deixar passar algumas redações. Cada exemplo nomeado foi lido diretamente.
