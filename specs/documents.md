# Documentos

`documents` guarda texto citável por página de todo arquivo publicado, inclusive de licitantes (C2 e C5). Lê os Parquet de respostas do dia e continua os pendentes da área privada. Prioriza as abertas pelo prazo, depois as encerradas, por fim contratos, termos e atas. Não espera pelas tabelas.

A descoberta ignora respostas HTTP 200 com corpo inválido ou fora do formato do endereço. O relatório `invalid_responses` conta essas respostas por rota. Uma lista inválida não substitui a última lista válida nem retira arquivos pendentes. Numa lista de arquivos, cada linha precisa de um endereço `https` e, se tiver título, de um título em texto; senão a lista inteira é inválida também para a coleta, que a pede de novo, e para as tabelas, que a declaram como lacuna. A coleta mantém a resposta no registro e volta a pedir as partes que não conseguiu ler.

```sh
edital-aberto documents REGISTRO PRIVADO RESPOSTAS.parquet --offline-files COPIAS
edital-aberto documents REGISTRO PRIVADO --reread PAGINAS.parquet --offline-files COPIAS
```

Instale `edital-aberto[documents]`, libarchive e Tesseract com português e OSD. Cada cópia de teste leva como nome o SHA-256 do endereço. `--pncp` substitui `--offline-files` quando o acesso está autorizado. `--seconds` é o tempo da leitura: no fim dele, o arquivo em curso é interrompido e fica pendente, e a execução seguinte o lê primeiro. Se ele já teve a execução inteira e não coube, as páginas lidas são gravadas, o resto entra como `unread` com o motivo `TimeLimit` e o original é retido para uma releitura. Se nem o download coube, o arquivo segue pendente, atrás dos outros.

## Leitura e registro

- Reconhece o conteúdo, não a extensão. Abre ZIP, RAR e 7z aninhados, com limites de expansão. Os nomes dos membros nunca viram caminhos no disco.
- Um arquivo do Office malformado, sem corpo ou com partes protegidas por senha entra como `unread`, com o motivo, e a leitura segue para o próximo.
- Qualquer outro erro ao ler um arquivo também marca só ele: entra uma linha `unread` com o nome do tipo do erro, como `zlib.error`, depois do que já tinha sido lido dele, e os seguintes são lidos na mesma execução. O resto de um pacote não é lido, e o original fica para uma releitura pela regra das leituras fracas. Cada caso emite um `::warning::` no GitHub e é contado por tipo em `read_errors`, no relatório. A execução falha quando algum arquivo deu erro e nenhum dos tentados nela pôde ser lido, pois isso indica leitor quebrado: um arquivo ruim sozinho na hora também a faz falhar, uma vez. Uma interrupção ou o fim do tempo da leitura não contam como erro do arquivo.
- O PDFium agrupa o texto pelas posições da página. Quando a página não tem texto, o Tesseract lê sua imagem. Para citar planilhas e documentos de escritório, usa aba e linha, slide ou parágrafo, sem inventar a paginação impressa.
- Em `pages`, cada JSONL de leitura contém uma primeira linha com endereço, contratação, título, data, tentativa, SHA-256, tamanho e leitores com versão. As linhas seguintes repetem essa origem e trazem caminho e SHA-256 do membro, página ou posição, texto, leitor, versão e método (`native`, `image` ou `unread`). Uma lacuna traz o motivo. Nenhuma leitura reescreve outra.

## Originais e recuperação

O comando não baixa de novo o que já registrou: de cada arquivo lido, a área privada guarda 8 bytes do endereço, em um arquivo por mês, que não muda depois do mês. Descarta a cópia de trabalho após gravar a leitura. Se houver OCR ou lacuna, guarda o original em área privada, até 90 GB: a conta gratuita oferece 100 GB privados, e o estado da coleta também fica neles. Para abrir espaço, testa primeiro os mais antigos e só remove um quando o PNCP confirma que o serve. Sem espaço recuperável, declara que não reteve o novo original. A área privada não entra na publicação.

`--reread` usa os originais fracos retidos ou baixa de novo os que as páginas do registro, passadas como argumento, marcam como fracos. Se o SHA-256 não for o mesmo, não acrescenta páginas. Se bater, acrescenta a nova leitura, sem apagar a anterior. A execução seguinte reconcilia as leituras já gravadas com o estado; falhas transitórias deixam o arquivo pendente.

## Aceite offline

O orçamento real conserva BDI 23,54% em 29 páginas e 517 das 519 linhas com o item e pelo menos três valores na mesma linha. Os casos reais incluem a planilha XLSM compactada dentro do ZIP e a primeira página digitalizada de uma proposta. A releitura da digitalização confere o SHA-256 e guarda os dois textos.
