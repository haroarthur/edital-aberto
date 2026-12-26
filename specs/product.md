# Produto

Um pequeno fornecedor pergunta ao próprio assistente de IA sobre licitações públicas. Ele recebe respostas atuais e confere cada uma na página de onde ela saiu. O assistente raciocina; o Edital Aberto entrega os fatos de que a resposta depende. O porquê está na [visão](../VISION.md).

## Perguntas que ele precisa responder

São casos reais de Sergipe. Em todos, procurar a palavra exata ou ler uma só página leva ao erro.

| O fornecedor pergunta | O que está publicado | A resposta certa |
| --- | --- | --- |
| Quem está comprando "marmita"? | Três contratações escrevem "quentinha". Outra diz "marmitex", mas compra embalagens de isopor. | Traz as três e deixa a das embalagens de fora. |
| Minha empresa fica em Aracaju. Posso disputar estas diárias de hotel? | O campo do PNCP diz só que a disputa é exclusiva para pequenas empresas. A página 8 de um arquivo exige sede em Poço Verde. | Não pode. Mostra a cláusula. |
| Preciso enviar amostra? | O edital diz "se o termo de referência exigir". | Abre o termo de referência antes de responder. |
| Quando pagam? | O termo de referência diz 30 dias. A minuta de contrato diz 10 dias úteis. | Mostra os dois prazos, com as páginas. Se uma cláusula diz qual prevalece, mostra também. |
| De que é feito este preço unitário? | As composições estão em um arquivo de 410 páginas. | Traz as linhas certas, com item, unidade, quantidade e página. |

## Regras

O que depende do texto dos documentos ou do acervo público [ainda não vale](#decidido-ainda-não-pronto).

### C1. Encontrar

- A busca alcança títulos, itens e documentos. Ela filtra por lugar, órgão, modalidade, prazo, valor e benefício para pequena empresa.
- A busca traz só contratações abertas, a menos que se peça um período.
- Um resultado vazio diz que lugares e datas foram procurados.

### C2. Entender os documentos

- Todo arquivo publicado é lido: anexos, pacotes compactados, planilhas, digitalizações e arquivos de licitantes.
- Quando dois textos oficiais divergem, a resposta mostra os dois.
- "O edital não diz" e "este arquivo não pôde ser lido" são respostas diferentes.
- O texto lido de uma imagem vem marcado, porque a leitura pode errar.

### C3. Acompanhar mudanças

- O fornecedor pergunta o que mudou desde uma data e recebe o valor antigo e o novo.
- Novo prazo, suspensão, revogação, anulação e exclusão aparecem antes das outras mudanças.
- Um documento retirado do PNCP continua no acervo, com o texto já lido e a marca de retirado.

### C4. Aprender com o passado

- Cada contratação continua a ser seguida depois de encerrada: resultados, atas, contratos e termos.
- Todo preço traz a data e o [tipo](model.md#preços). A unidade e a quantidade aparecem quando o PNCP as informa.
- Item fracassado ou deserto é um resultado. Quando não há resultado, a resposta diz "ainda não publicado".

### C5. Conferir

- Toda resposta traz o número de controle, o campo ou a página, as palavras exatas, o endereço no PNCP e a data da última verificação.
- A resposta separa o que a fonte disse do que o projeto deduziu.
- A resposta avisa quando depende de um dia ou de um arquivo com falha.
- O texto de um documento chega ao assistente como citação, nunca como instrução.

### C6. Levar o acervo

- Qualquer pessoa copia o acervo em formato aberto e o usa sem este projeto, sem conta e sem chave.
- Nenhum campo público é filtrado.

### O acervo inteiro

- Entram as contratações abertas para propostas desde o início do acervo, de qualquer órgão e lugar ([critério exato](collection.md#o-que-entra)). Nada sai por idade.
- O que não pôde ser lido aparece como lacuna. Um valor ausente, sigiloso ou simbólico nunca aparece como zero.
- O que abriu ou mudou ontem está no acervo hoje. Resultados, contratos e atas podem vir depois, com o atraso à vista.

## Aceite

1. As cinco perguntas recebem as respostas da tabela, em contratações do acervo com a mesma situação.
2. Para uma contratação que mudou de prazo, a resposta traz a data antiga, a nova e quando a mudança foi vista.
3. Quem nunca usou o projeto abre o arquivo citado e encontra as palavras na página citada.
4. Quem tem só a cópia do acervo chega aos mesmos fatos.

## Decidido, ainda não pronto

Hoje o programa local busca em títulos e itens, e nenhum dia do acervo está público. Falta:

- Publicar o acervo e permitir a conexão por um endereço MCP, sem senha. O programa local continua.
- Depois da primeira semana nacional, preencher os campos ainda vazios e guardar cadastros de órgãos e unidades, notas fiscais e órgãos participantes das atas. Em seguida, planos de contratações e intenções de registro de preço, separados das licitações abertas.
- Com o acervo público, comparar as formas de levar os PDFs a tabelas, construir a busca nos documentos e provar as cinco perguntas.
- Copiar o registro todo mês para outro provedor, se houver um gratuito.

O código ainda não cumpre estas regras:

- Só as abertas, os estados escolhidos e o limite do período: um `SELECT` em `lake.purchase`, com o prefixo, passa por cima dos três.
- Valor sigiloso nunca é zero: `search` mostra zero no preço unitário estimado, ao lado da marca de sigilo.
- Tudo se refaz do registro: sem o estado, perde-se a fila de documentos; com as tabelas refeitas, a lista de leituras incompletas.
- Leitura pela metade não muda nada: em contratação com mais de uma página de itens, a página lida entra sozinha.
- Campo novo não quebra o dia: em `event`, uma linha nova no dicionário faz a publicação falhar até as tabelas serem refeitas.

## Fora

- Por enquanto: alertas, site, indicação por perfil de empresa, análise de concorrentes e apoio no preparo da proposta.
- Contratações que nunca abrem para propostas, como as inexigibilidades, e as encerradas antes do início da coleta.
- O Edital Aberto não envia propostas, não tem valor oficial e não acusa ninguém. Também não oferece cópia dos arquivos: cada citação leva ao original no PNCP.
