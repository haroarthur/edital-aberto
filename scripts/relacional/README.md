# Cinco contratações de Sergipe em SQLite

Este ensaio usa apenas as capturas do repositório de pesquisa. Não coleta dados, não altera o histórico Parquet e não usa o cache das edições. Na raiz do repositório, com o ambiente Python do [guia](../../README.md#contribuir) ativo e SQLite 3.44 ou posterior:

```sh
python -m scripts.relacional
sqlite3 -header -line dados/ensaio.sqlite < scripts/relacional/consultas.sql
```

O módulo grava `dados/ensaio.sqlite`. Repita o primeiro comando para conferir a mesma carga. Para reconstruir do zero, use um destino limpo: mova o banco do ensaio antes de executar. O teste `python -m pytest tests/test_relacional.py` compara a carga, a repetição e a reconstrução em bancos na memória. O ensaio não faz migrações.

## O que as consultas mostram

Os valores monetários nas consultas estão em **centavos**. A coluna `valor.centavos` só recebe decimais com conversão exata. O JSON retém o número de origem. As vistas `homologacao` e `aditivos` calculam somas sem alterar fatos publicados.

1. **Boquim.** Quatro itens, três resultados, duas atas e contratos 13 e 14. A soma dos resultados é R$ 110,00; o total homologado da compra é R$ 135,10. A coleta de pesquisa consultou apenas os três primeiros itens. Não se conhece o preço do item 8026034. Não some a compra aos resultados nem atribua a diferença ao quarto item.
2. **Pedrinhas.** O contrato 72 informa R$ 2.323.648,64. Valor inicial mais `valorAcrescido` com sinal dos sete termos dá R$ 2.496.306,66. A captura só identifica a compra e a data de publicação. O cálculo não substitui o valor global.
3. **Cumbe.** O histórico registra três retificações de contratação e cinco de item. Os eventos não informam o par de valores anterior e posterior.
4. **Aracaju.** O trecho do aviso de homologação aponta para o documento 26, página 1. O ensaio confere a URL e os hashes do trecho e do PDF. Não executa outra leitura do PDF.
5. **Anexo IV.** A árvore do documento 9 contém 13 PDFs e duas planilhas XLSM. A consulta segue o caminho dos dois arquivos Excel. A identificação da compra vem do download, não de um detalhe de compra.

## Do resultado à fonte

`compra` lista os cinco controles completos, inclusive os que só aparecem como referência. `entidade` identifica cada registro por compra, tipo, dono e chave de origem. O documento 1 do contrato e o documento 1 do seu termo não coincidem. O CNPJ é texto. Consulte `unidade` por CNPJ e código e `dominio` por rota e código, nunca só pelo nome.

`resposta` guarda a captura ou a parte disponível, `observacao` liga cada posição à sua `revisao` e `atual` escolhe a última observação na **ordem do ensaio**, não pelo relógio do PNCP. `proveniencia` expõe as duas datas separadas. Use `ponteiro` no arquivo de pesquisa e `posicao` dentro do corpo. Ambos usam índices desde zero. O ponteiro vazio indica a raiz.

```sql
SELECT p.aviso, p.tipo, p.chave, v.campo, v.centavos, p.arquivo, p.ponteiro, p.posicao, p.url
FROM proveniencia p JOIN valor v USING (revisao)
WHERE v.campo='valorTotalHomologado' AND p.tipo IN ('compra','resultado');

SELECT * FROM consulta_resultado;
SELECT * FROM cobertura;
SELECT * FROM lacunas WHERE sem_http OR sem_pagina;
```

Os 31 envelopes de Boquim conservam URL, parâmetros e estado HTTP. `corpo` contém o JSON salvo, não os bytes da transmissão. O SHA-256 corresponde ao JSON canônico ou, nos downloads, aos bytes do anexo. `revisao.sha256` identifica o registro e inclui o hash do binário quando houver. O banco guarda o inventário dos anexos, não os binários.

As demais fontes perderam parte do contexto. `origem` distingue o recorte agregado, a projeção de campos, os domínios, a análise de download e o trecho local. As rotas e os filtros reconstituídos seguem os scripts de pesquisa 01 a 11. No teste de paginação de Boquim, só se guardou o controle na sequência de cada rodada. Em Pedrinhas, os dois campos com prefixo `contratacao_` ficam na raiz. Em Cumbe e Aracaju, o fragmento de sigilo mistura colunas da lista e um campo do detalhe. As chaves `_head`, `_arquivos` e `_termos` permanecem no recorte, mas pertencem a respostas separadas e não mudam a revisão do dono.

Nenhuma captura informa o instante exato da observação. As cinco linhas de publicação perderam o número de página. Não há captura das listas de atualização e de propostas. `consta_em_propostas=0` significa **sem comprovação nesta amostra**, não que a compra estava encerrada.

## Metadados e conferência

- `rota` descreve API, método, caminho, parâmetros de consulta, paginação, formato e significado de uma resposta vazia. As chaves entre chaves no caminho vêm da URL. `parametros` em `resposta` guarda a consulta conhecida; `NULL` indica falta de informação, `{}` indica ausência de filtros.
- `tabela` descreve uma linha de cada tabela física. `colunas` dá tipo SQLite, nulabilidade, chave primária, referência e significado. Consulte `sqlite_schema` para ver a definição completa das chaves compostas, dos índices e das vistas.
- `dicionario` relaciona rota e caminho JSON à coluna de destino. `[]` cobre todos os elementos; `0..n` indica repetição possível na resposta. A nulabilidade do JSON é observada, não uma garantia da API. Quando o significado não está estabelecido, `pendencia` avisa e o JSON continua disponível.

```sql
SELECT * FROM rota WHERE nome IN ('itens','resultados');
SELECT * FROM dicionario WHERE caminho LIKE '%.valorTotalHomologado';
SELECT * FROM colunas WHERE tabela='revisao';
SELECT rota, estado, http, count(*) AS capturas, sum(recebidos), sum(gravados), sum(abs(diferenca))
FROM conferencia GROUP BY rota, estado, http ORDER BY rota, estado;
PRAGMA foreign_key_check;
```

O lote tem 99 capturas ou fragmentos. As 613 posições incluem 417 códigos de domínio, 60 registros de Boquim, 28 de Pedrinhas, 18 de Cumbe, 89 de Aracaju e um download do Anexo IV. A conferência compara linhas de dados na captura com posições gravadas, não com o total nacional nem com o número de revisões. Os contratos 13 e 14 reaparecem iguais no detalhe e o controle de Boquim reaparece na segunda rodada: são **610 revisões**. Cada uma das duas atas tem duas representações: o detalhe acrescenta o vínculo à compra. São **608 entidades**. A diferença de representação não prova retificação.

Um redirecionamento 301 e duas mensagens 404 sobre empenhos ficam no corpo, sem criar entidades. O 404 de contratos em Cumbe não conserva a mensagem: fica como falha. Um 204 não tem corpo HTTP, uma lista `[]` com 200 é vazia e uma lista reconstruída sem estado HTTP não confirma ausência. Para distinguir um campo ausente de um nulo explícito, use `json_type(corpo,'$.campo')`: retorna `NULL` SQL para o primeiro e o texto `null` para o segundo.

## Arquivos

`anexo` percorre `arquivo.pai` até o download da mesma revisão. A posição no contêiner distingue entradas mesmo com bytes iguais. O leitor roda em outro processo Python com `-I -S`, sem gravar membros nem executar macros. Reconhece PDFs pela assinatura e pacotes Office pelo manifesto e pelas entradas internas. Limita a leitura a quatro níveis de ZIP, mil entradas e 64 MiB de expansão por download. Senha, limite, formato desconhecido e erro de leitura deixam uma pendência. O processo isolado não é uma caixa de proteção para material externo arbitrário.

Os XLSM são pacotes Office dentro do ZIP, não novos lotes de anexos. Nenhum dos quatro ZIPs salvos tem outro ZIP de anexos. Para conferir a recursão sem atribuir uma origem fictícia ao PNCP, use um ZIP de transporte do Git em memória:

```sh
git archive --format=zip HEAD -- samples/documentos/*ANEXO_IV*.zip |
  python -I -S scripts/relacional/arquivos.py transporte.zip | python -m json.tool
```

O primeiro campo de cada linha mostra as posições desde a raiz. Os 15 arquivos finais devem manter os hashes de `SELECT caminho, sha256 FROM anexo WHERE documento=9 AND pai IS NOT NULL`. A validação de um ZIP de anexos aninhado publicado pelo PNCP ainda requer outro caso real.
