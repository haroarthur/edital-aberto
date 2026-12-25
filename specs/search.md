# Busca

`search` lê as páginas do dia e escreve um índice de palavras. O texto fica uma vez só, no registro. O trecho aponta para o arquivo, a página e os dois cortes. Não há vetor nem modelo.

## Trechos

Um trecho tem no máximo 1.000 caracteres e leva o resto da página quando ele cabe nessa janela. Se não cabe, termina no último fim de oração da janela, e um ponto depois de abreviação como `art.` ou `nº.`, ou antes de letra minúscula, não encerra oração; sem ele, na última quebra de linha e, sem ela, no último espaço. Um valor que seria cortado fica inteiro no trecho, ou no seguinte. Um corte fixo de 1.000 caracteres partia dois valores na medida anterior; isso não se repete. Página sem texto entra na cobertura como não lida e não gera trecho.

O método gravado é `window-1000-1`. O comando do dia recusa um método diferente e recusa um arquivo de outro dia. Só `search DEST --rebuild REGISTRO` refaz cada dia, um por vez, numa pasta à parte: se parar no meio, o índice publicado continua o que era.

## O que um dia grava

`search/catalog.json` lista o método, os dias, os meses já unidos, a contagem de trechos de cada dia e uma marca de cada dia e mês. A marca muda quando ele é refeito. Cada dia grava:

- `postings/`, um arquivo por duas primeiras letras da palavra, com a palavra, o dia, o trecho, a contagem, a contratação, o tamanho do trecho, o arquivo de origem e a tentativa de leitura. Palavras de ligação e as de uma letra não entram.
- `passages/`, um arquivo por sufixo do CNPJ (os dois últimos dígitos), com o ponteiro, sem o texto.
- `coverage/`, o mesmo sufixo, com o modo de leitura de cada página.
- `with-text/`, as contratações que têm algum texto.
- `replaced/`, os arquivos relidos no dia. A busca ignora as leituras anteriores deles, mesmo de outro dia, sem reabrir aquele dia; o texto antigo fica no registro.

`search DEST --join AAAA-MM` une esses arquivos do mês, já ordenados, e apaga os diários. A pergunta usa o mês unido e, nos meses ainda não unidos, os dias. Um dia de um mês unido só muda por reconstrução.

## Consulta

O programa MCP continua com `search` para as abertas. Com o índice publicado, a mesma ferramenta devolve o melhor trecho de cada contratação. Uma formulação casa um trecho que tenha qualquer das suas palavras. Acentos, maiúsculas, palavras de ligação e o "s" final de palavras com mais de quatro letras não contam. A ordem é a da medida que escolheu este desenho: peso da palavra pela raridade e pelo tamanho do trecho, e as formulações combinadas pelas primeiras 300 contratações de cada uma. `formulacoes` aceita de 1 a 13 formas; 14 é recusado. Sem elas, `words` é a única formulação, e a resposta traz `aviso_formulacoes`. `controles` limita os documentos a essa lista, aberta ou não. Sem a lista, valem os mesmos filtros da busca no objeto, sobre as abertas dos estados instalados.

A resposta cabe em 40.000 caracteres, título e trechos juntos. Com as duas listas, o título usa até a metade. `offset` continua o título; `offset_trechos` continua os trechos. Cada trecho traz o endereço no PNCP e a data da leitura. `parcela_lida` é a fração dos arquivos que as tabelas listam e que o índice já leu, um por arquivo. `indice_ate` é o último dia do índice. `licitacoes_sem_texto` diz quantas contratações do filtro não têm texto, quando o índice permite contar. Uma página ausente não apaga o resto da resposta: o trecho vem com `pagina_ausente`.

`fetch` abre a página citada. `citacao_aceita` é verdadeiro só se a citação, com espaços e maiúsculas ignorados, está nessa página e começa e termina num limite de palavra ou de número. Um dígito a mais ou a menos não passa, nem uma citação em branco.

Uma pergunta lê o catálogo e os arquivos de palavras que as formulações usam. Os ponteiros, a cobertura e o texto da página abrem só para os trechos da janela pedida. O mesmo caminho vale para uma pasta local e para o endereço HTTPS do acervo. Pelo endereço, o catálogo é baixado a cada pergunta; os outros arquivos, páginas inclusive, são baixados em paralelo e ficam guardados enquanto a marca do dia ou do mês for a mesma. `baixado_bytes` conta só o que a pergunta baixou: nada numa pasta local. `--pages` aponta a própria pasta das páginas, num endereço ou no computador; sem ele, é `pages` no acervo. Se os documentos não puderem ser lidos, a resposta traz o objeto e um aviso.

## Medida

`search-measure COMMIT --repo PASTA --out PASTA` baixa de um commit, com `git archive`, as 52 necessidades e as 236 perguntas e os textos de página que o commit tiver. Baixa também a revisão pública nomeada em `tests/acceptance/search/README.md` desse commit, só para a pasta de saída, e pontua as 13 formulações pela regra escrita ali, indexando os editais e usando a mesma ordem da busca. Não grava isso no repositório. Informa, por contratação, a fração lida a partir do índice, e, por pergunta, o tamanho dos arquivos que a busca e a página citada abrem, que é o que um computador sem eles baixaria. Os três arquivos da revisão pública são conferidos por SHA-256. Os bytes de uma pergunta no volume nacional vêm da prova de volume, gravada na mesma pasta.
