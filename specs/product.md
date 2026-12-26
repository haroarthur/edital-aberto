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

O assistente de quem lê faz o raciocínio. O Edital Aberto entrega a ele tudo de que a resposta depende.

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

## Fora por enquanto

Alertas, interface web, endereço MCP na internet, indicação por perfil de empresa, contratações que nunca abrem para propostas e contratações já encerradas quando a coleta começou.
O Edital Aberto não envia propostas, não tem valor oficial, não acusa ninguém e não oferece cópia dos arquivos: cada citação leva ao original no PNCP.
