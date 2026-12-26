# Documentos

`documents` guarda texto citável por página de todo arquivo publicado, inclusive de licitantes. Lê primeiro os das contratações abertas, pelo prazo; depois os das encerradas; por fim os de contratos, termos e atas. Precisa de libarchive e do Tesseract com português e OSD.

- Reconhece o conteúdo, não a extensão. Abre ZIP, RAR e 7z aninhados, com limites de expansão, e nunca usa o nome de um membro como caminho no disco.
- Usa o texto da página; sem texto, lê a imagem. Planilhas e documentos de escritório são citados por aba e linha, slide ou parágrafo, sem inventar página impressa.
- Cada trecho em `pages` traz o endereço, a contratação, o SHA-256, a posição, o leitor com versão e o método: `native`, `image` ou `unread`, este com o motivo.
- Um arquivo malformado, protegido por senha ou que quebra o leitor é `unread` com o motivo, guarda o que já foi lido dele, e a leitura segue. A execução só falha quando algum arquivo deu erro e nenhum dos tentados pôde ser lido, sinal de leitor quebrado.
- Uma lista de arquivos inválida não substitui a última válida nem retira arquivos pendentes. Ela é pedida de novo e declarada como lacuna.
- Quando o tempo da execução acaba, o arquivo em curso é interrompido e a seguinte o lê primeiro. Se ele não couber nem em uma execução inteira, as páginas lidas são gravadas, o resto entra como `unread` e o original é retido. Se nem o download couber, o arquivo continua pendente, atrás dos outros.

## Originais

Um arquivo lido por inteiro como texto é apagado. Com página lida de imagem ou não lida, o original vai para uma área privada de até 90 GB, dos 100 GB da conta gratuita. Para abrir espaço, sai o mais antigo que o PNCP confirma que ainda serve. Sem espaço, declara que não guardou o novo.

`--reread` lê de novo os arquivos fracos com um leitor melhor. Só acrescenta páginas quando o SHA-256 é o mesmo, e nunca apaga a leitura anterior.
