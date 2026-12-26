# Produto

Um pequeno fornecedor pergunta ao próprio assistente de IA sobre licitações públicas e recebe respostas completas, atuais e conferíveis na página de onde saíram. O porquê está em [VISION.md](../VISION.md); este arquivo diz o que o produto faz e como se confere.

## Perguntas que ele precisa responder

Casos reais de Sergipe. Em cada um, procurar a palavra exata ou ler uma única página pode levar ao erro.

| O fornecedor pergunta | O que dizem os editais | A resposta certa |
| --- | --- | --- |
| Quem está comprando "marmita"? | Três contratações compram refeições prontas e escrevem "quentinha". A única com palavra parecida, "marmitex", compra embalagens de isopor. | Traz as três e deixa de fora as embalagens. |
| Minha empresa fica em Aracaju. Posso disputar estas diárias de hotel? | O campo do PNCP diz só que é exclusiva para pequenas empresas. A página 8 de um arquivo exige sede em Poço Verde. | Não, e mostra a cláusula. |
| Preciso enviar amostra? | O edital diz "se o termo de referência exigir". | Abre o termo de referência antes de responder. |
| Quando pagam? | O termo de referência diz 30 dias. A minuta de contrato diz 10 dias úteis. | Mostra os dois, com as páginas, e a cláusula que diz qual prevalece, se houver. |
| De que é feito este preço unitário? | As composições estão em um arquivo de 410 páginas. | Traz as linhas certas, com item, unidade, quantidade e página. |

## Capacidades

O assistente de quem lê faz o raciocínio. O Edital Aberto entrega a ele tudo de que a resposta depende. Estas capacidades são o destino; o que ainda falta delas está em [decidido, ainda não pronto](#decidido-ainda-não-pronto).

**C1. Encontrar.** Busca pelo que se compra, com filtros de lugar, órgão, modalidade, prazo, valor e benefício para pequena empresa, em títulos, itens e documentos.
- Mostra só licitações abertas, a menos que se peça o contrário.
- Valor ausente, sigiloso ou simbólico aparece com esse nome, nunca como zero.
- Um resultado vazio diz que lugares e datas cobriu.

**C2. Entender.** Junta os campos do PNCP ao texto de todos os documentos, inclusive anexos, ZIP, planilhas, digitalizações e arquivos de licitantes.
- Quando textos oficiais divergem, mostra os dois.
- "O edital não diz" e "este arquivo não pôde ser lido" são respostas diferentes.
- Texto lido de imagem vem marcado, porque números podem sair errados.

**C3. Acompanhar.** Diz o que mudou desde uma data, de quê para quê.
- Novo prazo, suspensão, revogação e anulação vêm primeiro.
- Um documento retirado conserva o texto já lido, marcado como retirado.
- Uma mudança anterior à primeira leitura aparece como "mudou", sem valor antigo.

**C4. Aprender com o passado.** Segue cada contratação pelos resultados, atas, contratos, termos e notas fiscais.
- Todo preço traz tipo e data, além de unidade e quantidade quando a fonte informa: estimado, vencedor, contratado ou cobrado. Os tipos não se somam.
- O preço cobrado vem do produto na nota. Não prova pagamento nem identifica um item da contratação. Uma nota sem produtos diz `não informados`, nunca zero.
- A ata mostra quais órgãos e unidades participam, em quais municípios e em qual papel.
- Item fracassado ou deserto é um resultado. Falta de resultado quer dizer "ainda não publicado".

**C5. Conferir.** Toda resposta traz o número de controle, o campo ou a página, as palavras exatas, o endereço no PNCP e a data da última verificação.
- O que a fonte disse e o que se deduziu nunca se misturam.
- Uma resposta que toca um dia ou um arquivo com falha diz isso.

**C6. Levar o acervo.** Qualquer pessoa baixa tudo em formato aberto, sem conta, e usa sem este projeto. Nenhum campo público é filtrado.

## No computador de quem usa

- Instala uma vez, sem conta nem chave: um arquivo que o assistente abre, ou um comando.
- As perguntas leem direto do banco DuckLake publicado por HTTPS, baixando apenas as colunas e partições mensais necessárias via pedidos parciais (HTTP Range).
- Ninguém precisa baixar o acervo inteiro. Quem quiser trabalhar sem internet copia o banco (`edital.ducklake` e `data/`) para uma pasta local e aponta `--data` para ela.

## Qualidades

- **Completo ou declarado.** Entra toda contratação vista aberta para propostas, de qualquer órgão e modalidade. O que faltou aparece como lacuna.
- **Atual.** O que abriu ou mudou ontem está no acervo hoje. Preços vencedores, contratos e atas são lidos por último, e o atraso deles aparece.
- **Permanente.** Nada sai por idade.
- **Gratuito e independente.** Custo recorrente zero, sem o computador de quem mantém.
- **Respeitoso.** A coleta não passa do ritmo que o PNCP aceita.
- **Seguro.** Texto de documento chega ao assistente como citação, nunca como instrução.

## Aceite

1. As cinco perguntas acima recebem as respostas da tabela, em contratações do acervo com a mesma situação.
2. Para uma contratação que mudou de prazo, a resposta traz a data antiga, a nova e quando a mudança foi vista.
3. Quem nunca usou o projeto abre o arquivo citado e encontra as palavras na página citada.
4. Quem tem só a cópia do acervo chega aos mesmos fatos.

## Decidido, ainda não pronto

Situação em 26 de dezembro de 2026. A coleta nacional roda desde o dia 25, e o programa MCP local busca em títulos e itens. Nenhum dia do acervo está público ainda. O que está abaixo foi decidido e só vale como pronto quando sair desta tabela, no pull request que o entrega.

| O que entra | Quando |
| --- | --- |
| Conectar colando um endereço MCP, sem senha e em hospedagem gratuita. O programa local continua | em construção; só responde com o acervo público |
| Catorze dos 18 campos que hoje ficam vazios em atas, contratos e contratações, e os cadastros de órgãos, unidades e listas de códigos. Os outros quatro ficam de fora: pediriam uma chamada por contrato e vieram vazios em todos os que foram lidos | em construção; entra depois de medida a primeira semana nacional |
| Notas fiscais dos contratos, com o preço cobrado por produto, e os órgãos que participam de cada ata | em construção; entra depois de medida a primeira semana nacional |
| Planos de contratações e intenções de registro de preço, sempre separados das licitações abertas | depois dos cadastros |
| Normalizar campos, a começar pelos três ainda em JSON | depois que todos os dados acima estiverem guardados |
| Busca dentro dos documentos, com página e trecho | primeiro se comparam as formas de levar os PDFs a tabelas SQL, com o acervo público; depois se constrói a escolhida |
| Prova das cinco perguntas do [aceite](#aceite) e listas do país por uma condição do edital | depois da busca nos documentos |
| Cópia mensal do registro em outro provedor | depois da primeira semana nacional, se houver um gratuito |

A primeira semana nacional vai de 26 de dezembro de 2026 a 1º de janeiro de 2027. Os dados novos esperam por ela porque mudariam a carga que ela mede.

## Fora por enquanto

Registrado, sem construção marcada:

- **Depois que as cinco perguntas passarem:** alertas, interface web, indicação por perfil de empresa, análise de concorrentes e apoio no preparo da proposta.
- **Depois de medida a primeira semana nacional:** contratações que nunca abrem para propostas, contratações já encerradas quando a coleta começou, atas excluídas do PNCP, recuperação rápida de uma parada e releitura das digitalizações com um leitor melhor.
- **Quando o acervo pedir:** perguntas de mais de 120 dias, valor final do contrato depois dos termos e unidades de medida padronizadas.

O Edital Aberto não envia propostas, não tem valor oficial, não acusa ninguém e não oferece cópia dos arquivos: cada citação leva ao original no PNCP.
