# Documentos

`documents` transforma cada arquivo publicado, inclusive os de licitantes, em texto que se pode citar.

## Regras

### O que cada trecho traz

- Cada trecho traz o endereço do arquivo, a contratação (ou o contrato, se ela ainda não é conhecida), o SHA-256 do arquivo, a posição, o leitor com a versão e o método de leitura.
- O método é `native` (texto do próprio arquivo), `image` (lido de imagem) ou `unread` (não lido, com o motivo).
- Um PDF é citado pela página. Planilhas e documentos de escritório são citados pelo `locator`: aba e linha, slide ou parágrafo. Neles, `page` é só a ordem do trecho.
- Uma leitura nova só acrescenta: nunca apaga a anterior, e só vale para um arquivo com o mesmo SHA-256.

### Arquivos com problema

- O tipo do arquivo vem do conteúdo, não da extensão.
- Um pacote compactado é aberto com limite de expansão. O nome de um arquivo de dentro dele nunca vira caminho no disco.
- Um arquivo com defeito, com senha ou que quebra o leitor fica `unread`, conserva o que já foi lido dele e não para a fila.
- A execução falha quando algum arquivo deu erro e nenhum dos tentados pôde ser lido, porque isso indica leitor quebrado.
- Uma lista de arquivos inválida não substitui a última válida nem tira arquivos da fila. Ela é pedida de novo e declarada como lacuna.

### Tempo e espaço

- Um arquivo demorado não para a fila, e o que já foi lido dele não se perde.
- O original de um arquivo lido inteiro como texto é apagado. O que tem página lida de imagem ou não lida espera um leitor melhor em uma área privada, dentro da cota gratuita.
- Um original só dá lugar a outro se o PNCP confirma que ainda o serve. Quando falta espaço, o novo não é guardado, e isso é declarado.

## Escolhas atuais

- A ordem é: contratações abertas, pelo prazo; depois as encerradas; por fim, os arquivos de contratos, termos e atas.
- O arquivo que o fim do tempo interrompe é o primeiro da execução seguinte. Se não couber nem em uma execução inteira, fica com as páginas lidas; se nem o download couber, vai para o fim da fila.
- Uma página de PDF sem texto é lida como imagem pelo Tesseract, em português.
- `--reread` lê de novo os arquivos guardados com um leitor melhor.
- Para abrir espaço, sai primeiro o original mais antigo.
