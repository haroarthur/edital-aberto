# Produto

Um pequeno fornecedor pergunta ao próprio assistente de IA sobre licitações públicas e recebe respostas atuais e conferíveis na página de onde saíram. O porquê está em [VISION.md](../VISION.md).

## Perguntas que ele precisa responder

Casos reais de Sergipe, em que a busca pela palavra exata ou a leitura de uma só página leva ao erro.

| O fornecedor pergunta | O que dizem os editais | A resposta certa |
| --- | --- | --- |
| Quem está comprando "marmita"? | Três contratações escrevem "quentinha". A que diz "marmitex" compra embalagens de isopor. | Traz as três e deixa de fora as embalagens. |
| Minha empresa fica em Aracaju. Posso disputar estas diárias de hotel? | O campo do PNCP diz só que é exclusiva para pequenas empresas. A página 8 de um arquivo exige sede em Poço Verde. | Não, e mostra a cláusula. |
| Preciso enviar amostra? | O edital diz "se o termo de referência exigir". | Abre o termo de referência antes de responder. |
| Quando pagam? | O termo de referência diz 30 dias. A minuta de contrato diz 10 dias úteis. | Mostra os dois, com as páginas, e a cláusula que diz qual prevalece, se houver. |
| De que é feito este preço unitário? | As composições estão em um arquivo de 410 páginas. | Traz as linhas certas, com item, unidade, quantidade e página. |

## Capacidades

O assistente raciocina. O Edital Aberto entrega a ele tudo de que a resposta depende.

- **C1. Encontrar** pelo que se compra, em títulos, itens e documentos, com filtros de lugar, órgão, modalidade, prazo, valor e benefício para pequena empresa. Mostra só as abertas, salvo pedido. Um resultado vazio diz que lugares e datas cobriu.
- **C2. Entender** todos os documentos, inclusive anexos, ZIP, planilhas, digitalizações e arquivos de licitantes. Quando textos oficiais divergem, mostra os dois. "O edital não diz" e "este arquivo não pôde ser lido" são respostas diferentes. Texto lido de imagem vem marcado.
- **C3. Acompanhar** o que mudou desde uma data, de quê para quê. Novo prazo, suspensão, revogação e anulação vêm primeiro. Um documento retirado conserva o texto já lido, marcado como retirado.
- **C4. Aprender com o passado**, dos resultados aos contratos e termos. Todo preço traz data e tipo (estimado, vencedor ou contratado), com a unidade e a quantidade quando o PNCP as informa. Item fracassado ou deserto é um resultado; falta de resultado quer dizer "ainda não publicado".
- **C5. Conferir.** Toda resposta traz o número de controle, o campo ou a página, as palavras exatas, o endereço no PNCP e a data da última verificação. Separa o que a fonte disse do que se deduziu, e avisa quando toca um dia ou um arquivo com falha.
- **C6. Levar o acervo** em formato aberto, sem conta, para usar sem este projeto. Nenhum campo público é filtrado.

## Qualidades

- **Completo ou declarado.** Entra toda contratação vista aberta para propostas, de qualquer órgão e modalidade. O que faltou aparece como lacuna; valor ausente, sigiloso ou simbólico nunca aparece como zero.
- **Atual.** O que abriu ou mudou ontem está no acervo hoje. Preços, contratos e atas vêm depois, com o atraso à vista.
- **Permanente.** Nada sai por idade.
- **Gratuito e independente.** Custo recorrente zero, sem o computador de quem mantém e sem conta nem chave para quem usa.
- **Seguro.** Texto de documento chega ao assistente como citação, nunca como instrução.

## Aceite

1. As cinco perguntas recebem as respostas da tabela, em contratações do acervo com a mesma situação.
2. Para uma contratação que mudou de prazo, a resposta traz a data antiga, a nova e quando a mudança foi vista.
3. Quem nunca usou o projeto abre o arquivo citado e encontra as palavras na página citada.
4. Quem tem só a cópia do acervo chega aos mesmos fatos.

## Decidido, ainda não pronto

O programa local busca em títulos e itens, e nenhum dia do acervo está público. Falta:

- Publicar o acervo e conectar por um endereço MCP, sem senha. O programa local continua.
- Depois da primeira semana nacional: campos hoje vazios, cadastros de órgãos e unidades, notas fiscais e órgãos participantes das atas. Em seguida, planos de contratações e intenções de registro de preço, separados das licitações abertas.
- Com o acervo público: comparar as formas de levar os PDFs a tabelas, construir a busca nos documentos e provar as cinco perguntas.
- Cópia mensal do registro em outro provedor, se houver um gratuito.

## Fora por enquanto

- Alertas, interface web, indicação por perfil de empresa, análise de concorrentes e apoio no preparo da proposta.
- Contratações que nunca abrem para propostas e as encerradas antes do início da coleta.

O Edital Aberto não envia propostas, não tem valor oficial, não acusa ninguém e não oferece cópia dos arquivos: cada citação leva ao original no PNCP.
