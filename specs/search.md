# Busca

`search` lê as páginas do dia e escreve trechos e um índice de palavras. O texto fica uma vez só, no registro. O trecho aponta para o arquivo, a página e os dois cortes. Não há vetor nem modelo.

## Trechos

Um trecho tem no máximo 1.000 caracteres e termina no fim da oração, ou antes de um valor que não caberia inteiro. Um corte fixo de 1.000 caracteres partia dois valores na medida anterior; isso não se repete. Página sem texto entra na cobertura como não lida e não gera trecho.

O método gravado é `clause-1000-1`. O comando do dia recusa um método diferente. Só `search DEST --rebuild REGISTRO` refaz cada dia, um por vez.

## O que um dia grava

`search/catalog.json` lista o método, os dias e os meses já unidos. Cada dia grava:

- `postings/`, um arquivo por duas primeiras letras da palavra, com a palavra, o dia, o trecho e a contagem. Palavras de ligação e as de uma letra não entram.
- `passages/`, um arquivo por sufixo do número de controle (os dois dígitos do sequencial), com o ponteiro, sem o texto.
- `coverage/`, o mesmo sufixo, com o modo de leitura e os caracteres lidos de cada página.

`search DEST --join AAAA-MM` une esses arquivos do mês, já ordenados. A pergunta usa o mês unido e, nos meses ainda não unidos, os dias.

## Consulta

O programa MCP continua com `search` para as abertas. Com o índice publicado, a mesma ferramenta devolve o melhor trecho de cada contratação. `formulacoes` aceita de 1 a 13 formas de escrever a necessidade; 14 é recusado. Sem elas, `words` é a única formulação, e a resposta traz `aviso_formulacoes`. `controles` limita os documentos a essa lista, aberta ou não. Sem a lista, valem os filtros, sobre as abertas dos estados instalados.

`fetch` abre a página citada. `citacao_aceita` é verdadeiro só se a citação, com espaços e maiúsculas ignorados, está no texto dessa página. Um dígito trocado não passa.

Uma pergunta baixa o catálogo, os arquivos de palavras que as formulações usam, os arquivos de trecho e de cobertura do sufixo de cada contratação pedida, e o arquivo de página do trecho que devolve. Cada arquivo conta uma vez, pelo tamanho inteiro.

## Medida

`search-measure COMMIT --repo PASTA --out PASTA` baixa de um commit, com `git archive`, as 52 necessidades e as 236 perguntas (196 de Sergipe com texto, das 202, e 40 de dez estados) e os textos de página que o commit tiver. Não grava isso no repositório. Informa, por contratação, a fração do texto declarado que o commit trouxe e que foi indexada, e, por pergunta, os bytes que a busca e a página citada abrem. Os 1.336 textos de edital da medida antiga não estão no commit `dfb4fb8`; o comando diz isso e não inventa um recall. A base pública, se for baixada à parte, entra só na pasta de saída e com esse nome.
